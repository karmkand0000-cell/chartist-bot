import glob, os, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
df = pd.concat([pd.read_csv(f) for f in glob.glob(os.path.join(HERE, "out", "**", "trades_*.csv"), recursive=True)], ignore_index=True)
df["time"] = pd.to_datetime(df["time"], utc=True).dt.tz_convert("Asia/Kolkata")
NAMES = {"BOT_OLD": "Bot purane niyam (score 75)", "BOT_NEW": "Bot naye niyam (85 + 8 shartein)",
         "TCM_INTRA": "trade-call-master intraday (A+/A)", "TCM_SWING": "trade-call-master swing (A+/A)"}
def stats(g, col):
    r = g[col]; pf = r[r > 0].sum() / max(1e-9, -r[r < 0].sum())
    return f"{(r > 0).mean():4.0%} | {r.mean():+.2f}R | {r.sum():+6.1f}R | PF {pf:.2f}"
print("Calls per strategy, win %, avg R, net R, profit factor (PF > 1 = profit)\n")
for s in ["BOT_OLD", "BOT_NEW", "TCM_INTRA", "TCM_SWING"]:
    g = df[df.strategy == s]
    if not len(g): print(f"{NAMES[s]}: 0 calls\n"); continue
    d0, d1 = g.time.min().date(), g.time.max().date(); ndays = g.time.dt.date.nunique()
    print(f"== {NAMES[s]}  ({d0} se {d1}, {len(g)} calls, ~{len(g)/max(ndays,1):.1f} calls/din jis din call aayi)")
    print(f"   Full exit (bot jaisa)   : {stats(g, 'R_full')}")
    print(f"   T1 par 50% booking      : {stats(g, 'R_half')}")
    for seg, sg in g.groupby("segment"):
        print(f"     {seg:10} {len(sg):4} calls | full {stats(sg, 'R_full')} | half {sg.R_half.mean():+.2f}R")
    for side, sg in g.groupby("side"):
        print(f"     {side:10} {len(sg):4} calls | half {sg.R_half.mean():+.2f}R")
    if s.startswith("TCM"):
        for gr, sg in g.groupby("grade"):
            print(f"     grade {gr:4} {len(sg):4} calls | half {stats(sg, 'R_half')}")
    print()
# same period comparison for swing (last 25 trading days only) vs others
last = df[df.strategy != "TCM_SWING"].time.min()
g = df[(df.strategy == "TCM_SWING") & (df.time >= last)]
if len(g):
    print(f"TCM swing sirf intraday wale period mein ({last.date()} se): {len(g)} calls | half {stats(g, 'R_half')}")
df.to_csv(os.path.join(HERE, "compare_trades.csv"), index=False)
