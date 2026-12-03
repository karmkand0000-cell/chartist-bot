import glob, os, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
df = pd.concat([pd.read_csv(f) for f in glob.glob(os.path.join(HERE, "out", "**", "skills_*.csv"), recursive=True)], ignore_index=True)
df = df.dropna(subset=["R"])
print("Dono skill repos, Indian shares (Nifty 50 + 50 F&O stocks), daily, Jun 2021 se. R = SL ki doori ke guna (charges ke baad, INDIA strategies mein).\n")
def line(lbl, g):
    pf = g.R[g.R > 0].sum() / max(1e-9, -g.R[g.R < 0].sum())
    yrs = max(1e-9, (pd.to_datetime(g.date).max() - pd.to_datetime(g.date).min()).days / 365)
    print(f"{lbl:34} {len(g):5} trades ({len(g)/yrs:4.0f}/saal) | jeet {(g.R > 0).mean():4.0%} | SL(<=-0.9R) {(g.R <= -0.9).mean():4.0%} | "
          f">=2R {(g.R >= 2).mean():4.0%} | >=3R {(g.R >= 3).mean():4.0%} | avg {g.R.mean():+.2f}R | PF {pf:.2f}")
for (src, st), g in df.groupby(["source", "strategy"]): line(f"{src} {st}", g)
us = df[df.source == "US"]
if len(us) and us.peak.notna().any():
    print(f"\nUS VCP: trade ke dauran 2R tak {(us.peak >= 2).mean():.0%}, 3R tak {(us.peak >= 3).mean():.0%}, 5R tak {(us.peak >= 5).mean():.0%}")
print("\nSaal-wise avg R (har strategy):")
df["yr"] = pd.to_datetime(df.date).dt.year
print(df.pivot_table(index=["source", "strategy"], columns="yr", values="R", aggfunc="mean").round(2).to_string())
