"""Index options: kaunsi shart dheeli karne par calls badhti hain aur accuracy nahi girti? (60 din, 15-min)"""
import os, sys, datetime as dt, warnings
warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
import numpy as np, pandas as pd, yfinance as yf
import calls as C

IDX = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK", "SENSEX": "^BSESN",
       "FINNIFTY": "NIFTY_FIN_SERVICE.NS", "MIDCPNIFTY": "NIFTY_MID_SELECT.NS", "BANKEX": "BSE-BANK.BO"}
IST = C.IST
D15 = yf.download(list(IDX.values()), period="60d", interval="15m", group_by="ticker", progress=False, auto_adjust=False, threads=False)
DD = yf.download(list(IDX.values()), period="2y", interval="1d", group_by="ticker", progress=False, auto_adjust=False, threads=False)
def fr(d, t):
    try: df = d[t][["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"]).astype(float)
    except Exception: return None
    if df.index.tz is None: df.index = df.index.tz_localize("UTC")
    return df.tz_convert(IST) if len(df) else None
mk15 = fr(D15, "^NSEI")

def gates(sig, df, daily, mk, ts):
    """Har shart ka True/False alag."""
    buy = sig["side"] == "BUY"; g = {}
    g["adx22"] = sig["adx"] >= 22; g["adx18"] = sig["adx"] >= 18
    g["di"] = (sig["pdi"] > sig["mdi"]) if buy else (sig["mdi"] > sig["pdi"])
    R = sig["rsi"]; g["rsi"] = (52 <= R <= 72) if buy else (28 <= R <= 48)
    rng = sig["high"] - sig["low"]; pos = (sig["last"] - sig["low"]) / rng if rng > 0 else 0.5
    g["candle"] = (sig["last"] > sig["open"] and pos >= 0.6) if buy else (sig["last"] < sig["open"] and pos <= 0.4)
    g["h1"] = bool(C._trend_ok(C._hourly(df), sig["side"], 20, 50 if len(df) >= 240 else 30))
    dc = daily["Close"]; dc = dc[dc.index.date < ts.date()]
    e20 = float(C.ema(dc, 20).iloc[-1]) if len(dc) > 25 else None
    g["daily"] = e20 is not None and ((sig["last"] >= e20) if buy else (sig["last"] <= e20))
    m = mk[mk.index <= ts]["Close"]; me = float(C.ema(m, 20).iloc[-1])
    g["nifty"] = (float(m.iloc[-1]) >= me) if buy else (float(m.iloc[-1]) <= me)
    return g

ALL = ["adx22", "di", "rsi", "candle", "h1", "daily", "nifty"]
REL = ["adx22", "di", "rsi", "daily", "nifty"]   # candle + 1h hata kar
VAR = {  # naam: (min score, shartein, max/din, SL floor %, T1 R, T2 R)
    "A abhi: sab, SL1%, 1.5R/3R": (85, ALL, 1, 1.0, 1.5, 3.0),
    "B sab, SL0.35%, 1.5R/3R": (85, ALL, 1, 0.35, 1.5, 3.0),
    "C sab, SL0.5%, 1.5R/3R": (85, ALL, 1, 0.5, 1.5, 3.0),
    "D sab, SL0.35%, 1R/2R": (85, ALL, 1, 0.35, 1.0, 2.0),
    "E dheela(80,-candle,-1h), SL0.35%, 1.5R/3R": (80, REL, 1, 0.35, 1.5, 3.0),
    "F dheela, SL0.5%, 1.5R/3R": (80, REL, 1, 0.5, 1.5, 3.0),
    "G dheela, SL0.35%, 1R/2R": (80, REL, 1, 0.35, 1.0, 2.0),
    "H dheela, SL0.5%, 1R/2R": (80, REL, 1, 0.5, 1.0, 2.0),
    "I dheela, SL0.35%, 1R/2R, 2/din": (80, REL, 2, 0.35, 1.0, 2.0),
}
W0, W1, SQ = dt.time(9, 30), dt.time(14, 45), dt.time(15, 15)

def sim(df, i, side, e, r, m1=1.5, m2=3.0):
    sgn = 1 if side == "BUY" else -1; t1, t2, sl = e + sgn * m1 * r, e + sgn * m2 * r, e - sgn * r
    day = df.index[i].date(); st = "open"; s = sl
    for k in range(i + 1, len(df)):
        ts = df.index[k]
        if ts.date() != day or ts.time() >= SQ: break
        hi, lo = (df.High.iat[k], df.Low.iat[k]) if sgn > 0 else (df.Low.iat[k], df.High.iat[k])
        if sgn * (lo - s) <= 0: return (0.0 if st == "t1" else -1.0), k, st != "open"
        if st == "open" and sgn * (hi - t1) >= 0: st, s = "t1", e
        if sgn * (hi - t2) >= 0: return m2, k, True
    k = min(k, len(df) - 1); last = df.Close.iat[k - 1] if df.index[k].date() != day or df.index[k].time() >= SQ else df.Close.iat[k]
    mv = sgn * (last - e) / r
    return (max(mv, 0.0) if st == "t1" else mv), k, st != "open"

rows = []
for name, t in IDX.items():
    df, dd = fr(D15, t), fr(DD, t)
    if df is None or dd is None or len(df) < 300:
        print(f"{name}: data nahi ({t})"); continue
    print(f"{name}: {len(df)} bars, {df.index[0].date()} se {df.index[-1].date()}", flush=True)
    state = {v: {"busy": -1, "cnt": {}} for v in VAR}
    for i in range(200, len(df) - 1):
        ts = df.index[i]; ct = (ts + pd.Timedelta(minutes=15)).time()
        if not (W0 < ct <= W1): continue
        win = df.iloc[: i + 1].iloc[-700:]
        sig = C.score_signal(win)
        if not sig or sig["score"] < 80: continue
        g = gates(sig, win, dd, mk15, ts)
        e = sig["last"]; sgn = 1 if sig["side"] == "BUY" else -1
        lvl = (sig["swing_low"] - 0.1 * sig["atr"]) if sgn > 0 else (sig["swing_high"] + 0.1 * sig["atr"])
        base = min(abs(e - lvl), e * 0.02)
        cache = {}
        for v, (ms, req, mx, fl, m1, m2) in VAR.items():
            S = state[v]
            if sig["score"] < ms or not all(g[x] for x in req): continue
            if i <= S["busy"] or S["cnt"].get(ts.date(), 0) >= mx: continue
            r = max(base, e * fl / 100)
            key = (round(r, 4), m1, m2)
            if key not in cache: cache[key] = sim(df, i, sig["side"], e, r, m1, m2)
            R, k, t1hit = cache[key]
            S["busy"] = k; S["cnt"][ts.date()] = S["cnt"].get(ts.date(), 0) + 1
            rows.append({"variant": v, "index": name, "time": ts, "side": sig["side"], "R": R, "t1": t1hit,
                         "risk_pct": r / e * 100, "pct": R * r / e * 100})
out = pd.DataFrame(rows)
ndays = len(set(mk15.index.date))
print(f"\n{ndays} trading din. R = SL ki doori ke guna me kamai (T1 1.5R, T2 3R). Spot ke hisaab se, option premium nahi.\n")
for v in VAR:
    g = out[out.variant == v]
    if not len(g): print(f"{v}: 0 calls"); continue
    pf = g.R[g.R > 0].sum() / max(1e-9, -g.R[g.R < 0].sum())
    print(f"{v:32} {len(g):3} calls ({len(g)/ndays:.2f}/din) | T1 hit {g.t1.mean():4.0%} | SL {(g.R <= -0.99).mean():4.0%} | "
          f"jeet {(g.R > 0).mean():4.0%} | avg {g.R.mean():+.2f}R ({g.pct.mean():+.2f}% spot) | SL avg {g.risk_pct.mean():.2f}% | PF {pf:.2f} | " +
          " ".join(f"{n}:{len(x)}/{x.R.mean():+.2f}" for n, x in g.groupby("index")))
