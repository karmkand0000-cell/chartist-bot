#!/usr/bin/env python3
"""
Strategy Lab: kaunsi strategy sabse zyada TARGET aur sabse kam SL deti hai (kharche ke baad bhi faayde mein)?

Published, evidence-based strategies ko NSE ke lambe data par test karta hai:
  Mean reversion (uptrend mein dip kharido) - zyada win rate wali family:
    RSI2      : close > SMA200, RSI(2) < 10  (Connors)          | native exit: close > SMA5
    RSI2X     : close > SMA200, RSI(2) < 5                       | native exit: close > SMA5
    IBS       : close > SMA200, IBS < 0.2                        | native exit: close > pichhla high
    DOWN3     : close > SMA200, 3 din lagataar neeche close      | native exit: close > SMA5
    BBLOW     : close > SMA200, close < Bollinger lower (20,2)   | native exit: close >= SMA20
  Breakout / momentum family - kam win rate, bade jeet:
    HIGH52    : close > pichhle 252 bar ka high, volume > 1.5x avg20
    HIGH20    : close > pichhle 20 bar ka high, volume > 1.5x avg20, close > SMA50
  Har strategy SHORT side bhi (mirror rules) - alag report.

Exit grid (har strategy par): native exit (stop: none / 2 / 3 ATR, max hold) ;
  fixed target k x ATR (0.5/1/1.5) + stop (1/1.5/2/3 ATR ya none) + time stop (3/5/10 bars) ;
  mean-reversion ke liye target = SMA20.
Filter: market regime (Nifty SMA200 ke upar/neeche) on / off.

Walk-forward: DAILY: TRAIN < 2021, TEST >= 2021. HOURLY: TRAIN pehla 60%, TEST baaki.
Exit/filter sirf TRAIN par chune jaate hain, report TEST ka.

Entry: signal bar close ke baad AGLE bar ke open par. Bar ke andar SL pehle (conservative).
Gap SL/target ke paar khule to open par fill.
Kharcha (round trip, % of entry): daily cash 0.25, daily futures 0.10, hourly 0.10.

CLI:
  python backtest/strategy_lab.py --tf daily --shard 0 --shards 8     -> backtest/out/lab_daily_0.pkl
  python backtest/strategy_lab.py --tf hourly --shard 0 --shards 8
  python backtest/strategy_lab.py --aggregate                         -> backtest/lab_results.md / .json
  python backtest/strategy_lab.py --synthetic --test                  -> pipeline check bina internet
"""
import argparse
import glob
import json
import os
import pickle
import sys
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(HERE, "out")
sys.path.insert(0, ROOT)

SPLIT_DAILY = pd.Timestamp("2021-01-01")
MAX_HOLD = {"daily": 10, "hourly": 35}           # bars
TIME_STOPS = {"daily": (3, 5, 10), "hourly": (7, 14, 35)}
COSTS = {"daily": {"cash": 0.25, "fut": 0.10}, "hourly": {"fut": 0.10}}
T_MULTS = (0.5, 1.0, 1.5)
S_MULTS = (1.0, 1.5, 2.0, 3.0, None)
NATIVE_STOPS = (None, 2.0, 3.0)
MR = ("RSI2", "RSI2X", "IBS", "DOWN3", "BBLOW")
BO = ("HIGH52", "HIGH20")
STRATS = MR + BO


def log(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)


# ---------------- data ----------------
def universe():
    import calls
    return sorted(set(calls.FNO_STOCKS) | set(calls.NIFTY50))


def download(tickers, tf):
    import yfinance as yf
    kw = dict(start="2012-01-01", interval="1d") if tf == "daily" else dict(period="730d", interval="1h")
    out = {}
    for i in range(0, len(tickers), 40):
        batch = tickers[i:i + 40]
        for attempt in range(3):
            try:
                d = yf.download(batch, group_by="ticker", progress=False, auto_adjust=True, threads=True, **kw)
                break
            except Exception as e:
                log(f"download fail {attempt}: {e}")
                d = pd.DataFrame()
        for t in batch:
            try:
                df = d[t].dropna(subset=["Open", "High", "Low", "Close"])
            except Exception:
                continue
            if len(df) > 260:
                out[t] = df[["Open", "High", "Low", "Close", "Volume"]].astype(float)
    return out


def synthetic(n_stocks, tf, seed=1):
    rng = np.random.default_rng(seed)
    idx = (pd.bdate_range("2012-01-02", "2026-11-30") if tf == "daily"
           else pd.date_range("2024-12-01", periods=3500, freq="h"))
    out = {}
    for k in range(n_stocks):
        r = rng.normal(0.0004, 0.018 if tf == "daily" else 0.005, len(idx))
        # thoda mean reversion daalo taaki pipeline kuch dikhaye
        r[1:] -= 0.15 * r[:-1]
        c = 100 * np.exp(np.cumsum(r))
        o = c * np.exp(rng.normal(0, 0.004, len(idx)))
        h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.006, len(idx))))
        lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.006, len(idx))))
        v = rng.integers(1e5, 1e6, len(idx)).astype(float)
        out[f"S{k}.NS"] = pd.DataFrame({"Open": o, "High": h, "Low": lo, "Close": c, "Volume": v}, index=idx)
    nifty = np.mean([d.Close.values for d in out.values()], axis=0)
    out["^NSEI"] = pd.DataFrame({"Open": nifty, "High": nifty, "Low": nifty, "Close": nifty, "Volume": 1.0}, index=idx)
    return out


# ---------------- indicators ----------------
def rsi_wilder(c, n):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def indicators(df):
    c, h, l, v = df.Close, df.High, df.Low, df.Volume
    x = pd.DataFrame(index=df.index)
    x["sma5"], x["sma20"], x["sma50"], x["sma200"] = (c.rolling(n).mean() for n in (5, 20, 50, 200))
    sd = c.rolling(20).std()
    x["bbl"], x["bbu"] = x.sma20 - 2 * sd, x.sma20 + 2 * sd
    x["rsi2"] = rsi_wilder(c, 2)
    rng = (h - l).replace(0, np.nan)
    x["ibs"] = (c - l) / rng
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    x["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    x["dn3"] = (c < c.shift()) & (c.shift() < c.shift(2)) & (c.shift(2) < c.shift(3))
    x["up3"] = (c > c.shift()) & (c.shift() > c.shift(2)) & (c.shift(2) > c.shift(3))
    x["hh252"], x["ll252"] = h.rolling(252).max().shift(), l.rolling(252).min().shift()
    x["hh20"], x["ll20"] = h.rolling(20).max().shift(), l.rolling(20).min().shift()
    x["vr"] = v / v.rolling(20).mean().shift()
    return x


def signals(df, x, strat, side):
    c = df.Close
    up, dn = c > x.sma200, c < x.sma200
    L = side > 0
    if strat == "RSI2":
        s = (up & (x.rsi2 < 10)) if L else (dn & (x.rsi2 > 90))
    elif strat == "RSI2X":
        s = (up & (x.rsi2 < 5)) if L else (dn & (x.rsi2 > 95))
    elif strat == "IBS":
        s = (up & (x.ibs < 0.2)) if L else (dn & (x.ibs > 0.8))
    elif strat == "DOWN3":
        s = (up & x.dn3) if L else (dn & x.up3)
    elif strat == "BBLOW":
        s = (up & (c < x.bbl)) if L else (dn & (c > x.bbu))
    elif strat == "HIGH52":
        s = ((c > x.hh252) & (x.vr > 1.5)) if L else ((c < x.ll252) & (x.vr > 1.5))
    elif strat == "HIGH20":
        s = ((c > x.hh20) & (x.vr > 1.5) & (c > x.sma50)) if L else ((c < x.ll20) & (x.vr > 1.5) & (c < x.sma50))
    return s.fillna(False).to_numpy(dtype=bool, copy=True)


def native_exit_flags(df, x, strat, side):
    """Bar j ke close par native exit (True = band karo)."""
    c = df.Close
    L = side > 0
    if strat in ("RSI2", "RSI2X", "DOWN3"):
        f = (c > x.sma5) if L else (c < x.sma5)
    elif strat == "IBS":
        f = (c > df.High.shift()) if L else (c < df.Low.shift())
    elif strat == "BBLOW":
        f = (c >= x.sma20) if L else (c <= x.sma20)
    else:   # breakout: native = close SMA20 ke ulta (trend toota)
        f = (c < x.sma20) if L else (c > x.sma20)
    return f.fillna(False).to_numpy(dtype=bool, copy=True)


# ---------------- simulation (vectorised over signals) ----------------
def windows(arr, starts, H):
    """arr[starts+j] for j in 0..H-1, NaN agar data khatam."""
    n = len(arr)
    idx = starts[:, None] + np.arange(H)[None, :]
    ok = idx < n
    w = np.full(idx.shape, np.nan)
    w[ok] = arr[idx[ok]]
    return w


def first_true(m):
    """Har row mein pehla True ka index, na ho to large."""
    any_ = m.any(axis=1)
    return np.where(any_, m.argmax(axis=1), 10 ** 6)


def simulate(O, H, L, C, NX, entry, atr, side, tgt, stp, tmax, use_native, mean_tgt=None):
    """Return (ret %, reason) arrays. reason: 1=target/profit exit, 2=SL, 3=time/other exit.
    O,H,L,C,NX: (N,Hmax) windows starting at entry bar. side +1/-1."""
    N, Hm = O.shape
    tmax = min(tmax, Hm)
    s = side
    valid = ~np.isnan(C[:, :tmax])
    if tgt is not None:
        tg = entry + s * tgt * atr
    elif mean_tgt is not None:
        tg = mean_tgt
    else:
        tg = None
    sp = entry - s * stp * atr if stp is not None else None

    big = 10 ** 6
    # SL: bar j ka low (long) stop ke neeche; bar 0 mein entry=open, isliye low se hi
    if sp is not None:
        if s > 0:
            hitS = (L[:, :tmax] <= sp[:, None]) & valid
            gapS = O[:, :tmax] <= sp[:, None]
        else:
            hitS = (H[:, :tmax] >= sp[:, None]) & valid
            gapS = O[:, :tmax] >= sp[:, None]
        iS = first_true(hitS)
    else:
        iS = np.full(N, big)
    if tg is not None:
        okt = ~np.isnan(tg) & (s * (tg - entry) > 0)      # target entry se aage hi ho
        if s > 0:
            hitT = (H[:, :tmax] >= tg[:, None]) & valid & okt[:, None]
            gapT = O[:, :tmax] >= tg[:, None]
        else:
            hitT = (L[:, :tmax] <= tg[:, None]) & valid & okt[:, None]
            gapT = O[:, :tmax] <= tg[:, None]
        iT = first_true(hitT)
    else:
        iT = np.full(N, big)
    if use_native:
        iN = first_true(NX[:, :tmax].astype(bool) & valid)
    else:
        iN = np.full(N, big)
    # aakhri valid bar (time exit)
    last = np.where(valid.any(axis=1), valid.shape[1] - 1 - np.argmax(valid[:, ::-1], axis=1), -1)

    ret = np.full(N, np.nan)
    why = np.zeros(N, dtype=int)
    rows = np.arange(N)
    # order: SL (same bar pehle), phir target, phir native close-exit, phir time
    first = np.minimum(np.minimum(iS, iT), iN)
    # SL
    mS = (iS <= iT) & (iS <= iN) & (iS < big)
    if mS.any():
        j = iS[mS]
        px = sp[mS].copy()
        g = gapS[rows[mS], j]
        px[g] = O[rows[mS], j][g]
        ret[mS] = s * (px - entry[mS]) / entry[mS] * 100
        why[mS] = 2
    mT = ~mS & (iT < big) & (iT <= iN)
    if mT.any():
        j = iT[mT]
        px = tg[mT].copy()
        g = gapT[rows[mT], j]
        px[g] = O[rows[mT], j][g]
        ret[mT] = s * (px - entry[mT]) / entry[mT] * 100
        why[mT] = 1
    mN = ~mS & ~mT & (iN < big)
    if mN.any():
        px = C[rows[mN], iN[mN]]
        ret[mN] = s * (px - entry[mN]) / entry[mN] * 100
        why[mN] = np.where(ret[mN] > 0, 1, 3)
    mR = ~mS & ~mT & ~mN & (last >= 0)
    if mR.any():
        px = C[rows[mR], last[mR]]
        ret[mR] = s * (px - entry[mR]) / entry[mR] * 100
        why[mR] = 3
    return ret, why


def exit_grid(strat, tf):
    g = []
    for ns in NATIVE_STOPS:
        g.append(("native", None, ns, MAX_HOLD[tf]))
    for tm in T_MULTS:
        for sm in S_MULTS:
            for ts in TIME_STOPS[tf]:
                g.append(("fixed", tm, sm, ts))
    if strat in MR:
        for sm in (None, 2.0, 3.0):
            g.append(("mean", None, sm, MAX_HOLD[tf]))
    return g


def exit_name(e):
    kind, tm, sm, ts = e
    st = "noSL" if sm is None else f"SL{sm}ATR"
    if kind == "native":
        return f"native/{st}/max{ts}"
    if kind == "mean":
        return f"tgtSMA20/{st}/max{ts}"
    return f"tgt{tm}ATR/{st}/time{ts}"


def run_stock(df, x, nifty_up, tf, split):
    """Ek stock ke saare (strategy, side, exit, regime) ke trades -> list of dict rows (per trade compact)."""
    rows = []
    o, h, l, c = (df[k].values for k in ("Open", "High", "Low", "Close"))
    atr = x.atr.values
    sma20 = x.sma20.values
    reg = nifty_up.reindex(df.index).ffill().fillna(False).values.astype(bool)
    Hm = MAX_HOLD[tf]
    for strat in STRATS:
        for side in (1, -1):
            sig = signals(df, x, strat, side)
            sig[:200] = False
            sidx = np.where(sig)[0]
            sidx = sidx[sidx + 1 < len(df)]
            # ek stock mein ek waqt ek hi trade (overlap hatao: pichhle signal ke Hm bars ke andar naya nahi)
            keep, last = [], -10 ** 9
            for i in sidx:
                if i > last + Hm:
                    keep.append(i)
                    last = i
            sidx = np.array(keep, dtype=int)
            if not len(sidx):
                continue
            st = sidx + 1
            O, Hh, Ll, Cc = (windows(a, st, Hm) for a in (o, h, l, c))
            NX = windows(native_exit_flags(df, x, strat, side).astype(float), st, Hm)
            NX = np.nan_to_num(NX).astype(bool)
            entry = O[:, 0]
            a = atr[sidx]
            ok = ~np.isnan(entry) & ~np.isnan(a) & (a > 0)
            if not ok.any():
                continue
            O, Hh, Ll, Cc, NX, entry, a = O[ok], Hh[ok], Ll[ok], Cc[ok], NX[ok], entry[ok], a[ok]
            si = sidx[ok]
            dates = df.index[si]
            test = (dates >= split) if split is not None else None
            regok = reg[si] if side > 0 else ~reg[si]
            year = dates.year.values
            for e in exit_grid(strat, tf):
                kind, tm, sm, ts = e
                ret, why = simulate(O, Hh, Ll, Cc, NX, entry, a, side,
                                    tm if kind == "fixed" else None, sm, ts, kind == "native",
                                    mean_tgt=sma20[si] if kind == "mean" else None)
                m = ~np.isnan(ret)
                rows.append({"strat": strat, "side": "LONG" if side > 0 else "SHORT", "exit": exit_name(e),
                             "ret": ret[m].astype(np.float32), "why": why[m].astype(np.int8),
                             "test": None if test is None else np.asarray(test)[m],
                             "reg": regok[m], "year": year[m].astype(np.int16),
                             "pos": si[m].astype(np.int32)})
    return rows


def shard_run(tf, shard, shards, synth=False):
    os.makedirs(OUT, exist_ok=True)
    if synth:
        data = synthetic(12, tf)
        names = sorted(k for k in data if k != "^NSEI")
    else:
        names = [f"{s}.NS" for s in universe()]
        names = names[shard::shards]
        data = download(names + ["^NSEI"], tf)
    if synth:
        names = names[shard::shards]
    nif = data.get("^NSEI")
    if nif is None:
        log("Nifty data nahi mila"); nifty_up = pd.Series(dtype=bool)
    else:
        nifty_up = nif.Close > nif.Close.rolling(200).mean()
    if tf == "daily":
        split = SPLIT_DAILY
    else:
        allidx = sorted(set().union(*[data[n].index for n in names if n in data])) if names else []
        split = allidx[int(len(allidx) * 0.6)] if allidx else None
    res = []
    t0 = time.time()
    for n in names:
        df = data.get(n)
        if df is None or len(df) < 260:
            continue
        if df.index.tz is not None:
            df = df.tz_localize(None) if hasattr(df, "tz_localize") else df
        x = indicators(df)
        ni = nifty_up
        if ni.index.tz is not None:
            ni = ni.tz_localize(None)
        for r in run_stock(df, x, ni, tf, split):
            r["sym"] = n
            res.append(r)
    log(f"{tf} shard {shard}: {len(names)} stocks, {len(res)} groups, {time.time() - t0:.0f}s")
    path = os.path.join(OUT, f"lab_{tf}_{shard}.pkl")
    with open(path, "wb") as f:
        pickle.dump({"tf": tf, "split": str(split), "rows": res}, f)
    return path


# ---------------- aggregate ----------------
def metrics(ret, why, cost):
    n = len(ret)
    if n == 0:
        return None
    net = ret - cost
    wins, losses = net[net > 0], net[net <= 0]
    gw, gl = wins.sum(), -losses.sum()
    return {"trades": int(n), "win_pct": round(float((why == 1).mean() * 100), 1),
            "sl_pct": round(float((why == 2).mean() * 100), 1),
            "other_pct": round(float((why == 3).mean() * 100), 1),
            "profitable_pct": round(float((net > 0).mean() * 100), 1),
            "avg_net": round(float(net.mean()), 3),
            "avg_win": round(float(wins.mean()), 2) if len(wins) else 0.0,
            "avg_loss": round(float(losses.mean()), 2) if len(losses) else 0.0,
            "pf": round(float(gw / gl), 2) if gl > 0 else 99.0,
            "total_net": round(float(net.sum()), 1)}


def aggregate(out_dir=OUT, results_dir=HERE):
    files = sorted(glob.glob(os.path.join(out_dir, "lab_*.pkl")))
    if not files:
        log("koi shard file nahi"); return
    groups = {}
    meta = {}
    for f in files:
        with open(f, "rb") as fh:
            d = pickle.load(fh)
        tf = d["tf"]
        meta.setdefault(tf, d["split"])
        for r in d["rows"]:
            k = (tf, r["strat"], r["side"], r["exit"])
            g = groups.setdefault(k, {"ret": [], "why": [], "test": [], "reg": [], "year": []})
            for kk in ("ret", "why", "test", "reg", "year"):
                g[kk].append(r[kk])
    for g in groups.values():
        for kk in g:
            g[kk] = np.concatenate(g[kk]) if g[kk] else np.array([])

    rows = []
    for (tf, strat, side, ex), g in groups.items():
        for regf in (False, True):
            m_reg = g["reg"].astype(bool) if regf else np.ones(len(g["ret"]), bool)
            tr = m_reg & ~g["test"].astype(bool)
            te = m_reg & g["test"].astype(bool)
            for cname, cost in COSTS[tf].items():
                mtr, mte = metrics(g["ret"][tr], g["why"][tr], cost), metrics(g["ret"][te], g["why"][te], cost)
                if not mtr or not mte:
                    continue
                yrs = {}
                for y in np.unique(g["year"][te]):
                    mm = te & (g["year"] == y)
                    yrs[int(y)] = round(float((g["ret"][mm] - cost).mean()), 3)
                rows.append({"tf": tf, "strat": strat, "side": side, "exit": ex, "regime": regf, "cost": cname,
                             "train": mtr, "test": mte, "test_years": yrs})

    # Har (tf, strat, side, regime, cost) ke liye exit sirf TRAIN par chuno (min trades)
    min_tr = {"daily": 150, "hourly": 80}
    best = {}
    for r in rows:
        if r["train"]["trades"] < min_tr[r["tf"]]:
            continue
        k = (r["tf"], r["strat"], r["side"], r["regime"], r["cost"])
        cur = best.get(k)
        key = (r["train"]["avg_net"], -r["train"]["sl_pct"])
        if cur is None or key > (cur["train"]["avg_net"], -cur["train"]["sl_pct"]):
            best[k] = r
    chosen = list(best.values())

    # "Zyada target, kam SL" view: TRAIN par sirf wo exits jo train mein profitable hain, unme sabse zyada win%
    hit = {}
    for r in rows:
        if r["train"]["trades"] < min_tr[r["tf"]] or r["train"]["avg_net"] <= 0 or r["train"]["pf"] < 1.15:
            continue
        if "noSL" in r["exit"]:      # channel ki har call mein SL hota hai, isliye is view mein bina SL wale exit nahi
            continue
        k = (r["tf"], r["strat"], r["side"], r["regime"], r["cost"])
        cur = hit.get(k)
        key = (r["train"]["win_pct"] - r["train"]["sl_pct"], r["train"]["avg_net"])
        if cur is None or key > (cur["train"]["win_pct"] - cur["train"]["sl_pct"], cur["train"]["avg_net"]):
            hit[k] = r
    hits = list(hit.values())

    def rank(lst):
        return sorted(lst, key=lambda r: (r["test"]["avg_net"] > 0 and r["test"]["pf"] > 1.2,
                                          r["test"]["win_pct"], -r["test"]["sl_pct"]), reverse=True)

    chosen, hits = rank(chosen), rank(hits)
    write_report(chosen, hits, meta, results_dir)


def fmt_row(r):
    tr, te = r["train"], r["test"]
    return (f"| {r['tf']} | {r['strat']} | {r['side']} | {r['exit']} | {'on' if r['regime'] else 'off'} | {r['cost']} | "
            f"{tr['trades']} | {tr['win_pct']} | {tr['sl_pct']} | {tr['avg_net']:+.3f} | "
            f"{te['trades']} | {te['win_pct']} | {te['sl_pct']} | {te['profitable_pct']} | {te['avg_net']:+.3f} | {te['pf']} |")


HDR = ("| TF | Strategy | Side | Exit (TRAIN par chuna) | Nifty regime | Cost | TRAIN trades | TRAIN target% | TRAIN SL% | TRAIN avg net % | "
       "TEST trades | TEST target% | TEST SL% | TEST profitable% | TEST avg net % | TEST PF |\n"
       "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")


def write_report(chosen, hits, meta, results_dir):
    good = [r for r in hits if r["test"]["avg_net"] > 0 and r["test"]["pf"] > 1.2]
    L = ["# Strategy Lab: zyada target, kam SL (kharche ke baad)", "",
         f"Generated: {time.strftime('%Y-%m-%d %H:%M')} | Split: " +
         ", ".join(f"{k}: TEST from {v}" for k, v in meta.items()), "",
         "Target% = target / profitable native exit; SL% = stop loss; TEST = unseen data (params sirf TRAIN par chune).", "",
         "## A. 'Zyada target, kam SL' view (SL wale exits; TRAIN par profitable exits mein sabse zyada target-minus-SL)", "", HDR]
    L += [fmt_row(r) for r in hits[:40]]
    L += ["", "## B. Sabse zyada kamai view (TRAIN avg net par exit chuna)", "", HDR]
    L += [fmt_row(r) for r in chosen[:40]]
    L += ["", "## Verdict", ""]
    if good:
        b = good[0]
        L.append(f"- **Best 'zyada target, kam SL' (TEST mein bhi profitable):** {b['tf']} {b['strat']} {b['side']}, "
                 f"exit {b['exit']}, regime {'on' if b['regime'] else 'off'}, cost {b['cost']} — TEST: "
                 f"{b['test']['trades']} trades, target {b['test']['win_pct']}%, SL {b['test']['sl_pct']}%, "
                 f"avg net {b['test']['avg_net']:+.3f}%/trade, PF {b['test']['pf']}. Saal-dar-saal: {b['test_years']}")
    else:
        L.append("- Koi bhi combo TEST mein (avg net > 0 aur PF > 1.2) ke saath nahi bacha.")
    intr = [r for r in good if r["tf"] == "hourly"]
    L.append(f"- **Hourly (intraday/BTST) mein best:** " + (f"{intr[0]['strat']} {intr[0]['side']} {intr[0]['exit']} — TEST target {intr[0]['test']['win_pct']}%, SL {intr[0]['test']['sl_pct']}%, avg {intr[0]['test']['avg_net']:+.3f}%" if intr else "koi profitable nahi bacha."))
    fails = sorted({(r["strat"], r["side"]) for r in chosen if r["test"]["avg_net"] <= 0})
    L.append(f"- **TEST mein fail (kharche ke baad nuksaan):** " + ", ".join(f"{s} {sd}" for s, sd in fails))
    with open(os.path.join(results_dir, "lab_results.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    with open(os.path.join(results_dir, "lab_results.json"), "w", encoding="utf-8") as f:
        json.dump({"high_hit": hits[:40], "best_net": chosen[:40], "good": good[:10]}, f, indent=1, default=str)
    log(f"results -> {results_dir}/lab_results.md ({len(good)} TEST-profitable high-hit combos)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", choices=("daily", "hourly"), default="daily")
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--aggregate", action="store_true")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()
    if a.synthetic and a.test:
        global OUT
        OUT = os.path.join(HERE, "out", "lab_synth")
        os.makedirs(OUT, exist_ok=True)
        for f in glob.glob(os.path.join(OUT, "*.pkl")):
            os.remove(f)
        for tf in ("daily", "hourly"):
            for s in range(2):
                shard_run(tf, s, 2, synth=True)
        rd = os.path.join(OUT, "results")
        os.makedirs(rd, exist_ok=True)
        aggregate(OUT, rd)
        return
    if a.aggregate:
        aggregate()
    else:
        shard_run(a.tf, a.shard, a.shards, synth=a.synthetic)


if __name__ == "__main__":
    main()
