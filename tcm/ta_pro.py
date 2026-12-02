#!/usr/bin/env python3
"""
ta_pro: full-syllabus technical analysis engine for live trading and investing calls.

Covers the computable parts of the CMT Level I-III and NCFM technical analysis syllabi:
  Dow theory & market structure (ATR zigzag swings, HH/HL/LH/LL, break of structure, change
  of character, Wyckoff-style phase), trendlines & channels, classical chart patterns (double /
  triple tops & bottoms, head & shoulders, triangles, wedges, rectangles, broadening, flags) with
  measured-move targets, gap types, moving averages & crosses, momentum (RSI ranges & failure
  swings, MACD, stochastic, Williams %R, CCI, ROC, MFI), regular & hidden divergences, trend
  strength (ADX/DI, Aroon, Parabolic SAR, Supertrend, full Ichimoku), volatility (ATR, historical
  volatility percentile, Bollinger %B / bandwidth / squeeze, Keltner, TTM squeeze, Donchian,
  expected move), volume (OBV, A/D line, Chaikin money flow, climax volume, session VWAP,
  anchored VWAP, volume profile), pivot points (classic, Fibonacci, Camarilla), Fibonacci
  retracements & extensions, relative strength & RRG quadrant, seasonality, optional sentiment
  inputs (PCR, India VIX, OI build-up), candlestick patterns (via candles.py if present),
  regime-aware confluence scoring, setup selection (trend pullback, breakout, reversal, range
  fade) and a full trade plan with position size.

Usage:
  python ta_pro.py --symbol ^NSEI --tf swing
  python ta_pro.py --csv nifty_15m.csv --tf intraday --pcr 0.87 --vix 16.5
  python ta_pro.py --csv itc.csv --benchmark nifty.csv --capital 500000 --risk 1 --json out.json
"""
import argparse, json, math, os, sys
import numpy as np
import pandas as pd

TF = {
    "intraday":  {"interval": "15m", "period": "30d", "zz": 2.0, "htf": "1D",    "piv": "1D",    "bars_year": 252 * 25, "move_days": 1,  "hold": "same session to 2 days"},
    "swing":     {"interval": "1d",  "period": "2y",  "zz": 2.5, "htf": "W-FRI", "piv": "W-FRI", "bars_year": 252,      "move_days": 5,  "hold": "3 to 15 sessions"},
    "investing": {"interval": "1wk", "period": "10y", "zz": 2.5, "htf": "ME",    "piv": "ME",    "bars_year": 52,       "move_days": 63, "hold": "3 to 12 months"},
}

# ================================================================ data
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
        sys.exit(f"No data for {symbol}. NSE stocks end in .NS, Nifty ^NSEI, Bank Nifty ^NSEBANK. Or pass --csv.")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])

def num(x, nd=2):
    try:
        x = float(x)
        return None if math.isnan(x) or math.isinf(x) else round(x, nd)
    except Exception:
        return None

def rma(s, n):
    return s.ewm(alpha=1 / n, adjust=False).mean()

# ================================================================ indicators
def indicators(df):
    d = df.copy()
    o, h, l, c, v = d.Open, d.High, d.Low, d.Close, d.Volume.fillna(0)
    d["has_vol"] = bool(v.iloc[-60:].sum() > 0)
    for n in (9, 20, 21, 50, 100, 200):
        d[f"ema{n}"] = c.ewm(span=n, adjust=False).mean()
    for n in (20, 50, 200):
        d[f"sma{n}"] = c.rolling(n).mean()
    pc = c.shift()
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    d["tr"] = tr; d["atr"] = rma(tr, 14)
    # RSI
    dl = c.diff()
    g, ls = rma(dl.clip(lower=0), 14), rma(-dl.clip(upper=0), 14)
    d["rsi"] = (100 - 100 / (1 + g / ls.replace(0, np.nan))).fillna(100)
    # MACD
    d["macd"] = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    d["macd_sig"] = d.macd.ewm(span=9, adjust=False).mean(); d["macd_hist"] = d.macd - d.macd_sig
    # Stochastic 14,3,3 and Williams %R
    ll14, hh14 = l.rolling(14).min(), h.rolling(14).max()
    raw = 100 * (c - ll14) / (hh14 - ll14).replace(0, np.nan)
    d["stoch_k"] = raw.rolling(3).mean(); d["stoch_d"] = d.stoch_k.rolling(3).mean()
    d["willr"] = -100 * (hh14 - c) / (hh14 - ll14).replace(0, np.nan)
    # CCI 20, ROC 12
    tp = (h + l + c) / 3
    md = tp.rolling(20).apply(lambda x: np.mean(np.abs(x - x.mean())), raw=True)
    d["cci"] = (tp - tp.rolling(20).mean()) / (0.015 * md.replace(0, np.nan))
    d["roc"] = 100 * (c / c.shift(12) - 1)
    # MFI 14
    mf = tp * v; pos = mf.where(tp > tp.shift(), 0).rolling(14).sum(); neg = mf.where(tp < tp.shift(), 0).rolling(14).sum()
    d["mfi"] = 100 - 100 / (1 + pos / neg.replace(0, np.nan))
    # ADX / DI
    up, dn = h.diff(), -l.diff()
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=d.index)
    ndm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=d.index)
    d["pdi"] = 100 * rma(pdm, 14) / d.atr; d["ndi"] = 100 * rma(ndm, 14) / d.atr
    dx = 100 * (d.pdi - d.ndi).abs() / (d.pdi + d.ndi).replace(0, np.nan)
    d["adx"] = rma(dx.fillna(0), 14)
    # Aroon 25
    d["aroon_up"] = h.rolling(26).apply(lambda x: 100 * (25 - (25 - int(np.argmax(x)))) / 25, raw=True)
    d["aroon_dn"] = l.rolling(26).apply(lambda x: 100 * (25 - (25 - int(np.argmin(x)))) / 25, raw=True)
    # Bollinger, Keltner, TTM squeeze, Donchian
    sd = c.rolling(20).std(ddof=0)
    d["bb_up"], d["bb_dn"] = d.sma20 + 2 * sd, d.sma20 - 2 * sd
    d["bb_pct"] = (c - d.bb_dn) / (d.bb_up - d.bb_dn).replace(0, np.nan)
    d["bb_bw"] = (d.bb_up - d.bb_dn) / d.sma20
    d["kc_up"], d["kc_dn"] = d.ema20 + 1.5 * d.atr, d.ema20 - 1.5 * d.atr
    d["ttm_squeeze"] = (d.bb_up < d.kc_up) & (d.bb_dn > d.kc_dn)
    d["don20_hi"], d["don20_lo"] = h.rolling(20).max().shift(), l.rolling(20).min().shift()
    d["don55_hi"], d["don55_lo"] = h.rolling(55).max().shift(), l.rolling(55).min().shift()
    # Volume family
    d["vol_ma"] = v.rolling(20).mean(); d["vol_ratio"] = v / d.vol_ma.replace(0, np.nan)
    d["obv"] = (np.sign(c.diff()).fillna(0) * v).cumsum()
    mfm = ((c - l) - (h - c)) / (h - l).replace(0, np.nan)
    d["adl"] = (mfm.fillna(0) * v).cumsum()
    d["cmf"] = (mfm.fillna(0) * v).rolling(20).sum() / v.rolling(20).sum().replace(0, np.nan)
    # Supertrend (10,3)
    atr10 = rma(tr, 10); hl2 = (h + l) / 2
    ub, lb = (hl2 + 3 * atr10).values, (hl2 - 3 * atr10).values
    sdir = np.ones(len(d)); fub, flb = ub.copy(), lb.copy(); cv = c.values
    for i in range(1, len(d)):
        fub[i] = ub[i] if (ub[i] < fub[i - 1] or cv[i - 1] > fub[i - 1]) else fub[i - 1]
        flb[i] = lb[i] if (lb[i] > flb[i - 1] or cv[i - 1] < flb[i - 1]) else flb[i - 1]
        sdir[i] = (-1 if cv[i] < flb[i] else 1) if sdir[i - 1] == 1 else (1 if cv[i] > fub[i] else -1)
    d["st_dir"] = sdir; d["st_line"] = np.where(sdir == 1, flb, fub)
    # Parabolic SAR (0.02, 0.2)
    hv, lv = h.values, l.values; sar = np.zeros(len(d)); bull = True; af = 0.02; ep = hv[0]; sar[0] = lv[0]
    for i in range(1, len(d)):
        s = sar[i - 1] + af * (ep - sar[i - 1])
        if bull:
            s = min(s, lv[i - 1], lv[i - 2] if i > 1 else lv[i - 1])
            if lv[i] < s: bull, s, ep, af = False, ep, lv[i], 0.02
            elif hv[i] > ep: ep, af = hv[i], min(af + 0.02, 0.2)
        else:
            s = max(s, hv[i - 1], hv[i - 2] if i > 1 else hv[i - 1])
            if hv[i] > s: bull, s, ep, af = True, ep, hv[i], 0.02
            elif lv[i] < ep: ep, af = lv[i], min(af + 0.02, 0.2)
        sar[i] = s
    d["psar"] = sar; d["psar_bull"] = d.psar < c
    # Ichimoku
    hh = lambda n: h.rolling(n).max(); llw = lambda n: l.rolling(n).min()
    d["tenkan"] = (hh(9) + llw(9)) / 2; d["kijun"] = (hh(26) + llw(26)) / 2
    d["span_a_now"] = (d.tenkan + d.kijun) / 2; d["span_b_now"] = (hh(52) + llw(52)) / 2
    d["span_a"] = d.span_a_now.shift(26); d["span_b"] = d.span_b_now.shift(26)
    # Chandelier exits (22, 3 ATR)
    d["chand_long"] = h.rolling(22).max() - 3 * d.atr; d["chand_short"] = l.rolling(22).min() + 3 * d.atr
    return d

# ================================================================ market structure (Dow theory)
def zigzag(d, k):
    """Swing pivots: a swing is confirmed when price reverses by k ATR from its extreme."""
    h, l, atr = d.High.values, d.Low.values, d.atr.values
    piv = []; direction = 0
    hi_i = lo_i = 0; hi = h[0]; lo = l[0]
    for i in range(1, len(d)):
        a = atr[i] if not np.isnan(atr[i]) else (h[i] - l[i])
        if h[i] > hi: hi, hi_i = h[i], i
        if l[i] < lo: lo, lo_i = l[i], i
        if direction >= 0 and hi - l[i] >= k * a and hi_i < i:
            if direction == 0 or not piv or piv[-1][2] != "H":
                piv.append((hi_i, hi, "H")); direction = -1; lo, lo_i = l[i], i
        elif direction <= 0 and h[i] - lo >= k * a and lo_i < i:
            if direction == 0 or not piv or piv[-1][2] != "L":
                piv.append((lo_i, lo, "L")); direction = 1; hi, hi_i = h[i], i
    # current unconfirmed leg extreme
    last = (hi_i, hi, "H") if direction == 1 else (lo_i, lo, "L") if direction == -1 else None
    return piv, last

def structure(d, piv, last):
    """Label swings HH/HL/LH/LL, read the Dow-theory trend, breaks of structure and CHoCH."""
    highs = [p for p in piv if p[2] == "H"]; lows = [p for p in piv if p[2] == "L"]
    labels = []; atr = d.atr.values
    for seq, kind in ((highs, "H"), (lows, "L")):
        for a, b in zip(seq, seq[1:]):
            eqb = 0.3 * atr[b[0]]  # swings within 0.3 ATR are "equal" (double top/bottom), not a new high/low
            if abs(b[1] - a[1]) <= eqb: lbl = "EH" if kind == "H" else "EL"
            elif kind == "H": lbl = "HH" if b[1] > a[1] else "LH"
            else: lbl = "HL" if b[1] > a[1] else "LL"
            labels.append((b[0], b[1], lbl))
    labels.sort()
    lh = [x[2] for x in labels if x[2] in ("HH", "LH", "EH")][-2:]; ll_ = [x[2] for x in labels if x[2] in ("HL", "LL", "EL")][-2:]
    trend = 0
    if lh and ll_:
        if lh[-1] == "HH" and ll_[-1] == "HL": trend = 1
        elif lh[-1] == "LH" and ll_[-1] == "LL": trend = -1
    c = d.Close.iloc[-1]; ev = []
    if highs and lows:
        last_h, last_l = highs[-1][1], lows[-1][1]
        if c > last_h: ev.append(("BOS up" if trend >= 0 else "CHoCH up (downtrend structure broken)", 1))
        if c < last_l: ev.append(("BOS down" if trend <= 0 else "CHoCH down (uptrend structure broken)", -1))
    # Wyckoff-style phase from trend + where price sits in the 100-bar range
    sub = d.iloc[-100:]; pos = (c - sub.Low.min()) / max(sub.High.max() - sub.Low.min(), 1e-9)
    adx = d.adx.iloc[-1]
    if adx < 20 and pos < 0.4: phase = "accumulation (base after decline)"
    elif adx < 20 and pos > 0.6: phase = "distribution (top-building after advance)"
    elif trend == 1 or (d.ema50.iloc[-1] > d.ema200.iloc[-1] and c > d.ema50.iloc[-1]): phase = "markup (advancing)"
    elif trend == -1 or (d.ema50.iloc[-1] < d.ema200.iloc[-1] and c < d.ema50.iloc[-1]): phase = "markdown (declining)"
    else: phase = "transition"
    return {"trend": trend, "labels": labels[-6:], "events": ev, "phase": phase,
            "last_high": highs[-1] if highs else None, "last_low": lows[-1] if lows else None, "leg": last}

# ================================================================ trendlines & chart patterns
def _line(p1, p2):
    m = (p2[1] - p1[1]) / max(p2[0] - p1[0], 1)
    return lambda i: p1[1] + m * (i - p1[0]), m

def trendlines(d, piv):
    """Support line through the last two swing lows, resistance through the last two swing highs."""
    n = len(d) - 1; c = d.Close.iloc[-1]; atr = d.atr.iloc[-1]; out = {}
    lows = [p for p in piv if p[2] == "L"][-2:]; highs = [p for p in piv if p[2] == "H"][-2:]
    if len(lows) == 2:
        f, m = _line(*lows); v = f(n)
        out["support_line"] = {"value": v, "slope_atr_per_bar": m / atr, "broken": bool(c < v - 0.1 * atr)}
    if len(highs) == 2:
        f, m = _line(*highs); v = f(n)
        out["resistance_line"] = {"value": v, "slope_atr_per_bar": m / atr, "broken": bool(c > v + 0.1 * atr)}
    return out

def chart_patterns(d, piv, last):
    """Classical patterns from the last swing pivots, with breakout level, measured target and status."""
    n = len(d) - 1; c = float(d.Close.iloc[-1]); atr = float(d.atr.iloc[-1]); tol = 0.75 * atr
    P = list(piv) + ([last] if last else [])
    found = []
    def add(name, bias, level, target, status, note=""):
        found.append({"pattern": name, "bias": bias, "breakout_level": level, "target": target, "status": status, "note": note})
    H = [p for p in P if p[2] == "H"]; L = [p for p in P if p[2] == "L"]
    eq = max(tol, 0.01 * c)  # "equal" peaks/troughs: within 0.75 ATR or 1% of price
    hv, lv = d.High.values, d.Low.values
    is_top = lambda i, pr: pr >= hv[max(0, i - 30):i].max() - tol if i > 0 else False     # first peak must top the prior advance
    is_bot = lambda i, pr: pr <= lv[max(0, i - 30):i].min() + tol if i > 0 else False
    # double / triple tops & bottoms
    if len(H) >= 2 and L:
        h1, h2 = H[-2], H[-1]; mids = [p for p in L if h1[0] < p[0] < h2[0]]
        if mids and abs(h1[1] - h2[1]) <= eq and is_top(h1[0], h1[1]) and min(h1[1], h2[1]) - mids[-1][1] >= 2 * atr and n - h2[0] <= 30:
            neck = mids[-1][1]; ht = max(h1[1], h2[1]) - neck
            st = "confirmed (neckline broken)" if c < neck - 0.1 * atr else "forming"
            if len(H) >= 3 and abs(H[-3][1] - h2[1]) <= eq: add("Triple top", -1, neck, neck - ht, st)
            else: add("Double top", -1, neck, neck - ht, st)
    if len(L) >= 2 and H:
        l1, l2 = L[-2], L[-1]; mids = [p for p in H if l1[0] < p[0] < l2[0]]
        if mids and abs(l1[1] - l2[1]) <= eq and is_bot(l1[0], l1[1]) and mids[-1][1] - max(l1[1], l2[1]) >= 2 * atr and n - l2[0] <= 30:
            neck = mids[-1][1]; ht = neck - min(l1[1], l2[1])
            st = "confirmed (neckline broken)" if c > neck + 0.1 * atr else "forming"
            if len(L) >= 3 and abs(L[-3][1] - l2[1]) <= eq: add("Triple bottom", 1, neck, neck + ht, st)
            else: add("Double bottom", 1, neck, neck + ht, st)
    # head and shoulders (top) / inverse
    if len(H) >= 3 and len(L) >= 2:
        s1, hd, s2 = H[-3], H[-2], H[-1]
        n1 = [p for p in L if s1[0] < p[0] < hd[0]]; n2 = [p for p in L if hd[0] < p[0] < s2[0]]
        if n1 and n2 and hd[1] > max(s1[1], s2[1]) + tol and abs(s1[1] - s2[1]) <= 2 * tol and n - s2[0] <= 30:
            f, _ = _line(n1[-1][:2], n2[-1][:2]); neck = f(n); ht = hd[1] - f(hd[0])
            st = "confirmed (neckline broken)" if c < neck - 0.1 * atr else "forming"
            add("Head and shoulders", -1, neck, neck - ht, st)
    if len(L) >= 3 and len(H) >= 2:
        s1, hd, s2 = L[-3], L[-2], L[-1]
        n1 = [p for p in H if s1[0] < p[0] < hd[0]]; n2 = [p for p in H if hd[0] < p[0] < s2[0]]
        if n1 and n2 and hd[1] < min(s1[1], s2[1]) - tol and abs(s1[1] - s2[1]) <= 2 * tol and n - s2[0] <= 30:
            f, _ = _line(n1[-1][:2], n2[-1][:2]); neck = f(n); ht = f(hd[0]) - hd[1]
            st = "confirmed (neckline broken)" if c > neck + 0.1 * atr else "forming"
            add("Inverse head and shoulders", 1, neck, neck + ht, st)
    # triangles, wedges, rectangles, broadening (last two highs and two lows inside 60 bars)
    Hc = [p for p in piv if p[2] == "H"]; Lc = [p for p in piv if p[2] == "L"]  # confirmed swings only
    if not found and len(Hc) >= 2 and len(Lc) >= 2 and n - min(Hc[-2][0], Lc[-2][0]) <= 60 \
            and max(Hc[-1][0], Lc[-1][0]) - min(Hc[-2][0], Lc[-2][0]) >= 15:
        H, L = Hc, Lc
        fu, mu = _line(H[-2][:2], H[-1][:2]); fl, ml = _line(L[-2][:2], L[-1][:2])
        span = n - min(H[-2][0], L[-2][0])
        up_v, lo_v = fu(n), fl(n); start = min(H[-2][0], L[-2][0]); height = fu(start) - fl(start)
        flat = lambda m: abs(m) * span < max(tol, 0.2 * abs(height))
        name = bias = None
        if flat(mu) and flat(ml): name, bias = "Rectangle", 0
        elif flat(mu) and ml > 0: name, bias = "Ascending triangle", 1
        elif mu < 0 and flat(ml): name, bias = "Descending triangle", -1
        elif mu < 0 < ml: name, bias = "Symmetrical triangle", 0
        elif mu > 0 and ml > 0 and ml > mu: name, bias = "Rising wedge", -1
        elif mu < 0 and ml < 0 and mu < ml: name, bias = "Falling wedge", 1
        elif mu > 0 > ml: name, bias = "Broadening formation", 0
        if name and height > 0 and up_v > lo_v:
            if c > up_v + 0.1 * atr: add(name, bias if bias else 1, up_v, up_v + height, "breakout up")
            elif c < lo_v - 0.1 * atr: add(name, bias if bias else -1, lo_v, lo_v - height, "breakdown")
            else: add(name, bias, up_v if bias >= 0 else lo_v, (up_v + height) if bias >= 0 else (lo_v - height), "forming",
                      f"range {lo_v:.2f}–{up_v:.2f}")
    # flags / pennants: sharp pole then tight counter-drift
    cl, hi, lo = d.Close.values, d.High.values, d.Low.values
    for look in range(4, 16):
        s = n - look
        if s - 10 < 0: break
        cons_hi, cons_lo = hi[s:n].max(), lo[s:n].min()  # consolidation excludes the latest bar
        pole_up = cl[s] - cl[s - 10:s].min(); pole_dn = cl[s - 10:s].max() - cl[s]
        if pole_up >= 4 * atr and cons_hi - cons_lo <= 0.5 * pole_up and cons_lo >= cl[s] - 0.5 * pole_up and lo[n] >= cons_lo:
            add("Bull flag", 1, cons_hi, cons_hi + pole_up, "breakout up" if c > cons_hi else "forming", f"pole {pole_up:.2f}"); break
        if pole_dn >= 4 * atr and cons_hi - cons_lo <= 0.5 * pole_dn and cons_hi <= cl[s] + 0.5 * pole_dn and hi[n] <= cons_hi:
            add("Bear flag", -1, cons_lo, cons_lo - pole_dn, "breakdown" if c < cons_lo else "forming", f"pole {pole_dn:.2f}"); break
    return found

def gaps(d, look=20):
    """Classify unfilled and recent gaps: breakaway, runaway, exhaustion, common."""
    out = []; h, l, c, atr = d.High.values, d.Low.values, d.Close.values, d.atr.values; n = len(d)
    for i in range(max(n - look, 11), n):
        up = l[i] > h[i - 1]; dn = h[i] < l[i - 1]
        if not (up or dn): continue
        size = (l[i] - h[i - 1]) if up else (l[i - 1] - h[i])
        if size < 0.2 * atr[i]: continue
        pre = d.iloc[i - 10:i]; base = pre.High.max() - pre.Low.min() < 3 * atr[i]
        ext = abs(c[i - 1] - d.ema20.iloc[i - 1]) > 3 * atr[i]
        filled = bool((l[i + 1:] <= h[i - 1]).any()) if up else bool((h[i + 1:] >= l[i - 1]).any())
        if base and ((up and c[i] > pre.High.max()) or (dn and c[i] < pre.Low.min())): kind = "breakaway"
        elif ext and filled: kind = "exhaustion"
        elif not base and not ext: kind = "runaway (continuation)"
        else: kind = "common"
        out.append({"bar": i, "dir": 1 if up else -1, "type": kind, "size": size, "filled": filled,
                    "edge": h[i - 1] if up else l[i - 1]})
    return out

def divergences(d, piv, fresh=10):
    """Regular and hidden divergences of RSI, MACD and OBV against the last two swing pivots."""
    out = []; n = len(d)
    for kind in ("H", "L"):
        ps = [p for p in piv if p[2] == kind][-2:]
        if len(ps) < 2 or n - 1 - ps[1][0] > fresh: continue
        (i1, p1, _), (i2, p2, _) = ps
        for ind in ("rsi", "macd", "obv"):
            if ind == "obv" and not d.has_vol.iloc[-1]: continue
            a, b = d[ind].iloc[i1], d[ind].iloc[i2]
            if pd.isna(a) or pd.isna(b): continue
            if kind == "H" and p2 > p1 and b < a: out.append((f"Bearish regular divergence: price higher high, {ind.upper()} lower high", -1))
            if kind == "H" and p2 < p1 and b > a: out.append((f"Bearish hidden divergence: price lower high, {ind.upper()} higher high (downtrend continuation)", -1))
            if kind == "L" and p2 < p1 and b > a: out.append((f"Bullish regular divergence: price lower low, {ind.upper()} higher low", 1))
            if kind == "L" and p2 > p1 and b < a: out.append((f"Bullish hidden divergence: price higher low, {ind.upper()} lower low (uptrend continuation)", 1))
    return out

# ================================================================ levels
def sr_levels(d, lookback=250, w=5):
    sub = d.iloc[-lookback:]; h, l = sub.High.values, sub.Low.values; pts = []
    for i in range(w, len(sub) - w):
        if h[i] == h[i - w:i + w + 1].max(): pts.append(h[i])
        if l[i] == l[i - w:i + w + 1].min(): pts.append(l[i])
    atr = float(sub.atr.iloc[-1]); pts.sort(); cl = []
    for p in pts:
        if cl and p - cl[-1][-1] <= 0.6 * atr: cl[-1].append(p)
        else: cl.append([p])
    lv = [{"price": float(np.mean(c)), "touches": len(c)} for c in cl]
    lv += [{"price": float(sub.High.max()), "touches": 1}, {"price": float(sub.Low.min()), "touches": 1}]
    merged = []
    for x in sorted(lv, key=lambda z: z["price"]):
        if merged and x["price"] - merged[-1]["price"] <= 0.3 * atr:
            if x["touches"] > merged[-1]["touches"]: merged[-1] = dict(x)
        else: merged.append(dict(x))
    c = float(d.Close.iloc[-1])
    sup = sorted([x for x in merged if x["price"] < c - 0.15 * atr], key=lambda x: -x["price"])[:4]
    res = sorted([x for x in merged if x["price"] > c + 0.15 * atr], key=lambda x: x["price"])[:4]
    return sup, res

def pivot_points(df, rule):
    """Classic, Fibonacci and Camarilla pivots from the last completed period."""
    if not isinstance(df.index, pd.DatetimeIndex): return None
    agg = df.resample(rule).agg({"High": "max", "Low": "min", "Close": "last"}).dropna()
    if len(agg) < 2: return None
    H, Lw, C = agg.iloc[-2][["High", "Low", "Close"]]; R = H - Lw; P = (H + Lw + C) / 3
    return {"period_hlc": [H, Lw, C], "classic": {"P": P, "R1": 2 * P - Lw, "S1": 2 * P - H, "R2": P + R, "S2": P - R, "R3": H + 2 * (P - Lw), "S3": Lw - 2 * (H - P)},
            "fibonacci": {"P": P, "R1": P + .382 * R, "S1": P - .382 * R, "R2": P + .618 * R, "S2": P - .618 * R, "R3": P + R, "S3": P - R},
            "camarilla": {"R3": C + R * 1.1 / 4, "S3": C - R * 1.1 / 4, "R4": C + R * 1.1 / 2, "S4": C - R * 1.1 / 2}}

def fib_levels(piv, last):
    P = list(piv) + ([last] if last else [])
    if len(P) < 2: return None
    a, b = P[-2], P[-1]; rng = b[1] - a[1]
    retr = {f"{r*100:.1f}%": b[1] - rng * r for r in (0.236, 0.382, 0.5, 0.618, 0.786)}
    ext = {f"{r:.3f}": a[1] + rng * r for r in (1.272, 1.618, 2.618)}
    return {"swing_from": a[1], "swing_to": b[1], "direction": "up" if rng > 0 else "down", "retracements": retr, "extensions": ext}

def vwaps(d, piv):
    """Session VWAP (intraday data) and anchored VWAP from the last swing high and swing low."""
    tp = (d.High + d.Low + d.Close) / 3; v = d.Volume if d.has_vol.iloc[-1] else pd.Series(1.0, index=d.index)
    out = {}
    if isinstance(d.index, pd.DatetimeIndex) and (d.index[-1] - d.index[-2]) < pd.Timedelta(hours=6):
        day = d.index[-1].normalize(); m = d.index.normalize() == day
        out["session_vwap"] = float((tp[m] * v[m]).sum() / v[m].sum())
    for kind in ("H", "L"):
        ps = [p for p in piv if p[2] == kind]
        if ps:
            i = ps[-1][0]; out[f"avwap_from_swing_{'high' if kind == 'H' else 'low'}"] = float((tp.iloc[i:] * v.iloc[i:]).sum() / v.iloc[i:].sum())
    out["volume_weighted"] = bool(d.has_vol.iloc[-1])
    return out

def volume_profile(d, lookback=120, bins=30):
    sub = d.iloc[-lookback:]
    if sub.Volume.fillna(0).sum() == 0: return None
    lo, hi = sub.Low.min(), sub.High.max(); edges = np.linspace(lo, hi, bins + 1); vol = np.zeros(bins)
    for _, r in sub.iterrows():
        a = max(0, min(bins - 1, int((r.Low - lo) / (hi - lo + 1e-12) * bins))); b = max(0, min(bins - 1, int((r.High - lo) / (hi - lo + 1e-12) * bins)))
        vol[a:b + 1] += (r.Volume or 0) / (b - a + 1)
    poc = int(vol.argmax()); tot = vol.sum(); acc = vol[poc]; u = dn = poc
    while acc < 0.7 * tot and (u < bins - 1 or dn > 0):
        nu = vol[u + 1] if u < bins - 1 else -1; nd = vol[dn - 1] if dn > 0 else -1
        if nu >= nd: u += 1; acc += nu
        else: dn -= 1; acc += nd
    return {"poc": (edges[poc] + edges[poc + 1]) / 2, "vah": edges[u + 1], "val": edges[dn]}

def rs_rrg(d, bench):
    if bench is None: return None
    j = d[["Close"]].join(bench.rename("B"), how="inner").dropna()
    if len(j) < 60: return None
    ratio = j.Close / j.B
    rsr = 100 * ratio.ewm(span=10, adjust=False).mean() / ratio.ewm(span=40, adjust=False).mean()
    rsm = 100 * rsr / rsr.shift(10)
    a, b = rsr.iloc[-1], rsm.iloc[-1]
    quad = "leading" if a > 100 and b > 100 else "weakening" if a > 100 else "lagging" if b < 100 else "improving"
    return {"rs_ratio": a, "rs_momentum": b, "quadrant": quad, "ratio_20bar_pct": (ratio.iloc[-1] / ratio.iloc[-21] - 1) * 100,
            "mansfield_rs": (ratio.iloc[-1] / ratio.rolling(min(len(ratio), 52 * 5 if len(ratio) > 300 else 50)).mean().iloc[-1] - 1) * 100}

def seasonality(df):
    if not isinstance(df.index, pd.DatetimeIndex) or (df.index[-1] - df.index[0]).days < 3 * 365: return None
    m = df.Close.resample("ME").last().pct_change().dropna()
    by = m.groupby(m.index.month); nxt = (df.index[-1].month % 12) + 1; cur = df.index[-1].month
    return {"this_month_avg_pct": float(by.mean().get(cur, np.nan) * 100), "this_month_up_pct": float((by.apply(lambda x: (x > 0).mean())).get(cur, np.nan) * 100),
            "next_month_avg_pct": float(by.mean().get(nxt, np.nan) * 100), "years": int(len(m) / 12)}

def candles_module():
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (here, os.path.join(here, "..", "..", "candlestick-call-analyst", "scripts"), os.getcwd()):
        if os.path.exists(os.path.join(p, "candles.py")):
            sys.path.insert(0, p)
            try:
                import candles
                return candles
            except Exception:
                return None
    return None

# ================================================================ confluence
def confluence(d, st, tl, pats, gp, divs, vw, piv_pts, fib, sup, res, rs, sent, htf_trend, cdl):
    x, p = d.iloc[-1], d.iloc[-2]; c = x.Close; atr = x.atr
    cat = {k: [] for k in ("trend", "momentum", "volume", "patterns", "location", "volatility", "rs_sentiment")}
    def s(k, txt, w): cat[k].append((txt, w))
    # ---- trend (Dow, MAs, ADX, Ichimoku, Supertrend, PSAR, Aroon)
    if st["trend"] == 1: s("trend", "Dow structure: higher highs and higher lows", 1.5)
    elif st["trend"] == -1: s("trend", "Dow structure: lower highs and lower lows", -1.5)
    for e, w in st["events"]: s("trend", e, 1.5 * w)
    if not pd.isna(x.ema200): s("trend", f"Price {'above' if c > x.ema200 else 'below'} 200 EMA", 1 if c > x.ema200 else -1)
    if not pd.isna(x.ema200): s("trend", f"50 EMA {'above' if x.ema50 > x.ema200 else 'below'} 200 EMA", 0.75 if x.ema50 > x.ema200 else -0.75)
    al = [x.ema9, x.ema21, x.ema50]
    if al[0] > al[1] > al[2]: s("trend", "EMA 9 > 21 > 50 stacked bullish", 0.75)
    elif al[0] < al[1] < al[2]: s("trend", "EMA 9 < 21 < 50 stacked bearish", -0.75)
    gc = (d.ema50 > d.ema200).astype(int).diff().iloc[-10:]
    if (gc == 1).any(): s("trend", "Golden cross (50 over 200) in the last 10 bars", 1)
    if (gc == -1).any(): s("trend", "Death cross (50 under 200) in the last 10 bars", -1)
    if x.adx >= 20: s("trend", f"ADX {x.adx:.0f} with {'+DI' if x.pdi > x.ndi else '-DI'} leading", 0.75 if x.pdi > x.ndi else -0.75)
    if not pd.isna(x.span_a):
        top, bot = max(x.span_a, x.span_b), min(x.span_a, x.span_b)
        if c > top: s("trend", "Ichimoku: price above the cloud", 0.75)
        elif c < bot: s("trend", "Ichimoku: price below the cloud", -0.75)
        else: s("trend", "Ichimoku: price inside the cloud (no trend)", 0)
        s("trend", f"Ichimoku: Tenkan {'above' if x.tenkan > x.kijun else 'below'} Kijun", 0.4 if x.tenkan > x.kijun else -0.4)
        s("trend", f"Ichimoku: future cloud {'bullish' if x.span_a_now > x.span_b_now else 'bearish'}", 0.3 if x.span_a_now > x.span_b_now else -0.3)
        if len(d) > 27: s("trend", f"Ichimoku: Chikou {'above' if c > d.Close.iloc[-27] else 'below'} price 26 bars ago", 0.3 if c > d.Close.iloc[-27] else -0.3)
    s("trend", f"Supertrend {'up' if x.st_dir == 1 else 'down'}", 0.75 if x.st_dir == 1 else -0.75)
    s("trend", f"Parabolic SAR {'below' if x.psar_bull else 'above'} price", 0.4 if x.psar_bull else -0.4)
    if not pd.isna(x.aroon_up):
        if x.aroon_up > 70 and x.aroon_dn < 30: s("trend", "Aroon up dominant", 0.4)
        elif x.aroon_dn > 70 and x.aroon_up < 30: s("trend", "Aroon down dominant", -0.4)
    for k, w in (("support_line", 1), ("resistance_line", -1)):
        if k in tl and tl[k]["broken"]: s("trend", f"{k.replace('_', ' ').capitalize()} broken", -w)
    if htf_trend: s("trend", f"Higher timeframe structure {'up' if htf_trend > 0 else 'down'}", 1.25 * htf_trend)
    # ---- momentum (RSI ranges & failure swings, MACD, stochastic, CCI, ROC, MFI, divergences)
    bull_range = d.rsi.iloc[-30:].min() >= 38; bear_range = d.rsi.iloc[-30:].max() <= 62
    if bull_range: s("momentum", "RSI holding the bull range (no dip under ~40 in 30 bars)", 0.75)
    if bear_range: s("momentum", "RSI capped in the bear range (no push over ~60 in 30 bars)", -0.75)
    if 50 < x.rsi <= 70: s("momentum", f"RSI {x.rsi:.0f} above 50", 0.5)
    elif 30 <= x.rsi < 50: s("momentum", f"RSI {x.rsi:.0f} below 50", -0.5)
    elif x.rsi > 70: s("momentum", f"RSI {x.rsi:.0f} overbought (strong, stretched)", 0.1)
    elif x.rsi < 30: s("momentum", f"RSI {x.rsi:.0f} oversold (weak, stretched)", -0.1)
    r = d.rsi.iloc[-15:].reset_index(drop=True)
    if r.min() < 30:
        seg = r.iloc[int(r.idxmin()):]
        if len(seg) > 3 and seg.iloc[1:-1].min() > 30 and x.rsi > seg.iloc[:-1].max() and x.rsi > 40:
            s("momentum", "RSI bullish failure swing (oversold, held above 30, broke its bounce high)", 0.75)
    if r.max() > 70:
        seg = r.iloc[int(r.idxmax()):]
        if len(seg) > 3 and seg.iloc[1:-1].max() < 70 and x.rsi < seg.iloc[:-1].min() and x.rsi < 60:
            s("momentum", "RSI bearish failure swing (overbought, held below 70, broke its dip low)", -0.75)
    s("momentum", f"MACD {'above' if x.macd > x.macd_sig else 'below'} signal", 0.5 if x.macd > x.macd_sig else -0.5)
    s("momentum", f"MACD {'above' if x.macd > 0 else 'below'} zero", 0.3 if x.macd > 0 else -0.3)
    if (x.macd - x.macd_sig) * (p.macd - p.macd_sig) < 0: s("momentum", f"Fresh MACD {'bullish' if x.macd > x.macd_sig else 'bearish'} crossover", 0.5 if x.macd > x.macd_sig else -0.5)
    if not pd.isna(x.stoch_k):
        if x.stoch_k > x.stoch_d and p.stoch_k <= p.stoch_d and x.stoch_k < 30: s("momentum", "Stochastic bullish cross in oversold zone", 0.6)
        if x.stoch_k < x.stoch_d and p.stoch_k >= p.stoch_d and x.stoch_k > 70: s("momentum", "Stochastic bearish cross in overbought zone", -0.6)
    if not pd.isna(x.cci):
        if x.cci > 100: s("momentum", f"CCI {x.cci:.0f} above +100 (strong)", 0.3)
        elif x.cci < -100: s("momentum", f"CCI {x.cci:.0f} below -100 (weak)", -0.3)
    if not pd.isna(x.roc): s("momentum", f"ROC(12) {x.roc:+.1f}%", 0.3 if x.roc > 0 else -0.3)
    if not pd.isna(x.willr):
        if x.willr > -20: s("momentum", "Williams %R overbought", -0.1)
        elif x.willr < -80: s("momentum", "Williams %R oversold", 0.1)
    for t, w in divs: s("momentum", t, 1.0 * w)
    # ---- volume
    if d.has_vol.iloc[-1]:
        o20 = d.obv.iloc[-1] - d.obv.iloc[-21]; s("volume", f"OBV {'rising' if o20 > 0 else 'falling'} over 20 bars", 0.5 if o20 > 0 else -0.5)
        a20 = d.adl.iloc[-1] - d.adl.iloc[-21]; s("volume", f"A/D line {'rising' if a20 > 0 else 'falling'}", 0.4 if a20 > 0 else -0.4)
        if not pd.isna(x.cmf): s("volume", f"Chaikin money flow {x.cmf:+.2f}", 0.5 if x.cmf > 0.05 else -0.5 if x.cmf < -0.05 else 0)
        if not pd.isna(x.mfi):
            if x.mfi > 80: s("volume", f"MFI {x.mfi:.0f} overbought", -0.2)
            elif x.mfi < 20: s("volume", f"MFI {x.mfi:.0f} oversold", 0.2)
        vr = d.vol_ratio.iloc[-2]  # last completed bar
        if vr >= 2.5 and d.tr.iloc[-2] > 1.5 * d.atr.iloc[-2]:
            s("volume", f"Climax volume ({vr:.1f}x) on a wide {'up' if d.Close.iloc[-2] > d.Open.iloc[-2] else 'down'} bar: possible exhaustion", -0.3 if d.Close.iloc[-2] > d.Open.iloc[-2] else 0.3)
        elif vr >= 1.5: s("volume", f"Volume {vr:.1f}x average on a {'green' if d.Close.iloc[-2] > d.Open.iloc[-2] else 'red'} bar", 0.5 if d.Close.iloc[-2] > d.Open.iloc[-2] else -0.5)
    for k, v in vw.items():
        if k in ("session_vwap", "avwap_from_swing_high", "avwap_from_swing_low"):
            s("volume", f"Price {'above' if c > v else 'below'} {k.replace('_', ' ')} ({v:.2f})", 0.4 if c > v else -0.4)
    # ---- patterns
    for pt in pats:
        w = pt["bias"] * (1.5 if "confirmed" in pt["status"] or "break" in pt["status"] else 0.6)
        s("patterns", f"{pt['pattern']} {pt['status']} (level {pt['breakout_level']:.2f}, target {pt['target']:.2f})", w)
    for g in gp:
        if g["type"].startswith("breakaway") or g["type"].startswith("runaway"):
            s("patterns", f"{g['type'].capitalize()} gap {'up' if g['dir'] > 0 else 'down'}{', filled' if g['filled'] else ', unfilled'}", 0.5 * g["dir"] * (0.5 if g["filled"] else 1))
        elif g["type"] == "exhaustion": s("patterns", f"Exhaustion gap {'up' if g['dir'] > 0 else 'down'} (filled)", -0.7 * g["dir"])
    for t, w in cdl: s("patterns", f"Candle: {t}", w)
    # ---- location (levels, pivots, Fibonacci, volume profile)
    if sup and c - sup[0]["price"] <= 1.0 * atr: s("location", f"Sitting on support {sup[0]['price']:.2f} ({sup[0]['touches']}x)", 0.75)
    if res and res[0]["price"] - c <= 1.0 * atr: s("location", f"Just under resistance {res[0]['price']:.2f} ({res[0]['touches']}x)", -0.75)
    if piv_pts:
        P = piv_pts["classic"]["P"]; s("location", f"Above period pivot {P:.2f}" if c > P else f"Below period pivot {P:.2f}", 0.3 if c > P else -0.3)
    if fib:
        for k, v in fib["retracements"].items():
            if k in ("38.2%", "50.0%", "61.8%") and abs(c - v) <= 0.5 * atr:
                s("location", f"At the {k} retracement {v:.2f} of the last swing", 0.5 if fib["direction"] == "up" else -0.5)
    # ---- volatility (state, not direction): squeeze readiness and stretch
    if bool(x.ttm_squeeze): s("volatility", "TTM squeeze on: Bollinger inside Keltner, breakout pending", 0)
    if x.bb_pct > 1: s("volatility", "Close above upper Bollinger band (band walk = strength)", 0.3)
    elif x.bb_pct < 0: s("volatility", "Close below lower Bollinger band (band walk = weakness)", -0.3)
    if not pd.isna(x.don20_hi) and c > x.don20_hi: s("volatility", "20-bar Donchian breakout", 0.6)
    if not pd.isna(x.don20_lo) and c < x.don20_lo: s("volatility", "20-bar Donchian breakdown", -0.6)
    # ---- relative strength & sentiment
    if rs:
        q = rs["quadrant"]; s("rs_sentiment", f"RRG quadrant vs benchmark: {q}", {"leading": 1, "improving": 0.5, "weakening": -0.5, "lagging": -1}[q])
    if sent.get("pcr") is not None:
        pc = sent["pcr"]
        if pc > 1.6: s("rs_sentiment", f"PCR {pc:.2f} extreme put-heavy (contrarian bullish)", 0.5)
        elif pc > 1.2: s("rs_sentiment", f"PCR {pc:.2f} put writing supportive", 0.4)
        elif pc < 0.7: s("rs_sentiment", f"PCR {pc:.2f} call-heavy (bearish, contrarian if extreme)", -0.4)
        else: s("rs_sentiment", f"PCR {pc:.2f} neutral-to-{'bearish' if pc < 1 else 'bullish'}", -0.15 if pc < 1 else 0.15)
    if sent.get("oi"):
        m = {"long_buildup": 0.6, "short_covering": 0.3, "short_buildup": -0.6, "long_unwinding": -0.3}
        if sent["oi"] in m: s("rs_sentiment", f"Futures OI: {sent['oi'].replace('_', ' ')}", m[sent["oi"]])
    return cat

def regime(d, st):
    x = d.iloc[-1]
    if x.adx >= 25 or st["trend"] != 0: return "trend"
    if x.adx < 20: return "range"
    return "transition"

WEIGHTS = {"trend": {"trend": 30, "momentum": 20, "volume": 15, "patterns": 15, "location": 10, "volatility": 5, "rs_sentiment": 5},
           "range": {"trend": 15, "momentum": 25, "volume": 10, "patterns": 15, "location": 25, "volatility": 5, "rs_sentiment": 5},
           "transition": {"trend": 22, "momentum": 22, "volume": 13, "patterns": 15, "location": 18, "volatility": 5, "rs_sentiment": 5}}

def score(cat, reg):
    comp = {}
    for k, items in cat.items():
        tot = sum(w for _, w in items); mx = sum(abs(w) for _, w in items) or 1
        comp[k] = max(-1, min(1, tot / max(mx, 2)))  # need 2+ points of evidence for a full ±1
    total = sum(comp[k] * w for k, w in WEIGHTS[reg].items())
    return round(total, 1), {k: round(v, 2) for k, v in comp.items()}

# ================================================================ setups & plan
def choose_setup(d, st, pats, reg, total, fib, sup, res, piv):
    x = d.iloc[-1]; c = float(x.Close); atr = float(x.atr); side = 1 if total > 0 else -1
    if abs(total) < 20: side = 0
    for pt in pats:
        if pt["bias"] and ("break" in pt["status"] or "confirmed" in pt["status"]) and pt["bias"] == side:
            return {"type": f"Breakout: {pt['pattern']}", "side": side, "trigger": pt["breakout_level"], "pattern_target": pt["target"]}
    if side == 0:
        if reg == "range" and sup and res:
            if c - sup[0]["price"] <= 0.75 * atr and x.rsi < 45: return {"type": "Range fade at support", "side": 1, "trigger": c}
            if res[0]["price"] - c <= 0.75 * atr and x.rsi > 55: return {"type": "Range fade at resistance", "side": -1, "trigger": c}
        return None
    near_mean = abs(c - x.ema21) <= 1.0 * atr or abs(c - x.ema50) <= 1.0 * atr
    if fib:
        near_mean = near_mean or any(abs(c - fib["retracements"][k]) <= 0.6 * atr for k in ("38.2%", "50.0%", "61.8%"))
    if st["trend"] == side and near_mean and ((side > 0 and 40 <= x.rsi <= 60) or (side < 0 and 40 <= x.rsi <= 60)):
        return {"type": "Trend pullback", "side": side, "trigger": float(x.High) if side > 0 else float(x.Low)}
    if any(("CHoCH" in e) for e, w in st["events"] if w == side):
        return {"type": "Reversal (change of character)", "side": side, "trigger": c}
    return {"type": "Trend continuation", "side": side, "trigger": c}

def trade_plan(d, setup, st, sup, res, fib, capital=None, risk_pct=1.0):
    if not setup: return None
    x = d.iloc[-1]; c = float(x.Close); atr = float(x.atr); side = setup["side"]
    trig = float(setup.get("trigger", c))
    entry = c if abs(trig - c) <= 0.3 * atr or (side > 0 and c > trig) or (side < 0 and c < trig) else trig + 0.05 * atr * side
    if side > 0:
        swing = st["last_low"][1] if st["last_low"] and st["last_low"][1] < entry - 0.5 * atr else None
        stops = [s for s in [(swing - 0.25 * atr) if swing else None, float(x.chand_long) if not pd.isna(x.chand_long) else None, entry - 2 * atr] if s and s < entry - 0.8 * atr]
        stop = max(stops) if stops else entry - 1.5 * atr
        risk = entry - stop
        cands = [r["price"] for r in res if r["price"] - entry >= risk]
        if setup.get("pattern_target") and setup["pattern_target"] > entry: cands.append(setup["pattern_target"])
        if fib and fib["direction"] == "up": cands += [v for v in fib["extensions"].values() if v - entry >= risk]
        cands = sorted(set(round(v, 4) for v in cands))
    else:
        swing = st["last_high"][1] if st["last_high"] and st["last_high"][1] > entry + 0.5 * atr else None
        stops = [s for s in [(swing + 0.25 * atr) if swing else None, float(x.chand_short) if not pd.isna(x.chand_short) else None, entry + 2 * atr] if s and s > entry + 0.8 * atr]
        stop = min(stops) if stops else entry + 1.5 * atr
        risk = stop - entry
        cands = [s["price"] for s in sup if entry - s["price"] >= risk]
        if setup.get("pattern_target") and setup["pattern_target"] < entry: cands.append(setup["pattern_target"])
        if fib and fib["direction"] == "down": cands += [v for v in fib["extensions"].values() if entry - v >= risk]
        cands = sorted(set(round(v, 4) for v in cands), reverse=True)
    tg = cands[:2]
    if not tg: tg = [entry + side * 1.5 * risk]
    if len(tg) < 2: tg.append(entry + side * max(2.5 * risk, abs(tg[0] - entry) + risk))
    rr = [abs(t - entry) / risk for t in tg]
    plan = {"setup": setup["type"], "side": "LONG" if side > 0 else "SHORT", "entry": entry,
            "entry_note": "enter now" if entry == c else f"enter only on a move {'above' if side > 0 else 'below'} {entry:.2f}",
            "stop": stop, "risk": risk, "risk_pct": risk / entry * 100, "targets": tg, "rr": rr,
            "trail": "Chandelier exit (22-bar extreme ± 3 ATR) or Supertrend, whichever is tighter after target 1"}
    if rr[0] < 1.5:
        better = stop + side * abs(tg[0] - stop) / 2.5
        plan["note"] = f"R:R to target 1 is {rr[0]:.1f}; better entry near {better:.2f}."
    if capital:
        q = min(int(capital * risk_pct / 100 / risk), int(capital / entry)); plan["size"] = {"qty": q, "max_loss": round(q * risk, 2)}
    return plan

# ================================================================ main analysis
def analyse(df, name, tf, bench=None, sent=None, capital=None, risk_pct=1.0, days=None):
    cfg = TF[tf]; sent = sent or {}
    if len(df) < 80: sys.exit(f"Only {len(df)} bars. Need at least 80 (250+ recommended).")
    d = indicators(df)
    piv, last = zigzag(d, cfg["zz"]); st = structure(d, piv, last)
    htf_trend = 0
    if isinstance(df.index, pd.DatetimeIndex):
        agg = df.resample(cfg["htf"]).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna()
        if len(agg) >= 40:
            ad = indicators(agg); hp, hl = zigzag(ad, 2.0); htf_trend = structure(ad, hp, hl)["trend"]
            if htf_trend == 0:
                htf_trend = 1 if ad.Close.iloc[-1] > ad.ema20.iloc[-1] > ad.ema50.iloc[-1] else -1 if ad.Close.iloc[-1] < ad.ema20.iloc[-1] < ad.ema50.iloc[-1] else 0
    tl = trendlines(d, piv); pats = chart_patterns(d, piv, last); gp = gaps(d); divs = divergences(d, piv)
    sup, res = sr_levels(d); pp = pivot_points(df, cfg["piv"]); fib = fib_levels(piv, last); vw = vwaps(d, piv)
    vp = volume_profile(d); rs = rs_rrg(d, bench); seas = seasonality(df)
    cdl = []; cm = candles_module()
    if cm:
        try:
            cd = cm.prepare(df, 20, 50); cps = cm.add_context(cd, cm.detect_candles(cd, start=len(cd) - 5), [{"price": s["price"]} for s in sup], [{"price": r["price"]} for r in res])
            for q in cps:
                if q["dir"] and q["i"] >= len(cd) - 2 and q["status"] in ("forming", "confirmed"):
                    cdl.append((f"{q['name']} ({q['status']}{', at level' if q['at_level'] else ''})", q["dir"] * q["rel"] / 3 * (1 if q["status"] == "confirmed" else 0.5)))
                elif q["dir"] and q["i"] >= len(cd) - 3 and q["status"] in ("failed", "invalidated"):
                    cdl.append((f"{q['name']} {q['status']}", -q["dir"] * 0.4))
        except Exception:
            pass
    cat = confluence(d, st, tl, pats, gp, divs, vw, pp, fib, sup, res, rs, sent, htf_trend, cdl)
    reg = regime(d, st); total, comp = score(cat, reg)
    if sent.get("vix") is not None and sent["vix"] > 20: cat["rs_sentiment"].append((f"India VIX {sent['vix']:.1f} > 20: halve position size", 0))
    v = "STRONG BUY" if total >= 45 else "BUY" if total >= 20 else "STRONG SELL" if total <= -45 else "SELL" if total <= -20 else "NO TRADE / WAIT"
    agree = sum(1 for k in ("trend", "momentum", "volume", "patterns") if comp[k] * total > 0 and abs(comp[k]) >= 0.25)
    conf = min(92, int(abs(total) * 0.6 + agree * 7 + (6 if htf_trend * total > 0 else 0)))
    if v.startswith("NO"): conf = min(conf, 40)
    setup = choose_setup(d, st, pats, reg, total, fib, sup, res, piv)
    plan = trade_plan(d, setup, st, sup, res, fib, capital, risk_pct)
    x = d.iloc[-1]; n_days = days or cfg["move_days"]
    hv = float(np.log(d.Close / d.Close.shift()).iloc[-20:].std() * np.sqrt(cfg["bars_year"]))
    hv_series = np.log(d.Close / d.Close.shift()).rolling(20).std() * np.sqrt(cfg["bars_year"])
    hv_pct = float((hv_series.iloc[-250:] < hv).mean() * 100) if len(hv_series.dropna()) > 50 else None
    iv = sent.get("iv"); vol_for_move = (iv / 100) if iv else hv
    em = float(x.Close * vol_for_move * np.sqrt(n_days / 252))
    lab = lambda i: d.index[i].strftime("%d %b %Y %H:%M").replace(" 00:00", "") if isinstance(d.index, pd.DatetimeIndex) else f"bar {i}"
    return {
        "instrument": name, "timeframe": tf, "hold": cfg["hold"], "as_of": lab(len(d) - 1), "close": num(x.Close),
        "verdict": v, "score": total, "confidence": conf, "regime": reg, "components": comp, "evidence": {k: [(t, round(w, 2)) for t, w in vv] for k, vv in cat.items()},
        "structure": {"trend": {1: "up", -1: "down", 0: "range/transition"}[st["trend"]], "phase": st["phase"],
                      "swings": [f"{lab(i)} {lbl} {pr:.2f}" for i, pr, lbl in st["labels"]],
                      "last_swing_high": num(st["last_high"][1]) if st["last_high"] else None,
                      "last_swing_low": num(st["last_low"][1]) if st["last_low"] else None,
                      "higher_tf": {1: "up", -1: "down", 0: "mixed"}[htf_trend]},
        "trendlines": {k: {kk: (num(vv) if isinstance(vv, float) else vv) for kk, vv in t.items()} for k, t in tl.items()},
        "chart_patterns": [{k: (num(v_) if isinstance(v_, float) else v_) for k, v_ in p.items()} for p in pats],
        "gaps": [{"when": lab(g["bar"]), "dir": g["dir"], "type": g["type"], "filled": g["filled"], "edge": num(g["edge"])} for g in gp],
        "divergences": [t for t, _ in divs],
        "levels": {"support": [num(s["price"]) for s in sup], "resistance": [num(r["price"]) for r in res],
                   "pivots": {k: {kk: num(vv) for kk, vv in v_.items()} for k, v_ in pp.items() if k != "period_hlc"} if pp else None,
                   "fibonacci": {"direction": fib["direction"], "from": num(fib["swing_from"]), "to": num(fib["swing_to"]),
                                 "retracements": {k: num(v_) for k, v_ in fib["retracements"].items()},
                                 "extensions": {k: num(v_) for k, v_ in fib["extensions"].items()}} if fib else None,
                   "vwap": {k: (num(v_) if isinstance(v_, float) else v_) for k, v_ in vw.items()},
                   "volume_profile": {k: num(v_) for k, v_ in vp.items()} if vp else None},
        "volatility": {"atr": num(x.atr), "atr_pct": num(x.atr / x.Close * 100), "hv20_annual_pct": num(hv * 100, 1),
                       "hv_percentile_1y": num(hv_pct, 0), "bb_bandwidth": num(x.bb_bw, 4), "ttm_squeeze": bool(x.ttm_squeeze),
                       "expected_move_1sd": num(em), "expected_move_days": n_days, "move_basis": "implied vol" if iv else "historical vol",
                       "range_1sd": [num(x.Close - em), num(x.Close + em)]},
        "oscillators": {k: num(x[k], 1) for k in ("rsi", "stoch_k", "stoch_d", "willr", "cci", "roc", "mfi", "adx", "pdi", "ndi", "aroon_up", "aroon_dn")},
        "relative_strength": {k: (num(v_) if isinstance(v_, float) else v_) for k, v_ in rs.items()} if rs else None,
        "seasonality": {k: num(v_, 1) if isinstance(v_, float) else v_ for k, v_ in seas.items()} if seas else None,
        "setup": setup["type"] if setup else None, "plan": {k: (num(v_) if isinstance(v_, float) else [num(i) for i in v_] if isinstance(v_, list) else v_) for k, v_ in plan.items()} if plan else None,
    }

def report(o):
    L = [f"## {o['instrument']} · {o['timeframe']} · {o['verdict']}",
         f"As of {o['as_of']} · close {o['close']} · score {o['score']}/100 · confidence {o['confidence']}% · regime {o['regime']}", ""]
    s = o["structure"]
    L.append(f"**Dow / structure:** trend {s['trend']}, phase {s['phase']}, higher timeframe {s['higher_tf']}. Swings: " + " → ".join(s["swings"][-4:]))
    L.append("| Category | Score | Key evidence |\n|---|---|---|")
    for k, v in o["components"].items():
        ev = sorted(o["evidence"][k], key=lambda t: -abs(t[1]))[:3]
        L.append(f"| {k} | {v:+.2f} | " + "; ".join(t for t, _ in ev) + " |")
    L.append("")
    if o["chart_patterns"]: L.append("**Chart patterns:** " + "; ".join(f"{p['pattern']} ({p['status']}, level {p['breakout_level']}, target {p['target']})" for p in o["chart_patterns"]))
    if o["divergences"]: L.append("**Divergences:** " + "; ".join(o["divergences"]))
    if o["gaps"]: L.append("**Gaps:** " + "; ".join(f"{g['when']} {g['type']} {'up' if g['dir'] > 0 else 'down'}{' (filled)' if g['filled'] else ''}" for g in o["gaps"][-4:]))
    tl = o["trendlines"]
    if tl: L.append("**Trendlines:** " + "; ".join(f"{k.replace('_', ' ')} at {v['value']}{' BROKEN' if v['broken'] else ''}" for k, v in tl.items()))
    lv = o["levels"]
    L.append(f"**Support:** {lv['support']} · **Resistance:** {lv['resistance']}")
    if lv["pivots"]: L.append(f"**Pivots (prior period, classic):** " + ", ".join(f"{k} {v}" for k, v in lv["pivots"]["classic"].items()))
    if lv["fibonacci"]: L.append(f"**Fibonacci ({lv['fibonacci']['direction']} {lv['fibonacci']['from']}→{lv['fibonacci']['to']}):** " + ", ".join(f"{k} {v}" for k, v in lv["fibonacci"]["retracements"].items()) + " · ext " + ", ".join(f"{k} {v}" for k, v in lv["fibonacci"]["extensions"].items()))
    L.append("**VWAP:** " + ", ".join(f"{k} {v}" for k, v in lv["vwap"].items()))
    vo = o["volatility"]
    L.append(f"**Volatility:** ATR {vo['atr']} ({vo['atr_pct']}%), HV20 {vo['hv20_annual_pct']}% (pctile {vo['hv_percentile_1y']}), squeeze {'ON' if vo['ttm_squeeze'] else 'off'}, 1σ {vo['expected_move_days']}-day range {vo['range_1sd'][0]}–{vo['range_1sd'][1]} ({vo['move_basis']})")
    osc = o["oscillators"]; L.append("**Oscillators:** " + ", ".join(f"{k} {v}" for k, v in osc.items()))
    if o["relative_strength"]: L.append(f"**Relative strength:** RRG {o['relative_strength']['quadrant']}, 20-bar {o['relative_strength']['ratio_20bar_pct']}%")
    if o["seasonality"]: L.append(f"**Seasonality ({o['seasonality']['years']}y):** this month avg {o['seasonality']['this_month_avg_pct']}% (up {o['seasonality']['this_month_up_pct']}% of years), next month {o['seasonality']['next_month_avg_pct']}%")
    L.append("")
    p = o["plan"]
    if p:
        L.append(f"### Setup: {p['setup']} · {p['side']}")
        L.append(f"- Entry {p['entry']} ({p['entry_note']}) · Stop {p['stop']} (risk {p['risk']}, {p['risk_pct']}%)")
        L.append(f"- Target 1 {p['targets'][0]} (R:R {p['rr'][0]}) · Target 2 {p['targets'][1]} (R:R {p['rr'][1]})")
        L.append(f"- Trail: {p['trail']}")
        if p.get("note"): L.append(f"- Note: {p['note']}")
        if p.get("size"): L.append(f"- Size {p['size']['qty']} · max loss {p['size']['max_loss']}")
    else:
        L.append("### No trade: evidence too weak or conflicting. Watch the levels above for a breakout, breakdown or reversal pattern.")
    return "\n".join(L)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol"); ap.add_argument("--csv"); ap.add_argument("--name")
    ap.add_argument("--tf", default="swing", choices=list(TF))
    ap.add_argument("--benchmark", help="yfinance symbol or CSV path")
    ap.add_argument("--pcr", type=float); ap.add_argument("--vix", type=float); ap.add_argument("--iv", type=float, help="implied vol %% for expected move")
    ap.add_argument("--oi", choices=["long_buildup", "short_buildup", "short_covering", "long_unwinding"])
    ap.add_argument("--days", type=int, help="horizon in days for the expected move")
    ap.add_argument("--capital", type=float); ap.add_argument("--risk", type=float, default=1.0)
    ap.add_argument("--json")
    a = ap.parse_args(); cfg = TF[a.tf]
    if a.csv: df = load_csv(a.csv)
    elif a.symbol: df = load_yf(a.symbol, cfg["interval"], cfg["period"])
    else: sys.exit("Pass --symbol or --csv")
    bench = None
    if a.benchmark:
        bench = (load_csv(a.benchmark) if a.benchmark.endswith(".csv") else load_yf(a.benchmark, cfg["interval"], cfg["period"])).Close
    o = analyse(df, a.name or a.symbol or a.csv, a.tf, bench, {"pcr": a.pcr, "vix": a.vix, "oi": a.oi, "iv": a.iv}, a.capital, a.risk, a.days)
    print(report(o))
    if a.json:
        with open(a.json, "w") as fh: json.dump(o, fh, indent=2, default=str)

if __name__ == "__main__":
    main()
