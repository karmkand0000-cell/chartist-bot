import glob, os, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
df = pd.concat([pd.read_csv(f) for f in glob.glob(os.path.join(HERE, "out", "**", "inv_*.csv"), recursive=True)], ignore_index=True)
pd.set_option("display.width", 300); pd.set_option("display.max_columns", 30); pd.set_option("display.max_colwidth", 60)
print(f"Long setups scanned: {len(df)} | grade counts: {df.grade.value_counts().to_dict()}\n")
top = df[df.grade.isin(["A+", "A"]) & df.w_verdict.str.contains("BUY") & df.d_verdict.str.contains("BUY")].sort_values(["q", "w_score"], ascending=False)
cols = ["stock", "industry", "grade", "q", "w_verdict", "w_score", "d_verdict", "setup", "close", "entry", "stop", "t1", "t2", "rr1", "risk_pct", "rs", "phase"]
print("A+/A, weekly BUY aur daily BUY dono:")
print(top[cols].to_string(index=False))
print("\nReasons (top 10):")
for _, r in top.head(10).iterrows(): print(r["stock"], "|", r["reasons"])
df.sort_values("q", ascending=False).to_csv(os.path.join(HERE, "invest500_all.csv"), index=False)
