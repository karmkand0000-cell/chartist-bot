"""Investment posts: target time price data + fundamentals (profit growth: Screener, 3Y CAGR vs TTM, jo kam ho)."""
import os, requests
posts = {
  116: "<b>BUY UNOMINDA (Investment)</b>\n   Entry: ₹1,432 (CMP ₹1,432)\n   Stop Loss: ₹1,256 (weekly closing basis)\n"
       "   Target 1: ₹1,621 | Target 2: ₹1,692\n"
       "   Target time (price data): T1 ~7 hafte | T2 ~3 mahine\n"
       "   Target time (fundamentals, profit growth 22%/saal): T1 ~7 mahine | T2 ~10 mahine",
  115: "<b>BUY BAJFINANCE (Investment)</b>\n   Entry: above ₹1,104 (CMP ₹1,081)\n   Stop Loss: ₹992 (weekly closing basis)\n"
       "   Target 1: ₹1,216 | Target 2: ₹1,302\n"
       "   Target time (price data): T1 ~8 hafte | T2 ~5 mahine\n"
       "   Target time (fundamentals, profit growth 19%/saal): T1 ~7 mahine | T2 ~11 mahine",
}
token = os.environ["TELEGRAM_BOT_TOKEN"]; ch = os.environ["CHANNEL_IDS"].split(",")[0].strip()
for mid, text in posts.items():
    r = requests.post(f"https://api.telegram.org/bot{token}/editMessageText",
                      json={"chat_id": ch, "message_id": mid, "text": text, "parse_mode": "HTML",
                            "disable_web_page_preview": True}, timeout=30).json()
    print(mid, "edit ok" if r.get("ok") else f"edit error: {r.get('description')}")
