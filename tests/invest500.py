"""Nifty 500 investing scan (trade-call-master): weekly engine + daily confirm + quality grade."""
import io, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, os.path.join(HERE, "tcm"))
import pandas as pd, requests, yfinance as yf
import calls as C, ta_pro as T, tradebot as TB
chunk, total = int(sys.argv[1]), int(sys.argv[2])
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36", "Referer": "https://www.niftyindices.com/"}
syms, src = None, None
for url in ("https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
            "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
            "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"):
    try:
        r = requests.get(url, headers=H, timeout=20)
        if r.status_code == 200 and "Symbol" in r.text[:300]:
            df = pd.read_csv(io.StringIO(r.text)); syms = df["Symbol"].str.strip().tolist()
            ind = dict(zip(df["Symbol"].str.strip(), df["Industry"])); src = url; break
    except Exception as e:
        print("list fail", url, e)
if not syms:
    syms = sorted(set(C.NIFTY50 + C.FNO_STOCKS)); ind = {}; src = "fallback NIFTY50+FNO"
print(f"universe {len(syms)} from {src}", flush=True)
mine = syms[chunk::total]
n50 = [f"{s}.NS" for s in C.NIFTY50]
D50 = yf.download(n50, period="2y", interval="1d", group_by="ticker", progress=False, auto_adjust=False, threads=False)
up = n = 0
for t in n50:
    try: c = D50[t]["Close"].dropna()
    except Exception: continue
    if len(c) >= 200: n += 1; up += c.iloc[-1] > c.iloc[-200:].mean()
b = 100 * up / n; print(f"breadth200 {b:.1f}%", flush=True)
bench = yf.download("^NSEI", period="10y", interval="1wk", progress=False, auto_adjust=False)
if isinstance(bench.columns, pd.MultiIndex): bench.columns = bench.columns.get_level_values(0)
bench = bench["Close"].dropna()
rows = []
for k in range(0, len(mine), 40):
    part = mine[k:k + 40]; tk = [f"{s}.NS" for s in part]
    W = yf.download(tk, period="10y", interval="1wk", group_by="ticker", progress=False, auto_adjust=False, threads=False)
    D = yf.download(tk, period="2y", interval="1d", group_by="ticker", progress=False, auto_adjust=False, threads=False)
    for s in part:
        try:
            w = W[f"{s}.NS"][["Open","High","Low","Close","Volume"]].dropna(subset=["Close"])
            d = D[f"{s}.NS"][["Open","High","Low","Close","Volume"]].dropna(subset=["Close"])
        except Exception: continue
        if len(w) < 120 or len(d) < 250: continue
        if float(d["Close"].iloc[-20:].mul(d["Volume"].iloc[-20:]).mean()) < 5e7: continue   # liquidity: avg ₹5 cr/din
        try:
            ow = T.analyse(w.iloc[-400:], s, "investing", bench); od = T.analyse(d.iloc[-400:], s, "swing")
        except SystemExit: continue
        p = ow.get("plan") or {}
        if p.get("side") != "LONG": continue
        q = TB.trade_quality(ow, w, {"breadth200": b, "instrument": "stock"})
        rows.append({"stock": s, "industry": ind.get(s, ""), "grade": q["grade"], "q": q["score"], "w_verdict": ow["verdict"], "w_score": ow["score"],
                     "d_verdict": od["verdict"], "d_score": od["score"], "setup": p["setup"].split(":")[0], "close": ow["close"],
                     "entry": p["entry"], "entry_note": p["entry_note"], "stop": p["stop"], "t1": p["targets"][0], "t2": p["targets"][1],
                     "rr1": p["rr"][0], "risk_pct": p["risk_pct"], "rs": (ow.get("relative_strength") or {}).get("quadrant"),
                     "phase": ow["structure"]["phase"], "reasons": "; ".join(f"{t} {w_:+g}" for t, w_ in q["reasons"])})
    print(f"  {k + len(part)}/{len(mine)}", flush=True)
os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
pd.DataFrame(rows).to_csv(os.path.join(HERE, "out", f"inv_{chunk}.csv"), index=False)
print(f"{len(rows)} long setups", flush=True)
