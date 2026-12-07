"""
stock_events.py - har stock call se PEHLE corporate DEALS, ANNOUNCEMENTS aur EVENTS check.

Kya dekhta hai:
  1. Bulk + block deals, pichhle 5 trading session (NSE pehle, fail ho to NSE archives CSV,
     phir BSE). Symbol ke liye har client ka BUY vs SELL net karta hai; institution
     (MF / insurance / LIC / pension / FPI-type fund) ka net alag nikalta hai.
  2. Corporate announcements, pichhle 3 din (NSE pehle, phir BSE). Har announcement
     keyword table se positive / negative / event / neutral - matched keyword log mein.
  3. Event calendar: results / board meeting aaj ya agle trading session tak = event risk.

Public:
  check(symbol, side, now, avg_value=None) -> dict(block, support, reasons, status, detail)
  prefetch(now)   - scan shuru hone par ek baar, daily cache garam karta hai
  STRICT          - True ho to events "unknown" => block (env EVENTS_STRICT=1 se bhi)

CLI:
  python stock_events.py RELIANCE BUY
  python stock_events.py --diag          (har endpoint ek baar, source + HTTP status)

Sirf free public endpoints, koi API key nahi. Har fetch fail-soft: error par "unknown",
kabhi crash nahi. Network sirf requests se (requirements.txt mein pehle se hai).
"""
import csv
import datetime as dt
import io
import json
import os
import re
import sys
import time

try:
    import requests
except Exception:  # requests na ho to bhi module import ho jaye (sab "unknown")
    requests = None

HERE = os.path.dirname(os.path.abspath(__file__))
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

# ---------------- Settings ----------------
STRICT = os.getenv("EVENTS_STRICT", "0").strip().lower() in ("1", "true", "yes")
TIMEOUT = 8                 # har HTTP request ka timeout (sec)
ANN_TTL = 30 * 60           # announcements / events per-stock cache (sec)
FAIL_TTL = 10 * 60          # fail hue source ko itni der dobara nahi chhedna (sec)
DEAL_SESSIONS = 5           # pichhle kitne trading session ke deals
ANN_DAYS = 3                # pichhle kitne calendar din ke announcements
MIN_INST_NET_CR = 1.0       # institution ka net isse chhota (₹ cr) ho to ignore (noise)
LARGE_DEAL_RATIO = 0.25     # net deal value >= avg daily traded value ka 25% => "bada" deal
BLOCK_COOLDOWN = 15 * 60    # NSE 401/403 baar-baar de to itni der NSE skip (sec)
BLOCK_LIMIT = 3             # itne 401/403 ke baad cooldown

LOG = print                 # bot apna logger laga sakta hai: stock_events.LOG = log

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
NSE_HOME = "https://www.nseindia.com"
NSE_HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}
BSE_HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.bseindia.com/",
    "Origin": "https://www.bseindia.com",
}
BSE_API = "https://api.bseindia.com/BseIndiaAPI/api"

# Kuch bade stocks ke BSE code (seed). Baaki BSE ki ListofScripData / PeerSmartSearch se.
BSE_SEED = {
    "RELIANCE": "500325", "TCS": "532540", "HDFCBANK": "500180", "INFY": "500209",
    "SBIN": "500112", "ICICIBANK": "532174",
}

# ======================================================================
#  Keyword tables (transparent: har match ka keyword reason/log mein jata hai)
# ======================================================================
# Institution kaun hai - 3 parat, upar wali jeet-ti hai:
#   1) INST_STRONG  : pakka institution (MF, insurance, LIC, pension, sovereign...)
#   2) NOT_INST     : broker prop / HFT / market-maker / arbitrage desk -> institution NAHI
#   3) INST_WEAK    : FPI-type naam ("FUND", "FPI", "ODI", "PTE LTD" fund...) -> institution
# "CAPITAL" ya "SECURITIES" akele kabhi institution nahi maane jaate.
INST_STRONG = [
    r"MUTUAL\s*FUND", r"\bMF\b", r"ASSET\s+MANAGEMENT", r"\bAMC\b", r"\bTRUSTEE",
    r"INSURANCE", r"\bLIC\b", r"LIFE\s+INSURANCE\s+CORPORATION", r"ASSURANCE",
    r"PENSION", r"PROVIDENT\s+FUND", r"\bEPFO?\b", r"SOVEREIGN", r"MONETARY\s+AUTHORITY",
    r"GOVERNMENT\s+OF\s+SINGAPORE", r"GOVERNMENT\s+PENSION", r"NORGES\s+BANK",
    r"ABU\s+DHABI\s+INVESTMENT", r"\bADIA\b", r"QATAR\s+INVESTMENT", r"KUWAIT\s+INVESTMENT",
    r"VANGUARD", r"BLACKROCK", r"FIDELITY", r"NOMURA\s+.*FUND", r"SMALLCAP\s+WORLD",
    r"\bUCITS\b", r"\bSICAV\b",
]
NOT_INST = [
    r"GRAVITON", r"JUNOMONETA", r"\bQE\s+SECURITIES", r"\bHRTI\b", r"NK\s+SECURITIES",
    r"IRAGE", r"TOWER\s+RESEARCH", r"JANE\s+STREET", r"ALPHAGREP", r"MICROCURVES",
    r"XTX\s+MARKETS", r"CITADEL\s+SECURITIES", r"MANSI\s+SHARE", r"SILVERLEAF",
    r"PACE\s+STOCK", r"\bBROKING\b", r"STOCK\s*BROKERS?", r"SHARE\s*BROKERS?",
    r"\bFINSOL\b", r"\bPROP\b", r"PROPRIETARY", r"ARBITRAGE", r"\bHUF\b",
]
INST_WEAK = [
    r"\bFUNDS?\b", r"\bFPI\b", r"\bFII\b", r"\bODI\b", r"INVESTMENT\s+TRUST",
    r"PENSIOEN", r"\bETF\b", r"INVESTMENT\s+FUND", r"EQUITY\s+FUND", r"MASTER\s+FUND",
]

# Announcement rules: (label, naam, regex, unless_regex)
#   label: neg / pos / event / neutral. Ek announcement par kai rule match ho sakte hain;
#   final label ki priority: neg > pos > event > neutral.
_KMP = r"(auditor|statutory\s+auditor|cfo|chief\s+financial|ceo|chief\s+executive|managing\s+director|\bmd\b|whole[-\s]?time\s+director|kmp|key\s+managerial|company\s+secretary|compliance\s+officer)"
_AGENCY = r"(sebi|enforcement\s+directorate|\bed\b|\bcbi\b|income[-\s]?tax|\bit\s+department|\bgst\b|dggi|dri\b|serious\s+fraud)"
ANN_RULES = [
    # ---------- NEGATIVE ----------
    ("neg", "KMP/auditor resignation", _KMP + r".{0,80}resign|resign\w*.{0,80}" + _KMP, None),
    ("neg", "SEBI/ED/CBI/IT action",
     _AGENCY + r".{0,80}(search|raid|survey|seiz|summon|investigat|probe)|(search|raid|survey|seizure)\s+(and\s+seizure\s+)?(operation|action|by|conducted).{0,80}" + _AGENCY, None),
    ("neg", "show-cause", r"show[-\s]?cause|\bscn\b", None),
    ("neg", "penalty", r"\bpenalt(y|ies)\b|fine\s+(of|imposed)|adjudication\s+order", r"no\s+penalty|penalty\s+(set\s+aside|waived|quashed)"),
    ("neg", "fraud", r"\bfraud", None),
    ("neg", "default/delay in payment", r"\bdefault|delay\s+in\s+(payment|servicing|repayment)|non[-\s]?payment\s+of\s+(interest|principal)", r"no\s+default|\bnil\b|not\s+applicable"),
    ("neg", "insolvency/NCLT", r"insolvency|\bcirp\b|\bibc\b|resolution\s+professional|\bnclt\b|liquidat",
     r"scheme\s+of\s+(amalgamation|arrangement)|amalgamation|merger|demerger"),
    ("neg", "plant shutdown/fire/strike", r"shut\s*down|shutdown|\bfire\b|\bblaze\b|explosion|\bstrike\b|lock[-\s]?out|suspension\s+of\s+(operations|production)", None),
    ("neg", "USFDA warning/import alert/OAI", r"warning\s+letter|import\s+alert|\boai\b|official\s+action\s+indicated", None),
    ("neg", "USFDA 483 observations", r"(form\s*)?483.{0,40}observation|observations?.{0,40}483",
     r"\b(nil|zero|no)\s+(form\s*)?(483|observation)|without\s+any\s+observation"),
    ("neg", "rating downgrade", r"downgrad|rating\s+(watch\s+with\s+negative|outlook\s+(revised\s+)?to\s+negative)", None),
    ("neg", "pledge increase/invocation", r"creation\s+of\s+pledge|pledge\s+(created|creation)|invocation\s+of\s+pledge|pledge\s+invok|increase\s+in\s+pledge|encumbrance\s+created", None),
    ("neg", "promoter stake sale/OFS", r"offer\s+for\s+sale|\bofs\b|promoter.{0,60}(sale|sell|sold|dispos|offload)|(sale|sell|sold|dispos|offload).{0,60}by\s+promoter", None),
    # ---------- POSITIVE ----------
    ("pos", "order win/contract/LoI/award",
     r"order\s+win|bags?\s+.{0,40}order|receiv\w*\s+.{0,40}order|order\s+(received|inflow|worth|of\s+rs)|"
     r"letter\s+of\s+(award|intent|acceptance)|\bloa\b|\bloi\b|work\s+order|purchase\s+order|"
     r"(award|win|secur|bag)\w*\s+.{0,40}contract|contract\s+(award|win|worth)|\bl1\s+bidder|lowest\s+bidder",
     r"cancel\w*\s+.{0,30}order|order\s+cancel"),
    ("pos", "acquisition", r"\bacqui(re|res|red|sition)\b", r"acquisition\s+of\s+shares\s+by\s+(non[-\s]?promoter|public)"),
    ("pos", "promoter stake purchase/increase", r"promoter.{0,60}(acqui|purchas|bought|increase|creeping)|creeping\s+acquisition|preferential\s+.{0,40}promoter", None),
    ("pos", "buyback", r"buy[-\s]?back", None),
    ("pos", "bonus", r"\bbonus\s+(issue|shares?|equity)", None),
    ("pos", "dividend", r"\bdividend", r"no\s+dividend|not\s+recommend\w*\s+.{0,20}dividend"),
    ("pos", "capacity expansion", r"capacity\s+(expansion|addition|enhancement)|expan\w*\s+.{0,40}capacity|commission\w*\s+.{0,40}(plant|unit|line|capacity)|new\s+(plant|facility)", None),
    ("pos", "approval/USFDA approval", r"usfda\s+approval|approval\s+from\s+(the\s+)?us\s?fda|final\s+approval|anda\s+approval|tentative\s+approval|\beir\b|establishment\s+inspection\s+report|\b(nil|zero|no)\s+(form\s*)?(483|observation)|\bnai\b", None),
    ("pos", "strategic investor fund raise", r"strategic\s+(investor|investment|partner)|preferential\s+(issue|allotment).{0,60}(strategic|investor)", None),
    ("pos", "rating upgrade", r"upgrad\w*.{0,40}rating|rating.{0,40}upgrad|outlook\s+(revised\s+)?to\s+positive", None),
    ("pos", "pledge release", r"release\s+of\s+pledge|pledge\s+released|revocation\s+of\s+pledge|release\s+of\s+encumbrance", None),
    # ---------- EVENT ----------
    ("event", "financial results", r"financial\s+results|quarterly\s+results|(un)?audited\s+.{0,20}results|\bresults\b", None),
    ("event", "board meeting", r"board\s+meeting|outcome\s+of\s+board", None),
    ("event", "AGM/EGM", r"\bagm\b|\begm\b|annual\s+general\s+meeting|extra[-\s]?ordinary\s+general\s+meeting|postal\s+ballot", None),
    ("event", "record date", r"record\s+date|book\s+closure", None),
]
_ANN_RX = [(lab, name, re.compile(rx, re.I), re.compile(un, re.I) if un else None)
           for lab, name, rx, un in ANN_RULES]
_PRIO = {"neg": 3, "pos": 2, "event": 1, "neutral": 0}
_RESULTS_RX = re.compile(r"result|financial|quarterly|audited", re.I)

# ======================================================================
#  Chhote helpers
# ======================================================================
def _log(msg):
    try:
        LOG(f"[events] {msg}")
    except Exception:
        pass


def _norm(k):
    return re.sub(r"[^a-z0-9]", "", str(k).lower())


def _pick(row, *names):
    """row (dict) mein se pehli available key ki value (key naam normalize karke)."""
    if not isinstance(row, dict):
        return None
    nk = {_norm(k): v for k, v in row.items()}
    for n in names:
        v = nk.get(_norm(n))
        if v not in (None, "", "-"):
            return v
    return None


def _num(v):
    try:
        return float(str(v).replace(",", "").replace("₹", "").strip())
    except (TypeError, ValueError):
        return None


_DATE_FMTS = ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d %b %Y", "%d-%B-%Y",
              "%d %B %Y", "%Y%m%d", "%b %d, %Y")
_DT_FMTS = ("%d-%b-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%dT%H:%M:%S.%f", "%d-%m-%Y %H:%M:%S", "%Y%m%d%H%M%S", "%d-%b-%Y %H:%M")


def _parse_dt(v):
    """String -> naive datetime (IST maana jata hai). Na bane to None."""
    if v is None:
        return None
    if isinstance(v, dt.datetime):
        return v.replace(tzinfo=None)
    if isinstance(v, dt.date):
        return dt.datetime(v.year, v.month, v.day)
    s = str(v).strip()
    if not s:
        return None
    s2 = re.sub(r"(\.\d{1,6})\d*$", r"\1", s)  # BSE ke "...18:30:12.4733" type
    for f in _DT_FMTS:
        try:
            return dt.datetime.strptime(s2, f)
        except ValueError:
            pass
    head = re.split(r"[ T]", s2)[0]
    for cand in (s2, head):
        for f in _DATE_FMTS:
            try:
                return dt.datetime.strptime(cand, f)
            except ValueError:
                pass
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        return dt.datetime.strptime(m.group(1), "%Y-%m-%d")
    m = re.match(r"(\d{1,2}-[A-Za-z]{3}-\d{4})", s)
    if m:
        return dt.datetime.strptime(m.group(1), "%d-%b-%Y")
    return None


def _ist(now):
    if now is None:
        return dt.datetime.now(IST)
    if now.tzinfo is None:
        return now.replace(tzinfo=IST)
    return now.astimezone(IST)


def load_holidays():
    """holidays.txt (calls.py wala hi format). calls.py import nahi karte - wo bhaari hai."""
    out = set()
    path = os.path.join(HERE, "holidays.txt")
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                v = line.split("#")[0].strip()
                if v:
                    try:
                        out.add(dt.date.fromisoformat(v))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def _is_trading(d, hol):
    return d.weekday() < 5 and d not in hol


def next_trading_day(d, hol=None):
    hol = load_holidays() if hol is None else hol
    d = d + dt.timedelta(days=1)
    while not _is_trading(d, hol):
        d += dt.timedelta(days=1)
    return d


def last_sessions(d, n, hol=None):
    """d (shaamil, agar trading din ho) se peechhe n trading din, purane se naye."""
    hol = load_holidays() if hol is None else hol
    out = []
    while len(out) < n:
        if _is_trading(d, hol):
            out.append(d)
        d -= dt.timedelta(days=1)
    return out[::-1]


def _cr(v):
    return v / 1e7


def _fmt_cr(v):
    a = abs(_cr(v))
    return f"₹{a:,.0f} cr" if a >= 10 else f"₹{a:,.1f} cr"


def _short_client(name, n=30):
    s = re.sub(r"\s+", " ", str(name or "").strip())
    s = re.sub(r"(?i)mutual\s*fund", "MF", s)
    s = re.sub(r"(?i)\b(private|pvt\.?)\s+(limited|ltd\.?)\b", "", s)
    s = re.sub(r"(?i)\b(limited|ltd\.?)\b", "", s).strip(" ,.-")
    return s if len(s) <= n else s[: n - 1] + "…"


def _ddmon(d):
    return d.strftime("%d-%b") if d else "?"


# ======================================================================
#  HTTP layer (fail-soft) + diag log
# ======================================================================
DIAG = []           # (source, url, status, note) - har request ka record
_state = {"nse": None, "nse_warm": 0.0, "nse_fail": 0, "nse_cool_until": 0.0,
          "bse": None}


def _session(kind):
    if requests is None:
        return None
    s = _state.get(kind)
    if s is None:
        s = requests.Session()
        s.headers.update(NSE_HEADERS if kind == "nse" else BSE_HEADERS)
        _state[kind] = s
    return s


def _nse_warm(force=False, page="/"):
    """calls.py nse_option_ltp jaisa: pehle normal nseindia.com page (cookie), phir /api."""
    s = _session("nse")
    if s is None:
        return False
    if not force and time.time() - _state["nse_warm"] < 20 * 60:
        return True
    try:
        h = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
        r = s.get(NSE_HOME + page, headers=h, timeout=TIMEOUT)
        DIAG.append(("NSE warmup", NSE_HOME + page, r.status_code, f"cookies={len(s.cookies)}"))
        _state["nse_warm"] = time.time()
        return r.status_code == 200
    except Exception as e:
        DIAG.append(("NSE warmup", NSE_HOME + page, "ERR", type(e).__name__))
        _log(f"NSE warmup fail: {type(e).__name__}: {e}")
        return False


def _http(source, kind, url, params=None, referer=None, want="json", warm_page="/"):
    """GET karke (status, parsed) lautata hai. Kabhi raise nahi karta.
    want: json / text. parsed None = fail. status: int ya 'ERR'/'SKIP'."""
    s = _session(kind)
    if s is None:
        DIAG.append((source, url, "SKIP", "requests missing"))
        return "SKIP", None
    if kind == "nse":
        if time.time() < _state["nse_cool_until"] and not _state.get("diag"):
            DIAG.append((source, url, "SKIP", "NSE cooldown (pehle 403/401/error)"))
            return "SKIP", None
        _nse_warm(page=warm_page)
    headers = {}
    if referer:
        headers["Referer"] = referer
    tries = 2 if kind == "nse" else 1
    status = "ERR"
    for attempt in range(tries):
        try:
            r = s.get(url, params=params, headers=headers, timeout=TIMEOUT)
            status = r.status_code
            if status in (401, 403) and kind == "nse":
                _state["nse_fail"] += 1
                if attempt == 0:
                    _nse_warm(force=True, page=warm_page)   # cookie dobara, ek baar aur
                    continue
                if _state["nse_fail"] >= BLOCK_LIMIT:
                    _state["nse_cool_until"] = time.time() + BLOCK_COOLDOWN
                    _log(f"NSE {status} baar-baar - {BLOCK_COOLDOWN // 60} min NSE skip")
            if status != 200:
                DIAG.append((source, r.url, status, "non-200"))
                _log(f"{source}: HTTP {status}")
                return status, None
            if kind == "nse":
                _state["nse_fail"] = 0
            if want == "text":
                DIAG.append((source, r.url, status, f"{len(r.text)} chars"))
                return status, r.text
            try:
                j = r.json()
            except ValueError:
                txt = (r.text or "")[:80].replace("\n", " ")
                DIAG.append((source, r.url, status, f"not JSON: {txt!r}"))
                _log(f"{source}: HTTP 200 par JSON nahi (block page?)")
                return status, None
            DIAG.append((source, r.url, status, "json"))
            return status, j
        except Exception as e:
            status = "ERR"
            if kind == "nse":
                _state["nse_fail"] += 1
                if _state["nse_fail"] >= BLOCK_LIMIT:
                    _state["nse_cool_until"] = time.time() + BLOCK_COOLDOWN
            DIAG.append((source, url, "ERR", f"{type(e).__name__}"))
            _log(f"{source}: {type(e).__name__}: {str(e)[:120]}")
            return status, None
    return status, None


def _rows(j, *keys):
    """JSON se list of dicts nikalo (data / Table / BULK_DEALS_DATA ... jo bhi ho)."""
    if isinstance(j, list):
        return [x for x in j if isinstance(x, dict)]
    if isinstance(j, dict):
        for k in keys + ("data", "Data", "Table", "rows", "records"):
            v = j.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return None


# ======================================================================
#  Cache (sirf is run ke liye, memory mein)
# ======================================================================
_cache = {}


def _cget(key, ttl):
    v = _cache.get(key)
    if v and time.time() - v[0] < ttl:
        return v[1]
    return None


def _cput(key, val):
    _cache[key] = (time.time(), val)
    return val


def clear_cache():
    _cache.clear()
    DIAG.clear()
    _state.update({"nse_warm": 0.0, "nse_fail": 0, "nse_cool_until": 0.0})


# ======================================================================
#  1. Bulk / block deals
# ======================================================================
def _deal_from_row(row, kind, source):
    d = _parse_dt(_pick(row, "BD_DT_DATE", "date", "dealDate", "Deal Date", "mktDate", "TRADE_DATE"))
    sym = _pick(row, "BD_SYMBOL", "symbol", "Symbol", "scrip_id", "Security Name", "SCRIP_NAME", "securityname")
    client = _pick(row, "BD_CLIENT_NAME", "clientName", "Client Name", "client", "CLIENT_NAME")
    bs = str(_pick(row, "BD_BUY_SELL", "buySell", "Buy/Sell", "Deal Type", "dealtype", "BUY_SELL", "transactiontype") or "").strip().upper()
    qty = _num(_pick(row, "BD_QTY_TRD", "qty", "Quantity Traded", "Quantity", "QTY", "quantitytraded"))
    px = _num(_pick(row, "BD_TP_WATP", "watp", "Trade Price / Wght. Avg. Price", "Price", "tradeprice", "avgprice", "TRADE_PRICE"))
    code = _pick(row, "Security Code", "scripcode", "SCRIP_CODE", "securitycode")
    if not (sym or code) or not client or not bs or not qty:
        return None
    side = "BUY" if bs.startswith(("B", "P")) else "SELL" if bs.startswith("S") else None
    if side is None:
        return None
    return {"date": d.date() if d else None, "symbol": str(sym or "").strip().upper(),
            "code": str(code or "").strip(), "client": str(client).strip(), "side": side,
            "qty": qty, "price": px or 0.0, "kind": kind, "source": source}


def _parse_deals(rows, kind, source):
    out = []
    for r in rows or []:
        x = _deal_from_row(r, kind, source)
        if x:
            out.append(x)
    return out


def _parse_csv_deals(text, kind, source):
    try:
        rd = csv.DictReader(io.StringIO(text.lstrip("﻿")))
        return _parse_deals(list(rd), kind, source)
    except Exception as e:
        _log(f"{source}: CSV parse fail {type(e).__name__}")
        return None


def _parse_bse_deal_html(html, kind, source):
    """BSE bulk/block deals ASPX page ki HTML table (best-effort, unverified layout).
    Columns: Deal Date | Security Code | Security Name | Client Name | Deal Type | Quantity | Price"""
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html or "", re.S | re.I):
        tds = [re.sub(r"<[^>]+>|&nbsp;", " ", c).strip()
               for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
        if len(tds) < 7 or not _parse_dt(tds[0]):
            continue
        row = {"date": tds[0], "Security Code": tds[1], "Security Name": tds[2],
               "Client Name": tds[3], "Deal Type": tds[4], "Quantity": tds[5], "Price": tds[6]}
        x = _deal_from_row(row, kind, source)
        if x:
            out.append(x)
    return out


def _fetch_deals_nse(d_from, d_to):
    """NSE historical (dono naye/purane URL). Returns (bulk, block) - None = fail."""
    f, t = d_from.strftime("%d-%m-%Y"), d_to.strftime("%d-%m-%Y")
    ref = NSE_HOME + "/report-detail/display-bulk-and-block-deals"
    res = {}
    for kind in ("bulk", "block"):
        urls = [
            (f"NSE hist {kind}", f"{NSE_HOME}/api/historical/{kind}-deals", {"from": f, "to": t}),
            (f"NSE histOR {kind}", f"{NSE_HOME}/api/historicalOR/bulk-block-short-deals",
             {"optionType": f"{kind}_deals", "from": f, "to": t}),
        ]
        res[kind] = None
        for src, url, params in urls:
            st, j = _http(src, "nse", url, params, referer=ref, warm_page="/report-detail/display-bulk-and-block-deals")
            rows = _rows(j)
            if rows is not None:
                res[kind] = _parse_deals(rows, kind, "NSE")
                break
    return res["bulk"], res["block"]


def _fetch_deals_nse_snapshot():
    """NSE large-deal snapshot (sirf aaj/pichhla session). Fallback."""
    st, j = _http("NSE largedeal", "nse", f"{NSE_HOME}/api/snapshot-capital-market-largedeal",
                  referer=NSE_HOME + "/market-data/large-deals", warm_page="/market-data/large-deals")
    if not isinstance(j, dict):
        return None, None
    b = _rows(j, "BULK_DEALS_DATA")
    k = j.get("BLOCK_DEALS_DATA")
    bulk = _parse_deals(j.get("BULK_DEALS_DATA") or [], "bulk", "NSE") if b is not None else None
    block = _parse_deals(k, "block", "NSE") if isinstance(k, list) else None
    return bulk, block


def _fetch_deals_archives():
    """nsearchives.nseindia.com ke aaj ke bulk.csv / block.csv (cookie nahi chahiye)."""
    out = []
    for kind in ("bulk", "block"):
        url = f"https://nsearchives.nseindia.com/content/equities/{kind}.csv"
        st, txt = _http_plain(f"NSE archive {kind}.csv", url)
        out.append(_parse_csv_deals(txt, kind, "NSE-archive") if txt else None)
    return out[0], out[1]


def _http_plain(source, url, params=None, headers=None):
    """Bina cookie ke simple GET (text). NSE archives / BSE html ke liye."""
    if requests is None:
        return "SKIP", None
    h = {"User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9"}
    h.update(headers or {})
    try:
        r = requests.get(url, params=params, headers=h, timeout=TIMEOUT)
        if r.status_code != 200:
            DIAG.append((source, r.url, r.status_code, "non-200"))
            _log(f"{source}: HTTP {r.status_code}")
            return r.status_code, None
        DIAG.append((source, r.url, r.status_code, f"{len(r.text)} chars"))
        return r.status_code, r.text
    except Exception as e:
        DIAG.append((source, url, "ERR", type(e).__name__))
        _log(f"{source}: {type(e).__name__}: {str(e)[:120]}")
        return "ERR", None


def _fetch_deals_bse():
    """BSE bulk / block deals page (aaj ka). Layout unverified - --diag se pata chalega."""
    out = []
    for kind, page in (("bulk", "bulk_deals.aspx"), ("block", "block_deals.aspx")):
        url = f"https://www.bseindia.com/markets/equity/EQReports/{page}"
        st, html = _http_plain(f"BSE {kind} deals", url, headers={"Referer": "https://www.bseindia.com/"})
        out.append(_parse_bse_deal_html(html, kind, "BSE") if html else None)
    return out[0], out[1]


def get_deals(now):
    """Pichhle DEAL_SESSIONS session ke SAARE stocks ke deals - din mein ek hi baar fetch.
    Returns {"status": ok/unknown, "deals": [...], "src": "...", "missing": [...]}"""
    now = _ist(now)
    key = ("deals", now.date())
    hit = _cget(key, 6 * 3600)
    if hit is not None:
        return hit
    fail = _cget(("deals_fail", now.date()), FAIL_TTL)
    if fail is not None:
        return fail
    hol = load_holidays()
    sess = last_sessions(now.date(), DEAL_SESSIONS, hol)
    d_from, d_to = sess[0], now.date()

    bulk, block = _fetch_deals_nse(d_from, d_to)
    src = "NSE"
    if bulk is None or block is None:      # snapshot + archives se jo kami hai bharo
        sb, sk = _fetch_deals_nse_snapshot()
        bulk = bulk if bulk is not None else sb
        block = block if block is not None else sk
    if bulk is None or block is None:
        ab, ak = _fetch_deals_archives()
        bulk = bulk if bulk is not None else ab
        block = block if block is not None else ak
    if bulk is None or block is None:
        bb, bk = _fetch_deals_bse()
        bulk = bulk if bulk is not None else bb
        block = block if block is not None else bk
    missing = [k for k, v in (("bulk", bulk), ("block", block)) if v is None]
    deals, seen = [], set()
    for x in (bulk or []) + (block or []):
        if x["date"] and x["date"] < d_from:
            continue
        sig = (x["date"], x["symbol"], x["client"].upper(), x["side"], x["qty"], round(x["price"], 2))
        if sig in seen:
            continue
        seen.add(sig)
        deals.append(x)
    srcs = sorted({x["source"] for x in deals}) or [src]
    res = {"status": "ok" if not missing else "unknown", "deals": deals,
           "src": "+".join(srcs), "missing": missing, "from": d_from}
    if bulk is None and block is None:
        _log("deals: saare source fail -> unknown")
        return _cput(("deals_fail", now.date()), res)
    return _cput(key, res)


def classify_client(name):
    """(is_institution, matched_keyword). Order: STRONG > NOT_INST > WEAK."""
    n = str(name or "").upper()
    for rx in INST_STRONG:
        m = re.search(rx, n)
        if m:
            return True, m.group(0)
    for rx in NOT_INST:
        m = re.search(rx, n)
        if m:
            return False, "prop/broker:" + m.group(0)
    for rx in INST_WEAK:
        m = re.search(rx, n)
        if m:
            return True, m.group(0)
    return False, None


def deals_for(symbol, side, now, avg_value=None):
    """Symbol ke deals ka net, side ke against/support. Returns dict."""
    g = get_deals(now)
    sym = symbol.upper()
    code = _cget(("bse_code", sym), 24 * 3600) or BSE_SEED.get(sym)
    mine = [x for x in g["deals"] if x["symbol"] == sym or (code and x["code"] == code)]
    out = {"status": g["status"], "block": False, "support": 0, "reasons": [], "items": []}
    if g["missing"]:
        out["reasons"].append(f"deals: {'/'.join(g['missing'])} data nahi mila ({g['src']})")
    if not mine:
        return out
    by = {}
    for x in mine:
        c = by.setdefault(x["client"].upper(), {"name": x["client"], "qty": 0.0, "val": 0.0,
                                                "kinds": set(), "last": None, "src": x["source"]})
        sg = 1 if x["side"] == "BUY" else -1
        c["qty"] += sg * x["qty"]
        c["val"] += sg * x["qty"] * (x["price"] or 0)
        c["kinds"].add(x["kind"])
        if x["date"] and (c["last"] is None or x["date"] > c["last"]):
            c["last"] = x["date"]
    inst_net = 0.0
    inst_rows = []
    for c in by.values():
        is_inst, kw = classify_client(c["name"])
        c["inst"], c["kw"] = is_inst, kw
        out["items"].append({k: (sorted(v) if isinstance(v, set) else v) for k, v in c.items()})
        if is_inst:
            inst_net += c["val"]
            inst_rows.append(c)
    inst_rows.sort(key=lambda c: -abs(c["val"]))
    for c in inst_rows[:3]:
        if abs(_cr(c["val"])) < 0.01:
            continue
        kind = "/".join(sorted(c["kinds"]))
        out["reasons"].append(
            f"{c['src']} {kind} deal {_ddmon(c['last'])}: {_short_client(c['name'])} net "
            f"{'BUY' if c['val'] > 0 else 'SELL'} {_fmt_cr(c['val'])} [inst: {str(c['kw'])[:20]}]")
    if abs(_cr(inst_net)) < MIN_INST_NET_CR:
        if inst_rows:
            out["reasons"].append(f"institution net chhota ({_fmt_cr(inst_net)}) - ignore")
        return out
    large = ""
    if avg_value and avg_value > 0:
        ratio = abs(inst_net) / avg_value
        large = f" (avg daily value ka {ratio * 100:.0f}%{' - BADA deal' if ratio >= LARGE_DEAL_RATIO else ''})"
        out["large"] = ratio >= LARGE_DEAL_RATIO
    direction = "BUY" if inst_net > 0 else "SELL"
    line = f"institution net {direction} {_fmt_cr(inst_net)} pichhle {DEAL_SESSIONS} session{large}"
    if direction == side:
        out["support"] += 1
        out["reasons"].append("SUPPORT: " + line)
    else:
        out["block"] = True
        out["reasons"].append(f"BLOCK: {line} - {side} call ke ulta")
    return out


# ======================================================================
#  2. Announcements
# ======================================================================
def classify_announcement(text):
    """(label, [matched (label, rule, keyword)]) - keyword based, transparent."""
    t = re.sub(r"\s+", " ", str(text or ""))
    hits = []
    for lab, name, rx, un in _ANN_RX:
        m = rx.search(t)
        if not m:
            continue
        if un is not None and un.search(t):
            continue
        hits.append((lab, name, m.group(0).strip()[:40]))
    if not hits:
        return "neutral", []
    best = max(hits, key=lambda h: _PRIO[h[0]])[0]
    return best, hits


def _ann_from_nse(r):
    when = _parse_dt(_pick(r, "an_dt", "sort_date", "dt", "exchdisstime"))
    subj = _pick(r, "desc", "subject") or ""
    body = _pick(r, "attchmntText", "smIndustry_desc", "text") or ""
    return {"dt": when, "subject": str(subj), "text": str(body), "source": "NSE"}


def _ann_from_bse(r):
    when = _parse_dt(_pick(r, "NEWS_DT", "DT_TM", "News_submission_dt", "DissemDT"))
    subj = " / ".join(str(x) for x in (_pick(r, "CATEGORYNAME"), _pick(r, "SUBCATNAME")) if x)
    body = " ".join(str(x) for x in (_pick(r, "NEWSSUB"), _pick(r, "HEADLINE"), _pick(r, "MORE")) if x)
    return {"dt": when, "subject": subj, "text": body, "source": "BSE"}


def bse_code(symbol):
    """NSE symbol -> BSE scrip code. Seed -> ListofScripData (daily) -> PeerSmartSearch. Fail = None."""
    sym = symbol.upper()
    c = _cget(("bse_code", sym), 24 * 3600)
    if c:
        return c
    if sym in BSE_SEED:
        return _cput(("bse_code", sym), BSE_SEED[sym])
    m = _cget(("bse_map",), 24 * 3600)
    if m is None and _cget(("bse_map_fail",), FAIL_TTL) is None:
        st, j = _http("BSE ListofScripData", "bse", f"{BSE_API}/ListofScripData/w",
                      {"Group": "", "Scripcode": "", "industry": "", "segment": "Equity", "status": "Active"})
        rows = _rows(j, "Table")
        if rows:
            m = {}
            for r in rows:
                s = _pick(r, "scrip_id", "SCRIP_ID", "symbol")
                cd = _pick(r, "SCRIP_CD", "Scrip_Code", "scripcode")
                if s and cd:
                    m[str(s).strip().upper()] = str(cd).strip()
            _cput(("bse_map",), m)
        else:
            _cput(("bse_map_fail",), True)
    if m and sym in m:
        return _cput(("bse_code", sym), m[sym])
    st, txt = _http("BSE PeerSmartSearch", "bse", f"{BSE_API}/PeerSmartSearch/w",
                    {"Type": "SS", "text": sym}, want="text")
    if txt:
        txt = txt.replace("&nbsp;", " ")
        mm = re.search(rf"<\w+>{re.escape(sym)}</\w+>\s+\w+\s+(\d{{6}})", txt)
        if mm:
            return _cput(("bse_code", sym), mm.group(1))
    _log(f"BSE code nahi mila: {sym}")
    return None


def get_announcements(symbol, now):
    """Returns {"status", "items":[{dt,subject,text,source,label,hits}], "src"}."""
    now = _ist(now)
    sym = symbol.upper()
    key = ("ann", sym)
    hit = _cget(key, ANN_TTL)
    if hit is not None:
        return hit
    fail = _cget(("ann_fail", sym), FAIL_TTL)
    if fail is not None:
        return fail
    since = now.replace(tzinfo=None) - dt.timedelta(days=ANN_DAYS)
    items, src = None, None
    st, j = _http("NSE announcements", "nse", f"{NSE_HOME}/api/corporate-announcements",
                  {"index": "equities", "symbol": sym,
                   "from_date": since.strftime("%d-%m-%Y"), "to_date": now.strftime("%d-%m-%Y")},
                  referer=NSE_HOME + "/companies-listing/corporate-filings-announcements",
                  warm_page="/companies-listing/corporate-filings-announcements")
    rows = _rows(j)
    if rows is not None:
        items, src = [_ann_from_nse(r) for r in rows], "NSE"
    else:
        code = bse_code(sym)
        if code:
            st, j = _http("BSE announcements", "bse", f"{BSE_API}/AnnSubCategoryGetData/w",
                          {"pageno": 1, "strCat": -1, "strPrevDate": since.strftime("%Y%m%d"),
                           "strScrip": code, "strSearch": "P", "strToDate": now.strftime("%Y%m%d"),
                           "strType": "C", "subcategory": -1})
            rows = _rows(j, "Table")
            if rows is not None:
                items, src = [_ann_from_bse(r) for r in rows], "BSE"
    if items is None:
        return _cput(("ann_fail", sym), {"status": "unknown", "items": [], "src": None})
    out = []
    for a in items:
        if a["dt"] is not None and a["dt"] < since:
            continue
        lab, hits = classify_announcement(f"{a['subject']} | {a['text']}")
        a["label"], a["hits"] = lab, hits
        out.append(a)
    return _cput(key, {"status": "ok", "items": out, "src": src})


def ann_for(symbol, side, now):
    g = get_announcements(symbol, now)
    out = {"status": g["status"], "block": False, "support": 0, "reasons": [], "items": g["items"]}
    want_good = "pos" if side == "BUY" else "neg"
    want_bad = "neg" if side == "BUY" else "pos"
    for a in g["items"]:
        lab = a["label"]
        if lab in ("neutral",):
            continue
        kws = ", ".join(f"{h[1]}:'{h[2]}'" for h in a["hits"] if h[0] == lab)
        subj = re.sub(r"\s+", " ", (a["subject"] or a["text"]))[:60]
        base = f"{a['source']} ann {_ddmon(a['dt'])}: {lab.upper()} [{kws}] {subj}"
        if lab == want_bad:
            out["block"] = True
            out["reasons"].append(f"BLOCK: {base} - {side} ke ulta")
        elif lab == want_good:
            out["support"] += 1
            out["reasons"].append(f"SUPPORT: {base}")
        else:
            out["reasons"].append(f"info: {base}")
        _log(f"{symbol} {base}")
    return out


# ======================================================================
#  3. Event calendar (results / board meeting)
# ======================================================================
def _bse_results_calendar(now):
    """BSE Corpforthresults - saare stocks ke upcoming results, din mein ek fetch."""
    now = _ist(now)
    key = ("bse_res", now.date())
    hit = _cget(key, 6 * 3600)
    if hit is not None:
        return hit
    if _cget(("bse_res_fail", now.date()), FAIL_TTL):
        return None
    st, j = _http("BSE Corpforthresults", "bse", f"{BSE_API}/Corpforthresults/w",
                  {"fromdate": now.strftime("%Y%m%d"),
                   "todate": (now + dt.timedelta(days=7)).strftime("%Y%m%d")})
    rows = _rows(j, "Table")
    if rows is None:
        _cput(("bse_res_fail", now.date()), True)
        return None
    out = []
    for r in rows:
        d = _parse_dt(_pick(r, "meeting_date", "MeetingDate", "Result_Date", "date"))
        out.append({"date": d.date() if d else None,
                    "symbol": str(_pick(r, "short_name", "scrip_id", "symbol") or "").upper(),
                    "code": str(_pick(r, "scrip_Code", "scrip_code", "SCRIP_CD") or ""),
                    "purpose": "Financial Results", "desc": str(_pick(r, "Long_Name") or ""),
                    "source": "BSE"})
    return _cput(key, out)


def get_events(symbol, now):
    now = _ist(now)
    sym = symbol.upper()
    key = ("ev", sym)
    hit = _cget(key, ANN_TTL)
    if hit is not None:
        return hit
    fail = _cget(("ev_fail", sym), FAIL_TTL)
    if fail is not None:
        return fail
    items = None
    ref = NSE_HOME + "/companies-listing/corporate-filings-event-calendar"
    st, j = _http("NSE event-calendar", "nse", f"{NSE_HOME}/api/event-calendar",
                  {"index": "equities", "symbol": sym}, referer=ref,
                  warm_page="/companies-listing/corporate-filings-event-calendar")
    rows = _rows(j)
    if rows is not None:
        items = []
        for r in rows:
            d = _parse_dt(_pick(r, "date", "bm_date"))
            items.append({"date": d.date() if d else None, "symbol": str(_pick(r, "symbol") or sym).upper(),
                          "purpose": str(_pick(r, "purpose", "bm_purpose") or ""),
                          "desc": str(_pick(r, "bm_desc", "desc") or ""), "source": "NSE"})
    st2, j2 = _http("NSE board-meetings", "nse", f"{NSE_HOME}/api/corporate-board-meetings",
                    {"index": "equities", "symbol": sym},
                    referer=NSE_HOME + "/companies-listing/corporate-filings-board-meetings",
                    warm_page="/companies-listing/corporate-filings-board-meetings") \
        if items is None else (None, None)
    rows2 = _rows(j2)
    if rows2 is not None:
        items = []
        for r in rows2:
            d = _parse_dt(_pick(r, "bm_date", "date"))
            items.append({"date": d.date() if d else None, "symbol": str(_pick(r, "bm_symbol", "symbol") or sym).upper(),
                          "purpose": str(_pick(r, "bm_purpose", "purpose") or ""),
                          "desc": str(_pick(r, "bm_desc", "desc") or ""), "source": "NSE"})
    if items is None:
        cal = _bse_results_calendar(now)
        if cal is not None:
            code = _cget(("bse_code", sym), 24 * 3600) or BSE_SEED.get(sym)
            items = [e for e in cal if e["symbol"] == sym or (code and e["code"] == code)]
    if items is None:
        return _cput(("ev_fail", sym), {"status": "unknown", "items": []})
    items = [e for e in items if e["symbol"] in ("", sym) or e.get("source") == "BSE"]
    return _cput(key, {"status": "ok", "items": items})


def events_for(symbol, side, now):
    now = _ist(now)
    g = get_events(symbol, now)
    out = {"status": g["status"], "block": False, "support": 0, "reasons": [], "items": g["items"]}
    today = now.date()
    nxt = next_trading_day(today)
    for e in g["items"]:
        d = e["date"]
        if d is None or not (today <= d <= nxt):
            continue
        txt = f"{e['purpose']} {e['desc']}"
        when = "aaj" if d == today else "agle session tak"
        line = f"{e['source']} event {_ddmon(d)}: {e['purpose'][:50] or 'board meeting'} ({when})"
        if _RESULTS_RX.search(txt):
            out["block"] = True
            out["reasons"].append(f"BLOCK: {line} - results event risk")
        else:
            out["reasons"].append(f"info: {line}")
    if g["status"] != "ok":
        if STRICT:
            out["block"] = True
            out["reasons"].append("BLOCK: event calendar unknown aur STRICT=True")
        else:
            out["reasons"].append("events: source unknown (na block, na support)")
    return out


# ======================================================================
#  Public API
# ======================================================================
def prefetch(now=None):
    """Scan ke shuru mein ek baar: deals (sab stocks) + BSE results calendar. Kabhi raise nahi."""
    try:
        g = get_deals(now)
        _log(f"prefetch deals: {g['status']} {len(g['deals'])} rows src={g['src']}")
    except Exception as e:
        _log(f"prefetch deals error: {type(e).__name__}: {e}")
    try:
        cal = _bse_results_calendar(now)
        _log(f"prefetch BSE results calendar: {'ok ' + str(len(cal)) if cal is not None else 'unknown'}")
    except Exception as e:
        _log(f"prefetch BSE cal error: {type(e).__name__}: {e}")


def check(symbol, side, now=None, avg_value=None):
    """Call jaane se pehle. side = "BUY" / "SELL". avg_value = stock ka avg daily traded value (₹), optional.
    Returns {"block", "support", "reasons", "status": {deals, announcements, events}, "detail"}."""
    side = str(side or "").upper()
    side = "SELL" if side in ("SELL", "SHORT", "S") else "BUY"
    res = {"block": False, "support": 0, "reasons": [],
           "status": {"deals": "unknown", "announcements": "unknown", "events": "unknown"},
           "detail": {}}
    parts = (("events", events_for, (symbol, side, now)),
             ("announcements", ann_for, (symbol, side, now)),
             ("deals", deals_for, (symbol, side, now, avg_value)))
    for name, fn, args in parts:
        try:
            p = fn(*args)
        except Exception as e:   # fail-soft: kuch bhi toote, call ka faisla na roke
            _log(f"{name} check crash {type(e).__name__}: {e}")
            p = {"status": "unknown", "block": False, "support": 0,
                 "reasons": [f"{name}: error {type(e).__name__} (unknown)"]}
            if name == "events" and STRICT:
                p["block"] = True
                p["reasons"].append("BLOCK: event calendar unknown aur STRICT=True")
        res["status"][name] = p.get("status", "unknown")
        res["block"] = res["block"] or bool(p.get("block"))
        res["support"] += int(p.get("support") or 0)
        res["reasons"].extend(p.get("reasons") or [])
        res["detail"][name] = {k: v for k, v in p.items() if k in ("items", "large")}
    return res


# ======================================================================
#  CLI
# ======================================================================
def _jsonable(o):
    if isinstance(o, (dt.date, dt.datetime)):
        return o.isoformat()
    if isinstance(o, set):
        return sorted(o)
    return str(o)


def diag(symbol="RELIANCE"):
    """Har endpoint ek baar - GitHub IP se kya chalta hai, pata chale."""
    clear_cache()
    _state["diag"] = True          # diag mein cooldown nahi - har endpoint try ho
    now = _ist(None)
    sess = last_sessions(now.date(), DEAL_SESSIONS)
    f, t = sess[0].strftime("%d-%m-%Y"), now.strftime("%d-%m-%Y")
    code = BSE_SEED.get(symbol.upper(), "500325")
    tests = [
        ("NSE hist bulk", lambda: _rows(_http("NSE hist bulk", "nse", f"{NSE_HOME}/api/historical/bulk-deals", {"from": f, "to": t}, referer=NSE_HOME + "/report-detail/display-bulk-and-block-deals")[1])),
        ("NSE hist block", lambda: _rows(_http("NSE hist block", "nse", f"{NSE_HOME}/api/historical/block-deals", {"from": f, "to": t}, referer=NSE_HOME + "/report-detail/display-bulk-and-block-deals")[1])),
        ("NSE histOR bulk", lambda: _rows(_http("NSE histOR bulk", "nse", f"{NSE_HOME}/api/historicalOR/bulk-block-short-deals", {"optionType": "bulk_deals", "from": f, "to": t}, referer=NSE_HOME + "/report-detail/display-bulk-and-block-deals")[1])),
        ("NSE largedeal", lambda: _rows(_http("NSE largedeal", "nse", f"{NSE_HOME}/api/snapshot-capital-market-largedeal", referer=NSE_HOME + "/market-data/large-deals")[1], "BULK_DEALS_DATA")),
        ("NSE archive bulk.csv", lambda: (lambda x: _parse_csv_deals(x, "bulk", "a") if x else None)(_http_plain("NSE archive bulk.csv", "https://nsearchives.nseindia.com/content/equities/bulk.csv")[1])),
        ("NSE archive block.csv", lambda: (lambda x: _parse_csv_deals(x, "block", "a") if x else None)(_http_plain("NSE archive block.csv", "https://nsearchives.nseindia.com/content/equities/block.csv")[1])),
        ("NSE announcements", lambda: _rows(_http("NSE announcements", "nse", f"{NSE_HOME}/api/corporate-announcements", {"index": "equities", "symbol": symbol}, referer=NSE_HOME + "/companies-listing/corporate-filings-announcements")[1])),
        ("NSE event-calendar", lambda: _rows(_http("NSE event-calendar", "nse", f"{NSE_HOME}/api/event-calendar", {"index": "equities", "symbol": symbol}, referer=NSE_HOME + "/companies-listing/corporate-filings-event-calendar")[1])),
        ("NSE board-meetings", lambda: _rows(_http("NSE board-meetings", "nse", f"{NSE_HOME}/api/corporate-board-meetings", {"index": "equities", "symbol": symbol}, referer=NSE_HOME + "/companies-listing/corporate-filings-board-meetings")[1])),
        ("BSE ListofScripData", lambda: _rows(_http("BSE ListofScripData", "bse", f"{BSE_API}/ListofScripData/w", {"Group": "", "Scripcode": "", "industry": "", "segment": "Equity", "status": "Active"})[1], "Table")),
        ("BSE PeerSmartSearch", lambda: (lambda x: re.findall(r"\b\d{6}\b", x or "") or None)(_http("BSE PeerSmartSearch", "bse", f"{BSE_API}/PeerSmartSearch/w", {"Type": "SS", "text": symbol}, want="text")[1])),
        ("BSE announcements", lambda: _rows(_http("BSE announcements", "bse", f"{BSE_API}/AnnSubCategoryGetData/w", {"pageno": 1, "strCat": -1, "strPrevDate": (now - dt.timedelta(days=ANN_DAYS)).strftime("%Y%m%d"), "strScrip": code, "strSearch": "P", "strToDate": now.strftime("%Y%m%d"), "strType": "C", "subcategory": -1})[1], "Table")),
        ("BSE Corpforthresults", lambda: _rows(_http("BSE Corpforthresults", "bse", f"{BSE_API}/Corpforthresults/w", {"fromdate": now.strftime("%Y%m%d"), "todate": (now + dt.timedelta(days=7)).strftime("%Y%m%d")})[1], "Table")),
        ("BSE bulk deals html", lambda: (lambda x: _parse_bse_deal_html(x, "bulk", "BSE") if x else None)(_http_plain("BSE bulk deals html", "https://www.bseindia.com/markets/equity/EQReports/bulk_deals.aspx", headers={"Referer": "https://www.bseindia.com/"})[1])),
    ]
    lines = []
    for name, fn in tests:
        n0 = len(DIAG)
        t0 = time.time()
        try:
            rows = fn()
        except Exception as e:
            rows = None
            DIAG.append((name, "-", "ERR", type(e).__name__))
        ms = int((time.time() - t0) * 1000)
        recs = [d for d in DIAG[n0:] if d[0] == name] or DIAG[n0:]
        st = recs[-1][2] if recs else "?"
        note = recs[-1][3] if recs else ""
        ok = "OK" if rows is not None else "FAIL"
        cnt = len(rows) if rows is not None else "-"
        lines.append((name, str(st), ok, str(cnt), str(ms), note))
    w = [max(len(x[i]) for x in lines + [("source", "http", "result", "rows", "ms", "note")]) for i in range(6)]
    hdr = ("source", "http", "result", "rows", "ms", "note")
    print("  ".join(h.ljust(w[i]) for i, h in enumerate(hdr)))
    for ln in lines:
        print("  ".join(c.ljust(w[i]) for i, c in enumerate(ln)))
    warm = [d for d in DIAG if d[0] == "NSE warmup"]
    if warm:
        print(f"\nNSE warmup: {warm[0][2]} {warm[0][3]}")
    summ = os.getenv("GITHUB_STEP_SUMMARY")
    if summ:
        try:
            with open(summ, "a", encoding="utf-8") as fh:
                fh.write(f"## stock_events --diag ({now:%Y-%m-%d %H:%M} IST, symbol {symbol})\n\n")
                fh.write("| source | http | result | rows | ms | note |\n|---|---|---|---|---|---|\n")
                for ln in lines:
                    fh.write("| " + " | ".join(c.replace("|", "/") for c in ln) + " |\n")
                if warm:
                    fh.write(f"\nNSE warmup: `{warm[0][2]}` {warm[0][3]}\n\n")
        except OSError as e:
            print(f"[warn] step summary likh nahi paya: {e}")
    return lines


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print("usage: python stock_events.py SYMBOL BUY|SELL [--avg RUPEES] [--strict]\n"
              "       python stock_events.py --diag [SYMBOL]")
        return 0
    global STRICT
    if "--strict" in argv:
        STRICT = True
        argv = [a for a in argv if a != "--strict"]
    if argv[0] == "--diag":
        diag(argv[1].upper() if len(argv) > 1 else "RELIANCE")
        return 0
    sym = argv[0].upper()
    side = argv[1].upper() if len(argv) > 1 else "BUY"
    avg = None
    if "--avg" in argv:
        try:
            avg = float(argv[argv.index("--avg") + 1])
        except (IndexError, ValueError):
            pass
    now = _ist(None)
    prefetch(now)
    r = check(sym, side, now, avg)
    out = {k: r[k] for k in ("block", "support", "reasons", "status")}
    print(json.dumps(out, ensure_ascii=False, indent=2, default=_jsonable))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
