"""Investment calls mein 'Target time' jodo: share ke apne pichhle 3 saal ke data se."""
import os, sys, math, requests
import numpy as np, yfinance as yf

def days_to(df, pct, max_wait=250, lookback=750):
    h, c = df["High"].values, df["Close"].values
    n = len(df); days = []; tries = 0
    for i in range(max(0, n - lookback - max_wait), n - max_wait):
        tries += 1; need = c[i] * (1 + pct / 100)
        for k in range(1, max_wait + 1):
            if h[i + k] >= need: days.append(k); break
    return (int(np.median(days)) if len(days) >= 20 else None), (len(days) / tries if tries else 0), len(days), tries

def fmt(d):
    if d is None: return "data kaafi nahi"
    w = d / 5
    return f"~{d} trading din (~{round(w)} hafte)" if w < 9 else f"~{d} trading din (~{round(d / 21)} mahine)"

calls = {
  "UNOMINDA": dict(mid=116, entry=1432, t1=1621, t2=1692,
      text="<b>BUY UNOMINDA (Investment)</b>\n   Entry: ₹1,432 (CMP ₹1,432)\n   Stop Loss: ₹1,256 (weekly closing basis)\n   Target 1: ₹1,621 | Target 2: ₹1,692"),
  "BAJFINANCE": dict(mid=115, entry=1104, t1=1216, t2=1302,
      text="<b>BUY BAJFINANCE (Investment)</b>\n   Entry: above ₹1,104 (CMP ₹1,081)\n   Stop Loss: ₹992 (weekly closing basis)\n   Target 1: ₹1,216 | Target 2: ₹1,302"),
}
token = os.environ["TELEGRAM_BOT_TOKEN"]; ch = os.environ["CHANNEL_IDS"].split(",")[0].strip()
for s, c in calls.items():
    d = yf.download(f"{s}.NS", period="5y", interval="1d", progress=False, auto_adjust=False)
    if hasattr(d.columns, "levels"): d.columns = d.columns.get_level_values(0)
    d = d.dropna(subset=["Close"])
    p1 = (c["t1"] / c["entry"] - 1) * 100; p2 = (c["t2"] / c["entry"] - 1) * 100
    d1, h1, n1, tr = days_to(d, p1); d2, h2, n2, _ = days_to(d, p2)
    print(f"{s}: T1 +{p1:.1f}% -> median {d1} din, {h1:.0%} baar 1 saal mein ({n1}/{tr}); "
          f"T2 +{p2:.1f}% -> median {d2} din, {h2:.0%} baar ({n2}/{tr})")
    new = c["text"] + f"\n   Target time: T1 {fmt(d1)} | T2 {fmt(d2)}"
    r = requests.post(f"https://api.telegram.org/bot{token}/editMessageText",
                      json={"chat_id": ch, "message_id": c["mid"], "text": new, "parse_mode": "HTML",
                            "disable_web_page_preview": True}, timeout=30).json()
    print(new); print("edit ok" if r.get("ok") else f"edit error: {r.get('description')}")
