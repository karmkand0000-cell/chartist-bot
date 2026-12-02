#!/usr/bin/env python3
"""
Candlestick call engine: detects all 42 standard candlestick patterns, grades each live
setup A/B/C on trend, level, volume, RSI and confirmation, and turns the tradeable ones into
an entry trigger, stop-loss and targets.

Modes (match the chart timeframe to the holding period):
  intraday   15-min candles, hold hours           (--tf intraday)
  swing      daily candles, hold days to weeks     (--tf swing, default)
  investing  weekly candles, hold months           (--tf investing)

Usage:
  python candles.py --symbol ^NSEI --tf swing
  python candles.py --symbol RELIANCE.NS --tf investing
  python candles.py --csv nifty_15m.csv --name "NIFTY 15m" --tf intraday --json out.json
  python candles.py --csv data.csv --history 40      # list every pattern in the last 40 bars

Data: --csv (Date,Open,High,Low,Close[,Volume]; any column case) or --symbol via yfinance (free).
"""
import argparse, json, math, sys
import numpy as np
import pandas as pd

TF = {  # yfinance interval/period, EMAs for the trend filter, higher timeframe for alignment
    "intraday":  {"interval": "15m", "period": "30d", "fast": 20, "slow": 50, "htf": "1D",    "hold": "same session to 2 days"},
    "swing":     {"interval": "1d",  "period": "2y",  "fast": 50, "slow": 200, "htf": "W-FRI", "hold": "3 to 15 sessions"},
    "investing": {"interval": "1wk", "period": "10y", "fast": 10, "slow": 40, "htf": "ME",    "hold": "3 to 12 months"},
}

# ---------------------------------------------------------------- data
def load_csv(path):
    df = pd.read_csv(path)
    cols = {c.lower().strip(): c for c in df.columns}
    for k in ("open", "high", "low", "close"):
        if k not in cols:
            sys.exit(f"CSV is missing '{k}'. Columns: {list(df.columns)}")
    out = pd.DataFrame({k.capitalize(): pd.to_numeric(df[cols[k]], errors="coerce") for k in ("open", "high", "low", "close")})
    out["Volume"] = pd.to_numeric(df[cols["volume"]], errors="coerce").fillna(0) if "volume" in cols else 0.0
    dcol = next((cols[k] for k in ("date", "datetime", "time", "timestamp") if k in cols), None)
    if dcol:
        out.index = pd.to_datetime(df[dcol], errors="coerce")
        out = out[~out.index.isna()].sort_index()
    return out.dropna(subset=["Open", "High", "Low", "Close"])

def load_yf(symbol, interval, period):
    try:
        import yfinance as yf
    except ImportError:
        sys.exit("yfinance not installed: pip install yfinance (or pass --csv)")
    df = yf.download(symbol, interval=interval, period=period, progress=False, auto_adjust=False)
    if df is None or df.empty:
        sys.exit(f"No data for {symbol}. NSE stocks end in .NS, Nifty is ^NSEI, Bank Nifty ^NSEBANK. Or pass --csv.")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])

def num(x, nd=2):
    try:
        x = float(x)
        return None if math.isnan(x) or math.isinf(x) else round(x, nd)
    except Exception:
        return None

# ---------------------------------------------------------------- indicators
def prepare(df, fast, slow):
    d = df.copy()
    c, h, l = d.Close, d.High, d.Low
    pc = c.shift()
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    d["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    d["ema_f"] = c.ewm(span=fast, adjust=False).mean()
    d["ema_s"] = c.ewm(span=slow, adjust=False).mean()
    delta = c.diff()
    g = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    ls = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    d["rsi"] = 100 - 100 / (1 + g / ls.replace(0, np.nan))
    d["vol_ma"] = d.Volume.rolling(20).mean()
    return d

def trend_of(d):
    """+1 up, -1 down, 0 mixed: price vs fast EMA and fast vs slow EMA."""
    x = d.iloc[-1]
    if pd.isna(x.ema_s):
        return 0
    if x.Close > x.ema_f > x.ema_s: return 1
    if x.Close < x.ema_f < x.ema_s: return -1
    return 0

def levels(d, lookback=250, w=5):
    """Support/resistance: swing highs/lows clustered within 0.6 ATR, plus the range extremes."""
    sub = d.iloc[-lookback:]
    h, l = sub.High.values, sub.Low.values
    pts = []
    for i in range(w, len(sub) - w):
        if h[i] == h[i - w:i + w + 1].max(): pts.append(h[i])
        if l[i] == l[i - w:i + w + 1].min(): pts.append(l[i])
    atr = float(sub.atr.iloc[-1]); pts.sort(); cl = []
    for p in pts:
        if cl and p - cl[-1][-1] <= 0.6 * atr: cl[-1].append(p)
        else: cl.append([p])
    lv = [{"price": float(np.mean(c)), "touches": len(c)} for c in cl]
    lv += [{"price": float(sub.High.max()), "touches": 1}, {"price": float(sub.Low.min()), "touches": 1}]
    merged = []  # one level per 0.3 ATR band, keeping the most-touched price
    for x in sorted(lv, key=lambda z: z["price"]):
        if merged and x["price"] - merged[-1]["price"] <= 0.3 * atr:
            if x["touches"] > merged[-1]["touches"]: merged[-1] = dict(x)
        else:
            merged.append(dict(x))
    lv = merged
    close = float(d.Close.iloc[-1])
    sup = sorted([x for x in lv if x["price"] < close - 0.15 * atr], key=lambda x: -x["price"])[:4]
    res = sorted([x for x in lv if x["price"] > close + 0.15 * atr], key=lambda x: x["price"])[:4]
    return sup, res

# ---------------------------------------------------------------- patterns
CANDLE_INFO = {  # name: (direction, reliability 1-3, kind)
    "Doji": (0, 1, "indecision"), "Long-legged doji": (0, 1, "indecision"), "Spinning top": (0, 1, "indecision"),
    "Inside bar": (0, 1, "indecision"),
    "Dragonfly doji": (1, 2, "reversal"), "Gravestone doji": (-1, 2, "reversal"),
    "Hammer": (1, 2, "reversal"), "Hanging man": (-1, 1, "reversal"),
    "Inverted hammer": (1, 1, "reversal"), "Shooting star": (-1, 2, "reversal"),
    "Bullish marubozu": (1, 2, "continuation"), "Bearish marubozu": (-1, 2, "continuation"),
    "Bullish belt hold": (1, 1, "reversal"), "Bearish belt hold": (-1, 1, "reversal"),
    "Bullish engulfing": (1, 3, "reversal"), "Bearish engulfing": (-1, 3, "reversal"),
    "Bullish harami": (1, 1, "reversal"), "Bearish harami": (-1, 1, "reversal"),
    "Bullish harami cross": (1, 2, "reversal"), "Bearish harami cross": (-1, 2, "reversal"),
    "Piercing line": (1, 2, "reversal"), "Dark cloud cover": (-1, 2, "reversal"),
    "Tweezer bottom": (1, 1, "reversal"), "Tweezer top": (-1, 1, "reversal"),
    "Bullish kicker": (1, 3, "reversal"), "Bearish kicker": (-1, 3, "reversal"),
    "Rising window (gap up)": (1, 1, "continuation"), "Falling window (gap down)": (-1, 1, "continuation"),
    "Morning star": (1, 3, "reversal"), "Evening star": (-1, 3, "reversal"),
    "Morning doji star": (1, 3, "reversal"), "Evening doji star": (-1, 3, "reversal"),
    "Bullish abandoned baby": (1, 3, "reversal"), "Bearish abandoned baby": (-1, 3, "reversal"),
    "Three white soldiers": (1, 2, "reversal"), "Three black crows": (-1, 2, "reversal"),
    "Three inside up": (1, 2, "reversal"), "Three inside down": (-1, 2, "reversal"),
    "Three outside up": (1, 2, "reversal"), "Three outside down": (-1, 2, "reversal"),
    "Rising three methods": (1, 2, "continuation"), "Falling three methods": (-1, 2, "continuation"),
}

def _trend_before(c, atr, s, n=5):
    """Direction of the move into bar s: +1 up, -1 down, 0 flat (needs > 1 ATR over n bars)."""
    if s - n - 1 < 0 or np.isnan(atr[s - 1]) or atr[s - 1] == 0:
        return 0
    mv = (c[s - 1] - c[s - 1 - n]) / atr[s - 1]
    return 1 if mv > 1.0 else -1 if mv < -1.0 else 0

def detect_candles(d, start=None):
    """Every pattern found, as dicts holding the index of the bar that completes it."""
    o, h, l, c = (d[k].values.astype(float) for k in ("Open", "High", "Low", "Close"))
    n = len(d); atr = d.atr.values.astype(float)
    body = abs(c - o); rng = np.maximum(h - l, 1e-12)
    up = h - np.maximum(o, c); lo = np.minimum(o, c) - l
    avgb = pd.Series(body).rolling(10).mean().shift(1).bfill().values
    bull = lambda k: c[k] > o[k]
    bear = lambda k: c[k] < o[k]
    doji = lambda k: body[k] <= 0.1 * rng[k] and rng[k] >= 0.3 * atr[k]
    long_ = lambda k: body[k] >= 0.6 * rng[k] and body[k] >= 0.8 * avgb[k]
    small = lambda k: body[k] <= 0.35 * rng[k] or body[k] <= 0.5 * avgb[k]
    top = lambda k: max(o[k], c[k]); bot = lambda k: min(o[k], c[k]); mid = lambda k: (o[k] + c[k]) / 2
    out = []
    def add(i, name, span):
        dr, rel, kind = CANDLE_INFO[name]
        out.append({"i": i, "name": name, "dir": dr, "rel": rel, "kind": kind, "span": span})
    for i in range(max(start or 0, 7), n):
        if np.isnan(atr[i]) or atr[i] == 0:
            continue
        # ---------- single candle
        t = _trend_before(c, atr, i)
        if doji(i):
            if lo[i] >= 0.6 * rng[i] and up[i] <= 0.1 * rng[i] and t <= 0: add(i, "Dragonfly doji", 1)
            elif up[i] >= 0.6 * rng[i] and lo[i] <= 0.1 * rng[i] and t >= 0: add(i, "Gravestone doji", 1)
            elif up[i] >= 0.3 * rng[i] and lo[i] >= 0.3 * rng[i] and rng[i] >= atr[i]: add(i, "Long-legged doji", 1)
            else: add(i, "Doji", 1)
        else:
            hammer_shape = lo[i] >= 2 * body[i] and up[i] <= 0.15 * rng[i] and rng[i] >= 0.6 * atr[i]
            inv_shape = up[i] >= 2 * body[i] and lo[i] <= 0.15 * rng[i] and rng[i] >= 0.6 * atr[i]
            if hammer_shape and t == -1: add(i, "Hammer", 1)
            elif hammer_shape and t == 1: add(i, "Hanging man", 1)
            if inv_shape and t == -1: add(i, "Inverted hammer", 1)
            elif inv_shape and t == 1: add(i, "Shooting star", 1)
            if body[i] >= 0.9 * rng[i] and rng[i] >= 0.9 * atr[i]:
                add(i, "Bullish marubozu" if bull(i) else "Bearish marubozu", 1)
            elif bull(i) and lo[i] <= 0.05 * rng[i] and body[i] >= 0.6 * rng[i] and rng[i] >= 0.8 * atr[i] and t == -1:
                add(i, "Bullish belt hold", 1)
            elif bear(i) and up[i] <= 0.05 * rng[i] and body[i] >= 0.6 * rng[i] and rng[i] >= 0.8 * atr[i] and t == 1:
                add(i, "Bearish belt hold", 1)
            if body[i] <= 0.3 * rng[i] and up[i] >= body[i] and lo[i] >= body[i] and not (hammer_shape or inv_shape):
                add(i, "Spinning top", 1)
        # ---------- two candles (p, i)
        p = i - 1; t2 = _trend_before(c, atr, p)
        if bear(p) and bull(i) and o[i] <= c[p] and c[i] >= o[p] and body[i] > body[p] and t2 == -1:
            add(i, "Bullish engulfing", 2)
        if bull(p) and bear(i) and o[i] >= c[p] and c[i] <= o[p] and body[i] > body[p] and t2 == 1:
            add(i, "Bearish engulfing", 2)
        inside_body = top(i) <= top(p) and bot(i) >= bot(p) and body[i] <= 0.5 * body[p]
        harami = False
        if inside_body and long_(p) and bear(p) and t2 == -1:
            add(i, "Bullish harami cross" if doji(i) else "Bullish harami", 2); harami = True
        if inside_body and long_(p) and bull(p) and t2 == 1:
            add(i, "Bearish harami cross" if doji(i) else "Bearish harami", 2); harami = True
        if bear(p) and long_(p) and bull(i) and o[i] <= c[p] and mid(p) < c[i] < o[p] and t2 == -1:
            add(i, "Piercing line", 2)
        if bull(p) and long_(p) and bear(i) and o[i] >= c[p] and o[p] < c[i] < mid(p) and t2 == 1:
            add(i, "Dark cloud cover", 2)
        if abs(l[i] - l[p]) <= 0.05 * atr[i] and bear(p) and bull(i) and t2 == -1:
            add(i, "Tweezer bottom", 2)
        if abs(h[i] - h[p]) <= 0.05 * atr[i] and bull(p) and bear(i) and t2 == 1:
            add(i, "Tweezer top", 2)
        if bear(p) and long_(p) and bull(i) and long_(i) and o[i] > o[p]:
            add(i, "Bullish kicker", 2)
        if bull(p) and long_(p) and bear(i) and long_(i) and o[i] < o[p]:
            add(i, "Bearish kicker", 2)
        if h[i] < h[p] and l[i] > l[p] and not harami:
            add(i, "Inside bar", 2)
        if l[i] > h[p]:
            add(i, "Rising window (gap up)", 2)
        if h[i] < l[p]:
            add(i, "Falling window (gap down)", 2)
        # ---------- three candles (a, b, i)
        a, b = i - 2, i - 1; t3 = _trend_before(c, atr, a)
        if bear(a) and long_(a) and small(b) and top(b) < c[a] + 0.3 * body[a] and bull(i) and c[i] > mid(a) and t3 == -1:
            if doji(b) and h[b] < l[a] and h[b] < l[i]: add(i, "Bullish abandoned baby", 3)
            else: add(i, "Morning doji star" if doji(b) else "Morning star", 3)
        if bull(a) and long_(a) and small(b) and bot(b) > c[a] - 0.3 * body[a] and bear(i) and c[i] < mid(a) and t3 == 1:
            if doji(b) and l[b] > h[a] and l[b] > h[i]: add(i, "Bearish abandoned baby", 3)
            else: add(i, "Evening doji star" if doji(b) else "Evening star", 3)
        tri = (a, b, i)
        if all(bull(k) and body[k] >= 0.6 * rng[k] and up[k] <= 0.3 * body[k] for k in tri) \
                and c[a] < c[b] < c[i] and o[a] <= o[b] <= c[a] and o[b] <= o[i] <= c[b] and t3 <= 0:
            add(i, "Three white soldiers", 3)
        if all(bear(k) and body[k] >= 0.6 * rng[k] and lo[k] <= 0.3 * body[k] for k in tri) \
                and c[a] > c[b] > c[i] and c[a] <= o[b] <= o[a] and c[b] <= o[i] <= o[b] and t3 >= 0:
            add(i, "Three black crows", 3)
        hb = top(b) <= top(a) and bot(b) >= bot(a) and body[b] <= 0.5 * body[a] and long_(a)
        if hb and bear(a) and bull(i) and c[i] > o[a] and t3 == -1: add(i, "Three inside up", 3)
        if hb and bull(a) and bear(i) and c[i] < o[a] and t3 == 1: add(i, "Three inside down", 3)
        if bear(a) and bull(b) and o[b] <= c[a] and c[b] >= o[a] and body[b] > body[a] and bull(i) and c[i] > c[b] and t3 == -1:
            add(i, "Three outside up", 3)
        if bull(a) and bear(b) and o[b] >= c[a] and c[b] <= o[a] and body[b] > body[a] and bear(i) and c[i] < c[b] and t3 == 1:
            add(i, "Three outside down", 3)
        # ---------- five candles
        if i >= 11:
            f = i - 4; t5 = _trend_before(c, atr, f); mids = range(f + 1, i)
            if bull(f) and long_(f) and bull(i) and long_(i) and c[i] > c[f] and t5 == 1 \
                    and all(small(k) and h[k] <= h[f] and l[k] >= l[f] for k in mids):
                add(i, "Rising three methods", 5)
            if bear(f) and long_(f) and bear(i) and long_(i) and c[i] < c[f] and t5 == -1 \
                    and all(small(k) and h[k] <= h[f] and l[k] >= l[f] for k in mids):
                add(i, "Falling three methods", 5)
    return out

def add_context(d, pats, sup, res):
    """Label, level proximity, confirmation status and the pattern's own high/low."""
    h, l, c = d.High.values, d.Low.values, d.Close.values
    atr = d.atr.values; n = len(d); lv = [x["price"] for x in sup + res]
    for p in pats:
        i, s = p["i"], p["span"]
        p["label"] = d.index[i].strftime("%d %b %Y %H:%M").replace(" 00:00", "") if isinstance(d.index, pd.DatetimeIndex) else f"bar {i}"
        p["low"], p["high"] = float(l[i - s + 1:i + 1].min()), float(h[i - s + 1:i + 1].max())
        ext = p["low"] if p["dir"] > 0 else p["high"]
        p["at_level"] = bool(p["dir"] and any(abs(ext - L) <= 0.5 * atr[i] for L in lv))
        if p["dir"] and i + 1 < n:
            p["status"] = "confirmed" if (c[i + 1] > c[i] if p["dir"] > 0 else c[i + 1] < c[i]) else "failed"
            if i + 2 < n and p["status"] == "confirmed":
                # invalidated later if price has since closed beyond the pattern's far end
                p["status"] = "invalidated" if ((c[i + 1:] < p["low"]).any() if p["dir"] > 0 else (c[i + 1:] > p["high"]).any()) else "confirmed"
        else:
            p["status"] = "forming" if p["dir"] else "n/a"
    return pats

def track_record(d, pats, fwd=5):
    """% of past cases on THIS chart where price moved the pattern's way over the next `fwd` bars."""
    c, atr, n, agg = d.Close.values, d.atr.values, len(d), {}
    for p in pats:
        i = p["i"]
        if not p["dir"] or i + fwd >= n or not atr[i]:
            continue
        mv = (c[i + fwd] - c[i]) / atr[i] * p["dir"]
        s = agg.setdefault(p["name"], [0, 0, 0.0]); s[0] += 1; s[1] += mv > 0; s[2] += mv
    return {k: {"count": v[0], "hit_pct": round(100 * v[1] / v[0]), "avg_atr": round(float(v[2] / v[0]), 2)}
            for k, v in sorted(agg.items(), key=lambda kv: -kv[1][0])}

# ---------------------------------------------------------------- grading and plans
def grade(d, p, trend, htf, stats):
    """Score a live pattern out of 10 and explain each point."""
    x = d.iloc[p["i"]]; pts, why = 0.0, []
    pts += p["rel"]; why.append(f"pattern strength {p['rel']}/3")
    if p["at_level"]: pts += 1.5; why.append("at support/resistance +1.5")
    if trend == p["dir"]: pts += 1.5; why.append("with the trend +1.5")
    elif trend == -p["dir"] and p["kind"] == "continuation": pts -= 2; why.append("continuation pattern against the trend −2")
    elif trend == -p["dir"]: pts -= 0.5; why.append("counter-trend reversal −0.5")
    if htf == p["dir"]: pts += 1; why.append("higher timeframe agrees +1")
    elif htf == -p["dir"]: pts -= 1; why.append("higher timeframe disagrees −1")
    if x.Volume and not pd.isna(x.vol_ma) and x.vol_ma > 0 and x.Volume >= 1.2 * x.vol_ma:
        pts += 0.5; why.append("volume above average +0.5")
    if not pd.isna(x.rsi) and ((p["dir"] > 0 and x.rsi < 40) or (p["dir"] < 0 and x.rsi > 60)):
        pts += 0.5; why.append(f"RSI {x.rsi:.0f} stretched against the prior move +0.5")
    if p["status"] == "confirmed": pts += 1.5; why.append("confirmed by next candle +1.5")
    s = stats.get(p["name"])
    if s and s["count"] >= 10:
        adj = 0.5 if s["hit_pct"] >= 60 else -0.5 if s["hit_pct"] <= 40 else 0
        if adj: pts += adj; why.append(f"track record here {s['hit_pct']}% of {s['count']} {adj:+}")
    g = "A" if pts >= 6.5 else "B" if pts >= 5 else "C"
    return round(pts, 1), g, why

def make_plan(d, p, sup, res, capital=None, risk_pct=1.0):
    atr = float(d.atr.iloc[-1]); close = float(d.Close.iloc[-1]); buf = 0.25 * atr
    if p["dir"] > 0:
        trigger = p["high"] + 0.05 * atr
        entry = close if p["status"] == "confirmed" and close > p["high"] - 0.5 * atr else trigger
        how = "buy now (confirmed)" if entry == close else f"buy only above {trigger:.2f} (break of the pattern high)"
        stop = p["low"] - buf
        risk = entry - stop
        tg = [r["price"] for r in res if r["price"] - entry >= 1.0 * risk][:2]
        if not tg: tg = [entry + 1.5 * risk]
        if len(tg) < 2: tg.append(max(tg[0] + risk, entry + 2.5 * risk))
    else:
        trigger = p["low"] - 0.05 * atr
        entry = close if p["status"] == "confirmed" and close < p["low"] + 0.5 * atr else trigger
        how = "sell now (confirmed)" if entry == close else f"sell only below {trigger:.2f} (break of the pattern low)"
        stop = p["high"] + buf
        risk = stop - entry
        tg = [s["price"] for s in sup if entry - s["price"] >= 1.0 * risk][:2]
        if not tg: tg = [entry - 1.5 * risk]
        if len(tg) < 2: tg.append(min(tg[0] - risk, entry - 2.5 * risk))
    rr = [abs(t - entry) / risk for t in tg]
    note = None
    if rr[0] < 1.5:
        better = stop + (1 if p["dir"] > 0 else -1) * abs(tg[0] - stop) / 2.5  # entry that would give 1.5R to target 1
        note = f"R:R to target 1 is only {rr[0]:.1f}. Better entry: wait for a {'pullback to' if p['dir'] > 0 else 'bounce to'} {better:.2f}."
    plan = {"side": "LONG" if p["dir"] > 0 else "SHORT", "how": how, "entry": entry, "stop": stop,
            "risk": risk, "targets": tg, "rr": rr, "risk_pct_of_price": risk / entry * 100,
            "valid_for": "the next 3 candles; cancel if the trigger is not hit", "note": note}
    if capital:
        q = int(capital * risk_pct / 100 / risk); q = min(q, int(capital / entry))
        plan["size"] = {"qty": q, "max_loss": round(q * risk, 2)}
    return plan

def analyse(df, name, tf, capital=None, risk_pct=1.0, history=0):
    cfg = TF[tf]
    if len(df) < 60:
        sys.exit(f"Only {len(df)} candles. Need at least 60.")
    d = prepare(df, cfg["fast"], cfg["slow"])
    trend = trend_of(d)
    htf = 0
    if isinstance(d.index, pd.DatetimeIndex):
        agg = df.resample(cfg["htf"]).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna()
        if len(agg) >= 25:
            htf = trend_of(prepare(agg, 10, 20 if len(agg) < 60 else 40))
    sup, res = levels(d)
    allp = add_context(d, detect_candles(d), sup, res)
    stats = track_record(d, allp)
    n = len(d)
    live = [p for p in allp if p["i"] >= n - 3 and p["dir"] != 0 and p["status"] in ("forming", "confirmed")]
    setups = []
    for p in live:
        pts, g, why = grade(d, p, trend, htf, stats)
        setups.append({"pattern": p["name"], "when": p["label"], "dir": p["dir"], "kind": p["kind"],
                       "status": p["status"], "at_level": p["at_level"], "score": pts, "grade": g, "why": why,
                       "plan": make_plan(d, p, sup, res, capital, risk_pct) if g in ("A", "B") else None})
    setups.sort(key=lambda s: -s["score"])
    recent = [p for p in allp if p["i"] >= n - max(history, 10)]
    x = d.iloc[-1]
    return {"instrument": name, "timeframe": tf, "hold": cfg["hold"],
            "as_of": str(d.index[-1]) if isinstance(d.index, pd.DatetimeIndex) else f"bar {n}",
            "close": num(x.Close), "atr": num(x.atr), "rsi": num(x.rsi, 1),
            "trend": {1: "up", -1: "down", 0: "mixed"}[trend], "higher_tf": {1: "up", -1: "down", 0: "mixed"}[htf],
            "support": [num(s["price"]) for s in sup], "resistance": [num(r["price"]) for r in res],
            "setups": setups,
            "warnings": [f"{p['name']} {p['status']} ({p['label']})" for p in allp
                         if p["i"] >= n - 5 and p["dir"] and p["status"] in ("failed", "invalidated")],
            "recent": [{"when": p["label"], "pattern": p["name"], "dir": p["dir"], "status": p["status"],
                        "at_level": p["at_level"]} for p in recent],
            "track_record": stats}

def report(o):
    arrow = {1: "▲", -1: "▼", 0: "•"}
    L = [f"## {o['instrument']} · {o['timeframe']} candles · as of {o['as_of']}",
         f"Close {o['close']} · ATR {o['atr']} · RSI {o['rsi']} · trend {o['trend']} · higher timeframe {o['higher_tf']}",
         f"Support {o['support']} · Resistance {o['resistance']}", ""]
    if not o["setups"]:
        L.append("**No live candlestick setup** on the last 3 candles. Wait for a reversal pattern at a level.")
    for s in o["setups"]:
        L.append(f"### {arrow[s['dir']]} {s['pattern']} ({s['when']}) · grade {s['grade']} · {s['score']}/10 · {s['status']}")
        L.append("Why: " + "; ".join(s["why"]))
        p = s["plan"]
        if p:
            L.append(f"- {p['side']}: {p['how']}")
            L.append(f"- Entry {p['entry']:.2f} · Stop {p['stop']:.2f} (risk {p['risk']:.2f}, {p['risk_pct_of_price']:.2f}% of price)")
            L.append(f"- Target 1 {p['targets'][0]:.2f} (R:R {p['rr'][0]:.1f}) · Target 2 {p['targets'][1]:.2f} (R:R {p['rr'][1]:.1f})")
            if p.get("note"): L.append(f"- Note: {p['note']}")
            if p.get("size"): L.append(f"- Size {p['size']['qty']} units · max loss {p['size']['max_loss']}")
            L.append(f"- Valid for {p['valid_for']}. Hold horizon: {o['hold']}.")
        else:
            L.append("- Grade C: watch only, do not trade on this alone.")
        L.append("")
    if o["warnings"]:
        L.append("**Warnings (failed or invalidated patterns, recent):** " + "; ".join(o["warnings"]))
    L.append("**Recent patterns:** " + ("; ".join(f"{r['when']} {arrow[r['dir']]} {r['pattern']}{' @level' if r['at_level'] else ''} [{r['status']}]" for r in o["recent"]) or "none"))
    tr = {k: v for k, v in o["track_record"].items() if v["count"] >= 5}
    if tr:
        L.append("**Track record on this chart (next 5 candles):** " + "; ".join(
            f"{k} {v['hit_pct']}% of {v['count']}" for k, v in list(tr.items())[:8]))
    return "\n".join(L)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol"); ap.add_argument("--csv"); ap.add_argument("--name")
    ap.add_argument("--tf", default="swing", choices=list(TF))
    ap.add_argument("--capital", type=float); ap.add_argument("--risk", type=float, default=1.0)
    ap.add_argument("--history", type=int, default=10, help="list patterns from the last N candles")
    ap.add_argument("--json")
    a = ap.parse_args(); cfg = TF[a.tf]
    if a.csv: df = load_csv(a.csv)
    elif a.symbol: df = load_yf(a.symbol, cfg["interval"], cfg["period"])
    else: sys.exit("Pass --symbol or --csv")
    o = analyse(df, a.name or a.symbol or a.csv, a.tf, a.capital, a.risk, a.history)
    print(report(o))
    if a.json:
        with open(a.json, "w") as fh: json.dump(o, fh, indent=2, default=str)

if __name__ == "__main__":
    main()
