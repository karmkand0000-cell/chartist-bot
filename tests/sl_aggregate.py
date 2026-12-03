import glob, os, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
df = pd.concat([pd.read_csv(f) for f in glob.glob(os.path.join(HERE, "out", "**", "sl_*.csv"), recursive=True)], ignore_index=True)
def line(lbl, g):
    r = g.R_full; pf = r[r > 0].sum() / max(1e-9, -r[r < 0].sum())
    sl = (g.R_full <= -0.99).mean()
    print(f"{lbl:34} {len(g):4} calls | SL hit {sl:4.0%} | jeet {(r > 0).mean():4.0%} | avg {r.mean():+.2f}R | "
          f"PF {pf:.2f} | half-booking avg {g.R_half.mean():+.2f}R | avg SL {g.risk_pct.mean():.2f}% | avg kamai/call {g.pct_full.mean():+.3f}%")
print("Bot naye niyam ki calls, alag-alag SL/target (pichhle 25 trading din)\n")
for v, g in df.groupby("variant"):
    line(v + " (sab calls)", g)
    line(v + " (9:30 candle ke bina)", g[~g.first_candle])
    print()
print("Segment-wise (9:30 candle ke bina):")
for (v, s), g in df[~df.first_candle].groupby(["variant", "segment"]):
    line(f"  {v} {s}", g)
