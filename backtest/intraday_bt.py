"""
Intraday backtest: PURANA live scanner (calls.py) vs engine_v2 ke variants, asli data par.
Maqsad: engine_v2 ko live karna hai ya nahi, ye faisla data se ho.

Universe: calls.FNO_STOCKS -> STOCK_FUT, calls.CASH_STOCKS -> STOCK (dono mein ho to sirf STOCK_FUT).
Data: yfinance 15-min (period 60d, Yahoo isse purana nahi deta) + daily (2y), saath mein ^NSEI.

Variants (har ek results ki ek row):
  OLD               = abhi ka live scanner: calls.score_signal -> calls.confirm -> calls.make_plan
  V2                = engine_v2.evaluate defaults
  V2_LONG_ONLY      = allow_short False
  V2_NO_RS          = require_rs False
  V2_NO_FIRSTCANDLE = skip_first_candle False
  V2_GRADE_B        = min_grade ("A+", "A", "B")

==================================== ASSUMPTIONS (dhyan se padhein) ====================================
A1. Round-trip kharcha (brokerage + STT + exchange + GST + stamp + slippage ka andaza), har trade ke
    % P&L se ghataya jaata hai:  STOCK_FUT 0.05%,  STOCK (cash intraday) 0.12%.   -> COST_PCT
A2. Exit: user poori quantity pehle terminal event par kaat-ta hai: SL / cost (T1 ke baad SL entry par) /
    T2 / square-off. Doosra hisaab "50% T1 par book": T1 lage to aadha T1 par, baaki aadha usi terminal
    event par. Dono net-of-cost report hote hain.
A3. Fill price = level khud (SL, entry, T1, T2), jaise live.py ka message dikhata hai. Gap se SL ke paar
    khulne par asli fill isse kharab hoga (yahan nahi gina). Square-off = SQUARE_OFF (15:15) wali candle
    se pehle ki aakhri 15-min candle (15:00-15:15) ka close.
A4. Ek 15-min candle ke andar SL pehle check hota hai (conservative), phir T1, phir T2 (live.py track()
    jaisa). T1 wali candle mein hi SL entry par shift hota hai par usi candle mein dobara check nahi.
A5. entry_now False (sirf engine_v2): signal candle ke baad high>=entry (BUY) / low<=entry (SELL) hona
    chahiye; jis candle mein trigger hua usme SL/target check nahi (live track() jaisa). Square-off tak
    trigger na ho to "expired" (koi trade nahi). OLD mein entry = CMP, turant trigger.
A6. Scan time = har 15-min candle close + 2 min (live loop jaisa), segment ki WINDOWS (live.py) ke andar.
    Signal sirf closed candles par (index + 15 min <= now). Daily data sirf pichhle session tak.
A7. Caps sab variants par same: MAX_PER_SCAN, MAX_CALLS_PER_DAY, MAX_PER_SEGMENT_DAY (live.py),
    har scan mein ek segment se max 2, aur calls.py ka correlation filter (_correlated_peer, MAX_CORR)
    khuli calls + isi scan ki chuni calls ke saath. Index options / commodity yahan nahi hain, isliye
    din ka 12 calls wala cap sirf stocks se bharta hai (live mein index calls bhi isi cap mein hoti hain).
A8. OLD ko 15-min data ke pichhle 10 session (live calls.download "10d" jaisa) milte hain; correlation bhi
    isi 10 session data par. engine_v2 ko pichhle --v2-days (default 20) session milte hain (engine
    khud aakhri 400 bars leta hai); daily 2 saal.
A9. Pehle --v2-days session sirf warm-up hain (history poori ho), simulation unke baad ke dinon par.
=========================================================================================================

CLI:
  python backtest/intraday_bt.py --shard 0 --shards 12          # ek shard: candidates -> backtest/out/shard_0.pkl
  python backtest/intraday_bt.py --aggregate                    # saare shards -> caps -> trades -> results
  python backtest/intraday_bt.py --all                          # ek hi machine par sab (shards=1 + aggregate)
  python backtest/intraday_bt.py --synthetic --test             # Yahoo ke bina poori pipeline ka test
Options: --variants OLD,V2   --workers 4   --refresh (cache ignore)   --v2-days 20   --old-days 10
"""
import argparse
import datetime as dt
import glob
import json
import multiprocessing as mp
import os
import pickle
import re
import sys
import time
import traceback
import zlib
from collections import Counter, defaultdict

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.join(ROOT, "tcm"))
import calls as scanner      # noqa: E402

try:
    import live as L         # noqa: E402  (sirf constants; main() nahi chalta)
    MAX_PER_SCAN, MAX_CALLS_PER_DAY = L.MAX_PER_SCAN, L.MAX_CALLS_PER_DAY
    MAX_PER_SEGMENT_DAY, HOT_SCORE = L.MAX_PER_SEGMENT_DAY, L.HOT_SCORE
    WINDOWS, SQUARE_OFF = L.WINDOWS, L.SQUARE_OFF
except Exception as _e:      # live import na ho to live.py ke default
    print(f"[warn] live.py import nahi hua ({_e}); default caps")
    T_ = dt.time
    MAX_PER_SCAN, MAX_CALLS_PER_DAY, MAX_PER_SEGMENT_DAY, HOT_SCORE = 3, 12, 4, 85.0
    WINDOWS = {"STOCK": (T_(9, 31), T_(14, 45)), "STOCK_FUT": (T_(9, 31), T_(14, 45))}
    SQUARE_OFF = {"STOCK": T_(15, 15), "STOCK_FUT": T_(15, 15)}

try:
    import engine_v2 as E    # noqa: E402
except Exception as _e:
    E = None
    print(f"[warn] engine_v2 import nahi hua ({type(_e).__name__}: {_e}); V2 variants skip honge")

IST = scanner.IST
BAR = pd.Timedelta(minutes=15)
OUT = os.path.join(HERE, "out")
SEGS = ("STOCK", "STOCK_FUT")
MAX_PER_SEGMENT_SCAN = 2                      # live.scan -> hot_calls(max_per_segment=2)
COST_PCT = {"STOCK_FUT": 0.05, "STOCK": 0.12}  # ASSUMPTION A1
SCAN_DELAY = pd.Timedelta(minutes=2)           # ASSUMPTION A6

VARIANTS = {
    "OLD": None,
    "V2": {},
    "V2_LONG_ONLY": {"allow_short": False},
    "V2_NO_RS": {"require_rs": False},
    "V2_NO_FIRSTCANDLE": {"skip_first_candle": False},
    "V2_GRADE_B": {"min_grade": ("A+", "A", "B")},
}


def log(msg):
    print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


# ================================================================ universe
def universe():
    """[(segment, name)] — ek naam ek hi segment mein (F&O wala STOCK_FUT)."""
    fut = list(dict.fromkeys(scanner.FNO_STOCKS))
    fs = set(fut)
    cash = [s for s in dict.fromkeys(scanner.CASH_STOCKS) if s not in fs]
    return [("STOCK_FUT", s) for s in fut] + [("STOCK", s) for s in cash]


def shard_items(items, i, n):
    return items[i::n]


# ================================================================ data
def _clean15(df):
    df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Open", "High", "Low", "Close"])
    idx = df.index
    idx = idx.tz_localize(IST) if idx.tz is None else idx.tz_convert(IST)
    df = df.set_axis(idx)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    t = df.index.time
    return df[(t >= dt.time(9, 15)) & (t <= dt.time(15, 15))]   # sirf NSE session candles


def _clean1d(df):
    df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Open", "High", "Low", "Close"])
    idx = df.index
    if idx.tz is not None:
        idx = idx.tz_convert(IST).tz_localize(None)
    df = df.set_axis(pd.DatetimeIndex(idx).normalize())
    return df[~df.index.duplicated(keep="last")].sort_index()


def yf_download(tickers, period, interval, chunk=25):
    """{ticker: DataFrame}. Chhote batch, 3 koshish; jo na mile wo akele dobara."""
    import yfinance as yf
    out = {}
    tickers = sorted(set(tickers))

    def grab(batch):
        for attempt in range(3):
            try:
                d = yf.download(batch, period=period, interval=interval, group_by="ticker",
                                progress=False, auto_adjust=False, threads=True)
                got = {}
                for t in batch:
                    f = scanner._frame(d, t) if len(batch) > 1 or isinstance(d.columns, pd.MultiIndex) else d
                    if f is not None and len(f):
                        got[t] = f
                return got
            except Exception as e:
                log(f"[warn] download {interval} fail ({attempt + 1}): {e}")
                time.sleep(5 * (attempt + 1))
        return {}

    for k in range(0, len(tickers), chunk):
        out.update(grab(tickers[k:k + chunk]))
    for t in [t for t in tickers if t not in out]:
        out.update(grab([t]))
    miss = [t for t in tickers if t not in out]
    if miss:
        log(f"[warn] {interval} data nahi mila: {', '.join(miss)}")
    return out


def load_real(tickers15, tickers1d, cache, refresh=False):
    if cache and os.path.exists(cache) and not refresh:
        with open(cache, "rb") as f:
            d = pickle.load(f)
        if set(tickers15) <= set(d["want15"]) and set(tickers1d) <= set(d["want1d"]):
            log(f"cache se data: {cache}")
            return d["d15"], d["d1"]
    raw15 = yf_download(tickers15, "60d", "15m")
    raw1 = yf_download(tickers1d, "2y", "1d")
    d15 = {t: _clean15(f) for t, f in raw15.items()}
    d1 = {t: _clean1d(f) for t, f in raw1.items()}
    if cache:
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "wb") as f:
            pickle.dump({"want15": sorted(tickers15), "want1d": sorted(tickers1d), "d15": d15, "d1": d1}, f)
    return d15, d1


# ---------------- synthetic (sirf pipeline test, trading ke liye nahi) ----------------
SYN_NAMES = [("STOCK_FUT", "ABB"), ("STOCK_FUT", "BHEL"), ("STOCK_FUT", "DLF"),
             ("STOCK", "RELIANCE"), ("STOCK", "ITC"), ("STOCK", "SBIN")]
SYN_END = dt.date(2026, 11, 27)
SYN_SESSIONS15 = 22
SYN_DAILY = 500


def _syn_series(name, nifty=None):
    """Ek ticker ka nakli daily (500 din) + 15-min (aakhri 22 din) data, naam se fixed seed."""
    rng = np.random.default_rng(zlib.crc32(name.encode()))
    days = pd.bdate_range(end=pd.Timestamp(SYN_END), periods=SYN_DAILY)
    is_idx = name.startswith("^")
    p0 = 24000.0 if is_idx else float(rng.uniform(150, 3000))
    dvol = 0.009 if is_idx else 0.017
    n_old = SYN_DAILY - SYN_SESSIONS15
    # daily: regime drift wala random walk
    drift = np.repeat(rng.choice([-1, 0, 1], size=n_old // 20 + 1) * dvol * 0.15, 20)[:n_old]
    r = drift + rng.normal(0, dvol, n_old)
    if nifty is not None:
        r = r + 0.8 * nifty["dret"][:n_old]
    close = p0 * np.exp(np.cumsum(r))
    op = close * np.exp(rng.normal(0, dvol * 0.3, n_old))
    hi = np.maximum(op, close) * (1 + np.abs(rng.normal(0, dvol * 0.5, n_old)))
    lo = np.minimum(op, close) * (1 - np.abs(rng.normal(0, dvol * 0.5, n_old)))
    vol = (0 if is_idx else 1) * rng.lognormal(13, 0.4, n_old)
    daily = pd.DataFrame({"Open": op, "High": hi, "Low": lo, "Close": close, "Volume": vol}, index=days[:n_old])

    # 15-min: har din 25 candles (9:15..15:15), din ka trend + U-shape volume, move par volume spike
    bars, last = [], float(close[-1])
    bsig = dvol / 5
    u = np.array([2.2, 1.6, 1.3, 1.1, 1.0, .9, .85, .8, .75, .7, .7, .7, .7, .7, .75, .75, .8, .85, .9, .95,
                  1.0, 1.1, 1.2, 1.4, 1.8])
    nret = []
    for k, d in enumerate(days[n_old:]):
        trend = rng.choice([-1, 0, 0, 1]) * bsig * rng.uniform(0.25, 0.6)
        gap = rng.normal(0, dvol * 0.3)
        price = last * np.exp(gap)
        times = pd.date_range(pd.Timestamp(d).tz_localize(IST) + pd.Timedelta(hours=9, minutes=15),
                              periods=25, freq="15min")
        dr = []
        for j, ts in enumerate(times):
            rr = trend + rng.normal(0, bsig)
            if nifty is not None:
                rr += 0.8 * nifty["bret"][k * 25 + j]
            if rng.random() < 0.06:                       # kabhi-kabhi breakout candle
                rr += np.sign(trend or rng.normal()) * bsig * rng.uniform(1.5, 3)
            o_ = price
            c_ = price * np.exp(rr)
            h_ = max(o_, c_) * (1 + abs(rng.normal(0, bsig * 0.4)))
            l_ = min(o_, c_) * (1 - abs(rng.normal(0, bsig * 0.4)))
            v_ = 0.0 if is_idx else float(1e5 * u[j] * rng.lognormal(0, 0.25) * (1 + 1.5 * min(abs(rr) / bsig, 3)))
            bars.append((ts, o_, h_, l_, c_, v_))
            dr.append(rr)
            price = c_
        nret.extend(dr)
        last = price
    d15 = pd.DataFrame(bars, columns=["ts", "Open", "High", "Low", "Close", "Volume"]).set_index("ts")
    # in dinon ka daily, 15-min se hi (dono mel khayein)
    g = d15.groupby(d15.index.date)
    dd = pd.DataFrame({"Open": g["Open"].first(), "High": g["High"].max(), "Low": g["Low"].min(),
                       "Close": g["Close"].last(), "Volume": g["Volume"].sum()})
    dd.index = pd.DatetimeIndex(pd.to_datetime(dd.index))
    daily = pd.concat([daily, dd])
    return d15, daily, {"dret": r, "bret": np.array(nret)}


def load_synthetic(names):
    d15n, d1n, nf = _syn_series("^NSEI")
    d15, d1 = {"^NSEI": d15n}, {"^NSEI": d1n}
    for _, s in names:
        a, b, _ = _syn_series(s, nf)
        d15[f"{s}.NS"], d1[f"{s}.NS"] = a, b
    return d15, d1


# ================================================================ helpers
def scan_times(day, seg):
    """Live loop: har 15-min slot + 2 min, agar segment ki window ke andar ho."""
    a, b = WINDOWS[seg]
    out = []
    t0 = pd.Timestamp(dt.datetime.combine(day, dt.time(9, 15)), tz=IST)
    for k in range(0, 25):
        now = t0 + k * BAR + SCAN_DELAY
        if a <= now.time() <= b:
            out.append(now)
    return out


def all_scan_times(day):
    return sorted({t for s in SEGS for t in scan_times(day, s)})


def last_sessions(df, day, n):
    """df (15-min) ke wo rows jo `day` tak ke aakhri n session mein hain (day shaamil)."""
    dates = np.array(df.index.date)
    uniq = sorted(set(dates[dates <= day]))
    keep = set(uniq[-n:])
    return df[np.isin(dates, list(keep))]


def sim_days(d15, v2_days):
    """Nifty ke 15-min dates mein se warm-up ke baad wale din."""
    ref = d15.get(scanner.MARKET_TICKER)
    if ref is None or not len(ref):
        ref = max(d15.values(), key=len)
    dates = sorted(set(ref.index.date))
    return dates[v2_days - 1:] if len(dates) >= v2_days else []


# ================================================================ OLD scanner (exact live copy)
def old_eval(seg, name, ticker, df_closed, daily_prev, now, hot_score=HOT_SCORE):
    """calls.hot_calls ke consider() jaisa: score_signal -> confirm -> make_plan. Return (call, wajah)."""
    if not len(df_closed):
        return None, "data nahi"
    if not scanner._fresh(df_closed, seg, "intraday", now):
        return None, "aaj ki candle nahi"
    sig = scanner.score_signal(df_closed)
    thr = scanner.SEG_MIN_SCORE.get(seg, max(float(hot_score), scanner.MIN_SCORE))
    if not sig or sig["score"] < thr:
        return None, "score kam / signal nahi"
    tick = scanner.stock_tick(sig["last"])
    ok, why = scanner.confirm(sig, seg, "intraday", df_closed, daily_prev, None, None)
    if not ok:
        return None, why
    plan = scanner.make_plan(sig, "intraday", tick, scanner.MIN_RISK_PCT.get(seg, 0.0), (1.5, 3.0))
    call = {"segment": seg, "name": name, "side": sig["side"], "score": sig["score"], "tick": tick,
            "ticker": ticker, "entry_now": True, "grade": "", "setup": "old_template", **plan}
    return call, "ok"


# ================================================================ shard work
_G = {}   # fork workers ke liye data


def _work_stock(item):
    """Ek stock: saare sim din x scan times x variants. Return (candidates, reasons, errors, n_eval, secs)."""
    seg, name = item
    G = _G
    ticker = f"{name}.NS"
    d15, d1 = G["d15"].get(ticker), G["d1"].get(ticker)
    cands, reasons, errors = [], Counter(), Counter()
    n_eval, t0 = 0, time.time()
    if d15 is None or d1 is None or not len(d15) or not len(d1):
        reasons[("ALL", "data nahi mila")] += 1
        return cands, reasons, errors, 0, 0.0
    nifty15, nifty1 = G["d15"].get(scanner.MARKET_TICKER), G["d1"].get(scanner.MARKET_TICKER)
    variants = G["variants"]
    v2v = [v for v in variants if v != "OLD"]
    for day in G["days"]:
        times = scan_times(day, seg)
        if not times:
            continue
        w_old = last_sessions(d15, day, G["old_days"])
        w_v2 = last_sessions(d15, day, G["v2_days"])
        b_v2 = last_sessions(nifty15, day, G["v2_days"])["Close"] if nifty15 is not None else None
        daily_prev = d1[d1.index.date < day]
        bd_prev = nifty1[nifty1.index.date < day]["Close"] if nifty1 is not None else None
        br = G["breadth"].get(day)
        end_old = w_old.index + BAR
        end_v2 = w_v2.index + BAR
        end_b = b_v2.index + BAR if b_v2 is not None else None
        for now in times:
            if "OLD" in variants:
                df = w_old[end_old <= now]
                try:
                    c, why = old_eval(seg, name, ticker, df, daily_prev, now)
                except Exception as e:
                    c, why = None, f"error {type(e).__name__}"
                    errors[("OLD", f"{type(e).__name__}: {e}"[:120])] += 1
                n_eval += 1
                if c:
                    c.update(variant="OLD", now=now, day=day, bar_ts=df.index[-1])
                    cands.append(c)
                else:
                    reasons[("OLD", _short_reason(why))] += 1
            if v2v and E is not None:
                df = w_v2[end_v2 <= now]
                bb = b_v2[end_b <= now] if b_v2 is not None else None
                for v in v2v:
                    try:
                        c, why = E.evaluate(name, seg, df, daily_prev, bb, bd_prev, now.to_pydatetime(), br,
                                            VARIANTS[v])
                    except Exception as e:
                        c, why = None, f"error {type(e).__name__}"
                        errors[(v, f"{type(e).__name__}: {e}"[:120])] += 1
                    n_eval += 1
                    if c:
                        c = dict(c)
                        c.pop("why", None)
                        c.pop("expiry", None)
                        c.update(variant=v, now=now, day=day, bar_ts=df.index[-1], ticker=ticker)
                        cands.append(c)
                    else:
                        reasons[(v, _short_reason(why))] += 1
    return cands, reasons, errors, n_eval, time.time() - t0


def _short_reason(why):
    """Reason ko group karne layak chhota karo (numbers hatao)."""
    w = re.sub(r"(?<![\w])[-+]?\d+(?:[.:]\d+)?%?(?![\w-])", "#", str(why).split("(")[0])
    return " ".join(w.split())[:60]


def compute_breadth(d1, days):
    """Har sim din ka breadth200 (Nifty 50, pichhle session ke close par)."""
    tick50 = [f"{s}.NS" for s in scanner.NIFTY50]
    out = {}
    for day in days:
        now = dt.datetime.combine(day, dt.time(9, 30), tzinfo=IST)
        if E is not None and hasattr(E, "breadth200"):
            out[day] = E.breadth200(d1, now, tick50)
        else:   # swing_tcm.breadth200 jaisa
            up = n = 0
            for t in tick50:
                f = d1.get(t)
                if f is None:
                    continue
                c = f[f.index.date < day]["Close"]
                if len(c) < 260:
                    continue
                n += 1
                up += int(c.iloc[-1] > c.iloc[-200:].mean())
            out[day] = 100 * up / n if n else None
    return out


def run_shard(i, n, args):
    items = universe() if not args.synthetic else list(SYN_NAMES)
    mine = shard_items(items, i, n)
    variants = [v for v in args.variants if v == "OLD" or E is not None]
    log(f"shard {i}/{n}: {len(mine)} stocks, variants {','.join(variants)}")
    t15 = [f"{s}.NS" for _, s in mine] + [scanner.MARKET_TICKER]
    t1 = t15 + [f"{s}.NS" for s in scanner.NIFTY50]
    if args.synthetic:
        d15, d1 = load_synthetic(SYN_NAMES)
    else:
        cache = os.path.join(args.out_dir, "cache", f"data_{dt.date.today()}_shard{i}of{n}.pkl")
        d15, d1 = load_real(t15, t1, cache, args.refresh)
    days = sim_days(d15, args.v2_days)
    if args.max_days:
        days = days[-args.max_days:]
    log(f"sim din: {len(days)} ({days[0] if days else '-'} .. {days[-1] if days else '-'})")
    br = compute_breadth(d1, days)
    _G.update(d15=d15, d1=d1, days=days, variants=variants, breadth=br,
              old_days=args.old_days, v2_days=args.v2_days)

    cands, reasons, errors, n_eval, secs = [], Counter(), Counter(), 0, 0.0
    t0 = time.time()
    workers = max(1, min(args.workers, len(mine)))
    if workers > 1:
        with mp.get_context("fork").Pool(workers) as pool:
            results = pool.imap_unordered(_work_stock, mine)
            for k, res in enumerate(results, 1):
                c, r, e, ne, s = res
                cands += c; reasons.update(r); errors.update(e); n_eval += ne; secs += s
                if k % 5 == 0 or k == len(mine):
                    log(f"  {k}/{len(mine)} stocks, {len(cands)} candidates, {time.time() - t0:.0f}s")
    else:
        for k, it in enumerate(mine, 1):
            c, r, e, ne, s = _work_stock(it)
            cands += c; reasons.update(r); errors.update(e); n_eval += ne; secs += s
            log(f"  {k}/{len(mine)} {it[1]}: {len(c)} candidates ({s:.1f}s)")

    mine_t = {f"{s}.NS" for _, s in mine}
    out = {
        "meta": {"shard": i, "shards": n, "synthetic": bool(args.synthetic), "stocks": mine,
                 "variants": variants, "days": days, "n_eval": n_eval, "cpu_secs": round(secs, 1),
                 "wall_secs": round(time.time() - t0, 1), "old_days": args.old_days, "v2_days": args.v2_days,
                 "engine_v2": E is not None, "created": dt.datetime.now(IST).isoformat(),
                 "missing": sorted(t for t in mine_t if t not in d15 or t not in d1)},
        "candidates": cands,
        "reasons": dict(reasons),
        "errors": dict(errors),
        "bars15": {t: d15[t][["Open", "High", "Low", "Close"]] for t in mine_t if t in d15},
    }
    os.makedirs(args.out_dir, exist_ok=True)
    path = os.path.join(args.out_dir, f"shard_{i}.pkl")
    with open(path, "wb") as f:
        pickle.dump(out, f)
    log(f"shard {i} done: {len(cands)} candidates, {n_eval} evaluations, {time.time() - t0:.0f}s -> {path}")
    if errors:
        for (v, e), k in Counter(errors).most_common(5):
            log(f"[error] {v}: {e} x{k}")
    return path


# ================================================================ trade simulation (live.py track() jaisa)
def simulate(c, bars):
    """Signal candle ke baad 15-min bars par. Return trade dict."""
    df = bars.get(c["ticker"])
    seg, buy = c["segment"], c["side"] == "BUY"
    sq = SQUARE_OFF.get(seg, dt.time(15, 15))
    day = c["day"]
    sq_ts = pd.Timestamp(dt.datetime.combine(day, sq), tz=IST)
    res = {"status": "expired", "triggered": bool(c.get("entry_now", True)), "t1_hit": False,
           "exit_price": None, "exit_time": sq_ts, "trigger_time": None}
    if res["triggered"]:
        res["trigger_time"] = c["now"]
    if df is None:
        res["status"] = "nodata"
        return res
    after = df[(df.index > c["bar_ts"]) & (df.index + BAR <= sq_ts)]
    entry, sl, t1, t2 = c["entry"], c["sl"], c["t1"], c["t2"]
    status, cur_sl, trig = "open", sl, res["triggered"]
    last_close = None
    for ts, row in after.iterrows():
        hi, lo = float(row["High"]), float(row["Low"])
        last_close = float(row["Close"])
        if not trig:
            if (buy and hi >= entry) or (not buy and lo <= entry):
                trig = True
                res["trigger_time"] = ts
            continue
        if (buy and lo <= cur_sl) or (not buy and hi >= cur_sl):
            status = "cost" if status == "t1" else "sl"
            res.update(status=status, exit_price=cur_sl, exit_time=ts + BAR)
            break
        if status == "open" and ((buy and hi >= t1) or (not buy and lo <= t1)):
            status = "t1"
            cur_sl = entry
            res["t1_hit"] = True
        if status in ("open", "t1") and ((buy and hi >= t2) or (not buy and lo <= t2)):
            status = "t2"
            res["t1_hit"] = True
            res.update(status="t2", exit_price=t2, exit_time=ts + BAR)
            break
    res["triggered"] = trig
    if res["status"] in ("expired", "nodata") and status in ("open", "t1"):
        if trig:
            px = last_close if last_close is not None else float(df[df.index <= c["bar_ts"]]["Close"].iloc[-1])
            res.update(status="squareoff", exit_price=px, exit_time=sq_ts)
        else:
            res.update(status="expired", exit_time=sq_ts)
    return res


def _pct(c, px):
    s = 1 if c["side"] == "BUY" else -1
    return s * (px - c["entry"]) / c["entry"] * 100


def trade_row(c, r):
    row = {k: c.get(k) for k in ("variant", "day", "now", "segment", "name", "side", "score", "grade",
                                 "setup", "entry_now", "entry", "sl", "t1", "t2")}
    row["now"] = c["now"].strftime("%Y-%m-%d %H:%M")
    row["day"] = str(c["day"])
    row.update(status=r["status"], triggered=r["triggered"], t1_hit=r["t1_hit"],
               trigger_time=r["trigger_time"].strftime("%H:%M") if r["trigger_time"] is not None else "",
               exit_time=r["exit_time"].strftime("%H:%M") if r["exit_time"] is not None else "",
               exit_price=r["exit_price"])
    cost = COST_PCT.get(c["segment"], 0.1)
    risk_pts = abs(c["entry"] - c["sl"])
    risk_pct = risk_pts / c["entry"] * 100 if c["entry"] else 0
    row["risk_pct"] = round(risk_pct, 3)
    if r["triggered"] and r["exit_price"] is not None:
        g = _pct(c, r["exit_price"])
        alt = 0.5 * _pct(c, c["t1"]) + 0.5 * g if r["t1_hit"] else g
        row.update(gross_pct=round(g, 4), R=round(g / risk_pct, 3) if risk_pct else 0.0,
                   cost_pct=cost, net_pct=round(g - cost, 4),
                   R_net=round((g - cost) / risk_pct, 3) if risk_pct else 0.0,
                   net_pct_alt50=round(alt - cost, 4))
    else:
        row.update(gross_pct=None, R=None, cost_pct=0.0, net_pct=None, R_net=None, net_pct_alt50=None)
    return row


# ================================================================ aggregate (live caps, time order)
class _CorrData:
    """calls._correlated_peer ke liye `data[ticker]`: sirf `now` tak closed candles, pichhle old_days session."""

    def __init__(self, bars, old_days):
        self.bars, self.old_days, self.now, self._c = bars, old_days, None, {}

    def at(self, now):
        if now != self.now:
            self.now, self._c = now, {}
        return self

    def __getitem__(self, t):
        if t not in self._c:
            df = self.bars[t]            # KeyError -> _frame None deta hai
            df = last_sessions(df, self.now.date(), self.old_days)
            self._c[t] = df[df.index + BAR <= self.now]
        return self._c[t]


def _sort_key(order):
    seg_rank = {"STOCK": 0, "STOCK_FUT": 1}     # hot_calls mein STOCK pehle consider hote hain
    return lambda c: (-float(c["score"]), seg_rank.get(c["segment"], 9), order.get(c["name"], 9999))


def pick_variant(v, cands, bars, days, old_days):
    """Ek variant: har din, har scan time par live.scan + hot_calls jaisa chunav. Return trade rows."""
    by_time = defaultdict(list)
    for c in cands:
        by_time[c["now"]].append(c)
    order = {s: k for k, (_, s) in enumerate(universe())}
    key = _sort_key(order)
    corr = _CorrData(bars, old_days)
    rows, skipped_corr = [], 0
    for day in days:
        day_calls = []          # (call, result)
        per_seg = Counter()
        for now in all_scan_times(day):
            if len(day_calls) >= MAX_CALLS_PER_DAY:
                break
            segs = [s for s in SEGS if per_seg[s] < MAX_PER_SEGMENT_DAY
                    and WINDOWS[s][0] <= now.time() <= WINDOWS[s][1]]
            if not segs:
                continue
            exclude = {(c["segment"], c["name"]) for c, _ in day_calls}
            found = [c for c in by_time.get(now, []) if c["segment"] in segs
                     and (c["segment"], c["name"]) not in exclude]
            if not found:
                continue
            found.sort(key=key)
            held = [c for c, r in day_calls if r["exit_time"] > now and c["segment"] in SEGS]
            data = corr.at(now)
            picked, per = [], Counter()
            for c in found:
                if per[c["segment"]] >= MAX_PER_SEGMENT_SCAN:
                    continue
                peers = [(h["ticker"], h["side"]) for h in held] + [(p["ticker"], p["side"]) for p in picked]
                if scanner._correlated_peer(data, c, peers):
                    skipped_corr += 1
                    continue
                per[c["segment"]] += 1
                picked.append(c)
                if len(picked) >= MAX_PER_SCAN:
                    break
            for c in picked:
                if len(day_calls) >= MAX_CALLS_PER_DAY:
                    break
                if per_seg[c["segment"]] >= MAX_PER_SEGMENT_DAY:
                    continue
                r = simulate(c, bars)
                day_calls.append((c, r))
                per_seg[c["segment"]] += 1
                rows.append(trade_row(c, r))
    return rows, skipped_corr


def metrics(rows, n_days):
    trig = [r for r in rows if r["triggered"] and r["net_pct"] is not None]
    nt = len(trig)
    st = Counter(r["status"] for r in trig)
    net = [r["net_pct"] for r in trig]
    pos, neg = sum(x for x in net if x > 0), -sum(x for x in net if x < 0)
    streak = best = 0
    for r in sorted(trig, key=lambda r: (r["now"], r["name"])):
        streak = streak + 1 if r["net_pct"] < 0 else 0
        best = max(best, streak)
    f = lambda x, k=4: round(float(x), k)
    rate = lambda k: f(k / nt * 100, 1) if nt else None
    return {
        "calls": len(rows), "triggered": nt, "expired": len(rows) - nt,
        "win_rate": rate(sum(r["t1_hit"] for r in trig)), "t2_rate": rate(st["t2"]),
        "sl_rate": rate(st["sl"]), "cost_rate": rate(st["cost"]), "squareoff_rate": rate(st["squareoff"]),
        "avg_R": f(np.mean([r["R"] for r in trig]), 3) if nt else None,
        "avg_R_net": f(np.mean([r["R_net"] for r in trig]), 3) if nt else None,
        "total_net_pct": f(sum(net), 3), "avg_net_pct": f(np.mean(net), 4) if nt else None,
        "total_net_pct_alt50": f(sum(r["net_pct_alt50"] for r in trig), 3),
        "avg_net_pct_alt50": f(np.mean([r["net_pct_alt50"] for r in trig]), 4) if nt else None,
        "profit_factor": (f(pos / neg, 2) if neg > 0 else (None if pos == 0 else float("inf"))),
        "max_losing_streak": best,
        "calls_per_day": f(len(rows) / n_days, 2) if n_days else None,
    }


def _fmt(x, pct=False):
    if x is None:
        return "-"
    if isinstance(x, float) and np.isinf(x):
        return "inf"
    if isinstance(x, float):
        return f"{x:+.3f}" if pct else f"{x:g}"
    return str(x)


def verdict(v, m, old):
    nt = m["triggered"]
    if nt == 0:
        return f"**{v}**: koi trade trigger nahi hua — is variant par koi faisla nahi ho sakta."
    avg, pf = m["avg_net_pct"], m["profit_factor"]
    pf_v = pf if pf is not None else 0
    if avg > 0 and pf_v >= 1.2:
        s = "kharche ke baad faayde mein, edge dikh raha hai"
    elif avg > 0:
        s = "kharche ke baad halka faayda, edge kamzor hai"
    else:
        s = "kharche ke baad nuksaan mein — is roop mein live ke laayak nahi"
    txt = (f"**{v}**: {nt} trades, avg {avg:+.3f}%/trade net, PF {_fmt(pf)}, win (T1) {m['win_rate']}% — {s}.")
    if old is not None and v != "OLD" and old["triggered"]:
        d = m["total_net_pct"] - old["total_net_pct"]
        txt += (f" OLD se {'behtar' if d > 0 else 'kamzor'} (kul net {d:+.2f}% "
                f"{'zyada' if d > 0 else 'kam'}; OLD avg {old['avg_net_pct']:+.3f}%/trade).")
    if nt < 30:
        txt += " Sample chhota hai (<30 trades), faisla sambhal kar."
    return txt


COLS = [("calls", "Calls"), ("triggered", "Trig"), ("win_rate", "Win% (T1)"), ("t2_rate", "T2%"),
        ("sl_rate", "SL%"), ("cost_rate", "Cost%"), ("squareoff_rate", "SqOff%"), ("avg_R", "Avg R"),
        ("avg_R_net", "Avg R net"), ("total_net_pct", "Total net %"), ("avg_net_pct", "Avg net %"),
        ("avg_net_pct_alt50", "Avg net % (50% T1)"), ("profit_factor", "PF"),
        ("max_losing_streak", "Max loss streak"), ("calls_per_day", "Calls/day")]
PCTCOLS = {"total_net_pct", "avg_net_pct", "avg_net_pct_alt50"}


def _table(rows_by_label):
    head = "| Variant | " + " | ".join(h for _, h in COLS) + " |"
    sep = "|" + "---|" * (len(COLS) + 1)
    lines = [head, sep]
    for label, m in rows_by_label:
        lines.append(f"| {label} | " + " | ".join(_fmt(m.get(k), k in PCTCOLS) for k, _ in COLS) + " |")
    return "\n".join(lines)


def run_aggregate(args):
    paths = sorted(glob.glob(os.path.join(args.out_dir, "shard_*.pkl")))
    if not paths:
        sys.exit(f"koi shard file nahi mili: {args.out_dir}/shard_*.pkl")
    shards = []
    for p in paths:
        with open(p, "rb") as f:
            shards.append(pickle.load(f))
    # Sirf sabse naye run ke shards (purani alag --shards wali files ignore, delete nahi)
    newest = max(shards, key=lambda s: s["meta"]["created"])["meta"]
    n, syn = newest["shards"], newest["synthetic"]
    shards = [s for s in shards if s["meta"]["shards"] == n and s["meta"]["synthetic"] == syn
              and s["meta"]["shard"] < n]
    metas = [s["meta"] for s in shards]
    have = sorted(m["shard"] for m in metas)
    missing_shards = sorted(set(range(n)) - set(have))
    if missing_shards:
        log(f"[warn] ye shards nahi mile: {missing_shards} — results adhoore universe par")
    synthetic = any(m["synthetic"] for m in metas)
    days = sorted(set(d for m in metas for d in m["days"]))
    variants = [v for v in VARIANTS if any(v in m["variants"] for m in metas) and v in args.variants]
    bars, cands, reasons, errors = {}, defaultdict(list), Counter(), Counter()
    for s in shards:
        bars.update(s["bars15"])
        for c in s["candidates"]:
            cands[c["variant"]].append(c)
        reasons.update(s["reasons"])
        errors.update(s["errors"])
    n_stocks = sum(len(m["stocks"]) for m in metas)
    log(f"aggregate: {len(paths)} shards, {n_stocks} stocks, {len(days)} din, variants {variants}")

    results, all_rows = {}, {}
    for v in variants:
        rows, sk = pick_variant(v, cands[v], bars, days, metas[0]["old_days"])
        all_rows[v] = rows
        split = {"ALL": rows}
        for side in ("BUY", "SELL"):
            split[side] = [r for r in rows if r["side"] == side]
        for seg in SEGS:
            split[seg] = [r for r in rows if r["segment"] == seg]
        results[v] = {k: metrics(rr, len(days)) for k, rr in split.items()}
        results[v]["ALL"]["candidates"] = len(cands[v])
        results[v]["ALL"]["skipped_corr"] = sk
        log(f"  {v}: {len(cands[v])} candidates -> {len(rows)} calls, "
            f"{results[v]['ALL']['triggered']} triggered, total net {results[v]['ALL']['total_net_pct']}%")

    rdir = args.results_dir or (os.path.join(OUT, "synthetic_results") if synthetic else HERE)
    os.makedirs(rdir, exist_ok=True)
    cols = ["variant", "day", "now", "segment", "name", "side", "score", "grade", "setup", "entry_now",
            "entry", "sl", "t1", "t2", "risk_pct", "status", "triggered", "t1_hit", "trigger_time",
            "exit_time", "exit_price", "gross_pct", "R", "cost_pct", "net_pct", "R_net", "net_pct_alt50"]
    for v, rows in all_rows.items():
        pd.DataFrame(rows, columns=cols).to_csv(os.path.join(rdir, f"trades_{v}.csv"), index=False)

    info = {
        "generated": dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"),
        "synthetic": synthetic, "days": [str(d) for d in days], "n_days": len(days),
        "stocks": n_stocks, "shards_found": have, "shards_missing": missing_shards,
        "missing_tickers": sorted(t for m in metas for t in m.get("missing", [])),
        "engine_v2": all(m["engine_v2"] for m in metas),
        "caps": {"MAX_PER_SCAN": MAX_PER_SCAN, "MAX_CALLS_PER_DAY": MAX_CALLS_PER_DAY,
                 "MAX_PER_SEGMENT_DAY": MAX_PER_SEGMENT_DAY, "MAX_PER_SEGMENT_SCAN": MAX_PER_SEGMENT_SCAN,
                 "MAX_CORR": scanner.MAX_CORR, "HOT_SCORE": HOT_SCORE},
        "cost_pct": COST_PCT, "old_days": metas[0]["old_days"], "v2_days": metas[0]["v2_days"],
        "evaluations": sum(m["n_eval"] for m in metas), "cpu_secs": round(sum(m["cpu_secs"] for m in metas)),
    }
    top_reasons = {}
    for v in variants:
        rr = Counter({k[1]: c for k, c in reasons.items() if k[0] == v})
        top_reasons[v] = rr.most_common(8)
    err = {f"{k[0]}: {k[1]}": c for k, c in Counter(errors).most_common(20)}
    with open(os.path.join(rdir, "results.json"), "w", encoding="utf-8") as f:
        json.dump({"info": info, "results": results, "top_reject_reasons": top_reasons, "errors": err},
                  f, indent=1, default=str)

    old = results.get("OLD", {}).get("ALL")
    md = ["# Intraday backtest: OLD scanner vs engine_v2", ""]
    if synthetic:
        md += ["> **SYNTHETIC DATA** — ye sirf pipeline ka test hai. In numbers par koi trading faisla nahi.", ""]
    md += [f"Generated: {info['generated']} | Din: {len(days)} "
           f"({days[0] if days else '-'} .. {days[-1] if days else '-'}) | Stocks: {n_stocks} | "
           f"Evaluations: {info['evaluations']}", ""]
    if missing_shards:
        md += [f"> Warning: shards {missing_shards} fail hue — universe adhoora hai.", ""]
    if not info["engine_v2"]:
        md += ["> Warning: engine_v2 import nahi hua, V2 variants nahi chale.", ""]
    md += ["## Overall (net of costs)", "", _table([(v, results[v]["ALL"]) for v in variants]), "",
           "## Verdict", ""]
    md += [f"- {verdict(v, results[v]['ALL'], old)}" for v in variants]
    ranked = [v for v in variants if results[v]["ALL"]["triggered"] >= 30]
    if ranked:
        best = max(ranked, key=lambda v: results[v]["ALL"]["avg_net_pct"])
        md += ["", f"**Sabse achha (>=30 trades wale mein, avg net %/trade se): {best}**"]
    md += ["", "## BUY vs SELL", ""]
    md += [_table([(f"{v} {s}", results[v][s]) for v in variants for s in ("BUY", "SELL")]), ""]
    md += ["## Segment-wise", ""]
    md += [_table([(f"{v} {s}", results[v][s]) for v in variants for s in SEGS]), ""]
    md += ["## Candidates aur filters", "",
           "| Variant | Candidates (caps se pehle) | Corr filter se skip | Calls |", "|---|---|---|---|"]
    md += [f"| {v} | {results[v]['ALL']['candidates']} | {results[v]['ALL']['skipped_corr']} | "
           f"{results[v]['ALL']['calls']} |" for v in variants]
    md += ["", "Top reject wajah (har variant):", ""]
    for v in variants:
        md += [f"- {v}: " + "; ".join(f"{w} ({c})" for w, c in top_reasons[v][:5])]
    if err:
        md += ["", "Errors: " + "; ".join(f"{k} x{c}" for k, c in list(err.items())[:5])]
    md += ["", "## Assumptions", "",
           f"- Round-trip kharcha: STOCK_FUT {COST_PCT['STOCK_FUT']}%, STOCK {COST_PCT['STOCK']}% (har trade se ghataya).",
           "- Win% = triggered trades mein T1 hit. SL/Cost/SqOff/T2 % bhi triggered trades par.",
           "- Exit poori quantity pehle terminal event par (SL / cost / T2 / 15:15 square-off); "
           "'50% T1' column: aadha T1 par book.",
           "- Fill = level price (gap slippage nahi gina). Candle ke andar SL pehle (conservative).",
           f"- Caps sab variants par same: {MAX_PER_SCAN}/scan, {MAX_CALLS_PER_DAY}/din, "
           f"{MAX_PER_SEGMENT_DAY}/segment/din, {MAX_PER_SEGMENT_SCAN}/segment/scan, correlation >= {scanner.MAX_CORR} skip.",
           f"- OLD ko {info['old_days']} session ka 15-min data (live jaisa), engine_v2 ko {info['v2_days']}; "
           "pehle itne din warm-up.",
           "- Yahoo 15-min data sirf 60 din ka hota hai: sample chhota hai, faisla trend dekh kar.",
           "- Poori list: backtest/intraday_bt.py ke upar ASSUMPTIONS.", ""]
    with open(os.path.join(rdir, "results.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    log(f"results -> {rdir}/results.md, results.json, trades_*.csv")
    return rdir


# ================================================================ CLI
def main():
    ap = argparse.ArgumentParser(description="OLD intraday scanner vs engine_v2 backtest")
    ap.add_argument("--shard", type=int)
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--aggregate", action="store_true")
    ap.add_argument("--all", action="store_true", help="saare shards (--shards) ek ke baad ek, phir aggregate")
    ap.add_argument("--synthetic", action="store_true", help="nakli data (Yahoo ke bina test)")
    ap.add_argument("--test", action="store_true", help="--synthetic ke saath: 3 shards + aggregate")
    ap.add_argument("--variants", default=",".join(VARIANTS))
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--old-days", type=int, default=10)
    ap.add_argument("--v2-days", type=int, default=20)
    ap.add_argument("--max-days", type=int, default=0, help="sirf aakhri N sim din (0 = sab)")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--results-dir", default=None)
    args = ap.parse_args()
    args.variants = [v.strip() for v in args.variants.split(",") if v.strip()]
    bad = [v for v in args.variants if v not in VARIANTS]
    if bad:
        sys.exit(f"anjaan variant: {bad}")
    if args.synthetic and args.v2_days == 20 and args.old_days == 10:
        args.v2_days = 12            # nakli data mein 22 session hain
    args.out_dir = args.out_dir or (os.path.join(OUT, "synthetic") if args.synthetic else OUT)

    if args.test:
        args.synthetic = True
        n = 3
        for i in range(n):
            run_shard(i, n, args)
        run_aggregate(args)
    elif args.all:
        for i in range(args.shards):
            run_shard(i, args.shards, args)
        run_aggregate(args)
    elif args.aggregate:
        run_aggregate(args)
    elif args.shard is not None:
        if not 0 <= args.shard < args.shards:
            sys.exit("--shard 0..shards-1 hona chahiye")
        run_shard(args.shard, args.shards, args)
    else:
        ap.print_help()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        sys.exit(1)
