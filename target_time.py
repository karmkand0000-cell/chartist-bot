"""
Target tak pahunchne ka samay — koi andaza nahi, do aadhar:

1) PRICE DATA: share ke apne pichhle 3 saal (750 trading din) mein, har din se shuru karke,
   target jitni tezi (%) kitne trading dino mein aayi -> median. 20 se kam misaal = None.
2) FUNDAMENTALS: munafe (net profit) ki growth g = min(3 saal CAGR, TTM growth). P/E wahi rahe
   to share ka bhav munafe ke saath badhta hai: samay = ln(target/entry) / ln(1+g) saal.
   Growth data na mile ya g <= 0 -> None.

Kisi bhi aadhar ka data na mile to call mein samay nahi likha jaata aur investment call nahi jaati.
"""
import math

import numpy as np

TRADING_DAYS = 252


def data_days(df, entry, target, max_wait=250, lookback=750, min_cases=20):
    """Return (median_days, hit_rate) ya (None, 0)."""
    pct = (target / entry - 1) * 100
    h, c = df["High"].values, df["Close"].values
    n = len(df)
    days, tries = [], 0
    for i in range(max(0, n - lookback - max_wait), n - max_wait):
        tries += 1
        need = c[i] * (1 + pct / 100)
        for k in range(1, max_wait + 1):
            if h[i + k] >= need:
                days.append(k)
                break
    if len(days) < min_cases or not tries:
        return None, 0.0
    return int(np.median(days)), len(days) / tries


def profit_growth(ticker):
    """Yahoo Finance ke financial statements se (3Y CAGR, TTM growth) in %. Na mile to (None, None)."""
    import yfinance as yf
    t = yf.Ticker(ticker)
    g3 = gt = None
    try:
        a = t.income_stmt.loc["Net Income"].dropna().sort_index()
        if len(a) >= 4 and a.iloc[-4] > 0 and a.iloc[-1] > 0:
            g3 = ((a.iloc[-1] / a.iloc[-4]) ** (1 / 3) - 1) * 100
    except Exception:
        pass
    try:
        q = t.quarterly_income_stmt.loc["Net Income"].dropna().sort_index()
        if len(q) >= 8 and q.iloc[-8:-4].sum() > 0:
            gt = (q.iloc[-4:].sum() / q.iloc[-8:-4].sum() - 1) * 100
    except Exception:
        pass
    return g3, gt


def fundamental_days(entry, target, growth_pct):
    """P/E sthir maan kar, munafe ki growth se target tak trading din. growth_pct None/<=0 -> None."""
    if growth_pct is None or growth_pct <= 0 or target <= entry:
        return None
    years = math.log(target / entry) / math.log(1 + growth_pct / 100)
    return round(years * TRADING_DAYS)


def conservative_growth(g3, gt):
    vals = [g for g in (g3, gt) if g is not None]
    return min(vals) if vals else None


def fmt_days(d):
    if d is None:
        return None
    return f"~{round(d / 5)} hafte" if d < 45 else f"~{round(d / 21)} mahine"


def target_time_lines(df, ticker, entry, t1, t2, growth_pct=None):
    """Call mein sirf ek line: 'Target time: T1 ~X | T2 ~Y' (price data ka samay).
    Fundamentals (profit growth) andar check hote hain: growth data na mile ya g <= 0 ho to
    None (call nahi bhejni). Call mein vistar ya tareeka nahi likha jaata."""
    d1, _ = data_days(df, entry, t1)
    d2, _ = data_days(df, entry, t2)
    if growth_pct is None:
        growth_pct = conservative_growth(*profit_growth(ticker))
    f1, f2 = fundamental_days(entry, t1, growth_pct), fundamental_days(entry, t2, growth_pct)
    if None in (d1, d2, f1, f2):
        return None
    return [f"   Target time: T1 ~{d1} trading din ({fmt_days(d1)}) | T2 ~{d2} trading din ({fmt_days(d2)})"]
