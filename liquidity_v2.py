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


# ====================================================================== LIVE (Telegram)
# Same rule as the TradingView indicator: FVG continuation, displacement volume >= 3x, with the 1h trend
# (15m EMA 800), 1:2. Called every minute by liquidity.py's loop. Uses CoinDCX B-BTC_USDT 15-min candles.
import time
LIVE_VOL = 3.0
LIVE_STATE = os.path.join(HERE, "docs", "liquidity", "v2.json")

def coindcx_15m():
    rows, end = {}, int(time.time() * 1000)
    for _ in range(2):                                   # 2 x 1000 candles so EMA 800 is warmed up
        url = f"https://public.coindcx.com/market_data/candles?pair=B-BTC_USDT&interval=15m&limit=1000&endTime={end}"
        data = json.loads(_get(url))
        if not data: break
        for x in data:
            t = int(x["time"]) // 1000
            rows[t] = (t, float(x["open"]), float(x["high"]), float(x["low"]), float(x["close"]), float(x.get("volume") or 0))
        end = min(int(x["time"]) for x in data) - 1
    return sorted(rows.values())

def _usd(x): return f"${x:,.0f}"
def _hm(t): return dt.datetime.fromtimestamp(int(t), IST).strftime("%H:%M")

def live_step(state, send):
    rows = coindcx_15m()
    now = int(time.time())
    closed = [r for r in rows if r[0] + 900 <= now]
    forming = [r for r in rows if r[0] + 900 > now][-1:]
    if len(closed) < 900: raise RuntimeError(f"only {len(closed)} 15-min candles")
    a = np.array(closed, dtype=float)
    t = a[:, 0].astype(np.int64); o, h, l, c, v = a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5]
    n = len(c)
    tr = np.concatenate([[h[0] - l[0]], np.maximum(h[1:], c[:-1]) - np.minimum(l[1:], c[:-1])])
    atr = prev_mean(tr, 14); vav = prev_mean(v, 20); e800 = ema(c, 800)
    idx = {int(t[i]): i for i in range(n)}
    pend = state.setdefault("pending", {}); opn = state.setdefault("open", {})
    score = state.setdefault("score", dict(targets=0, stops=0, time_exits=0, R=0.0))
    seen = state.setdefault("gaps", [])
    hist = state.setdefault("history", [])

    def candles_after(t0, t_max=None):
        """closed candles after t0 (and up to t_max), then the forming one (flag True = still forming)."""
        out = [(int(r[0]), r[1], r[2], r[3], r[4], False) for r in closed if r[0] > t0 and (t_max is None or r[0] <= t_max)]
        out += [(int(r[0]), r[1], r[2], r[3], r[4], True) for r in forming if r[0] > t0 and (t_max is None or r[0] <= t_max)]
        return out

    def close_trade(key, tr_, result, r, price):
        score["R"] = round(float(score["R"] + r), 2)
        score[{"TARGET": "targets", "STOP": "stops", "TIME": "time_exits"}[result]] += 1
        up = tr_["dir"] > 0
        icon = {"TARGET": "✅", "STOP": "❌", "TIME": "⏱"}[result]
        send(f'{icon} BTC FVG {"BUY" if up else "SELL"} from {_usd(tr_["entry"])} closed: {result} at {_usd(price)} ({r:+.2f} R)\n'
             f'Score since start: {score["targets"]} targets / {score["stops"]} stops / {score["time_exits"]} time exits, {score["R"]:+.1f} R')
        hist.append(dict(tr_, result=result, R=round(float(r), 2), closed=dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M")))
        opn.pop(key, None)

    # ---- 1. manage open trades
    for key, tr_ in list(opn.items()):
        dr, risk = tr_["dir"], abs(tr_["entry"] - tr_["stop"])
        for (tk, ok, hk, lk, ck, live) in candles_after(tr_["last_t"]):
            hit_s = lk <= tr_["stop"] if dr > 0 else hk >= tr_["stop"]
            hit_t = hk >= tr_["target"] if dr > 0 else lk <= tr_["target"]
            if hit_s: close_trade(key, tr_, "STOP", -1.0, tr_["stop"]); break
            if hit_t: close_trade(key, tr_, "TARGET", RR, tr_["target"]); break
            if live: break
            tr_["last_t"] = tk
            if (tk - tr_["entry_t"]) // 900 >= HOLD:
                close_trade(key, tr_, "TIME", (ck - tr_["entry"]) * dr / risk, ck); break

    # ---- 2. pullback fills of pending gaps
    for key, p in list(pend.items()):
        dr = p["dir"]
        for (tk, ok, hk, lk, ck, live) in candles_after(p["gap_t"], p["expiry_t"]):
            touched = lk <= p["edge"] if dr > 0 else hk >= p["edge"]
            if not touched: continue
            entry = min(p["edge"], ok) if dr > 0 else max(p["edge"], ok)
            j = idx.get(tk, n)                             # candle before the fill candle
            trend_ok = (c[j - 1] > e800[j - 1]) == (dr > 0)
            if trend_ok and (entry - p["stop"]) * dr > 0 and key not in opn:
                risk = abs(entry - p["stop"]); tgt = entry + dr * RR * risk
                tr_ = dict(dir=dr, entry=round(entry, 2), stop=round(p["stop"], 2), target=round(tgt, 2),
                           entry_t=tk, last_t=tk - 1, opened=dt.datetime.fromtimestamp(tk, IST).strftime("%Y-%m-%d %H:%M"))
                opn[key] = tr_
                if now - tk < 3600:
                    up = dr > 0
                    send(f'{"🟢" if up else "🔴"} BTC FVG {"BUY" if up else "SELL"} FILLED at {_usd(entry)} (pullback into the gap from the {_hm(p["gap_t"] - 900)} candle)\n'
                         f'Stop {_usd(p["stop"])} · Target {_usd(tgt)} (1:2) · max 12 h\n'
                         f'{"Above" if up else "Below"} the 1h trend. Backtest: ~44% wins at 1:2, ~+0.2 R/trade after fees. Not financial advice.')
                # fill candle hits the stop too -> loss right away
                if (lk <= p["stop"]) if dr > 0 else (hk >= p["stop"]):
                    close_trade(key, tr_, "STOP", -1.0, p["stop"])
                else:
                    tr_["last_t"] = tk if not live else tk - 1
            pend.pop(key, None); break
        else:
            if now > p["expiry_t"] + 900: pend.pop(key, None)

    # ---- 3. new gaps on the last few closed candles
    for i in range(max(820, n - 3), n):
        if not (np.isfinite(atr[i]) and vav[i - 1] > 0): continue
        for dr in (1, -1):
            key = str(dr)
            gid = f"{dr}-{int(t[i])}"
            if gid in seen: continue
            is_gap = (l[i] > h[i - 2] and c[i - 1] > o[i - 1]) if dr > 0 else (h[i] < l[i - 2] and c[i - 1] < o[i - 1])
            if not is_gap or v[i - 1] < LIVE_VOL * vav[i - 1]: continue
            seen.append(gid)
            if key in pend or key in opn: continue
            edge = l[i] if dr > 0 else h[i]
            stop = (l[i - 1] - 0.1 * atr[i]) if dr > 0 else (h[i - 1] + 0.1 * atr[i])
            pend[key] = dict(dir=dr, edge=round(float(edge), 2), stop=round(float(stop), 2), gap_t=int(t[i]),
                             expiry_t=int(t[i]) + FILL_WAIT * 900)
            if (c[i] > e800[i]) == (dr > 0) and now - int(t[i]) < 3600:
                up = dr > 0; tgt = edge + dr * RR * abs(edge - stop)
                send(f'{"🟢" if up else "🔴"} BTC liquidity gap: {"UP" if up else "DOWN"} move on {v[i-1]/vav[i-1]:.1f}x volume ({_hm(t[i-1])} candle)\n'
                     f'{"Buy" if up else "Sell"} limit {_usd(edge)} · stop {_usd(stop)} · target {_usd(tgt)} (1:2)\n'
                     f'Valid until {_hm(t[i] + FILL_WAIT * 900 + 900)} IST. I will message again if it fills.')
    state.update(gaps=seen[-200:], history=hist[-100:], price=float(forming[0][4] if forming else c[-1]),
                 ema800=round(float(e800[-1]), 2), updated=dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST"))
    return state
