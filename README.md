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
| 3 | Agregador de 5 min y almacenamiento (registro de 29 B, ≥ 90 días) | ⏳ |
| 4 | API completa y dashboard | ⏳ |
| 5 | Sincronización a Apps Script y alertas Telegram | ⏳ |
| 6 | Documentación y robustez | ⏳ |

## Estructura

```
device/                 lo que se copia a la tarjeta (raíz del sistema de archivos)
  boot.py, main.py      main.py = ventana de 2 s + MODO SEGURO + arranque de app
  app.py                tareas asyncio y lazo principal
  config.py             pines, canales, tiempos (único lugar con GPIOs)
  secrets_example.py    plantilla → secrets.py (NO versionado)
  lib/
    system/  log, wdt, mem, reset, led, wifi, ntp
    core/    clock (monotónico), timeutil, channels, latest (/api/latest v1)
    ble/     bthome (parser), sensors (tabla por MAC), scanner (gap_scan pasivo)
    web/     server (HTTP asyncio), api (rutas JSON)
    rtd/     pt100 (IEC 60751), max31865 (driver), manager (tarea); legacy/ = referencia, no se sube
    storage/ sync/ alerts/   (fases 3–5)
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

`ntptime.settime()` (1–2 s) y, desde la fase 5, `requests` (DNS + TLS + redirección
302 de Apps Script: varios segundos) son **bloqueantes**: mientras duran no se
atiende la web, no se vacía la cola BLE y no corre ninguna otra tarea. Por eso:

- el WDT es de **90 s** (`config.WDT_TIMEOUT_MS`, ≥ 60 s);
- se llama `wdt.feed()` antes y después de cada llamada bloqueante;
- durante cada envío HTTPS se pausa el escaneo BLE (libera RAM y radio para TLS)
  y solo hay una conexión HTTPS a la vez.

Los anuncios BLE que lleguen durante la pausa se pierden; pvvx repite cada
medición varias veces, así que no hay huecos en los datos de 5 min.

## Pruebas

La lógica pura (parser BTHome, tabla de sensores, `/api/latest`, tiempo) se prueba
en CPython con los mismos vectores que tenía el firmware C++:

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
| GET | `/api/status` | Diagnóstico: memoria (gc y ESP-IDF, actual y mínimo), WiFi, hora, BLE, sensores, RTD, HTTP, últimos eventos |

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
- Menos memoria fija: `LOG_RING` 24, `BLE_MAX_SENSORS` 16; la sonda TLS solo se
  carga si está activada.
- Diagnóstico:
  - `mem.marks`: memoria a los 3, 10, 30, 60 min, 6 h y 24 h, también por serial
    (`mem: a los N min …`).
  - `mem.growths`, más el aviso `el montón de Python creció X → Y KB`.
  - Aviso `ESP-IDF bajo` cuando el libre baja de 8 KB.
  - `python tools/deploy.py memprofile`: RAM viva que agrega cada módulo al
    importarse. Dice dónde recortar para quedar por debajo de 56 KB.

## Sonda TLS (diagnóstico para la fase 5)

En `device/config.py`, `TLS_PROBE_ENABLED = True` y desplegar. Cada 10 min hace un
handshake HTTPS (`HEAD /` a `script.google.com`) en tres casos: BLE activo, BLE en
pausa (`gap_scan(None)`) y BLE apagado (`active(False)`). Por cada caso registra:

- si conectó, y la línea de estado o el error (p. ej. `OSError(-17040)` = mbedTLS
  sin memoria);
- ESP-IDF libre y bloque mayor antes del handshake;
- el mínimo de ESP-IDF antes y después (si bajó, se alcanzó durante el handshake);
- el montón de Python antes y después (detecta si TLS lo hizo crecer).

Se ve por serial (`[tls] active OK en 2345 ms | …`) y en `/api/status` →
`tls_probe.results`. ⚠ Cada handshake congela el lazo varios segundos. Al terminar
la medición, volver a `TLS_PROBE_ENABLED = False`.

**Diseño tentativo de la fase 5** (se confirma o descarta con la sonda): una vez por
hora, apagar BLE → `gc.collect()` → envíos (Apps Script y Telegram, uno a la vez) →
encender BLE. Los anuncios perdidos durante el envío no generan huecos (pvvx repite
cada medición varias veces y el agregado es de 5 min).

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
