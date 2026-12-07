"""
Strategy Lab ki jeeti hui strategy ko live chalata hai (swing calls, cash stocks).

Config backtest/lab_results.json se aata hai ("good" list: TEST data par bhi profitable,
SL wale exit). Sirf DAILY timeframe aur fixed target/SL/time-stop wale exit live hote hain,
kyunki channel ki call mein har number (entry, SL, target, hold) pehle se tay hona chahiye.

Kab: din mein ek baar, 3:15 PM ke baad (daily candle lagbhag band). Entry = CMP.
SL = entry -/+ (SL x ATR14), Target = entry +/- (target x ATR14), Hold = time stop (trading din).
Har call se pehle news / deals / results check (engine_v2.news_deals_filter).
"""
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "backtest"))
import calls as scanner          # noqa: E402
import strategy_lab as LAB       # noqa: E402

RESULTS = os.path.join(HERE, "backtest", "lab_results.json")


def _parse_exit(ex):
    """'tgt1.0ATR/SL2.0ATR/time5' -> (1.0, 2.0, 5); live ke laayak nahi to None."""
    p = ex.split("/")
    if len(p) != 3 or not p[0].startswith("tgt") or not p[0].endswith("ATR") or p[0] == "tgtSMA20":
        return None
    if not p[1].startswith("SL") or not p[2].startswith("time"):
        return None
    try:
        return float(p[0][3:-3]), float(p[1][2:-3]), int(p[2][4:])
    except ValueError:
        return None


def load_config(path=RESULTS, override=None):
    """Sabse achha live-laayak config. override (settings.json) mein strat/side/exit/regime de sakte hain."""
    if override and override.get("strat"):
        c = dict(override)
    else:
        try:
            with open(path, encoding="utf-8") as f:
                res = json.load(f)
        except (OSError, ValueError):
            return None
        c = None
        for r in res.get("good", []):
            if r.get("tf") != "daily" or r.get("cost") != "cash":
                continue
            if _parse_exit(r["exit"]):
                c = r
                break
        if c is None:
            return None
    pe = _parse_exit(c["exit"])
    if not pe:
        return None
    tm, sm, hold = pe
    return {"strat": c["strat"], "side": c["side"], "regime": bool(c.get("regime")),
            "tgt_atr": tm, "sl_atr": sm, "hold": hold, "exit": c["exit"],
            "test": c.get("test"), "train": c.get("train")}


def find_calls(now, cfg, exclude=None, max_calls=3, log=print, fetch=None):
    fetch = fetch or (lambda t, kind: scanner.download(t, kind, period="2y"))
    exclude = set(exclude or [])
    # Wahi universe jis par Strategy Lab ka backtest hua (F&O stocks + Nifty 50)
    names = sorted(set(scanner.FNO_STOCKS) | set(scanner.NIFTY50))
    tickers = [f"{s}.NS" for s in names] + [scanner.MARKET_TICKER]
    data = fetch(tickers, "swing")
    side = 1 if cfg["side"] == "LONG" else -1
    nif = scanner._frame(data, scanner.MARKET_TICKER)
    nifty_up = None
    if nif is not None and len(nif) > 200:
        nifty_up = bool(nif.Close.iloc[-1] > nif.Close.rolling(200).mean().iloc[-1])
    if cfg["regime"]:
        if nifty_up is None:
            log("lab swing: Nifty data nahi, regime check nahi ho saka -> call nahi")
            return []
        if (side > 0) != nifty_up:
            log(f"lab swing: Nifty regime saath nahi (Nifty 200-SMA ke {'upar' if nifty_up else 'neeche'}) -> call nahi")
            return []
    found = []
    for s in names:
        if ("STOCK", s) in exclude:
            continue
        df = scanner._frame(data, f"{s}.NS")
        if df is None or len(df) < 260:
            continue
        df = df[["Open", "High", "Low", "Close", "Volume"]].astype(float)
        if df.index[-1].date() != now.date():
            continue                         # aaj ka bar nahi (data purana) -> call nahi
        x = LAB.indicators(df)
        sig = LAB.signals(df, x, cfg["strat"], side)
        if not sig[-1]:
            continue
        cmp_ = float(df.Close.iloc[-1])
        atr = float(x.atr.iloc[-1])
        if not atr or np.isnan(atr):
            continue
        tick = scanner.stock_tick(cmp_)
        sl = scanner.round_away(cmp_ - side * cfg["sl_atr"] * atr, tick, cmp_)
        t1 = scanner.round_tick(cmp_ + side * cfg["tgt_atr"] * atr, tick)
        found.append({
            "segment": "STOCK", "name": s, "side": "BUY" if side > 0 else "SELL",
            "score": float(100 - x.rsi2.iloc[-1]) if side > 0 else float(x.rsi2.iloc[-1]),
            "tick": tick, "ticker": f"{s}.NS", "scale": 1.0, "atr": atr,
            "entry": scanner.round_tick(cmp_, tick), "cmp": scanner.round_tick(cmp_, tick),
            "sl": sl, "t1": t1, "t2": t1, "risk": abs(cmp_ - sl),
            "single_target": True, "entry_now": True, "hold_days": cfg["hold"],
            "source": "LAB", "setup": cfg["strat"],
        })
    found.sort(key=lambda c: c["score"], reverse=True)
    log(f"lab swing {cfg['strat']} {cfg['side']} {cfg['exit']}: {len(found)} signal")
    return found[:max_calls * 3]
