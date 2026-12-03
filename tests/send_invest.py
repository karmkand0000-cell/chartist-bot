"""Do investment calls channel par bhejo (bina header/note ke). UNOMINDA entry live bhav par."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import yfinance as yf
import bot

def live(t):
    d = yf.download(t, period="1d", interval="1m", progress=False, auto_adjust=False)
    if d is None or d.empty:
        d = yf.download(t, period="5d", interval="1d", progress=False, auto_adjust=False)
    c = d["Close"]
    c = c.iloc[:, 0] if hasattr(c, "columns") else c
    return float(c.dropna().iloc[-1])

r = lambda x: f"{x:,.0f}"
uno, baj = live("UNOMINDA.NS"), live("BAJFINANCE.NS")
print(f"live: UNOMINDA {uno:.2f}, BAJFINANCE {baj:.2f}")

msgs = []
# BAJFINANCE: trigger entry (abhi trigger ke neeche ho tabhi 'above' wali call sahi hai)
if baj < 1104:
    msgs.append(f"<b>BUY BAJFINANCE (Investment)</b>\n   Entry: above ₹1,104 (CMP ₹{r(baj)})\n"
                f"   Stop Loss: ₹992 (weekly closing basis)\n   Target 1: ₹1,216 | Target 2: ₹1,302")
elif baj <= 1104 * 1.02:
    msgs.append(f"<b>BUY BAJFINANCE (Investment)</b>\n   Entry: ₹{r(baj)} (CMP ₹{r(baj)})\n"
                f"   Stop Loss: ₹992 (weekly closing basis)\n   Target 1: ₹1,216 | Target 2: ₹1,302")
else:
    print("SKIP BAJFINANCE: entry level se 2% se zyada upar nikal gaya")
# UNOMINDA: abhi ke bhav par entry; plan 1,428.70 par bana tha — 2% se zyada door ho to skip
if 1256.5 < uno <= 1428.7 * 1.02 and uno >= 1428.7 * 0.97:
    msgs.append(f"<b>BUY UNOMINDA (Investment)</b>\n   Entry: ₹{r(uno)} (CMP ₹{r(uno)})\n"
                f"   Stop Loss: ₹1,256 (weekly closing basis)\n   Target 1: ₹1,621 | Target 2: ₹1,692")
else:
    print("SKIP UNOMINDA: bhav plan ke entry zone (₹1,386–₹1,457) se bahar")

for m in msgs:
    print(m); print(bot.send_message(m))
print(f"sent {len(msgs)}")
