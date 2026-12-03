import glob, os, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
df = pd.concat([pd.read_csv(f) for f in glob.glob(os.path.join(HERE, "out", "**", "big_*.csv"), recursive=True)], ignore_index=True)
print("Bot naye niyam ki calls (pichhle ~40 trading din). R = SL ki doori ke guna. 'Pahunchi' = trade ke dauran price itna gaya.\n")
def line(lbl, g):
    pf = g.R[g.R > 0].sum() / max(1e-9, -g.R[g.R < 0].sum())
    print(f"{lbl:40} {len(g):4} calls | SL {(g.R <= -0.99).mean():4.0%} | 2R tak {(g.peak >= 2).mean():4.0%} | 3R tak {(g.peak >= 3).mean():4.0%} | "
          f"5R tak {(g.peak >= 5).mean():4.0%} | profit mein {(g.R > 0).mean():4.0%} | avg {g.R.mean():+.2f}R | kul {g.R.sum():+6.1f}R | PF {pf:.2f}")
for v, g in df.groupby("variant", sort=False): line(v, g)
print("\nSegment-wise (D, E, F):")
for (s, v), g in df[df.variant.str[0].isin(list("DEF"))].groupby(["segment", "variant"], sort=False): line(f"{s} {v[:28]}", g)
print("\nBUY vs SELL (F):")
for sd, g in df[df.variant.str.startswith("F")].groupby("side"): line(sd, g)
