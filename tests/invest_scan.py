import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, os.path.join(HERE, "tcm"))
import pandas as pd, yfinance as yf
import calls as C, ta_pro as T, tradebot as TB
tk = [f"{s}.NS" for s in C.NIFTY50]
D = yf.download(tk, period="2y", interval="1d", group_by="ticker", progress=False, auto_adjust=False, threads=False)
W = yf.download(tk + ["^NSEI"], period="10y", interval="1wk", group_by="ticker", progress=False, auto_adjust=False, threads=False)
up = n = 0
for t in tk:
    try: c = D[t]["Close"].dropna()
    except Exception: continue
    if len(c) >= 200: n += 1; up += c.iloc[-1] > c.iloc[-200:].mean()
b = 100 * up / n; print(f"breadth200 {b:.1f}% ({n})")
bench = W["^NSEI"]["Close"].dropna()
rows = []
for s in C.NIFTY50:
    try:
        w = W[f"{s}.NS"][["Open","High","Low","Close","Volume"]].dropna(subset=["Close"])
        d = D[f"{s}.NS"][["Open","High","Low","Close","Volume"]].dropna(subset=["Close"])
    except Exception: continue
    if len(w) < 120: continue
    try:
        ow = T.analyse(w.iloc[-400:], s, "investing", bench)
        od = T.analyse(d.iloc[-400:], s, "swing")
    except SystemExit: continue
    qw = TB.trade_quality(ow, w, {"breadth200": b, "instrument": "stock"})
    p = ow.get("plan") or {}
    rows.append({"stock": s, "w_verdict": ow["verdict"], "w_score": ow["score"], "grade": qw["grade"], "q": qw["score"],
                 "setup": (p.get("setup") or "-").split(":")[0], "side": p.get("side"), "close": ow["close"],
                 "entry": p.get("entry"), "stop": p.get("stop"), "t1": (p.get("targets") or [None])[0], "t2": (p.get("targets") or [None, None])[1],
                 "rr1": (p.get("rr") or [None])[0], "risk_pct": p.get("risk_pct"), "d_verdict": od["verdict"], "d_score": od["score"],
                 "rs": (ow.get("relative_strength") or {}).get("quadrant"), "htf": ow["structure"]["higher_tf"], "phase": ow["structure"]["phase"],
                 "reasons": "; ".join(f"{t} {w_:+g}" for t, w_ in qw["reasons"])})
df = pd.DataFrame(rows).sort_values("q", ascending=False)
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30); pd.set_option("display.max_colwidth", 400)
print(df.drop(columns=["reasons"]).head(15).to_string(index=False))
print()
for _, r in df[(df.side == "LONG") & (df.grade.isin(["A+", "A"]))].head(4).iterrows():
    print(r["stock"], "|", r["reasons"])
