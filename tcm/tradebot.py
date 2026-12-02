#!/usr/bin/env python3
"""
tradebot: master call engine. Wraps ta_pro (full-syllabus technical analysis, with candles.py
candlestick grading when present) and adds:
  - live market context votes (GIFT Nifty, Asia, Brent, USD/INR, US 10Y, FII cash, FII index-futures
    long %, breadth, option-chain writing, events, VIX)
  - a Trade Quality Score (0-100) with grade A+/A/B/C/D and a position-size multiplier
  - a walk-forward backtest that measures hit rate and average R by grade
  - a scanner that ranks a watchlist by quality

Usage:
  python tradebot.py --csv nifty.csv --tf swing --context ctx.json --capital 500000
  python tradebot.py --symbol ITC.NS --tf swing --benchmark ^NSEI --context '{"fii_cash":4240,"breadth":1.49}'
  python tradebot.py --scan RELIANCE.NS,ITC.NS,"BANK NIFTY=bn.csv" --tf swing --context ctx.json
  python tradebot.py --csv itc.csv --tf swing --backtest --step 2 --hold 15
"""
import argparse, json, os, sys
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ta_pro as T  # noqa: E402

GRADES = [(85, "A+", 1.0), (80, "A", 0.75), (70, "B", 0.25), (60, "C", 0.0), (-999, "D", 0.0)]

# ================================================================ context
def context_votes(ctx):
    """Turn live market context into +1 / -1 votes for Indian equities (index or large caps)."""
    if not ctx: return [], 0
    v = []
    def add(name, val, bull, bear, txt):
        if val is None: return
        if bull(val): v.append((f"{txt} {val:+g}" if isinstance(val, (int, float)) else txt, 1))
        elif bear(val): v.append((f"{txt} {val:+g}" if isinstance(val, (int, float)) else txt, -1))
    add("gift", ctx.get("gift_pct"), lambda x: x > 0.4, lambda x: x < -0.4, "GIFT Nifty %")
    add("asia", ctx.get("asia_pct"), lambda x: x > 0.7, lambda x: x < -0.7, "Asia avg %")
    add("brent", ctx.get("brent_pct"), lambda x: x < -1.5, lambda x: x > 1.5, "Brent %")
    add("usdinr", ctx.get("usdinr_pct"), lambda x: x < -0.3, lambda x: x > 0.3, "USD/INR %")
    add("us10y", ctx.get("us10y_bps"), lambda x: x < -5, lambda x: x > 5, "US 10Y bps")
    add("fii", ctx.get("fii_cash"), lambda x: x > 1500, lambda x: x < -1500, "FII cash Rs cr")
    fl = ctx.get("fii_long_pct"); flc = ctx.get("fii_long_pct_chg")
    if fl is not None:
        if fl < 20: v.append((f"FII index-futures long {fl:.0f}% (extreme short: contrarian bullish)", 1))
        elif fl > 80: v.append((f"FII index-futures long {fl:.0f}% (extreme long: contrarian bearish)", -1))
        elif flc is not None and abs(flc) >= 2: v.append((f"FII long % {flc:+.1f} pts day-on-day", 1 if flc > 0 else -1))
    add("breadth", ctx.get("breadth"), lambda x: x > 1.5, lambda x: x < 0.67, "Advance/decline")
    add("chgpcr", ctx.get("chg_pcr"), lambda x: x > 1.2, lambda x: x < 0.8, "Change-in-OI PCR")
    return v, sum(w for _, w in v)

# ================================================================ quality
def is_index(name):
    n = (name or "").upper()
    return n.startswith("^") or any(k in n for k in ("NIFTY", "SENSEX", "BANKEX"))

def trade_quality(o, df, ctx=None):
    """Score the trade the engine proposes with the evidence-based Quality v2. Returns a dict."""
    ctx = ctx or {}
    p = o.get("plan")
    if not p:
        return {"score": 0, "grade": "D", "size_mult": 0.0, "side": 0, "reasons": [("No setup: engine score inside the no-trade band", 0)], "context_votes": []}
    side = 1 if p["side"] == "LONG" else -1
    atr = o["volatility"]["atr"] or 1
    f = {"side": side, "breadth200": ctx.get("breadth200"), "loc": o["components"]["location"] * side, "setup": p["setup"],
         "rsi": o["oscillators"]["rsi"], "adx": o["oscillators"]["adx"], "risk_atr": p["risk"] / atr, "rr1": p["rr"][0],
         "htf": o["structure"]["higher_tf"], "score": o["score"],
         "candle": sum(w for t, w in o["evidence"]["patterns"] if t.startswith("Candle:")),
         "stock": not (ctx.get("instrument") == "index" or is_index(o.get("instrument")))}
    score, g, mult, reasons, votes = quality_v2(f, ctx)
    return {"score": score, "grade": g, "size_mult": mult, "side": side, "reasons": reasons, "context_votes": votes}

# ================================================================ quality v2 (evidence-based, see backtest in SKILL.md)
def quality_v2(f, ctx=None):
    """f: side, breadth200 (% of Nifty 50 stocks above their 200-DMA), loc (location category, trade-direction signed),
    setup, rsi, adx, risk_atr, rr1, htf, score, candle (-1..1), stock (True for single stocks).
    Returns (score 0-100, grade, size_mult, reasons)."""
    ctx = ctx or {}; R = []; pts = 40.0; side = f["side"]
    def add(t, w):
        nonlocal pts; pts += w; R.append((t, w))
    b = f.get("breadth200")
    if side > 0:
        if b is None or b != b: add("Market breadth unknown (fetch % of Nifty 50 above 200-DMA)", 0)
        elif b >= 80: add(f"Breadth strong: {b:.0f}% of Nifty 50 above 200-DMA", 20)
        elif b >= 65: add(f"Breadth healthy: {b:.0f}% above 200-DMA", 8)
        elif b >= 50: add(f"Breadth middling: {b:.0f}% above 200-DMA", 0)
        else: add(f"Breadth weak: {b:.0f}% above 200-DMA (longs lose here)", -12)
    else:
        if f.get("stock", True): add("Single-stock short (lost money in every breadth regime tested)", -15)
        if b is not None and b == b:
            if b < 35: add(f"Breadth weak: {b:.0f}% above 200-DMA (supports shorts)", 10)
            elif b >= 65: add(f"Breadth strong: {b:.0f}% above 200-DMA (fights shorts)", -10)
    loc = f.get("loc", 0)
    if loc >= 0: add("Not trading into a level", 10)
    elif loc <= -0.25: add("Trading straight into support/resistance", -8)
    st = f.get("setup", "")
    if st.startswith("Trend pullback") or st.startswith("Breakout"): add(f"Setup: {st.split(':')[0]}", 6)
    rsi = f.get("rsi"); rs = rsi if side > 0 else (100 - rsi if rsi is not None else None)
    if rs is not None:
        if 50 <= rs <= 70: add(f"RSI {rsi:.0f} in the momentum zone", 6)
        elif rs > 70: add(f"RSI {rsi:.0f} stretched", -4)
        else: add(f"RSI {rsi:.0f} against the trade", -4)
    if (f.get("adx") or 0) >= 20: add(f"ADX {f['adx']:.0f}: trending", 4)
    if f.get("risk_atr") is not None and f["risk_atr"] <= 1: add("Stop inside 1 ATR (whipsaw risk)", -6)
    if f.get("rr1") is not None and f["rr1"] > 2: add(f"Target 1 far ({f['rr1']:.1f}R): lower hit rate", -4)
    h = f.get("htf")
    if h in ("up", "down"): add(f"Higher timeframe {h}", 4 if (h == "up") == (side > 0) else -4)
    add(f"Engine score {f.get('score', 0):+.0f}", round(min(6, abs(f.get("score", 0)) / 10), 1))
    c = f.get("candle", 0) or 0
    if c * side >= 0.5: add("Candle confirmation", 3)
    elif c * side <= -0.5: add("Candle against the trade", -3)
    votes, net = context_votes(ctx)
    if votes: add(f"Live context {net:+d} votes", max(-8, min(8, 3 * net * side)))
    if ctx.get("event_in_hold"): add(f"Event inside the hold: {ctx['event_in_hold']}", -8)
    if ctx.get("vix") is not None and ctx["vix"] > 20: add(f"India VIX {ctx['vix']:.1f} > 20", -4)
    wall = ctx.get("call_wall_pct") if side > 0 else ctx.get("put_wall_pct")
    if wall is not None and wall < 0.5: add(f"OI wall {wall:.2f}% away in the trade's path", -5)
    score = int(max(0, min(100, round(pts))))
    g, mult = next((g, m) for th, g, m in GRADES if score >= th)
    return score, g, mult, [(t, round(w, 1)) for t, w in R], votes

# ================================================================ backtest
def simulate(df, i, p, side, hold):
    """Walk forward from bar i (signal bar). Next-bar entry; stop first if a bar hits both. Returns R multiple or None (no fill)."""
    n = len(df); o_, h, l, c = df.Open.values, df.High.values, df.Low.values, df.Close.values
    entry, stop, t1, t2 = p["entry"], p["stop"], p["targets"][0], p["targets"][1]
    risk = abs(entry - stop)
    if risk <= 0: return None
    j = i + 1
    if p["entry_note"] == "enter now":
        if j >= n: return None
        fill = o_[j]
        if side * (fill - stop) <= 0 or side * (t1 - fill) <= 0: return None  # gapped through stop or target
    else:
        fill = None
        for k in range(j, min(j + 3, n)):
            if (side > 0 and h[k] >= entry) or (side < 0 and l[k] <= entry):
                fill = max(entry, o_[k]) if side > 0 else min(entry, o_[k]); j = k; break
        if fill is None: return None
    risk = abs(fill - stop); half = False; s = stop; res = 0.0
    for k in range(j, min(j + hold, n)):
        lo, hi = (l[k], h[k]) if side > 0 else (h[k], l[k])
        if side * (lo - s) <= 0:  # stopped (gap -> open)
            ex = o_[k] if side * (o_[k] - s) < 0 and k > j else s
            res += (0.5 if half else 1.0) * side * (ex - fill) / risk; return res
        if not half and side * (hi - t1) >= 0:
            res += 0.5 * side * (t1 - fill) / risk; half = True; s = fill
        if half and side * (hi - t2) >= 0:
            res += 0.5 * side * (t2 - fill) / risk; return res
    k = min(j + hold, n) - 1
    res += (0.5 if half else 1.0) * side * (c[k] - fill) / risk
    return res

def backtest(df, name, tf, step=2, hold=15, warm=260, bench=None, window=400):
    rows = []
    for i in range(warm, len(df) - 2, step):
        sub = df.iloc[max(0, i + 1 - window):i + 1]
        try:
            o = T.analyse(sub, name, tf, bench.loc[:sub.index[-1]] if bench is not None else None)
        except SystemExit:
            continue
        q = trade_quality(o, sub)
        if not o.get("plan"): continue
        r = simulate(df, i, o["plan"], q["side"], hold)
        if r is None: continue
        c = df.Close.values; atr = o["volatility"]["atr"] or 1; sd = q["side"]
        row = {"date": str(sub.index[-1])[:10], "sym": name, "score": o["score"], "q": q["score"], "grade": q["grade"],
               "setup": o["plan"]["setup"].split(":")[0], "side": sd, "rr1": round(o["plan"]["rr"][0], 2), "R": round(r, 3),
               "regime": o["regime"], "trend": o["structure"]["trend"], "htf": o["structure"]["higher_tf"],
               "risk_atr": round(o["plan"]["risk"] / atr, 2), "adx": o["oscillators"]["adx"], "rsi": o["oscillators"]["rsi"],
               "hvp": o["volatility"]["hv_percentile_1y"], "sq": o["volatility"]["ttm_squeeze"],
               "f5": round((c[min(i + 5, len(c) - 1)] - c[i]) / atr * sd, 3), "f10": round((c[min(i + 10, len(c) - 1)] - c[i]) / atr * sd, 3)}
        for k, v in o["components"].items(): row["c_" + k] = v
        for t, w in q["reasons"]: row["q_" + t.split(" ")[0].split(":")[0].lower()] = w
        rows.append(row)
    return pd.DataFrame(rows)

def summarise(bt):
    if bt.empty: return "No trades."
    out = []
    def line(lbl, g):
        w = (g.R > 0).mean() * 100; exp = g.R.mean()
        pf = g.R[g.R > 0].sum() / max(1e-9, -g.R[g.R < 0].sum())
        out.append(f"| {lbl} | {len(g)} | {w:.0f}% | {exp:+.2f}R | {pf:.2f} |")
    out.append("| Bucket | Trades | Win % | Avg R | Profit factor |\n|---|---|---|---|---|")
    line("All", bt)
    for g in ("A+", "A", "B", "C", "D"):
        sub = bt[bt.grade == g]
        if len(sub): line(f"Grade {g}", sub)
    for s_, sub in bt.groupby("setup"): line(f"Setup {s_}", sub)
    for lo, hi in ((0, 40), (40, 50), (50, 60), (60, 70), (70, 101)):
        sub = bt[(bt.q >= lo) & (bt.q < hi)]
        if len(sub): line(f"Quality {lo}-{hi - 1}", sub)
    return "\n".join(out)

# ================================================================ report
def call_card(o, q, ctx):
    L = [T.report(o), "", f"### Trade quality: {q['score']}/100 · grade {q['grade']} · size x{q['size_mult']}"]
    for t, w in q["reasons"]: L.append(f"- {t}: {w:+g}")
    if q.get("context_votes"):
        L.append("- Context votes: " + "; ".join(f"{t} ({'+' if w > 0 else '-'})" for t, w in q["context_votes"]))
    act = {"A+": "TAKE: full size", "A": "TAKE: 3/4 size", "B": "Optional: 1/4 size only with a live trigger, else watch",
           "C": "WATCH only: no trade", "D": "NO TRADE"}[q["grade"]]
    L.append(f"**Action:** {act}")
    return "\n".join(L)

def load_ctx(s):
    if not s: return {}
    if os.path.exists(s):
        with open(s) as fh: return json.load(fh)
    return json.loads(s)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol"); ap.add_argument("--csv"); ap.add_argument("--name")
    ap.add_argument("--tf", default="swing", choices=list(T.TF))
    ap.add_argument("--benchmark"); ap.add_argument("--context", help="JSON file or inline JSON of live context")
    ap.add_argument("--pcr", type=float); ap.add_argument("--vix", type=float); ap.add_argument("--iv", type=float)
    ap.add_argument("--oi", choices=["long_buildup", "short_buildup", "short_covering", "long_unwinding"])
    ap.add_argument("--capital", type=float); ap.add_argument("--risk", type=float, default=1.0)
    ap.add_argument("--scan", help="comma-separated tickers or CSV paths")
    ap.add_argument("--backtest", action="store_true"); ap.add_argument("--step", type=int, default=2); ap.add_argument("--hold", type=int, default=15)
    ap.add_argument("--json")
    a = ap.parse_args(); cfg = T.TF[a.tf]; ctx = load_ctx(a.context)
    for k in ("pcr", "vix", "iv", "oi"):
        if getattr(a, k) is not None: ctx[k] = getattr(a, k)
    load = lambda s: T.load_csv(s) if s.endswith(".csv") else T.load_yf(s, cfg["interval"], cfg["period"])
    bench = load(a.benchmark).Close if a.benchmark else None
    sent = {k: ctx.get(k) for k in ("pcr", "vix", "oi", "iv")}
    if a.scan:
        rows = []
        for item in a.scan.split(","):
            nm, _, s = item.strip().rpartition("=")  # NAME=path.csv or ticker
            nm = nm or s
            try:
                df = load(s); o = T.analyse(df, nm, a.tf, bench, sent, a.capital, a.risk); q = trade_quality(o, df, ctx)
                p = o["plan"] or {}
                rows.append((q["score"], q["grade"], nm, o["verdict"], o["score"], p.get("setup", "-"), p.get("entry"), p.get("stop"), (p.get("targets") or [None])[0]))
            except SystemExit as e:
                rows.append((0, "D", nm, f"error {e}", 0, "-", None, None, None))
        rows.sort(reverse=True)
        print("| Quality | Grade | Instrument | Verdict | Score | Setup | Entry | Stop | T1 |\n|---|---|---|---|---|---|---|---|---|")
        for r in rows: print("| " + " | ".join("-" if v is None else str(v) for v in r) + " |")
        return
    if a.csv: df = T.load_csv(a.csv)
    elif a.symbol: df = T.load_yf(a.symbol, cfg["interval"], cfg["period"])
    else: sys.exit("Pass --symbol, --csv or --scan")
    name = a.name or a.symbol or a.csv
    if a.backtest:
        bt = backtest(df, name, a.tf, a.step, a.hold, bench=bench)
        print(summarise(bt))
        if a.json: bt.to_csv(a.json.replace(".json", ".csv"), index=False)
        return
    o = T.analyse(df, name, a.tf, bench, sent, a.capital, a.risk)
    q = trade_quality(o, df, ctx)
    if o.get("plan") and o["plan"].get("size") and q["size_mult"] < 1:
        o["plan"]["size"] = {k: round(v * q["size_mult"], 2) for k, v in o["plan"]["size"].items()}
    print(call_card(o, q, ctx))
    if a.json:
        o["quality"] = q
        with open(a.json, "w") as fh: json.dump(o, fh, indent=2, default=str)

if __name__ == "__main__":
    main()
