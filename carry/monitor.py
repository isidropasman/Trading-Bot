"""F1 - Monitor de carry en vivo (read-only, sin claves).

Escanea el carry disponible AHORA en Binance:
  - funding rate de los perps mas liquidos -> APR proyectado si se mantiene
  - basis de los quarterly futures (spot vs futuro) -> APR lockeable al vencimiento

Marca las oportunidades cuyo APR neto (sobre capital delta-neutral) supera el umbral
de deploy. Cero riesgo: solo lee data publica.

Uso:
  python carry/monitor.py            # una pasada
  python carry/monitor.py --watch 60 # refresca cada 60s
  python carry/monitor.py --selftest # valida la matematica
"""
import argparse
import time

import ccxt

# --- supuestos economicos (ver funding-edge-analysis) ---
FEE_ROUND_TRIP = 0.0010      # taker retail, 4 fills, pagado 1 vez por trade
CAPITAL_MULT = 2.0           # delta-neutral inmoviliza ~2x (spot long + margin del short)
DEPLOY_THRESHOLD_APR = 10.0  # net APR sobre capital para que valga vs risk-free + riesgo
TOP_LIQUID = 30              # universo de perps por volumen 24h
PERIODS_PER_DAY = 3          # funding cada 8h en Binance
ANN = PERIODS_PER_DAY * 365


def funding_apr_notional(rate: float) -> float:
    return rate * ANN * 100


def scan_funding(fut: ccxt.Exchange, spot: ccxt.Exchange):
    tickers = fut.fetch_tickers()
    liq = sorted(
        ((s, t.get("quoteVolume") or 0) for s, t in tickers.items()
         if s.endswith("USDT:USDT") and fut.markets.get(s, {}).get("swap")),
        key=lambda x: -x[1],
    )[:TOP_LIQUID]
    vol = dict(liq)
    rates = fut.fetch_funding_rates(list(vol))
    rows = []
    for s in vol:
        info = rates.get(s)
        if not info or info.get("fundingRate") is None:
            continue
        rate = info["fundingRate"]
        apr_n = funding_apr_notional(rate)
        base = fut.markets[s]["base"]
        # hedgeable = existe spot del mismo activo para armar la pata delta-neutral.
        # sin esto el "carry alto" (equities tokenizadas) es short direccional, no arb.
        hedge = f"{base}/USDT" in spot.markets
        # ponytail: APR sobre capital NO descuenta rotacion (depende del holdeo, ver F2).
        rows.append((s, rate, apr_n, apr_n / CAPITAL_MULT, vol[s], hedge))
    rows.sort(key=lambda r: -r[3])
    return rows


def scan_basis(fut: ccxt.Exchange, spot: ccxt.Exchange):
    now = fut.milliseconds()
    futs = [s for s, m in fut.markets.items()
            if m.get("future") and m.get("active") and m.get("quote") == "USDT"]
    rows = []
    for s in futs:
        m = fut.markets[s]
        base = m["base"]
        try:
            ft = fut.fetch_ticker(s)
            st = spot.fetch_ticker(f"{base}/USDT")
        except Exception:
            continue
        fprice = ft.get("last") or ft.get("mark")
        sprice = st.get("last")
        if not fprice or not sprice:
            continue
        dte = max((m["expiry"] - now) / 86_400_000, 0.5)   # dias al vencimiento
        basis = (fprice - sprice) / sprice
        apr_n = basis * 365 / dte * 100
        fee_drag = FEE_ROUND_TRIP / CAPITAL_MULT * (365 / dte) * 100
        net = apr_n / CAPITAL_MULT - fee_drag             # fee se amortiza sobre el holdeo
        rows.append((s, dte, basis * 100, apr_n, net))
    rows.sort(key=lambda r: -r[4])
    return rows


def flag(apr: float) -> str:
    return " <== DEPLOY" if apr >= DEPLOY_THRESHOLD_APR else ""


def render(fut, spot):
    print(f"\n{'='*72}\nCARRY MONITOR  (umbral deploy: net APR > {DEPLOY_THRESHOLD_APR:.0f}% sobre capital)\n{'='*72}")

    funding = scan_funding(fut, spot)
    hedgeable = [r for r in funding if r[5]]
    naked = [r for r in funding if not r[5]]

    print("\nFUNDING HEDGEABLE (hay spot p/ delta-neutral) — APR si el funding se mantiene")
    print(f"{'perp':<18} {'fund8h%':>9} {'APR_notl%':>10} {'APR_cap%':>9} {'vol24h$M':>9}")
    print("-" * 60)
    for s, rate, apr_n, apr_c, v, _ in hedgeable[:12]:
        print(f"{s:<18} {rate*100:>9.4f} {apr_n:>10.2f} {apr_c:>9.2f} {v/1e6:>9.0f}{flag(apr_c)}")

    print("\nFUNDING NO-HEDGEABLE (sin spot — NO capturable como arb, solo informativo)")
    print(f"{'perp':<18} {'fund8h%':>9} {'APR_cap%':>9} {'vol24h$M':>9}")
    print("-" * 50)
    for s, rate, apr_n, apr_c, v, _ in naked[:5]:
        print(f"{s:<18} {rate*100:>9.4f} {apr_c:>9.2f} {v/1e6:>9.0f}")

    print("\nBASIS (quarterly futures) — APR lockeable al vencimiento, neto de fees")
    print(f"{'contrato':<22} {'dte':>5} {'basis%':>8} {'APR_notl%':>10} {'netAPR_cap%':>12}")
    print("-" * 60)
    for s, dte, basis, apr_n, net in scan_basis(fut, spot):
        print(f"{s:<22} {dte:>5.0f} {basis:>8.3f} {apr_n:>10.2f} {net:>12.2f}{flag(net)}")
    print()


def selftest():
    assert abs(funding_apr_notional(0.0001) - 10.95) < 1e-9, "funding APR mal"
    # basis: 1% a 90 dte -> ~4.06% APR notional, /2 - fee_drag
    dte = 90.0
    apr_n = 0.01 * 365 / dte * 100
    assert abs(apr_n - 4.0556) < 1e-3, "basis APR mal"
    fee_drag = FEE_ROUND_TRIP / CAPITAL_MULT * (365 / dte) * 100
    assert abs(fee_drag - 0.2028) < 1e-3, "fee drag mal"
    print("selftest OK")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", type=int, default=0, help="refrescar cada N segundos")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        selftest()
        return
    fut = ccxt.binanceusdm({"enableRateLimit": True})
    spot = ccxt.binance({"enableRateLimit": True})
    fut.load_markets()
    spot.load_markets()
    while True:
        render(fut, spot)
        if not args.watch:
            break
        time.sleep(args.watch)


if __name__ == "__main__":
    main()
