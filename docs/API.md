# API y dashboard

Rutas en [README → API](../README.md#api). Aquí, el detalle.

Ejemplo de `/api/latest`:

```json
{
  "v": 1, "ts": 1765684800, "uptime_s": 3600,
  "channels": [
    {"id": "hab_principal", "name": "Habitación principal (cuna)", "t": 27.84, "h": 61.2,
     "bat": 92, "rssi": -71, "age_s": 45, "ok": true},
    {"id": "rtd_exterior", "name": "Exterior sombra", "t": 24.1, "h": null,
     "bat": null, "rssi": null, "age_s": 12, "ok": true}
  ],
  "delta_ext": {"hab_principal": 3.74},
  "unassigned": [{"mac": "A4:C1:38:12:34:56", "t": 25.31, "h": 57.9, "bat": 100,
                  "rssi": -62, "age_s": 3}]
}
```

- `ts`: epoch Unix UTC (MicroPython cuenta desde 2000; se convierte), o `null`
  mientras no haya hora por NTP.
- Cada canal trae siempre las 8 claves; un dato que falta va como `null`, nunca como 0.
- `ok`: hay temperatura y tiene menos de 15 min.
- `delta_ext`: canal menos exterior, solo para canales `ok` y si el exterior está `ok`.
- `unassigned`: sensores BTHome cuya MAC no está en ningún canal (ver
  [docs/FLASHEO_PVVX.md](FLASHEO_PVVX.md)).
- Compatibilidad: se pueden **agregar** campos. Quitar o renombrar un campo obliga a subir `v`.

**`/api/history`** — todos los parámetros son opcionales:

- `ch`: ids separados por coma (por defecto, todos, en el orden de `config.CHANNELS`).
- `to`: por defecto ahora (o el último registro si no hay hora); `from`: por defecto
  `to − 24 h`. Un rango de más de 7 días se **recorta** y la respuesta trae el `from` real.
- `step`: 300 por defecto; se redondea hacia arriba a un múltiplo de 300 (máx. 86400) y
  cada fila es el promedio de los registros de ese intervalo (alineado a UTC).

```json
{"v":1,"from":1765598400,"to":1765684800,"step":300,"tz_offset_s":-18000,
 "cols":["hab_principal.t","hab_principal.h","rtd_exterior.t"],
 "rows":[[1765598400,27.84,61.5,24.1],[1765598700,27.81,61.5,null]]}
```

- `ts` de cada fila = inicio del intervalo (epoch UTC). Solo hay filas donde hay
  registros: un hueco en el tiempo = gateway apagado o sin hora. `null` = sin dato.
- Los valores llevan la calibración vigente **cuando se guardaron** (cambiar un offset
  no reescribe el historial).
- Se lee de la flash **un registro a la vez** y se envía por partes: 7 días a paso de
  5 min (2016 filas) no ocupan más RAM que 24 h. El dashboard usa 300 s para 24 h y
  1800 s para 7 días (336 filas).

**`POST /api/config`** — cabecera `Authorization: Bearer <API_TOKEN>` (o `X-Token`),
cuerpo JSON de hasta 2 KB, cambios parciales:

```json
{"channels": {"hab_principal": {"name": "Habitación principal (cuna)", "mac": "A4:C1:38:12:34:56",
                           "t_off": -0.3, "h_off": 1.5},
              "rtd_exterior": {"t_off": 0.1, "t_min": 5, "t_max": 45}},
 "thresholds": {"baby_amber": 24, "baby_red": 26, "adult_amber": 26, "adult_red": 28}}
```

- Se valida **todo antes de aplicar nada**: un campo malo → 400 con el motivo y no
  cambia nada. Límites: nombre 1–32 caracteres, offset T ±10 °C, offset H ±20 %, MAC
  única (no puede estar en dos canales), `baby_red > baby_amber`, `adult_red > adult_amber`, `alert_t_off <
  alert_t_on`. `"mac": ""` desasigna. Rango plausible `t_min`/`t_max` (°C): dentro
  del rango del sensor (BLE 0 a 60, PT100 −40 a 125; `/api/channels` →
  `sensor_range`) y `t_max − t_min ≥ 1`. Por defecto sale de `config.PLAUSIBLE_C`:
  interiores (BLE) 10 a 45, exterior 5 a 45, culata 5 a 70.
- Sin `API_TOKEN` en `secrets.py` (o con el de la plantilla) la edición está
  deshabilitada (403). Token equivocado → 401.
- Se guarda en `/config.json` (archivo temporal + renombrar) y se aplica al
  instante. **`/config.json` manda sobre `config.py`** al arrancar: para volver a los
  valores de `config.py`, borrar `/config.json` de la tarjeta.
- Los canales (id, tipo, orden) no se cambian por la API: definen el formato del registro.

### Dashboard

- Recuadro **«¿Ventilar ahora?»**: compara el exterior con el canal `BABY_ID` (o,
  sin ella, el promedio de los sensores BLE con dato). «Sí» si afuera está al menos
  `vent_margin` (0,5 °C) más fresco.
- Tarjetas, todas de la misma altura, en este orden: el canal `BABY_ID` (hoy
  `hab_principal`, la cuna), los BLE con dato, los BLE asignados sin dato y las
  PT100. Muestran T, H, batería, antigüedad y Δ con el exterior. Las BLE llevan
  estado de confort (color y texto, umbrales editables en Configuración):
  `BABY_ID` con los de bebé (Fresco < 24 °C ≤ Tibio ≤ 26 °C < Caliente) y las demás
  con los de adulto (Fresco < 26 °C ≤ Tibio < 28 °C ≤ Caliente). Las PT100 no
  llevan estado.
  Los BLE **sin MAC** no tienen tarjeta ni botón en la gráfica: quedan en la fila
  plegada «Canales sin sensor».
- Historial 24 h / 7 días, temperatura o humedad, canales a elección (los botones
  son la leyenda; el color sigue al canal). Por defecto: `BABY_ID`, los BLE con MAC
  y el exterior (la elección se recuerda en el navegador).
- Valores fuera del **rango plausible del canal** (`t_min`/`t_max`, editable en
  Configuración, siempre dentro del rango del sensor; humedad 0 a 100 %) **no se
  grafican** (quedan como corte) ni cuentan para la escala Y; un aviso sobre la
  gráfica dice cuántos intervalos se ocultaron y de qué canal. La tarjeta de ese
  canal dice «Fuera de rango», no muestra Δext, y «¿Ventilar?» no lo usa. Los datos
  guardados no cambian: `/api/history` los entrega tal cual. Cursor con valores al pasar el dedo, y
  «Ver tabla» con los mismos datos. Chart.js 4.4.1 se carga desde la CDN de
  jsDelivr: sin internet en el teléfono quedan las tarjetas y la tabla.
- Sensores sin asignar: «Asignar» guarda la MAC en el canal elegido (con token).
- Configuración: nombres, MAC, offsets, rango plausible y umbrales; el token se
  guarda en el navegador.
- Peticiones **en fila** (nunca dos a la vez) y, ante 503, espera `Retry-After` y
  reintenta (hasta 4 veces). `/api/latest` cada 15 s; historial al cierre de cada
  ventana de 5 min (cierre + 45 s, en la hora de la tarjeta) pidiendo **solo lo nuevo**
  (`from` = última fila); nada mientras la pestaña está en segundo plano (al volver
  se pide lo que falta).
- Gráfica: el cursor muestra el intervalo del promedio («22:10–22:15»); al final
  de cada serie, un punto hueco con línea punteada es el valor de `/api/latest`
  («Ahora»), que no entra en el historial ni en la tabla. Zoom: arrastrar
  (escritorio; Ctrl+rueda, Mayús+arrastrar para mover) o pellizcar y arrastrar
  (celular); «Restablecer zoom» aparece solo con zoom; la recarga lo conserva y
  cambiar entre 24 h y 7 días lo deshace. chartjs-plugin-zoom 2.0.1 + hammerjs
  2.0.8 (≈12 KB con gzip) vienen de la CDN la primera vez que el puntero o el
  dedo llega a la gráfica.

**Conexiones** (memoria de ESP-IDF, ver `web/server.py`): se responde **una
petición a la vez** (`HTTP_MAX_CONN` = 1); otra que llegue mientras tanto recibe
`503` con `Retry-After: 1` (una página recibe un HTML que se recarga solo). Hasta
`HTTP_MAX_OPEN` (2) sockets abiertos contando las preconexiones del navegador; uno
más se cierra sin respuesta. Las respuestas salen en trozos de `HTTP_CHUNK` = 1440 B
(un segmento TCP completo: con trozos menores, Nagle + el ACK retardado del
navegador acumulaban la respuesta en ESP-IDF). Tras cada trozo, si el ESP-IDF libre
está bajo `HTTP_IDF_FLOOR` (5 KB) se esperan los ACK (hasta `HTTP_IDF_WAIT_MS`, 1 s)
antes del siguiente. **Clientes propios (Roku, scripts): reintentar ante 503** y no
abrir conexiones en paralelo.

**Conexión cortada sin respuesta (0.7.7).** Durante un envío la tarjeta puede
cerrar una conexión sin responder (más de `WEB_SYNC_MAX_OPEN` sockets, o la petición
no llegó entera en `WEB_SYNC_READ_S`). Un cliente (dashboard, Clima TV) debe
tratarlo como el 503 de sincronización: conservar los últimos valores y reintentar
cada ~3 s durante ~20 s antes de mostrar un error.

**503 de sincronización (desde 0.7.5).** Durante un envío en vivo (`SYNC_MODE =
"live"`, ~7–10 s, también durante `tlstest`) TODA petición recibe `503` con
`Retry-After: 10`, `X-Clima-Sync: 1` y, en `/api/*`, el cuerpo
`{"error":"sincronizando","sync":true}`. No es una falla: el cliente debe
**conservar los últimos valores**, como mucho mostrar «sincronizando…», y volver a
pedir una sola vez pasado `Retry-After`, sin reintentos seguidos. El dashboard lo
hace así; el canal Roku «Clima TV» debe hacer lo mismo con `/api/latest` (si hoy
muestra error o tarjetas vacías ante un 503, hay que ajustarlo en su código). El
503 por otra respuesta en curso sigue con `Retry-After: 1` y `X-Clima-Sync: 0`.

`/api/status` → `mem`: `gc_free` / `gc_min_free` (montón de Python, actual y
mínimo desde el arranque; en la 1.23 `gc_free` incluye el bloque de ESP-IDF al que
el montón podría crecer), `gc_real_free_est` (libre REAL: `gc_free` − `idf_largest`;
sobre él se evalúan `MEM_WARN_BYTES` 12000 y `MEM_CRITICAL_BYTES` 4000 desde
0.6.1), `gc_alloc` (vivo), `gc_heap_est` (tamaño estimado del montón), `idf_free`, `idf_largest` (bloque contiguo mayor: el que
importa para TLS), `idf_min_free`, y `stages` con la memoria tras cada etapa del arranque.
⚠ `idf_min_free` es la **suma de los mínimos de cada región desde el arranque**
(ocurridos en momentos distintos, incluido el arranque de WiFi y BLE): es una cota
pesimista y no dice cuándo pasó. Para el efecto del dashboard usar `http`.

`/api/status` → `http`: `served`, `rejected` (503 por ocupado), `refused` (cerradas
por exceso de sockets), `errors`, `active` (sockets abiertos), `busy` (respuestas
en curso), `idf_min_resp` (ESP-IDF libre mínimo medido tras cada trozo enviado,
desde el arranque), `idf_min_last` (durante la última respuesta), `idf_waits` y
`idf_wait_ms` (trozos que esperaron por el piso de ESP-IDF y tiempo total).
Desde 0.5.5: `aborted` (respuestas cortadas: sin memoria tras `HTTP_IDF_WAIT_MS`
o más de `HTTP_RESPONSE_MAX_S`), `mem_busy` (503 porque ESP-IDF ya estaba bajo el
piso al llegar la petición), `wd_cancels` y `restarts` (acciones del watchdog
lógico del servidor, `web/watchdog.py`). Desde 0.7.1: `held` (503 con
`Retry-After: 5` durante un envío TLS en vivo; no cuentan como `rejected` ni para
el watchdog).

Configuración HTTP (`config.py`, 0.6.1 para la 1.23): `HTTP_CHUNK` 384 B,
`HTTP_MAX_CONN` 1; un trozo solo se escribe si ESP-IDF libre ≥ `HTTP_IDF_FLOOR`
(5120) + 2×trozo = 5888 B, si no espera hasta
`HTTP_IDF_WAIT_MS` (2 s) y corta. `HTTP_TIMEOUT_S` (3 s) en lecturas,
`HTTP_RESPONSE_MAX_S` (20 s) por respuesta, `HTTP_BUSY_MAX_S` (30 s) y
`HTTP_STALL_S` (120 s) para el watchdog: ocupado >30 s → cancela la respuesta;
>60 s → reinicia el servidor; 2 min sin servir con clientes esperando → reinicia el
servidor y, si se repite sin servir nada, `machine.reset()` con `why=web_hung`.

`/api/status` → `storage` (desde 0.6.1): además de `days`, `records`, `free_kb`…,
`vfs_kb` (tamaño del VFS) y `min_free_kb` (piso libre: el menor entre
`STORE_MIN_FREE_KB` y el 25 % del VFS). `ble_min` sigue presente pero con `rows`
vacío mientras `BLE_PERMIN_KEEP` = 0 (por defecto desde 0.6.1).

`/api/status` → `console`: `rx` y `ctrl_c`, bytes recibidos por la UART del REPL
desde el arranque (la app los ignora; con el USB desconectado indican RX0
flotando). `boot_events`: últimas 20 líneas de `/events.txt` (persistente):
`{ts, up, kind, detail}` con `kind` = `safe`, `safe_timeout`, `kbd`, `uart_rx`,
`uart_rx_boot`, `uart_safe`, `uart_sync`, `boot`, `degraded`, `degraded_ok`,
`wifi_retry`, `wifi_retry_ok`, `wifi_retry_fail` (desde 0.6.2; ver
TROUBLESHOOTING → Caída sin USB y Ciclo de reinicios).
`reset.app` puede ser además `kbd`, `main_err`, `safe_timeout`, `web_hung`,
`brownout@<etapa>`.

`/api/status` → `reset` (desde 0.5.7) suma: `cause` (`machine.reset_cause()`),
`idf` (equivalente de `esp_reset_reason`: `POWERON`, `BROWNOUT`, `PANIC`, `SW`,
`TASK_WDT`, `INT_WDT`, `WDT`, `DEEPSLEEP`), `raw` (registro de hardware
`RTC_CNTL_RESET_STATE_REG`, 15 = brownout), `prev_stage` (etapa que alcanzó el
arranque anterior: `boot`, `rtd`, `wifi`, `ble`, `web`, `app`, `safe`, `sync`),
`gpio0`, desde 0.7.9 `strap` / `strap_hex` / `strap_pins` (pines de arranque que el
chip leyó en su último reset, `GPIO_STRAP_REG`: `gpio12`, `gpio0`, `gpio2`, `gpio4`,
`gpio15`, `gpio5`; 0x13 = normal, 0x03 = modo descarga), `boots` (arranques no planeados seguidos en 2 min), `boot_loop` y
`degraded` (0, 1 = sin BLE y WiFi a `WIFI_TXPOWER_DEGRADED` dBm, 2 = sin radios).
Desde 0.6.0 además: `boot_no` (número de arranque desde el último despliegue o
corte real de energía), `degraded_since_boot` (arranque en que se activó el nivel
actual), `degraded_levels` (`{"1": 4, "2": 9}`: arranque de cada nivel),
`degraded_ts` (epoch Unix o `null`), `degraded_new` (lo activó este arranque) y
`degraded_text` (resumen legible; `null` sin modo degradado). `boot_events` suma
los `kind` `degraded` (nivel activado, siempre anotado) y `degraded_ok` (2 min
arriba EN modo degradado: estable sin la radio, no arreglado).
Desde 0.6.2: `wifi_retries` (reintentos del WiFi fallidos en nivel 2), y
`prev_stage` puede ser además `wifi.act`, `wifi.tx`, `wifi.retry`,
`wifi.retry.act`, `wifi.retry.tx` o `wifi.retry.conn`. `idf` = `BROWNOUT` también
con `raw` 3/12/14 cuando `cause` es `pwron` (antes se mostraba `PANIC`).

`/api/status` → `firmware` (desde 0.7.0): `frozen` (`true` con el firmware propio),
y entonces `version`, `commit`, `dirty` y `date` del código congelado; siempre
`micropython` (`"1.23.0"`) y `override` (`true` si `/lib/.override` hace que `/lib`
tape lo congelado: hotfix activo). Ver [FIRMWARE.md](FIRMWARE.md).

`/api/status` → `tlstest` (desde 0.6.0; `null` si nunca corrió): resultado de
`tools/deploy.py tlstest` (también en `/tlstest.json`): `running`, `n`, `done`,
`ok`, `errors` (`{"ENOMEM": 2, …}`), `idf_free_before`, `idf_free_min` e
`idf_largest_min` (mínimos durante los handshakes), `gc_free_min`, `ms_avg`,
`ms_max`, `http_served` (peticiones web atendidas durante la prueba), desde 0.7.1
`http_held` (503 por el envío), `growths` (veces que el montón creció durante la
prueba), `quiet` (`{"web_503": true, "ble_pause": true}`) y `idf_largest_min`/
`gc_free_min` en el criterio (`gc_free_min` = libre real), `try`
(últimos 6 intentos: `[host, ms, idf_min, bloque_min, error]`), `pass` y
`criterion`. Desde 0.7.3 (ver [FIRMWARE.md](FIRMWARE.md)): `gc_cap`,
`gc_live_before`, `gc_alloc_max`, `gc_live_max`, `gc_headroom_min` (margen VIVO:
el criterio pide ≥ 8 192 B en vez de `gc_free_min`, que queda solo para comparar),
`phases` (`["ctx", "handshake", "response"]`), `phase_gc_max` y `phase_idf_max`
(consumo máximo por fase, Python vivo y ESP-IDF); `try` pasa a
`[host, ms, idf_min, bloque_min, margen_vivo, [gc por fase], error]`. Desde 0.7.4 cada intento recorre el camino del envío en vivo: `path` = `"live"`,
`mode` (`test` | `head`), `hs` (handshakes), `bytes`, `idf_pre_hs_min` (ESP-IDF
libre justo antes de cada handshake; el criterio pide ≥ `SYNC_LIVE_PRE_HS_MIN`),
`gc_grew` (veces que el montón creció; el criterio pide 0); `try` pasa a
`[ms, idf_pre_hs, idf_min, bloque_min, margen_vivo, [gc por fase], gc_grew, error]`.

`/api/latest` (campo nuevo, compatible v1): un canal lleva `"suspect": true` cuando
la última lectura de temperatura fue un salto brusco rechazado (más de `JUMP_C`
°C — 3 — respecto de la anterior). El valor mostrado es el último aceptado y el
salto no se guarda en el historial; si `JUMP_CONFIRM` (3) lecturas seguidas
coinciden con el nuevo nivel, se acepta (desde 0.6.0: las tres a ±0,5 °C entre sí,
dentro del rango plausible y sin fallos entre medio; al arrancar sin un registro
de hace <30 min también se exigen 3 lecturas coherentes antes del primer dato:
`rtd[].health` = `confirming`). `/api/status` → `rtd[]` y `/api/sensors` añaden
`jumps` (saltos rechazados desde el arranque).

Desde 0.6.1, si el canal **nunca tuvo un valor aceptado** (almacenamiento vacío, sin
precarga) esas lecturas no son saltos: no suman `jumps` ni marcan `suspect`;
`/api/latest` lleva `"confirming": true` (campo nuevo, solo si es verdadero) y
`/api/status` → `sensors[].confirming` / `rtd[].health` = `confirming`.

`/api/status` → `ble_min`: capturas por minuto de los últimos `BLE_PERMIN_KEEP`
(10) minutos (ver [TROUBLESHOOTING → BLE](TROUBLESHOOTING.md#ble)): `rows[]` con
`t` (hora local), `all` (anuncios de cualquier dispositivo), `bthome`, `idf_min`
(ESP-IDF libre mínimo de ese minuto) y `sensors` = `{canal: [anuncios,
hueco_máx_s]}` (canales con MAC aunque tengan 0; `otros` = BTHome sin canal). Memoria
fija (~1 KB); `BLE_PERMIN_KEEP = 0` lo apaga.

`/api/status` → `reset`: `hw` (causa de hardware) y `app` (motivo según la RTC, ver
[TROUBLESHOOTING → Motivo del reinicio](TROUBLESHOOTING.md#motivo-del-reinicio)),
`unexpected` = el reinicio anterior fue anómalo.
`storage`: días, registros, primer día, `last_ts`, `free_kb`, `cursor` (último
registro enviado) y `pending` (registros por enviar). `sync`: configuración y
`last` = resultado completo del último modo envío (`/sync_last.json`). Desde 0.7.2 incluye `net` (`ip`, `gw`, `dns` que dio el DHCP) y en cada paso `dns_tries` (intentos de resolución).
Desde 0.7.3 `sync` añade `mode` (`"reboot"` | `"live"`, `config.SYNC_MODE`),
`live_busy`, `live_fails` (envíos en vivo fallidos seguidos) y `live` = último
envío en vivo (`/sync_live.json`, sobrevive al reinicio; `null` si nunca hubo):
`reason`, `ts`, `dry`, `mode` (`test` POST de prueba, `data` lote real, `head` sin
URL de Apps Script), `ok`, `error`, `rows`, `bytes` (enviados, cabeceras incluidas),
`ms`, `hops` (`[host, estado HTTP, ms]`), `written`/`skipped`/`last_ts` (lote real),
`idf_min` (= `idf_free_min`), `idf_largest_min`, `gc_cap`, `gc_live_max`,
`gc_alloc_max`, `gc_headroom_min`, `phase_gc`/`phase_idf`, `growths`, `fails` y
`fallback` (`true` si tras este fallo se reinició en modo envío). Desde 0.7.4: `idf_pre_hs` (mínimo de ESP-IDF libre justo
antes de un handshake), `gc_grew` y `aborted` (motivo, si el envío se abortó sin
intentar el handshake: entonces `fallback` = `true` al primer intento).
`console` añade `dup` (órdenes repetidas ignoradas). Desde 0.7.5: `gated` (`true` si el gate no dejó
intentarlo: esa ventana salió por el modo por reinicio con `sr=live_gate`, sin
error ni fallo contado; `aborted` dice por qué) y `mem` (`true` si el fallo fue
de memoria: montón crecido o ESP-IDF < `SYNC_MEM_FAIL_IDF`; `error` empieza por
`mem: `). `tlstest`: `pass` = N/N, margen vivo ≥ 6 144 B y 0 crecimientos reales;
`idf_ok` aparte; `errors` cuenta `MEM` para los fallos de memoria. Desde 0.7.6:
`sync.live` añade `step` y `fail` (si falló: `host`, `step` — `dns`, `socket`,
`connect`, `wrap`, `handshake`, `send`, `response` —, `hop`, `idf`, `big` (en el
momento del fallo), `big_pre` (antes del handshake), `web_open`, `web_tw`, `err`),
`retries` (`[host, paso, errno, bloque]` de cada reintento por memoria) y `hops`
con un 4.º valor: el bloque mayor de ESP-IDF antes de ese handshake. `tlstest`
añade `route`, `gate`, `gated`, `live_pct`, `retries`, `retried`, `fail_at`
(`paso@host` → veces), `last_fail` e `idf_pre_hs_big_min`; con `gate`, `pass` =
OK + gated = N sin fallos. `web` añade `dropped` (sockets cerrados sin respuesta
durante un envío) y `tw` (PCB web estimados en TIME_WAIT). Desde 0.7.7: `web.hold_lost`
(peticiones no leídas a tiempo durante un envío, cerradas sin respuesta) y, en
`tlstest`, `abort` (motivo si no empezó o se cortó), `note` (aviso de la
validación previa), `http_dropped` y `http_lost`; `pass` = OK + gated = N y margen
vivo ≥ 5 120 B. Desde 0.7.8: el paso `ca` (carga de la CA; `fail.host` = el
archivo, `fail.ca` = el diagnóstico), `sync.live.ca_fail` (`file`, `cert`, `certs`,
`cert_len`, `size`, `stat`, `begin`, `pem_ok`, `err`, `up_s`, `ctx_n`, `first`,
`hs_n`, `idf`, `big`, `gc_free`; aparece aunque el reintento salga), `retries` con
`["gts.pem#2", "ca", error, bloque]` y, en `tlstest`, `ca_fails`, `ca_first` (intento
del primer fallo) y `ca_fail`; `route` acepta `ca`. Con
`SYNC_DRY_RUN = False`, un paso del modo envío por reinicio es `apps_script` con
`post` = el mismo resultado.

Desde 0.8.0 (fase 5), `/api/status` → `alerts` lleva:

- `enabled` (`TG_ENABLED`);
- `on` (alerta activa), `told` (el usuario ya lo sabe), `since`, `peak`, `peak_ts`;
- `last_alert` (último aviso, para el cooldown);
- `quiet` (`[22, 6]`), `summary_at` (`[7, 21]`), `silenced` (eventos esperando el
  resumen de las 7:00);
- `outbox`: los mensajes en cola, como `"<ts>_<tipo>"`. El tipo es `a` alerta,
  `b` «ya bajó», `r` resumen o `p` prueba.

Desde 0.8.1 Telegram sale solo por reinicio. En `sync.last`, el paso de Apps Script
(o el paso `telegram`) lleva `post.tg`, con `sent`, `left` y `error`, y los saltos
a Telegram aparecen en `post.hops` como `tg:a`, `tg:b`, `tg:r` o `tg:p`. Los motivos
nuevos de `sync.last.reason` son `urgent` y `tgtest` (el resumen de prueba). Desde
0.8.2, `sync.last.render` dice cuántos mensajes se armaron en ese modo envío y en
cuánto tiempo (`n`, `ms`, `error`).
`sync.live` ya no lleva `tg`. En `tlstest`, `summary` es el mensaje de prueba
encolado; se manda después, en el modo envío. **`/api/latest` no cambia.**

