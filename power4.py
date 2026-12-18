"""
Nifty EMA 200 + trend-line alert bot (runs on GitHub Actions, sends Telegram alerts).
Replaces Power-4 and Fast-3 (removed 18 Dec 2026).

15-minute candles, Nifty 50:
  BUY CALL: candle closes above EMA 200 AND closes above a falling trend line (2+ swing highs)
  BUY PUT : candle closes below EMA 200 AND closes below a rising trend line (2+ swing lows)
Alerts 9:30 AM - 3:00 PM. Alerts only: no stop/target tracking. Details in ema200tl.py.
Writes docs/status.json for the GitHub Pages site. Not financial advice.
"""
import json, os, sys, time, urllib.request, urllib.parse, urllib.error, datetime as dt
import importlib, ema200tl

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
INDEX = os.environ.get("P4_INDEX", "^NSEI")          # Nifty 50 (Yahoo Finance)
EXPIRY_WEEKDAY = int(os.environ.get("P4_EXPIRY_WEEKDAY", "1"))  # 0=Mon,1=Tue...
STATUS = os.path.join(os.path.dirname(__file__), "docs", "status.json")

# ---------------- data ----------------
def yahoo(symbol, rng="59d"):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(symbol) + f"?interval=15m&range={rng}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                j = json.load(r)
            res = j["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            out = []
            for i, t in enumerate(res["timestamp"]):
                o, h, l, c, v = q["open"][i], q["high"][i], q["low"][i], q["close"][i], q["volume"][i]
                if None in (o, h, l, c):
                    continue
                ist = dt.datetime.fromtimestamp(t, IST)
                out.append(dict(t=int(t), day=ist.strftime("%Y-%m-%d"), hm=ist.strftime("%H:%M"),
                                wd=ist.weekday(), o=o, h=h, l=l, c=c, v=v or 0))
            return out
        except Exception as e:
            print("fetch failed", symbol, e, file=sys.stderr); time.sleep(5)
    raise SystemExit("Could not fetch " + symbol)

# ---------------- notify ----------------
TG_ERRORS = []

def telegram(text):
    tok = (os.environ.get("TELEGRAM_TOKEN") or "").strip()
    chat = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if tok.lower().startswith("bot") and ":" in tok[3:]:
        tok = tok[3:]                       # people sometimes paste "bot123:ABC"
    if not tok or not chat:
        msg = "TELEGRAM NOT CONFIGURED: secret " + ("TELEGRAM_TOKEN" if not tok else "TELEGRAM_CHAT_ID") + " is missing or empty."
        print(msg); TG_ERRORS.append(msg); return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    try:
        urllib.request.urlopen("https://api.telegram.org/bot" + tok + "/sendMessage", data=data, timeout=20).read()
        print("Telegram message sent to chat", chat[:3] + "***")
        return True
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="ignore")
        hint = ""
        if e.code == 401 or e.code == 404: hint = " -> TELEGRAM_TOKEN is wrong. Copy it again from @BotFather (/mybots -> API Token)."
        elif "chat not found" in body: hint = " -> TELEGRAM_CHAT_ID is wrong, or you haven't pressed Start in your bot."
        elif "blocked" in body: hint = " -> You blocked the bot. Unblock it in Telegram."
        msg = f"TELEGRAM ERROR {e.code}: {body}{hint}"
    except Exception as e:
        msg = f"TELEGRAM ERROR: {e}"
    print(msg, file=sys.stderr); TG_ERRORS.append(msg); return False



def expiry_hint():
    wd = dt.datetime.now(IST).weekday()
    return "next week's expiry (Mon/Tue rule)" if wd in (0, 1) else "this week's expiry"

def window(mins, r):
    return 9 * 60 + 30 <= mins <= 15 * 60

def message(e, today):
    up = e["side"] == "CALL"; kind = "CE" if up else "PE"
    strike = int(round(e["price"] / 50) * 50)
    w = ema200tl.when
    return (f'{"🟢" if up else "🔴"} EMA 200 + TREND LINE: BUY NIFTY {strike:,} {kind} (ATM)\n'
            f'{e["hm"]} 15-min candle closed at {e["price"]:,} — {"above" if up else "below"} EMA 200 ({e["ema200"]:,})\n'
            f'and broke the {"falling" if up else "rising"} trend line ({e["touches"]} touches: '
            f'{w(e["p1"], today)} {e["p1"]["v"]:,} → {w(e["p2"], today)} {e["p2"]["v"]:,}; line now {e["line"]:,})\n'
            f'Idea for a stop: Nifty {"below" if up else "above"} {e["stop"]:,} (the {"pullback low" if up else "bounce high"})\n'
            f'Exit by 3:15 PM · {expiry_hint()} · check the chart before you enter.')

def main():
    importlib.reload(ema200tl)
    now = int(time.time())
    snap, events = ema200tl.analyse(yahoo(INDEX), now, window)
    old = {}
    try: old = json.load(open(STATUS))
    except Exception: pass
    sent = set(old.get("sent_ids", []))
    today = dt.datetime.now(IST).strftime("%Y-%m-%d")
    if old.get("mode") != "ema200tl":
        telegram("🔄 Nifty bot switched to EMA 200 + TREND LINE (15-min). Power-4 and Fast-3 are off.\n"
                 "🟢 BUY CALL: candle closes above EMA 200 and breaks a falling trend line (2+ touches).\n"
                 "🔴 BUY PUT: candle closes below EMA 200 and breaks a rising trend line (2+ touches).\n"
                 "Alerts 9:30 AM – 3:00 PM.")
        sent |= {e["id"] for e in events}              # don't replay old breakouts
    for e in events:
        if e["day"] == today and e["id"] not in sent and now - (e["t"] + 900) < 45 * 60:
            telegram(message(e, today)); sent.add(e["id"])
    status = dict(mode="ema200tl", updated=dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"), snapshot=snap,
                  events=[e for e in events if e["day"] == (snap or {}).get("day")], sent_ids=sorted(sent)[-300:])
    os.makedirs(os.path.dirname(STATUS), exist_ok=True)
    json.dump(status, open(STATUS, "w"), indent=1)
    print(json.dumps(snap, indent=1))

def demo():
    """Replay recent EMA 200 + trend-line alerts as Telegram messages (does not change status)."""
    snap, events = ema200tl.analyse(yahoo(INDEX), int(time.time()), window)
    evs = events[-5:]
    telegram(f"🧪 DEMO — last {len(evs)} Nifty EMA 200 + trend-line signals (past, not live).")
    for e in evs:
        time.sleep(1); telegram(f"[DEMO {e['day']}]\n" + message(e, e["day"]))

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "test":
        telegram("✅ Nifty EMA 200 + trend-line bot is connected.")
    elif mode == "demo":
        demo()
    else:
        main()
    if TG_ERRORS and mode in ("test", "demo"):
        print("\n".join(TG_ERRORS), file=sys.stderr)
        sys.exit(1)
