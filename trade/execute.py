"""Mesa de operaciones por API (Bybit + ccxt).

Lee las claves de .env (nunca del chat, nunca commiteado). El comando `check` es
read-only (verifica conexion + balance). `buy` ejecuta una compra real de mercado,
y por seguridad NO hace nada sin --confirm (sin el flag solo muestra el plan).

Uso:
  python trade/execute.py check
  python trade/execute.py buy --cost 20 --symbol BTC/USDT            # dry-run (muestra plan)
  python trade/execute.py buy --cost 20 --symbol BTC/USDT --confirm  # ejecuta de verdad
"""
import argparse
import os
import sys

import ccxt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_env(path):
    env = {}
    if os.path.exists(path):
        for line in open(path):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def get_exchange():
    env = load_env(os.path.join(ROOT, ".env"))
    key = env.get("BYBIT_API_KEY") or os.environ.get("BYBIT_API_KEY")
    sec = env.get("BYBIT_API_SECRET") or os.environ.get("BYBIT_API_SECRET")
    if not key or not sec:
        sys.exit("Faltan claves. Pone BYBIT_API_KEY y BYBIT_API_SECRET en .env (ver instrucciones).")
    return ccxt.bybit({
        "apiKey": key, "secret": sec, "enableRateLimit": True,
        "options": {"defaultType": "spot"},
    })


def cmd_check(ex):
    bal = ex.fetch_balance()
    usdt = (bal.get("USDT") or {}).get("free") or (bal.get("total") or {}).get("USDT") or 0
    print("Conexion OK (claves validas).")
    print(f"  USDT disponible (spot): {usdt}")
    for s in ("BTC/USDT", "ETH/USDT"):
        print(f"  {s}: {ex.fetch_ticker(s)['last']}")


def cmd_buy(ex, cost, symbol, confirm):
    px = ex.fetch_ticker(symbol)["last"]
    base = symbol.split("/")[0]
    print(f"PLAN: market BUY ~{cost} USDT de {symbol} @ ~{px}  (~{cost/px:.8f} {base})")
    if not confirm:
        print("  dry-run — agrega --confirm para ejecutar la compra real.")
        return
    order = ex.create_market_buy_order_with_cost(symbol, cost)
    print(f"EJECUTADA: id={order.get('id')} status={order.get('status')} "
          f"filled={order.get('filled')} cost={order.get('cost')}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    b = sub.add_parser("buy")
    b.add_argument("--cost", type=float, required=True, help="monto en USDT a gastar")
    b.add_argument("--symbol", default="BTC/USDT")
    b.add_argument("--confirm", action="store_true", help="ejecutar de verdad (sin esto es dry-run)")
    args = ap.parse_args()
    ex = get_exchange()
    if args.cmd == "check":
        cmd_check(ex)
    else:
        cmd_buy(ex, args.cost, args.symbol, args.confirm)


if __name__ == "__main__":
    main()
