// Historial: carga incremental, gráfica con zoom y tabla equivalente.
import { $, HM, channels as CH, css, dark, el, getJson, num, when } from './util.js';

const SPAN = { '24h': 86400, '7d': 7 * 86400 }, STEP = { '24h': 300, '7d': 1800 };
const view = { range: '24h', field: 't', zoom: null };
let data = null, key = '', live = null, chart = null, selected = null;

const unit = () => view.field === 't' ? '°' : ' %';
const limits = id => view.field === 'h' ? [0, 100] : CH.range(id);
const shown = id => CH.hasSensor(id) && (view.field === 't' || CH.isBle(id));
const nowTs = () => live?.ts ?? Date.now() / 1000;

function loadSelection() {
  let saved = [];
  try { saved = JSON.parse(localStorage.ccSel || '[]'); } catch { /* selección dañada: la de fábrica */ }
  saved = saved.filter(id => CH.order.includes(id) && CH.hasSensor(id));
  selected = new Set(saved.length ? saved : CH.order.filter(id => CH.hasSensor(id) && (CH.isBle(id) || id === CH.data.exterior)));
}

function chips() {
  $('chips').replaceChildren(...CH.order.filter(shown).map(id => {
    const b = el('button', 'chip'), line = el('i');
    line.style.background = CH.color(id);
    b.append(line, CH.name(id));
    b.setAttribute('aria-pressed', selected.has(id));
    b.onclick = () => {
      if (!selected.delete(id)) selected.add(id);
      localStorage.ccSel = JSON.stringify([...selected]);
      chips();
      load(true);
    };
    return b;
  }));
}

// Con full=false solo pide desde la última fila, que en 7 días puede estar incompleta.
export async function load(full) {
  if (!selected) loadSelection();
  const ids = CH.order.filter(id => selected.has(id) && shown(id));
  if (!ids.length) { data = null; key = ''; draw(); $('hmsg').textContent = 'Elige uno o más canales.'; return; }
  const wanted = ids.join() + view.range, to = Math.floor(nowTs()), start = to - SPAN[view.range];
  const more = !full && data?.rows.length && key === wanted, from = more ? data.rows.at(-1)[0] : start;
  key = wanted;
  $('cv').classList.toggle('loading', !more);
  try {
    const j = await getJson('/api/history?' + new URLSearchParams({ ch: ids.join(), from, to, step: STEP[view.range] }));
    if (key !== wanted) return;                 // se cambió la selección mientras llegaba
    if (more) j.rows = data.rows.filter(r => r[0] < from && r[0] >= start).concat(j.rows);
    data = j;
    draw();
  } catch (e) {
    if (key !== wanted || more) return;         // al actualizar, queda la gráfica anterior
    data = null; key = '';
    draw();
    $('hmsg').textContent = 'No se pudo cargar el historial: ' + e.message;
  } finally {
    if (key === wanted || !key) $('cv').classList.remove('loading');
  }
}

// Valor de ahora: punto hueco unido con trazo punteado; no entra en la tabla.
function nowPoint(id, last) {
  if (!live || live.ts <= last) return null;
  const c = live.gateway.channels.find(c => c.id === id), y = c?.ok ? c[view.field] : null, [low, high] = limits(id);
  return { x: live.ts, y: y != null && y >= low && y <= high ? y : null, now: true };
}

function series(hidden) {
  if (!data) return [];
  const step = data.step, sets = [];
  data.cols.forEach((col, k) => {
    const cut = col.lastIndexOf('.'), id = col.slice(0, cut);
    if (col.slice(cut + 1) !== view.field) return;
    const [low, high] = limits(id), points = [], color = CH.color(id);
    let prev = null;
    for (const row of data.rows) {
      if (prev != null && row[0] - prev > 1.5 * step) points.push({ x: prev + step, y: null });   // hueco
      let y = row[k + 1];
      if (y != null && (y < low || y > high)) { hidden[id] = (hidden[id] || 0) + 1; y = null; }
      points.push({ x: row[0], y });
      prev = row[0];
    }
    const now = nowPoint(id, prev ?? -Infinity);
    if (now) {
      if (prev != null && now.x - prev > 3 * step) points.push({ x: prev + step, y: null });
      points.push(now);
    }
    const isNow = c => !!c.raw?.now, fill = c => isNow(c) ? css('--card') : color;
    sets.push({ label: CH.name(id), data: points, borderColor: color, backgroundColor: color, borderWidth: 2,
      pointRadius: c => isNow(c) ? 4 : 0, pointHoverRadius: 5, pointBorderWidth: 2, pointBorderColor: color,
      pointBackgroundColor: fill, pointHoverBackgroundColor: fill, pointHoverBorderColor: color,
      segment: { borderDash: c => c.p1.raw?.now ? [4, 4] : undefined }, spanGaps: false, borderJoinStyle: 'round' });
  });
  return sets;
}

const crosshair = { id: 'crosshair', afterDraw(c) {
  const active = c.tooltip?.getActiveElements();
  if (!active?.length) return;
  const { top, bottom } = c.chartArea, g = c.ctx, x = active[0].element.x;
  g.save(); g.strokeStyle = css('--axis'); g.lineWidth = 1;
  g.beginPath(); g.moveTo(x, top); g.lineTo(x, bottom); g.stroke(); g.restore();
} };

function frame() {
  const span = SPAN[view.range], low = nowTs() - span, high = nowTs() + span * .012;
  return { low, high, min: view.zoom?.min ?? low, max: view.zoom?.max ?? high };
}
function zoomed({ chart: c }) {
  const f = frame(), { min, max } = c.scales.x, tol = (f.high - f.low) * .002;
  view.zoom = min <= f.low + tol && max >= f.high - tol ? null : { min, max };
  $('rz').hidden = !view.zoom;
}

// Marcas en horas locales redondas según el tramo visible.
const STEPS = [300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800];
function ticks(axis) {
  const { min, max } = axis, offset = CH.data.tz_offset_s, n = Math.max(3, Math.min(7, Math.floor(axis.width / 70)));
  const step = STEPS.find(s => (max - min) / s <= n) || 604800, out = [];
  for (let t = Math.ceil((min + offset) / step) * step - offset; t <= max; t += step) out.push({ value: t });
  axis.ticks = out;
}
function tickLabel(v) {
  const midnight = (v + CH.data.tz_offset_s) % 86400 === 0;
  return when(v, midnight ? { weekday: 'short', day: 'numeric' } : HM);
}

function options() {
  const f = frame(), touch = matchMedia('(pointer:coarse)').matches, digits = view.field === 't' ? 1 : 0;
  return { animation: false, parsing: false, normalized: true, maintainAspectRatio: false,
    interaction: { mode: 'index', intersect: false },
    scales: {
      x: { type: 'linear', min: f.min, max: f.max, grid: { color: css('--grid') }, border: { color: css('--axis') },
        afterBuildTicks: ticks, ticks: { color: css('--mute'), maxRotation: 0, autoSkip: false, callback: tickLabel } },
      y: { grace: '5%', grid: { color: css('--grid') }, border: { display: false },
        ticks: { color: css('--mute'), callback: v => String(+v.toFixed(2)).replace('.', ',') + unit() } } },
    plugins: { legend: { display: false },
      tooltip: { usePointStyle: true, callbacks: {
        labelPointStyle: () => ({ pointStyle: 'line', rotation: 0 }),
        title: ([i]) => i.raw.now ? 'Ahora · ' + when(i.raw.x, HM)
          : when(i.raw.x, { weekday: 'short', day: 'numeric' }) + ', ' + when(i.raw.x, HM) + '–' + when(i.raw.x + data.step, HM),
        label: i => ' ' + num(i.parsed.y, digits, unit()) + '  ' + i.dataset.label } },
      zoom: { limits: { x: { min: f.low, max: f.high, minRange: view.range === '24h' ? 1800 : 10800 } },
        zoom: { mode: 'x', onZoomComplete: zoomed, pinch: { enabled: true }, wheel: { enabled: !touch, modifierKey: 'ctrl' },
          drag: { enabled: !touch, threshold: 8, backgroundColor: 'rgba(51,140,237,.15)' } },
        pan: { enabled: true, mode: 'x', modifierKey: touch ? null : 'shift', onPanComplete: zoomed } } } };
}

function draw() {
  const hidden = {}, sets = series(hidden), out = Object.keys(hidden);
  $('hmsg').textContent = !data?.rows.length ? 'Sin registros en este rango.' : out.length
    ? 'Se ocultaron valores fuera de rango: ' + out.map(id => CH.name(id) + ' (' + hidden[id] + ')').join(', ') + '.' : '';
  if ($('tv').open) table(); else $('tbl').replaceChildren();
  chart?.destroy();
  chart = new Chart($('ch'), { type: 'line', data: { datasets: sets }, options: options(), plugins: [crosshair] });
  chart.canvas.style.touchAction = 'pan-y';     // el desplazamiento vertical es de la página
}

function table() {
  if (!data) return $('tbl').replaceChildren();
  const cols = data.cols.map((c, i) => [c.slice(0, c.lastIndexOf('.')), c.slice(c.lastIndexOf('.') + 1), i + 1])
    .filter(c => c[1] === view.field);
  const t = el('table'), head = el('thead'), hr = el('tr'), body = el('tbody');
  hr.append(el('th', null, 'Hora'), ...cols.map(c => el('th', null, CH.name(c[0]))));
  head.append(hr);
  for (const row of [...data.rows].reverse()) {
    const tr = el('tr');
    tr.append(el('td', null, when(row[0], { weekday: 'short', ...HM })), ...cols.map(c => el('td', null, num(row[c[2]], 1, unit()))));
    body.append(tr);
  }
  t.append(head, body);
  $('tbl').replaceChildren(t);
}

// Cada sondeo solo mueve el punto «ahora», sin rehacer la gráfica ni el zoom.
export function setLive(j) {
  live = j;
  if (!chart || !data) return;
  const sets = series({}), f = frame();
  if (sets.length !== chart.data.datasets.length) return draw();
  sets.forEach((s, i) => { chart.data.datasets[i].data = s.data; });
  Object.assign(chart.options.scales.x, { min: f.min, max: f.max });
  Object.assign(chart.options.plugins.zoom.limits.x, { min: f.low, max: f.high });
  chart.update('none');
}

export function start() {
  loadSelection();
  chips();
  for (const [group, name] of [['rng', 'range'], ['var', 'field']]) {
    const buttons = [...$(group).querySelectorAll('button')];
    for (const b of buttons) b.onclick = () => {
      if (name === 'range' && view.range !== b.dataset.v) { view.zoom = null; $('rz').hidden = true; }
      view[name] = b.dataset.v;
      buttons.forEach(x => x.setAttribute('aria-pressed', x === b));
      chips();
      load(true);
    };
  }
  $('rz').onclick = () => { view.zoom = null; $('rz').hidden = true; draw(); };
  $('tv').addEventListener('toggle', table);
  dark.addEventListener('change', () => { chips(); draw(); });
}
