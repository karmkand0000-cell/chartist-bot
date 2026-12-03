"""
Dono skill repos ka backtest, Indian shares par (daily, ~5 saal):
  INDIA: Shubhamkumartrichy/claude-trading-skills-india -> backtest-lab ki 6 strategies
         (Indian charges, agle din open par fill, Nifty 200-DMA regime filter), usi ke trade R
  US:    tradermonty/claude-trading-skills -> vcp-screener historical scanner (Minervini VCP),
         Nifty 50 benchmark ke saath; entry pivot breakout par, stop aakhri contraction ka low,
         exit: 1R par SL cost, 2R ke baad peak-1R trail, max 20 din
Usage: python tests/skills_bt.py CHUNK TOTAL   (ext/ctindia, ext/ctskills pehle se clone)
"""
import csv, json, os, subprocess, sys, tempfile, warnings
warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import pandas as pd, yfinance as yf
import calls as C

chunk, total = int(sys.argv[1]), int(sys.argv[2])
EXT = os.path.join(ROOT, "ext")
UNI = list(dict.fromkeys(C.NIFTY50 + [s for s in C.FNO_STOCKS if s not in C.NIFTY50][:50]))
mine = UNI[chunk::total]
print(f"chunk {chunk}: {len(mine)} stocks", flush=True)
D = yf.download([f"{s}.NS" for s in mine] + ["^NSEI"], period="6y", interval="1d", group_by="ticker",
                progress=False, auto_adjust=False, threads=False)
def fr(t):
    try: df = D[t][["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
    except Exception: return None
    return df if len(df) > 400 else None
tmp = tempfile.mkdtemp()
def to_csv(df, name):
    p = os.path.join(tmp, f"{name}.csv")
    out = df.copy(); out.index = out.index.strftime("%Y-%m-%d"); out.index.name = "Date"
    out.to_csv(p); return p
nifty = fr("^NSEI"); nifty_csv = to_csv(nifty, "NIFTY")
rows = []

# ---------------- INDIA: backtest-lab ----------------
BT = os.path.join(EXT, "ctindia", "skills", "backtest-lab", "scripts", "backtest.py")
STRATS = ["sma-cross", "ema-pullback", "rsi-reversion", "donchian-breakout", "bollinger-reversion", "52w-high"]
for s in mine:
    df = fr(f"{s}.NS")
    if df is None: continue
    p = to_csv(df, s)
    for st in STRATS:
        out = os.path.join(tmp, f"t_{s}_{st}.csv")
        cmd = [sys.executable, "-I", BT, "run", "--csv", p, "--symbol", s, "--strategy", st, "--risk-pct", "1",
               "--regime-csv", nifty_csv, "--trades-csv", out, "--show-trades", "0", "--start", "2021-06-01"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=tmp)
        if r.returncode != 0 or not os.path.exists(out):
            print(f"  IN {s} {st}: fail {r.stderr.strip()[-160:]}", flush=True); continue
        for t in csv.DictReader(open(out)):
            try: R = float(t.get("r_multiple") or "nan")
            except ValueError: continue
            rows.append({"source": "INDIA", "strategy": st, "stock": s, "date": t.get("entry_date") or t.get("date"),
                         "R": R, "peak": None, "exit": t.get("exit_reason")})
    print(f"  IN {s}: done", flush=True)

# ---------------- US: VCP historical scanner ----------------
sys.path.insert(0, os.path.join(EXT, "ctskills", "skills", "vcp-screener", "scripts"))
try:
    import historical_scanner as HS
except Exception as e:
    HS = None; print("VCP import fail:", e, flush=True)
def bars(df):
    return [{"date": d.strftime("%Y-%m-%d"), "open": float(o), "high": float(h), "low": float(l), "close": float(c), "volume": float(v or 0)}
            for d, o, h, l, c, v in zip(df.index[::-1], df.Open[::-1], df.High[::-1], df.Low[::-1], df.Close[::-1], df.Volume[::-1])]
def sim(df, start_i, pivot, stop, wait=20, hold=20):
    o, h, l, c = df.Open.values, df.High.values, df.Low.values, df.Close.values
    j = None
    for k in range(start_i + 1, min(start_i + 1 + wait, len(df))):
        if h[k] >= pivot: j = k; e = max(pivot, o[k]); break
    if j is None or e <= stop: return None
    r = e - stop; sl = stop; peak = 0.0
    for k in range(j, min(j + hold, len(df))):
        if l[k] <= sl and k > j or (k == j and l[k] <= sl and o[k] > sl):
            return (sl - e) / r, peak
        peak = max(peak, (h[k] - e) / r)
        if peak >= 1: sl = max(sl, e)
        if peak >= 2: sl = max(sl, e + (peak - 1) * r)
    k = min(j + hold, len(df)) - 1
    return (c[k] - e) / r, peak
if HS:
    nb = bars(nifty)
    for s in mine:
        df = fr(f"{s}.NS")
        if df is None: continue
        df = df.loc[df.index.isin(nifty.index)]
        hb = bars(df); nbs = bars(nifty.loc[df.index])
        try:
            dets = HS.scan_history(s, hb, nbs, stride_days=5, outcome_days=60)
        except Exception as e:
            print(f"  US {s}: fail {e}", flush=True); continue
        seen = set()
        for d in dets:
            vp = d.get("vcp_pattern") or {}
            pivot = vp.get("pivot_price"); cons = vp.get("contractions") or []
            stop = cons[-1].get("low_price") if cons else None
            asof = d.get("as_of_date")
            if not (pivot and stop and asof) or (pivot, stop) in seen: continue
            seen.add((pivot, stop))
            try: i = df.index.get_loc(pd.Timestamp(asof))
            except KeyError: continue
            if df.index[i] < pd.Timestamp("2021-06-01"): continue
            res = sim(df, i, float(pivot), float(stop))
            if res: rows.append({"source": "US", "strategy": "vcp (Minervini)", "stock": s, "date": asof,
                                 "R": round(res[0], 3), "peak": round(res[1], 3), "exit": ""})
        print(f"  US {s}: {len(dets)} detections", flush=True)

os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
pd.DataFrame(rows).to_csv(os.path.join(HERE, "out", f"skills_{chunk}.csv"), index=False)
print(f"{len(rows)} trades", flush=True)
