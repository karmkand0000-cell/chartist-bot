"""
Hot Call Engine
Segments: Index Options (Nifty, Bank Nifty, Sensex), Stocks (Cash), Stock Futures,
          Commodity (MCX), Currency (NSE CDS).

Har instrument ko technical score (0-100) milta hai:
  Trend (price > EMA20 > EMA50, ya ulta)         30
  20-candle breakout / breakdown                   25
  RSI momentum zone (BUY 55-72 / SELL 28-45)       20
  Volume surge (jahan volume nahi, wahan ADX)      15
  ADX trend strength                               10
Score >= HOT_SCORE (default 75) wale hi "hot" maane jaate hain.
Bahut stretched move (EMA20 se 3 ATR se zyada door) skip hota hai.

Timeframes:
  intraday  -> 15-min candles, entry = CMP, SL = 1.2 ATR, T1 = 1R, T2 = 2R
  swing     -> daily candles,  entry = candle high/low, SL = 1.5 ATR, T1 = 1.5R, T2 = 3R
"""

import math
import os
import datetime as dt
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf

IST = ZoneInfo("Asia/Kolkata")
HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------- Universe ----------------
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

# NSE ke saare F&O stocks (Nifty 50 ke alawa) -> stock futures calls. Source: NSE list of underlyings, Dec 2026
FNO_STOCKS = [
    "360ONE", "ABB", "APLAPOLLO", "AUBANK", "ACUTAAS", "ADANIENSOL", "ADANIGREEN",
    "ADANIPOWER", "ABCAPITAL", "ALKEM", "AMBER", "AMBUJACEM", "ANANDRATHI", "ANGELONE",
    "APARINDS", "ASHOKLEY", "ASTRAL", "ATHERENERG", "AUROPHARMA", "DMART", "BSE",
    "BANDHANBNK", "BANKBARODA", "BANKINDIA", "MAHABANK", "BDL", "BHARATFORG", "BHEL",
    "BPCL", "BIOCON", "BLUESTARCO", "BOSCHLTD", "BRITANNIA", "CGPOWER", "CANBK", "CDSL",
    "CHOLAFIN", "CUB", "COCHINSHIP", "COFORGE", "COLPAL", "CAMS", "CONCOR",
    "COROMANDEL", "CROMPTON", "CUMMINSIND", "DLF", "DABUR", "DATAPATTNS", "DELHIVERY",
    "DIVISLAB", "DIXON", "FORCEMOT", "NYKAA", "FORTIS", "GAIL", "GVT&D", "GMRAIRPORT",
    "GLENMARK", "GODFRYPHLP", "GODREJCP", "GODREJPROP", "HDFCAMC", "HAVELLS",
    "HEROMOTOCO", "HAL", "HINDPETRO", "HINDZINC", "POWERINDIA", "HYUNDAI", "ICICILIFE",
    "ICICIGI", "IDFCFIRSTB", "INDIANB", "IOC", "IRFC", "INDUSTOWER", "INDUSINDBK",
    "NAUKRI", "INOXWIND", "JINDALSTEL", "JSWENERGY", "JUBLFOOD", "KEI", "KPITTECH",
    "KALYANKJIL", "KARURVYSYA", "KAYNES", "KFINTECH", "LTF", "LICHSGFIN", "LTM",
    "LAURUSLABS", "LICI", "LODHA", "LUPIN", "MANAPPURAM", "MANKIND", "MARICO", "MFSL",
    "MAZDOCK", "MOTILALOFS", "MPHASIS", "MCX", "MUTHOOTFIN", "NBCC", "NHPC", "NMDC",
    "NATIONALUM", "NAVINFLUOR", "NAM-INDIA", "OBEROIRLTY", "OIL", "PAYTM", "OFSS",
    "POLICYBZR", "PGEL", "PIIND", "PNBHOUSING", "PAGEIND", "PATANJALI", "PERSISTENT",
    "PETRONET", "PIDILITIND", "POLYCAB", "PFC", "PREMIERENE", "PRESTIGE", "PNB",
    "RBLBANK", "RECLTD", "RADICO", "RVNL", "SAGILITY", "SBICARD", "SHREECEM", "SRF",
    "MOTHERSON", "ENRIN", "SIEMENS", "SOLARINDS", "SONACOMS", "SAIL", "SUPREMEIND",
    "SUZLON", "SWIGGY", "SYRMA", "TVSMOTOR", "TATAELXSI", "TMPV", "TATAPOWER",
    "FEDERALBNK", "INDHOTEL", "PHOENIXLTD", "TORNTPHARM", "TIINDIA", "UNOMINDA", "UPL",
    "UJJIVANSFB", "UNIONBANK", "UNITDSPR", "VBL", "VEDL", "VMM", "IDEA", "VOLTAS",
    "WAAREEENER", "YESBANK", "ZYDUSLIFE",
]

# Nifty 200 ke wo stocks jo F&O mein nahi hain -> cash calls (Nifty 50 ke saath). Source: niftyindices.com, Dec 2026
NIFTY200_EXTRA = [
    "ATGL", "BAJAJHLDNG", "GROWW", "EXIDEIND", "HINDCOPPER", "ICICIAMC", "IRCTC",
    "IREDA", "LGEINDIA", "LENSKART", "MRF", "M&MFIN", "MEESHO", "NLCINDIA", "TATACAP",
    "TATACOMM", "TMCV", "VAML",
]

# Cash (STOCK) segment ki poori list: Nifty 50 + upar wale. Isse poora Nifty 200 cover hota hai (baaki F&O mein)
CASH_STOCKS = NIFTY50 + NIFTY200_EXTRA

INDEX_OPTIONS = [
    # name, yahoo, strike step, expiry type, expiry weekday (0=Mon, 1=Tue, 3=Thu)
    # NSE (Nifty, Bank Nifty) ki expiry Tuesday; BSE (Sensex) ki expiry Thursday
    ("NIFTY", "^NSEI", 50, "weekly", 1),
    ("BANKNIFTY", "^NSEBANK", 100, "monthly", 1),
    ("SENSEX", "^BSESN", 100, "weekly", 3),
    # Monthly expiry (mahine ka aakhri Tuesday). Backtest: FinNifty index calls mein sabse achha raha.
    ("FINNIFTY", "NIFTY_FIN_SERVICE.NS", 50, "monthly", 1),
    ("MIDCPNIFTY", "NIFTY_MID_SELECT.NS", 25, "monthly", 1),
]

# MCX ka free data nahi milta, isliye international futures ko INR mein badalte hain.
# MCX price ~= international price x USDINR x unit conversion x (1 + premium)
# premium (import duty etc.) ko MCX_PREMIUM env se calibrate kar sakte ho: "GOLD=0.06,SILVER=0.06"
COMMODITIES = [
    # name, yahoo, unit factor, default premium, tick, unit label
    ("GOLD", "GC=F", 10 / 31.1035, 0.06, 1.0, "₹/10g"),
    ("SILVER", "SI=F", 1000 / 31.1035, 0.06, 1.0, "₹/kg"),
    ("CRUDEOIL", "CL=F", 1.0, 0.0, 1.0, "₹/bbl"),
    ("NATURALGAS", "NG=F", 1.0, 0.0, 0.1, "₹/mmBtu"),
    ("COPPER", "HG=F", 2.20462, 0.0, 0.05, "₹/kg"),
]

CURRENCIES = [
    # name, yahoo, multiplier (JPYINR NSE par 100 yen ka hota hai)
    ("USDINR", "INR=X", 1.0),
    ("EURINR", "EURINR=X", 1.0),
    ("GBPINR", "GBPINR=X", 1.0),
    ("JPYINR", "JPYINR=X", 100.0),
]

SEGMENT_TITLES = {
    "INDEX_OPT": "🎯 Index Options",
    "STOCK": "📈 Stocks (Cash)",
    "STOCK_FUT": "📑 Stock Futures",
    "COMMODITY": "🪙 Commodity (MCX)",
    "CURRENCY": "💱 Currency",
}
NSE_SEGMENTS = {"INDEX_OPT", "STOCK", "STOCK_FUT"}
MARKET_TICKER = "^NSEI"   # market ki disha ke liye Nifty 50
SPOT_LABELS = {"NIFTY": "Nifty", "BANKNIFTY": "Bank Nifty", "SENSEX": "Sensex",
               "FINNIFTY": "Fin Nifty", "MIDCPNIFTY": "Midcap Nifty"}
# Band kiye gaye segments: inke naye calls kabhi nahi aayenge (SEGMENTS variable kuch bhi ho).
# Dobara chalu karna ho to yahan se naam hata dein.
DISABLED_SEGMENTS = {"CURRENCY"}


# ---------------- Indicators ----------------
def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def rsi(s, n=14):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def true_range(df):
    pc = df["Close"].shift()
    return pd.concat(
        [df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1
    ).max(axis=1)


def atr(df, n=14):
    return true_range(df).ewm(alpha=1 / n, adjust=False).mean()


def adx(df, n=14):
    up = df["High"].diff()
    dn = -df["Low"].diff()
    plus = up.where((up > dn) & (up > 0), 0.0)
    minus = dn.where((dn > up) & (dn > 0), 0.0)
    a = true_range(df).ewm(alpha=1 / n, adjust=False).mean()
    pdi = 100 * plus.ewm(alpha=1 / n, adjust=False).mean() / a
    mdi = 100 * minus.ewm(alpha=1 / n, adjust=False).mean() / a
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi)
    return dx.ewm(alpha=1 / n, adjust=False).mean()


def di(df, n=14):
    """(+DI, -DI): trend kis taraf hai."""
    up = df["High"].diff()
    dn = -df["Low"].diff()
    plus = up.where((up > dn) & (up > 0), 0.0)
    minus = dn.where((dn > up) & (dn > 0), 0.0)
    a = true_range(df).ewm(alpha=1 / n, adjust=False).mean()
    return (100 * plus.ewm(alpha=1 / n, adjust=False).mean() / a,
            100 * minus.ewm(alpha=1 / n, adjust=False).mean() / a)


def round_tick(x, t):
    return round(round(x / t) * t, 4)


def round_away(x, t, ref):
    """Tick par aise round karo ki ref (entry) se doori kam na ho (SL kabhi tight na ho)."""
    q = x / t
    q = math.floor(q + 1e-9) if x < ref else math.ceil(q - 1e-9)
    return round(q * t, 4)


def stock_tick(price):
    """NSE equity/stock-futures tick: ₹250 se neeche ₹0.01, warna ₹0.05."""
    return 0.01 if price < 250 else 0.05


# ---------------- Scoring ----------------
def _vol_baseline(vol, days=10, min_days=3):
    """Volume ka 'normal' level jisse signal candle ki tulna hoti hai.

    Intraday: pichhle (max 10) dinon mein USI samay ki candles ka average. Subah ka volume
    hamesha zyada aur dopahar ka kam hota hai; pichhli 20 candles ke average se dopahar ki
    candle lagbhag kabhi pass nahi hoti thi. Daily data ya kam history par purana tareeka
    (pichhli 20 candles ka average).
    """
    idx = vol.index
    intraday = hasattr(idx, "time") and len(set(idx[-30:].time)) > 1
    if intraday:
        last = idx[-1]
        prev = vol[(idx.time == last.time()) & (idx.normalize() < last.normalize())]
        prev = prev[prev > 0].iloc[-days:]
        if len(prev) >= min_days:
            return float(prev.mean())
    return vol.rolling(20).mean().shift(1).iloc[-1]


def score_signal(df):
    """Return dict(side, score, last, atr, high, low) ya None."""
    if df is None or len(df) < 60:
        return None
    c = df["Close"]
    e20, e50 = ema(c, 20), ema(c, 50)
    r, a, ad = rsi(c), atr(df), adx(df)
    hh = df["High"].rolling(20).max().shift(1)
    ll = df["Low"].rolling(20).min().shift(1)

    last, A = float(c.iloc[-1]), float(a.iloc[-1])
    E20, E50, R, AD = float(e20.iloc[-1]), float(e50.iloc[-1]), float(r.iloc[-1]), float(ad.iloc[-1])
    if A <= 0 or pd.isna(R) or pd.isna(AD):
        return None
    if abs(last - E20) / A > 3:  # bahut stretched, chase nahi karna
        return None

    if last > E20 > E50:
        side, score = "BUY", 30
        if last > hh.iloc[-1]:
            score += 25
        if 55 <= R <= 72:
            score += 20
        elif 50 <= R < 55 or 72 < R <= 78:
            score += 8
    elif last < E20 < E50:
        side, score = "SELL", 30
        if last < ll.iloc[-1]:
            score += 25
        if 28 <= R <= 45:
            score += 20
        elif 22 <= R < 28 or 45 < R <= 50:
            score += 8
    else:
        return None

    vol = df["Volume"] if "Volume" in df else None
    vavg = _vol_baseline(vol) if vol is not None else 0
    if vol is not None and vavg and vavg > 0 and vol.iloc[-1] > 0:
        vr = float(vol.iloc[-1] / vavg)
        score += min(15, max(0, (vr - 1) * 15))
    else:
        score += 15 if AD > 30 else (8 if AD > 25 else 0)
    score += 10 if AD > 25 else (5 if AD > 20 else 0)

    pdi, mdi = di(df)
    vol_ratio = None
    if vol is not None and vavg and vavg > 0 and vol.iloc[-1] > 0:
        vol_ratio = float(vol.iloc[-1] / vavg)
    return {
        "side": side, "score": round(min(score, 100), 1), "last": last, "atr": A,
        "high": float(df["High"].iloc[-1]), "low": float(df["Low"].iloc[-1]),
        "open": float(df["Open"].iloc[-1]),
        "rsi": R, "adx": AD, "pdi": float(pdi.iloc[-1]), "mdi": float(mdi.iloc[-1]),
        "vol_ratio": vol_ratio, "e20": E20, "e50": E50,
        # Structure: signal candle se pehle ki 8 candles ka low/high (intraday SL isi se)
        "swing_low": float(df["Low"].iloc[-9:-1].min()), "swing_high": float(df["High"].iloc[-9:-1].max()),
    }


# ---------------- Confirmation (koi bhi call guess se nahi) ----------------
MIN_SCORE = 85          # isse kam score par call kabhi nahi (env kuch bhi ho)
SEG_MIN_SCORE = {"INDEX_OPT": 75}   # index options: 75 (user ka faisla); baaki sab 85


def min_score(seg):
    return SEG_MIN_SCORE.get(seg, MIN_SCORE)
MIN_ADX = 22            # trend hona zaroori; sideways market mein call nahi
MIN_VOL_RATIO = 1.2     # stocks/futures/MCX: volume average se 20% zyada
# Index targets 1R/2R (T3 3R): 1.5R/3R jaisi kamai, lekin 50% zyada calls target tak (60 din backtest)
INDEX_TARGETS = (1.0, 2.0)
MAX_RISK_PCT = 2.0      # intraday SL kabhi 2% se zyada door nahi
# SL kam se kam 1% (structure SL zyada door ho to wahi). Backtest (180 calls, charges ghata kar):
# structure + min 1% + targets 1.5R/3R = sabse achha (net +0.13%/call, PF 1.44, SL hit 10%);
# fixed 1% SL ya bade targets (2R/4R, 3R/6R) se net kamai kam hui.
# Index: 1% spot SL bahut chauda (na SL na target, sab 3:15 par band) -> 0.5% (backtest 60 din)
MIN_RISK_PCT = {"INDEX_OPT": 0.5, "STOCK": 1.0, "STOCK_FUT": 1.0, "COMMODITY": 1.0, "CURRENCY": 1.0}
NO_VOLUME_SEGMENTS = {"INDEX_OPT", "CURRENCY"}   # index ka volume data nahi milta


def _trend_ok(df, side, n_fast=20, n_slow=50):
    """Close aur EMA us side ke saath hon: BUY -> close > EMA20 > EMA50 aur EMA20 upar ja raha."""
    if df is None or len(df) < n_slow + 5:
        return None   # data kam -> pata nahi
    c = df["Close"]
    f, sl = ema(c, n_fast), ema(c, n_slow)
    last, F, S, F3 = float(c.iloc[-1]), float(f.iloc[-1]), float(sl.iloc[-1]), float(f.iloc[-4])
    if side == "BUY":
        return last > F > S and F > F3
    return last < F < S and F < F3


def _hourly(df):
    """15-min -> 1-hour candles (NSE 9:15 se)."""
    o = df.resample("60min", offset="15min")
    h = pd.DataFrame({"Open": o["Open"].first(), "High": o["High"].max(),
                      "Low": o["Low"].min(), "Close": o["Close"].last()}).dropna()
    return h


def confirm(sig, seg, kind, df, daily=None, market=None, market_daily=None):
    """Saari shartein poori hon tabhi True. Return (ok, wajah)."""
    side, buy = sig["side"], sig["side"] == "BUY"
    if sig["score"] < min_score(seg):
        return False, f"score {sig['score']} < {min_score(seg)}"
    # 1) Trend ki taakat aur disha (ADX + DI)
    if sig["adx"] < MIN_ADX:
        return False, f"ADX {sig['adx']:.1f} < {MIN_ADX} (sideways)"
    if (buy and sig["pdi"] <= sig["mdi"]) or (not buy and sig["mdi"] <= sig["pdi"]):
        return False, "DI ulti disha mein"
    # 2) RSI momentum zone (overbought/oversold mein chase nahi)
    R = sig["rsi"]
    if (buy and not 52 <= R <= 72) or (not buy and not 28 <= R <= 48):
        return False, f"RSI {R:.1f} zone ke bahar"
    # 3) Volume confirmation
    if seg not in NO_VOLUME_SEGMENTS:
        if sig["vol_ratio"] is None or sig["vol_ratio"] < MIN_VOL_RATIO:
            return False, f"volume kam ({sig['vol_ratio']})"
    # 4) Signal candle us disha mein mazboot band ho
    rng = sig["high"] - sig["low"]
    idx = seg == "INDEX_OPT"   # index: candle aur 1-hour shart se accuracy nahi badhi (60 din backtest)
    if rng <= 0:
        return False, "candle range 0"
    pos = (sig["last"] - sig["low"]) / rng
    if not idx and buy and not (sig["last"] > sig["open"] and pos >= 0.6):
        return False, "BUY candle kamzor"
    if not idx and not buy and not (sig["last"] < sig["open"] and pos <= 0.4):
        return False, "SELL candle kamzor"
    # 5) Bada timeframe: intraday ke liye 1-hour aur daily trend dono saath hon
    if kind == "intraday":
        if not idx and not _trend_ok(_hourly(df), side, 20, 50 if len(df) >= 240 else 30):
            return False, "1-hour trend saath nahi"
        if daily is not None and len(daily) >= 25:
            dc = daily["Close"]
            e20 = float(ema(dc.iloc[:-1] if dc.index[-1].date() == df.index[-1].date() else dc, 20).iloc[-1])
            if (buy and sig["last"] < e20) or (not buy and sig["last"] > e20):
                return False, "daily trend saath nahi"
        else:
            return False, "daily data nahi mila"
    # 6) Market (Nifty) ki disha: sirf index options ke liye.
    #    Stocks/futures ki call stock ke apne chart (15-min, 1-hour, daily trend) se hoti hai.
    if seg == "INDEX_OPT":
        mk = market if kind == "intraday" else market_daily
        if mk is None or len(mk) < 25:
            return False, "Nifty data nahi mila"
        mc = mk["Close"]
        me = float(ema(mc, 20).iloc[-1])
        if (buy and float(mc.iloc[-1]) < me) or (not buy and float(mc.iloc[-1]) > me):
            return False, "Nifty ulti disha mein"
    return True, "ok"


def make_plan(sig, kind, tick, min_risk_pct=0.0, targets=(1.5, 3.0)):
    sign = 1 if sig["side"] == "BUY" else -1
    if kind == "intraday":
        # Backtest (25 din, 181 calls): structure SL + 1.5R/3R sabse achha raha
        # (SL hit 37% -> 11%, profit factor 1.26 -> 1.82, avg kamai/call 0.05% -> 0.19%)
        entry, (r1, r2) = sig["last"], targets
        lvl = (sig["swing_low"] - 0.1 * sig["atr"]) if sign > 0 else (sig["swing_high"] + 0.1 * sig["atr"])
        risk = min(abs(entry - lvl), entry * MAX_RISK_PCT / 100)
    else:
        entry = sig["high"] if sig["side"] == "BUY" else sig["low"]
        r1, r2 = 1.5, 3.0
        risk = 1.5 * sig["atr"]
    # SL itna tight na ho ki normal utaar-chadhav mein hi hit ho jaye
    risk = max(risk, entry * min_risk_pct / 100)
    return {
        "entry": round_tick(entry, tick),
        "cmp": round_tick(sig["last"], tick),
        "sl": round_away(entry - sign * risk, tick, entry),
        "t1": round_tick(entry + sign * r1 * risk, tick),
        "t2": round_tick(entry + sign * r2 * risk, tick),
        "risk": risk,
    }


# ---------------- Expiry ----------------
def load_holidays():
    path = os.path.join(HERE, "holidays.txt")
    out = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                v = line.split("#")[0].strip()
                if v:
                    try:
                        out.add(dt.date.fromisoformat(v))
                    except ValueError:
                        pass
    return out


def trading_sessions_between(d0, d1, holidays):
    """d0 ke BAAD se d1 tak (d1 shaamil) kitne NSE trading session hain (weekend/holiday nahi)."""
    n, d = 0, d0
    while d < d1:
        d += dt.timedelta(days=1)
        if d.weekday() < 5 and d not in holidays:
            n += 1
    return n


def _prev_trading(d, holidays):
    while d.weekday() >= 5 or d in holidays:
        d -= dt.timedelta(days=1)
    return d


def _last_tuesday(y, m, weekday=1):
    """Mahine ka aakhri Tuesday (weekday=3 dene par aakhri Thursday)."""
    nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
    d = nxt - dt.timedelta(days=1)
    while d.weekday() != weekday:
        d -= dt.timedelta(days=1)
    return d


def weekly_expiry(today, holidays, skip_today=True, weekday=1):
    d = today + dt.timedelta(days=(weekday - today.weekday()) % 7)
    for _ in range(3):
        e = _prev_trading(d, holidays)
        if e > today or (e == today and not skip_today):
            return e
        d += dt.timedelta(days=7)
    return e


def monthly_expiry(today, holidays, skip_today=True, weekday=1):
    y, m = today.year, today.month
    for _ in range(3):
        e = _prev_trading(_last_tuesday(y, m, weekday), holidays)
        if e > today or (e == today and not skip_today):
            return e
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return e


# ---------------- NSE option premium (best effort) ----------------
def nse_option_ltp(symbol, expiry, strike, typ):
    """NSE option chain se premium. Block ho jaye to None (tab spot levels hi jayenge)."""
    h = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.nseindia.com/option-chain",
    }
    exp = expiry.strftime("%d-%b-%Y")
    urls = [
        f"https://www.nseindia.com/api/option-chain-v3?type=Indices&symbol={symbol}&expiry={exp}",
        f"https://www.nseindia.com/api/option-chain-indices?symbol={symbol}",
    ]
    try:
        s = requests.Session()
        s.get("https://www.nseindia.com/option-chain", headers=h, timeout=10)
        for url in urls:
            r = s.get(url, headers=h, timeout=10)
            if r.status_code != 200:
                continue
            j = r.json()
            rows = (j.get("records") or {}).get("data") or (j.get("filtered") or {}).get("data") or []
            for row in rows:
                if abs(float(row.get("strikePrice", -1)) - strike) > 0.01:
                    continue
                leg = row.get(typ) or {}
                leg_exp = leg.get("expiryDate") or row.get("expiryDate") or exp
                if leg_exp == exp and leg.get("lastPrice"):
                    return float(leg["lastPrice"])
    except Exception as e:
        print(f"[warn] NSE option chain: {e}")
    return None


def bse_option_ltp(symbol, expiry, strike, typ):
    """BSE option chain (Sensex) se premium. Na mile to None."""
    if symbol != "SENSEX":
        return None
    h = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.bseindia.com/",
        "Origin": "https://www.bseindia.com",
    }
    url = ("https://api.bseindia.com/BseIndiaAPI/api/DerivOptionChain_IV/w"
           f"?Expiry={expiry.strftime('%d+%b+%Y')}&scrip_cd=1&strprice=0")
    try:
        r = requests.get(url, headers=h, timeout=10)
        if r.status_code != 200:
            print(f"[warn] BSE option chain: HTTP {r.status_code}")
            return None
        for row in r.json().get("Table") or []:
            try:
                k = float(str(row.get("Strike_Price1") or row.get("Strike_Price", "")).replace(",", ""))
            except ValueError:
                continue
            if abs(k - strike) > 0.01:
                continue
            v = row.get("C_Last_Trd_Price") if typ == "CE" else row.get("Last_Trd_Price")
            v = float(str(v or "0").replace(",", "") or 0)
            return v if v > 0 else None
    except Exception as e:
        print(f"[warn] BSE option chain: {e}")
    return None


def option_premium(symbol, expiry, strike, typ):
    """Sensex -> BSE, Nifty/Bank Nifty -> NSE."""
    if symbol == "SENSEX":
        return bse_option_ltp(symbol, expiry, strike, typ)
    return nse_option_ltp(symbol, expiry, strike, typ)


OPT_DELTA = 0.5  # ATM option ka delta (andaza): premium move = delta x spot move


def prem_round(x):
    """Premium ko saaf number banao: 20 se upar poore rupaye, neeche 0.05 tick."""
    x = max(x, 0.05)
    return float(round(x)) if x >= 20 else round_tick(x, 0.05)


def prem_from_spot(c, spot):
    """Spot price ke hisaab se premium ka andaza (call ke premium entry se)."""
    sign = 1 if c["side"] == "BUY" else -1
    return max(c["prem"]["entry"] + OPT_DELTA * sign * (spot - c["entry"]), 0.05)


# ---------------- Data ----------------
def download(tickers, kind, tf_min=15, period=None):
    if kind == "intraday":
        p, interval = ("10d", "15m") if tf_min == 15 else ("5d", f"{tf_min}m")
    else:
        p, interval = ("1y", "1d")
    period = period or p
    tickers = sorted(set(tickers))
    data = pd.DataFrame()
    for attempt in range(3):
        try:
            data = yf.download(
                tickers, period=period, interval=interval, group_by="ticker",
                progress=False, auto_adjust=False, threads=True,
            )
            break
        except Exception as e:
            print(f"[warn] download fail ({attempt + 1}): {e}")
    # Batch mein kabhi kuch ticker khaali aa jaate hain (jaise FINNIFTY) -> unhe akele dobara lao
    missing = [t for t in tickers if _frame(data, t) is None]
    if missing and len(missing) < len(tickers):
        got = {}
        for t in missing:
            for attempt in range(2):
                try:
                    d = yf.download(t, period=period, interval=interval, group_by="ticker",
                                    progress=False, auto_adjust=False, threads=False)
                except Exception:
                    continue
                if _frame(d, t) is not None:
                    got[t] = d[t]
                    break
        if got:
            print(f"[info] dobara download hue: {', '.join(got)}")
            data = pd.concat([data] + [g.set_axis(pd.MultiIndex.from_product([[t], g.columns]), axis=1)
                                       for t, g in got.items()], axis=1)
        left = [t for t in missing if t not in got]
        if left:
            print(f"[warn] data nahi mila: {', '.join(left)}")
    return data


def _frame(data, ticker):
    try:
        df = data[ticker].dropna(subset=["Open", "High", "Low", "Close"])
    except Exception:
        return None
    if not len(df):
        return None
    if df.index.tz is not None:
        df = df.set_axis(df.index.tz_convert(IST))
    return df


def _fresh(df, seg, kind, now):
    last_ts = df.index[-1]
    last_date = last_ts.date() if hasattr(last_ts, "date") else last_ts
    if seg in NSE_SEGMENTS:
        return last_date == now.date()
    if kind == "intraday":
        ts = last_ts if getattr(last_ts, "tzinfo", None) else pd.Timestamp(last_ts).tz_localize(IST)
        return (pd.Timestamp(now) - ts) <= pd.Timedelta(hours=3)
    return (now.date() - last_date).days <= 4


def _scale(df, f):
    df = df.copy()
    for col in ("Open", "High", "Low", "Close"):
        df[col] = df[col] * f
    return df


def _mcx_premiums():
    out = {}
    for part in os.getenv("MCX_PREMIUM", "").split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            try:
                out[k.strip().upper()] = float(v)
            except ValueError:
                pass
    return out


# ---------------- Main scan ----------------
MAX_CORR = 0.7          # isse zyada correlation = wahi daav dobara
CORR_BARS = 120         # pichhli ~120 candles ke returns


def twin_corr(data, t1, t2):
    a, b = _frame(data, t1), _frame(data, t2)
    if a is None or b is None:
        return 0.0
    ra = a["Close"].pct_change().iloc[-CORR_BARS:]
    rb = b["Close"].pct_change().iloc[-CORR_BARS:]
    j = pd.concat([ra, rb], axis=1, join="inner").dropna()
    if len(j) < 30:
        return 0.0
    v = j.iloc[:, 0].corr(j.iloc[:, 1])
    return 0.0 if pd.isna(v) else float(v)


def _correlated_peer(data, c, peers):
    """Same disha ki koi khuli/chuni call jiska price isse bahut milta-julta chalta ho."""
    if c["segment"] not in ("STOCK", "STOCK_FUT"):
        return None
    for t, side in peers:
        if side == c["side"] and t != c["ticker"] and twin_corr(data, c["ticker"], t) >= MAX_CORR:
            return t
    return None


def hot_calls(kind, now=None, segments=None, hot_score=75, max_calls=6, max_per_segment=2,
              fetch=None, option_ltp=None, exclude=None, tf_min=15, held=None):
    now = now or dt.datetime.now(IST)
    today = now.date()
    segments = set(segments or SEGMENT_TITLES.keys()) - DISABLED_SEGMENTS
    hot_score = max(float(hot_score), MIN_SCORE)   # 85 se neeche kabhi nahi
    fetch = fetch or download
    option_ltp = option_ltp or option_premium
    holidays = load_holidays()
    skip_exp_today = os.getenv("OPTION_SKIP_EXPIRY_DAY", "1") != "0"

    tickers = []
    if "INDEX_OPT" in segments:
        tickers += [o[1] for o in INDEX_OPTIONS]
    if "STOCK" in segments:
        tickers += [f"{s}.NS" for s in CASH_STOCKS]
    if "STOCK_FUT" in segments:
        tickers += [f"{s}.NS" for s in FNO_STOCKS]
    if "COMMODITY" in segments:
        tickers += [y for _, y, *_ in COMMODITIES] + ["INR=X"]
    if "CURRENCY" in segments:
        tickers += [y for _, y, _ in CURRENCIES]
    if not tickers:
        return []
    need_mkt = bool({"INDEX_OPT", "STOCK", "STOCK_FUT"} & segments)
    if need_mkt:
        tickers.append(MARKET_TICKER)
    data = fetch(tickers, kind) if tf_min == 15 else fetch(tickers, kind, tf_min)
    # Daily data: intraday calls ke bade trend ke liye
    daily_data = fetch(tickers, "swing") if kind == "intraday" else data
    market = _frame(data, MARKET_TICKER) if need_mkt else None
    if market is not None and kind == "intraday":
        market = market[market.index + pd.Timedelta(minutes=tf_min) <= pd.Timestamp(now)]
    market_daily = _frame(daily_data, MARKET_TICKER) if need_mkt else None
    rejected = []

    found = []
    exclude = set(exclude or [])

    def consider(seg, name, ticker, tick, scale=1.0, extra=None):
        if (seg, name) in exclude:
            return
        df = _frame(data, ticker)
        if df is None:
            return
        if kind == "intraday":
            if df.index.tz is None:
                df = df.set_axis(df.index.tz_localize(IST))
            # sirf poori (closed) candles par signal (15-min, index options ke liye 5-min bhi)
            df = df[df.index + pd.Timedelta(minutes=tf_min) <= pd.Timestamp(now)]
            if not len(df):
                return
        if not _fresh(df, seg, kind, now):
            return
        if scale != 1.0:
            df = _scale(df, scale)
        sig = score_signal(df)
        thr = SEG_MIN_SCORE.get(seg, hot_score)   # index 75, baaki hot_score (85+)
        if not sig or sig["score"] < thr:
            return
        if tick == "AUTO":
            tick = stock_tick(sig["last"])
        daily = _frame(daily_data, ticker)
        if daily is not None and scale != 1.0:
            daily = _scale(daily, scale)
        ok, why = confirm(sig, seg, kind, df, daily, market, market_daily)
        if not ok:
            rejected.append(f"{name}({sig['side']} {sig['score']}): {why}")
            return
        call = {"segment": seg, "name": name, "side": sig["side"], "score": sig["score"],
                "tick": tick, "ticker": ticker, "scale": scale, "atr": sig["atr"],
                **make_plan(sig, kind, tick, MIN_RISK_PCT.get(seg, 0.0),
                            INDEX_TARGETS if seg == "INDEX_OPT" else (1.5, 3.0))}
        call.update(extra or {})
        found.append(call)

    if "INDEX_OPT" in segments:
        for name, y, step, etype, wd in INDEX_OPTIONS:
            exp = (weekly_expiry if etype == "weekly" else monthly_expiry)(today, holidays, skip_exp_today, wd)
            consider("INDEX_OPT", name, y, 0.05, extra={"step": step, "expiry": exp})
    if "STOCK" in segments:
        for s in CASH_STOCKS:
            consider("STOCK", s, f"{s}.NS", "AUTO")
    if "STOCK_FUT" in segments:
        fut_exp = monthly_expiry(today, holidays, skip_today=False)
        for s in FNO_STOCKS:
            consider("STOCK_FUT", s, f"{s}.NS", "AUTO", extra={"expiry": fut_exp})
    if "COMMODITY" in segments:
        usd = _frame(data, "INR=X")
        if usd is not None:
            usdinr = float(usd["Close"].iloc[-1])
            prem = _mcx_premiums()
            for name, y, unit, dprem, tick, label in COMMODITIES:
                f = usdinr * unit * (1 + prem.get(name, dprem))
                consider("COMMODITY", name, y, tick, scale=f, extra={"unit": label})
    if "CURRENCY" in segments:
        for name, y, mult in CURRENCIES:
            consider("CURRENCY", name, y, 0.0025, scale=mult)

    # Ranking: sabse zyada score pehle, har segment se max N, total max M
    for r in rejected:
        print(f"[skip] {r}")
    found.sort(key=lambda c: c["score"], reverse=True)
    picked, per = [], {}
    # Ek saath chalne wale stocks par ek hi disha ki kai calls = asal mein ek hi daav.
    # Khuli calls (held) aur isi scan mein chuni calls se returns ka correlation dekho.
    held = list(held or [])
    for c in found:
        if per.get(c["segment"], 0) >= max_per_segment:
            continue
        peers = [(h["ticker"], h["side"]) for h in held] + [(p["ticker"], p["side"]) for p in picked]
        twin = _correlated_peer(data, c, peers)
        if twin:
            print(f"[skip] {c['name']}({c['side']}): {twin} se correlation {twin_corr(data, c['ticker'], twin):.2f} >= {MAX_CORR}")
            continue
        per[c["segment"]] = per.get(c["segment"], 0) + 1
        picked.append(c)
        if len(picked) >= max_calls:
            break

    # Index options: strike + premium + 3 targets
    r3 = INDEX_TARGETS[1] + 1.0 if kind == "intraday" else 4.5
    final = []
    for c in picked:
        if c["segment"] != "INDEX_OPT":
            final.append(c)
            continue
        step = c["step"]
        sign = 1 if c["side"] == "BUY" else -1
        t3 = c["entry"] + sign * r3 * c["risk"]
        if kind != "intraday":
            # Swing/BTST: expiry tak index jitna chal sakta hai (daily ATR x bache session),
            # usse door ka target data se mel nahi khata. Target 2 bhi wahan tak na ho to call nahi.
            exp = c["expiry"] if isinstance(c["expiry"], dt.date) else dt.date.fromisoformat(c["expiry"])
            sessions = max(trading_sessions_between(today, exp, holidays), 1)
            cap = c["atr"] * sessions
            if abs(c["t2"] - c["entry"]) > cap:
                print(f"[skip] {c['name']} swing: Target 2 {abs(c['t2'] - c['entry']):.0f} pts, "
                      f"expiry tak {sessions} session x ATR {c['atr']:.0f} = {cap:.0f} pts hi")
                continue
            t3 = c["entry"] + sign * min(r3 * c["risk"], cap)
        c["strike"] = int(round(c["cmp"] / step) * step)
        c["opt_type"] = "CE" if c["side"] == "BUY" else "PE"
        c["t3"] = round_tick(t3, c["tick"])
        ltp = option_ltp(c["name"], c["expiry"], c["strike"], c["opt_type"])
        if ltp:
            # Premium levels spot levels se hi nikalte hain (delta 0.5), taaki
            # spot par tracking aur premium targets ek doosre se mel khayein.
            c["prem"] = {"entry": prem_round(ltp)}
            for k in ("sl", "t1", "t2", "t3"):
                c["prem"][k] = prem_round(prem_from_spot(c, c[k]))
        final.append(c)
    return final


# ---------------- Message ----------------
def _p(x, tick):
    """Indian style comma: 1,00,293.00"""
    dec = 4 if tick < 0.01 else 2
    neg = x < 0
    whole, frac = f"{abs(x):.{dec}f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups) + "," + tail
    return ("-" if neg else "") + whole + "." + frac


def call_title(c):
    seg = c["segment"]
    if seg == "INDEX_OPT":
        t = f"BUY {c['name']} {c['strike']} {c['opt_type']}"
    elif seg == "STOCK_FUT":
        exp = c["expiry"]
        exp = dt.date.fromisoformat(exp) if isinstance(exp, str) else exp
        t = f"{c['side']} {c['name']} {exp.strftime('%b').upper()} FUT"
    elif seg == "COMMODITY":
        t = f"{c['side']} {c['name']} (MCX)"
    else:
        t = f"{c['side']} {c['name']}"
    # Header hat gaya hai, isliye swing call title mein hi pehchani jaye
    if c.get("source") in ("TCM", "LAB"):
        t += " (Swing)"
    elif c.get("kind") == "swing":
        t += " (Swing / BTST)"
    return t


def format_hot(calls, esc, numbered=True, heading=True):
    lines = []
    order = list(SEGMENT_TITLES.keys())
    n = 0
    for seg in order:
        seg_calls = [c for c in calls if c["segment"] == seg]
        if not seg_calls:
            continue
        if heading:
            lines += [f"<b>{SEGMENT_TITLES[seg]}</b>"]
        for c in seg_calls:
            n += 1
            num = f"{n}) " if numbered else ""
            # Index option mein hum hamesha option KHAREEDTE hain (CE/PE), isliye green
            dot = "🟢" if c["side"] == "BUY" or seg == "INDEX_OPT" else "🔴"
            word = "above" if c["side"] == "BUY" else "below"
            t = c["tick"]
            if seg == "INDEX_OPT":
                e = c["expiry"]
                e = dt.date.fromisoformat(e) if isinstance(e, str) else e
                exp = e.strftime("%d %b").upper()
                lines.append(f"{num}{dot} <b>{esc(call_title(c))}</b> | Exp {exp}")
                t3 = c.get("t3", c["t2"])
                if c.get("prem"):
                    pr = c["prem"]
                    q = lambda x: _p(x, .05).replace(".00", "")
                    lines += [
                        f"<b>ABOVE {q(pr['entry'])}</b>",
                        f"Maintain Strict SL: <b>{q(pr['sl'])}</b>",
                        f"🎯 TARGET: <b>{q(pr['t1'])}, {q(pr['t2'])}, {q(pr.get('t3', pr['t2']))}</b>",
                    ]
                else:
                    # Premium nahi mila -> wahi format, spot levels ke saath
                    spot = SPOT_LABELS.get(c["name"], c["name"].title())
                    lines += [
                        f"<b>{spot} spot {word.upper()} {_p(c['entry'], t)}</b>",
                        f"Maintain Strict SL: <b>{_p(c['sl'], t)}</b> (spot)",
                        f"🎯 TARGET (spot): <b>{_p(c['t1'], t)}, {_p(c['t2'], t)}, {_p(t3, t)}</b>",
                    ]
                lines.append("-" * 40)
            else:
                title = esc(call_title(c))
                cur = "" if seg == "CURRENCY" else "₹"
                lines += [
                    f"{num}{dot} <b>{title}</b>",
                    f"   Entry: {word} {cur}{_p(c['entry'], t)}  (CMP {cur}{_p(c['cmp'], t)})",
                    f"   Stop Loss: {cur}{_p(c['sl'], t)}",
                    (f"   🎯 Target: {cur}{_p(c['t1'], t)}" if c.get("single_target") else
                     f"   🎯 Target 1: {cur}{_p(c['t1'], t)} | Target 2: {cur}{_p(c['t2'], t)}"),
                ] + ([f"   Hold: {c['hold_days']} trading din"] if c.get("hold_days") else []) + [
                ]
            if seg != "INDEX_OPT":   # index call ke baad "----" line hi kaafi hai
                lines.append("")
    return lines
