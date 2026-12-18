"""
Bitcoin LIQUIDITY model v2 - 15-minute candles, 1:2 reward:risk. Backtest only.

Built from v1's results (1-min gaps are too small for fees and act like a coin flip). Changes:
  1. 15-minute candles (gaps and stops are big enough for fees).
  2. FVG-CONT: trade the CONTINUATION. After a displacement candle leaves a gap, wait (up to 4 h) for
     price to pull back INTO the gap, enter there in the direction of the original move.
     Stop just beyond the displacement candle. Target = 2 x risk.
  3. SWEEP: only at real liquidity levels: previous day high/low (PD) and the Asia session
     high/low (ASIA, 05:30-13:30 IST), first sweep of each level per day.
  4. Confirmation: after the sweep, wait (up to 2 h) for a candle to CLOSE beyond the last
     5-candle high/low (market structure shift). Enter on that close. Stop beyond the sweep wick.
Filters tested on top: 1-hour trend (EMA 200 of 1h = EMA 800 of 15m), session (London/NY open),
volume of the move, and stop size.

Scoring: WIN = target (2R) hit before stop within 12 h. Same-candle stop+target = stop. Time-out = not a win.
R after 0.1% round-trip fees. TRAIN = older 70%, TEST = newest 30%.
A group is APPROVED if win >= 60% in BOTH train and test (n >= 40 train, 15 test) and avg R > 0 in both.

Usage: python liquidity_v2.py [months=30]
"""
import io, json, os, sys, zipfile, itertools, urllib.request, datetime as dt
import numpy as np

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
HERE = os.path.dirname(os.path.abspath(__file__))
OUTJ = os.path.join(HERE, "backtests", "liquidity_v2_btc.json")
OUTM = os.path.join(HERE, "backtests", "liquidity_v2_btc.md")
RR, FEE = 2.0, 0.001
FILL_WAIT, CONFIRM_WAIT, HOLD = 16, 8, 48          # candles (15 min each)
MIN_WIN, MIN_TR, MIN_TE = 0.60, 40, 15

def _get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60).read()

def _parse(raw):
    out = []
    for line in raw.decode().splitlines():
        p = line.split(",")
        if not p or not p[0].strip().isdigit(): continue
        t = int(p[0]); t = t // 1_000_000 if t > 10**14 else t // 1000
        out.append((t, float(p[1]), float(p[2]), float(p[3]), float(p[4]), float(p[5])))
    return out

def history(months):
    base = "https://data.binance.vision/data/spot"
    today = dt.datetime.now(dt.timezone.utc).date()
    m = (today.replace(day=1) - dt.timedelta(days=31 * months)).replace(day=1)
    rows = []
    while m < today.replace(day=1):
        try:
            z = zipfile.ZipFile(io.BytesIO(_get(f"{base}/monthly/klines/BTCUSDT/15m/BTCUSDT-15m-{m:%Y-%m}.zip")))
            rows += _parse(z.read(z.namelist()[0]))
        except Exception as e: print("missing", m, e, file=sys.stderr)
        m = (m + dt.timedelta(days=32)).replace(day=1)
    d = today.replace(day=1)
    while d < today:
        try:
            z = zipfile.ZipFile(io.BytesIO(_get(f"{base}/daily/klines/BTCUSDT/15m/BTCUSDT-15m-{d:%Y-%m-%d}.zip")))
            rows += _parse(z.read(z.namelist()[0]))
        except Exception as e: print("missing", d, e, file=sys.stderr)
        d += dt.timedelta(days=1)
    rows = sorted({r[0]: r for r in rows}.values())
    a = np.array(rows, dtype=float)
    return dict(t=a[:, 0].astype(np.int64), o=a[:, 1], h=a[:, 2], l=a[:, 3], c=a[:, 4], v=a[:, 5])

def ema(x, n):
    out, k = np.empty_like(x), 2 / (n + 1); out[0] = x[0]
    for i in range(1, len(x)): out[i] = out[i - 1] + k * (x[i] - out[i - 1])
    return out

def prev_mean(x, n):
    cs = np.concatenate([[0.0], np.cumsum(x)]); out = np.full(len(x), np.nan)
    idx = np.arange(n, len(x)); out[idx] = (cs[idx] - cs[idx - n]) / n
    return out

def session(t):
    x = dt.datetime.fromtimestamp(int(t), IST); m = x.hour * 60 + x.minute
    if 12 * 60 + 30 <= m < 15 * 60 + 30: return "london-open"
    if 18 * 60 + 30 <= m < 21 * 60 + 30: return "ny-open"
    if 5 * 60 + 30 <= m < 12 * 60 + 30: return "asia"
    return "other"

def vbin(r): return "vol<1.5x" if r < 1.5 else ("vol1.5-3x" if r < 3 else "vol3x+")
def rbin(p): return "stop<0.4%" if p < 0.4 else ("stop0.4-1%" if p < 1.0 else "stop1%+")

def play(d, j0, entry, stop, dr, check_fill_candle):
    """from candle j0 (entry candle), walk forward. Return (win, R)."""
    h, l, c = d["h"], d["l"], d["c"]
    risk = abs(entry - stop); tgt = entry + dr * RR * risk; cost = FEE * entry / risk
    n = len(c); end = min(n - 1, j0 + HOLD)
    if end <= j0: return None
    if check_fill_candle and ((dr > 0 and l[j0] <= stop) or (dr < 0 and h[j0] >= stop)):
        return False, -1 - cost, tgt
    for j in range(j0 + 1, end + 1):
        s = l[j] <= stop if dr > 0 else h[j] >= stop
        g = h[j] >= tgt if dr > 0 else l[j] <= tgt
        if s: return False, -1 - cost, tgt
        if g: return True, RR - cost, tgt
    return False, (c[end] - entry) * dr / risk - cost, tgt

def events(d):
    o, h, l, c, v, t = d["o"], d["h"], d["l"], d["c"], d["v"], d["t"]
    n = len(c)
    tr = np.concatenate([[h[0] - l[0]], np.maximum(h[1:], c[:-1]) - np.minimum(l[1:], c[:-1])])
    atr = prev_mean(tr, 14); vav = prev_mean(v, 20); e800 = ema(c, 800)
    out = []
    def add(kind, level, i_sig, j, entry, stop, dr, volr, fill):
        if not np.isfinite(atr[i_sig]) or abs(entry - stop) <= 0: return
        r = play(d, j, entry, stop, dr, fill)
        if r is None: return
        out.append(dict(t=int(t[j]), kind=kind, dir=dr, entry=round(float(entry), 2), stop=round(float(stop), 2),
                        target=round(float(r[2]), 2), win=int(r[0]), r=float(r[1]),
                        f=dict(kind=kind, level=level, trend="with-1h-trend" if (c[j - 1] > e800[j - 1]) == (dr > 0) else "against-1h-trend",
                               session=session(t[j]), vol=vbin(volr), stop=rbin(abs(entry - stop) / entry * 100))))
    # ---- FVG continuation
    busy = {1: -1, -1: -1}
    for i in range(820, n - 1):
        a = atr[i]
        if not np.isfinite(a) or not vav[i - 1] > 0: continue
        for dr in (1, -1):
            if i <= busy[dr]: continue
            if dr > 0 and not (l[i] > h[i - 2] and c[i - 1] > o[i - 1]): continue
            if dr < 0 and not (h[i] < l[i - 2] and c[i - 1] < o[i - 1]): continue
            edge = l[i] if dr > 0 else h[i]                     # near edge of the gap
            stop = (l[i - 1] - 0.1 * a) if dr > 0 else (h[i - 1] + 0.1 * a)
            for j in range(i + 1, min(n, i + 1 + FILL_WAIT)):
                touched = l[j] <= edge if dr > 0 else h[j] >= edge
                if touched:
                    entry = min(edge, o[j]) if dr > 0 else max(edge, o[j])
                    if (entry - stop) * dr > 0:
                        add("FVG-CONT", "-", i, j, entry, stop, dr, v[i - 1] / vav[i - 1], True)
                    busy[dr] = j; break
    # ---- sweeps of PD / ASIA levels with confirmation
    day = (t // 86400)
    utc_min = (t % 86400) // 60
    dhi, dlo = {}, {}
    for i in range(n):
        dhi[day[i]] = max(dhi.get(day[i], -1e18), h[i]); dlo[day[i]] = min(dlo.get(day[i], 1e18), l[i])
    asia_h, asia_l = {}, {}
    for i in range(n):
        if utc_min[i] < 8 * 60:
            asia_h[day[i]] = max(asia_h.get(day[i], -1e18), h[i]); asia_l[day[i]] = min(asia_l.get(day[i], 1e18), l[i])
    used = set()
    for i in range(820, n - 1):
        a = atr[i]
        if not np.isfinite(a) or not vav[i] > 0: continue
        dy = day[i]
        levels = []
        if dy - 1 in dhi: levels += [("PD", 1, dlo[dy - 1]), ("PD", -1, dhi[dy - 1])]
        if utc_min[i] >= 8 * 60 and dy in asia_h: levels += [("ASIA", 1, asia_l[dy]), ("ASIA", -1, asia_h[dy])]
        for name, dr, lv in levels:
            key = (dy, name, dr)
            if key in used: continue
            swept = (l[i] < lv and c[i] > lv) if dr > 0 else (h[i] > lv and c[i] < lv)
            broken = (c[i] < lv) if dr > 0 else (c[i] > lv)
            if broken: used.add(key); continue                     # level lost, no sweep trade today
            if not swept: continue
            used.add(key)
            ref = h[max(0, i - 4): i + 1].max() if dr > 0 else l[max(0, i - 4): i + 1].min()
            for k in range(i, min(n - 1, i + CONFIRM_WAIT) + 1):
                if (c[k] > ref) if dr > 0 else (c[k] < ref):
                    wick = l[i:k + 1].min() if dr > 0 else h[i:k + 1].max()
                    stop = wick - 0.1 * a if dr > 0 else wick + 0.1 * a
                    add("SWEEP-CONFIRM", name, i, k, c[k], stop, dr, v[i] / vav[i], False)
                    break
    return out

FE = ["kind", "level", "trend", "session", "vol", "stop"]

def keys(f):
    return ["|".join(p) for p in itertools.product([f["kind"]], *[[f[k], "any"] for k in FE[1:]])]

def tally(evs):
    g = {}
    for e in evs:
        for k in keys(e["f"]):
            s = g.setdefault(k, [0, 0, 0.0]); s[0] += 1; s[1] += e["win"]; s[2] += e["r"]
    return g

def main(months):
    d = history(months)
    print("candles", len(d["c"]), flush=True)
    evs = events(d)
    st = d["t"][int(len(d["t"]) * 0.7)]
    tr = [e for e in evs if e["t"] < st]; te = [e for e in evs if e["t"] >= st]
    gtr, gte, gall = tally(tr), tally(te), tally(evs)
    rows, appr = [], []
    for k, (n, w, r) in gall.items():
        a = gtr.get(k, [0, 0, 0.0]); b = gte.get(k, [0, 0, 0.0])
        row = dict(group=k, n=n, win=round(w / n, 3), avgR=round(r / n, 3), totalR=round(r, 1),
                   train_n=a[0], train_win=round(a[1] / a[0], 3) if a[0] else None, train_avgR=round(a[2] / a[0], 3) if a[0] else None,
                   test_n=b[0], test_win=round(b[1] / b[0], 3) if b[0] else None, test_avgR=round(b[2] / b[0], 3) if b[0] else None)
        rows.append(row)
        if a[0] >= MIN_TR and b[0] >= MIN_TE and a[1] / a[0] >= MIN_WIN and b[1] / b[0] >= MIN_WIN and a[2] > 0 and b[2] > 0:
            appr.append(row)
    appr.sort(key=lambda x: (-min(x["train_win"], x["test_win"]), -x["n"]))
    prof = sorted([x for x in rows if x["train_n"] >= MIN_TR and x["test_n"] >= MIN_TE and x["train_avgR"] > 0.15 and x["test_avgR"] > 0.15],
                  key=lambda x: -(min(x["train_avgR"], x["test_avgR"]) * min(x["n"], 400) ** 0.5))[:20]
    t0 = dt.datetime.fromtimestamp(int(d["t"][0]), IST); t1 = dt.datetime.fromtimestamp(int(d["t"][-1]), IST)
    ts = dt.datetime.fromtimestamp(int(st), IST)
    base = {k: gall[k] for k in gall if k.endswith("|any|any|any|any|any")}
    json.dump(dict(updated=dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"), candles=int(len(d["c"])),
                   data_from=f"{t0:%Y-%m-%d}", data_to=f"{t1:%Y-%m-%d}", split=f"{ts:%Y-%m-%d}", approved=appr,
                   profitable=prof, groups=sorted(rows, key=lambda x: -x["n"])[:400]),
              open(OUTJ, "w"), indent=1)
    L = ["# Bitcoin liquidity model v2 (15-min, 1:2 reward:risk)", "",
         f"Data: Binance BTCUSDT 15-min, {len(d['c']):,} candles, {t0:%d %b %Y} to {t1:%d %b %Y}. TRAIN before {ts:%d %b %Y}, TEST after.",
         f"WIN = 2R target before stop within {HOLD // 4} h. R after {FEE*100:.1f}% fees. Break-even win rate at 1:2 is about 34%.", "",
         "## All setups, no filter", "", "| Setup | Trades | Win % | Avg R | Total R |", "|---|---|---|---|---|"]
    for k, (n, w, r) in base.items():
        L.append(f"| {k.split('|')[0]} | {n} | {w/n:.0%} | {r/n:+.2f} | {r:+.1f} |")
    def tab(lst):
        out = ["| Group (setup · level · trend · session · volume · stop size) | Trades | Train win / avg R | Test win / avg R |", "|---|---|---|---|"]
        for x in lst:
            out.append(f"| {x['group'].replace('|', ' · ')} | {x['n']} | {x['train_win']:.0%} / {x['train_avgR']:+.2f} | {x['test_win']:.0%} / {x['test_avgR']:+.2f} |")
        return out
    L += ["", f"## Groups with ≥{MIN_WIN:.0%} wins in BOTH periods ({len(appr)})", ""]
    L += tab(appr[:20]) if appr else ["None."]
    L += ["", "## Most reliable profitable groups (avg R > +0.15 in both periods)", ""]
    L += tab(prof) if prof else ["None."]
    L += ["", "Many groups are tested, so a few look good by luck; the TEST columns are the honest ones. Not financial advice."]
    open(OUTM, "w").write("\n".join(L) + "\n")
    print("\n".join(L))

if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 30)
