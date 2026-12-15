// page_minimal.h — Página mínima de la fase 1.5 (embebida en el firmware).
//
// Tarjetas por canal a partir de /api/latest, refresco cada 10 s y lista de
// sensores sin asignar con su MAC. El dashboard completo (gráficas,
// "¿Ventilar ahora?") se sirve desde LittleFS en la fase 4.
#pragma once

namespace cc::web {

static const char kPageMinimal[] = R"HTML(<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Clima Casa</title>
<style>
:root{--bg:#f4f5f7;--card:#fff;--ink:#1d2433;--mute:#6b7385;--ok:#2e9d5b;--warn:#d98e04;--bad:#d64545}
@media(prefers-color-scheme:dark){:root{--bg:#12151c;--card:#1c212b;--ink:#e8ebf2;--mute:#9aa3b5}}
*{box-sizing:border-box}body{margin:0;font:15px/1.35 system-ui,sans-serif;background:var(--bg);color:var(--ink)}
header{padding:14px 16px 4px}h1{font-size:20px;margin:0}#st{color:var(--mute);font-size:13px}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px;padding:12px 16px}
.c{background:var(--card);border-radius:12px;padding:12px;border-left:5px solid transparent}
.c.stale{opacity:.55}.n{font-size:13px;color:var(--mute)}.t{font-size:32px;font-weight:600;margin:2px 0}
.m{font-size:13px;color:var(--mute)}.g{border-left-color:var(--ok)}.a{border-left-color:var(--warn)}.r{border-left-color:var(--bad)}
section{padding:0 16px 20px;overflow-x:auto}h2{font-size:15px;margin:10px 0 6px}
table{width:100%;border-collapse:collapse;background:var(--card);border-radius:12px;font-size:13px}
td,th{padding:6px 8px;text-align:left;white-space:nowrap}th{color:var(--mute);font-weight:500}code{font-size:12px}
</style></head><body>
<header><h1>Clima Casa</h1><div id="st">Cargando…</div></header>
<main id="cards"></main>
<section id="un" hidden><h2>Sensores sin asignar</h2>
<table><thead><tr><th>MAC</th><th>T</th><th>H</th><th>Bat</th><th>RSSI</th></tr></thead><tbody id="ut"></tbody></table></section>
<script>
const BABY='hab_bebe',T_AMBER=24,T_RED=26;
const f=(v,d,u)=>v==null?'—':v.toFixed(d)+u;
const age=s=>s==null?'sin datos':s<90?'hace '+s+' s':s<5400?'hace '+Math.round(s/60)+' min':'hace '+Math.round(s/3600)+' h';
function el(tag,cls,txt){const e=document.createElement(tag);if(cls)e.className=cls;if(txt!=null)e.textContent=txt;return e}
function card(c,d){
  const e=el('div','c');
  if(!c.ok)e.classList.add('stale');
  if(c.id===BABY&&c.t!=null)e.classList.add(c.t>T_RED?'r':c.t>=T_AMBER?'a':'g');
  e.append(el('div','n',c.name),el('div','t',f(c.t,1,'°')));
  if(c.h!=null||c.bat!=null){  // las PT100 no tienen humedad ni batería
    let m='H '+f(c.h,0,'%');if(c.bat!=null)m+=' · 🔋'+c.bat+'%';
    e.append(el('div','m',m))}
  let m2=age(c.age_s);if(d!=null)m2+=' · Δext '+(d>0?'+':'')+d.toFixed(1)+'°';
  e.append(el('div','m',m2));
  return e;
}
async function load(){
  try{
    const r=await fetch('/api/latest',{cache:'no-store'});const j=await r.json();
    const cards=document.getElementById('cards');cards.replaceChildren();
    for(const c of j.channels)cards.append(card(c,j.delta_ext[c.id]));
    const ut=document.getElementById('ut');ut.replaceChildren();
    for(const u of j.unassigned){const tr=el('tr');
      const td=el('td');td.append(el('code',null,u.mac));tr.append(td);
      for(const v of[f(u.t,2,'°'),f(u.h,1,'%'),u.bat==null?'—':u.bat+'%',u.rssi+' dBm'])tr.append(el('td',null,v));
      ut.append(tr)}
    document.getElementById('un').hidden=!j.unassigned.length;
    const when=j.ts?new Date(j.ts*1000).toLocaleTimeString('es-CO',{timeZone:'America/Bogota'}):'sin hora (NTP)';
    document.getElementById('st').textContent='Actualizado '+when;
  }catch(e){document.getElementById('st').textContent='Sin conexión con el gateway'}
}
load();setInterval(load,10000);
</script></body></html>)HTML";

}  // namespace cc::web
