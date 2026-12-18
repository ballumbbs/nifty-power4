"""
MCX Silver Mini EMA 200 + trend-line alert bot (GitHub Actions, same Telegram bot as Nifty).
Replaces Silver Power-4 (removed 18 Dec 2026).

15-minute candles, MCX session only (9:00 AM - 11:30 PM IST, like the Groww chart):
  BUY CALL: candle closes above EMA 200 AND closes above a falling trend line (2+ swing highs)
  BUY PUT : candle closes below EMA 200 AND closes below a rising trend line (2+ swing lows)
Alerts 9:15 AM - 11:00 PM. Alerts only. Details in ema200tl.py.

Data: Yahoo has no MCX prices, so the bot builds a rupee silver price from COMEX silver futures (SI=F)
x USD/INR (USDINR=X) x 32.1507 oz/kg x a calibration factor. Use Groww's own price for levels.
Not financial advice.
"""
import json, os, sys, time, datetime as dt, importlib
import power4, ema200tl
from power4 import yahoo, telegram, TG_ERRORS, IST

METAL = os.environ.get("SP4_SYMBOL", "SI=F")
FX = os.environ.get("SP4_FX", "USDINR=X")
# MCX Silver Mini price / (COMEX x USDINR x 32.15). Calibrated 3 Dec 2026: Silver Mini Feb Fut 164,180 / 138,438 = 1.186.
# Override with the repo variable SP4_MCX_FACTOR if Groww's price drifts away from the bot's.
_f = (os.environ.get("SP4_MCX_FACTOR") or "").strip()
FACTOR = float(_f) if _f and _f != "1.0" else 1.186
OZ_PER_KG = 32.1507
DAY_START = 9 * 60                # MCX opens 9:00 IST
ALERT_FROM, ALERT_TO, DAY_END = 9 * 60 + 15, 23 * 60, 23 * 60 + 30
STATUS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "silver", "status.json")

def mins_of(r): return int(r["hm"][:2]) * 60 + int(r["hm"][3:])

def mcx_day(r):
    if mins_of(r) >= DAY_START: return r["day"]
    return (dt.date.fromisoformat(r["day"]) - dt.timedelta(days=1)).isoformat()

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

def load_rows():
    rows = to_rupees(yahoo(METAL), yahoo(FX))
    # keep only MCX trading hours on weekdays, so EMA 200 matches a Groww MCX chart
    return [r for r in rows if r["wd"] < 5 and DAY_START <= mins_of(r) < DAY_END]

def window(mins, r):
    return ALERT_FROM <= mins <= ALERT_TO

def rs(x): return "₹" + f"{x:,.0f}"

def message(e, today):
    up = e["side"] == "CALL"; kind = "CE" if up else "PE"; w = ema200tl.when
    return (f'{"🟢" if up else "🔴"} SILVER MINI · EMA 200 + TREND LINE: BUY {e["side"]} ({kind}, ATM)\n'
            f'{e["hm"]} 15-min candle closed {"above" if up else "below"} EMA 200 and broke the '
            f'{"falling" if up else "rising"} trend line ({e["touches"]} touches: {w(e["p1"], today)} → {w(e["p2"], today)})\n'
            f'On Groww: buy the Silver Mini {kind} strike nearest to the futures price, nearest expiry.\n'
            f'Idea for a stop: about {rs(abs(e["price"] - e["stop"]))}/kg {"below" if up else "above"} the breakout '
            f'(the {"pullback low" if up else "bounce high"})\n'
            f'Silver Mini ≈ {rs(e["price"])}/kg (estimated from COMEX × USD/INR) · check Groww\'s chart before you enter.')

def main():
    importlib.reload(ema200tl)
    now = int(time.time())
    snap, events = ema200tl.analyse(load_rows(), now, window, prefix="S")
    old = {}
    try: old = json.load(open(STATUS))
    except Exception: pass
    sent = set(old.get("sent_ids", []))
    today = dt.datetime.now(IST).strftime("%Y-%m-%d")
    if old.get("mode") != "ema200tl":
        telegram("🔄 Silver Mini bot switched to EMA 200 + TREND LINE (15-min). Power-4 is off.\n"
                 "🟢 BUY CALL: candle closes above EMA 200 and breaks a falling trend line (2+ touches).\n"
                 "🔴 BUY PUT: candle closes below EMA 200 and breaks a rising trend line (2+ touches).\n"
                 "Alerts 9:15 AM – 11:00 PM on MCX days.")
        sent |= {e["id"] for e in events}
    for e in events:
        if e["day"] == today and e["id"] not in sent and now - (e["t"] + 900) < 45 * 60:
            telegram(message(e, today)); sent.add(e["id"])
    status = dict(mode="ema200tl", updated=dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"), snapshot=snap,
                  events=[e for e in events if e["day"] == (snap or {}).get("day")], sent_ids=sorted(sent)[-300:])
    os.makedirs(os.path.dirname(STATUS), exist_ok=True)
    json.dump(status, open(STATUS, "w"), indent=1)
    print(json.dumps(snap, indent=1))

def demo():
    snap, events = ema200tl.analyse(load_rows(), int(time.time()), window, prefix="S")
    evs = events[-5:]
    telegram(f"🧪 DEMO — last {len(evs)} Silver Mini EMA 200 + trend-line signals (past, not live).")
    for e in evs:
        time.sleep(1); telegram(f"[DEMO {e['day']}]\n" + message(e, e["day"]))

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "test":
        telegram("✅ Silver Mini EMA 200 + trend-line bot is connected.")
    elif mode == "demo":
        demo()
    else:
        main()
    if TG_ERRORS and mode in ("test", "demo"):
        print("\n".join(TG_ERRORS), file=sys.stderr); sys.exit(1)
