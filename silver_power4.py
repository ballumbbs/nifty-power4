"""
MCX commodity alert bot: Silver Mini, Gold and Crude Oil - EMA 200 + trend-line breakout (15-min).
Runs on GitHub Actions, same Telegram bot as Nifty. (File name kept from the old Silver Power-4 bot.)

15-minute candles, MCX session only (9:00 AM - 11:30 PM IST, like the Groww chart):
  BUY CALL: candle closes above EMA 200 AND closes above a falling trend line (2+ swing highs)
  BUY PUT : candle closes below EMA 200 AND closes below a rising trend line (2+ swing lows)
Alerts 9:15 AM - 11:00 PM. Alerts only. Details in ema200tl.py.

Data: Yahoo has no MCX prices, so each rupee price is estimated from the world futures price x USD/INR
x a unit conversion x a calibration factor (fitted to the Groww MCX futures price). Use Groww's own price
for levels. Not financial advice.
"""
import json, os, sys, time, datetime as dt, importlib, subprocess
import power4, ema200tl
from power4 import yahoo, telegram, TG_ERRORS, IST

FX = os.environ.get("SP4_FX", "USDINR=X")
HERE = os.path.dirname(os.path.abspath(__file__))

def _factor(var, default):
    f = (os.environ.get(var) or "").strip()
    return float(f) if f and f != "1.0" else default

# per commodity: Yahoo symbol, unit conversion from $/unit to the MCX unit, calibration factor
#   factor = MCX futures price / (world price x USDINR x unit); override with the repo variable named in `var`
COMMODITIES = {
    "silver": dict(name="SILVER MINI", short="Silver Mini", symbol="SI=F", unit=32.1507, per="kg",
                   var="SP4_MCX_FACTOR", factor=1.186, note="3 Dec 2026 vs Silver Mini Feb Fut"),
    "gold":   dict(name="GOLD", short="Gold", symbol="GC=F", unit=10 / 31.1035, per="10g",
                   var="MCX_FACTOR_GOLD", factor=1.152, note="18 Dec 2026: Gold Feb Fut 125,216 / 108,736"),
    "crude":  dict(name="CRUDE OIL", short="Crude Oil", symbol="CL=F", unit=1.0, per="bbl",
                   var="MCX_FACTOR_CRUDE", factor=1.007, note="18 Dec 2026: Crude Oil Jan Fut 7,459 / 7,410"),
}
DAY_START = 9 * 60                # MCX opens 9:00 IST
ALERT_FROM, ALERT_TO, DAY_END = 9 * 60 + 15, 23 * 60, 23 * 60 + 30

def mins_of(r): return int(r["hm"][:2]) * 60 + int(r["hm"][3:])

def mcx_day(r):
    if mins_of(r) >= DAY_START: return r["day"]
    return (dt.date.fromisoformat(r["day"]) - dt.timedelta(days=1)).isoformat()

def to_rupees(metal, fx, k_unit):
    """World $/unit candles -> approx Rs per MCX unit using the latest USD/INR rate at each candle."""
    fx = sorted(fx, key=lambda r: r["t"]); j, rate, out = 0, None, []
    for r in sorted(metal, key=lambda r: r["t"]):
        while j < len(fx) and fx[j]["t"] <= r["t"]:
            rate = fx[j]["c"]; j += 1
        if rate is None: rate = fx[0]["c"] if fx else None
        if rate is None: continue
        k = rate * k_unit
        n = dict(r); n.update(o=r["o"] * k, h=r["h"] * k, l=r["l"] * k, c=r["c"] * k)
        out.append(n)
    return out

def load_rows(c, fx=None):
    rows = to_rupees(yahoo(c["symbol"]), fx if fx is not None else yahoo(FX), c["unit"] * _factor(c["var"], c["factor"]))
    # keep only MCX trading hours on weekdays, so EMA 200 matches a Groww MCX chart
    return [r for r in rows if r["wd"] < 5 and DAY_START <= mins_of(r) < DAY_END]

def status_path(key): return os.path.join(HERE, "docs", key, "status.json")

def window(mins, r):
    return ALERT_FROM <= mins <= ALERT_TO

def rs(x): return "₹" + f"{x:,.0f}"

def message(c, e, today):
    up = e["side"] == "CALL"; kind = "CE" if up else "PE"; w = ema200tl.when
    return (f'{"🟢" if up else "🔴"} {c["name"]} · EMA 200 + TREND LINE: BUY {e["side"]} ({kind}, ATM)\n'
            f'{e["hm"]} 15-min candle closed {"above" if up else "below"} EMA 200 and broke the '
            f'{"falling" if up else "rising"} trend line ({e["touches"]} touches: {w(e["p1"], today)} → {w(e["p2"], today)})\n'
            f'On Groww: buy the {c["short"]} {kind} strike nearest to the futures price, nearest expiry.\n'
            f'Idea for a stop: about {rs(abs(e["price"] - e["stop"]))}/{c["per"]} {"below" if up else "above"} the breakout '
            f'(the {"pullback low" if up else "bounce high"})\n'
            f'{c["short"]} ≈ {rs(e["price"])}/{c["per"]} (estimated from world price × USD/INR) · check Groww\'s chart before you enter.')

def run_one(key, c, fx, now, today):
    path = status_path(key)
    snap, events = ema200tl.analyse(load_rows(c, fx), now, window, prefix=key[0].upper())
    old = {}
    try: old = json.load(open(path))
    except Exception: pass
    sent = set(old.get("sent_ids", []))
    if old.get("mode") != "ema200tl":
        telegram(f"🔄 {c['short']} alerts ON: EMA 200 + TREND LINE (15-min, MCX hours).\n"
                 "🟢 BUY CALL: candle closes above EMA 200 and breaks a falling trend line (2+ touches).\n"
                 "🔴 BUY PUT: candle closes below EMA 200 and breaks a rising trend line (2+ touches).\n"
                 "Alerts 9:15 AM – 11:00 PM on MCX days.")
        sent |= {e["id"] for e in events}              # don't replay old breakouts
    for e in events:
        if e["day"] == today and e["id"] not in sent and now - (e["t"] + 900) < 45 * 60:
            telegram(message(c, e, today)); sent.add(e["id"])
    status = dict(mode="ema200tl", commodity=key, updated=dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"), snapshot=snap,
                  events=[e for e in events if e["day"] == (snap or {}).get("day")], sent_ids=sorted(sent)[-300:])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(status, open(path, "w"), indent=1)
    print(key, json.dumps(snap))
    return path

def main():
    importlib.reload(ema200tl)
    now = int(time.time()); today = dt.datetime.now(IST).strftime("%Y-%m-%d")
    fx = yahoo(FX); paths = []
    for key, c in COMMODITIES.items():
        try: paths.append(run_one(key, c, fx, now, today))
        except SystemExit as e: print(key, "skipped:", e, file=sys.stderr)
        except Exception as e: print(key, "failed:", e, file=sys.stderr)
    # stage every commodity's status so the loop's commit picks them up
    subprocess.run(["git", "add", *paths], cwd=HERE, capture_output=True)

def demo():
    now = int(time.time()); fx = yahoo(FX)
    for key, c in COMMODITIES.items():
        _, events = ema200tl.analyse(load_rows(c, fx), now, window, prefix=key[0].upper())
        evs = events[-3:]
        telegram(f"🧪 DEMO — last {len(evs)} {c['short']} EMA 200 + trend-line signals (past, not live).")
        for e in evs:
            time.sleep(1); telegram(f"[DEMO {e['day']}]\n" + message(c, e, e["day"]))

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "test":
        telegram("✅ MCX bot (Silver Mini, Gold, Crude Oil) is connected.")
    elif mode == "demo":
        demo()
    else:
        main()
    if TG_ERRORS and mode in ("test", "demo"):
        print("\n".join(TG_ERRORS), file=sys.stderr); sys.exit(1)
