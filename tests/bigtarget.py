"""
Head-to-head backtest (koi Telegram message nahi):
  BOT_OLD  : bot ke purane niyam (score >= 75)
  BOT_NEW  : bot ke naye niyam (score 85-100 + 8 shartein)
  TCM_INTRA: trade-call-master, intraday (daily se disha, 15-min se entry), sirf grade A+/A
  TCM_SWING: trade-call-master, swing (daily chart, 15 din tak hold), sirf grade A+/A

Sabke liye ek jaise exit niyam, do tarah se:
  full : poori quantity -> T1 ke baad SL cost par, T2 par poora exit (bot abhi aise karta hai)
  half : T1 par 50% booking, baaki ka SL cost par, T2 par exit (trade-call-master ka tareeka)
Intraday calls 3:15 PM (MCX 11:15 PM) par square-off. Ek instrument ki din mein ek hi call.

Usage: python tests/compare.py CHUNK TOTAL   -> tests/out/trades_CHUNK.csv
"""
import os, sys, datetime as dt, warnings
warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, os.path.join(HERE, "tcm"))
import numpy as np, pandas as pd, yfinance as yf
import calls as C
import ta_pro as T, tradebot as TB

chunk, total = int(sys.argv[1]), int(sys.argv[2])
IST = C.IST

# ---------------- universe ----------------
U = [(n, y, "INDEX_OPT", 0.05) for n, y, *_ in C.INDEX_OPTIONS]
U += [(s, f"{s}.NS", "STOCK", 0.05) for s in C.NIFTY50]
U += [(s, f"{s}.NS", "STOCK_FUT", 0.05) for s in C.FNO_STOCKS if s not in C.NIFTY50]
U += [(n, y, "COMMODITY", t) for n, y, _, _, t, _ in C.COMMODITIES]
mine = [u for i, u in enumerate(U) if i % total == chunk]
print(f"chunk {chunk}/{total}: {len(mine)} instruments", flush=True)

def dl(tickers, period, interval):
    d = yf.download(sorted(set(tickers)), period=period, interval=interval, group_by="ticker",
                    progress=False, auto_adjust=False, threads=True)
    return d

def fr(data, t):
    df = C._frame(data, t)
    if df is None: return None
    if df.index.tz is None: df = df.set_axis(df.index.tz_localize("UTC").tz_convert(IST))
    return df[["Open", "High", "Low", "Close", "Volume"]].astype(float)

n50 = [f"{s}.NS" for s in C.NIFTY50]
D15 = dl([u[1] for u in mine] + ["^NSEI"], "60d", "15m")
VIX = fr(dl(["^INDIAVIX"], "2y", "1d"), "^INDIAVIX")
DD = dl([u[1] for u in mine] + n50 + ["^NSEI"], "2y", "1d")

# breadth200: pichhle din tak Nifty 50 ke kitne % shares 200-DMA ke upar (look-ahead nahi)
closes = pd.DataFrame({t: fr(DD, t)["Close"] for t in n50 if fr(DD, t) is not None})
closes.index = closes.index.date
above50 = (closes > closes.rolling(50).mean()).astype(float).where(closes.rolling(50).count() >= 50)
b50 = (above50.sum(axis=1) / above50.count(axis=1).replace(0, np.nan) * 100).shift(1)
above = (closes > closes.rolling(200).mean()).astype(float).where(closes.rolling(200).count() >= 200)
cnt = above.count(axis=1).astype(float).replace(0, np.nan)
b200 = (above.sum(axis=1).astype(float) / cnt * 100).shift(1)   # aaj ke liye kal ka
print(f"breadth200 aaj: {b200.dropna().iloc[-1]:.1f}% ({len(closes.columns)} shares)", flush=True)
def breadth_on(day):
    s = b200[b200.index <= day].dropna()
    return float(s.iloc[-1]) if len(s) else None

mk15 = fr(D15, "^NSEI"); mkD = fr(DD, "^NSEI")


# ---------------- market posture (pichhle din tak ka data, koi look-ahead nahi) ----------------
def posture(day):
    """+1 = BUY ka maahaul, -1 = SELL ka, 0 = mixed. Nifty trend + breadth(50DMA) + VIX."""
    nd = mkD[mkD.index.date < day]["Close"]
    if len(nd) < 60: return 0
    c, e20, e50 = nd.iloc[-1], C.ema(nd, 20).iloc[-1], C.ema(nd, 50).iloc[-1]
    b = b50[b50.index <= day].dropna(); b = float(b.iloc[-1]) if len(b) else 50
    v = VIX[VIX.index.date < day]["Close"] if VIX is not None else None
    vix_up = v is not None and len(v) > 6 and v.iloc[-1] > v.iloc[-6] * 1.1
    if c > e20 > e50 and b >= 55 and not vix_up: return 1
    if c < e20 < e50 and b <= 45: return -1
    return 0

def run(df, i, side, e, r, mode, max_days):
    """mode 'fixed': T1 1.5R/T2 3R; 'trail': 1R par SL cost, 2R ke baad SL = peak - 1R. Max favourable R bhi."""
    sg = 1 if side == "BUY" else -1
    sl = e - sg * r; peak = 0.0; st = "open"; day0 = df.index[i].date(); days = [day0]
    t1, t2 = e + sg * 1.5 * r, e + sg * 3 * r
    for k in range(i + 1, len(df)):
        ts = df.index[k]
        if ts.date() not in days:
            if len(days) >= max_days: break
            days.append(ts.date())
        if ts.time() >= dt.time(15, 15) and len(days) >= max_days: break
        hi, lo = (df.High.iat[k], df.Low.iat[k]) if sg > 0 else (df.Low.iat[k], df.High.iat[k])
        if sg * (lo - sl) <= 0:
            ex = sg * (sl - e) / r
            return ex, peak
        peak = max(peak, sg * (hi - e) / r)
        if mode == "fixed":
            if st == "open" and sg * (hi - t1) >= 0: st, sl = "t1", e
            if sg * (hi - t2) >= 0: return 3.0, peak
        else:
            if peak >= 1.0 and sg * (sl - e) < 0: sl = e
            if peak >= 2.0: sl = max(sl, e + sg * (peak - 1.0) * r) if sg > 0 else min(sl, e + sg * (peak - 1.0) * r)
    k = min(k, len(df) - 1)
    return sg * (df.Close.iat[k - 1] - e) / r, peak

VARS = {  # naam: (posture filter, mode, max din)
    "A abhi: fixed 1.5R/3R, intraday": (False, "fixed", 1),
    "B + posture filter": (True, "fixed", 1),
    "C trailing, intraday": (False, "trail", 1),
    "D posture + trailing, intraday": (True, "trail", 1),
    "E posture + trailing, 3 din tak": (True, "trail", 3),
    "F posture + trailing, 5 din tak": (True, "trail", 5),
    "G posture + fixed 1.5R/3R, 5 din tak": (True, "fixed", 5),
}
rows = []
for name, y, seg, tick in mine:
    if seg == "COMMODITY": continue
    df = fr(D15, y); dd = fr(DD, y)
    if df is None or dd is None or len(df) < 300: continue
    days = sorted(set(df.index.date))[-40:]
    done = set()
    for i in range(150, len(df) - 1):
        ts = df.index[i]; day = ts.date(); ct = (ts + pd.Timedelta(minutes=15)).time()
        if day not in days or day in done or not (dt.time(9, 30) < ct <= dt.time(14, 45)): continue
        win = df.iloc[: i + 1].iloc[-700:]
        sig = C.score_signal(win)
        if not sig or sig["score"] < 85: continue
        ok, _ = C.confirm(sig, seg, "intraday", win, dd[dd.index.date <= day], mk15[mk15.index <= ts], None)
        if not ok: continue
        done.add(day)
        sg = 1 if sig["side"] == "BUY" else -1; e = sig["last"]
        lvl = (sig["swing_low"] - 0.1 * sig["atr"]) if sg > 0 else (sig["swing_high"] + 0.1 * sig["atr"])
        r = max(min(abs(e - lvl), e * 0.02), e * C.MIN_RISK_PCT.get(seg, 1.0) / 100)
        p = posture(day)
        for v, (pf, mode, md) in VARS.items():
            if pf and p != sg: continue
            R, peak = run(df, i, sig["side"], e, r, mode, md)
            rows.append({"variant": v, "name": name, "segment": seg, "time": ts, "side": sig["side"], "R": round(R, 3), "peak": round(peak, 3)})
    print(f"  {name}: done", flush=True)
os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
pd.DataFrame(rows).to_csv(os.path.join(HERE, "out", f"big_{chunk}.csv"), index=False)
print(f"{len(rows)} rows", flush=True)
