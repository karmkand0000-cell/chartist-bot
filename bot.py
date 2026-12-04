"""
Telegram Market Update Bot
Har trading day par market update bana kar ek ya zyada Telegram channels par post karta hai.

Modes:
  python bot.py morning   -> 9:05 AM IST: global cues, commodities, kal ka close, news
  python bot.py midday    -> 12:30 PM IST: live indices, top gainers/losers, news
  python bot.py closing   -> 3:45 PM IST: closing wrap, gainers/losers, VIX, news
  python bot.py intraday  -> 10:00 AM & 1:15 PM IST: intraday hot calls (sab segments)
  python bot.py swing     -> 3:50 PM IST: swing/BTST hot calls (sab segments)
  python bot.py commodity -> 6:30 PM IST: evening MCX commodity hot calls
"""

import os
import re
import sys
import time
import html
import datetime as dt
from zoneinfo import ZoneInfo

import requests
import feedparser
import yfinance as yf

import calls as scanner

IST = ZoneInfo("Asia/Kolkata")

# ---------------- Settings (GitHub Secrets / env se) ----------------
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHANNELS = [c.strip() for c in os.getenv("CHANNEL_IDS", "").split(",") if c.strip()]
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
BRAND = os.getenv("BRAND_NAME", "Market Update").strip()
FOOTER = os.getenv("FOOTER_TEXT", "").strip()
DRY_RUN = os.getenv("DRY_RUN", "") == "1"
MAX_CALLS = int(os.getenv("MAX_CALLS", "6") or 6)
POST_IF_NO_CALLS = os.getenv("POST_IF_NO_CALLS", "") == "1"
REG_TEXT = os.getenv("REGISTRATION_TEXT", "").strip()
CALLS_DISCLAIMER = os.getenv("CALLS_DISCLAIMER", "").strip() or \
    "Disclaimer: Shared only for learning and educational purposes. I am not registered with SEBI."

INDIA = {
    "Nifty 50": "^NSEI",
    "Sensex": "^BSESN",
    "Bank Nifty": "^NSEBANK",
    "India VIX": "^INDIAVIX",
}
GLOBAL = {
    "Dow Jones": "^DJI",
    "S&P 500": "^GSPC",
    "Nasdaq": "^IXIC",
    "Nikkei": "^N225",
    "Hang Seng": "^HSI",
}
COMMODITIES = {
    "Gold ($/oz)": "GC=F",
    "Crude ($/bbl)": "CL=F",
    "USD/INR": "INR=X",
}

# Nifty 50 stocks (NSE). Index badle to ye list update kar dena.
NIFTY50 = [
    "RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "BHARTIARTL", "ITC", "LT",
    "SBIN", "AXISBANK", "KOTAKBANK", "HINDUNILVR", "BAJFINANCE", "M&M", "SUNPHARMA",
    "HCLTECH", "MARUTI", "NTPC", "TITAN", "ULTRACEMCO", "POWERGRID", "ONGC",
    "ASIANPAINT", "NESTLEIND", "ADANIENT", "ADANIPORTS", "BAJAJFINSV", "WIPRO",
    "JSWSTEEL", "TATASTEEL", "COALINDIA", "GRASIM", "TECHM", "HINDALCO", "CIPLA",
    "DRREDDY", "SBILIFE", "HDFCLIFE", "BAJAJ-AUTO", "EICHERMOT", "APOLLOHOSP",
    "TRENT", "BEL", "SHRIRAMFIN", "JIOFIN", "ETERNAL", "INDIGO", "MAXHEALTH",
    "TATACONSUM",
]

NEWS_FEEDS = [
    "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
    "https://news.google.com/rss/search?q=Sensex+Nifty+stock+market+when:1d&hl=en-IN&gl=IN&ceid=IN:en",
]

# AI summary mein ye shabd aaye to summary hata di jayegi (advice jaisa na lage)
BLOCKED_WORDS = [
    "buy", "sell", "target", "stop loss", "stoploss", "stop-loss", "kharid", "khareed",
    "bech", "entry", "invest karein", "invest kare", "accumulate", "book profit",
    "profit book", "recommend",
]

DISCLAIMER = "ℹ️ Sirf jaankari ke liye. Ye investment advice ya buy/sell recommendation nahi hai."


# ---------------- Helpers ----------------
def now_ist():
    return dt.datetime.now(IST)


def esc(s):
    return html.escape(str(s), quote=False)


def is_holiday(today):
    """holidays.txt mein YYYY-MM-DD format mein NSE holidays."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "holidays.txt")
    if not os.path.exists(path):
        return False
    with open(path, encoding="utf-8") as f:
        days = {line.split("#")[0].strip() for line in f if line.strip() and not line.startswith("#")}
    return today.isoformat() in days


def fetch_quotes(tickers, retries=3):
    """Har ticker ka (last, change, pct, last_date) return karta hai."""
    tickers = list(tickers)
    for attempt in range(retries):
        try:
            data = yf.download(
                tickers, period="7d", interval="1d", group_by="ticker",
                progress=False, auto_adjust=False, threads=True,
            )
            out = {}
            for t in tickers:
                try:
                    df = data[t]
                    s = df["Close"].dropna()
                    if len(s) < 2:
                        continue
                    last, prev = float(s.iloc[-1]), float(s.iloc[-2])
                    out[t] = (last, last - prev, (last - prev) / prev * 100, s.index[-1].date())
                except Exception:
                    continue
            if out:
                return out
        except Exception as e:
            print(f"[warn] quote fetch fail (try {attempt + 1}): {e}")
        time.sleep(5 * (attempt + 1))
    return {}


def fmt_num(x):
    return f"{x:,.2f}"


def arrow(chg):
    return "🟢" if chg > 0 else ("🔴" if chg < 0 else "⚪")


def quote_lines(mapping, quotes):
    lines = []
    for name, t in mapping.items():
        q = quotes.get(t)
        if not q:
            continue
        last, chg, pct, _ = q
        lines.append(f"{arrow(chg)} <b>{esc(name)}</b>: {fmt_num(last)} ({chg:+,.2f} | {pct:+.2f}%)")
    return lines


def gainers_losers(n=5):
    tickers = {f"{s}.NS": s for s in NIFTY50}
    q = fetch_quotes(tickers.keys())
    rows = [(tickers[t], v[2], v[0]) for t, v in q.items()]
    rows.sort(key=lambda r: r[1], reverse=True)
    gain = [r for r in rows if r[1] > 0][:n]
    lose = [r for r in reversed(rows) if r[1] < 0][:n]
    return gain, lose


def fetch_news(limit=5):
    seen, items = set(), []
    for url in NEWS_FEEDS:
        try:
            feed = feedparser.parse(url, request_headers={"User-Agent": "Mozilla/5.0"})
            for e in feed.entries:
                title = e.get("title", "").strip()
                key = title.lower()[:60]
                if not title or key in seen:
                    continue
                seen.add(key)
                items.append((title, e.get("link", "")))
                if len(items) >= limit:
                    return items
        except Exception as ex:
            print(f"[warn] news feed fail: {ex}")
    return items


def ai_summary(mode, facts_text):
    """Free Gemini API se 3-4 line Hinglish summary. Key na ho to khali."""
    if not GEMINI_KEY:
        return ""
    prompt = (
        "Tum ek Indian stock market news desk ke editor ho. Neeche diye gaye market data aur headlines "
        f"se '{mode}' update ke liye Hinglish (Roman Hindi + English market terms) mein 3-4 chhoti lines "
        "ka seedha summary likho: market ka mood kya raha aur kis wajah se.\n"
        "Niyam: sirf diye gaye facts aur numbers use karo, koi naya number mat banao. "
        "Kisi bhi stock, index ya commodity ko kharidne/bechne ki salah, target, stop-loss, entry level "
        "ya aage ki prediction BILKUL mat do. Emojis aur hashtags mat lagao.\n\n"
        f"DATA:\n{facts_text}"
    )
    try:
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
            headers={"x-goog-api-key": GEMINI_KEY, "Content-Type": "application/json"},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=60,
        )
        r.raise_for_status()
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception as e:
        print(f"[warn] Gemini summary fail: {e}")
        return ""
    low = text.lower()
    if any(w in low for w in BLOCKED_WORDS):
        print("[info] AI summary mein advice jaise shabd the, summary skip ki.")
        return ""
    return text


def strip_tags(s):
    import re
    return re.sub(r"<[^>]+>", "", s)


# ---------------- Message builders ----------------
def build_morning():
    q = fetch_quotes(list(GLOBAL.values()) + list(COMMODITIES.values()) + list(INDIA.values()))
    news = fetch_news(5)
    d = now_ist().strftime("%d %b %Y, %A")
    parts = [f"🌅 <b>{esc(BRAND)} | Morning Update</b>", f"📅 {d}", ""]
    g = quote_lines(GLOBAL, q)
    if g:
        parts += ["🌍 <b>Global Cues</b>"] + g + [""]
    c = quote_lines(COMMODITIES, q)
    if c:
        parts += ["🛢 <b>Commodities &amp; Currency</b>"] + c + [""]
    i = quote_lines({k: v for k, v in INDIA.items() if k != "India VIX"}, q)
    if i:
        parts += ["🇮🇳 <b>Pichhla Close</b>"] + i + [""]
    summary = ai_summary("morning (market khulne se pehle)", strip_tags("\n".join(g + c + i)) + "\n" +
                         "\n".join(t for t, _ in news))
    if summary:
        parts += ["📝 <b>Aaj ka mood</b>", esc(summary), ""]
    if news:
        parts += ["📰 <b>Top Headlines</b>"] + [f"• <a href=\"{esc(l)}\">{esc(t)}</a>" for t, l in news] + [""]
    return parts


def build_india(mode):
    q = fetch_quotes(INDIA.values())
    nifty = q.get("^NSEI")
    today = now_ist().date()
    if not nifty or nifty[3] != today:
        print("[info] Aaj Nifty ka data nahi mila (holiday / data delay). Post skip.")
        return None
    gain, lose = gainers_losers(5)
    news = fetch_news(3 if mode == "midday" else 5)
    d = now_ist().strftime("%d %b %Y, %I:%M %p")
    title = "☀️ Midday Update" if mode == "midday" else "🔔 Closing Bell"
    parts = [f"<b>{esc(BRAND)} | {title}</b>", f"📅 {d}", ""]
    idx = quote_lines(INDIA, q)
    parts += ["📊 <b>Indices</b>"] + idx + [""]
    if gain:
        parts += ["🚀 <b>Nifty Top Gainers</b>"] + [f"🟢 {esc(s)}: ₹{fmt_num(p)} ({c:+.2f}%)" for s, c, p in gain] + [""]
    if lose:
        parts += ["📉 <b>Nifty Top Losers</b>"] + [f"🔴 {esc(s)}: ₹{fmt_num(p)} ({c:+.2f}%)" for s, c, p in lose] + [""]
    if mode == "closing":
        cq = fetch_quotes(COMMODITIES.values())
        c = quote_lines(COMMODITIES, cq)
        if c:
            parts += ["🛢 <b>Commodities &amp; Currency</b>"] + c + [""]
    facts = strip_tags("\n".join(idx)) + "\nGainers: " + ", ".join(f"{s} {c:+.2f}%" for s, c, _ in gain) + \
        "\nLosers: " + ", ".join(f"{s} {c:+.2f}%" for s, c, _ in lose) + "\n" + "\n".join(t for t, _ in news)
    summary = ai_summary("midday (market ke beech)" if mode == "midday" else "closing (market band hone ke baad)", facts)
    if summary:
        parts += ["📝 <b>Summary</b>", esc(summary), ""]
    if news:
        parts += ["📰 <b>Top Headlines</b>"] + [f"• <a href=\"{esc(l)}\">{esc(t)}</a>" for t, l in news] + [""]
    return parts


def build_calls(mode):
    segs_env = os.getenv("SEGMENTS", "").strip()
    if mode == "commodity":
        segments = ["COMMODITY"]
        kind, title = "intraday", "🪙 Evening Commodity Hot Calls"
    else:
        segments = [x.strip().upper() for x in segs_env.split(",") if x.strip()] or None
        kind = "intraday" if mode == "intraday" else "swing"
        title = "🔥 Intraday Hot Calls" if kind == "intraday" else "🔥 Swing / BTST Hot Calls"
    found = scanner.hot_calls(
        kind, now_ist(), segments,
        hot_score=float(os.getenv("HOT_SCORE", "85") or 85),
        max_calls=MAX_CALLS,
        max_per_segment=int(os.getenv("MAX_PER_SEGMENT", "2") or 2),
    )
    d = now_ist().strftime("%d %b %Y, %I:%M %p")
    parts = [f"<b>{esc(BRAND)} | {title}</b>", f"📅 {d}", ""]
    if not found:
        print(f"[info] Abhi koi hot {mode} call nahi mili.")
        if not POST_IF_NO_CALLS:
            return None
        parts += ["Abhi scanner ko koi hot setup nahi mila. Agle update ka intezaar karein.", ""]
    else:
        parts += scanner.format_hot(found, esc)
    return parts


_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D\u20E3]+")


def strip_emoji(text):
    """Calls / updates se emoji hatao (math-bold note wale akshar bache rehte hain)."""
    out = []
    for line in text.split("\n"):
        lead = len(line) - len(line.lstrip(" "))
        body = re.sub(r"  +", " ", _EMOJI.sub("", line)).strip()
        body = re.sub(r"(<[a-z]+>)\s+", r"\1", body)
        out.append((" " * lead + body) if body else "")
    return "\n".join(out)


def finalize(parts, calls_post=False):
    parts = list(parts)
    if FOOTER:
        parts += [esc(FOOTER)]
    if calls_post:
        if REG_TEXT:
            parts += [esc(REG_TEXT)]
        parts += [esc(CALLS_DISCLAIMER)]
    else:
        parts += [f"<i>{DISCLAIMER}</i>"]
    text = "\n".join(parts).strip()
    if calls_post:
        text = strip_emoji(text)
    if len(text) > 4000:  # Telegram limit 4096
        text = text[:3990] + "…"
    return text


# ---------------- Telegram ----------------
def send_message(text, reply_to=None):
    """Saare channels par bhejo. Return {channel: message_id}. reply_to = {channel: message_id}."""
    if DRY_RUN:
        print("----- DRY RUN (Telegram par nahi bheja) -----")
        print(text)
        return {ch: int(time.time() * 1000) % 10**9 for ch in (CHANNELS or ["dry-run"])}
    if not TOKEN or not CHANNELS:
        sys.exit("TELEGRAM_BOT_TOKEN aur CHANNEL_IDS dono set karo.")
    ids = {}
    for ch in CHANNELS:
        payload = {"chat_id": ch, "text": text, "parse_mode": "HTML",
                   "disable_web_page_preview": True}
        if reply_to and reply_to.get(ch):
            payload["reply_parameters"] = {"message_id": int(reply_to[ch]),
                                           "allow_sending_without_reply": True}
        for attempt in range(3):
            try:
                r = requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage", json=payload, timeout=30)
                res = r.json()
                if res.get("ok"):
                    ids[ch] = res["result"]["message_id"]
                    print(f"[ok] Posted to {ch}")
                else:
                    print(f"[error] {ch}: {res.get('description')}")
                break
            except Exception as e:
                print(f"[retry {attempt + 1}/3] {ch}: {e}")
                time.sleep(5 * (attempt + 1))
    return ids


def send_to_channels(text):
    ids = send_message(text)
    return DRY_RUN or len(ids) == len(CHANNELS)


def main():
    mode = (sys.argv[1] if len(sys.argv) > 1 else "closing").lower()
    CALL_MODES = {"intraday", "swing", "commodity"}
    if mode not in {"morning", "midday", "closing"} | CALL_MODES:
        sys.exit("Mode: morning / midday / closing / intraday / swing / commodity")
    today = now_ist().date()
    if today.weekday() >= 5 or is_holiday(today):
        print("[info] Aaj market band hai. Kuch post nahi kiya.")
        return
    # GitHub ka schedule kabhi ghanto late chalta hai. Late update post karna galat hoga, isliye skip.
    WINDOWS = {"morning": ((8, 30), (10, 30)), "midday": ((11, 45), (13, 45)), "closing": ((15, 30), (17, 45)),
               "intraday": ((9, 30), (15, 0)), "swing": ((15, 15), (16, 30)), "commodity": ((17, 0), (23, 0))}
    if os.getenv("GITHUB_EVENT_NAME") == "schedule" and mode in WINDOWS:
        (h1, m1), (h2, m2) = WINDOWS[mode]
        t = now_ist().time()
        if not (dt.time(h1, m1) <= t <= dt.time(h2, m2)):
            print(f"[info] {mode} ka time nikal gaya (abhi {t.strftime('%H:%M')} IST). Late post skip kiya.")
            return
    if mode in CALL_MODES:
        parts = build_calls(mode)
    elif mode == "morning":
        parts = build_morning()
    else:
        parts = build_india(mode)
    if not parts:
        return
    ok = send_to_channels(finalize(parts, calls_post=mode in CALL_MODES))
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
