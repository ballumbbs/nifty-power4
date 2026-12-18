"""
EMA 200 + trend-line breakout (15-minute candles). Shared by the Nifty bot (power4.py) and the Silver Mini bot.

CALL alert: the 15-min candle closes ABOVE EMA 200, and closes above a FALLING trend line
            drawn through at least 2 lower swing highs (the pullback inside an uptrend breaks out).
PUT  alert: the 15-min candle closes BELOW EMA 200, and closes below a RISING trend line
            drawn through at least 2 higher swing lows (the bounce inside a downtrend breaks down).

Swing high/low = the highest high / lowest low of 7 candles (3 on each side), so a swing point is
known 3 candles after it forms. A line is only used if no candle broke it between its two points and
no candle closed through it before the breakout candle. Each trend line gives one alert at most.
Not financial advice.
"""
PIVOT = 3            # candles on each side of a swing point
LOOKBACK = 120       # how far back (candles) a trend line can start
TOL_ATR = 0.15       # a swing point within 0.15 x ATR of the line counts as a touch
MIN_DROP_ATR = 0.25  # the two swing points must differ by at least 0.25 x ATR
MIN_GAP = 4          # and be at least 4 candles apart


def ema(x, n):
    o = [None] * len(x)
    if len(x) < n: return o
    k = 2 / (n + 1); e = sum(x[:n]) / n; o[n - 1] = e
    for i in range(n, len(x)): e = x[i] * k + e * (1 - k); o[i] = e
    return o


def atr(rows, n=14):
    tr = [rows[0]["h"] - rows[0]["l"]] + [max(r["h"] - r["l"], abs(r["h"] - p["c"]), abs(r["l"] - p["c"]))
                                         for p, r in zip(rows, rows[1:])]
    o = [None] * len(tr)
    if len(tr) < n: return o
    s = sum(tr[:n]) / n; o[n - 1] = s
    for i in range(n, len(tr)): s = (s * (n - 1) + tr[i]) / n; o[i] = s
    return o


def pivots(rows, key, better):
    """Indexes of swing highs (key='h', better=max) or swing lows (key='l', better=min)."""
    out = []
    for j in range(PIVOT, len(rows) - PIVOT):
        win = [rows[k][key] for k in range(j - PIVOT, j + PIVOT + 1)]
        if rows[j][key] == better(win) and win.index(rows[j][key]) == PIVOT:
            out.append(j)
    return out


def find_line(rows, i, piv, key, falling, tol):
    """Most recent valid trend line usable at candle i. Returns (j1, j2, touches) or None."""
    usable = [j for j in piv if j + PIVOT <= i - 1 and j >= i - LOOKBACK]
    for b in range(len(usable) - 1, 0, -1):
        j2 = usable[b]
        for a in range(b - 1, -1, -1):
            j1 = usable[a]
            y1, y2 = rows[j1][key], rows[j2][key]
            if (falling and not y2 < y1) or (not falling and not y2 > y1):
                continue
            if abs(y1 - y2) < MIN_DROP_ATR * tol / TOL_ATR or j2 - j1 < MIN_GAP:
                continue                       # too flat or too close together to be a real trend line
            m = (y2 - y1) / (j2 - j1)
            line = lambda k: y1 + m * (k - j1)
            # nothing pierced the line between the two swing points
            if falling and any(rows[k]["h"] > line(k) + tol for k in range(j1 + 1, j2)): continue
            if not falling and any(rows[k]["l"] < line(k) - tol for k in range(j1 + 1, j2)): continue
            # no close through the line after the 2nd point, before this candle
            if falling and any(rows[k]["c"] > line(k) for k in range(j2 + 1, i)): continue
            if not falling and any(rows[k]["c"] < line(k) for k in range(j2 + 1, i)): continue
            touches = sum(1 for j in usable if j1 <= j <= j2 and abs(rows[j][key] - line(j)) <= tol)
            return j1, j2, max(2, touches)
        # only look at the latest few swing points for the 2nd point
        if b < len(usable) - 3: break
    return None


def analyse(rows, now_ts, window, prefix=""):
    """rows: closed+forming 15-min candles (dict t, day, hm, wd, o, h, l, c).
    window(minutes_since_midnight, row) -> True when new alerts are allowed."""
    closes = [r["c"] for r in rows]
    E, A = ema(closes, 200), atr(rows)
    ph, pl = pivots(rows, "h", max), pivots(rows, "l", min)
    events, snap = [], None
    for i, r in enumerate(rows):
        if r["t"] + 900 > now_ts: break                     # candle still forming
        if E[i] is None or A[i] is None or i < 2: continue
        c, tol = r["c"], TOL_ATR * A[i]
        mins = int(r["hm"][:2]) * 60 + int(r["hm"][3:])
        above = c > E[i]
        if above:
            ln = find_line(rows, i, ph, "h", True, tol); key = "h"
        else:
            ln = find_line(rows, i, pl, "l", False, tol); key = "l"
        lv = None
        if ln:
            j1, j2, touches = ln
            y1, y2 = rows[j1][key], rows[j2][key]
            m = (y2 - y1) / (j2 - j1); lv = y1 + m * (i - j1); lprev = y1 + m * (i - 1 - j1)
            brk = (above and c > lv and rows[i - 1]["c"] <= lprev) or (not above and c < lv and rows[i - 1]["c"] >= lprev)
            if brk and window(mins, r):
                side = "CALL" if above else "PUT"
                seg = rows[j1:i + 1]
                stop = min(x["l"] for x in seg) if above else max(x["h"] for x in seg)
                events.append(dict(id=f'{prefix}{rows[j1]["t"]}-{rows[j2]["t"]}-{side}', t=r["t"], day=r["day"],
                                   hm=r["hm"], kind="ENTRY", side=side, price=round(c, 1), ema200=round(E[i], 1),
                                   line=round(lv, 1), touches=touches, stop=round(stop, 1),
                                   p1=dict(day=rows[j1]["day"], hm=rows[j1]["hm"], v=round(y1, 1)),
                                   p2=dict(day=rows[j2]["day"], hm=rows[j2]["hm"], v=round(y2, 1))))
        snap = dict(t=r["t"], day=r["day"], hm=r["hm"], close=round(c, 1), ema200=round(E[i], 1),
                    side="ABOVE" if above else "BELOW", in_window=window(mins, r),
                    line=None if not ln else dict(kind="FALLING" if above else "RISING", touches=ln[2], now=round(lv, 1),
                                                  p1=dict(day=rows[ln[0]]["day"], hm=rows[ln[0]]["hm"], v=round(rows[ln[0]][key], 1)),
                                                  p2=dict(day=rows[ln[1]]["day"], hm=rows[ln[1]]["hm"], v=round(rows[ln[1]][key], 1))))
    return snap, events


def when(p, today):
    return p["hm"] if p["day"] == today else f'{p["day"][8:]}/{p["day"][5:7]} {p["hm"]}'
