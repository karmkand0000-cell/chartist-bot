"""(fix test) Aaj (ya DATE env) ke har 15-min bar par index options scan dobara: kaunsi shart par ruka."""
import os, sys, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd, calls as C
day = dt.date.fromisoformat(os.getenv("DATE", dt.datetime.now(C.IST).date().isoformat()))
tick = [o[1] for o in C.INDEX_OPTIONS] + [C.MARKET_TICKER]
D15 = C.download(tick, "intraday"); DD = C.download(tick, "swing")
mk_all = C._frame(D15, C.MARKET_TICKER)
for name, y, *_ in C.INDEX_OPTIONS:
    df_all = C._frame(D15, y); daily = C._frame(DD, y)
    if df_all is None: print(name, "DATA NAHI"); continue
    if df_all.index.tz is None: df_all = df_all.set_axis(df_all.index.tz_localize(C.IST))
    print(f"\n== {name}  (aaj ke bars: {(df_all.index.date == day).sum()})")
    for ts in df_all.index[df_all.index.date == day]:
        now = ts + pd.Timedelta(minutes=15)
        df = df_all[df_all.index + pd.Timedelta(minutes=15) <= now]
        mk = mk_all[mk_all.index + pd.Timedelta(minutes=15) <= now] if mk_all is not None else None
        sig = C.score_signal(df)
        if not sig: print(now.strftime("%H:%M"), "signal nahi"); continue
        ok, why = C.confirm(sig, "INDEX_OPT", "intraday", df, daily, mk, C._frame(DD, C.MARKET_TICKER))
        print(f"{now.strftime('%H:%M')} {sig['side']:4} score {sig['score']:5} ADX {sig['adx']:4.1f} RSI {sig['rsi']:4.1f} close {sig['last']:.1f} -> {'CALL' if ok else why}")
