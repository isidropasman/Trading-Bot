"""Dashboard friendly del bot, en espanol. Lee la API de freqtrade y la traduce a
lenguaje simple. Corre en su propio puerto y se actualiza solo.

Uso:  .venv/bin/python ui/dashboard.py   ->   abrir http://127.0.0.1:8090
"""
import json
import os

import requests
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
cfg = json.load(open(os.path.join(ROOT, "user_data", "config_bybit.json")))["api_server"]
BASE = f"http://{cfg['listen_ip_address']}:{cfg['listen_port']}/api/v1"
AUTH = (cfg["username"], cfg["password"])

app = FastAPI()
_token = {"v": None}


def _login():
    r = requests.post(f"{BASE}/token/login", auth=AUTH, timeout=5)
    r.raise_for_status()
    _token["v"] = r.json()["access_token"]


def api(path):
    if not _token["v"]:
        _login()
    h = {"Authorization": f"Bearer {_token['v']}"}
    r = requests.get(f"{BASE}/{path}", headers=h, timeout=5)
    if r.status_code == 401:               # token vencido -> re-login y reintento
        _login()
        h = {"Authorization": f"Bearer {_token['v']}"}
        r = requests.get(f"{BASE}/{path}", headers=h, timeout=5)
    r.raise_for_status()
    return r.json()


@app.get("/data")
def data():
    try:
        conf = api("show_config")
        profit = api("profit")
        balance = api("balance")
        status = api("status")
    except Exception as e:
        return JSONResponse({"error": str(e)})
    abiertas = [{
        "moneda": t["pair"].split("/")[0],
        "invertido": round(t.get("stake_amount") or 0, 2),
        "gan_abs": round(t.get("profit_abs") or 0, 2),
        "gan_pct": round((t.get("profit_ratio") or 0) * 100, 2),
    } for t in status]
    cerradas = profit.get("closed_trade_count", 0)
    ganadas = profit.get("winning_trades", 0)
    perdidas = profit.get("losing_trades", 0)
    return {
        "corriendo": conf.get("state") == "running",
        "simulacion": conf.get("dry_run", True),
        "balance": round(balance.get("total", 0), 2),
        "moneda": conf.get("stake_currency", "USDT"),
        "gan_total_abs": round(profit.get("profit_all_coin", 0), 2),
        "gan_total_pct": round(profit.get("profit_all_percent", 0), 2),
        "abiertas": abiertas,
        "cerradas": cerradas,
        "ganadas": ganadas,
        "perdidas": perdidas,
        "winrate": round(100 * ganadas / cerradas, 1) if cerradas else 0,
    }


@app.get("/", response_class=HTMLResponse)
def index():
    return HTML


HTML = """<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mi Bot de Trading</title>
<style>
  :root{--ok:#16a34a;--bad:#dc2626;--ink:#0f172a;--mut:#64748b;--line:#e2e8f0;--bg:#f1f5f9}
  *{box-sizing:border-box;margin:0}
  body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--ink);padding:24px;max-width:760px;margin:0 auto}
  h1{font-size:22px;display:flex;align-items:center;gap:10px}
  .dot{width:12px;height:12px;border-radius:50%}
  .on{background:var(--ok);box-shadow:0 0 0 4px #16a34a22}.off{background:var(--bad)}
  .sim{background:#fef9c3;color:#854d0e;border:1px solid #fde047;border-radius:10px;padding:10px 14px;font-size:14px;margin:14px 0}
  .grid{display:grid;gap:14px;grid-template-columns:1fr 1fr}
  .card{background:#fff;border:1px solid var(--line);border-radius:16px;padding:18px}
  .card.full{grid-column:1/-1}
  .label{font-size:13px;color:var(--mut);margin-bottom:6px}
  .big{font-size:34px;font-weight:700}
  .pl{font-size:18px;font-weight:600;margin-top:4px}
  table{width:100%;border-collapse:collapse;font-size:14px}
  th,td{text-align:left;padding:8px 6px;border-bottom:1px solid var(--line)}
  th{color:var(--mut);font-weight:500}
  td.r,th.r{text-align:right}
  .pos{color:var(--ok)}.neg{color:var(--bad)}
  .empty{color:var(--mut);text-align:center;padding:22px}
  .stat{display:flex;justify-content:space-between;padding:6px 0;border-bottom:1px solid var(--line);font-size:14px}
  .foot{color:var(--mut);font-size:12px;margin-top:16px;line-height:1.6}
</style></head><body>
<h1><span id="dot" class="dot off"></span> Mi Bot de Trading</h1>
<div id="sim" class="sim"></div>
<div class="grid">
  <div class="card full">
    <div class="label">Tu billetera (simulada)</div>
    <div class="big"><span id="bal">—</span> <span id="cur" style="font-size:18px;color:var(--mut)"></span></div>
    <div class="pl" id="pl">—</div>
  </div>
  <div class="card full">
    <div class="label">Operaciones abiertas ahora</div>
    <div id="open"></div>
  </div>
  <div class="card"><div class="label">Operaciones cerradas</div><div id="stats"></div></div>
  <div class="card"><div class="label">¿Cómo viene?</div><div id="rate"></div></div>
</div>
<div class="foot" id="foot"></div>
<script>
const $=id=>document.getElementById(id);
const money=n=>(n>=0?'+':'')+n.toFixed(2);
async function tick(){
  let d; try{ d=await (await fetch('/data')).json(); }catch(e){ return; }
  if(d.error){ $('foot').textContent='No puedo conectar con el bot: '+d.error; return; }
  $('dot').className='dot '+(d.corriendo?'on':'off');
  $('sim').innerHTML = d.simulacion
    ? '🟡 <b>Modo simulación</b> — el bot opera con plata falsa y precios reales. Cero riesgo, es para aprender cómo se comporta.'
    : '🔴 <b>Modo real</b> — está operando con plata de verdad.';
  $('bal').textContent=d.balance.toLocaleString(); $('cur').textContent=d.moneda;
  const cls=d.gan_total_abs>=0?'pos':'neg';
  $('pl').className='pl '+cls;
  $('pl').textContent=(d.gan_total_abs>=0?'Vas ganando ':'Vas perdiendo ')+money(d.gan_total_abs)+' '+d.moneda+' ('+money(d.gan_total_pct)+'%)';
  if(d.abiertas.length){
    let rows=d.abiertas.map(t=>{const c=t.gan_abs>=0?'pos':'neg';
      return `<tr><td><b>${t.moneda}</b></td><td class=r>${t.invertido} ${d.moneda}</td>
      <td class="r ${c}">${money(t.gan_abs)} (${money(t.gan_pct)}%)</td></tr>`}).join('');
    $('open').innerHTML=`<table><tr><th>Moneda</th><th class=r>Invertido</th><th class=r>Ganancia/Pérdida</th></tr>${rows}</table>`;
  } else $('open').innerHTML=`<div class="empty">🕐 El bot está esperando una buena oportunidad para entrar.<br>Cuando vea una señal, va a abrir una operación y la vas a ver acá.</div>`;
  $('stats').innerHTML=`<div class="stat"><span>Total cerradas</span><b>${d.cerradas}</b></div>
    <div class="stat"><span>✅ Ganadas</span><b class="pos">${d.ganadas}</b></div>
    <div class="stat"><span>❌ Perdidas</span><b class="neg">${d.perdidas}</b></div>`;
  $('rate').innerHTML = d.cerradas
    ? `<div class="big" style="font-size:40px">${d.winrate}%</div><div class="label">de las operaciones cerradas terminaron en ganancia</div>`
    : `<div class="empty">Todavía no cerró ninguna operación.</div>`;
  $('foot').innerHTML='Se actualiza solo cada 5 segundos. ·  Verde = ganás, rojo = perdés. ·  "Invertido" es cuánto puso el bot en esa moneda.';
}
tick(); setInterval(tick,5000);
</script></body></html>"""

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8090, log_level="warning")
