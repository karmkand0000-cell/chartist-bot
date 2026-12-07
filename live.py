"""
Live Hot Call Scanner
Market hours mein lagatar chalta hai. Koi fixed time nahi:
  - Har 15-min candle close hone ke ~2 min baad saare active segments scan
  - Hot setup mila -> turant channels par call
  - Har kuch minute mein khuli calls track: Entry trigger, Target 1, Target 2, SL, exit
    -> usi call ke message par reply mein update
  - 3:15 PM par ek baar Swing/BTST scan
  - Ek instrument ki ek din mein ek hi call

Chalane ke tarike:
  GitHub Actions: .github/workflows/live-scanner.yml (RUN_HOURS=5.6, phir agla run)
  Kisi bhi free VM par: RUN_HOURS=0 python live.py   (hamesha chalta rahega)
"""

import os
import json
import time
import subprocess
import datetime as dt
import traceback

import pandas as pd
import yfinance as yf

import bot
import calls as scanner
import swing_tcm
import engine_v2

IST = scanner.IST
STATE_PATH = os.path.join(scanner.HERE, "state", "calls.json")


def _env_f(name, default):
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


RUN_HOURS = _env_f("RUN_HOURS", 5.6)            # 0 = hamesha
TRACK_EVERY_MIN = _env_f("TRACK_EVERY_MIN", 2)
HOT_SCORE = max(_env_f("HOT_SCORE", 85), 85)   # 85 se kam kabhi nahi
MAX_PER_SCAN = int(_env_f("MAX_PER_SCAN", 3))
MAX_CALLS_PER_DAY = int(_env_f("MAX_CALLS_PER_DAY", 12))
MAX_PER_SEGMENT_DAY = int(_env_f("MAX_PER_SEGMENT_DAY", 4))
GIT_COMMIT_STATE = os.getenv("GIT_COMMIT_STATE", "") == "1"
TCM_SWING = os.getenv("TCM_SWING", "1") != "0"     # trade-call-master swing calls (cash stocks)
TCM_SWING_MAX = int(_env_f("TCM_SWING_MAX", 2))
# Naya engine (poora chart analysis: S/R, patterns, structure, candles, RS, daily trend, grade)
# STOCK / STOCK_FUT intraday calls ke liye. Backtest mein purane se behtar ho tabhi "1".
# Switch repo ki settings.json mein (env ENGINE_V2 / ENGINE_V2_OPTS ho to wahi chalega).
def _settings():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


_S = _settings()
ENGINE_V2 = (os.getenv("ENGINE_V2") or ("1" if _S.get("engine_v2") else "0")) == "1"
try:
    ENGINE_V2_OPTS = json.loads(os.getenv("ENGINE_V2_OPTS") or "null") or _S.get("engine_v2_opts") or {}
except ValueError:
    ENGINE_V2_OPTS = _S.get("engine_v2_opts") or {}
V2_SEGMENTS = ("STOCK", "STOCK_FUT")
# Strategy Lab ki jeeti strategy (swing, cash) - backtest/lab_results.json se
LAB_SWING = (os.getenv("LAB_SWING") or ("1" if _S.get("lab_swing") else "0")) == "1"
LAB_OVERRIDE = _S.get("lab_override") or {}
LAB_MAX = int(_S.get("lab_max_calls", 3))

T = dt.time
# Naye intraday calls kis time window mein aayenge
WINDOWS = {
    "INDEX_OPT": (T(9, 31), T(14, 45)),
    "STOCK": (T(9, 31), T(14, 45)),
    "STOCK_FUT": (T(9, 31), T(14, 45)),
    "CURRENCY": (T(9, 31), T(16, 15)),
    "COMMODITY": (T(9, 31), T(22, 45)),
}
# Intraday calls ka square-off time
SQUARE_OFF = {
    "INDEX_OPT": T(15, 15), "STOCK": T(15, 15), "STOCK_FUT": T(15, 15),
    "CURRENCY": T(16, 45), "COMMODITY": T(23, 15),
}
SWING_SEGMENTS = ["INDEX_OPT", "STOCK", "STOCK_FUT", "CURRENCY"]
SWING_TIME = (T(15, 15), T(15, 40))
DAY_END = T(23, 30)


def now_ist():
    return dt.datetime.now(IST)


# Khuli calls ke status. "t2o" = index option ka Target 2 ho gaya, Target 3 baaki.
ACTIVE = ("open", "t1", "t2o")
SWING_ENTRY_SESSIONS = 2   # swing entry trigger ke liye agle 2 poore trading session
_HOL = None


def _holidays():
    global _HOL
    if _HOL is None:
        _HOL = scanner.load_holidays()
    return _HOL


def log(msg):
    print(f"[{now_ist().strftime('%H:%M:%S')}] {msg}", flush=True)


# ---------------- State ----------------
def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"calls": [], "meta": {}}


def save_state(st, note="state update"):
    # 10 din se purani band calls hata do (file chhoti rahe)
    cutoff = (now_ist().date() - dt.timedelta(days=10)).isoformat()
    st["calls"] = [c for c in st["calls"] if c["status"] in ACTIVE or c["date"] >= cutoff]
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1, default=str)
    if GIT_COMMIT_STATE:
        cmds = [
            ["git", "config", "user.name", "market-bot"],
            ["git", "config", "user.email", "market-bot@users.noreply.github.com"],
            ["git", "add", STATE_PATH],
            ["git", "commit", "-m", note],
        ]
        for c in cmds:
            subprocess.run(c, cwd=scanner.HERE, capture_output=True)
        # Rebase mein "theirs" = is run ki apni (sabse nayi) state. Pehle "ours" tha, jisse
        # conflict par remote ki purani state jeet jaati thi aur calls kho jaati thi.
        for attempt in range(3):
            subprocess.run(["git", "pull", "--rebase", "-X", "theirs", "-q", "origin", "main"],
                           cwd=scanner.HERE, capture_output=True)
            r = subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=scanner.HERE,
                               capture_output=True, text=True)
            if r.returncode == 0:
                break
            log(f"[warn] state push fail ({attempt + 1}): {r.stderr.strip()[:200]}")
            time.sleep(5)


def sync_state():
    """Run shuru hote hi main branch ki sabse nayi state lao. Queue mein ruka run purane
    commit par checkout hota hai; uski purani state se band calls dobara band hoti thi
    (duplicate Exit) aur nayi calls (jaise swing) kho jaati thi."""
    if not GIT_COMMIT_STATE:
        return
    r = subprocess.run(["git", "pull", "--rebase", "-q", "origin", "main"], cwd=scanner.HERE,
                       capture_output=True, text=True)
    if r.returncode != 0:
        log(f"[warn] state sync fail: {r.stderr.strip()[:200]}")


# ---------------- Posting ----------------
def post_new_call(st, c, kind, now):
    # Header (brand / HOT CALL / time) kisi call mein nahi; seedha call
    compact = (c["segment"] == "INDEX_OPT" and kind == "intraday") or c.get("source") == "TCM"
    c = dict(c, kind=kind)
    parts = scanner.format_hot([c], bot.esc, numbered=False, heading=not compact)
    ids = bot.send_message(bot.finalize(parts, calls_post=True))
    if not ids:
        log(f"post fail: {c['name']}")
        return
    rec = dict(c)
    rec.update({
        "id": f"{now.date()}|{kind}|{c['segment']}|{c['name']}",
        "date": now.date().isoformat(),
        "created": now.isoformat(),
        "kind": kind,
        "status": "open",
        # intraday entry = CMP; naye engine mein entry level paar hone par hi trigger
        "triggered": (kind == "intraday" and c.get("entry_now", True)) or (kind != "intraday" and c.get("entry_now") is True),
        "cur_sl": c["sl"],
        "last_check": now.isoformat(),
        "msg_ids": ids,
    })
    if isinstance(rec.get("expiry"), dt.date):
        rec["expiry"] = rec["expiry"].isoformat()
    st["calls"].append(rec)
    log(f"CALL posted: {scanner.call_title(rec)} score {c['score']}")


def _fmt(c, x):
    return scanner._p(x, c["tick"])


def _pct(c, price):
    sign = 1 if c["side"] == "BUY" else -1
    return sign * (price - c["entry"]) / c["entry"] * 100


def _lv(c, key=None, spot=None):
    """Update message ke liye level: index option mein premium (mile to), warna spot."""
    if c.get("prem"):
        v = c["prem"].get(key) if key else scanner.prem_round(scanner.prem_from_spot(c, spot))
        return scanner._p(v, .05).replace(".00", ""), v
    v = c[key] if key else spot
    sp = " (spot)" if c["segment"] == "INDEX_OPT" else ""
    return _fmt(c, v) + sp, v


def _move(c, key=None, spot=None):
    """'350 → 380 (+8.57%)' — premium calls mein premium ka %, baaki mein price ka %."""
    e_txt, e_v = _lv(c, "entry")
    x_txt, x_v = _lv(c, key, spot)
    if c.get("prem"):
        pct = (x_v - e_v) / e_v * 100
    else:
        pct = _pct(c, x_v)
    return f"{e_txt} → {x_txt} ({pct:+.2f}%)"


def post_update(c, event, price=None):
    title = bot.esc(scanner.call_title(c))
    e = _lv(c, "entry")[0]
    has_t3 = "t3" in c
    if event == "trigger":
        txt = f"✅ <b>Entry triggered</b> | {title}\n@ {e}"
    elif event == "tdone":
        txt = f"🎯 <b>Target achieved</b> | {title}\n{_move(c, 't1')} ✅ Call complete"
    elif event == "t1":
        txt = f"🎯 <b>Target 1 achieved</b> | {title}\n{_move(c, 't1')}\nSL ko cost {e} par shift karein"
    elif event == "t2" and has_t3:
        txt = (f"🎯🎯 <b>Target 2 achieved</b> | {title}\n{_move(c, 't2')}\n"
               f"SL ko Target 1 ({_lv(c, 't1')[0]}) par shift karein, Target 3 ke liye hold")
    elif event == "t2":
        txt = f"🎯🎯 <b>Target 2 achieved</b> | {title}\n{_move(c, 't2')} ✅ Call complete"
    elif event == "t3":
        txt = f"🎯🎯🎯 <b>Target 3 achieved</b> | {title}\n{_move(c, 't3')} ✅ Call complete"
    elif event == "t2sl":
        txt = (f"🔒 <b>Profit booked</b> | {title}\nTarget 2 ke baad price Target 1 par aaya.\n"
               f"{_move(c, 't1')} ✅ Call complete")
    elif event == "sl":
        txt = f"❌ <b>Stop loss hit</b> | {title}\n{_move(c, 'sl')}"
    elif event == "cost":
        txt = f"⚖️ <b>Cost par exit</b> | {title}\nTarget 1 ke baad price wapas entry {e} par aaya."
    elif event == "exit":
        txt = f"⏹ <b>Exit</b> | {title}\n{_move(c, spot=price)}"
    else:
        return  # trigger na hui call par channel mein koi message nahi (sirf SL / Target dikhte hain)
    bot.send_message(bot.strip_emoji(txt), reply_to=c.get("msg_ids"))
    log(f"UPDATE {event}: {scanner.call_title(c)}")


# ---------------- Tracking ----------------
def fetch_recent(tickers):
    return yf.download(sorted(set(tickers)), period="5d", interval="5m", group_by="ticker",
                       progress=False, auto_adjust=False, threads=True)


def track(st, now):
    active = [c for c in st["calls"] if c["status"] in ACTIVE]
    if not active:
        return False
    data = fetch_recent([c["ticker"] for c in active])
    changed = False
    for c in active:
        df = scanner._frame(data, c["ticker"])
        if df is None:
            continue
        if df.index.tz is None:
            df = df.set_axis(df.index.tz_localize(IST))
        f = c.get("scale", 1.0)
        bars = df[df.index >= pd.Timestamp(c["last_check"]) - pd.Timedelta(minutes=5)]
        buy = c["side"] == "BUY"
        last_price = float(df["Close"].iloc[-1]) * f

        for ts, row in bars.iterrows():
            hi, lo = float(row["High"]) * f, float(row["Low"]) * f
            if not c["triggered"]:
                if (buy and hi >= c["entry"]) or (not buy and lo <= c["entry"]):
                    c["triggered"] = True
                    post_update(c, "trigger")
                    changed = True
                continue
            # SL pehle check (conservative)
            if (buy and lo <= c["cur_sl"]) or (not buy and hi >= c["cur_sl"]):
                c["status"] = {"t1": "cost", "t2o": "t2sl"}.get(c["status"], "sl")
                post_update(c, c["status"])
                changed = True
                break
            if c.get("single_target") and c["status"] == "open" and ((buy and hi >= c["t1"]) or (not buy and lo <= c["t1"])):
                c["status"] = "t2"               # ek hi target: hit = call complete
                post_update(c, "tdone")
                changed = True
                break
            if c["status"] == "open" and ((buy and hi >= c["t1"]) or (not buy and lo <= c["t1"])):
                c["status"] = "t1"
                c["cur_sl"] = c["entry"]
                post_update(c, "t1")
                changed = True
            if c["status"] in ("open", "t1") and ((buy and hi >= c["t2"]) or (not buy and lo <= c["t2"])):
                if "t3" in c:
                    c["status"] = "t2o"          # Target 3 ke liye hold, SL = Target 1
                    c["cur_sl"] = c["t1"]
                    post_update(c, "t2")
                    changed = True
                else:
                    c["status"] = "t2"
                    post_update(c, "t2")
                    changed = True
                    break
            if c["status"] == "t2o" and ((buy and hi >= c["t3"]) or (not buy and lo <= c["t3"])):
                c["status"] = "t3"
                post_update(c, "t3")
                changed = True
                break
        c["last_check"] = now.isoformat()
        if c["status"] not in ACTIVE:
            continue

        created = dt.date.fromisoformat(c["date"])
        if c["kind"] == "intraday":
            if now.date() > created or now.time() >= SQUARE_OFF.get(c["segment"], T(15, 15)):
                if c["triggered"]:
                    c["status"] = "exit"
                    post_update(c, "exit", last_price)
                else:
                    c["status"] = "expired"      # chupchaap tracking se bahar, koi post nahi
                changed = True
        else:
            # Umar trading session mein (weekend/holiday nahi), aur faisla session ke ant mein,
            # taaki Friday ki call Monday subah market khulne se pehle hi hat na jaye.
            age = scanner.trading_sessions_between(created, now.date(), _holidays())
            if not c["triggered"] and age >= SWING_ENTRY_SESSIONS and now.time() >= T(15, 15):
                c["status"] = "expired"          # chupchaap tracking se bahar, koi post nahi
                changed = True
            elif c["triggered"] and age >= c.get("hold_days", 7) and now.time() >= T(15, 0):
                c["status"] = "exit"
                post_update(c, "exit", last_price)
                changed = True
    return changed


# ---------------- Scanning ----------------
def _today_calls(st, today):
    return [c for c in st["calls"] if c["date"] == today.isoformat()]


def scan(st, now, kind, segments, tf_min=15):
    today_calls = _today_calls(st, now.date())
    if len(today_calls) >= MAX_CALLS_PER_DAY:
        return False
    exclude = {(c["segment"], c["name"]) for c in today_calls}
    exclude |= {(c["segment"], c["name"]) for c in st["calls"] if c["status"] in ACTIVE}
    per_seg = {}
    for c in today_calls:
        per_seg[c["segment"]] = per_seg.get(c["segment"], 0) + 1
    segments = [s for s in segments if per_seg.get(s, 0) < MAX_PER_SEGMENT_DAY]
    if not segments:
        return False

    found = scanner.hot_calls(kind, now, segments, hot_score=HOT_SCORE,
                              max_calls=MAX_PER_SCAN, max_per_segment=2, exclude=exclude,
                              tf_min=tf_min,
                              held=[c for c in st["calls"] if c["status"] in ACTIVE
                                    and c["segment"] in ("STOCK", "STOCK_FUT")])
    posted = False
    for c in found:
        if len(_today_calls(st, now.date())) >= MAX_CALLS_PER_DAY:
            break
        if per_seg.get(c["segment"], 0) >= MAX_PER_SEGMENT_DAY:
            continue
        post_new_call(st, c, kind, now)
        per_seg[c["segment"]] = per_seg.get(c["segment"], 0) + 1
        posted = True
    tf = f" {tf_min}m" if tf_min != 15 else ""
    log(f"{kind}{tf} scan {','.join(segments)} -> {len(found)} hot")
    return posted


def scan_v2(st, now, segments):
    """STOCK / STOCK_FUT intraday: naya engine. Wahi daily / segment limits aur correlation filter."""
    today_calls = _today_calls(st, now.date())
    if len(today_calls) >= MAX_CALLS_PER_DAY:
        return False
    exclude = {(c["segment"], c["name"]) for c in today_calls}
    exclude |= {(c["segment"], c["name"]) for c in st["calls"] if c["status"] in ACTIVE}
    per_seg = {}
    for c in today_calls:
        per_seg[c["segment"]] = per_seg.get(c["segment"], 0) + 1
    segments = [s for s in segments if per_seg.get(s, 0) < MAX_PER_SEGMENT_DAY]
    if not segments:
        return False
    try:
        found = engine_v2.scan(segments, now, exclude=exclude, max_calls=MAX_PER_SCAN * 3,
                               opts=ENGINE_V2_OPTS, log=log)
    except Exception:
        log("v2 scan error:\n" + traceback.format_exc())
        return False
    held = [c for c in st["calls"] if c["status"] in ACTIVE and c["segment"] in V2_SEGMENTS]
    corr_data = None
    if found:
        tick = sorted({c["ticker"] for c in found} | {c["ticker"] for c in held})
        corr_data = scanner.download(tick, "intraday")
    posted, n = False, 0
    for c in found:
        if n >= MAX_PER_SCAN or len(_today_calls(st, now.date())) >= MAX_CALLS_PER_DAY:
            break
        if per_seg.get(c["segment"], 0) >= MAX_PER_SEGMENT_DAY:
            continue
        peers = [(h["ticker"], h["side"]) for h in held]
        twin = scanner._correlated_peer(corr_data, c, peers) if corr_data is not None else None
        if twin:
            log(f"[v2 skip] {c['name']}: {twin} ke saath correlation >= {scanner.MAX_CORR}")
            continue
        log(f"v2 call {c['name']} {c['side']} grade {c.get('grade')} setup {c.get('setup')} | {c.get('why')}")
        post_new_call(st, c, "intraday", now)
        held.append(c)
        per_seg[c["segment"]] = per_seg.get(c["segment"], 0) + 1
        posted, n = True, n + 1
    log(f"v2 scan {','.join(segments)} -> {len(found)} pass, {n} posted")
    return posted


def scan_lab_swing(st, now):
    import lab_live
    cfg = lab_live.load_config(override=LAB_OVERRIDE)
    if not cfg:
        log("lab swing: live-laayak config nahi mila (lab_results.json)")
        return
    exclude = {(c["segment"], c["name"]) for c in st["calls"] if c["status"] in ACTIVE}
    exclude |= {(c["segment"], c["name"]) for c in _today_calls(st, now.date())}
    try:
        found = lab_live.find_calls(now, cfg, exclude, LAB_MAX, log)
        found = engine_v2.news_deals_filter(found, now, log)
    except Exception:
        log("lab swing error:\n" + traceback.format_exc())
        return
    for c in found[:LAB_MAX]:
        post_new_call(st, c, "swing", now)


def scan_tcm_swing(st, now):
    """trade-call-master swing: sirf grade A+/A cash stock BUY."""
    exclude = {(c["segment"], c["name"]) for c in _today_calls(st, now.date())}
    exclude |= {(c["segment"], c["name"]) for c in st["calls"] if c["status"] in ACTIVE}
    try:
        found = swing_tcm.find_calls(exclude, TCM_SWING_MAX, log)
    except Exception:
        log("TCM swing error:\n" + traceback.format_exc())
        return False
    for c in found:
        post_new_call(st, c, "swing", now)
        st["calls"][-1]["id"] += "|tcm"
    log(f"TCM swing scan -> {len(found)} calls")
    return bool(found)


def allowed_segments():
    env = [x.strip().upper() for x in os.getenv("SEGMENTS", "").split(",") if x.strip()]
    allowed = set(env) if env else set(scanner.SEGMENT_TITLES)
    return allowed - scanner.DISABLED_SEGMENTS


def main():
    start = now_ist()
    end = start + dt.timedelta(hours=RUN_HOURS) if RUN_HOURS > 0 else None
    sync_state()
    st = load_state()
    holidays = scanner.load_holidays()
    allowed = allowed_segments()
    last_slot, last_slot5, last_track = None, None, 0.0
    log(f"Live scanner start. End: {end.strftime('%H:%M') if end else 'kabhi nahi'}")

    while True:
        now = now_ist()
        if end and (now >= end or now.time() >= DAY_END):
            break
        if now.weekday() >= 5:
            if end:
                log("Weekend. Band.")
                break
            time.sleep(600)
            continue
        nse_open = now.date() not in holidays
        changed = False
        try:
            # 1) Khuli calls track
            if time.time() - last_track >= TRACK_EVERY_MIN * 60:
                last_track = time.time()
                changed |= track(st, now)

            # 2) Har 15-min candle close ke ~2 min baad intraday scan
            slot = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
            if slot != last_slot and now.minute % 15 >= 2:
                last_slot = slot
                active = [s for s, (a, b) in scanner_windows() if a <= now.time() <= b
                          and s in allowed and (nse_open or s == "COMMODITY")]
                if active and ENGINE_V2:
                    v2 = [x for x in active if x in V2_SEGMENTS]
                    rest = [x for x in active if x not in V2_SEGMENTS]
                    if v2:
                        changed |= scan_v2(st, now, v2)
                    if rest:
                        changed |= scan(st, now, "intraday", rest)
                elif active:
                    changed |= scan(st, now, "intraday", active)

            # 2b) Index options: har 5-min candle close ke ~1 min baad 5-min chart par scan
            slot5 = now.replace(minute=now.minute // 5 * 5, second=0, microsecond=0)
            if slot5 != last_slot5 and now.minute % 5 >= 1:
                last_slot5 = slot5
                a, b = WINDOWS["INDEX_OPT"]
                if nse_open and "INDEX_OPT" in allowed and a <= now.time() <= b:
                    changed |= scan(st, now, "intraday", ["INDEX_OPT"], tf_min=5)

            # 3) Din mein ek baar Swing/BTST scan
            if (nse_open and SWING_TIME[0] <= now.time() <= SWING_TIME[1]
                    and st["meta"].get("swing_date") != now.date().isoformat()):
                st["meta"]["swing_date"] = now.date().isoformat()
                segs = [s for s in SWING_SEGMENTS if s in allowed]
                if segs:
                    scan(st, now, "swing", segs)
                if TCM_SWING and "STOCK" in allowed:
                    scan_tcm_swing(st, now)
                if LAB_SWING and "STOCK" in allowed:
                    scan_lab_swing(st, now)
                changed = True
        except Exception:
            log("error:\n" + traceback.format_exc())
        if changed:
            save_state(st, f"calls {now.strftime('%Y-%m-%d %H:%M')}")
        time.sleep(30)
    save_state(st, "scanner run end")
    log("Run khatam.")


def scanner_windows():
    return WINDOWS.items()


if __name__ == "__main__":
    main()
