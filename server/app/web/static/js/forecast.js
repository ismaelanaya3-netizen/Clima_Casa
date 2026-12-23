// Pronóstico de Open-Meteo: ahora, próximas 24 horas y 7 días.
import { $, age, el, num, when } from './util.js';

// Código WMO → icono; el texto en español viene del servidor.
function icon(code, night) {
  if (code == null) return '·';
  if (code <= 1) return night ? '🌙' : '☀️';
  if (code === 2) return night ? '☁️' : '⛅';
  if (code === 3) return '☁️';
  if (code <= 48) return '🌫️';
  if (code <= 57) return '🌦️';
  if (code >= 95) return '⛈️';
  return '🌧️';
}
function iconEl(code, text, night) {
  const e = el('div', 'ico', icon(code, night));
  e.setAttribute('role', 'img');
  e.setAttribute('aria-label', text || 'sin dato');
  e.title = text || '';
  return e;
}
const isNight = (ts, days) => {
  const d = days.find(d => ts >= d.ts && ts < d.ts + 86400);
  return !!d && (ts < d.sunrise || ts >= d.sunset);
};

export function renderForecast(f) {
  $('fc').hidden = !f;
  if (!f) return $('now').replaceChildren(el('div', 'm', 'Pronóstico no disponible.'));
  const n = f.now, today = f.daily[0], info = el('div'), line = [n.text];
  if (today) line.push('máx ' + num(today.t_max, 0, '°') + ' · mín ' + num(today.t_min, 0, '°'));
  info.append(el('div', 'm', 'Medellín, según Open-Meteo'), el('div', 't', num(n.t, 1, '°')),
    el('div', 'm', line.filter(Boolean).join(' · ')));
  $('now').replaceChildren(iconEl(n.code, n.text, n.is_day === false), info);

  $('hours').replaceChildren(...f.hourly.slice(0, 24).map(h => {
    const e = el('div', 'hr');
    e.append(el('div', 'm', when(h.ts, { hour: '2-digit', hourCycle: 'h23' }) + ' h'),
      iconEl(h.code, h.text, isNight(h.ts, f.daily)), el('b', null, num(h.t, 0, '°')),
      el('div', 'm', '💧' + num(h.rain_pct, 0, ' %')));
    return e;
  }));

  const head = el('tr'), body = el('tbody'), thead = el('thead');
  for (const t of ['Día', 'Tiempo', 'Mín', 'Máx', 'Lluvia', 'Cantidad']) head.append(el('th', null, t));
  thead.append(head);
  for (const d of f.daily) {
    const tr = el('tr');
    for (const v of [when(d.ts, { weekday: 'short', day: 'numeric' }), icon(d.code) + ' ' + (d.text || '—'),
      num(d.t_min, 0, '°'), num(d.t_max, 0, '°'), num(d.rain_pct, 0, ' %'), num(d.rain_mm, 1, ' mm')]) tr.append(el('td', null, v));
    body.append(tr);
  }
  $('days').replaceChildren(thead, body);
  $('fsrc').textContent = 'Datos de Open-Meteo.com (CC BY 4.0), actualizados ' + age(f.age_s) + '.';
}
