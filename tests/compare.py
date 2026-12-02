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
DD = dl([u[1] for u in mine] + n50 + ["^NSEI"], "2y", "1d")

# breadth200: pichhle din tak Nifty 50 ke kitne % shares 200-DMA ke upar (look-ahead nahi)
closes = pd.DataFrame({t: fr(DD, t)["Close"] for t in n50 if fr(DD, t) is not None})
closes.index = closes.index.date
above = (closes > closes.rolling(200).mean()).astype(float).where(closes.rolling(200).count() >= 200)
cnt = above.count(axis=1).astype(float).replace(0, np.nan)
b200 = (above.sum(axis=1).astype(float) / cnt * 100).shift(1)   # aaj ke liye kal ka
print(f"breadth200 aaj: {b200.dropna().iloc[-1]:.1f}% ({len(closes.columns)} shares)", flush=True)
def breadth_on(day):
    s = b200[b200.index <= day].dropna()
    return float(s.iloc[-1]) if len(s) else None

mk15 = fr(D15, "^NSEI"); mkD = fr(DD, "^NSEI")

# ---------------- trade simulator ----------------
def simulate(df, i, side, entry, stop, t1, t2, sq_time, trigger=False, hold_bars=None):
    """Return dict(full=R, half=R) ya None (entry nahi hui)."""
    o, h, l, c = (df[k].values for k in ("Open", "High", "Low", "Close"))
    idx = df.index; n = len(df); day = idx[i].date()
    j = i + 1
    if trigger:   # entry tabhi jab agle 3 bars mein trigger level toote
        fill = None
        for k in range(j, min(j + 3, n)):
            if hold_bars is None and (idx[k].date() != day or idx[k].time() >= sq_time): break
            if (side > 0 and h[k] >= entry) or (side < 0 and l[k] <= entry):
                fill = max(entry, o[k]) if side > 0 else min(entry, o[k]); j = k; break
        if fill is None: return None
    else:
        fill = entry
    risk = abs(fill - stop)
    if risk <= 0 or side * (t1 - fill) <= 0 or side * (fill - stop) <= 0: return None
    full = half = None; hb = False; fs = hs = stop; fstate = "open"
    end = n if hold_bars is None else min(n, j + hold_bars)
    last_k = j
    for k in range(j, end):
        if hold_bars is None and (idx[k].date() != day or idx[k].time() >= sq_time): break
        last_k = k
        hi, lo = (h[k], l[k]) if side > 0 else (l[k], h[k])
        if full is None:
            if side * (lo - fs) <= 0: full = 0.0 if fstate == "t1" else -1.0
            else:
                if fstate == "open" and side * (hi - t1) >= 0: fstate, fs = "t1", fill
                if side * (hi - t2) >= 0: full = side * (t2 - fill) / risk
        if half is None:
            if side * (lo - hs) <= 0: half = (0.5 * side * (t1 - fill) / risk) if hb else -1.0
            else:
                if not hb and side * (hi - t1) >= 0: hb, hs = True, fill
                if hb and side * (hi - t2) >= 0: half = 0.5 * side * (t1 - fill) / risk + 0.5 * side * (t2 - fill) / risk
        if full is not None and half is not None: break
    ex = c[last_k]
    mv = side * (ex - fill) / risk
    if full is None: full = mv if fstate == "open" else max(mv, 0.0)
    if half is None: half = (0.5 * side * (t1 - fill) / risk + 0.5 * max(mv, 0.0)) if hb else mv
    return {"full": round(full, 3), "half": round(half, 3)}

rows = []
def rec(strat, name, seg, ts, side, grade, res, extra=""):
    rows.append({"strategy": strat, "name": name, "segment": seg, "time": ts, "side": "BUY" if side > 0 else "SELL",
                 "grade": grade, "R_full": res["full"], "R_half": res["half"], "note": extra})

# ---------------- intraday strategies ----------------
for name, y, seg, tick in mine:
    df = fr(D15, y); dd = fr(DD, y)
    if df is None or dd is None or len(df) < 300:
        print(f"  {name}: data nahi", flush=True); continue
    scale = 1.0
    nse = seg != "COMMODITY"
    W0, W1 = (dt.time(9, 30), dt.time(14, 45)) if nse else (dt.time(9, 30), dt.time(22, 45))
    SQ = dt.time(15, 15) if nse else dt.time(23, 15)
    days = sorted(set(df.index.date))[-25:]
    done = {"BOT_OLD": set(), "BOT_NEW": set(), "TCM_INTRA": set()}
    daily_dir = {}
    is_idx = seg in ("INDEX_OPT", "COMMODITY")
    for i in range(150, len(df) - 1):
        ts = df.index[i]; day = ts.date()
        close_t = (ts + pd.Timedelta(minutes=15)).time()
        if day not in days or not (W0 < close_t <= W1): continue
        win = df.iloc[: i + 1]
        dd_up = dd[dd.index.date < day]          # sirf pichhle din tak ka daily data
        # --- bot
        sig = C.score_signal(win.iloc[-700:])
        if sig:
            if day not in done["BOT_OLD"] and sig["score"] >= 75:
                p = C.make_plan(sig, "intraday", tick)
                s = 1 if sig["side"] == "BUY" else -1
                r = simulate(df, i, s, p["entry"], p["sl"], p["t1"], p["t2"], SQ)
                if r: rec("BOT_OLD", name, seg, ts, s, sig["score"], r); done["BOT_OLD"].add(day)
            if day not in done["BOT_NEW"] and sig["score"] >= 85:
                mk = mk15[mk15.index <= ts] if nse else None
                ok, why = C.confirm(sig, seg, "intraday", win.iloc[-700:], dd[dd.index.date <= day], mk, None)
                if ok:
                    p = C.make_plan(sig, "intraday", tick, C.MIN_RISK_PCT.get(seg, 0))
                    s = 1 if sig["side"] == "BUY" else -1
                    r = simulate(df, i, s, p["entry"], p["sl"], p["t1"], p["t2"], SQ)
                    if r: rec("BOT_NEW", name, seg, ts, s, sig["score"], r); done["BOT_NEW"].add(day)
        # --- trade-call-master intraday
        if day in done["TCM_INTRA"] or len(dd_up) < 260: continue
        if day not in daily_dir:
            try:
                od = T.analyse(dd_up.iloc[-400:], name, "swing")
                daily_dir[day] = 1 if od["score"] >= 20 else (-1 if od["score"] <= -20 else 0)
            except SystemExit:
                daily_dir[day] = 0
        if daily_dir[day] == 0: continue
        try:
            o = T.analyse(win.iloc[-300:], name, "intraday")
        except SystemExit:
            continue
        if not o.get("plan"): continue
        ctx = {"breadth200": breadth_on(day) if nse else None, "instrument": "index" if is_idx else "stock"}
        q = TB.trade_quality(o, win, ctx)
        if q["grade"] not in ("A+", "A") or q["side"] != daily_dir[day]: continue
        p = o["plan"]
        r = simulate(df, i, q["side"], p["entry"], p["stop"], p["targets"][0], p["targets"][1], SQ,
                     trigger=p["entry_note"] != "enter now")
        if r: rec("TCM_INTRA", name, seg, ts, q["side"], q["grade"], r, p["setup"].split(":")[0]); done["TCM_INTRA"].add(day)
    print(f"  {name}: done", flush=True)

# ---------------- trade-call-master swing (daily, ~2 saal) ----------------
for name, y, seg, tick in mine:
    dd = fr(DD, y)
    if dd is None or len(dd) < 320: continue
    is_idx = seg in ("INDEX_OPT", "COMMODITY")
    for i in range(260, len(dd) - 2, 3):
        sub = dd.iloc[max(0, i + 1 - 400): i + 1]
        try:
            o = T.analyse(sub, name, "swing")
        except SystemExit:
            continue
        if not o.get("plan"): continue
        day = sub.index[-1].date()
        ctx = {"breadth200": breadth_on(day + dt.timedelta(days=1)) if seg != "COMMODITY" else None,
               "instrument": "index" if is_idx else "stock"}
        q = TB.trade_quality(o, sub, ctx)
        if q["grade"] not in ("A+", "A"): continue
        p = o["plan"]
        # swing: agle din ke open par entry (ya 3 din mein trigger), 15 din tak hold
        if p["entry_note"] == "enter now":
            if i + 1 >= len(dd): continue
            ent = float(dd["Open"].iloc[i + 1])
            r = simulate(dd, i, q["side"], ent, p["stop"], p["targets"][0], p["targets"][1], None, trigger=False, hold_bars=15)
        else:
            r = simulate(dd, i, q["side"], p["entry"], p["stop"], p["targets"][0], p["targets"][1], None, trigger=True, hold_bars=15)
        if r: rec("TCM_SWING", name, seg, sub.index[-1], q["side"], q["grade"], r, p["setup"].split(":")[0])
print("swing done", flush=True)

os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
pd.DataFrame(rows).to_csv(os.path.join(HERE, "out", f"trades_{chunk}.csv"), index=False)
print(f"{len(rows)} trades saved", flush=True)
