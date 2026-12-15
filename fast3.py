"""
Nifty FAST-3 alert bot (5-minute candles) - runs alongside Power-4, same Telegram bot.

Built to catch the move early. Fires on a CLOSED 5-min candle when:
  1. TRIGGER - Nifty closes through a key level it was on the other side of one candle ago:
       opening-range high/low (9:15-9:30), previous day high/low, or a round 100 (24,500, 24,600 ...)
     or NIFTYBEES crosses its VWAP.
  2. VOLUME  - NIFTYBEES volume on that candle >= 2x its average at the same time of day
               over the previous 5 sessions (Nifty index itself has no volume).
  3. VWAP    - NIFTYBEES is on the trade's side of its VWAP.
  Filter     - Nifty close on the trade's side of EMA 9, and the candle closes in that direction.

Entries 9:30-11:30 and 13:30-14:30 (lunch skipped; nothing after 1 PM on expiry day).
Stop 1.5 x ATR14(5m), target 3 x ATR (1:2), exit 3:15 PM.
Max 3 trades a day; 2 losing trades end the day. One trade open at a time.

Every closed Fast-3 and Power-4 trade is logged so the two can be compared
(weekly Telegram scorecard on Friday after 3:20 PM, and `python fast3.py backtest`).
Not financial advice - paper-trade first.
"""
import json, os, sys, time, urllib.request, urllib.parse, datetime as dt
import power4

IST = power4.IST
INDEX, BEES = power4.INDEX, power4.VOLSYM
BAR = 300                      # 5 minutes
VOL_X = float(os.environ.get("F3_VOL_X", "2.0"))
STOP_ATR, TGT_ATR = 1.5, 3.0
MAX_TRADES, MAX_LOSSES = 3, 2
WINDOWS = ((9 * 60 + 30, 11 * 60 + 30), (13 * 60 + 30, 14 * 60 + 30))

# ---------------- data ----------------
def yahoo(symbol, rng="10d"):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(symbol)
           + f"?interval=5m&range={rng}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for _ in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                res = json.load(r)["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            out = []
            for i, t in enumerate(res["timestamp"]):
                o, h, l, c, v = q["open"][i], q["high"][i], q["low"][i], q["close"][i], q["volume"][i]
                if None in (o, h, l, c):
                    continue
                ist = dt.datetime.fromtimestamp(t, IST)
                if not (9 * 60 + 15 <= ist.hour * 60 + ist.minute <= 15 * 60 + 25):
                    continue
                out.append(dict(t=int(t), day=ist.strftime("%Y-%m-%d"), hm=ist.strftime("%H:%M"),
                                wd=ist.weekday(), o=o, h=h, l=l, c=c, v=v or 0))
            return out
        except Exception as e:
            print("fetch failed", symbol, e, file=sys.stderr); time.sleep(5)
    raise SystemExit("Could not fetch " + symbol)

# ---------------- indicators ----------------
def relvol(rows, days=5):
    """Volume / average volume at the same time of day over the previous `days` sessions."""
    hist, out = {}, []
    for r in rows:
        prev = [v for d, v in hist.get(r["hm"], []) if d != r["day"]][-days:]
        avg = sum(prev) / len(prev) if len(prev) >= 3 else None
        out.append(r["v"] / avg if avg else None)
        hist.setdefault(r["hm"], []).append((r["day"], r["v"]))
    return out

def day_levels(idx):
    """Opening range (9:15-9:30) and previous-day high/low for each day."""
    hl, orr = {}, {}
    for r in idx:
        h, l = hl.get(r["day"], (r["h"], r["l"]))
        hl[r["day"]] = (max(h, r["h"]), min(l, r["l"]))
        if r["hm"] < "09:30":
            h, l = orr.get(r["day"], (r["h"], r["l"]))
            orr[r["day"]] = (max(h, r["h"]), min(l, r["l"]))
    days = sorted(hl)
    pdl = {days[k]: hl[days[k - 1]] for k in range(1, len(days))}
    return orr, pdl

def crossed(p, c, levels):
    """Levels the close moved through since the previous close: (up, down)."""
    up = [(n, L) for n, L in levels if L is not None and p <= L < c]
    dn = [(n, L) for n, L in levels if L is not None and p >= L > c]
    return up, dn

# ---------------- strategy ----------------
def analyse(idx, bees, now_ts):
    closes = [r["c"] for r in idx]
    E9, A = power4.ema(closes, 9), power4.atr(idx)
    V = power4.vwap_map(bees)
    RV = dict(zip((b["t"] for b in bees), relvol(bees)))
    orr, pdl = day_levels(idx)
    events, snap = [], None
    st = dict(day=None, dir=0, n=0, losses=0)
    prevV = None
    for i, r in enumerate(idx):
        if r["t"] + BAR > now_ts:
            break
        if r["day"] != st["day"]:
            st.update(day=r["day"], dir=0, n=0, losses=0)
        c = r["c"]; mins = int(r["hm"][:2]) * 60 + int(r["hm"][3:])
        vv, rv = V.get(r["t"]), RV.get(r["t"])
        first = i == 0 or idx[i - 1]["day"] != r["day"]

        # ---- exits for an open trade ----
        exited = False
        if st["dir"]:
            s = st["dir"]; res = None
            if (s == 1 and r["l"] <= st["sl"]) or (s == -1 and r["h"] >= st["sl"]): res, px = "STOP", st["sl"]
            elif (s == 1 and r["h"] >= st["tg"]) or (s == -1 and r["l"] <= st["tg"]): res, px = "TARGET", st["tg"]
            elif mins >= 15 * 60 + 15: res, px = "TIME", c
            if res:
                pts = s * (px - st["entry"])
                events.append(dict(id=f'F3-{r["t"]}-{res}', t=r["t"], day=r["day"], hm=r["hm"], kind=res,
                                   side="CALL" if s == 1 else "PUT", price=round(px, 1), pts=round(pts, 1),
                                   entry=round(st["entry"], 1), entry_hm=st["hm"]))
                if pts <= 0: st["losses"] += 1
                st["dir"] = 0; exited = True

        # ---- signal ----
        up = dn = []; bull = bear = False
        ok = not first and E9[i] is not None and A[i] is not None and vv and vv[1]
        if ok:
            p = idx[i - 1]["c"]
            o = orr.get(r["day"]) if mins >= 9 * 60 + 30 else None
            pd = pdl.get(r["day"])
            lv = [("opening-range high", o and o[0]), ("opening-range low", o and o[1]),
                  ("previous-day high", pd and pd[0]), ("previous-day low", pd and pd[1])]
            lo, hi = sorted((p, c))
            lv += [("round number", k * 100) for k in range(int(lo // 100), int(hi // 100) + 2)]
            up, dn = crossed(p, c, lv)
            if prevV and prevV[1]:
                if prevV[0] <= prevV[1] and vv[0] > vv[1]: up = up + [("NIFTYBEES VWAP", None)]
                if prevV[0] >= prevV[1] and vv[0] < vv[1]: dn = dn + [("NIFTYBEES VWAP", None)]
            spike = rv is not None and rv >= VOL_X
            bull = bool(up) and spike and vv[0] > vv[1] and c > E9[i] and c > r["o"]
            bear = bool(dn) and spike and vv[0] < vv[1] and c < E9[i] and c < r["o"]
        prevV = vv if vv and vv[1] else prevV if not first else None

        expiry = r["wd"] == power4.EXPIRY_WEEKDAY
        window = any(a <= mins <= b for a, b in WINDOWS) and not (expiry and mins >= 13 * 60)
        can = (window and not st["dir"] and not exited and st["n"] < MAX_TRADES and st["losses"] < MAX_LOSSES)
        if can and (bull or bear):
            s = 1 if bull else -1; risk = A[i]
            why = up if bull else dn
            st.update(dir=s, entry=c, hm=r["hm"], sl=c - s * STOP_ATR * risk, tg=c + s * TGT_ATR * risk, n=st["n"] + 1)
            events.append(dict(id=f'F3-{r["t"]}-{"CALL" if bull else "PUT"}', t=r["t"], day=r["day"], hm=r["hm"],
                               kind="ENTRY", side="CALL" if bull else "PUT", price=round(c, 1),
                               strike=int(round(c / 50) * 50), sl=round(st["sl"]), tg=round(st["tg"]),
                               atr=round(risk, 1), rv=round(rv, 1),
                               why=[n if L is None else f"{n} {L:,.0f}" for n, L in why]))
        if ok:
            snap = dict(t=r["t"], day=r["day"], hm=r["hm"], close=round(c, 2), ema9=round(E9[i], 2),
                        atr=round(A[i], 1), relvol=round(rv, 2) if rv else None,
                        bees=round(vv[0], 2), bees_vwap=round(vv[1], 2),
                        vwap_state="ABOVE" if vv[0] > vv[1] else "BELOW",
                        ema_state="ABOVE" if c > E9[i] else "BELOW",
                        in_window=window, dir=st["dir"], trades=st["n"], losses=st["losses"],
                        sl=round(st["sl"]) if st["dir"] else None, tg=round(st["tg"]) if st["dir"] else None)
    return snap, events

# ---------------- messages ----------------
def message(e):
    up = e["side"] == "CALL"
    if e["kind"] == "ENTRY":
        kind = "CE" if up else "PE"
        return (f'⚡ FAST-3: BUY NIFTY {e["strike"]:,} {kind} (ATM)\n'
                f'{e["hm"]} 5-min candle closed {"above" if up else "below"}: {", ".join(e["why"])}\n'
                f'Volume {e["rv"]}× normal · NIFTYBEES {"above" if up else "below"} VWAP · Nifty {e["price"]:,} {"above" if up else "below"} EMA 9\n'
                f'Stop if Nifty {"falls to" if up else "rises to"} {e["sl"]:,} · target {e["tg"]:,}\n'
                f'Option 1:2 rule: stop −25% · target +50% of the premium\n'
                f'Exit by 3:15 PM · {power4.expiry_hint()}\n'
                f'Fast signal: check the chart before you enter.')
    if e["kind"] == "TARGET":
        return f'✅ FAST-3: TARGET HIT on {e["side"]} at {e["price"]:,} (+{e["pts"]} pts). Exit your option.'
    if e["kind"] == "STOP":
        return f'⛔ FAST-3: STOP HIT on {e["side"]} at {e["price"]:,} ({e["pts"]} pts). Exit now.'
    return f'⏰ FAST-3: 3:15 PM exit for {e["side"]} at {e["price"]:,} ({e["pts"]:+} pts). Exit your option.'

def score(trades):
    n = len(trades); w = sum(1 for t in trades if t["pts"] > 0); tot = sum(t["pts"] for t in trades)
    if not n: return "no trades"
    return f"{n} trades · {w} wins ({w*100//n}%) · {tot:+.0f} Nifty pts · avg {tot/n:+.1f}"

def closed(events):
    return [dict(id=e["id"], day=e["day"], hm=e["hm"], side=e["side"], kind=e["kind"], pts=e["pts"])
            for e in events if e["kind"] in ("STOP", "TARGET", "TIME")]

# ---------------- live run (called from power4.main every 5 minutes) ----------------
def run(now, state, p4_events):
    state = dict(state or {})
    sent = set(state.get("sent_ids", []))
    hist = {h["id"]: h for h in state.get("history", [])}
    p4 = {h["id"]: h for h in state.get("p4_history", [])}
    today = dt.datetime.now(IST).strftime("%Y-%m-%d")

    if not state.get("announced"):
        power4.telegram("⚡ FAST-3 alerts are ON (alongside Power-4).\n"
                        "5-min candles: key-level break or VWAP cross + 2× volume + EMA 9 direction.\n"
                        "Entries 9:30–11:30 and 1:30–2:30 · stop 1.5×ATR · target 3×ATR · max 3 trades, 2 losses end the day.\n"
                        "Fast signals mean more false breakouts, so paper-trade it first. Weekly Fast-3 vs Power-4 scorecard on Fridays.")
        state["announced"] = True

    idx, bees = yahoo(INDEX), yahoo(BEES)
    snap, events = analyse(idx, bees, now)
    for e in events:
        if e["day"] == today and e["id"] not in sent and now - (e["t"] + BAR) < 15 * 60:
            power4.telegram(message(e)); sent.add(e["id"])
    for h in closed(events): hist[h["id"]] = h
    for h in closed(p4_events or []): p4[h["id"]] = h

    # weekly scorecard: Friday after 15:20, once per week
    t = dt.datetime.now(IST)
    week = t.strftime("%G-W%V")
    if t.weekday() == 4 and t.hour * 60 + t.minute >= 15 * 60 + 20 and state.get("last_weekly") != week:
        since = (t - dt.timedelta(days=6)).strftime("%Y-%m-%d")
        f = [h for h in hist.values() if h["day"] >= since]
        q = [h for h in p4.values() if h["day"] >= since]
        power4.telegram(f"📊 WEEKLY SCORECARD (paper, Nifty points)\n"
                        f"⚡ Fast-3: {score(f)}\n🟢 Power-4: {score(q)}\n"
                        f"Since start — Fast-3: {score(list(hist.values()))} · Power-4: {score(list(p4.values()))}")
        state["last_weekly"] = week

    state.update(updated=t.strftime("%Y-%m-%d %H:%M IST"), snapshot=snap,
                 events=[e for e in events if e["day"] == (snap or {}).get("day")],
                 sent_ids=sorted(sent)[-300:],
                 history=sorted(hist.values(), key=lambda h: h["id"])[-400:],
                 p4_history=sorted(p4.values(), key=lambda h: h["id"])[-400:])
    return state

# ---------------- backtest ----------------
def backtest(days="30d", send=True):
    now = int(time.time())
    idx, bees = yahoo(INDEX, days), yahoo(BEES, days)
    _, ev = analyse(idx, bees, now)
    f = closed(ev)
    _, ev4 = power4.analyse(power4.yahoo(INDEX, days), power4.yahoo(BEES, days), now)
    q = closed(ev4)
    first = idx[0]["day"] if idx else "?"
    lines = [f"🧪 BACKTEST since {first} (Yahoo data, paper, Nifty points)",
             f"⚡ Fast-3: {score(f)}", f"🟢 Power-4: {score(q)}"]
    print("\n".join(lines))
    for name, evs in (("FAST-3", ev), ("POWER-4", ev4)):
        print(f"\n--- {name} trades ---")
        for e in evs:
            if e["kind"] == "ENTRY": print(e["day"], e["hm"], "ENTRY", e["side"], e["price"], e.get("why", ""))
            else: print(e["day"], e["hm"], e["kind"], e["side"], e["price"], f'{e["pts"]:+}')
    if send:
        power4.telegram("\n".join(lines[:3]) + "\nPast data only. Results change a lot week to week; use it as a rough guide.")

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "backtest":
        backtest(sys.argv[2] if len(sys.argv) > 2 else "30d")
    if power4.TG_ERRORS:
        print("\n".join(power4.TG_ERRORS), file=sys.stderr); sys.exit(1)
