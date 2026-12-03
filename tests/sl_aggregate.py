import glob, os, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
df = pd.concat([pd.read_csv(f) for f in glob.glob(os.path.join(HERE, "out", "**", "sl_*.csv"), recursive=True)], ignore_index=True)
# Round-trip kharcha (% of trade value), ₹1 lakh ki position par:
# brokerage ₹20+₹20 = 0.04%; STT (intraday equity 0.025% sell / futures 0.02% sell); exchange txn ~0.003%/0.002% x2;
# stamp 0.003%/0.002% buy; SEBI fee; GST 18% on brokerage+txn  => equity ~0.08%, futures ~0.07%
COST = {"STOCK": 0.08, "STOCK_FUT": 0.07, "INDEX_OPT": 0.10, "COMMODITY": 0.08}
df["cost"] = df.segment.map(COST)
df["net_full"] = df.pct_full - df.cost; df["net_half"] = df.pct_half - df.cost
def line(lbl, g):
    n = g.net_full; pf = n[n > 0].sum() / max(1e-9, -n[n < 0].sum())
    print(f"{lbl:22} {len(g):4} calls | SL hit {(g.R_full <= -0.99).mean():4.0%} | T2 hit {(g.R_full >= 1.99).mean():4.0%} | "
          f"jeet(net) {(n > 0).mean():4.0%} | avg net/call {n.mean():+.3f}% | kul net {n.sum():+6.1f}% | PF {pf:.2f} | 50%-booking net {g.net_half.mean():+.3f}%")
print("Bot naye niyam ki calls (25 trading din), charges ghata kar. Net % = trade value par kamai.\\n")
for v, g in df.groupby("variant", sort=False):
    line(v, g)
print("\\nSegment-wise:")
for (s, v), g in df.groupby(["segment", "variant"], sort=False):
    line(f"{s} {v}", g)
print("\\nBUY vs SELL (SL1% variants):")
for (sd, v), g in df[df.variant.str.startswith("SL1")].groupby(["side", "variant"], sort=False):
    line(f"{sd} {v}", g)
