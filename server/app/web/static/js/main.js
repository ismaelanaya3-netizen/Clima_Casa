// Arranque y refresco: /api/clima cada 30 s; historial, solo lo nuevo, cada 5 min.
import { $, channels, getJson } from './util.js';
import { renderForecast } from './forecast.js';
import { load, setLive, start } from './history.js';
import { renderLive, renderStatus } from './live.js';

const LIVE_MS = 30000, HISTORY_MS = 300000;
let historyAt = 0;

async function refresh() {
  let j;
  try {
    j = await getJson('/api/clima');
    if (!channels.data) {
      renderForecast(j.forecast);               // sirve aunque el ESP32 nunca haya respondido
      renderStatus(j);
      channels.set(await getJson('/api/channels'));
      start();
    }
  } catch (e) {
    // Los últimos valores quedan en pantalla.
    if (!j) $('status').textContent = 'Sin conexión con el servidor; reintentando…';
    return;
  }
  renderStatus(j);
  renderLive(j);
  renderForecast(j.forecast);
  setLive(j);
  if (Date.now() - historyAt >= HISTORY_MS) {
    const first = !historyAt;
    historyAt = Date.now();
    load(first);
  }
}

const tick = () => { if (!document.hidden) refresh(); };
refresh();
setInterval(tick, LIVE_MS);
document.addEventListener('visibilitychange', tick);
