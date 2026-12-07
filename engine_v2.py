"""
Engine v2 — STOCK (cash) aur STOCK_FUT ke intraday calls, poore chart analysis se.

Purana tareeka (calls.score_signal + confirm + make_plan) sirf EMA/RSI/ADX ka template tha.
Yahan har call trade-call-master engine (tcm/ta_pro.py + tcm/tradebot.py) se aati hai:
  - 15-min chart: support/resistance, chart patterns, market structure (HH/HL/LH/LL, BOS/CHoCH),
    trendlines, candlestick patterns, divergences, fib/pivots/VWAP, relative strength vs Nifty
  - daily chart: bada trend saath ho (ulta ho to call nahi)
  - Trade Quality Score (0-100) -> grade A+/A/B/C/D; sirf achhe grade par call
  - Entry/SL/Target engine ke levels se hi (koi andaza nahi)

Public:
  evaluate(name, seg, df15, daily, bench15, bench_daily, now, breadth200=None, opts=None)
      -> (call_dict ya None, wajah)
  scan(segments, now, exclude=None, max_calls=3, opts=None, log=print, fetch=None)
      -> calls ki list (score ke hisaab se)
"""
import datetime as dt
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "tcm"))
import ta_pro as T          # noqa: E402
import tradebot as TB       # noqa: E402
import calls as scanner     # noqa: E402

IST = scanner.IST
BAR = pd.Timedelta(minutes=15)
GAP_PCT = 0.5           # aaj ka open pichhle close se 0.5% se zyada door = gap day

DEFAULT_OPTS = {
    "allow_short": True,
    "require_rs": True,
    "skip_first_candle": True,
    "min_grade": ("A+", "A"),
    "require_daily_agree": True,
    "min_room_r": 1.0,
    "no_entry_after": "14:30", "check_news": True,
    # 15-min ka 400 bars (~16 din) mein daily HTF (40 din chahiye) kabhi nahi banta -> "mixed".
    # True: daily chart ka structure trend hi intraday ka higher timeframe maana jaye (quality score ke liye).
    "htf_from_daily": True,
    # Room check mein pichhle din ka high/low bhi rukawat maana jaye
    "room_pdhl": True,
    # Target 1 kam se kam itne R door (swing_tcm jaisa; pattern target 1R se paas ho to move ho chuka). 0 = band
    "min_t1_r": 1.0,
}

LONG_OK = ("leading", "improving")      # ta_pro.rs_rrg ke quadrant strings
SHORT_OK = ("lagging", "weakening")


# ---------------- chhote helpers ----------------
def _opts(opts):
    o = dict(DEFAULT_OPTS)
    o.update(opts or {})
    if isinstance(o["min_grade"], str):
        o["min_grade"] = (o["min_grade"],)
    o["min_grade"] = tuple(o["min_grade"])
    return o


def _hhmm(s):
    if isinstance(s, dt.time):
        return s
    h, m = str(s).split(":")
    return dt.time(int(h), int(m))


def _ist_index(df):
    """Index ko Asia/Kolkata tz-aware banao (naive ho to IST maana jaye)."""
    idx = df.index
    if not isinstance(idx, pd.DatetimeIndex):
        idx = pd.DatetimeIndex(idx)
    idx = idx.tz_localize(IST) if idx.tz is None else idx.tz_convert(IST)
    return df.set_axis(idx)


def _closed15(df, now):
    """Sirf poori ho chuki 15-min candles (look-ahead se bachao)."""
    df = _ist_index(df)
    return df[df.index + BAR <= pd.Timestamp(now)]


def _daily_upto_prev(daily, now):
    """Daily data sirf pichhle poore session tak (aaj ki adhuri candle hatao)."""
    daily = _ist_index(daily)
    return daily[daily.index.date < now.date()]


def _bench_on(bench, idx, by_date=False):
    """Benchmark (Close Series) ko stock ke index par bithao. ta_pro.rs_rrg ko Series hi chahiye."""
    if bench is None:
        return None
    if isinstance(bench, pd.DataFrame):
        bench = bench["Close"]
    bench = _ist_index(bench.dropna())
    if by_date:
        b = bench.groupby(bench.index.date).last()
        out = pd.Series(b.reindex(list(idx.date)).values, index=idx, dtype=float)
    else:
        out = bench.reindex(idx).astype(float)
    out = out.dropna()
    return out if len(out) else None


def _opposite(view, side):
    """view: 'up'/'down'/BUY/SELL text. LONG ke liye 'down'/SELL ulta hai, SHORT ke liye 'up'/BUY."""
    v = (view or "").upper()
    if side > 0:
        return v in ("DOWN", "SELL", "STRONG SELL")
    return v in ("UP", "BUY", "STRONG BUY")


_DAILY_CACHE = {}


def _daily_analysis(name, daily, bench_daily):
    """Daily analyse ek din mein ek hi baar (backtest mein har 15-min bar par dobara na chale)."""
    key = (name, str(daily.index[-1]), len(daily), float(daily["Close"].iloc[-1]),
           None if bench_daily is None else float(bench_daily.iloc[-1]))
    if key in _DAILY_CACHE:
        return _DAILY_CACHE[key]
    try:
        od = T.analyse(daily.iloc[-400:], name, "swing", bench=bench_daily)
    except SystemExit:
        od = None
    if len(_DAILY_CACHE) > 5000:
        _DAILY_CACHE.clear()
    _DAILY_CACHE[key] = od
    return od


def _levels(o):
    lv = (o or {}).get("levels") or {}
    return [float(x) for x in (lv.get("support") or []) + (lv.get("resistance") or []) if x is not None]


def _top_evidence(o, side, k=3):
    """Call ki disha mein sabse wazni 3 saboot (sirf log ke liye, post nahi hote)."""
    items = []
    for cat, ev in (o.get("evidence") or {}).items():
        for t, w in ev:
            if w * side > 0:
                items.append((abs(w), f"{cat}: {t}"))
    items.sort(key=lambda x: -x[0])
    return [t for _, t in items[:k]]


# ---------------- main evaluate ----------------
def evaluate(name, seg, df15, daily, bench15, bench_daily, now, breadth200=None, opts=None):
    """df15: stock ka 15-min OHLCV, sirf `now` tak ki closed candles (IST index).
    daily: daily OHLCV pichhle poore session tak (aaj ki adhuri candle ho to hata di jati hai).
    bench15 / bench_daily: Nifty (^NSEI) Close Series, waise hi aligned.
    now: tz-aware datetime (IST). breadth200: float ya None.
    opts: switches (DEFAULT_OPTS dekho), backtest mein variants ke liye.
    Return (call_dict ya None, wajah)."""
    op = _opts(opts)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    now = now.astimezone(IST)
    if df15 is None or daily is None or not len(df15) or not len(daily):
        return None, "data nahi"

    # Look-ahead se bachao: caller kuch bhi de, yahan sirf closed candles / pichhla session
    df15 = _closed15(df15, now)
    daily = _daily_upto_prev(daily, now)
    if len(df15) < 80:
        return None, f"15-min data kam ({len(df15)} bars)"
    if len(daily) < 80:
        return None, f"daily data kam ({len(daily)} bars)"

    # 1) Samay
    if now.time() > _hhmm(op["no_entry_after"]):
        return None, f"{op['no_entry_after']} ke baad nayi call nahi"
    today = df15[df15.index.date == now.date()]
    if not len(today):
        return None, "aaj ki candle nahi (data purana)"
    prev_close = float(daily["Close"].iloc[-1])
    gap = (float(today["Open"].iloc[0]) / prev_close - 1) * 100 if prev_close > 0 else 0.0
    if op["skip_first_candle"]:
        need = 3 if abs(gap) > GAP_PCT else 2
        if len(today) < need:
            why = f"gap {gap:+.2f}% din, 10:00 se pehle call nahi" if need == 3 else "pehli candle (9:15) par call nahi"
            return None, why

    # 2) 15-min poora analysis
    b15 = _bench_on(bench15, df15.index)
    sub = df15.iloc[-400:]
    try:
        o = T.analyse(sub, name, "intraday", bench=b15.loc[:sub.index[-1]] if b15 is not None else None)
    except SystemExit:
        return None, "15-min analysis nahi hua (bars kam)"
    p = o.get("plan")
    if not p or o["verdict"].startswith("NO"):
        return None, f"setup nahi ({o['verdict']}, score {o['score']})"

    # 3) Disha
    side = 1 if p["side"] == "LONG" else -1
    if side < 0 and not op["allow_short"]:
        return None, "SELL band hai (allow_short False)"

    # 4) Daily chart saath ho
    bd = _bench_on(bench_daily, daily.index, by_date=True)
    od = _daily_analysis(name, daily, bd)
    if op["require_daily_agree"]:
        if od is None:
            return None, "daily analysis nahi hua"
        if _opposite(od["verdict"], side):
            return None, f"daily verdict ulta ({od['verdict']})"
        if _opposite(od["structure"]["trend"], side):
            return None, f"daily structure ulta ({od['structure']['trend']})"
        if _opposite(od["structure"]["higher_tf"], side):
            return None, f"weekly trend ulta ({od['structure']['higher_tf']})"

    # Intraday ka HTF (daily) 15-min data se nahi banta -> daily chart ka structure hi HTF
    if op["htf_from_daily"] and od is not None and o["structure"]["higher_tf"] == "mixed" \
            and od["structure"]["trend"] in ("up", "down"):
        o = dict(o)
        o["structure"] = dict(o["structure"], higher_tf=od["structure"]["trend"])

    # 5) Relative strength (Nifty ke mukable)
    rs = o.get("relative_strength")
    quad = rs.get("quadrant") if rs else None
    if op["require_rs"]:
        if quad is None:
            return None, "Nifty ke mukable RS nahi nikla"
        if side > 0 and quad not in LONG_OK:
            return None, f"RS {quad} (BUY ke liye leading/improving chahiye)"
        if side < 0 and quad not in SHORT_OK:
            return None, f"RS {quad} (SELL ke liye lagging/weakening chahiye)"

    # 6) Quality grade
    q = TB.trade_quality(o, df15, {"breadth200": breadth200, "instrument": "stock"})
    if q["grade"] not in op["min_grade"]:
        return None, f"grade {q['grade']} ({q['score']})"

    entry, stop = float(p["entry"]), float(p["stop"])
    t1, t2 = float(p["targets"][0]), float(p["targets"][1])
    risk = abs(entry - stop)
    if risk <= 0:
        return None, "risk 0"

    if abs(t1 - entry) < op["min_t1_r"] * risk:
        return None, f"Target 1 bahut paas ({abs(t1 - entry) / risk:.2f}R)"

    # 7) Saamne rukawat (intraday + daily levels, pichhle din ka high/low)
    lv = _levels(o) + (_levels(od) if od is not None else [])
    if op["room_pdhl"]:
        lv += [float(daily["High"].iloc[-1]), float(daily["Low"].iloc[-1])]
    room = op["min_room_r"] * risk
    lo, hi = (entry, entry + room) if side > 0 else (entry - room, entry)
    block = sorted(x for x in lv if lo < x < hi)
    if block:
        b = block[0] if side > 0 else block[-1]
        return None, (f"seedha {'resistance' if side > 0 else 'support'} mein ({b:.2f}, "
                      f"{abs(b - entry) / risk:.2f}R door)")

    # 8) Risk sanity (calls.py ke constants se)
    risk_pct = risk / entry * 100
    lo_pct = scanner.MIN_RISK_PCT.get(seg, 1.0) * 0.5
    if not lo_pct <= risk_pct <= scanner.MAX_RISK_PCT:
        return None, f"SL {risk_pct:.2f}% door ({lo_pct}-{scanner.MAX_RISK_PCT}% chahiye)"

    # 9) Call (hot_calls jaisa dict)
    cmp_ = float(df15["Close"].iloc[-1])
    tick = scanner.stock_tick(cmp_)
    e_r = scanner.round_tick(entry, tick)
    sl_r = scanner.round_away(stop, tick, entry)
    t1_r, t2_r = scanner.round_tick(t1, tick), scanner.round_tick(t2, tick)
    if not (side * (e_r - sl_r) > 0 and side * (t1_r - e_r) > 0 and side * (t2_r - t1_r) > 0):
        return None, "levels ulte (SL/T1/T2 galat taraf)"
    call = {
        "segment": seg, "name": name, "side": "BUY" if side > 0 else "SELL", "score": q["score"],
        "tick": tick, "ticker": f"{name}.NS", "scale": 1.0, "atr": o["volatility"]["atr"],
        "entry": e_r, "cmp": scanner.round_tick(cmp_, tick), "sl": sl_r, "t1": t1_r, "t2": t2_r,
        "risk": abs(e_r - sl_r),
        "grade": q["grade"], "setup": p["setup"], "entry_now": p["entry_note"] == "enter now",
        "engine": "v2", "why": _top_evidence(o, side),
    }
    if seg == "STOCK_FUT":
        call["expiry"] = scanner.monthly_expiry(now.date(), scanner.load_holidays(), skip_today=False)
    return call, f"ok grade {q['grade']} ({q['score']}) {p['setup']} RS {quad}"


# ---------------- market breadth ----------------
def breadth200(daily_data, now=None, tickers=None):
    """Nifty 50 ke kitne % shares apne 200-DMA ke upar (pichhle poore session ke close par).
    swing_tcm.breadth200 jaisa, par 1 saal ke daily data (~245 bars) par bhi chale."""
    up = n = 0
    for t in tickers or [f"{s}.NS" for s in scanner.NIFTY50]:
        df = scanner._frame(daily_data, t)
        if df is None:
            continue
        if now is not None:
            df = _daily_upto_prev(df, now)
        c = df["Close"].dropna()
        if len(c) < 200:
            continue
        n += 1
        up += int(c.iloc[-1] > c.iloc[-200:].mean())
    return 100 * up / n if n else None


# ---------------- live scan ----------------
def scan(segments, now, exclude=None, max_calls=3, opts=None, log=print, fetch=None):
    """Live: STOCK -> calls.CASH_STOCKS, STOCK_FUT -> calls.FNO_STOCKS. Ek naam ek hi segment mein
    (dono mein ho to STOCK_FUT). Score ke hisaab se sabse achhi max_calls calls."""
    # Backtest jaisa hi data: 15-min ke ~30 din (engine 400 candles tak dekhta hai) aur 2 saal daily
    fetch = fetch or (lambda t, kind: scanner.download(t, kind, period="30d" if kind == "intraday" else "2y"))
    exclude = set(exclude or [])
    segments = [s for s in segments if s in ("STOCK", "STOCK_FUT")]
    if not segments:
        return []
    jobs = []
    seen = {s for _, s in exclude}      # aaj jis naam par call ho chuki, kisi segment mein dobara nahi
    for seg, names in (("STOCK_FUT", scanner.FNO_STOCKS), ("STOCK", scanner.CASH_STOCKS)):
        if seg not in segments:
            continue
        for s in names:
            if s in seen:
                continue
            seen.add(s)
            jobs.append((seg, s))
    if not jobs:
        return []
    tickers = sorted({f"{s}.NS" for _, s in jobs} | {scanner.MARKET_TICKER})
    data = fetch(tickers, "intraday")
    daily_data = fetch(sorted(set(tickers) | {f"{s}.NS" for s in scanner.NIFTY50}), "swing")

    mk = scanner._frame(data, scanner.MARKET_TICKER)
    mkd = scanner._frame(daily_data, scanner.MARKET_TICKER)
    b15 = _closed15(mk, now)["Close"] if mk is not None else None
    bd = _daily_upto_prev(mkd, now)["Close"] if mkd is not None else None
    br = breadth200(daily_data, now)
    log(f"v2 scan: {len(jobs)} stocks, breadth200 {None if br is None else round(br, 1)}%")

    found = []
    for seg, s in jobs:
        df = scanner._frame(data, f"{s}.NS")
        dd = scanner._frame(daily_data, f"{s}.NS")
        if df is None or dd is None:
            continue
        try:
            c, why = evaluate(s, seg, df, dd, b15, bd, now, br, opts)
        except Exception as e:      # ek share ki gadbad poora scan na roke
            c, why = None, f"error {type(e).__name__}: {e}"
        if c is None:
            log(f"[v2 skip] {s}: {why}")
            continue
        log(f"[v2 pass] {s} {seg} {c['side']} {why}")
        found.append(c)
    found.sort(key=lambda c: c["score"], reverse=True)
    o = dict(DEFAULT_OPTS, **(opts or {}))
    if o.get("check_news", True):
        found = news_deals_filter(found, now, log)
    return found[:max_calls]


# ---------------- News, deals, announcements, events ----------------
def _mod(name):
    try:
        return __import__(name)
    except Exception as e:          # module na chale to chart wali call rukti nahi, log mein dikhta hai
        print(f"[warn] {name} load nahi hua: {e}")
        return None


def news_deals_filter(calls, now, log=print):
    """Chart se pass hui har call par: results/board meeting, bulk/block deals, announcements, news.
    Call ki ulti disha mein kuch mila -> call nahi. Saath mein mila -> ranking mein upar."""
    ev, nw = _mod("stock_events"), _mod("stock_news")
    for m in (ev, nw):
        if m is not None:
            try:
                m.prefetch(now)
            except Exception as e:
                log(f"[warn] prefetch {m.__name__}: {e}")
    out = []
    for c in calls:
        reasons, support, blocked = [], 0, False
        for m in (ev, nw):
            if m is None:
                continue
            try:
                r = m.check(c["name"], c["side"], now)
            except Exception as e:
                log(f"[warn] {m.__name__} {c['name']}: {e}")
                continue
            reasons += r.get("reasons", [])[:3]
            support += int(r.get("support", 0) or 0)
            blocked = blocked or bool(r.get("block"))
        if blocked:
            log(f"[v2 news-block] {c['name']} {c['side']}: " + " | ".join(reasons))
            continue
        c["news_support"] = support
        c["news"] = reasons
        if reasons:
            log(f"[v2 news] {c['name']} {c['side']} support {support}: " + " | ".join(reasons))
        out.append(c)
    # Jis call ke saath deal/news bhi hai wo pehle (phir chart score)
    out.sort(key=lambda c: (min(c.get("news_support", 0), 3), c["score"]), reverse=True)
    return out
