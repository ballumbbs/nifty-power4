"""
Backtest of the EMA 200 + trend-line alerts (ema200tl.py) on past 15-min candles.
Runs on GitHub Actions (backtest.yml) and writes backtests/<name>.md + .json.

Each alert is scored with a simple rule (alerts themselves don't say when to exit):
  entry  = close of the breakout candle
  stop   = the alert's stop idea (pullback low / bounce high)
  target = RR x that risk (default 1:2; 3rd argument changes it, e.g. 3 for 1:3)
  if both are touched in the same candle, count it as a stop (worst case)
  no hit -> exit at the time limit (MCX: 11:15 PM that day; crypto: after 24 hours)
Usage: python backtest.py [days=30] [names=crude,btc] [rr=2]   names: crude, gold, silver, btc, eth, nifty
"""
import json, os, sys, time, urllib.request, datetime as dt
import power4, ema200tl, silver_power4 as mcx, crypto_bot as cb

IST = power4.IST
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "backtests")
RR = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0


def coindcx_history(pair, days):
    """Page back through CoinDCX 15-min candles (1,000 per call) until `days` + EMA warm-up are covered."""
    need_from = int(time.time()) - (days + 12) * 86400
    rows, end = {}, int(time.time() * 1000)
    for _ in range(12):
        url = f"https://public.coindcx.com/market_data/candles?pair={pair}&interval=15m&limit=1000&endTime={end}"
        try:
            data = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30))
        except Exception as e:
            print("CoinDCX page failed", e, file=sys.stderr); break
        if not data: break
        for d in data: rows[d["time"] // 1000] = d
        oldest = min(d["time"] for d in data)
        if oldest // 1000 <= need_from or oldest >= end: break
        end = oldest - 1
        time.sleep(0.5)
    out = cb.rows_from([dict(t=t, o=d["open"], h=d["high"], l=d["low"], c=d["close"], v=d.get("volume")) for t, d in rows.items()])
    return out


def score(rows, events, time_exit):
    idx = {r["t"]: i for i, r in enumerate(rows)}
    trades = []
    for e in events:
        if e["kind"] != "ENTRY": continue
        i = idx[e["t"]]; s = 1 if e["side"] == "CALL" else -1
        entry = rows[i]["c"]; stop = e["stop"]; risk = abs(entry - stop)
        if risk <= 0: continue
        tgt = entry + RR * s * risk
        res, px, ex = None, None, None
        for k in range(i + 1, len(rows)):
            r = rows[k]
            hit_stop = r["l"] <= stop if s == 1 else r["h"] >= stop
            hit_tgt = r["h"] >= tgt if s == 1 else r["l"] <= tgt
            if hit_stop: res, px, ex = "STOP", stop, r; break
            if hit_tgt: res, px, ex = "TARGET", tgt, r; break
            if time_exit(rows[i], r, k - i): res, px, ex = "TIME", r["c"], r; break
        if res is None:
            res, px, ex = "OPEN", rows[-1]["c"], rows[-1]
        pnl = s * (px - entry)
        trades.append(dict(day=e["day"], hm=e["hm"], side=e["side"], entry=round(entry, 2), stop=round(stop, 2),
                           target=round(tgt, 2), risk=round(risk, 2), risk_pct=round(risk / entry * 100, 2),
                           result=res, exit=round(px, 2), exit_at=f'{ex["day"]} {ex["hm"]}', pnl=round(pnl, 2),
                           r=round(pnl / risk, 2), touches=e["touches"]))
    return trades


def summary(trades):
    done = [t for t in trades if t["result"] != "OPEN"]
    n = len(done); w = [t for t in done if t["pnl"] > 0]
    tot_r = sum(t["r"] for t in done)
    return dict(alerts=len(trades), closed=n, wins=len(w), win_pct=round(len(w) / n * 100) if n else 0,
                targets=sum(t["result"] == "TARGET" for t in done), stops=sum(t["result"] == "STOP" for t in done),
                time_exits=sum(t["result"] == "TIME" for t in done), total_r=round(tot_r, 1),
                avg_r=round(tot_r / n, 2) if n else 0, total_pts=round(sum(t["pnl"] for t in done), 1),
                calls=sum(t["side"] == "CALL" for t in done), puts=sum(t["side"] == "PUT" for t in done),
                median_risk_pct=sorted(t["risk_pct"] for t in done)[n // 2] if n else 0)


def run(name, rows, window, time_exit, days, unit, source):
    now = int(time.time())
    _, events = ema200tl.analyse(rows, now, window, prefix=name)
    since = (dt.datetime.now(IST) - dt.timedelta(days=days)).strftime("%Y-%m-%d")
    events = [e for e in events if e["day"] >= since]
    trades = score(rows, events, time_exit)
    s = summary(trades)
    first = rows[0]["day"] if rows else "?"
    md = [f"# {name}: EMA 200 + trend-line backtest, last {days} days (since {since})", "",
          f"Data: {source}, {len(rows)} candles from {first}. Exit rule: stop = alert's stop idea, target = 2 × risk, "
          f"same-candle hit counts as stop. Prices in {unit}.", "",
          f"**{s['alerts']} alerts · {s['closed']} closed · {s['wins']} wins ({s['win_pct']}%) · "
          f"{s['targets']} targets / {s['stops']} stops / {s['time_exits']} time exits · total {s['total_r']:+} R "
          f"(avg {s['avg_r']:+} R per trade) · {s['total_pts']:+} {unit}**", "",
          "| Date | Time | Side | Entry | Stop | Target | Risk % | Result | Exit at | P/L | R |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for t in trades:
        md.append(f"| {t['day']} | {t['hm']} | {t['side']} | {t['entry']:,} | {t['stop']:,} | {t['target']:,} | {t['risk_pct']} | "
                  f"{t['result']} | {t['exit_at']} | {t['pnl']:+,} | {t['r']:+} |")
    os.makedirs(OUT, exist_ok=True)
    tag = name if RR == 2 else f"{name}_rr{RR:g}"
    md[0] = md[0].replace("backtest,", f"backtest (1:{RR:g}),")
    md[2] = md[2].replace("target = 2 × risk", f"target = {RR:g} × risk")
    open(os.path.join(OUT, f"{tag}.md"), "w").write("\n".join(md) + "\n")
    json.dump(dict(rr=RR, summary=s, trades=trades, source=source, since=since, candles=len(rows)),
              open(os.path.join(OUT, f"{tag}.json"), "w"), indent=1)
    print("\n".join(md[:5]))


MCX_NOTE = {"crude": ("₹/bbl", "Yahoo CL=F × USDINR=X (≈ MCX Crude Oil)"), "gold": ("₹/10g", "Yahoo GC=F × USDINR=X (≈ MCX Gold)"),
            "silver": ("₹/kg", "Yahoo SI=F × USDINR=X (≈ MCX Silver Mini)")}
CRYPTO = {"btc": ("B-BTC_USDT", "BTC-USD"), "eth": ("B-ETH_USDT", "ETH-USD")}


def main():
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    names = (sys.argv[2] if len(sys.argv) > 2 else "crude,btc").split(",")
    mcx_exit = lambda e, r, n: r["day"] != e["day"] or mcx.mins_of(r) >= 23 * 60 + 15
    for name in names:
        name = name.strip().lower()
        if name in MCX_NOTE:
            c = mcx.COMMODITIES[name]; unit, src = MCX_NOTE[name]
            f = mcx._factor(c["var"], c["factor"])
            run(name, mcx.load_rows(c), mcx.window, mcx_exit, days, unit, f"{src} × {f}, MCX hours only")
        elif name in CRYPTO:
            pair, yh = CRYPTO[name]
            rows = coindcx_history(pair, days); src = f"CoinDCX {pair}"
            if len(rows) < (days + 3) * 96:
                print("CoinDCX history too short", len(rows), f"- using Yahoo {yh}", file=sys.stderr)
                rows = power4.yahoo(yh, "59d"); src = f"Yahoo {yh} (CoinDCX gives only ~10 days of history)"
            run(name, rows, cb.window, lambda e, r, n: n >= 96, days, "USD", src)
        elif name == "nifty":
            nifty_exit = lambda e, r, n: r["day"] != e["day"] or r["hm"] >= "15:15"
            run(name, power4.yahoo(power4.INDEX, "59d"), power4.window, nifty_exit, days, "Nifty points", "Yahoo ^NSEI")


if __name__ == "__main__":
    main()
