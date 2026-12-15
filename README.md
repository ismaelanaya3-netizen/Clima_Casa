# Clima Casa — monitoreo térmico del apartamento

> Nombre provisional (`XX_Clima_Casa`): reemplazar según la nomenclatura del portafolio.

Gateway ESP32 que recibe sensores BLE LYWSD03MMC (firmware pvvx, BTHome v2) y
dos PT100 (MAX31865). Agrega cada 5 minutos, guarda localmente, sincroniza a
Google Sheets y avisa por Telegram. Dashboard web local y API JSON (también para
el canal Roku "Clima TV").

**Plataforma: MicroPython v1.22.1** (Generic ESP32). La tarjeta no se puede
flashear por USB (ver [TROUBLESHOOTING](docs/TROUBLESHOOTING.md#flasheo-por-usb-no-es-posible-en-esta-tarjeta)),
así que el código se sube por el REPL y **todo debe ser compatible con 1.22.1**.
El firmware C++/Arduino de las fases 0–2 queda en la rama `arduino-legacy`
(tag `arduino-v0.2.0`).

## Estado

| Fase | Contenido | Estado |
|---|---|---|
| M0 | Estructura MicroPython, `config.py`, modo seguro, `tools/deploy.py` | ✅ · ⏳ validar en tarjeta |
| M1 | Sistema (WDT, LED, logs, memoria, motivo del reset), WiFi, NTP, escaneo BLE pasivo + parser BTHome + tabla por MAC, servidor asyncio, `/api/latest` v1, `/api/status`, página mínima | ✅ 32 pruebas en CPython · ⏳ validar con sensores |
| M2 | PT100 / MAX31865: SPI hw modo 1 (con respaldo SoftSPI), one-shot asíncrono, doble lectura, fallas, IEC 60751, T/R/raw por serial; NTP con rotación de servidores | ✅ 46 pruebas (chip simulado) · ⏳ validar en tarjeta |
| 3 | Agregador de 5 min, almacenamiento en flash (registro de 29 B, 100 días), precarga tras reinicio; **modo envío por reinicio** (esqueleto: prueba TLS a Google y Telegram); motivo del reinicio por RTC; recortes de RAM | ✅ 66 pruebas · ✅ validada en tarjeta (registros, modo envío 3/3 TLS verificado) |
| 4 | API completa y dashboard | ⏳ |
| 5 | Envíos reales (Apps Script y Telegram) dentro del modo envío; alertas con histéresis | ⏳ |
| 6 | Documentación y robustez | ⏳ |

## Estructura

```
device/                 lo que se copia a la tarjeta (raíz del sistema de archivos)
  boot.py, main.py      main.py = ventana de 2 s + MODO SEGURO + arranque de app
  app.py                tareas asyncio y lazo principal (modo normal)
  config.py             pines, canales, tiempos (único lugar con GPIOs); se sube compilado
  certs/                CA raíz en PEM para verificar TLS en el modo envío
  secrets_example.py    plantilla → secrets.py (NO versionado)
  lib/
    system/  log, health (motivo del reinicio + WDT + memoria), rtcstate (memoria RTC), led, wifi, ntp
    core/    clock (monotónico), timeutil, channels, latest (/api/latest v1), aggregate (5 min)
    storage/ record (registro binario de 29 B), store (un archivo por día + cursor de envío)
    sync/    trigger (modo normal: cuándo reiniciar a enviar), runner (MODO ENVÍO)
    ble/     bthome (parser), sensors (tabla por MAC), scanner (gap_scan pasivo)
    web/     server (HTTP asyncio), api (rutas JSON)
    rtd/     pt100 (IEC 60751), max31865 (driver), manager (tarea); legacy/ = referencia, no se sube
    alerts/  (fase 5)
  www/index.html        página mínima (se sube comprimida en gzip)
tests/                  pruebas unittest en CPython (lógica pura)
tools/deploy.py         despliegue por mpremote
docs/                   flasheo pvvx, troubleshooting
```

Regla: ningún archivo de más de ~400 líneas; ningún GPIO fuera de `config.py`.

## Desplegar

Requisitos en el PC: Python 3.9+ y

```bash
pip install -r tools/requirements.txt
```

`mpy-cross` **debe** ser 1.22.x (emite mpy v6.2, el formato que carga 1.22.1). Si
no está, `deploy.py` sube los `.py` sin compilar (funciona, pero importar gasta más RAM).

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
| `python tools/deploy.py logs` | Monitor serial sin interrumpir (Ctrl-] sale; **no** pulsar Ctrl-C) |
| `python tools/deploy.py lasterror` | Muestra `/lasterror.txt` (último error de la app) |
| `python tools/deploy.py memprofile` | RAM viva que agrega cada módulo (en modo seguro; al final arranca la app) |
| `python tools/deploy.py --no-mpy` | Despliega sin compilar |

`deploy.py` no toca `Clean_Max31865.py` ni `Dirty_Max31865.py` en la tarjeta.

### Modo seguro y watchdog

En ESP32 el watchdog de hardware **no se puede detener** y **sobrevive al soft
reboot (Ctrl-D)**: solo un reset de hardware (`machine.reset()`, botón EN o corte
de energía) lo apaga. Y sin download mode, el REPL es la única vía de acceso. Por eso:

- `main.py` espera 2 s y **no arranca la app** (ni el WDT) si existe `/safemode`
  o si el botón **BOOT** está presionado.
- `deploy.py` crea `/safemode` → `machine.reset()` → copia → borra `/safemode` →
  `machine.reset()`. Nunca usa soft reset para entrar o salir del modo seguro.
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

`deploy.py` también sirve de revisión de sintaxis: `mpy-cross` 1.22 rechaza lo que
MicroPython 1.22 no entiende.

## API

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/` | Página mínima: tarjetas por canal, refresco cada 10 s, sensores sin asignar |
| GET | `/api/latest` | Último valor por canal. Formato v1 estable (lo usa el Roku) |
| GET | `/api/status` | Diagnóstico: motivo del reinicio, memoria (gc y ESP-IDF, actual y mínimo), WiFi, hora, BLE, sensores, RTD, HTTP, almacenamiento, último modo envío, últimos eventos |

Ejemplo de `/api/latest`:

```json
{
  "v": 1, "ts": 1765684800, "uptime_s": 3600,
  "channels": [
    {"id": "hab_bebe", "name": "Habitación bebé", "t": 27.84, "h": 61.2,
     "bat": 92, "rssi": -71, "age_s": 45, "ok": true},
    {"id": "rtd_exterior", "name": "Exterior sombra", "t": 24.1, "h": null,
     "bat": null, "rssi": null, "age_s": 12, "ok": true}
  ],
  "delta_ext": {"hab_bebe": 3.74},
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
  [docs/FLASHEO_PVVX.md](docs/FLASHEO_PVVX.md)).
- Compatibilidad: se pueden **agregar** campos. Quitar o renombrar un campo obliga a subir `v`.

`/api/status` → `mem`: `gc_free` / `gc_min_free` (montón de Python, actual y
mínimo desde el arranque), `idf_free`, `idf_largest` (bloque contiguo mayor: el que
importa para TLS), `idf_min_free`, y `stages` con la memoria tras cada etapa del arranque.

`/api/status` → `reset`: `hw` (causa de hardware) y `app` (motivo según la RTC, ver
[TROUBLESHOOTING → Motivo del reinicio](docs/TROUBLESHOOTING.md#motivo-del-reinicio)),
`unexpected` = el reinicio anterior fue anómalo.
`storage`: días, registros, primer día, `last_ts`, `free_kb`, `cursor` (último
registro enviado) y `pending` (registros por enviar). `sync`: configuración y
`last` = resultado completo del último modo envío (`/sync_last.json`).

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
    importarse. Dice dónde recortar para quedar por debajo de 56 KB.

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
- Registro de **29 B** (7 BLE + 2 PT100), little-endian: `uint32 ts` (inicio de la
  ventana, epoch Unix UTC); por canal BLE `int16 T` (centésimas de °C, −32768 = sin
  dato) y `uint8 H` (pasos de 0,5 %, 0xFF = sin dato); por PT100 `int16 T`.
- Un archivo por día UTC: `/data/AAAAMMDD.bin`, con cabecera de 8 B (`CCR1`,
  n_ble, n_rtd, tamaño del registro). 288 registros/día ≈ 8,2 KB/día; 100 días
  ≈ 0,8 MB. Si cambia la cantidad de canales, el archivo del día se aparta como
  `.old` y se empieza otro.
- Retención `STORE_DAYS` (100) y, si el libre baja de `STORE_MIN_FREE_KB`, se
  borran los días más viejos (nunca el día en curso).
- Cola de envío: `/data/cursor` = ts del último registro enviado; pendientes = todo
  lo posterior. Si un envío falla, nada se pierde.

## Validación en la tarjeta (M0 + M1)

1. Cerrar Thonny. `python tools/deploy.py`. Debe terminar con `✓ la app arranca…`.
2. `python tools/deploy.py logs`: motivo del reset, `watchdog activo: 90 s`, las
   líneas `mem: tras …`, `conectando a "IA-KJ " (6 caracteres)`, `conectado: IP …`
   y `hora sincronizada`. Copiar la memoria a la tabla de arriba.
3. LED: parpadeo lento sin WiFi → doble destello esperando NTP → destello cada 3 s.
4. Cada minuto: línea `estado` y `BLE: N anuncios, N BTHome, N nuevos…`, más una
   línea por sensor (MAC, canal, T, H, batería, RSSI).
5. `http://<ip>/`: los sensores aparecen en "Sensores sin asignar". Asignar las MAC
   en `device/config.py` → `CHANNELS` según [docs/FLASHEO_PVVX.md](docs/FLASHEO_PVVX.md)
   y volver a desplegar.
6. `http://<ip>/api/latest` y `http://<ip>/api/status` responden JSON.
7. Modo seguro: `python tools/deploy.py safe` → la consola dice `MODO SEGURO`;
   esperar 2 minutos: no debe haber reinicio por WDT. `python tools/deploy.py run`.
8. Recuperación con BOOT: mantener BOOT, pulsar EN → `MODO SEGURO (botón BOOT presionado)`.

## Validación en la tarjeta (M2)

1. `python tools/deploy.py` y `python tools/deploy.py logs`.
2. Al arrancar: `RTD1 Superficie culata: SPI hw 400 kHz (SCK 14 MOSI 13 MISO 12 CS 2)`
   y lo mismo para RTD2. Si dice `sin respuesta por SPI hw` y luego `SPI soft`, el
   respaldo funcionó: anotarlo (los flancos lentos no le sirven al periférico hw).
3. Cada 30 s: `[rtd] RTD1 Superficie culata: T=27.50 °C  R=110.70 Ω  raw=8436  (ok, hw)`.
   Comparar con la referencia y, sobre todo, el **raw** (ver TROUBLESHOOTING → Rref).
4. `http://<ip>/`: "Superficie culata" y "Exterior sombra" muestran T (sin humedad).
   `/api/latest` trae su `t`; `delta_ext` aparece con el exterior `ok`.
5. `/api/status` → `rtd[]`: `health: "ok"`, `spi_errors` en 0, `bus` (`hw` o `soft`).
6. NTP: el log dice `hora sincronizada con <servidor>`; `/api/status` → `time.ntp_host`.

## Validación en la tarjeta (fase 3)

1. `python tools/deploy.py` (borra de la tarjeta `tlsprobe`, `reset`, `wdt` y `mem`;
   sube `config.mpy` y `certs/`). En los logs: `reinicio: hw=hard app=deploy`.
2. `python tools/deploy.py memprofile`: comparar el total con el anterior (`led`,
   `health`, `config`).
3. A los 5 min: `/api/status` → `storage.records` ≥ 1, `last_ts` múltiplo de 300.
   Cada 5 min sube en 1.
4. Reinicio con datos: pulsar EN o `deploy.py run` → en `http://<ip>/` los
   sensores BLE (cuando existan) muestran el último valor y no "sin datos". En el
   serial: `N sensores BLE precargados…` y `RSSI None … (precargado)`.
5. Modo envío: `python tools/deploy.py sync`. En el serial `[sync] modo envío
   (manual)`, `WiFi en … ms | idf …, bloque …`, `pendientes: N registros` y una línea
   por host con `OK` o `FALLÓ`, memoria antes del handshake y el mínimo después.
   Luego reinicia solo y el modo normal informa `app=sync_ok` y el resumen. Pegar
   esas líneas: deciden si `SYNC_TLS_VERIFY = True` cabe en memoria.
6. `/api/status` → `sync.last` con el detalle; `reset.app` = `sync_ok`.
7. Si todo va bien, `SYNC_ENABLED = True` y desplegar: un modo envío cada hora
   (tras el registro de las :55).
8. Confirmar las raíces con `openssl s_client` (sección Certificados).

## Pendientes

- [ ] Subir el tag `arduino-v0.2.0` desde el PC (el entorno de la sesión no puede
      subir tags): `git fetch origin && git tag arduino-v0.2.0 origin/arduino-legacy && git push origin arduino-v0.2.0`.
- [ ] Copiar `Clean_Max31865.py` y `Dirty_Max31865.py` a `device/lib/rtd/legacy/` (referencia para M2).
- [ ] Llenar la tabla de memoria.
- [ ] Confirmar si GPIO34 lee el selector RS232/RS485.
- [ ] Nombre final del proyecto.
- [ ] MAC de cada LYWSD03MMC después del flasheo (en `device/config.py`).
- [ ] Bot de Telegram (token y chat_id) y Google Sheet de destino.
- [ ] Cuotas vigentes de Apps Script (fase 5).
- [x] Cadenas TLS de Google y Telegram: verificadas en la tarjeta el 2026-12-15 con
      `SYNC_TLS_VERIFY = True` (repetir con `openssl s_client` si algún día fallan).
