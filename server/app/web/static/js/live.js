// Valores actuales: tarjetas, «¿ventilar?» y avisos. Mismas reglas que el
// dashboard del ESP32 (docs/API.md → Dashboard).
import { $, age, channels as CH, css, el, num, when } from './util.js';

function tag(status, text) {
  const t = el('div', 'tag'), d = el('span', 'dot');
  d.style.background = css('--' + status);
  t.append(d, text);
  return t;
}

// Bebé: rojo POR ENCIMA de baby_red; los demás BLE, DESDE adult_red. PT100: nada.
function comfort(c) {
  if (c.t == null || !CH.isBle(c.id)) return null;
  const th = CH.data.thresholds, baby = c.id === CH.data.baby;
  const hot = baby ? c.t > th.baby_red : c.t >= th.adult_red;
  const warm = c.t >= (baby ? th.baby_amber : th.adult_amber);
  return hot ? ['bad', 'Caliente'] : warm ? ['warn', 'Tibio'] : ['good', 'Fresco'];
}

function card(c, delta) {
  const e = el('div', 'box c' + (c.ok ? '' : ' stale'));
  const state = CH.implausible(c.id, c.t) ? ['warn', 'Fuera de rango'] : comfort(c);
  e.append(el('div', 'n', c.name), el('div', 't', num(c.t, 1, '°')), state ? tag(...state) : el('div', 'tag'));
  if (state) e.style.borderLeftColor = css('--' + state[0]);
  if (CH.isBle(c.id)) e.append(el('div', 'm', 'H ' + num(c.h, 0, ' %') + (c.bat == null ? '' : ' · 🔋' + c.bat + ' %')));
  const foot = el('div', 'm ft');               // dos partes que no se parten por dentro
  foot.append(el('span', null, age(c.age_s)));
  if (delta != null) foot.append(' ', el('span', null, 'Δext ' + (delta > 0 ? '+' : '') + num(delta, 1, '°')));
  e.append(foot);
  return e;
}

function setVent(status, title, detail) {
  $('vdot').style.background = status ? css('--' + status) : '';
  $('vt').textContent = title;
  $('vd').textContent = detail;
}

function vent(list) {
  const ext = list.find(c => c.id === CH.data.exterior), none = '¿Ventilar ahora? —';
  if (!ext?.ok) return setVent(null, none, 'Sin dato del exterior.');
  if (CH.implausible(ext.id, ext.t)) return setVent('warn', none, 'El exterior marca ' + num(ext.t, 1, '°') + ', fuera de rango: revisa la sonda.');
  const inside = list.filter(c => c.ok && CH.isBle(c.id) && !CH.implausible(c.id, c.t));
  if (!inside.length) return setVent(null, none, 'Faltan datos de los sensores interiores.');
  const baby = inside.find(c => c.id === CH.data.baby);
  const ref = baby ? baby.t : inside.reduce((a, c) => a + c.t, 0) / inside.length;
  const name = baby ? baby.name : 'el promedio interior', diff = ref - ext.t, margin = CH.data.thresholds.vent_margin;
  const out = 'Afuera (' + num(ext.t, 1, '°') + ') está ';
  if (diff >= margin) setVent('good', 'Sí, ventilar', out + num(diff, 1, '°') + ' más fresco que ' + name + '.');
  else if (diff > 0) setVent('serious', 'No ventilar', out + 'apenas ' + num(diff, 1, '°') + ' más fresco que ' + name + '.');
  else setVent('serious', 'No ventilar', out + num(-diff, 1, '°') + ' más caliente que ' + name + '.');
}

// Primero la cuna; luego BLE con dato, BLE sin dato y PT100.
function sorted(list) {
  const group = c => c.id === CH.data.baby ? 0 : CH.isBle(c.id) ? (c.t != null ? 1 : 2) : 3;
  return [...list].sort((a, b) => group(a) - group(b));      // sort es estable
}

export function renderLive(j) {
  const list = j.gateway.channels, ext = list.find(c => c.id === CH.data.exterior);
  const badExt = !ext || CH.implausible(ext.id, ext.t), cards = [], empty = [];
  for (const c of sorted(list)) {
    if (!CH.hasSensor(c.id)) { empty.push(c.name); continue; }
    cards.push(card(c, badExt || CH.implausible(c.id, c.t) ? null : j.gateway.delta_ext[c.id]));
  }
  $('cards').replaceChildren(...cards);
  $('empty').hidden = !empty.length;
  $('esum').textContent = 'Canales sin sensor (' + empty.length + ')';
  $('elist').textContent = empty.join(' · ');
  vent(list);
}

export function renderStatus(j) {
  const g = j.gateway, t = j.tablet, parts = ['Actualizado ' + when(j.ts, { hour: '2-digit', minute: '2-digit' })];
  if (t.bat_pct != null) parts.push('tableta ' + t.bat_pct + ' %' + (t.plugged ? ' (conectada)' : ' (con batería)'));
  $('status').textContent = parts.join(' · ');
  const notices = [];
  if (!g.ok) notices.push(g.age_s == null ? 'El ESP32 no responde y aún no hay datos.'
    : 'El ESP32 no responde: último dato ' + age(g.age_s) + '.');
  if (t.plugged === false) notices.push('La tableta está sin cargador: ' + (t.bat_pct ?? '—') + ' % de batería.');
  $('notice').hidden = !notices.length;
  $('notice').textContent = notices.join(' ');
}
