"""
Stock News Guard
Har stock call se pehle us stock ki pichhle 48 ghante ki khabrein padhta hai aur agar
koi saaf, bada (material) news call ke ulta ho to call rok deta hai.

Sources (sab free RSS, koi API key nahi):
  1. Google News RSS search, har stock ke liye alag:
       q = "Company Name" OR "NSE:SYMBOL"  +  when:2d
  2. Market feeds (Economic Times / Moneycontrol / Business Standard) — har scan mein
     sirf ek baar laaye jaate hain (prefetch), phir company naam se match hote hain.

Symbol -> company naam:
  NSE ki public EQUITY_L.csv ("NAME OF COMPANY") -> state/symbols.csv mein cache.
  Na mile to yfinance Ticker("SYM.NS").info shortName. Upar se ek chhoti haath ki
  ALIASES table (headline mein jo chhote naam aate hain, jaise L&T, RIL, SBI).

Public API:
  check(symbol, side, now) -> dict
      {"block", "support", "score", "reasons", "status", "n", ...}
  prefetch(now) -> market feeds ek baar laao (scan ke shuru mein)

CLI:
  python stock_news.py RELIANCE BUY      -> dict print
  python stock_news.py --diag            -> har feed ka HTTP status + item count
  python stock_news.py --selftest        -> offline fixtures se parsing/classification test

Sab kuch "fail soft" hai: network fail ho to status "unknown", block False — bot
ruke nahi, bas news check ka faisla nahi hota.
"""

import csv
import difflib
import io
import json
import os
import re
import sys
import threading
import time
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import requests
import feedparser

IST = ZoneInfo("Asia/Kolkata")
UTC = dt.timezone.utc
HERE = Path(__file__).resolve().parent
STATE_DIR = HERE / "state"
SYMBOLS_CSV = STATE_DIR / "symbols.csv"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-IN,en;q=0.9"}

# Timeouts: (connect, read) seconds. Ek check ~3 s ke andar rahe.
STOCK_TIMEOUT = (2.0, 2.5)
MARKET_TIMEOUT = (2.5, 4.0)       # market feeds scan mein ek hi baar, parallel
NSE_TIMEOUT = (3.0, 6.0)

CACHE_TTL = 20 * 60               # per symbol cache: 20 minute (ek run ke andar)
MARKET_TTL = 20 * 60
SYMBOLS_MAX_AGE = 7 * 86400       # symbols.csv hafte mein ek baar refresh
LOOKBACK_H = 48                   # sirf pichhle 48 ghante ki khabar
FULL_WEIGHT_H = 12                # 0-12h poora weight, 12-48h aadha
STRONG_WINDOW_H = 24              # strong ulti khabar 24h ke andar ho to seedha block
UNKNOWN_AGE_H = 24.0              # date na mile to 24h purani maano (conservative)

NSE_EQUITY_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
GOOGLE_NEWS_URL = ("https://news.google.com/rss/search?q={q}+when:2d"
                   "&hl=en-IN&gl=IN&ceid=IN:en")

# Shared market RSS feeds (scan mein ek baar). Koi feed band ho jaye to baaki chalte rahenge.
MARKET_FEEDS = {
    "ET": "https://economictimes.indiatimes.com/markets/stocks/news/rssfeeds/2146842.cms",
    "ET Markets": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
    "Moneycontrol": "https://www.moneycontrol.com/rss/latestnews.xml",
    "MC Buzzing": "https://www.moneycontrol.com/rss/buzzingstocks.xml",
    "MC Results": "https://www.moneycontrol.com/rss/results.xml",
    "BS Markets": "https://www.business-standard.com/rss/markets-106.rss",
    "BS Companies": "https://www.business-standard.com/rss/companies-101.rss",
}

# Equity nahi hain -> news check skip (status "unknown", block False)
NON_EQUITY = {
    "NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX", "NIFTYNXT50",
    "GOLD", "GOLDM", "SILVER", "SILVERM", "CRUDEOIL", "CRUDEOILM", "NATURALGAS",
    "NATGASMINI", "COPPER", "ZINC", "ALUMINIUM", "LEAD", "NICKEL",
    "USDINR", "EURINR", "GBPINR", "JPYINR",
}

# ---------------- Haath ki alias table ----------------
# Sirf wo naam jo headline mein NSE ke official naam se alag likhe jaate hain.
# "names": extra naam (2-5 akshar wale ALL-CAPS naam case-sensitive match hote hain,
#          taaki "ITC" kabhi "Kitchen"/"itch" se na mile).
# "exclude": ye bade naam pehle text se hata diye jaate hain, taaki group ki doosri
#            company par galat match na ho (jaise "SBI Life" SBIN nahi hai).
# Group ka akela naam ("Mahindra", "Tata", "Adani") jaan-boojh kar nahi rakha —
# wo kai companies par fit hota hai.
ALIASES = {
    "M&M": {"names": ["Mahindra & Mahindra", "Mahindra and Mahindra", "M&M"],
            "exclude": ["M&M Financial", "M&M Finance"]},
    "HDFCBANK": {"names": ["HDFC Bank"]},
    "RELIANCE": {"names": ["Reliance Industries", "RIL", "Reliance"],
                 "exclude": ["Reliance Power", "Reliance Infra", "Reliance Infrastructure",
                             "Reliance Capital", "Reliance Communications", "Reliance Home",
                             "Reliance General", "Reliance Nippon", "Reliance Securities",
                             "Reliance Naval", "Reliance Mutual Fund", "Reliance MF"]},
    "LT": {"names": ["Larsen & Toubro", "Larsen and Toubro", "L&T"],
           "exclude": ["L&T Finance", "L&T Technology", "L&T Tech", "L&T Infotech",
                       "L&T Mutual Fund", "LTIMindtree"]},
    "SBIN": {"names": ["State Bank of India", "SBI"],
             "exclude": ["SBI Life", "SBI Card", "SBI Cards", "SBI MF", "SBI Mutual Fund",
                         "SBI General", "SBI Funds"]},
    "TCS": {"names": ["Tata Consultancy Services", "Tata Consultancy", "TCS"]},
    "INFY": {"names": ["Infosys"]},
    "HINDUNILVR": {"names": ["Hindustan Unilever", "HUL"]},
    "BHARTIARTL": {"names": ["Bharti Airtel", "Airtel"]},
    "KOTAKBANK": {"names": ["Kotak Mahindra Bank", "Kotak Bank"]},
    "ICICIBANK": {"names": ["ICICI Bank"]},
    "AXISBANK": {"names": ["Axis Bank"]},
    "BAJFINANCE": {"names": ["Bajaj Finance"]},
    "MARUTI": {"names": ["Maruti Suzuki", "Maruti"]},
    "SUNPHARMA": {"names": ["Sun Pharma", "Sun Pharmaceutical"]},
    "DRREDDY": {"names": ["Dr Reddy's", "Dr. Reddy's", "Dr Reddys", "Dr Reddy"]},
    "TITAN": {"names": ["Titan"]},
    "ITC": {"names": ["ITC"], "exclude": ["ITC Hotels"]},
    "ITCHOTELS": {"names": ["ITC Hotels"]},
    "ONGC": {"names": ["ONGC", "Oil and Natural Gas"]},
    "NTPC": {"names": ["NTPC"]},
    "COALINDIA": {"names": ["Coal India", "CIL"]},
    "BEL": {"names": ["Bharat Electronics", "BEL"]},
    "HAL": {"names": ["Hindustan Aeronautics", "HAL"]},
    "TATASTEEL": {"names": ["Tata Steel"]},
}

# Company naam ke ant se hatane wale shabd
_SUFFIX_RE = re.compile(r"[\s,.]*\b(limited|ltd\.?|ltd|pvt\.?|private|incorporated|inc\.?)\s*$",
                        re.I)
_TRAIL_GENERIC = re.compile(r"\s+(industries|industry|corporation|corp\.?|company|co\.?|"
                            r"enterprises|holdings)$", re.I)
# Ye akele shabd kabhi company naam variant nahi banenge (group / aam shabd)
GENERIC_NAMES = {
    "india", "indian", "bank", "power", "gold", "tata", "adani", "bajaj", "reliance",
    "mahindra", "birla", "jindal", "godrej", "hindustan", "bharat", "national", "max",
    "future", "the", "global", "capital", "finance", "energy", "infra", "steel", "sun",
    "star", "united", "first", "new", "best", "life", "general", "sbi", "hdfc", "icici",
}


# =====================================================================
#                       SYMBOL -> COMPANY NAAM
# =====================================================================
_sym_lock = threading.Lock()
_symbols = None          # {SYMBOL: "Company Name Limited"}
_yf_names = {}           # yfinance fallback cache


def norm_symbol(sym):
    s = (sym or "").strip().upper()
    for p in ("NSE:", "BSE:"):
        if s.startswith(p):
            s = s[len(p):]
    for suf in (".NS", ".BO"):
        if s.endswith(suf):
            s = s[: -len(suf)]
    return s


def _parse_equity_csv(text):
    out = {}
    rdr = csv.DictReader(io.StringIO(text))
    for row in rdr:
        row = {(k or "").strip().upper(): (v or "").strip() for k, v in row.items()}
        sym = row.get("SYMBOL")
        name = row.get("NAME OF COMPANY") or row.get("NAME")
        if sym and name:
            out[sym.upper()] = name
    return out


def load_symbols(refresh=False):
    """NSE equity list: pehle cache (state/symbols.csv), purani ho to NSE se naya laao.
    NSE fail -> purana cache hi chalega. Kuch na mile to khali dict."""
    global _symbols
    with _sym_lock:
        if _symbols is not None and not refresh:
            return _symbols
        cached, age = {}, None
        if SYMBOLS_CSV.exists():
            try:
                cached = _parse_equity_csv(SYMBOLS_CSV.read_text(encoding="utf-8"))
                age = time.time() - SYMBOLS_CSV.stat().st_mtime
            except Exception as ex:
                print(f"[news] symbols.csv padh nahi paaye: {ex}")
        if cached and age is not None and age < SYMBOLS_MAX_AGE and not refresh:
            _symbols = cached
            return _symbols
        fresh = {}
        try:
            r = requests.get(NSE_EQUITY_URL, headers=HEADERS, timeout=NSE_TIMEOUT)
            if r.status_code == 200 and "SYMBOL" in r.text[:200].upper():
                fresh = _parse_equity_csv(r.text)
        except Exception as ex:
            print(f"[news] NSE equity list fail: {type(ex).__name__}")
        if len(fresh) > 500:
            try:
                STATE_DIR.mkdir(parents=True, exist_ok=True)
                with open(SYMBOLS_CSV, "w", encoding="utf-8", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["SYMBOL", "NAME OF COMPANY"])
                    for k in sorted(fresh):
                        w.writerow([k, fresh[k]])
            except Exception as ex:
                print(f"[news] symbols.csv likh nahi paaye: {ex}")
            _symbols = fresh
        else:
            _symbols = cached
        return _symbols


def _yf_short_name(sym, wait=3.0):
    """yfinance fallback, max `wait` second (info kabhi kabhi atak jaata hai)."""
    if sym in _yf_names:
        return _yf_names[sym]
    box = {}

    def run():
        try:
            import yfinance as yf
            info = yf.Ticker(f"{sym}.NS").info or {}
            box["n"] = info.get("shortName") or info.get("longName") or ""
        except Exception:
            box["n"] = ""

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(wait)
    name = box.get("n", "")
    _yf_names[sym] = name
    return name


def clean_name(name):
    """'Larsen & Toubro Limited' -> 'Larsen & Toubro'"""
    n = re.sub(r"\s+", " ", (name or "")).strip()
    n = re.sub(r"\((india|i)\)", "", n, flags=re.I).strip()
    prev = None
    while prev != n:
        prev = n
        n = _SUFFIX_RE.sub("", n).strip(" ,.-")
    n = re.sub(r"^the\s+", "", n, flags=re.I)
    return n.strip()


def name_variants(name):
    """Ek company naam se matching ke variants: saaf naam, '&'/'and' dono,
    'Industries/Corporation' hata kar (sirf agar 2+ shabd bachein), Pharma short form."""
    base = clean_name(name)
    if not base:
        return []
    out = [base]
    if "&" in base:
        out.append(re.sub(r"\s*&\s*", " and ", base))
    elif re.search(r"\band\b", base, re.I):
        out.append(re.sub(r"\s+and\s+", " & ", base, flags=re.I))
    short = _TRAIL_GENERIC.sub("", base).strip()
    if short != base and len(short.split()) >= 2:
        out.append(short)
    for v in list(out):
        p = re.sub(r"\bpharmaceuticals?\b", "Pharma", v, flags=re.I)
        if p != v:
            out.append(p)
    res = []
    for v in out:
        v = v.strip()
        if len(v) < 3 or v.lower() in GENERIC_NAMES or v in res:
            continue
        res.append(v)
    return res


def company_terms(symbol):
    """Symbol ke liye (names, excludes, display_name). names mein symbol bhi hota hai."""
    sym = norm_symbol(symbol)
    names, excludes = [], []
    al = ALIASES.get(sym, {})
    names += al.get("names", [])
    excludes += al.get("exclude", [])
    full = load_symbols().get(sym, "")
    if not full and not al:      # alias hai to yfinance ka 3 s intezaar bachao
        full = _yf_short_name(sym)
    for v in name_variants(full):
        if v not in names:
            names.append(v)
    # NSE symbol khud (ALL-CAPS, case-sensitive) — jaise "ONGC", "TATASTEEL"
    if len(sym) >= 3 and sym.isalpha() and sym not in names and sym.lower() not in GENERIC_NAMES:
        names.append(sym)
    display = clean_name(full) or (names[0] if names else sym)
    return names, excludes, display


def _term_regex(term):
    """Poora-shabd match. Chhota ALL-CAPS naam (<=5, jaise ITC/RIL/L&T) case-sensitive."""
    parts = [re.escape(p) for p in term.split()]
    body = r"\s+".join(parts)
    pat = r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])"
    letters = re.sub(r"[^A-Za-z]", "", term)
    case_sensitive = letters.isupper() and len(term) <= 10 and " " not in term
    return re.compile(pat, 0 if case_sensitive else re.I)


class Matcher:
    def __init__(self, names, excludes):
        self.names = [(n, _term_regex(n)) for n in names]
        self.excludes = [_term_regex(e) for e in excludes]

    def match(self, text):
        t = text or ""
        for ex in self.excludes:
            t = ex.sub(" ", t)
        t = re.sub(r"\bNSE:\s*", "NSE: ", t)
        for n, rx in self.names:
            if rx.search(t):
                return n
        return None


# ---- Market wrap / bahut saari companies wali headline pehchanna ----
_first_word_idx = None
_symbol_set = None
ACRONYM_STOP = {"NSE", "BSE", "IPO", "FII", "FPI", "DII", "CEO", "CFO", "GDP", "RBI", "SEBI",
                "USD", "INR", "GST", "ETF", "SIP", "NAV", "OFS", "QIP", "AGM", "EGM", "MSCI",
                "FY", "YOY", "QOQ", "EPS", "PAT", "EBITDA", "NCLT", "SAT", "ED", "CBI", "US",
                "UK", "EU", "AI", "IT", "MF", "PSU", "LIVE", "IST", "NEWS", "Q1", "Q2", "Q3",
                "Q4", "FDA", "USFDA", "DCGI", "PLI", "EV", "UPI", "NBFC", "CPI", "WPI", "IIP",
                "PMI", "OMC", "OMCS", "HNI", "LTP", "VIX", "ATH"}


def _build_company_index():
    """Pehle shabd -> company naam list (sab NSE companies). Headline mein kitni
    alag companies hain ye ginne ke liye (wrap headline pakadne ke liye)."""
    global _first_word_idx, _symbol_set
    if _first_word_idx is not None:
        return
    idx = {}
    syms = load_symbols()
    pairs = list(syms.items())
    for s, al in ALIASES.items():
        for n in al.get("names", []):
            pairs.append((s, n))
    for sym, full in pairs:
        for v in (name_variants(full) if full not in ALIASES.get(sym, {}).get("names", [])
                  else [full]):
            w = v.split()[0].lower()
            if len(v.split()) == 1 and v.lower() in GENERIC_NAMES:
                continue
            idx.setdefault(w, set()).add((sym, v.lower()))
    _first_word_idx = idx
    _symbol_set = set(syms) | set(ALIASES)


def count_companies(title):
    _build_company_index()
    low = (title or "").lower()
    words = re.findall(r"[a-z0-9&.'-]+", low)
    found = set()
    for w in set(words):
        for sym, v in _first_word_idx.get(w.strip(".'"), ()):
            if re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", low):
                found.add(sym)
    for tok in re.findall(r"\b[A-Z][A-Z&]{2,}\b", title or ""):
        if tok in _symbol_set and tok not in ACRONYM_STOP:
            found.add(tok)
    return len(found)


WRAP_MARKERS = re.compile(
    r"stocks? to watch|stocks? in (the )?news|buzzing stocks|top gainers|top losers|"
    r"gainers (and|&) losers|stocks? to buy|shares? to buy|stocks? to sell|trade setup|"
    r"market wrap|closing bell|opening bell|market live|live updates?|live blog|"
    r"stock market (today|live|highlights)|stocks? that moved|hot stocks|"
    r"share market (today|live)|aaj ke stocks|in focus today|stocks? in focus", re.I)
INDEX_WORDS = re.compile(r"\b(sensex|nifty)\b", re.I)


def is_market_wrap(title):
    """Generic market-wrap headline (kai stocks ek saath) -> ignore.
    Niyam: 3+ company naam, ya list wale shabd (stocks to watch / top gainers / live updates),
    ya Sensex+Nifty ke saath aise shabd."""
    t = title or ""
    if WRAP_MARKERS.search(t):
        return True
    if count_companies(t) >= 3:
        return True
    if INDEX_WORDS.search(t) and re.search(r"\b(stocks|shares)\b", t, re.I) and \
            len(re.findall(r",", t)) >= 2:
        return True
    return False


# =====================================================================
#                       CLASSIFICATION (keyword table)
# =====================================================================
# Har rule: (regex, weight, tag). Table upar se neeche chalti hai; jo phrase match
# hua wo text se "mask" ho jaata hai, taaki neeche ka rule usi shabd ko dobara na gine.
# Isliye khaas (override) phrase pehle hain: "cuts target", "falls short", "loss narrows",
# "pledge released", "denies"... phir strong, phir mild.
# Headline score: ek taraf strong (+/-2) aur doosri taraf halka ho to strong jeetta hai;
# warna sabse bada positive + sabse bada negative (dono strong -> 0, cancel).
# Range -2..+2.  +2/-2 = strong (material), +1/-1 = halka.

_W = r"(?:\W+\S+){0,%d}?\W+"     # beech mein 0..n shabd


def _r(p):
    return re.compile(p, re.I)


RULES = [
    # ---------- Override / khaas phrase (pehle) ----------
    (_r(r"\b(cuts?|cut|slashes|slashed|lowers?|lowered|reduces?|reduced|trims?|trimmed|"
        r"revises? down|revised down)\b" + _W % 3 + r"(target|price target|tp|estimates?|"
        r"guidance|outlook|forecast)\b"), -2, "target/guidance cut"),
    (_r(r"\b(target|price target|guidance|outlook|forecast)\b" + _W % 2 +
        r"(cut|slashed|lowered|reduced|trimmed)\b"), -2, "target/guidance cut"),
    (_r(r"\b(falls?|fell|falling) short\b|\bshort of (street |analyst )?(estimates?|"
        r"expectations?)\b"), -2, "misses estimates"),
    (_r(r"\b(loss(es)?)\b" + _W % 2 + r"(narrows?|narrowed|shrinks?|shrank|reduces?|"
        r"pares?)\b"), 1, "loss narrows"),
    (_r(r"\b(loss(es)?)\b" + _W % 2 + r"(widens?|widened|deepens?|deepened|balloons?|"
        r"swells?)\b"), -2, "loss widens"),
    (_r(r"\b(swings?|swung|slips?|slipped|turns?|turned) (in)?to (a )?(net )?loss\b"), -2,
     "swings to loss"),
    (_r(r"\b(swings?|swung|turns?|turned|returns?|returned) (in)?to (a )?(net )?profit\b"), 2,
     "swings to profit"),
    (_r(r"\b(releases?|released|revokes?|revoked|reduces?|reduced|cuts?) (its |entire |"
        r"all )?(share )?pledge|\bpledge (released|revoked|reduced|cut|nil)\b"), 1,
     "pledge release"),
    (_r(r"\b(SAT|tribunal|high court|supreme court|HC|SC|court)\b" + _W % 3 +
        r"(sets? aside|quashe[sd]|quash|stays?|stayed|dismisses|dismissed)\b"), 1,
     "court relief"),
    (_r(r"\bSEBI\b" + _W % 3 + r"(drops?|dropped|closes?|closed|disposes?|disposed|"
        r"settles?|settled)\b"), 1, "SEBI matter closed"),
    (_r(r"\b(no|nil) (impact|material impact|effect)\b"), 0, "no impact"),

    # ---------- Strong positive (+2) ----------
    (_r(r"\b(bags?|bagged|wins?|won|secures?|secured|receives?|received|lands?|landed|"
        r"bag|gets?|got|clinches?|clinched|grabs?|bags)\b" + _W % 6 +
        r"(orders?|contracts?|projects?|deals?|LoA|letter of award|mandate)\b"), 2,
     "order/contract win"),
    (_r(r"\b(order (win|inflow|book)|new orders?|big order|mega order|large order|"
        r"major order)\b"), 2, "order win"),
    (_r(r"(bada|naya|bade|badi) (order|theka)|order mila|theka mila|ऑर्डर मिला|"
        r"बड़ा ऑर्डर|ठेका मिला"), 2, "hindi order win"),
    (_r(r"\b(mutual fund|MFs?|LIC|FIIs?|FPIs?|DIIs?|SBI MF|HDFC MF|Nippon|ICICI Pru|"
        r"Goldman|Morgan Stanley|Societe Generale|BofA|investors?|promoters?|marquee "
        r"investor)\b" + _W % 6 + r"(buys?|bought|picks? up|picked up|acquires?|acquired|"
        r"raises?|raised|hikes?|hiked|ups|upped|increases?|increased|adds?|added)\b" +
        _W % 4 + r"(stake|shares|equity)\b"), 2, "stake buy"),
    (_r(r"\b(bulk|block) deals?\b" + _W % 6 + r"(buys?|bought|picks? up|picked up|"
        r"acquires?|acquired)\b"), 2, "bulk deal buy"),
    (_r(r"\b(buys?|bought|picks? up|picked up)\b" + _W % 6 + r"(via|in|through) "
        r"(a )?(bulk|block) deals?\b"), 2, "bulk deal buy"),
    (_r(r"\b(raises?|raised|hikes?|hiked|ups|upped|increases?|increased) (its |their )?"
        r"stake\b|\bstake (hike|increase)\b"), 2, "stake buy"),
    (_r(r"\b(acquires?|acquired|acquisition of|to acquire|completes? acquisition|buys out|"
        r"takeover of)\b"), 2, "acquisition"),
    (_r(r"\b(beats?|beat|tops?|topped|surpass(es|ed)?|exceeds?|exceeded|ahead of|above)\b" +
        _W % 3 + r"(estimates?|expectations?|street|forecasts?|consensus|views?)\b"), 2,
     "results beat"),
    (_r(r"\b(net profit|profit|PAT|earnings|net income|revenue|EBITDA|sales|income)\b" +
        _W % 4 + r"(jumps?|jumped|surges?|surged|soars?|soared|zooms?|zoomed|doubles?|"
        r"doubled|triples?|tripled|skyrockets?|spikes?|spiked|leaps?|leapt|rockets?|"
        r"multifold|rises? \d{2,}|up \d{2,})"), 2, "profit jumps"),
    (_r(r"\b(record|highest[- ]ever|best[- ]ever)\b" + _W % 2 + r"(profit|revenue|"
        r"earnings|sales|quarter)\b"), 2, "record results"),
    (_r(r"\bupgrade[sd]?\b|\bupgrading\b"), 2, "upgrade"),
    (_r(r"\b(raises?|raised|hikes?|hiked|ups|upped|lifts?|lifted|increases?|increased|"
        r"revises? up|revised up)\b" + _W % 3 + r"(target|price target|TP|guidance|"
        r"outlook)\b"), 2, "target raised"),
    (_r(r"\b(target|price target|guidance)\b" + _W % 2 + r"(raised|hiked|increased|"
        r"upped|revised upward)\b"), 2, "target raised"),
    (_r(r"\b(US ?FDA|USFDA|DCGI|EMA|EU GMP|CDSCO)\b" + _W % 5 + r"(approval|approves?|"
        r"approved|nod|clearance|clears?|cleared|EIR|nai|go-ahead)\b"), 2,
     "USFDA approval"),
    (_r(r"\b(approval|nod|clearance|go-ahead|EIR)\b" + _W % 5 + r"(US ?FDA|USFDA|DCGI|"
        r"EMA)\b"), 2, "USFDA approval"),
    (_r(r"\bbuy[- ]?backs?\b"), 2, "buyback"),
    (_r(r"\b(record|all[- ]time|lifetime|52[- ]week) high\b" + _W % 6 +
        r"(volumes?|turnover)\b|\b(volumes?|turnover)\b" + _W % 6 +
        r"(record|all[- ]time|lifetime|52[- ]week) high\b"), 2, "record high on volume"),

    # ---------- Strong negative (-2) ----------
    (_r(r"\bSEBI\b" + _W % 6 + r"(orders?|bars?|barred|bans?|banned|penal(ty|ties|ises?|"
        r"izes?|ised|ized)|fines?|fined|show[- ]cause|notices?|probes?|probing|"
        r"investigat\w*|attach\w*|impounds?|debars?|debarred|restrains?|restrained|"
        r"interim order|adjudication|crackdown|action)\b"), -2, "SEBI action"),
    (_r(r"\b(show[- ]cause|SCN)\b"), -2, "show-cause notice"),
    (_r(r"\b(raids?|raided|searches|search operations?|chhapemari|chhapa|"
        r"छापेमारी|छापा)\b"), -2, "raid"),
    (_r(r"\b(ED|CBI|DRI|SFIO|I-T|IT department|income[- ]tax department|DGGI)\b" + _W % 4 +
        r"(probe|probes|case|summons|summoned|arrests?|arrested|searches|search|attaches|"
        r"freezes|notice|raids?)\b"), -2, "agency action"),
    (_r(r"\b(probe|probes|probed|investigation|investigating|under (the )?scanner|forensic "
        r"audit|whistle-?blower)\b"), -2, "probe"),
    (_r(r"\b(fraud|frauds|scam|scams|fraudulent|embezzle\w*|siphon\w*|money laundering|"
        r"accounting irregularit\w*|irregularities|manipulat\w*|insider trading|"
        r"ghotala|घोटाला|धोखाधड़ी)\b"), -2, "fraud"),
    (_r(r"\b(defaults?|defaulted|default on|missed (interest|coupon|loan) payment|"
        r"delays? (interest|coupon|loan) payment)\b"), -2, "default"),
    # NCLT akela nahi (merger scheme bhi NCLT approve karta hai) — sirf insolvency wale shabd
    (_r(r"\b(insolvency|bankrupt\w*|IBC|liquidation|winding up|CIRP)\b|\bNCLT\b" + _W % 3 +
        r"(admits?|admitted|initiates?|insolvency)\b"), -2, "insolvency"),
    (_r(r"\bdowngrade[sd]?\b|\bdowngrading\b"), -2, "downgrade"),
    (_r(r"\b(net profit|profit|PAT|earnings|net income|revenue|EBITDA|sales|margins?|"
        r"income)\b" + _W % 4 + r"(falls?|fell|drops?|dropped|declines?|declined|slumps?|"
        r"slumped|plunges?|plunged|plummets?|plummeted|tumbles?|tumbled|sinks?|sank|"
        r"halves|halved|shrinks?|shrank|crash\w*|nosedives?|down \d{2,}|dips? \d{2,}|"
        r"slides?|slid|contracts?|contracted|erodes?|eroded)\b"), -2, "profit falls"),
    (_r(r"\b(miss(es|ed)?|below|lags?|lagged|trails?|trailed|disappoints?|disappointing|"
        r"weak(er)?[- ]than[- ]expected)\b" + _W % 3 + r"(estimates?|expectations?|street|"
        r"forecasts?|consensus|views?)\b|\bweak(er)?[- ]than[- ]expected\b"), -2,
     "misses estimates"),
    (_r(r"\b(fire|blaze|blast|explosion|accident|leak|aag)\b" + _W % 6 + r"(plant|factory|"
        r"unit|facility|refinery|warehouse|site|premises)\b|\b(plant|factory|unit|facility|"
        r"refinery|warehouse)\b" + _W % 4 + r"(fire|blaze|blast|explosion|shut ?down|shut|"
        r"halted|closure|sealed)\b"), -2, "plant fire/shutdown"),
    (_r(r"\b(CEO|MD|CFO|COO|chairman|chairperson|managing director|chief executive|"
        r"founder|auditors?|whole[- ]time director|president)\b" + _W % 5 +
        r"(quits?|resigns?|resigned|steps? down|stepped down|exits?|exited|sacked|fired|"
        r"removed|ousted|leaves|left)\b|\bresignation of (its )?(CEO|MD|CFO|chairman|"
        r"auditor)\b|\b(auditor) (quits|resigns|resignation)\b"), -2, "CEO/auditor quits"),
    (_r(r"\b(promoters?|promoter group|founders?|PE firm|private equity|parent|"
        r"FIIs?|FPIs?|investors?|Temasek|Blackstone|Warburg|KKR|Bain|Carlyle)\b" + _W % 6 +
        r"(sells?|sold|offloads?|offloaded|dumps?|dumped|trims?|trimmed|cuts?|pares?|"
        r"pared|exits?|exited|divests?|divested|unloads?|reduces?|reduced)\b"), -2,
     "promoter/big holder sells"),
    (_r(r"\b(bulk|block) deals?\b" + _W % 6 + r"(sells?|sold|offloads?|offloaded|"
        r"dumps?|exits?|unloads?)\b|\b(sells?|sold|offloads?|offloaded)\b" + _W % 6 +
        r"(via|in|through) (a )?(bulk|block) deals?\b"), -2, "block deal sell"),
    (_r(r"\b(stake sale|OFS|offer for sale)\b"), -1, "stake sale/OFS"),
    (_r(r"\b(pledges?|pledged|pledging|pledge invoked|invokes? pledge|invocation)\b"), -2,
     "pledge"),
    (_r(r"\b(warning letter|import alert|OAI|official action indicated)\b"), -2,
     "USFDA warning/import alert"),
    (_r(r"\b(licen[cs]e|registration|approval)\b" + _W % 3 + r"(cancel\w*|suspend\w*|"
        r"revok\w*)\b"), -2, "licence cancelled"),

    # ---------- Halka positive (+1) ----------
    (_r(r"\b(net profit|profit|PAT|earnings|revenue|EBITDA|sales|margins?)\b" + _W % 4 +
        r"(rises?|rose|grows?|grew|climbs?|climbed|gains?|gained|improves?|improved|"
        r"increases?|increased|up|expands?|expanded)\b"), 1, "profit up"),
    (_r(r"\b(bonus (issue|shares)|stock split|special dividend|dividend)\b"), 1,
     "dividend/bonus"),
    (_r(r"\b\d+(\.\d+)?\s?% upside\b|\bsees? upside\b"), 1, "broker upside"),
    (_r(r"\b(buy rating|outperform|overweight|accumulate|initiates? coverage with (a )?buy|"
        r"top pick|bullish|strong buy)\b"), 1, "broker positive"),
    (_r(r"\b(upper circuit|52[- ]week high|record high|all[- ]time high|lifetime high)\b"), 1,
     "new high"),
    (_r(r"\b(shares?|stocks?|scrip)\b" + _W % 3 + r"(jumps?|jumped|surges?|surged|soars?|"
        r"soared|zooms?|zoomed|rall(y|ies|ied)|climbs?|climbed|gains?|gained|spurts?|"
        r"skyrockets?)\b|\b(jumps?|surges?|soars?|zooms?|rallies) \d+(\.\d+)?\s?%"), 1,
     "share up"),
    (_r(r"\b(partnership|ties? up|tie-up|MoU|joint venture|JV|collaboration|launches?|"
        r"launched|capacity expansion|expands? capacity|commissions?|commissioned)\b"), 1,
     "business positive"),
    (_r(r"\b(tezi|तेजी|uchhal|उछाल|munafa badha|मुनाफा बढ़ा|"
        r"मुनाफे में उछाल|rocket)\b"), 1, "hindi positive"),

    # ---------- Halka negative (-1) ----------
    (_r(r"\b(sell rating|underperform|underweight|reduce rating|bearish|"
        r"initiates? coverage with (a )?sell)\b"), -1, "broker negative"),
    (_r(r"\b(net loss|posts? loss|reports? loss|loss of)\b"), -1, "loss"),
    (_r(r"\b(lower circuit|52[- ]week low|record low|all[- ]time low|multi-year low)\b"),
     -1, "new low"),
    (_r(r"\b(shares?|stocks?|scrip)\b" + _W % 3 + r"(falls?|fell|drops?|dropped|declines?|"
        r"declined|slumps?|slumped|plunges?|plunged|tanks?|tanked|crash\w*|tumbles?|"
        r"tumbled|sinks?|sank|slides?|slid|slips?|slipped|dips?|dipped|dives?|dived|nosedives?|"
        r"skids?|falls? \d)\b|"
        r"\b(plunges?|tanks?|crashes|tumbles|slumps) \d+(\.\d+)?\s?%"), -1, "share down"),
    (_r(r"\b(penalty|penalised|penalized|fined|fine of|tax demand|GST demand|demand notice|"
        r"GST notice|tax notice)\b"), -1, "penalty/tax demand"),
    (_r(r"\b(close|closes|closing|shut|shuts|shutting)\b" + _W % 3 + r"(plant|factory|unit|"
        r"facility|operations)\b|\b(layoffs?|job cuts?|cut \S+ jobs)\b"), -1,
     "closure/layoffs"),
    (_r(r"\b(recall|recalls|recalled|strike|lockout|Form 483|observations)\b"), -1,
     "recall/483/strike"),
    (_r(r"\b(resigns?|resigned|resignation|quits?)\b"), -1, "resignation"),
    (_r(r"\b(girawat|गिरावट|dhadam|धड़ाम|munafa ghata|मुनाफा घटा|मुनाफे में गिरावट|"
        r"shikanja|शिकंजा|jhatka|झटका)\b"), -1, "hindi negative"),
]

# Inke 4 shabd ke andar pehle aane par rule cancel (0) — "denies fraud", "no default"
NEGATORS = re.compile(r"\b(no|not|never|denies|denied|deny|refutes?|refuted|rejects?|rejected|"
                      r"dismisses|rules? out|ruled out|without|nahi|nahin|won't|cannot|"
                      r"clears?|cleared|free of|false|fake|baseless|unlikely)\b", re.I)
# Poori headline mein ye ho to saare NEGATIVE rules 0 (company ki safai / afwaah)
CLARIFY = re.compile(r"\b(denies|denied|refutes|refuted|clarifies|clarification|baseless|"
                     r"rumou?rs?|speculation|fake news|no truth)\b", re.I)


def _negated(text, start):
    before = text[:start]
    words = re.findall(r"[\w'-]+", before)[-4:]
    return bool(NEGATORS.search(" ".join(words)))


def classify(title):
    """Headline -> (score -2..+2, [tags]). Transparent keyword table, koi AI nahi."""
    text = " " + re.sub(r"\s+", " ", title or "") + " "
    clarify = bool(CLARIFY.search(text))
    pos, neg, tags = 0, 0, []
    for rx, w, tag in RULES:
        for m in list(rx.finditer(text)):
            s, e = m.span()
            if w == 0:
                tags.append(tag)
            elif _negated(text, s) or (w < 0 and clarify):
                tags.append(f"~{tag}")
            else:
                tags.append(tag)
                if w > 0:
                    pos = max(pos, w)
                else:
                    neg = min(neg, w)
            text = text[:s] + " " * (e - s) + text[e:]   # mask: dobara gina na jaye
    # Strong ek taraf aur doosri taraf sirf halka -> strong jeetega
    # (jaise "NCLT order ke baad shares 2% upar" ko -1 na bana de). Dono strong -> cancel.
    if neg <= -2 and pos < 2:
        score = neg
    elif pos >= 2 and neg > -2:
        score = pos
    else:
        score = pos + neg
    return max(-2, min(2, score)), tags


# =====================================================================
#                           FETCH + PARSE
# =====================================================================
def _to_dt(struct):
    if not struct:
        return None
    try:
        return dt.datetime(*struct[:6], tzinfo=UTC)
    except Exception:
        return None


def parse_feed(content, source):
    """RSS bytes -> [{title, source, published, link}]. Google News ka ' - Source' hata deta hai."""
    feed = feedparser.parse(content)
    out = []
    for e in feed.entries:
        title = re.sub(r"\s+", " ", (e.get("title") or "")).strip()
        if not title:
            continue
        src = source
        s = e.get("source")
        if isinstance(s, dict) and s.get("title"):
            src = s["title"].strip()
        if source == "Google News":
            m = re.match(r"^(.*\S)\s+-\s+([^-]{2,60})$", title)
            if m:
                title, tail = m.group(1).strip(), m.group(2).strip()
                if src == "Google News":
                    src = tail
        pub = _to_dt(e.get("published_parsed") or e.get("updated_parsed"))
        out.append({"title": title, "source": src, "published": pub,
                    "link": e.get("link", ""), "feed": source})
    return out


def _get(url, timeout):
    """(status, content|None, err). Kabhi exception nahi uthata."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        return r.status_code, (r.content if r.status_code == 200 else None), ""
    except Exception as ex:
        return None, None, type(ex).__name__


_market = {"at": 0.0, "items": [], "ok": 0, "status": {}}
_market_lock = threading.Lock()
_stock_cache = {}


def prefetch(now=None, force=False):
    """Market RSS feeds ek baar (parallel) laao. Scan ke shuru mein call karo.
    Return: kitne feeds OK aaye."""
    with _market_lock:
        if not force and _market["at"] and time.monotonic() - _market["at"] < MARKET_TTL:
            return _market["ok"]
        items, status, ok = [], {}, 0

        def one(kv):
            name, url = kv
            code, content, err = _get(url, MARKET_TIMEOUT)
            its = parse_feed(content, name) if content else []
            return name, code, err, its

        with ThreadPoolExecutor(max_workers=len(MARKET_FEEDS) + 1) as ex:
            sym_job = ex.submit(load_symbols)     # NSE list bhi saath-saath (ek baar)
            for name, code, err, its in ex.map(one, MARKET_FEEDS.items()):
                status[name] = code if code else err
                if code == 200:
                    ok += 1
                    items += its
            try:
                sym_job.result()
            except Exception:
                pass
        _market.update(at=time.monotonic(), items=items, ok=ok, status=status)
        return ok


def google_news_url(symbol, display):
    q = f'"{display}" OR "NSE:{symbol}"' if display else f'"NSE:{symbol}"'
    return GOOGLE_NEWS_URL.format(q=quote_plus(q))


def fetch_stock_news(symbol):
    """Google News + market feeds -> (items, status dict). 20 min cache."""
    sym = norm_symbol(symbol)
    hit = _stock_cache.get(sym)
    if hit and time.monotonic() - hit[0] < CACHE_TTL:
        return hit[1], hit[2]
    names, excludes, display = company_terms(sym)
    code, content, err = _get(google_news_url(sym, display), STOCK_TIMEOUT)
    g_items = parse_feed(content, "Google News") if content else []
    if not _market["at"]:
        prefetch()
    status = {"Google News": code if code else err, "market_ok": _market["ok"]}
    items = g_items + list(_market["items"])
    payload = {"items": items, "names": names, "excludes": excludes, "display": display}
    ok = (code == 200) or _market["ok"] > 0
    status["ok"] = ok
    if ok:   # fail hua to cache mat karo, agli baar dobara try
        _stock_cache[sym] = (time.monotonic(), payload, status)
    return payload, status


# =====================================================================
#                              ANALYSE
# =====================================================================
def _norm_title(t):
    t = (t or "").lower()
    t = re.sub(r"[^a-z0-9ऀ-ॿ ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _similar(a, b):
    if a == b:
        return True
    sa, sb = set(a.split()), set(b.split())
    if sa and sb and len(sa & sb) / len(sa | sb) >= 0.7:
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def dedupe(items, matcher=None):
    """Lagbhag ek jaisi headlines (alag sources) ko ek maano. Sabse pehli (purani)
    timing rakhte hain — khabar tab aayi thi. Company ka naam (L&T / Larsen & Toubro)
    aur Rs/₹ ko ek jaisa karke compare karte hain."""
    kept = []
    for it in sorted(items, key=lambda x: x.get("published") or dt.datetime.max.replace(tzinfo=UTC)):
        t = it["title"]
        if matcher:
            for _n, rx in matcher.names:
                t = rx.sub(" cozz ", t)
        t = re.sub(r"(₹|\bRs\.?|\bINR\b)\s*", " rs ", t, flags=re.I)
        nt = _norm_title(t)
        dup = next((k for k in kept if _similar(nt, k["_n"])), None)
        if dup:
            dup["dups"] += 1
            if it["source"] not in dup["sources"]:
                dup["sources"].append(it["source"])
            continue
        kept.append(dict(it, _n=nt, dups=0, sources=[it["source"]]))
    return kept


def _as_aware(now):
    now = now or dt.datetime.now(IST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    return now


def _short(src):
    s = (src or "").strip()
    rep = {"The Economic Times": "ET", "Economic Times": "ET", "Moneycontrol": "MC",
           "Moneycontrol.com": "MC", "Business Standard": "BS", "Livemint": "Mint",
           "Mint": "Mint", "The Hindu BusinessLine": "BL", "Financial Express": "FE",
           "CNBC TV18": "CNBC18", "CNBCTV18": "CNBC18", "NDTV Profit": "NDTVP"}
    for k, v in rep.items():
        if s.lower().startswith(k.lower()):
            return v
    return s[:12]


def analyse(symbol, side, now, payload, status_ok=True):
    """Items ko filter + score karo. Network nahi — fixtures se seedha test hota hai."""
    side = (side or "").upper()
    sgn = 1 if side == "BUY" else -1
    now = _as_aware(now).astimezone(UTC)
    matcher = Matcher(payload["names"], payload.get("excludes", []))

    picked, ignored_wrap = [], 0
    for it in payload["items"]:
        if not matcher.match(it["title"]):
            continue
        if it["published"] is not None:
            age_h = (now - it["published"]).total_seconds() / 3600
            if age_h < -1 or age_h > LOOKBACK_H:
                continue
            age_h = max(age_h, 0.0)
        else:
            age_h = UNKNOWN_AGE_H
        if is_market_wrap(it["title"]):
            ignored_wrap += 1
            continue
        picked.append(dict(it, age_h=age_h))

    items = dedupe(picked, matcher)
    total, support, strong_against, scored = 0.0, 0, [], []
    for it in items:
        sc, tags = classify(it["title"])
        w = 1.0 if it["age_h"] <= FULL_WEIGHT_H else 0.5
        it.update(score=sc, w=w, tags=tags)
        total += sc * w
        if sc * sgn >= 1:
            support += 1
        if sc * sgn <= -2 and it["age_h"] <= STRONG_WINDOW_H:
            strong_against.append(it)
        if sc:
            scored.append(it)

    total = round(total, 2)
    block = bool(strong_against) or (total * sgn <= -2)
    reasons = []
    if not status_ok:
        reasons.append("News fetch fail - faisla nahi (block nahi kiya)")
    elif block:
        why = "24h mein strong ulti khabar" if strong_against else f"kul score {total:+.1f} ulta"
        reasons.append(f"{side} BLOCK: {why}"[:90])
    scored.sort(key=lambda x: (-(x in strong_against), -abs(x["score"] * x["w"])))
    for it in scored[:5]:
        age = f"{it['age_h']:.0f}h pehle"
        src = _short(it["source"]) + (f"+{it['dups']}" if it["dups"] else "")
        line = f"[{it['score']:+d}] {src} {age}: {it['title']}"
        reasons.append(line[:90])
    if status_ok and not scored:
        reasons.append(f"48h mein koi material khabar nahi ({len(items)} headlines)"[:90])

    return {
        "symbol": norm_symbol(symbol), "side": side,
        "block": block if status_ok else False,
        "support": support if status_ok else 0,
        "score": total if status_ok else 0.0,
        "reasons": reasons,
        "status": "ok" if status_ok else "unknown",
        "n": len(items),
        "ignored_wrap": ignored_wrap,
    }


def check(symbol, side, now=None):
    """Bot ka main hook. Kabhi exception nahi; fail par status 'unknown', block False."""
    sym = norm_symbol(symbol)
    side = (side or "").upper()
    base = {"symbol": sym, "side": side, "block": False, "support": 0, "score": 0.0,
            "reasons": [], "status": "unknown", "n": 0}
    if side not in ("BUY", "SELL"):
        base["reasons"] = [f"side '{side}' samajh nahi aaya"]
        return base
    if sym in NON_EQUITY or not sym:
        base["reasons"] = ["Index/commodity - stock news check lagu nahi"]
        return base
    try:
        payload, status = fetch_stock_news(sym)
        return analyse(sym, side, now, payload, status_ok=status.get("ok", False))
    except Exception as ex:
        base["reasons"] = [f"News check error: {type(ex).__name__}"[:90]]
        return base


# =====================================================================
#                            DIAG + SELFTEST
# =====================================================================
def diag():
    print("== stock_news diag ==")
    rows = [("NSE equity list", NSE_EQUITY_URL)]
    rows += [("Google News (RELIANCE)", google_news_url("RELIANCE", "Reliance Industries"))]
    rows += list(MARKET_FEEDS.items())
    for name, url in rows:
        t0 = time.monotonic()
        code, content, err = _get(url, NSE_TIMEOUT if "nse" in url else MARKET_TIMEOUT)
        ms = (time.monotonic() - t0) * 1000
        if content and name.startswith("NSE"):
            n = len(_parse_equity_csv(content.decode("utf-8", "replace")))
        else:
            n = len(parse_feed(content, name)) if content else 0
        print(f"{name:28s} HTTP {code if code else err:<22} items {n:5d}  {ms:6.0f} ms")
    syms = load_symbols()
    src = "cache" if SYMBOLS_CSV.exists() else "none"
    print(f"symbols loaded: {len(syms)} ({src}: {SYMBOLS_CSV})")


_FIX_NOW = dt.datetime(2026, 12, 7, 11, 0, tzinfo=IST)


def _rss(items, channel="Fixture"):
    """Fixture RSS banao: items = [(title, hours_ago, source)]."""
    from email.utils import format_datetime
    body = []
    for title, ago, src in items:
        pub = format_datetime((_FIX_NOW - dt.timedelta(hours=ago)).astimezone(UTC))
        t = title.replace("&", "&amp;")
        s = f"<source url=\"https://x.example\">{src}</source>" if src else ""
        body.append(f"<item><title>{t}</title><link>https://x.example/{abs(hash(title))}"
                    f"</link><pubDate>{pub}</pubDate>{s}</item>")
    return (f"<?xml version=\"1.0\" encoding=\"UTF-8\"?><rss version=\"2.0\"><channel>"
            f"<title>{channel}</title>{''.join(body)}</channel></rss>").encode("utf-8")


def selftest():
    """Offline test: fixture RSS + headlines. Network ki zaroorat nahi."""
    global _symbols, _first_word_idx
    _symbols = {
        "LT": "Larsen & Toubro Limited", "ITC": "ITC Limited", "TCS": "Tata Consultancy "
        "Services Limited", "INFY": "Infosys Limited", "RELIANCE": "Reliance Industries "
        "Limited", "SUNPHARMA": "Sun Pharmaceutical Industries Limited", "XYZ": "XYZ "
        "Industries Limited", "HDFCBANK": "HDFC Bank Limited", "SBIN": "State Bank of India",
        "M&M": "Mahindra & Mahindra Limited", "TECHM": "Tech Mahindra Limited",
        "RPOWER": "Reliance Power Limited", "WIPRO": "Wipro Limited",
        "KITCHEN": "Kitchen Appliances India Limited", "AUROPHARMA": "Aurobindo Pharma Limited",
    }
    _first_word_idx = None
    fails = []

    def ok(cond, msg):
        print(("PASS " if cond else "FAIL ") + msg)
        if not cond:
            fails.append(msg)

    # 1. classification table
    cases = [
        ("Larsen & Toubro bags ₹5,000 crore order from NHAI", 2),
        ("SEBI issues show-cause notice to XYZ Industries", -2),
        ("Sun Pharma gets USFDA approval for generic drug", 2),
        ("Infosys Q2 results: net profit jumps 18%, beats Street estimates", 2),
        ("TCS Q3 profit falls 5%, misses estimates", -2),
        ("Jefferies cuts target price on ITC", -2),
        ("Jefferies raises target price on ITC to Rs 550", 2),
        ("ITC revenue falls short of analyst expectations", -2),
        ("XYZ denies reports of SEBI probe, calls them baseless", 0),
        ("Promoter sells 2% stake in XYZ via block deal", -2),
        ("SBI Mutual Fund buys 1.2% stake in XYZ via bulk deal", 2),
        ("XYZ CEO resigns with immediate effect", -2),
        ("Fire breaks out at XYZ's Gujarat plant", -2),
        ("Aurobindo Pharma unit gets USFDA warning letter", -2),
        ("XYZ promoters release entire pledge on shares", 1),
        ("XYZ Q2 loss narrows to Rs 40 crore", 1),
        ("XYZ announces share buyback at Rs 1,200 apiece", 2),
        ("XYZ hits record high on heavy volumes", 2),
        ("Income tax department raids XYZ offices", -2),
        ("XYZ admitted to insolvency by NCLT", -2),
        ("Moody's downgrades XYZ outlook", -2),
        ("XYZ shares jump 4% on strong demand", 1),
        ("XYZ shares slip 2% in weak market", -1),
        ("XYZ ke share mein tezi, bada order mila", 2),
        ("No fraud found at XYZ, says auditor", 0),
    ]
    for title, exp in cases:
        sc, tags = classify(title)
        ok(sc == exp, f"classify {sc:+d} (exp {exp:+d}): {title}  {tags}")

    # 2. wrap detection
    for t, exp in [
        ("Sensex, Nifty: stocks to watch today ITC, TCS, Infosys", True),
        ("Stocks to watch: Larsen & Toubro, Wipro, HDFC Bank", True),
        ("Top gainers and losers today: ITC, Reliance", True),
        ("ITC, TCS and Infosys drag Nifty lower", True),
        ("Larsen & Toubro bags ₹5,000 crore order", False),
        ("ITC shares rise as Nifty gains", False),
    ]:
        ok(is_market_wrap(t) == exp, f"wrap={exp}: {t}")

    # 3. whole-word naam match (ITC vs kitchen, Reliance vs Reliance Power, SBI vs SBI Life)
    def m(sym, title):
        n, e, _ = company_terms(sym)
        return Matcher(n, e).match(title)
    ok(m("ITC", "ITC shares hit record high") is not None, "ITC matches 'ITC shares'")
    ok(m("ITC", "Kitchen appliance maker raises funds") is None, "ITC no match in 'Kitchen'")
    ok(m("ITC", "Itchy scalp remedies") is None, "ITC no match 'Itchy'")
    ok(m("ITC", "itc hotels demerger") is None, "ITC lowercase 'itc' no match")
    ok(m("RELIANCE", "Reliance Power shares surge 10%") is None, "RELIANCE != Reliance Power")
    ok(m("RELIANCE", "RIL bags green hydrogen deal") is not None, "RELIANCE matches RIL")
    ok(m("SBIN", "SBI Life Q2 profit jumps") is None, "SBIN != SBI Life")
    ok(m("SBIN", "SBI raises Rs 10,000 crore via bonds") is not None, "SBIN matches SBI")
    ok(m("M&M", "Tech Mahindra wins deal") is None, "M&M != Tech Mahindra")
    ok(m("M&M", "M&M sales up 20% in November") is not None, "M&M matches 'M&M'")
    ok(m("LT", "L&T Finance profit rises") is None, "LT != L&T Finance")
    ok(m("LT", "Larsen and Toubro wins order") is not None, "LT matches 'Larsen and Toubro'")
    ok(m("TCS", "NSE:TCS update") is not None, "TCS matches NSE:TCS")

    # 4. end-to-end: fixture RSS -> parse -> analyse
    g = _rss([
        ("Larsen & Toubro bags ₹5,000 crore order from NHAI - Moneycontrol", 2, "Moneycontrol"),
        ("L&T bags Rs 5,000 crore order from NHAI - The Economic Times", 3, "The Economic Times"),
        ("Sensex, Nifty: stocks to watch today L&T, ITC, TCS, Infosys - Mint", 1, "Mint"),
        ("L&T shares climb 2% after order win - Business Standard", 30, "Business Standard"),
        ("L&T old news from last week - BS", 100, "BS"),
    ])
    items = parse_feed(g, "Google News")
    ok(len(items) == 5 and items[0]["title"].endswith("NHAI") and
       items[0]["source"] == "Moneycontrol", "Google News parse + ' - Source' strip")
    names, ex, disp = company_terms("LT")
    r = analyse("LT", "BUY", _FIX_NOW, {"items": items, "names": names, "excludes": ex})
    print("   ", json.dumps(r, ensure_ascii=False))
    ok(not r["block"] and r["support"] >= 2 and r["n"] == 2 and r["ignored_wrap"] == 1,
       "L&T order -> BUY support, dedupe, wrap ignore, 48h cutoff")
    r = analyse("LT", "SELL", _FIX_NOW, {"items": items, "names": names, "excludes": ex})
    ok(r["block"], "L&T order -> SELL block")

    g2 = _rss([("SEBI issues show-cause notice to XYZ Industries", 5, "ET"),
               ("XYZ Industries shares rise 1%", 1, "MC")])
    names, ex, _ = company_terms("XYZ")
    r = analyse("XYZ", "BUY", _FIX_NOW, {"items": parse_feed(g2, "ET"), "names": names,
                                        "excludes": ex})
    print("   ", json.dumps(r, ensure_ascii=False))
    ok(r["block"] and r["status"] == "ok", "SEBI show-cause -> BUY block")
    r = analyse("XYZ", "SELL", _FIX_NOW, {"items": parse_feed(g2, "ET"), "names": names,
                                         "excludes": ex})
    ok(not r["block"] and r["support"] == 1, "SEBI show-cause -> SELL support")

    # strong negative 30h purani: seedha block nahi, weighted -1 > -2 -> pass
    g3 = _rss([("SEBI issues show-cause notice to XYZ Industries", 30, "ET")])
    r = analyse("XYZ", "BUY", _FIX_NOW, {"items": parse_feed(g3, "ET"), "names": names,
                                        "excludes": ex})
    ok(not r["block"] and r["score"] == -1.0, "30h purani strong neg -> half weight, no block")
    # do halki negative 12h ke andar -> -2 weighted -> block
    g4 = _rss([("XYZ Industries shares slump 3% on weak demand", 2, "ET"),
               ("Broker initiates coverage with sell on XYZ Industries", 4, "MC")])
    r = analyse("XYZ", "BUY", _FIX_NOW, {"items": parse_feed(g4, "ET"), "names": names,
                                        "excludes": ex})
    ok(r["block"] and r["score"] == -2.0, "do -1 (12h ke andar) -> score -2 -> BUY block")

    # 5. fail soft
    r = analyse("XYZ", "BUY", _FIX_NOW, {"items": [], "names": names}, status_ok=False)
    ok(r["status"] == "unknown" and not r["block"], "fetch fail -> unknown, no block")
    ok(check("NIFTY", "BUY")["status"] == "unknown", "index -> unknown, no block")
    ok(all(len(x) <= 90 for x in r["reasons"]), "reasons <= 90 chars")

    print(f"\n{len(fails)} fail")
    return 1 if fails else 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "--diag":
        diag()
        return 0
    if argv[0] == "--selftest":
        return selftest()
    sym = argv[0]
    side = argv[1] if len(argv) > 1 else "BUY"
    now = dt.datetime.now(IST)
    t0 = time.monotonic()
    prefetch(now)
    t1 = time.monotonic()
    res = check(sym, side, now)
    t2 = time.monotonic()
    print(json.dumps(res, ensure_ascii=False, indent=1))
    print(f"[time] prefetch {t1 - t0:.1f}s, check {t2 - t1:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
