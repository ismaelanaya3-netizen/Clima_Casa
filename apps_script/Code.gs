/**
 * Clima Casa — receptor de datos en Google Sheets (Apps Script, Web App).
 *
 * Se publica como Aplicación web ("Ejecutar como: yo", "Acceso: cualquier
 * persona") DENTRO de la hoja de cálculo de destino (Extensiones → Apps Script).
 * Ver docs/ENVIO_REAL.md.
 *
 * Seguridad: el gateway manda un token compartido en el cuerpo. Se compara con
 * la propiedad de script TOKEN (Configuración del proyecto → Propiedades de la
 * secuencia de comandos). Sin TOKEN configurado se rechaza todo.
 *
 * POST (JSON):
 *   {"token": "...", "device": "clima-casa", "fw": "0.6.0-mpy",
 *    "cols": ["hab_principal_t", "hab_principal_h", …, "rtd_exterior_t"],
 *    "rows": [[1765684800, 27.84, 61.5, …, 24.1], …]}      ← ts = epoch Unix UTC
 *   {"token": "...", "test": true}                           ← solo valida el token
 * Respuesta: {"ok": true, "written": n, "skipped": m, "last_ts": …}
 *            {"ok": false, "error": "…"}
 *
 * Hoja: una pestaña por mes local (America/Bogota), p. ej. "2026-12", con
 * columnas ts, fecha_utc, fecha_local y <canal>_t / <canal>_h. Una columna
 * nueva (canal agregado) se añade al final del encabezado.
 * Idempotente: una fila cuyo ts ya está en la pestaña se ignora (cuenta como
 * "skipped"); así un reintento del gateway no duplica datos.
 *
 * El gateway hace POST a /exec; Google responde 302 hacia
 * script.googleusercontent.com y la respuesta JSON se lee con un GET a esa URL.
 */
const TZ = 'America/Bogota';

function doPost(e) {
  const lock = LockService.getScriptLock();
  try {
    const body = JSON.parse(e.postData.contents);
    const token = PropertiesService.getScriptProperties().getProperty('TOKEN');
    if (!token || body.token !== token) return out_({ ok: false, error: 'token' });
    if (body.test) {
      return out_({ ok: true, test: true, sheet: SpreadsheetApp.getActive().getName() });
    }
    if (!Array.isArray(body.cols) || !Array.isArray(body.rows)) {
      return out_({ ok: false, error: 'formato: faltan cols o rows' });
    }
    lock.waitLock(20000);
    const ss = SpreadsheetApp.getActive();
    const groups = {};
    let last = 0;
    for (const r of body.rows) {
      const ts = Number(r[0]);
      if (!(ts > 1.6e9) || r.length !== body.cols.length + 1) continue;
      if (ts > last) last = ts;
      const tab = Utilities.formatDate(new Date(ts * 1000), TZ, 'yyyy-MM');
      (groups[tab] = groups[tab] || []).push(r);
    }
    let written = 0, skipped = 0;
    for (const tab of Object.keys(groups).sort()) {
      const res = writeTab_(ss, tab, body.cols, groups[tab]);
      written += res[0];
      skipped += res[1];
    }
    return out_({ ok: true, written: written, skipped: skipped, last_ts: last || null });
  } catch (err) {
    return out_({ ok: false, error: String(err) });
  } finally {
    lock.releaseLock();
  }
}

/** GET a /exec en el navegador: confirma que la Web App está publicada. */
function doGet() {
  return out_({ ok: true, service: 'clima-casa', sheet: SpreadsheetApp.getActive().getName() });
}

function writeTab_(ss, name, cols, rows) {
  const want = ['ts', 'fecha_utc', 'fecha_local'].concat(cols);
  let sh = ss.getSheetByName(name);
  if (!sh) {
    sh = ss.insertSheet(name);
    sh.getRange(1, 1, 1, want.length).setValues([want]);
    sh.setFrozenRows(1);
  }
  let header = sh.getRange(1, 1, 1, Math.max(sh.getLastColumn(), 1)).getValues()[0];
  const missing = want.filter(c => header.indexOf(c) < 0);
  if (missing.length) {
    sh.getRange(1, header.length + 1, 1, missing.length).setValues([missing]);
    header = header.concat(missing);
  }
  const n = sh.getLastRow() - 1;
  const seen = new Set(n > 0 ? sh.getRange(2, 1, n, 1).getValues().map(v => Number(v[0])) : []);
  const idx = cols.map(c => header.indexOf(c));
  const outRows = [];
  let skipped = 0;
  for (const r of rows) {
    const ts = Number(r[0]);
    if (seen.has(ts)) { skipped++; continue; }
    seen.add(ts);
    const d = new Date(ts * 1000);
    const row = new Array(header.length).fill('');
    row[0] = ts;
    row[1] = Utilities.formatDate(d, 'UTC', 'yyyy-MM-dd HH:mm');
    row[2] = Utilities.formatDate(d, TZ, 'yyyy-MM-dd HH:mm');
    idx.forEach((j, k) => {
      const v = r[k + 1];
      row[j] = (v === null || v === undefined) ? '' : v;
    });
    outRows.push(row);
  }
  if (outRows.length) {
    outRows.sort((a, b) => a[0] - b[0]);
    sh.getRange(sh.getLastRow() + 1, 1, outRows.length, header.length).setValues(outRows);
  }
  return [outRows.length, skipped];
}

function out_(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}
