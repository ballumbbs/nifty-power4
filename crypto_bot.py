"""
Crypto alert bot: Bitcoin and Ethereum - EMA 200 + trend-line breakout (15-min), 24/7.
Same Telegram bot as the Nifty and MCX alerts. Logic in ema200tl.py.

  LONG  / BUY : candle closes above EMA 200 AND closes above a falling trend line (2+ swing highs)
  SHORT / SELL: candle closes below EMA 200 AND closes below a rising trend line (2+ swing lows)

Data: CoinDCX public candles (B-BTC_USDT, B-ETH_USDT - no API key needed).
If CoinDCX can't be reached, falls back to Yahoo (BTC-USD, ETH-USD). Not financial advice.
"""
import json, os, sys, time, subprocess, urllib.request, datetime as dt, importlib
import power4, ema200tl
from power4 import telegram, TG_ERRORS, IST

HERE = os.path.dirname(os.path.abspath(__file__))
COINS = {
    "btc": dict(name="BITCOIN", short="BTC", pair="B-BTC_USDT", yahoo="BTC-USD"),
    "eth": dict(name="ETHEREUM", short="ETH", pair="B-ETH_USDT", yahoo="ETH-USD"),
}

def rows_from(raw):
    out = []
    for c in raw:
        t = int(c["t"]); ist = dt.datetime.fromtimestamp(t, IST)
        out.append(dict(t=t, day=ist.strftime("%Y-%m-%d"), hm=ist.strftime("%H:%M"), wd=ist.weekday(),
                        o=float(c["o"]), h=float(c["h"]), l=float(c["l"]), c=float(c["c"]), v=float(c.get("v") or 0)))
    return sorted(out, key=lambda r: r["t"])

def coindcx(pair):
    url = f"https://public.coindcx.com/market_data/candles?pair={pair}&interval=15m&limit=1000"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for _ in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            rows = rows_from([dict(t=d["time"] // 1000, o=d["open"], h=d["high"], l=d["low"], c=d["close"], v=d.get("volume"))
                              for d in data])
            if len(rows) > 250: return rows
            print("CoinDCX returned too few candles", pair, len(rows), file=sys.stderr)
        except Exception as e:
            print("CoinDCX fetch failed", pair, e, file=sys.stderr)
        time.sleep(5)
    return None

def load_rows(c):
    rows = coindcx(c["pair"])
    if rows: return rows, "CoinDCX"
    return power4.yahoo(c["yahoo"], "30d"), "Yahoo (CoinDCX unreachable)"

def window(mins, r): return True                     # crypto trades 24/7

def usd(x): return "$" + f"{x:,.0f}" if x >= 100 else "$" + f"{x:,.2f}"

def message(c, e, today, src):
    up = e["side"] == "CALL"; w = ema200tl.when
    return (f'{"🟢" if up else "🔴"} {c["name"]} ({c["short"]}) · EMA 200 + TREND LINE: {"BUY / LONG" if up else "SELL / SHORT"}\n'
            f'{e["hm"]} 15-min candle closed at {usd(e["price"])} — {"above" if up else "below"} EMA 200 ({usd(e["ema200"])})\n'
            f'and broke the {"falling" if up else "rising"} trend line ({e["touches"]} touches: '
            f'{w(e["p1"], today)} {usd(e["p1"]["v"])} → {w(e["p2"], today)} {usd(e["p2"]["v"])})\n'
            f'Idea for a stop: {"below" if up else "above"} {usd(e["stop"])} (the {"pullback low" if up else "bounce high"})\n'
            + ("On CoinDCX Go (spot) you can buy. " if up else "On CoinDCX Go (spot) this means sell/exit what you hold; shorting needs futures. ")
            + f'Prices: {c["short"]}/USDT from {src}. Check the chart before you trade.')

def status_path(key): return os.path.join(HERE, "docs", key, "status.json")

def run_one(key, c, now, today):
    path = status_path(key)
    rows, src = load_rows(c)
    snap, events = ema200tl.analyse(rows, now, window, prefix=key.upper() + "-")
    old = {}
    try: old = json.load(open(path))
    except Exception: pass
    sent = set(old.get("sent_ids", []))
    if old.get("mode") != "ema200tl":
        telegram(f"🔄 {c['name']} ({c['short']}) alerts ON: EMA 200 + TREND LINE, 15-min candles, 24/7.\n"
                 "🟢 BUY/LONG: candle closes above EMA 200 and breaks a falling trend line (2+ touches).\n"
                 "🔴 SELL/SHORT: candle closes below EMA 200 and breaks a rising trend line (2+ touches).\n"
                 f"Prices from CoinDCX {c['short']}/USDT.")
        sent |= {e["id"] for e in events}
    for e in events:
        if e["id"] not in sent and now - (e["t"] + 900) < 45 * 60:
            telegram(message(c, e, today, src)); sent.add(e["id"])
    status = dict(mode="ema200tl", coin=key, source=src, updated=dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"),
                  snapshot=snap, events=[e for e in events if e["day"] == (snap or {}).get("day")],
                  sent_ids=sorted(sent)[-300:])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(status, open(path, "w"), indent=1)
    print(key, src, json.dumps(snap))
    return path

def main():
    importlib.reload(ema200tl)
    now = int(time.time()); today = dt.datetime.now(IST).strftime("%Y-%m-%d")
    paths = []
    for key, c in COINS.items():
        try: paths.append(run_one(key, c, now, today))
        except SystemExit as e: print(key, "skipped:", e, file=sys.stderr)
        except Exception as e: print(key, "failed:", e, file=sys.stderr)
    subprocess.run(["git", "add", *paths], cwd=HERE, capture_output=True)

def demo():
    now = int(time.time())
    for key, c in COINS.items():
        rows, src = load_rows(c)
        _, events = ema200tl.analyse(rows, now, window, prefix=key.upper() + "-")
        evs = events[-3:]
        telegram(f"🧪 DEMO — last {len(evs)} {c['short']} EMA 200 + trend-line signals (past, not live).")
        for e in evs:
            time.sleep(1); telegram(f"[DEMO {e['day']}]\n" + message(c, e, e["day"], src))

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "test":
        telegram("✅ Crypto bot (BTC, ETH) is connected.")
    elif mode == "demo":
        demo()
    else:
        main()
    if TG_ERRORS and mode in ("test", "demo"):
        print("\n".join(TG_ERRORS), file=sys.stderr); sys.exit(1)
