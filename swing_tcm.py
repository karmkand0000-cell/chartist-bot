"""
Swing calls (trade-call-master engine) — sirf Nifty 50 cash stocks, sirf BUY, sirf grade A+/A.

Kyun sirf yahi: backtest (Dec 2025 – Nov 2026) mein cash stock swing calls +0.29R per call,
profit factor 2.2 aaye. Stock futures aur index swing mein edge nahi mila, aur single-stock
SELL calls har market phase mein nuksaan mein rahi.

Tareeka: daily chart (2 saal) par full technical engine (Dow structure, EMA, Ichimoku, ADX,
RSI/MACD, volume, patterns, support/resistance, Fibonacci, candlesticks) + market breadth
(Nifty 50 ke kitne % shares 200-DMA ke upar) -> Trade Quality Score 0-100 -> grade.
Grade A+ (85+) ya A (80-84) hone par hi call.
Hold: share ke apne pichhle 1 saal ke data se (Target 2 jitna move kitne din mein hota raha).
"""
import os
import sys

import numpy as np
import yfinance as yf

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "tcm"))
import ta_pro as T          # noqa: E402
import tradebot as TB       # noqa: E402
import calls as scanner     # noqa: E402

MAX_HOLD = 15     # backtest isi tak ka hua hai; isse lamba hold nahi
MIN_HOLD = 3
GOOD_GRADES = ("A+", "A")


def _daily(tickers):
    return yf.download(sorted(set(tickers)), period="2y", interval="1d", group_by="ticker",
                       progress=False, auto_adjust=False, threads=False)


def _df(data, t):
    try:
        df = data[t][["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Open", "High", "Low", "Close"])
    except Exception:
        return None
    return df if len(df) >= 260 else None


def breadth200(data, tickers):
    """Nifty 50 ke kitne % shares apne 200-DMA ke upar hain."""
    up = n = 0
    for t in tickers:
        df = _df(data, t)
        if df is None:
            continue
        c = df["Close"]
        n += 1
        up += int(c.iloc[-1] > c.iloc[-200:].mean())
    return 100 * up / n if n else None


def hold_days_from_data(df, move_pct, lookback=250, max_wait=30):
    """Is share ka apna itihaas: pichhle ~1 saal mein jab bhi isne move_pct ki tezi pakdi,
    usme kitne trading din lage. Median (aam taur par) = hold. Data kam ho to None (call nahi)."""
    h, c = df["High"].values, df["Close"].values
    n = len(df)
    days = []
    tries = 0
    for i in range(max(0, n - lookback - max_wait), n - max_wait):
        tries += 1
        need = c[i] * (1 + move_pct / 100)
        for k in range(1, max_wait + 1):
            if h[i + k] >= need:
                days.append(k)
                break
    if tries < 100 or len(days) < 20:
        return None, 0.0
    hit = len(days) / tries
    d = int(np.ceil(np.median(days)))
    return d, hit


def find_calls(exclude=None, max_calls=2, log=print):
    """Bot ke format mein calls (segment STOCK, swing). Sabse ooncha quality score pehle."""
    exclude = set(exclude or [])
    tickers = [f"{s}.NS" for s in scanner.NIFTY50]
    data = _daily(tickers)
    b = breadth200(data, tickers)
    log(f"TCM swing: breadth200 {None if b is None else round(b, 1)}%")
    if b is None:
        return []
    r5 = lambda x: scanner.round_tick(x, 0.05)
    picks = []
    for s in scanner.NIFTY50:
        if ("STOCK", s) in exclude:
            continue
        df = _df(data, f"{s}.NS")
        if df is None:
            continue
        try:
            o = T.analyse(df.iloc[-400:], s, "swing")
        except SystemExit:
            continue
        p = o.get("plan")
        if not p or p["side"] != "LONG":
            continue                     # single-stock SELL nahi
        q = TB.trade_quality(o, df, {"breadth200": b, "instrument": "stock"})
        if q["grade"] not in GOOD_GRADES:
            continue
        entry, stop = float(p["entry"]), float(p["stop"])
        t1, t2 = float(p["targets"][0]), float(p["targets"][1])
        if not (stop < entry < t1 < t2):
            continue
        if (t1 - entry) < (entry - stop):    # Target 1 kam se kam 1R door ho
            log(f"TCM swing: {s} skip, Target 1 bahut paas ({(t1 - entry) / (entry - stop):.2f}R)")
            continue
        if t2 - t1 < 0.5 * (entry - stop):   # Target 2, Target 1 se kam se kam 0.5R aage
            t2 = t1 + (entry - stop)
        move_pct = (t2 - entry) / entry * 100
        hold, hit = hold_days_from_data(df, move_pct)
        if hold is None:
            log(f"TCM swing: {s} skip, hold ka data kaafi nahi")
            continue
        if hold > MAX_HOLD:
            log(f"TCM swing: {s} skip, Target 2 tak pahunchne mein aam taur par {hold} din (> {MAX_HOLD})")
            continue
        hold = max(hold, MIN_HOLD)
        picks.append({
            "segment": "STOCK", "name": s, "side": "BUY", "score": q["score"], "grade": q["grade"],
            "source": "TCM", "hold_days": hold, "hold_hit": round(hit * 100), "tick": 0.05, "ticker": f"{s}.NS", "scale": 1.0,
            "entry": r5(entry), "cmp": r5(float(df["Close"].iloc[-1])), "sl": r5(stop),
            "t1": r5(t1), "t2": r5(t2), "risk": entry - stop,
        })
        log(f"TCM swing: {s} grade {q['grade']} ({q['score']}) {p['setup']} | +{move_pct:.1f}% "
            f"pichhle saal {hit:.0%} baar 30 din mein hua, aam taur par {hold} din mein")
    picks.sort(key=lambda c: c["score"], reverse=True)
    return picks[:max_calls]
