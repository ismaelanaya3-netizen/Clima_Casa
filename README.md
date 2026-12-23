# Clima Casa — monitoreo térmico del apartamento

> Nombre provisional (`XX_Clima_Casa`): reemplazar según la nomenclatura del portafolio.

Gateway ESP32 que recibe sensores BLE LYWSD03MMC (firmware pvvx, BTHome v2) y
dos PT100 (MAX31865). Agrega cada 5 minutos, guarda localmente, sincroniza a
Google Sheets y avisa por Telegram. Dashboard web local y API JSON (también para
el canal Roku "Clima TV").

**Plataforma: MicroPython v1.23.0** (`ESP32_GENERIC-20240602-v1.23.0.bin`, ESP-IDF
5.0.4; flash de 16 MB pero con la tabla `4MiB` del genérico: VFS fijo de 2 MB). El
firmware se flashea con esptool siguiendo la receta de
[TROUBLESHOOTING → Flasheo](docs/TROUBLESHOOTING.md#flasheo-de-micropython-esta-tarjeta)
(GPIO2 a GND al reiniciar, erase-flash + write-flash 0x1000, 115200 baudios); el
código se sube por el REPL con `tools/deploy.py`. Hasta 0.5.7 la tarjeta corrió
MicroPython 1.22.1 y la 0.6.0 corrió en 1.29.0; por qué 1.23 y los números de
memoria de cada versión: TROUBLESHOOTING → Versiones probadas.

**Desde 0.7.0: firmware propio** (MicroPython 1.23.0, mismo ESP-IDF 5.0.4) con
`device/lib`, `app.py` y `appboot.py` congelados, tabla de 16 MB (VFS de ~14 MB y
partición de volcado). Se compila en Docker (`tools/firmware.py build`) y se
flashea con `tools/deploy.py firmware`; `config.py`, `secrets.py`, `www/` y
`certs/` siguen en el VFS. Guía completa, verificación y vuelta al genérico:
[docs/FIRMWARE.md](docs/FIRMWARE.md).
El firmware C++/Arduino de las fases 0–2 queda en la rama `arduino-legacy`
(tag `arduino-v0.2.0`).

## Estado

| Fase | Contenido | Estado |
|---|---|---|
| M0 | Estructura MicroPython, `config.py`, modo seguro, `tools/deploy.py` | ✅ · ⏳ validar en tarjeta |
| M1 | Sistema (WDT, LED, logs, memoria, motivo del reset), WiFi, NTP, escaneo BLE pasivo + parser BTHome + tabla por MAC, servidor asyncio, `/api/latest` v1, `/api/status`, página mínima | ✅ 32 pruebas en CPython · ⏳ validar con sensores |
| M2 | PT100 / MAX31865: SPI hw modo 1 (con respaldo SoftSPI), one-shot asíncrono, doble lectura, fallas, IEC 60751, T/R/raw por serial; NTP con rotación de servidores | ✅ 46 pruebas (chip simulado) · ⏳ validar en tarjeta |
| 3 | Agregador de 5 min, almacenamiento en flash (registro de 29 B, 100 días), precarga tras reinicio; **modo envío por reinicio** (esqueleto: prueba TLS a Google y Telegram); motivo del reinicio por RTC; recortes de RAM | ✅ 66 pruebas · ✅ validada en tarjeta (registros, modo envío 3/3 TLS verificado) |
| 4 | `/api/history` por partes, `/api/channels`, `POST /api/config` (token) → `/config.json`; dashboard con «¿Ventilar ahora?», gráficas 24 h / 7 días (Chart.js) y configuración; receptor Apps Script y `tools/check_services.py` | ✅ 77 pruebas + MicroPython 1.22.1 (unix) · ⏳ validar en tarjeta |
| 0.8.3 | Cada reinicio planeado guarda en la RTC (clave `bt`) el último valor aceptado de cada BLE y el arranque lo precarga: tras el modo envío los sensores ya no quedan 1–2 min sin T («confirmando»). La línea de estado muestra «T conf n/3» en ese caso. Resumen: «X °C más fresca/caliente que afuera» y HR mín–máx de la cuna | ✅ pruebas + build · ⏳ tarjeta, luego `TG_ENABLED` |
| 0.8.2 | El modo normal no arma ningún texto de Telegram: a las 07:00 y 21:00 solo marca el resumen pendiente (`/tg_out/<ts>_r`, con la batería y el último dato de cada sensor), y una alerta deja solo sus números. El modo envío por reinicio arma los textos (`alerts/render.py`) leyendo la flash y `/config.json`, y los manda. `tlstest --summary` arma y manda todo en `sr=tgtest`. En la 0.8.1 armar el resumen en modo normal dejaba a ESP-IDF casi en 0 en el envío siguiente | ✅ pruebas + build · ✅ en tarjeta: `tlstest --path tg --summary` 20/20, margen vivo 6,3–7,8 KB, resumen armado en el modo envío en 1,8 s |
| 0.8.1 | Telegram solo en el modo envío por reinicio. La 0.8.0 en vivo dejó a ESP-IDF en 1 384 B, con el montón de Python creciendo en pleno envío. Con mensajes en la cola, o si es urgente, el envío va por reinicio (Apps Script + Telegram en la misma sesión); en vivo queda solo Apps Script. Recupera la base viva: `alerts.engine` deja de ser residente (estado en la RTC, se carga solo con la cuna ≥ 30 °C o algo en curso) y el envío en vivo ya no importa `sync.tg` ni `alerts.outbox`. `tlstest --summary` manda el resumen por reinicio (`sr=tgtest`) | ✅ pruebas + build · ✅ en tarjeta: `tlstest --path tg` sin carga 20/20, margen vivo 6,3–7,3 KB, resumen por reinicio enviado |
| 0.8.0 | Fase 5, alertas de Telegram. «Cuna muy caliente»: ≥ 30,0 °C durante 15 min, se libera bajo 29,0 °C con un «ya bajó», 2 h entre avisos. Silencio de 22:00 a 06:00: lo silenciado sale en el resumen de las 7:00. Resúmenes a las 07:00 (noche) y a las 21:00 (día). Cola en flash (`/tg_out/`) que sale con el envío horario en el mismo contexto TLS, o en un envío urgente. `tlstest --path tg --summary` y `/api/status` → `alerts`. Sale con `TG_ENABLED = False` hasta pasar el resumen de prueba ([ENVIO_REAL → E](docs/ENVIO_REAL.md#e-telegram-alertas-y-resúmenes-080)) | ✅ pruebas + build (app 88,9 % de factory) · ⏳ resumen de prueba en tarjeta |
| 0.7.9 | Pines de arranque (`GPIO_STRAP_REG`) en cada arranque: línea `boot` de `/events.txt` (`strap=0x1b`) y `/api/status` → `reset.strap*` | ✅ pruebas + build · ⏳ ciclos de USB |
| 0.7.8 | El «invalid cert» del primer contexto tras el arranque: quiet antes de crear el contexto, cada certificado de la CA se carga aparte y un fallo dice cuál, con tiempo desde el arranque, contextos/handshakes previos y memoria; un reintento del paso `ca`; `tlstest --path ca` (solo CA, sin red) | ✅ pruebas + build · ✅ en tarjeta: `ca` 20/20 y `apps` 20/20 tras el arranque, sin repetir el «invalid cert» |
| 0.7.7 | Plazo de lectura web durante el envío a 3 s (con 1 s el handshake lo hacía vencer: cortes sin respuesta, ahora contados en `web.hold_lost`); el dashboard reintenta una conexión cortada ~20 s con «reconectando…» antes de «Sin conexión»; un solo contexto TLS con gts + godaddy cuando un envío va a Google y a Telegram; `tlstest` valida la configuración antes de empezar y se corta ante un error de configuración repetido; criterio con gate: OK + gate = N, 0 fallos reales, margen vivo ≥ 5 KB | ✅ pruebas + build · ✅ tlstest `apps` con carga 19/20 (1 «invalid cert» en el intento 1) |
| 0.7.6 | Diagnóstico del `OSError(12)` de tlstest con carga: la conexión TLS va por pasos (`sync/conn.py`) y el log dice en cuál falla, con memoria, bloque, sockets web y TIME_WAIT estimados; reintento único de un salto que falla por memoria; TIME_WAIT de 120 s a 10 s (`CONFIG_LWIP_TCP_MSL=5000`, requiere reflashear); límite de sockets web y lectura corta durante el envío; `tlstest --path apps\|tg\|all\|head` y `--gate` | ✅ pruebas + build · ✅ tlstest con carga: head 20/20 sin ENOMEM, tg 20/20 |
| 0.7.5 | `quiet` (web 503 + BLE en pausa) durante TODO el envío en vivo; respuesta HTTP en búferes fijos sin cadenas (`sync/httpresp.py`); 503 de sincronización con `X-Clima-Sync: 1` y el dashboard conserva los valores con «sincronizando…»; fallos TLS por memoria clasificados como `mem:`/`MEM`; `gc_grew` sin falsos positivos; gate 36 KB / bloque 18 KB y, si no deja, esa ventana sale por reinicio sin contar como error; criterio final de `tlstest`: N/N, margen vivo ≥ 6 KB, 0 crecimientos | ✅ pruebas + build · ⏳ tlstest en tarjeta |
| 0.7.4 | Envío en vivo corregido tras el fallo de 0.7.3 (`MBEDTLS_ERR_MD_ALLOC_FAILED`: el montón de Python creció ~27 KB a costa de ESP-IDF y mbedTLS no tuvo sitio en el handshake). Contexto TLS único sin PEM retenido y `gc.collect()` antes de crearlo; búfer de respuesta tras el primer handshake; `memwatch` detecta el crecimiento (`gc_grew`) y mide ESP-IDF antes de cada handshake (`idf_pre_hs`); el envío en vivo **aborta sin intentar** el handshake si `idf_pre_hs` < `SYNC_LIVE_PRE_HS_MIN` (24 KB) o `gc_grew` > 0 y pasa directo al respaldo por reinicio; `tlstest` recorre exactamente el camino del envío en vivo; orden `sync` una sola vez (confirmación + repeticiones ignoradas en `console.dup`) | ✅ pruebas + build · ⏳ tlstest en tarjeta |
| 0.7.3 | `tlstest` mide el margen VIVO de Python (`gc_cap`, `gc_live_max`, `gc_headroom_min`; basura aparte en `gc_alloc_max`) y el consumo por fase (contexto+CA, handshake, respuesta); criterio margen vivo ≥ 8 KB y sin crecer. Contexto TLS reutilizable por CA. **Commit C desactivado por defecto**: `SYNC_MODE = "live"` envía sin reiniciar (POST por partes, respuesta en búfer fijo con `readinto`, un contexto para Apps Script y su redirección, `quiet` en cada handshake, respaldo por reinicio tras 2 fallos seguidos); `/api/status` → `sync.mode`/`sync.live`. Con `SYNC_DRY_RUN = False` el modo por reinicio también manda el lote real | ✅ pruebas + build · ✗ envío en vivo falló en tarjeta (ver 0.7.4); respaldo por reinicio OK 3/3 |
| 0.7.2 | Sin el búfer dinámico de mbedTLS (corrompía el montón de ESP-IDF en el handshake: pánico de 0.7.1 decodificado); se mantiene `KEEP_PEER_CERTIFICATE=n`. Modo envío: anota IP/puerta/DNS y reintenta la resolución (`OSError(-202)`) | ✅ pruebas + build · ✅ tlstest 20/20 sin pánico (ESP-IDF mín 15 780 B; montón medido con la métrica vieja) |
| 0.7.1 | mbedTLS con búfer dinámico y sin guardar el certificado del servidor (firmware propio); durante cada handshake web en 503 + `Retry-After: 5`, BLE en pausa y `gc.collect()` (`sync/quiet.py`); `tlstest` con criterio ampliado (bloque, montón real, sin crecer) | ✅ pruebas + build · ⏳ tlstest en tarjeta |
| 0.7.0 | Firmware propio: MicroPython 1.23.0 con `lib/`, `app` y `appboot` congelados (montón en reposo ~38 KB medido en unix vs ~97 KB), tabla de 16 MB + `coredump`, build en Docker, `deploy.py firmware/backup/--hotfix`, `/api/status` → `firmware` | ✅ pruebas + build (app 1,77 MB, 87 % de la partición) · ⏳ flashear y verificar (docs/FIRMWARE.md §4) |
| 0.6.2 | Brownout bien clasificado (`pwron` + registro 12 ya no sale como `PANIC`), más contexto en la línea `boot` (`prev=wifi.act@9s`, `risk=`), pasos `wifi.act`/`wifi.tx`, reintento del WiFi en nivel 2 tras 10 min (vuelve a nivel 2 si falla; espera duplicada) | ✅ pruebas · ⏳ validar en tarjeta |
| 0.6.1 | MicroPython 1.23.0: recorte de la huella de Python (~12 KB: arranque, `/api/status`, PT100 y `bootinfo` bajo demanda; `ble_min` apagado), retención adaptada al VFS de 2 MB, umbrales de memoria sobre el libre real, `deploy.py` fijado a la versión de la tarjeta, saltos sin referencia = `confirming` | ✅ pruebas + MicroPython 1.23 (unix 32 bits, app completa) · ⏳ validar en tarjeta |
| 0.6 | MicroPython 1.29.0: `deploy.py` con mpy-cross/mpremote 1.29, almacenamiento `/data/AAAAMM/DD.bin` (2 años), TLS con `SSLContext`, `tlstest` en vivo, detector de saltos con coherencia/rango/referencia al arrancar, modo degradado con nivel y arranque | ✅ 121 pruebas + MicroPython 1.29 (unix, TLS local) · ⏳ validar en tarjeta |
| 5 | Envíos reales (Apps Script y Telegram) dentro del modo envío; alertas con histéresis | ⏳ |
| 6 | Documentación y robustez | ⏳ |
| T0 | Tableta NuVision como servidor: sin suspensión, SSH solo con llave, firewall, Tailscale ([server/deploy/tableta](server/deploy/tableta/README.md)) | ✅ |
| S1 | Servidor en la tableta: historial en SQLite, pronóstico de Open-Meteo, `/api/clima` y dashboard ([server/README.md](server/README.md)) | ✅ 44 pruebas · ✅ en la tableta: igual al ESP32, caída del ESP32 y ~50 MB de RAM · ⏳ corte de energía y 24 h seguidas |

## Estructura

```
device/                 lo que se copia a la tarjeta (raíz del sistema de archivos)
  boot.py, main.py      main.py → system/start.py: ventana de 2 s + MODO SEGURO + arranque de app
  app.py                tareas asyncio y lazo principal (modo normal)
  config.py             pines, canales, tiempos (único lugar con GPIOs); se sube compilado
  certs/                CA raíz en PEM para verificar TLS en el modo envío
  secrets_example.py    plantilla → secrets.py (NO versionado)
  lib/
    system/  log, health (motivo del reinicio + WDT + memoria), rtcstate (memoria RTC), led, wifi, ntp
    core/    clock (monotónico), timeutil, channels, latest (/api/latest v1), aggregate (5 min),
             settings (/config.json editable), history (/api/history por partes)
    storage/ record (registro binario de 29 B), store (un archivo por día + cursor de envío)
    sync/    trigger (modo normal: cuándo reiniciar a enviar), runner (MODO ENVÍO)
    ble/     bthome (parser), sensors (tabla por MAC), scanner (gap_scan pasivo)
    web/     server (HTTP asyncio), api (rutas JSON)
    rtd/     pt100 (IEC 60751), max31865 (driver), manager (tarea); legacy/ = referencia, no se sube
    alerts/  (fase 5)
  www/index.html        dashboard (se sube comprimido en gzip; Chart.js viene de la CDN)
tests/                  pruebas unittest en CPython (lógica pura)
tools/deploy.py         despliegue por mpremote (y flasheo: deploy.py firmware)
tools/firmware.py       build del firmware propio en Docker y revisión de la imagen
server/                 servidor complementario de la tableta (FastAPI + SQLite)
firmware/               placa CLIMA_CASA (manifest de lo congelado, particiones), build.sh
tools/check_services.py prueba desde el PC el Apps Script y el bot de Telegram
apps_script/Code.gs     receptor en Google Sheets (Web App)
docs/                   flasheo pvvx, troubleshooting, calibración, envío real
```

Regla: ningún archivo de más de ~400 líneas; ningún GPIO fuera de `config.py`.

## Desplegar

Requisitos en el PC: Python 3.9+ y

```bash
pip install -r tools/requirements.txt
```

`mpy-cross` **debe** ser de la misma versión mayor.menor que la tarjeta:
`mpy-cross==1.23.0` (emite mpy v6.3) para MicroPython 1.23.0; `mpremote` 1.29.0
(compatible con la 1.23). Antes de copiar, `deploy.py` lee `sys.implementation` de
la tarjeta y se niega si no coinciden, sin copiar nada (o, con `--no-mpy`, sube los
`.py` sin compilar: funciona, pero importar gasta más RAM).

Primera vez: copiar `device/secrets_example.py` a `device/secrets.py` y completar
(el SSID va exacto, con el espacio final: `"IA-KJ "`).

**⚠ Cerrar Thonny** (o cualquier monitor serial) antes: el puerto solo admite un
programa a la vez.

```bash
python tools/deploy.py
```

El puerto por defecto es `COM7`. Para otro: `--port COM5`, o la variable de
entorno `CLIMA_PORT` (en Linux, p. ej. `/dev/ttyUSB0`).

Otros comandos:

| Comando | Qué hace |
|---|---|
| `python tools/deploy.py safe` | Entra a modo seguro: app y WDT apagados, REPL libre |
| `python tools/deploy.py run` | Sale del modo seguro y arranca la app |
| `python tools/deploy.py logs` | Monitor serial sin interrumpir (Ctrl-] sale; la app ignora lo que se escriba) |
| `python tools/deploy.py lasterror` | Muestra `/lasterror.txt` (último error de la app) |
| `python tools/deploy.py memprofile` | RAM viva que agrega cada módulo (en modo seguro; al final arranca la app) |
| `python tools/deploy.py --no-mpy` | Despliega sin compilar |

`deploy.py` no toca `Clean_Max31865.py` ni `Dirty_Max31865.py` en la tarjeta.

### Modo seguro y watchdog

En ESP32 el watchdog de hardware **no se puede detener** y **sobrevive al soft
reboot (Ctrl-D)**: solo un reset de hardware (`machine.reset()`, botón EN o corte
de energía) lo apaga. Por eso:

- `main.py` espera 2 s (LED fijo) y **no arranca la app** (ni el WDT) si existe
  `/safemode`, si el botón **BOOT** está presionado o si `deploy.py` envió su orden
  de modo seguro. **Ctrl-C está desactivado** (`micropython.kbd_intr(-1)`): sin USB,
  RX0 flota y el ruido traía 0x03 que detenían la app.
- El modo seguro **vuelve solo al modo normal a los 10 min** si nadie se conecta
  (`deploy.py` lo alarga a 30 min). Cada entrada queda en `/events.txt`
  (`/api/status` → `boot_events`).
- `deploy.py` envía la orden por el serial (la app crea `/safemode` y hace
  `machine.reset()`) → copia → borra `/safemode` → `machine.reset()`. Nunca usa
  soft reset para entrar o salir del modo seguro.
- Si la app termina con un error, se guarda en `/lasterror.txt` y la tarjeta se
  reinicia a los 10 s (`/api/status` → `reset.app = "crash"`).
- Recuperación manual: mantener **BOOT** presionado, pulsar **EN**, soltar BOOT
  después de ~3 s. La consola dice `MODO SEGURO (botón BOOT presionado)`.

### El lazo se congela durante llamadas bloqueantes

`ntptime.settime()` (1–2 s por servidor) es **bloqueante**: mientras dura no se
atiende la web, no se vacía la cola BLE y no corre ninguna otra tarea. Por eso el
WDT es de **90 s** (`config.WDT_TIMEOUT_MS`, ≥ 60 s) y se alimenta antes y después
de cada llamada. Los envíos HTTPS (más lentos: DNS + TLS + 302) **ya no corren en
el modo normal**: van en un arranque aparte, el [modo envío](#envío-por-reinicio).

## Pruebas

La lógica pura (parser BTHome, tabla de sensores, `/api/latest`, tiempo, PT100,
registro binario, agregador, almacenamiento con retención y cursor, memoria RTC y
motivo del reinicio) se prueba en CPython:

```bash
python3 -m unittest discover -s tests
```

`deploy.py` también sirve de revisión de sintaxis: `mpy-cross` 1.23 rechaza lo que
MicroPython 1.23 no entiende (no los métodos que faltan, como `startswith` con
tupla: eso solo aparece al ejecutar).

## API

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/` | Dashboard (ver abajo) |
| GET | `/api/latest` | Último valor por canal. Formato v1 estable (lo usa el Roku) |
| GET | `/api/history?ch=<id,id>&from=<epoch>&to=<epoch>&step=<s>` | Serie de 5 min (o promediada a `step`), máx. 7 días por consulta, por partes |
| GET | `/api/channels` | Canales (nombre, MAC, offsets), umbrales y parámetros |
| POST | `/api/config` | Cambia nombres, MAC, offsets y umbrales. Requiere token. Responde como `/api/channels` |
| GET | `/api/status` | Diagnóstico: motivo del reinicio, memoria (gc y ESP-IDF, actual y mínimo), WiFi, hora, BLE, sensores, RTD, HTTP, almacenamiento, último modo envío, últimos eventos |

Formatos, parámetros, validación de `POST /api/config` y el dashboard: [docs/API.md](docs/API.md).
Calibración (offsets): [docs/CALIBRACION.md](docs/CALIBRACION.md). Pasar del modo prueba al
envío real (Apps Script y Telegram): [docs/ENVIO_REAL.md](docs/ENVIO_REAL.md).

## Servidor en la tableta

La tableta NuVision (`nuvision`, 192.168.1.16) consulta al ESP32, guarda todo el
historial y le suma el pronóstico de Medellín. Dashboard y API en
`http://nuvision:8000`, también por Tailscale. Se publica desde el PC con
`bash server/deploy/publicar.sh`. Detalle: [server/README.md](server/README.md).

- **Telegram y las alertas con histéresis** siguen en el ESP32.
- **La Roku** sigue apuntando al ESP32; `/api/latest` de la tableta tiene el mismo
  formato para cambiarla cuando el servidor lleve unos días estable.
- **Google Sheets** pasará a la tableta en una fase S2.

## Precauciones de hardware

- **SPI lento (≤ 500 kHz):** SDI, SCLK y CS llegan al MAX31865 por diodos con
  pull-ups; los flancos de subida son lentos. SPI por hardware: `SPI(1)` = HSPI
  14/13/12, `SPI(2)` = VSPI 18/23/19, modo 1 (polarity=0, phase=1). SoftSPI queda
  como alternativa en `config.RTD_SPI_MODE` (es lo que hoy funciona).
- **No se puede flashear por USB.** Detalle en [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).
- **GPIO9/GPIO10 (RS232)** son de la flash interna: el RS232 queda fuera de servicio.
- **Alimentación:** con solo USB la tarjeta se cae al encender el WiFi; usar fuente
  externa de 9–12 V ≥ 1 A.
- **WiFi + BLE:** el ahorro de energía del módem WiFi queda en su valor por defecto
  (encendido); es lo que permite que convivan.

## Memoria

Hay dos montones: el de Python (gc) y el de ESP-IDF (idf), de donde reservan
WiFi, NimBLE, lwIP y TLS. **El límite es el de ESP-IDF.**

**Cómo crece el montón de Python en 1.22 (ESP32 sin PSRAM)**, según `py/gc.c` y
`ports/esp32/mpconfigport.h` de v1.22.1:

- Arranca con **56 KB**. Solo crece si una asignación falla **después** de
  recolectar, y entonces intenta **duplicarse** (+56 KB) tomando memoria de
  ESP-IDF, o se lleva el bloque libre mayor entero si no hay 56 KB.
- Una zona agregada solo se devuelve si queda completamente vacía.
- `gc.mem_free()` **suma lo que podría crecer** (el bloque mayor de ESP-IDF). Por
  eso `/api/status` estima el montón real: `gc_heap_est = mem_alloc + (mem_free − idf_largest)`.

Medición del 2026-12-14 (firmware M2):

| Momento | gc libre (informado) | libre real ~ | idf libre | idf bloque |
|---|---|---|---|---|
| arranque | 118.960 | 8.368 | 138.988 | 110.592 |
| tras BLE | 107.136 | — | 108.156 | 102.400 |
| tras web + radio WiFi | 76.480 | 2.752 | 74.224 | 73.728 |
| 3 min, WiFi conectado | 63.728 | 55.024 | 9.496 | 8.704 |

A los 3 min el montón real medía ~112 KB = 2 × 56 KB: **creció una vez** y se
llevó ~56 KB de ESP-IDF. Los datos vivos eran ~57 KB, más que los 56 KB iniciales.
Un **segundo** crecimiento querría +112 KB y se llevaría todo lo que queda.

**Mitigaciones** (commit siguiente a M2):

- `gc.threshold(8192)` desde `boot.py`: recolecta cada 8 KB asignados (menos
  basura y fragmentación). El crecimiento solo ocurre si falla tras recolectar,
  así que esto ayuda poco por sí solo.
- `gc.collect()` antes de cada respuesta HTTP.
- `/api/latest` y `/api/status` se envían por partes (lotes de ~256 B, sin
  `Content-Length`; el cierre de la conexión marca el final, HTTP/1.0). `/api/status`
  calcula cada sección justo antes de enviarla.
- Menos memoria fija: `LOG_RING` 24, `BLE_MAX_SENSORS` 16.
- Recortes de la fase 3: `led` reescrito (patrones en 2 `bytes` y un solo lazo;
  antes ~2,4 KB vivos); `mem`, `reset` y `wdt` fusionados en `system/health`
  (menos módulos = menos tablas de globales); la sonda TLS ya no se despliega;
  `config.py` se sube **precompilado** (`.mpy`: el código no se compila en la
  tarjeta). `const()` no ayuda en `config`: los demás módulos leen los valores como
  atributos y `const()` solo se sustituye dentro del mismo archivo.
- Diagnóstico:
  - `mem.marks` en `/api/status`: memoria a los 3, 10, 30, 60 min, 6 h y 24 h,
    también por serial (`mem: a los N min …`).
  - `mem.growths`, más el aviso `el montón de Python creció X → Y KB`.
  - Aviso `ESP-IDF bajo` cuando el libre baja de 8 KB.
  - `python tools/deploy.py memprofile`: RAM viva que agrega cada módulo al
    importarse. Dice dónde recortar para quedar por debajo de 56 KB. Desde 0.6.1
    separa los módulos **residentes** de los **bajo demanda** y da el subtotal
    residente.

**Carga bajo demanda (0.6.1, MicroPython 1.23).** Como el montón crece hasta el
**pico** y no devuelve esa memoria a ESP-IDF, lo que se usa una vez o de vez en
cuando se importa, se usa y se descarga (`core/lazy.py`: se quita de
`sys.modules` y del paquete; el GC libera su bytecode):

| Módulo | Cuándo se carga |
|---|---|
| `appboot.py` | el arranque de `app.main()`; se descarga al terminar la etapa web |
| `system/bootinfo.py` | solo en `boot.py`; el estado queda en `system/bootstate.py` (~1 KB residente) |
| `system/bootview.py`, `system/events.py` | `/api/status`, avisos del modo degradado, anotar en `/events.txt` (`core.lazy.event`) |
| `web/api_status.py` | cada `/api/status` (el generador lo retiene mientras transmite) |
| `rtd/setup.py` | apertura del SPI y 1.ª conversión descartada de las PT100 |
| `core/settings.py`, `core/history.py` | editar la configuración, `/api/channels`, `/api/history` |
| `sync/tlstest.py`, `sync/tlsctx.py` | durante `deploy.py tlstest`; el resultado queda en `/tlstest.json` |
| `sync/live.py`, `sync/post.py`, `sync/conn.py`, `sync/httpresp.py`, `sync/payload.py`, `sync/memwatch.py`, `sync/quiet.py` | durante un envío en vivo o `tlstest`; se descargan al terminar |
| `ble/capture.py` | solo con `BLE_PERMIN_KEEP` > 0 (apagado por defecto desde 0.6.1) |

⚠ Nada que siga vivo (tarea, closure, callback) puede definirse en un módulo que se
descarga: retendría el módulo entero. Medido en MicroPython 1.23 unix de 32 bits
con la app completa: en reposo 109,3 → 96,8 KB vivos (−12,4 KB); pico al terminar
la etapa web 112,6 → 104,3 KB; pico durante `/api/status` 112,8 → ~104,5 KB. En la
tarjeta los valores absolutos difieren (radios reales, sin módulos falsos); la
diferencia es la que cuenta.

## Resultado de la sonda TLS (2026-12-15)

Handshake HTTPS (`HEAD /` a `script.google.com`) cada 10 min durante varias horas,
en tres casos (la sonda ya no se despliega; queda en el historial de git, commit 53ff915):

| Caso | Resultado | ESP-IDF libre | Bloque mayor |
|---|---|---|---|
| BLE activo | **falla siempre**: `OSError(12)` (sin memoria) | ~10 KB | 5–9,7 KB |
| BLE en pausa (`gap_scan(None)`) | **falla siempre**: `OSError(12)` | ~10 KB | 5–9,7 KB |
| BLE apagado (`active(False)`) | **funciona siempre**: 302 en 0,7–2,5 s | ~54 KB | 19–28 KB |

Sin fugas: la memoria volvía al mismo valor tras cada ciclo. Pero **apagar y volver
a encender BLE cuelga la tarjeta** (Guru Meditation `StoreProhibited`, `EXCVADDR
0xc`, dentro del asignador de ESP-IDF) en el **3.er ciclo de cada arranque**, en los
10 arranques observados. Por eso BLE se enciende una vez por arranque y nunca se
apaga, y los envíos van en un arranque aparte.

## Envío por reinicio

Cada envío es un **arranque aparte, sin BLE ni web** (modo envío):

```
modo normal ──(guarda el registro que cierra la hora)──► RTC: why=sync_req; sync=1; sr=hourly
            ──► machine.reset()
main.py ──► ve sync=1 ──► BORRA sync (deja risk=sync) ──► sync/runner.py
runner  ──► WiFi ──► (NTP si no hay hora) ──► pendientes ──► HTTPS, uno a la vez
        ──► /sync_last.json ──► RTC: why=sync_ok|sync_fail|sync_err ──► machine.reset()
modo normal ──► informa el resultado por serial y en /api/status → sync.last
```

Condiciones de diseño y cómo se cumplen:

1. **Nunca quedar atrapado en modo envío.** `main.py` borra la marca `sync` de la
   RTC **antes** de intentar nada: pase lo que pase (éxito, error, cuelgue, WDT),
   el arranque siguiente es normal. En modo seguro la marca también se borra.
2. **WDT con tiempo máximo total.** El modo envío arranca un WDT de
   `SYNC_MAX_S` (60 s) que **nunca se alimenta**: es un tope duro. Además, antes de
   cada conexión revisa el tiempo que queda. Si se excede, la tarjeta se reinicia
   en modo normal y los datos siguen en la cola de flash (registros con
   `ts > cursor`): se envían en el ciclo siguiente.
3. **Lo mínimo importado.** El modo envío no carga `app`, BLE, web, asyncio ni
   `log`: solo WiFi, `storage` (lectura), `rtcstate`, `socket` y `ssl`. Antes de
   **cada** handshake mide y guarda ESP-IDF libre, bloque mayor y `gc.mem_alloc()`;
   después, el mínimo de ESP-IDF (se ve si el handshake lo bajó).
4. **Verificación de certificados** con interruptor: `SYNC_TLS_VERIFY` (ver
   [Certificados](#certificados-ca-raíz-por-servicio)). Sin hora válida no se
   desactiva en silencio: la conexión se marca fallida (`sin hora válida`).
5. **Alertas urgentes** (fase 5): `sync.trigger.request_urgent()` reinicia al
   modo envío de inmediato, **como mucho una vez cada 15 min**
   (`SYNC_URGENT_MIN_S`; la hora del último envío urgente vive en la RTC, clave
   `lu`, y sobrevive al reinicio). La **histéresis** va en el evaluador de alertas
   (fase 5): una alerta se arma al cruzar el umbral y solo se rearma al volver
   más allá de umbral ± banda, así un valor que oscila en el umbral no pide
   otro envío.
6. **Marca en la RTC antes de cada operación riesgosa** (`risk=ble_init`,
   `sync:wifi`, `sync:ntp`, `sync:flash`, `sync:tls:<host>`). Un reinicio planeado
   escribe `why=<motivo>`; uno que interrumpe una operación marcada deja la marca:
   el arranque siguiente informa `hard@sync:tls:api.telegram.org` o
   `wdt@sync:wifi`. Ver [TROUBLESHOOTING → Motivo del reinicio](docs/TROUBLESHOOTING.md#motivo-del-reinicio).
7. **La página tras el reinicio no dice "sin datos".** Al arrancar, si el último
   registro guardado tiene menos de `SENSOR_STALE_S` (15 min), sus valores
   precargan la tabla BLE (marcados `seeded`: sin RSSI, edad real desde el fin
   de la ventana). No se vuelven a promediar; el primer anuncio real los reemplaza.
   Las PT100 se leen a los pocos segundos de arrancar.

**Medición en la tarjeta (2026-12-15, `SYNC_TLS_VERIFY = True`)**: 3/3 conexiones
OK, con los certificados verificados contra las CA de `device/certs/`. Modo envío
completo en 10,5 s (tope 60 s).

| Host | Tiempo | ESP-IDF libre antes | Bloque mayor antes | Mínimo después | Respuesta |
|---|---|---|---|---|---|
| (tras WiFi, 3,4 s) | — | 99.700 | 98.304 | — | — |
| script.google.com | 2.461 ms | 99.176 | 94.208 | 54.432 | 302 |
| script.googleusercontent.com | 1.546 ms | 99.116 | 61.440 | 47.848 | 302 |
| api.telegram.org | 1.946 ms | 99.128 | 61.440 | 47.848 | 302 |

Un handshake con verificación necesita unos 50 KB de ESP-IDF. En modo normal (BLE
encendido) ESP-IDF tiene unos 10 KB; en el modo envío, unos 99 KB.

Fase 3 (`SYNC_DRY_RUN = True`): el modo envío no envía datos; cuenta los pendientes
y hace `HEAD /` por TLS a cada host de `SYNC_TEST_HOSTS`. `SYNC_ENABLED = False` por
defecto: solo corre con `python tools/deploy.py sync`. Con `True`, corre cada hora.

### Certificados (CA raíz por servicio)

| Servicio | Hosts | CA raíz | Archivo | Vence |
|---|---|---|---|---|
| Google Apps Script | `script.google.com`, `script.googleusercontent.com` (destino del 302) | GTS Root R1 (RSA) y GTS Root R4 (ECDSA) | `device/certs/gts.pem` | 2036-06-22 |
| Telegram Bot API | `api.telegram.org` | Go Daddy Root Certificate Authority – G2 (vía Go Daddy Secure CA – G2) | `device/certs/godaddy.pem` | 2037-12-31 |

Huellas SHA-256: GTS R1 `D9:47:43:2A:…:A7:F4:CF`, GTS R4 `34:9D:FA:40:…:1B:3C:7D`,
Go Daddy G2 `45:14:0B:32:…:A9:19:8E:DA`.

⚠ **Las CA rotan y pueden romper el envío sin aviso.** Google cambia de
intermedia con frecuencia (eso no afecta: se confía en la raíz) y podría servir
cadenas hacia otra raíz de Google Trust Services; Telegram podría cambiar de
proveedor. Síntoma: `sync.last.steps[].detail` con `ValueError(... verify ...)` o
`MBEDTLS_ERR_X509_CERT_VERIFY_FAILED`, con la memoria normal. Comprobar desde el PC
qué raíz usa cada host hoy:

```bash
openssl s_client -connect script.google.com:443 -servername script.google.com -showcerts </dev/null 2>/dev/null | grep -E "^ *[0-9] s:|i:"
```

```bash
openssl s_client -connect api.telegram.org:443 -servername api.telegram.org -showcerts </dev/null 2>/dev/null | grep -E "^ *[0-9] s:|i:"
```

El emisor (`i:`) del último certificado debe ser la raíz de la tabla. Si cambió,
agregar el PEM de la nueva raíz al archivo correspondiente (pueden convivir varias)
y volver a desplegar. Mientras tanto se puede poner `SYNC_TLS_VERIFY = False`
(cifrado sin autenticar el servidor).

## Almacenamiento

- Cada `AGG_SAMPLE_S` (30 s) se toma el último valor de cada canal si tiene menos
  de `AGG_FRESH_S` (90 s), con la calibración aplicada. Al cerrar la ventana de 5
  min (alineada al reloj UTC) se guarda el **promedio** de cada canal. Sin hora
  válida no se guarda nada.
- El reinicio del envío horario ocurre justo después de guardar el registro de
  :55. La ventana :00 ya tiene una muestra: se guarda en la RTC (clave `ag`) y,
  al volver al modo normal, se retoma (`store: ventana 10:00:00 retomada tras el
  envío (1 muestras)`). Así ese registro no pierde lo medido antes del reinicio
  ni queda sin dato si un sensor tarda en volver a anunciar. Tras un corte de
  energía la RTC se borra y la ventana empieza de cero.
- Registro de **29 B** (7 BLE + 2 PT100), little-endian: `uint32 ts` (inicio de la
  ventana, epoch Unix UTC); por canal BLE `int16 T` (centésimas de °C, −32768 = sin
  dato) y `uint8 H` (pasos de 0,5 %, 0xFF = sin dato); por PT100 `int16 T`.
- Un archivo por día UTC en una carpeta por mes: `/data/AAAAMM/DD.bin` (desde
  0.6.0; un solo `os.listdir` de 730 nombres ocuparía ~23 KB del montón de 56 KB),
  con cabecera de 8 B (`CCR1`, n_ble, n_rtd, tamaño del registro). 288
  registros/día ≈ 8,2 KB, que LittleFS guarda en 3 bloques de 4 KB → **12 KB/día**;
  730 días ≈ 8,8 MB (caben en los 14 MB del VFS de la 1.29; en la 1.23, con el VFS
  fijo de 2 MB, caben ~95–100 días: ver TROUBLESHOOTING). Si cambia la
  cantidad de canales, el archivo del día se aparta como `.old` y se empieza otro.
- Retención `STORE_DAYS` (730 = 2 años) y, si el libre baja del piso, se borran los
  días más viejos (nunca el día en curso); la carpeta del mes se borra cuando queda
  vacía. El piso es el menor entre `STORE_MIN_FREE_KB` (1024) y el 25 % del VFS
  (512 KB con el VFS de 2 MB de la 1.23); `/api/status` → `storage.vfs_kb` y
  `storage.min_free_kb` (desde 0.6.1).
- Cola de envío: `/data/cursor` = ts del último registro enviado; pendientes = todo
  lo posterior. Si un envío falla, nada se pierde.

## Validación en la tarjeta

Los pasos de cada fase (M0+M1, M2, fase 3 y fase 4) están en
[docs/VALIDACION.md](docs/VALIDACION.md).

## Pendientes

- [ ] Subir el tag `arduino-v0.2.0` desde el PC (el entorno de la sesión no puede
      subir tags): `git fetch origin && git tag arduino-v0.2.0 origin/arduino-legacy && git push origin arduino-v0.2.0`.
- [ ] Copiar `Clean_Max31865.py` y `Dirty_Max31865.py` a `device/lib/rtd/legacy/` (referencia para M2).
- [ ] Llenar la tabla de memoria.
- [ ] Confirmar si GPIO34 lee el selector RS232/RS485.
- [ ] Nombre final del proyecto.
- [ ] MAC de cada LYWSD03MMC después del flasheo (en `device/config.py`).
- [ ] Bot de Telegram (token y chat_id) y Google Sheet de destino: pasos en
      [docs/ENVIO_REAL.md](docs/ENVIO_REAL.md).
- [ ] Cuotas vigentes de Apps Script (fase 5).
- [ ] 0.8.0: resumen de prueba (`deploy.py tlstest --path tg --summary`) y luego
      `TG_ENABLED = True`. Tras flashear, si `/config.json` trae los umbrales viejos
      (27 / 26,5 / 600 / 1800), fijarlos con `POST /api/config`.
- [x] Cadenas TLS de Google y Telegram: verificadas en la tarjeta el 2026-12-15 con
      `SYNC_TLS_VERIFY = True` (repetir con `openssl s_client` si algún día fallan).
