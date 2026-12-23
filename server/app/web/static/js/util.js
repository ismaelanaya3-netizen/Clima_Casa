// Utilidades compartidas: DOM, formatos, colores y estado de los canales.
export const $ = id => document.getElementById(id);
export const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
export const dark = matchMedia('(prefers-color-scheme: dark)');
const TZ = 'America/Bogota';

// Paleta categórica validada (claro / oscuro) en orden fijo: el color sigue al
// canal (su posición en el ESP32), nunca al orden de selección.
const LIGHT = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'];
const DARK = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'];

export function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
export const num = (v, digits, unit) => v == null ? '—' : v.toFixed(digits).replace('.', ',') + unit;
export const when = (ts, options) => new Date(ts * 1000).toLocaleString('es-CO', { timeZone: TZ, ...options });
export const HM = { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' };
export const age = s => s == null ? 'sin datos' : 'hace ' + (s < 60 ? s + ' s' : s < 3600 ? Math.floor(s / 60) + ' min'
  : s < 86400 ? Math.floor(s / 3600) + ' h' : Math.floor(s / 86400) + ' d');

export async function getJson(url) {
  const r = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || 'HTTP ' + r.status);
  return data;
}

// Canales según /api/channels del ESP32 (nombres, tipo, rangos y umbrales).
export const channels = {
  data: null, order: [], kind: {},
  set(data) {
    this.data = data;
    this.order = data.list.map(c => c.id);
    this.kind = Object.fromEntries(data.list.map(c => [c.id, c.kind]));
  },
  name(id) { return this.data.channels[id]?.name || id; },
  isBle(id) { return this.kind[id] === 'ble'; },
  // Un BLE sin MAC no tiene sensor puesto.
  hasSensor(id) { return !this.isBle(id) || !!this.data.channels[id]?.mac; },
  color(id) {
    const i = this.order.indexOf(id);
    return i >= 0 && i < 8 ? (dark.matches ? DARK : LIGHT)[i] : css('--mute');
  },
  // Rango plausible del canal, dentro del rango del sensor.
  range(id) {
    const c = this.data.channels[id] || {}, s = this.data.sensor_range?.[this.kind[id]] || [-40, 125];
    return [Math.max(c.t_min ?? s[0], s[0]), Math.min(c.t_max ?? s[1], s[1])];
  },
  implausible(id, t) {
    if (t == null) return false;
    const [low, high] = this.range(id);
    return t < low || t > high;
  },
};
