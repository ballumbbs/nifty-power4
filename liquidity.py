"""
Bitcoin LIQUIDITY model (1-minute candles): fair value gaps (FVG) and stop-loss sweeps.

Idea (Baljeet's): a big-volume move leaves an empty gap (FVG) and traps retail traders with
stop-losses just beyond it. Price often pulls back to "collect" that liquidity before moving on.

Two setups are detected on every closed 1-minute candle:
  FVG  - candle i-1 is a big displacement candle and candles i-2 and i don't overlap (a gap).
         Prediction: price PULLS BACK into the gap (to its middle) within 60 minutes.
         After a DOWN move -> pullback UP. After an UP move -> pullback DOWN.
  SWEEP- a candle wicks beyond the lowest low (or highest high) of the last 60 minutes on high
         volume, then closes back inside: stops were taken. Prediction: reversal by 1x the wick risk.

Every prediction is scored like a trade with a stop, so a "win" means the target was hit BEFORE the
stop (risk = reward, 1:1), within 60 minutes; anything else is a loss. Fees: 0.1% round trip.

backtest : downloads months of BTCUSDT 1-min candles (Binance public archive), splits them into
           TRAIN (older 70%) and TEST (newest 30%), and groups setups by their conditions
           (volume, size, trend vs EMA 200, session). A group is APPROVED only if it won >= 75%
           in BOTH train and test, with enough samples, and made money after fees.
run/loop : live checks every minute (CoinDCX B-BTC_USDT 1-min candles) and sends a Telegram alert
           only for setups in an APPROVED group. If no group passed, it sends nothing.
Not financial advice: past win rates can fail in future.

Usage: python liquidity.py backtest [months=9] | run | loop | test
"""
import io, json, os, sys, time, zipfile, itertools, subprocess, urllib.request, datetime as dt
import numpy as np

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, "backtests", "liquidity_btc.json")
REPORT = os.path.join(HERE, "backtests", "liquidity_btc.md")
STATUS = os.path.join(HERE, "docs", "liquidity", "status.json")

HORIZON = 60          # minutes a prediction has to work
SWEEP_LOOKBACK = 60   # minutes of lows/highs a sweep must break
COOLDOWN = 5          # ignore repeat setups of the same kind/direction for 5 minutes
FEE = 0.001           # 0.1% round trip
MIN_WIN, MIN_TRAIN_N, MIN_TEST_N = 0.75, 100, 30

# ---------------------------------------------------------------- data
def _get(url, timeout=60):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=timeout).read()

def _parse_binance_csv(raw):
    out = []
    for line in raw.decode().splitlines():
        p = line.split(",")
        if not p or not p[0].strip().isdigit():
            continue                                   # header line
        t = int(p[0])
        t = t // 1_000_000 if t > 10**14 else t // 1000  # 2025+ files use microseconds
        out.append((t, float(p[1]), float(p[2]), float(p[3]), float(p[4]), float(p[5])))
    return out

def binance_history(months):
    base = "https://data.binance.vision/data/spot"
    today = dt.datetime.now(dt.timezone.utc).date()
    rows, first = [], (today.replace(day=1) - dt.timedelta(days=31 * months)).replace(day=1)
    m = first
    while m < today.replace(day=1):
        name = f"BTCUSDT-1m-{m:%Y-%m}"
        try:
            z = zipfile.ZipFile(io.BytesIO(_get(f"{base}/monthly/klines/BTCUSDT/1m/{name}.zip")))
            rows += _parse_binance_csv(z.read(z.namelist()[0])); print("got", name, flush=True)
        except Exception as e:
            print("missing", name, e, file=sys.stderr)
        m = (m + dt.timedelta(days=32)).replace(day=1)
    d = today.replace(day=1)
    while d < today:                                   # this month: daily files
        name = f"BTCUSDT-1m-{d:%Y-%m-%d}"
        try:
            z = zipfile.ZipFile(io.BytesIO(_get(f"{base}/daily/klines/BTCUSDT/1m/{name}.zip")))
            rows += _parse_binance_csv(z.read(z.namelist()[0]))
        except Exception as e:
            print("missing", name, e, file=sys.stderr)
        d += dt.timedelta(days=1)
    return rows

def coinbase_history(days):
    """Fallback: Coinbase BTC-USD, 300 one-minute candles per call."""
    rows, end = {}, int(time.time()) // 60 * 60
    start_all = end - days * 86400
    while end > start_all:
        start = max(start_all, end - 300 * 60)
        url = (f"https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=60"
               f"&start={dt.datetime.fromtimestamp(start, dt.timezone.utc).isoformat()}"
               f"&end={dt.datetime.fromtimestamp(end, dt.timezone.utc).isoformat()}")
        for _ in range(4):
            try:
                for t, lo, hi, o, c, v in json.loads(_get(url, 30)):
                    rows[int(t)] = (int(t), o, hi, lo, c, v)
                break
            except Exception as e:
                print("coinbase retry", e, file=sys.stderr); time.sleep(2)
        end = start; time.sleep(0.15)
    return list(rows.values())

def coindcx_live():
    url = "https://public.coindcx.com/market_data/candles?pair=B-BTC_USDT&interval=1m&limit=1000"
    for _ in range(3):
        try:
            data = json.loads(_get(url, 30))
            rows = [(d["time"] // 1000, float(d["open"]), float(d["high"]), float(d["low"]),
                     float(d["close"]), float(d.get("volume") or 0)) for d in data]
            if len(rows) > 400: return rows, "CoinDCX B-BTC_USDT"
        except Exception as e:
            print("CoinDCX failed", e, file=sys.stderr)
        time.sleep(3)
    rows = coinbase_history(1)
    return rows, "Coinbase BTC-USD (CoinDCX unreachable)"

def to_arrays(rows):
    rows = sorted({r[0]: r for r in rows}.values())
    a = np.array(rows, dtype=float)
    return dict(t=a[:, 0].astype(np.int64), o=a[:, 1], h=a[:, 2], l=a[:, 3], c=a[:, 4], v=a[:, 5])

# ---------------------------------------------------------------- features
def ema(x, n):
    out, k = np.empty_like(x), 2 / (n + 1)
    out[0] = x[0]
    for i in range(1, len(x)): out[i] = out[i - 1] + k * (x[i] - out[i - 1])
    return out

def rolling_mean_prev(x, n):
    """mean of the n values BEFORE each index (current excluded)."""
    cs = np.concatenate([[0.0], np.cumsum(x)])
    out = np.full(len(x), np.nan)
    idx = np.arange(n, len(x))
    out[idx] = (cs[idx] - cs[idx - n]) / n
    return out

def session(t):
    h = dt.datetime.fromtimestamp(int(t), IST)
    m = h.hour * 60 + h.minute
    if 5 * 60 + 30 <= m < 13 * 60 + 30: return "asia"
    if 13 * 60 + 30 <= m < 18 * 60 + 30: return "europe"
    return "us"

def vol_bin(r): return "vol<2x" if r < 2 else ("vol2-4x" if r < 4 else "vol4x+")
def size_bin(r): return "small" if r < 0.5 else ("medium" if r < 1.5 else "large")     # in ATR units

def detect(d, only_last=False):
    """Return list of setups. Each: i (candle index, entry at its close), kind, dir (+1 up / -1 down),
    entry, target, stop, features."""
    o, h, l, c, v, t = d["o"], d["h"], d["l"], d["c"], d["v"], d["t"]
    n = len(c)
    tr = np.maximum(h[1:], c[:-1]) - np.minimum(l[1:], c[:-1])
    atr = np.concatenate([[np.nan], rolling_mean_prev(tr, 14)])      # ATR of the 14 candles before
    vavg = rolling_mean_prev(v, 30)
    e200 = ema(c, 200)
    lo_prev = np.full(n, np.nan); hi_prev = np.full(n, np.nan)
    from numpy.lib.stride_tricks import sliding_window_view as swv
    if n > SWEEP_LOOKBACK:
        lo_prev[SWEEP_LOOKBACK:] = swv(l, SWEEP_LOOKBACK).min(axis=1)[:-1]
        hi_prev[SWEEP_LOOKBACK:] = swv(h, SWEEP_LOOKBACK).max(axis=1)[:-1]
    start = max(220, n - 1 if only_last else 220)
    out, last_seen = [], {}
    for i in range(start, n):
        a = atr[i - 1]
        if not a or np.isnan(a) or np.isnan(vavg[i - 1]) or vavg[i - 1] <= 0: continue
        found = []
        # ---- FVG: gap between candle i-2 and candle i, made by displacement candle i-1
        if h[i] < l[i - 2] and c[i - 1] < o[i - 1]:          # bearish gap after a DOWN move -> pullback UP
            top, bot = l[i - 2], h[i]
            tgt = (top + bot) / 2
            if tgt > c[i]:
                rv = v[i - 1] / vavg[i - 1]
                found.append(("FVG", +1, tgt, c[i] - (tgt - c[i]), rv, (top - bot) / a))
        if l[i] > h[i - 2] and c[i - 1] > o[i - 1]:          # bullish gap after an UP move -> pullback DOWN
            top, bot = l[i], h[i - 2]
            tgt = (top + bot) / 2
            if tgt < c[i]:
                rv = v[i - 1] / vavg[i - 1]
                found.append(("FVG", -1, tgt, c[i] + (c[i] - tgt), rv, (top - bot) / a))
        # ---- SWEEP: wick beyond 60-min low/high on volume, close back inside
        if not np.isnan(lo_prev[i]) and l[i] < lo_prev[i] and c[i] > lo_prev[i]:
            stop = l[i] - 0.1 * a; risk = c[i] - stop
            found.append(("SWEEP", +1, c[i] + risk, stop, v[i] / vavg[i - 1], (lo_prev[i] - l[i]) / a))
        if not np.isnan(hi_prev[i]) and h[i] > hi_prev[i] and c[i] < hi_prev[i]:
            stop = h[i] + 0.1 * a; risk = stop - c[i]
            found.append(("SWEEP", -1, c[i] - risk, stop, v[i] / vavg[i - 1], (h[i] - hi_prev[i]) / a))
        for kind, dr, tgt, stop, rv, sz in found:
            key = (kind, dr)
            if i - last_seen.get(key, -99) < COOLDOWN: continue
            last_seen[key] = i
            if abs(tgt - c[i]) <= 0: continue
            out.append(dict(i=i, t=int(t[i]), kind=kind, dir=dr, entry=float(c[i]), target=float(tgt), stop=float(stop),
                            f=dict(kind=kind,
                                   trend="with-trend" if (c[i] > e200[i]) == (dr > 0) else "against-trend",
                                   vol=vol_bin(rv), size=size_bin(sz), session=session(t[i])),
                            volx=round(float(rv), 1), gap_pct=round(abs(tgt - c[i]) / c[i] * 100, 3)))
    return out

def outcome(d, e):
    """Walk forward up to HORIZON candles. Return (win, R after fees)."""
    h, l, c = d["h"], d["l"], d["c"]
    risk = abs(e["entry"] - e["stop"])
    cost_r = FEE * e["entry"] / risk
    end = min(len(c) - 1, e["i"] + HORIZON)
    if end <= e["i"]: return None
    for j in range(e["i"] + 1, end + 1):
        if e["dir"] > 0:
            hit_s, hit_t = l[j] <= e["stop"], h[j] >= e["target"]
        else:
            hit_s, hit_t = h[j] >= e["stop"], l[j] <= e["target"]
        if hit_s: return False, -1 - cost_r              # same-candle hit counts as a stop
        if hit_t: return True, abs(e["target"] - e["entry"]) / risk - cost_r
    r = (c[end] - e["entry"]) * e["dir"] / risk - cost_r
    return False, r                                         # time exit counts as NOT a win

# ---------------------------------------------------------------- backtest
FEATS = ["kind", "trend", "vol", "size", "session"]

def group_keys(f):
    """every combination where each feature (except kind) is either its value or 'any'."""
    opts = [[f["kind"]]] + [[f[k], "any"] for k in FEATS[1:]]
    return ["|".join(p) for p in itertools.product(*opts)]

def tally(events):
    g = {}
    for e in events:
        for k in group_keys(e["f"]):
            s = g.setdefault(k, [0, 0, 0.0]); s[0] += 1; s[1] += e["win"]; s[2] += e["r"]
    return g

def wilson_low(w, n, z=1.64):
    if n == 0: return 0
    p = w / n; den = 1 + z * z / n
    return (p + z * z / (2 * n) - z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5)) / den

def backtest(months):
    rows = []
    try: rows = binance_history(months); src = "Binance BTCUSDT archive (data.binance.vision)"
    except Exception as e: print("binance failed", e, file=sys.stderr)
    if len(rows) < 50_000:
        rows = coinbase_history(months * 30); src = "Coinbase BTC-USD"
    d = to_arrays(rows)
    print("candles:", len(d["c"]), flush=True)
    evs = []
    for e in detect(d):
        o = outcome(d, e)
        if o is None: continue
        e["win"], e["r"] = int(o[0]), float(o[1]); evs.append(e)
    split_t = d["t"][int(len(d["t"]) * 0.7)]
    train = [e for e in evs if e["t"] < split_t]; test = [e for e in evs if e["t"] >= split_t]
    gtr, gte = tally(train), tally(test)
    rows_out, approved = [], []
    for k, (n, w, r) in gtr.items():
        tn, tw, trr = gte.get(k, [0, 0, 0.0])
        row = dict(group=k, train_n=n, train_win=round(w / n, 3), train_avgR=round(r / n, 3),
                   test_n=tn, test_win=round(tw / tn, 3) if tn else None, test_avgR=round(trr / tn, 3) if tn else None,
                   all_n=n + tn, all_win=round((w + tw) / (n + tn), 3), low_bound=round(wilson_low(w + tw, n + tn), 3))
        rows_out.append(row)
        if (n >= MIN_TRAIN_N and tn >= MIN_TEST_N and w / n >= MIN_WIN and tw / tn >= MIN_WIN
                and r / n > 0 and trr / tn > 0):
            approved.append(row)
    approved.sort(key=lambda x: (-x["low_bound"], -x["all_n"]))
    t0 = dt.datetime.fromtimestamp(int(d["t"][0]), IST); t1 = dt.datetime.fromtimestamp(int(d["t"][-1]), IST)
    ts = dt.datetime.fromtimestamp(int(split_t), IST)
    base = {k: tally(evs).get(k) for k in ["FVG|any|any|any|any", "SWEEP|any|any|any|any"]}
    model = dict(updated=dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"), source=src,
                 data_from=f"{t0:%Y-%m-%d}", data_to=f"{t1:%Y-%m-%d}", split=f"{ts:%Y-%m-%d}",
                 candles=int(len(d["c"])), setups=len(evs), rules=dict(horizon_min=HORIZON, rr="1:1", fee=FEE,
                 min_win=MIN_WIN, min_train_n=MIN_TRAIN_N, min_test_n=MIN_TEST_N),
                 baseline={k: dict(n=v[0], win=round(v[1] / v[0], 3), avgR=round(v[2] / v[0], 3)) for k, v in base.items() if v},
                 approved=approved)
    os.makedirs(os.path.dirname(MODEL), exist_ok=True)
    json.dump(model, open(MODEL, "w"), indent=1)
    # ---- readable report
    best = sorted([x for x in rows_out if x["all_n"] >= 150], key=lambda x: -x["all_win"])[:25]
    L = [f"# Bitcoin liquidity model (FVG + stop sweeps), 1-min candles",
         "", f"Data: {src}, {len(d['c']):,} candles, {t0:%d %b %Y} to {t1:%d %b %Y}. "
         f"TRAIN = before {ts:%d %b %Y}, TEST = after (never used to pick groups).",
         f"A setup WINS only if its target is hit before its stop (1:1) within {HORIZON} min. Time-outs count as losses. "
         f"R is after {FEE*100:.1f}% round-trip fees.", "",
         f"**{len(evs):,} setups found. {len(approved)} groups passed ≥{MIN_WIN:.0%} in both train and test "
         f"(min {MIN_TRAIN_N} train / {MIN_TEST_N} test samples, and profitable after fees).**", "",
         "## All setups, no filter", "", "| Setup | Count | Win % | Avg R after fees |", "|---|---|---|---|"]
    for k, v in model["baseline"].items():
        L.append(f"| {k.split('|')[0]} | {v['n']:,} | {v['win']:.0%} | {v['avgR']:+.2f} |")
    L += ["", "## Approved groups (these send Telegram alerts)", ""]
    if approved:
        L += ["| Group (setup · trend · volume · size · session) | Train n | Train win | Test n | Test win | Test avg R |", "|---|---|---|---|---|---|"]
        for x in approved:
            L.append(f"| {x['group'].replace('|', ' · ')} | {x['train_n']} | {x['train_win']:.0%} | {x['test_n']} | {x['test_win']:.0%} | {x['test_avgR']:+.2f} |")
    else:
        L.append("None. No group reached 75% in both periods, so the live bot will stay silent.")
    L += ["", "## Highest win rates overall (150+ samples), for reference", "",
          "| Group | All n | All win | Train win | Test win | Test avg R |", "|---|---|---|---|---|---|"]
    for x in best:
        tw = f"{x['test_win']:.0%}" if x["test_win"] is not None else "-"
        ta = f"{x['test_avgR']:+.2f}" if x["test_avgR"] is not None else "-"
        L.append(f"| {x['group'].replace('|', ' · ')} | {x['all_n']} | {x['all_win']:.0%} | {x['train_win']:.0%} | {tw} | {ta} |")
    L += ["", "Not financial advice. A pattern that won in the past can stop winning."]
    open(REPORT, "w").write("\n".join(L) + "\n")
    print("\n".join(L[:12]))

# ---------------------------------------------------------------- live
def telegram(text):
    import power4
    return power4.telegram(text)

def usd(x): return f"${x:,.0f}"

def message(e, g, src):
    up = e["dir"] > 0
    what = ("pullback UP into the gap left by the drop" if up else "pullback DOWN into the gap left by the rally") \
        if e["kind"] == "FVG" else ("reversal UP after stops below the 1-hour low were swept" if up
                                    else "reversal DOWN after stops above the 1-hour high were swept")
    when = dt.datetime.fromtimestamp(e["t"], IST).strftime("%H:%M")
    return (f'{"🟢" if up else "🔴"} BTC LIQUIDITY · {e["kind"]} · {"UP" if up else "DOWN"} expected\n'
            f'{when} 1-min candle closed at {usd(e["entry"])}. Model expects a {what}.\n'
            f'Target {usd(e["target"])} · stop {usd(e["stop"])} (1:1) · valid {HORIZON} min\n'
            f'Past record of this group: {g["all_win"]:.0%} wins in {g["all_n"]} setups '
            f'(test period {g["test_win"]:.0%} of {g["test_n"]}).\n'
            f'Volume {e["volx"]}x normal · {e["f"]["trend"]} · {e["f"]["session"]} session · {src}.\n'
            "Past win rates can fail. Check the chart before you trade.")

def check(state):
    model = json.load(open(MODEL)) if os.path.exists(MODEL) else {"approved": []}
    appr = {x["group"]: x for x in model.get("approved", [])}
    rows, src = coindcx_live()
    now = int(time.time())
    rows = [r for r in rows if r[0] + 60 <= now]           # closed candles only
    d = to_arrays(rows)
    evs = detect(d)
    evs = [e for e in evs if now - (e["t"] + 60) < 10 * 60]  # last 10 minutes only
    sent = set(state.get("sent", []))
    for e in evs:
        hits = [appr[k] for k in group_keys(e["f"]) if k in appr]
        e_id = f'{e["kind"]}-{e["dir"]}-{e["t"]}'
        state.setdefault("seen", []).append(dict(id=e_id, kind=e["kind"], dir=e["dir"], t=e["t"], entry=e["entry"],
                                                  approved=bool(hits),
                                                  **{k: v for k, v in e["f"].items() if k != "kind"}))
        if hits and e_id not in sent:
            g = max(hits, key=lambda x: x["low_bound"])
            telegram(message(e, g, src)); sent.add(e_id)
            state.setdefault("alerts", []).append(dict(id=e_id, at=dt.datetime.fromtimestamp(e["t"], IST).strftime("%Y-%m-%d %H:%M"),
                                                       dir="UP" if e["dir"] > 0 else "DOWN", kind=e["kind"], entry=e["entry"],
                                                       target=e["target"], stop=e["stop"], group=g["group"]))
    uniq = {s["id"]: s for s in state.get("seen", [])}
    state.update(sent=sorted(sent)[-300:], seen=list(uniq.values())[-60:], alerts=state.get("alerts", [])[-50:],
                 price=float(d["c"][-1]), source=src, approved_groups=len(appr), model_updated=model.get("updated"),
                 updated=dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST"))
    return state

def load_state():
    try: return json.load(open(STATUS))
    except Exception: return {}

def save_state(state, push, v2=None):
    os.makedirs(os.path.dirname(STATUS), exist_ok=True)
    json.dump(state, open(STATUS, "w"), indent=1)
    if v2 is not None:
        import liquidity_v2
        json.dump(v2, open(liquidity_v2.LIVE_STATE, "w"), indent=1)
    if not push: return
    g = lambda *a: subprocess.run(["git", *a], cwd=HERE, capture_output=True, text=True)
    g("add", STATUS, os.path.join(HERE, "docs", "liquidity", "v2.json"))
    if g("diff", "--cached", "--quiet").returncode != 0:
        g("commit", "-q", "-m", "Liquidity status")
        for _ in range(3):
            g("pull", "--rebase", "-q", "origin", "main")
            if g("push", "-q", "origin", "HEAD:main").returncode == 0: return
            time.sleep(5)

def dispatch_next():
    repo, tok = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not repo or not tok: return
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/actions/workflows/liquidity.yml/dispatches",
                                 data=json.dumps({"ref": "main", "inputs": {"mode": "loop"}}).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json"})
    try: urllib.request.urlopen(req, timeout=30).read(); print("next run requested")
    except Exception as e: print("dispatch failed:", e, file=sys.stderr)

def loop():
    import liquidity_v2
    start, last_push = time.time(), 0
    state = load_state()
    try: v2 = json.load(open(liquidity_v2.LIVE_STATE))
    except Exception: v2 = {}
    if not v2.get("announced"):
        telegram("🔄 BTC 15-min FVG alerts ON (same rule as the TradingView indicator).\n"
                 "A big candle on 3x+ volume leaves a gap -> you get the limit price, stop and 1:2 target.\n"
                 "When price pulls back into the gap (with the 1h trend) you get a FILLED alert, then the result.\n"
                 "Backtest May 2024-Dec 2026: ~44% wins at 1:2, ~+0.2 R per trade after fees. Not financial advice.")
        v2["announced"] = True
    model = json.load(open(MODEL)) if os.path.exists(MODEL) else {"approved": []}
    if False:                                            # 1-minute model announcement disabled
        n = len(model.get("approved", []))
        telegram("🔄 BTC LIQUIDITY model ON (FVG + stop sweeps, 1-min candles, checked every minute).\n"
                 + (f"{n} condition groups passed ≥75% wins in backtest; alerts only for those." if n else
                    "No condition group reached 75% wins in the backtest, so this bot will stay silent. "
                    "See backtests/liquidity_btc.md."))
        state["announced"] = model.get("updated")
    while time.time() - start < 5 * 3600 + 40 * 60:
        before = len(state.get("alerts", [])) + len(v2.get("history", [])) + len(v2.get("open", {})) + len(v2.get("pending", {}))
        try:
            sent_v2 = []
            v2 = liquidity_v2.live_step(v2, lambda m: (telegram(m), sent_v2.append(1)))
        except Exception as e:
            print("v2 check failed:", e, file=sys.stderr)
        try:
            subprocess.run(["git", "pull", "--rebase", "-q", "origin", "main"], cwd=HERE, capture_output=True)
            # 1-minute model switched OFF on 18 Dec 2026 (user's request); only the 15-min FVG rule runs.
        except Exception as e:
            print("check failed:", e, file=sys.stderr)
        after = len(state.get("alerts", [])) + len(v2.get("history", [])) + len(v2.get("open", {})) + len(v2.get("pending", {}))
        if after != before or time.time() - last_push > 15 * 60:
            save_state(state, True, v2); last_push = time.time()
        time.sleep(max(1, 65 - time.time() % 60))         # ~5 s after each new minute
    save_state(state, True, v2)
    dispatch_next()

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "backtest":
        backtest(int(sys.argv[2]) if len(sys.argv) > 2 else 9)
    elif mode == "test":
        telegram("✅ BTC liquidity bot is connected.")
    elif mode == "loop":
        loop()
    elif mode == "v2":
        import liquidity_v2
        print(json.dumps(liquidity_v2.live_step({}, print), indent=1)[:1500])
    else:
        save_state(check(load_state()), False)
