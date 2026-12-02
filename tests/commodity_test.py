"""
Commodity (MCX) test — Telegram par kuch nahi bhejta.
1) Abhi ka live scan: har commodity ka score aur har shart ka result
2) Backtest: pichhle ~25 trading din ke 15-min data par purane niyam (score 75)
   vs naye niyam (score 85 + saari shartein) — kitni calls, SL, target, net R
"""
import os, sys, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DRY_RUN"] = "1"
import pandas as pd
import yfinance as yf
import calls as C

IST = C.IST
now = dt.datetime.now(IST)
print(f"Test time: {now:%d %b %Y %I:%M %p} IST\n")

# ---------- 1) Live scan ----------
print("=" * 60, "\n1) LIVE SCAN (abhi)\n" + "=" * 60)
tick = {n: t for n, _, _, _, t, _ in C.COMMODITIES}
intra = C.download([y for _, y, *_ in C.COMMODITIES] + ["INR=X"], "intraday")
daily = C.download([y for _, y, *_ in C.COMMODITIES], "swing")
for name, y, *_ in C.COMMODITIES:
    df = C._frame(intra, y)
    if df is None:
        print(f"{name:11} data nahi mila"); continue
    df = df[df.index + pd.Timedelta(minutes=15) <= pd.Timestamp(now)]
    sig = C.score_signal(df)
    last = f"last candle {df.index[-1]:%d %b %H:%M}, close {df['Close'].iloc[-1]:.2f}"
    if not sig:
        print(f"{name:11} koi trend setup nahi (EMA order ya stretched)  [{last}]"); continue
    ok, why = C.confirm(sig, "COMMODITY", "intraday", df, C._frame(daily, y))
    print(f"{name:11} {sig['side']:4} score {sig['score']:5} ADX {sig['adx']:5.1f} RSI {sig['rsi']:5.1f} "
          f"vol x{(sig['vol_ratio'] or 0):.2f} -> {'CALL ✔' if ok and sig['score'] >= 85 else 'NO CALL: ' + why}  [{last}]")

found = C.hot_calls("intraday", now, ["COMMODITY"], hot_score=85)
print("\nBot ka faisla abhi:", "koi call nahi" if not found else "")
if found:
    import bot
    print("\n".join(C.format_hot(found, bot.esc)))

# ---------- 2) Backtest ----------
print("\n" + "=" * 60, "\n2) BACKTEST: purane niyam vs naye niyam\n" + "=" * 60)
tick_y = {y: t for _, y, _, _, t, _ in C.COMMODITIES}
data = yf.download([y for _, y, *_ in C.COMMODITIES], period="60d", interval="15m",
                   group_by="ticker", progress=False, auto_adjust=False, threads=True)
W0, W1, SQ = dt.time(9, 31), dt.time(22, 45), dt.time(23, 15)


def simulate(df, i, side, entry, risk):
    sign = 1 if side == "BUY" else -1
    t1, t2, sl = entry + sign * risk, entry + sign * 2 * risk, entry - sign * risk
    day = df.index[i].date()
    st = "open"
    for ts, r in df.iloc[i + 1:].iterrows():
        if ts.date() != day or ts.time() >= SQ:
            break
        hi, lo = r["High"], r["Low"]
        if (sign > 0 and lo <= sl) or (sign < 0 and hi >= sl):
            return ("cost", 0.0) if st == "t1" else ("sl", -1.0)
        if st == "open" and ((sign > 0 and hi >= t1) or (sign < 0 and lo <= t1)):
            st, sl = "t1", entry
        if (sign > 0 and hi >= t2) or (sign < 0 and lo <= t2):
            return "t2", 2.0
    last = df[df.index.date == day]
    last = last[last.index.time < SQ]["Close"].iloc[-1]
    return "exit", round(sign * (last - entry) / risk, 2)


res = {"OLD (score 75)": [], "NEW (85 + shartein)": []}
for name, y, *_ in C.COMMODITIES:
    df = C._frame(data, y)
    dd = C._frame(daily, y)
    if df is None or dd is None:
        continue
    start_day = sorted(set(df.index.date))[-26]
    done = {k: set() for k in res}
    for i in range(200, len(df) - 1):
        ts = df.index[i]
        if ts.date() < start_day or not (W0 <= (ts + pd.Timedelta(minutes=15)).time() <= W1):
            continue
        win = df.iloc[: i + 1].iloc[-700:]
        sig = C.score_signal(win)
        if not sig:
            continue
        for k in res:
            if ts.date() in done[k]:
                continue   # ek instrument ki din mein ek hi call (live jaisa)
            if k.startswith("OLD"):
                if sig["score"] < 75:
                    continue
                risk = 1.2 * sig["atr"]
            else:
                ok, _ = C.confirm(sig, "COMMODITY", "intraday", win, dd[dd.index.date <= ts.date()])
                if not ok:
                    continue
                risk = max(1.2 * sig["atr"], sig["last"] * 0.005)
            st, r = simulate(df, i, sig["side"], sig["last"], risk)
            done[k].add(ts.date())
            res[k].append((ts, name, sig["side"], sig["score"], st, r))

for k, rows in res.items():
    n = len(rows)
    print(f"\n{k}: {n} calls")
    if not n:
        continue
    cnt = pd.Series([r[4] for r in rows]).value_counts().to_dict()
    net = sum(r[5] for r in rows)
    t1hit = sum(1 for r in rows if r[4] in ("cost", "t2") or (r[4] == "exit" and r[5] > 0))
    print(f"  SL {cnt.get('sl', 0)} | T1 ke baad cost {cnt.get('cost', 0)} | T2 {cnt.get('t2', 0)} | "
          f"time exit {cnt.get('exit', 0)}")
    print(f"  Profit wali {sum(1 for r in rows if r[5] > 0)} ({sum(1 for r in rows if r[5] > 0) / n:.0%}) | "
          f"Loss wali {sum(1 for r in rows if r[5] < 0)} | Net {net:+.2f}R | Avg {net / n:+.2f}R per call")
    by = {}
    for r in rows:
        by.setdefault(r[1], []).append(r[5])
    print("  " + " | ".join(f"{a}: {len(v)} calls {sum(v):+.1f}R" for a, v in by.items()))
    if k.startswith("NEW"):
        print("  Saari calls:")
        for ts, nm, sd, sc, st, r in rows:
            print(f"   {ts:%d %b %H:%M} {nm:11} {sd:4} score {sc:5} -> {st:5} {r:+.2f}R")
