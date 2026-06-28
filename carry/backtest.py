"""F2 - Backtester de la politica de carry oportunista.

Pregunta a responder: a lo largo de ~2 anios, entrar delta-neutral SOLO cuando el
funding APR proyectado supera un umbral (y salir cuando cae) -> ¿le gana al risk-free
y a holdear BTC, ajustado por riesgo?

Solo funding hedgeable (existe spot p/ la pata corta). Cash a risk-free cuando no hay
nada sobre umbral. Modela costo de rotacion. Compara vs benchmarks.

Uso:
  python carry/backtest.py            # baja/cachea data y corre el grid
  python carry/backtest.py --selftest
"""
import argparse
import os
import time

import ccxt
import numpy as np
import pandas as pd

CACHE_DIR = os.path.join(os.path.dirname(__file__), "data")
FUNDING_CSV = os.path.join(CACHE_DIR, "funding_2y.csv")
BTC_CSV = os.path.join(CACHE_DIR, "btc_8h.csv")

FEE_ROUND_TRIP = 0.0010      # taker retail
CAPITAL_MULT = 2.0           # 2x capital por unidad de notional delta-neutral
RISK_FREE_APR = 0.045
PERIODS_PER_DAY = 3
ANN = PERIODS_PER_DAY * 365
DAYS = 730
TOP_LIQUID = 30
DAY_MS = 24 * 60 * 60 * 1000


def hedgeable_universe(fut, spot):
    tickers = fut.fetch_tickers()
    liq = sorted(
        ((s, t.get("quoteVolume") or 0) for s, t in tickers.items()
         if s.endswith("USDT:USDT") and fut.markets.get(s, {}).get("swap")),
        key=lambda x: -x[1],
    )
    out = []
    for s, _ in liq:
        base = fut.markets[s]["base"]
        if f"{base}/USDT" in spot.markets:      # hedgeable
            out.append(s)
        if len(out) >= TOP_LIQUID:
            break
    return out


def fetch_funding_matrix():
    if os.path.exists(FUNDING_CSV):
        return pd.read_csv(FUNDING_CSV, index_col=0)
    os.makedirs(CACHE_DIR, exist_ok=True)
    fut = ccxt.binanceusdm({"enableRateLimit": True})
    spot = ccxt.binance({"enableRateLimit": True})
    fut.load_markets()
    spot.load_markets()
    pairs = hedgeable_universe(fut, spot)
    print(f"universo hedgeable: {len(pairs)} perps")
    series = {}
    for p in pairs:
        since = fut.milliseconds() - DAYS * DAY_MS
        out, cursor = [], since
        while True:
            b = fut.fetch_funding_rate_history(p, since=cursor, limit=1000)
            if not b:
                break
            out += b
            cursor = b[-1]["timestamp"] + 1
            if len(b) < 1000:
                break
            time.sleep(fut.rateLimit / 1000)
        series[p] = {r["timestamp"]: r["fundingRate"] for r in out if r["fundingRate"] is not None}
    df = pd.DataFrame(series).sort_index().dropna(how="all")
    df.to_csv(FUNDING_CSV)
    return df


def fetch_btc(index):
    if os.path.exists(BTC_CSV):
        return pd.read_csv(BTC_CSV, index_col=0)["c"]
    ex = ccxt.binance({"enableRateLimit": True})
    since = int(index[0]) - DAY_MS
    rows, cursor = [], since
    while cursor < int(index[-1]):
        b = ex.fetch_ohlcv("BTC/USDT", "8h", since=cursor, limit=1000)
        if not b:
            break
        rows += b
        cursor = b[-1][0] + 1
        if len(b) < 1000:
            break
        time.sleep(ex.rateLimit / 1000)
    s = pd.Series({r[0]: r[4] for r in rows}, name="c")
    s.index.name = "ts"
    s.to_csv(BTC_CSV)
    return s


def simulate(df, entry_apr, exit_apr, max_pos):
    rf_per = RISK_FREE_APR / ANN
    held, prev = set(), set()
    rets = []
    for _, row in df.iterrows():
        apr = row.dropna() * ANN * 100                 # APR proyectado por perp (en %)
        held = {s for s in held if s in apr.index and apr[s] > exit_apr}
        if len(held) < max_pos:
            for s in apr[apr > entry_apr].sort_values(ascending=False).index:
                if s not in held:
                    held.add(s)
                    if len(held) >= max_pos:
                        break
        cur = set(held)
        deployed = len(cur) / max_pos
        if cur:
            carry = (sum(row[s] for s in cur) / CAPITAL_MULT) / max_pos
            gross = carry + (1 - deployed) * rf_per
        else:
            gross = rf_per
        # costo: cada alta/baja paga medio round-trip sobre su fraccion de capital
        churn = len(cur.symmetric_difference(prev))
        cost = churn * (FEE_ROUND_TRIP / CAPITAL_MULT) * (1 / max_pos) * 0.5
        rets.append(gross - cost)
        prev = cur
    return np.array(rets)


def metrics(per_ret):
    eq = np.cumprod(1 + per_ret)
    apr = (eq[-1] ** (ANN / len(per_ret)) - 1) * 100
    sharpe = (per_ret.mean() / per_ret.std() * np.sqrt(ANN)) if per_ret.std() > 0 else 0.0
    mdd = float(((eq / np.maximum.accumulate(eq)) - 1).min()) * 100
    return apr, sharpe, mdd, eq


def bench_btc(btc, index):
    px = btc.reindex(index).ffill().bfill().values
    per = np.diff(px) / px[:-1]
    return metrics(per)


def run():
    df = fetch_funding_matrix()
    print(f"matriz: {df.shape[0]} periodos x {df.shape[1]} perps "
          f"({df.shape[0]/ANN:.1f} anios)\n")
    idx = [int(x) for x in df.index]
    btc = fetch_btc(idx)

    rf_eq = np.cumprod(np.repeat(1 + RISK_FREE_APR / ANN, len(df)))
    print("BENCHMARKS")
    b_apr, b_sh, b_dd, _ = bench_btc(btc, df.index.astype(int))
    print(f"  BTC hold      APR {b_apr:>7.2f}%  Sharpe {b_sh:>5.2f}  maxDD {b_dd:>7.2f}%")
    print(f"  Risk-free     APR {RISK_FREE_APR*100:>7.2f}%  Sharpe   inf  maxDD    0.00%\n")

    print("POLITICA OPORTUNISTA (funding hedgeable)")
    print(f"{'entry':>6} {'exit':>6} {'maxPos':>7} {'inMkt%':>7} {'APR%':>7} {'Sharpe':>7} {'maxDD%':>7}")
    print("-" * 56)
    for max_pos in (3, 5):
        for entry, exit_ in ((20, 8), (15, 6), (10, 4), (6, 2)):
            per = simulate(df, entry, exit_, max_pos)
            apr, sh, dd, _ = metrics(per)
            # in-market: periodos con retorno != risk-free puro
            in_mkt = float(np.mean(np.abs(per - RISK_FREE_APR / ANN) > 1e-9)) * 100
            print(f"{entry:>6} {exit_:>6} {max_pos:>7} {in_mkt:>7.1f} {apr:>7.2f} {sh:>7.2f} {dd:>7.2f}")
    print("\nveredicto: la politica sirve si su APR supera al risk-free CON Sharpe muy alto")
    print("(es delta-neutral) y bate a BTC en riesgo. Si queda ~risk-free, las ventanas")
    print("hedgeables son demasiado raras -> el edge no alcanza.")


def selftest():
    # df sintetico: 1 perp paga 0.05%/8h constante (=54.75% APR notional), max_pos=1
    n = 300
    ts = list(range(n))
    df = pd.DataFrame({"X/USDT:USDT": [0.0005] * n}, index=ts)
    per = simulate(df, entry_apr=20, exit_apr=8, max_pos=1)
    apr, sh, dd, _ = metrics(per)
    # esperado ~ 54.75/CAPITAL_MULT = ~27% menos fee de entrada (1 sola), compounding sube algo
    assert 26 < apr < 34, f"carry constante mal: {apr}"
    # df todo bajo umbral -> politica ~ risk-free
    df2 = pd.DataFrame({"X/USDT:USDT": [0.00001] * n}, index=ts)  # ~1% APR, < umbral
    apr2, _, _, _ = metrics(simulate(df2, 20, 8, 1))
    assert abs(apr2 - RISK_FREE_APR * 100) < 0.5, f"cash mal: {apr2}"
    print("selftest OK")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    selftest() if args.selftest else run()
