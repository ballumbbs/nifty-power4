"""
MCX Silver Mini Power-4 alert bot (runs on GitHub Actions, sends to the same Telegram bot as Nifty Power-4).

Rules (15-minute candles, same Power-4 idea as Nifty):
  CALL: close > EMA20 > EMA50, RSI14 55-70 and rising, price above today's VWAP, close > 9:00 candle high
  PUT : close < EMA20 < EMA50, RSI14 30-45 and falling, price below today's VWAP, close < 9:00 candle low
  MCX day starts 9:00 IST. Entries 9:15 AM - 10:30 PM. Stop 1 x ATR14, target 2 x ATR14, exit 11:15 PM.
  One losing trade ends the day.

Data: Yahoo Finance has no MCX prices, so the bot builds a rupee silver price from
COMEX silver futures (SI=F, $/oz, with its own volume for VWAP) x USD/INR (USDINR=X) x 32.1507 oz/kg.
MCX Silver Mini follows this closely, but the rupee level differs (import duty, contract month),
so alerts give stop/target as a distance in Rs per kg from YOUR entry price on Groww.
Not financial advice.
"""
import json, os, sys, time, datetime as dt
import power4                      # re-use indicators, Yahoo fetch and Telegram sender
from power4 import ema, rsi, atr, yahoo, telegram, TG_ERRORS, IST

METAL = os.environ.get("SP4_SYMBOL", "SI=F")
FX = os.environ.get("SP4_FX", "USDINR=X")
# MCX Silver Mini price / (COMEX x USDINR x 32.15). Calibrated 3 Dec 2026: Silver Mini Feb Fut 164,180 / 138,438 = 1.186.
# Override with the repo variable SP4_MCX_FACTOR if Groww's price drifts away from the bot's.
_f = (os.environ.get("SP4_MCX_FACTOR") or "").strip()
FACTOR = float(_f) if _f and _f != "1.0" else 1.186
OZ_PER_KG = 32.1507
RSI_MAX = 70
DAY_START = 9 * 60                # MCX opens 9:00 IST
ENTRY_FROM, ENTRY_TO, EXIT_AT = 9 * 60 + 15, 22 * 60 + 30, 23 * 60 + 15
STATUS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "silver", "status.json")

def mins_of(r): return int(r["hm"][:2]) * 60 + int(r["hm"][3:])

def mcx_day(r):
    """Trading day an IST candle belongs to (candles before 9:00 belong to the previous MCX session)."""
    if mins_of(r) >= DAY_START: return r["day"]
    d = dt.date.fromisoformat(r["day"]) - dt.timedelta(days=1)
    return d.isoformat()

def to_rupees(metal, fx):
    """COMEX $/oz candles -> approx Rs/kg candles using the latest USD/INR rate at each candle."""
    fx = sorted(fx, key=lambda r: r["t"]); j, rate, out = 0, None, []
    for r in sorted(metal, key=lambda r: r["t"]):
        while j < len(fx) and fx[j]["t"] <= r["t"]:
            rate = fx[j]["c"]; j += 1
        if rate is None: rate = fx[0]["c"] if fx else None
        if rate is None: continue
        k = rate * OZ_PER_KG * FACTOR
        n = dict(r); n.update(o=r["o"] * k, h=r["h"] * k, l=r["l"] * k, c=r["c"] * k, mday=mcx_day(r))
        out.append(n)
    return out

def analyse(rows, now_ts):
    closes = [r["c"] for r in rows]
    E20, E50, R, A = ema(closes, 20), ema(closes, 50), rsi(closes), atr(rows)
    # VWAP and opening range only from the MCX session (9:00 IST onward)
    vw, day, pv, vv = {}, None, 0.0, 0.0
    orr = {}
    for r in rows:
        if mins_of(r) < DAY_START: continue
        if r["day"] != day: day, pv, vv = r["day"], 0.0, 0.0
        pv += (r["h"] + r["l"] + r["c"]) / 3 * r["v"]; vv += r["v"]
        vw[r["t"]] = pv / vv if vv else None
        if r["hm"] == "09:00": orr[r["day"]] = (r["h"], r["l"])
    events, pb, pr, snap = [], False, False, None
    tr = dict(day=None, dir=0, entry=None, sl=None, tg=None, locked=False)
    for i, r in enumerate(rows):
        if r["t"] + 900 > now_ts: break          # candle still forming
        m = mins_of(r)
        if m < DAY_START or r["wd"] >= 5:         # overnight COMEX candles / weekend: indicators only
            pb = pr = False; continue
        if r["day"] != tr["day"]: tr.update(day=r["day"], dir=0, locked=False)
        c = r["c"]; v = vw.get(r["t"]); o = orr.get(r["day"])
        ok = None not in (E20[i], E50[i], R[i], A[i]) and R[i - 1] is not None and v
        bull = bear = False
        if ok:
            bull = bool(c > E20[i] > E50[i] and 55 < R[i] <= RSI_MAX and R[i] > R[i - 1] and c > v and o and c > o[0])
            bear = bool(c < E20[i] < E50[i] and 100 - RSI_MAX <= R[i] < 45 and R[i] < R[i - 1] and c < v and o and c < o[1])
        exited = False
        if tr["dir"]:
            s = tr["dir"]; res = None
            if (s == 1 and r["l"] <= tr["sl"]) or (s == -1 and r["h"] >= tr["sl"]): res, px = "STOP", tr["sl"]
            elif (s == 1 and r["h"] >= tr["tg"]) or (s == -1 and r["l"] <= tr["tg"]): res, px = "TARGET", tr["tg"]
            elif m >= EXIT_AT: res, px = "TIME", c
            if res:
                pts = s * (px - tr["entry"])
                events.append(dict(id=f'S{r["t"]}-{res}', t=r["t"], day=r["day"], hm=r["hm"], kind=res,
                                   side="CALL" if s == 1 else "PUT", price=round(px), pts=round(pts)))
                if pts <= 0: tr["locked"] = True
                tr["dir"] = 0; exited = True
        window = ENTRY_FROM <= m <= ENTRY_TO
        can = window and tr["dir"] == 0 and not exited and not tr["locked"]
        for side, cond, prev in (("CALL", bull, pb), ("PUT", bear, pr)):
            if can and cond and not prev:
                s = 1 if side == "CALL" else -1; risk = A[i]
                tr.update(dir=s, entry=c, sl=c - s * risk, tg=c + 2 * s * risk)
                events.append(dict(id=f'S{r["t"]}-{side}', t=r["t"], day=r["day"], hm=r["hm"], kind="ENTRY", side=side,
                                   price=round(c), sl=round(tr["sl"]), tg=round(tr["tg"]), atr=round(risk)))
                can = False
        pb, pr = bull, bear
        if ok:
            snap = dict(t=r["t"], day=r["day"], hm=r["hm"], close=round(c), ema20=round(E20[i]), ema50=round(E50[i]),
                        rsi=round(R[i], 1), rsi_rising=R[i] > R[i - 1], atr=round(A[i]),
                        vwap=round(v), or_high=round(o[0]) if o else None, or_low=round(o[1]) if o else None,
                        trend="UP" if c > E20[i] > E50[i] else "DOWN" if c < E20[i] < E50[i] else "MIXED",
                        rsi_state="BULL" if 55 < R[i] <= RSI_MAX and R[i] > R[i - 1] else "BEAR" if 100 - RSI_MAX <= R[i] < 45 and R[i] < R[i - 1] else "STRETCHED" if R[i] > RSI_MAX or R[i] < 100 - RSI_MAX else "NEUTRAL",
                        vwap_state="ABOVE" if c > v else "BELOW",
                        or_state="BROKEN UP" if o and c > o[0] else "BROKEN DOWN" if o and c < o[1] else "INSIDE",
                        in_window=window, dir=tr["dir"], sl=round(tr["sl"]) if tr["dir"] else None,
                        tg=round(tr["tg"]) if tr["dir"] else None, locked=tr["locked"])
    return snap, events

def rs(x): return "₹" + f"{abs(x):,.0f}"

def message(e):
    up = e.get("side") == "CALL"
    if e["kind"] == "ENTRY":
        kind = "CE" if up else "PE"
        return (f'{"🟢" if up else "🔴"} SILVER MINI POWER-4: BUY {e["side"]} ({kind})\n'
                f'All 4 checks met on the {e["hm"]} candle.\n'
                f'On Groww: Silver Mini — buy the {kind} strike nearest to the Silver Mini futures price (ATM), nearest expiry.\n'
                f'Stop if Silver Mini {"falls" if up else "rises"} {rs(e["atr"])}/kg from where you enter · '
                f'target {rs(2 * e["atr"])}/kg {"up" if up else "down"} (1:2)\n'
                f'Option 1:2 rule: stop −25% · target +50% of the premium you pay\n'
                f'Exit by 11:15 PM. (Silver Mini ≈ {rs(e["price"])}/kg, estimated from COMEX × USD/INR — use Groww\'s price for levels.)')
    if e["kind"] == "TARGET":
        return f'✅ SILVER MINI POWER-4: TARGET HIT on {e["side"]} (+{rs(e["pts"])}/kg). Exit your option.'
    if e["kind"] == "STOP":
        return f'⛔ SILVER MINI POWER-4: STOP HIT on {e["side"]} (−{rs(e["pts"])}/kg). Exit now — done for today.'
    return f'⏰ SILVER MINI POWER-4: 11:15 PM exit for {e["side"]} ({"+" if e["pts"] >= 0 else "−"}{rs(e["pts"])}/kg). Exit your option.'

def load_rows():
    return to_rupees(yahoo(METAL), yahoo(FX))

def main():
    now = int(time.time())
    snap, events = analyse(load_rows(), now)
    old = {}
    try: old = json.load(open(STATUS))
    except Exception: pass
    sent = set(old.get("sent_ids", []))
    today = (snap or {}).get("day")
    for e in events:
        if e["day"] == today and e["id"] not in sent and now - (e["t"] + 900) < 45 * 60:
            telegram(message(e)); sent.add(e["id"])
    status = dict(updated=dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"), snapshot=snap,
                  events=[e for e in events if e["day"] == today], sent_ids=sorted(sent)[-200:])
    os.makedirs(os.path.dirname(STATUS), exist_ok=True)
    json.dump(status, open(STATUS, "w"), indent=1)
    print(json.dumps(snap, indent=1))

def demo():
    snap, events = analyse(load_rows(), int(time.time()))
    if not snap:
        telegram("DEMO: no silver data available."); return
    day = snap["day"]; evs = [e for e in events if e["day"] == day]
    nice = dt.datetime.strptime(day, "%Y-%m-%d").strftime("%a %d %b")
    telegram(f"🧪 DEMO — replay of Silver Mini Power-4 alerts for {nice}. Past signals, not live trades.")
    if not evs: telegram(f"DEMO: Silver Mini Power-4 gave no signals on {nice}.")
    for e in evs:
        time.sleep(1); telegram(f"[DEMO {nice} {e['hm']}]\n" + message(e))

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "test":
        telegram("✅ Silver Mini Power-4 is connected. Alerts come here on MCX days, 9:15 AM – 11:15 PM.")
    elif mode == "demo":
        demo()
    else:
        main()
    if TG_ERRORS and mode in ("test", "demo"):
        print("\n".join(TG_ERRORS), file=sys.stderr); sys.exit(1)
