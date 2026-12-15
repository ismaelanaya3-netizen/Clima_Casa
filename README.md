# Clima Casa — monitoreo térmico del apartamento

> ⚠ **Migración en curso a MicroPython v1.22.1** (la tarjeta no admite flasheo por
> USB). El código C++/Arduino de las fases 0–2 está en la rama `arduino-legacy`.

> Nombre provisional (`XX_Clima_Casa`): reemplazar según la nomenclatura del portafolio.

Gateway ESP32 que recibe sensores BLE LYWSD03MMC (firmware pvvx, BTHome v2) y
dos PT100 (MAX31865). Agrega cada 5 minutos, guarda en LittleFS, sincroniza a
Google Sheets y avisa por Telegram. Dashboard web local y API JSON (también para
el canal Roku "Clima TV").

La especificación completa está en la conversación de diseño. Esta guía recoge lo
necesario para compilar, flashear y mantener el proyecto.

## Estado por fases

| Fase | Contenido | Estado |
|---|---|---|
| 0 | Estructura, pines, configuración, particiones | ✅ |
| 1 | Sistema (watchdog, LED, logs, heap, motivo del reset), WiFi, NTP, sonda TLS | ✅ compila · ⏳ validar en tarjeta |
| 1.5 | Corte vertical: escaneo NimBLE + parser BTHome + tabla por MAC + `/api/latest` + página mínima | ✅ compila · ⏳ validar con sensores |
| 2 | RTD (MAX31865): driver propio, one-shot, fallas, serial T/R; `/api/status` | ✅ compila · ⏳ validar en tarjeta |
| 3 | Agregador de 5 min y almacenamiento en LittleFS | ⏳ |
| 4 | API completa y dashboard | ⏳ |
| 5 | Sincronización a Apps Script y alertas Telegram | ⏳ |
| 6 | Documentación y robustez | ⏳ |

## Estructura

```
firmware/
  platformio.ini, partitions.csv
  include/  board_pins.h (único lugar con GPIOs), app_config.h, secrets*.h
  src/      main.cpp + módulos: ble rtd core storage net web sync alerts system
  data/     dashboard (se sube a LittleFS)
  test/     pruebas nativas (Unity)
apps_script/Code.gs   receptor en Google Sheets
docs/                 calibración, flasheo pvvx, troubleshooting
```

Regla: ningún archivo de más de ~400 líneas; ningún GPIO fuera de `board_pins.h`.

## Compilar y flashear

Requisitos: [PlatformIO Core](https://platformio.org/install/cli) o la extensión de VS Code.

```bash
cd firmware
cp include/secrets.example.h include/secrets.h   # y completar
pio run -e esp32                                  # compilar
pio run -e esp32 -t upload                        # flashear
pio device monitor                                # consola serial (115200)
```

Sin `secrets.h` el proyecto compila igual (con aviso) usando los valores de ejemplo.

### Pruebas nativas

```bash
cd firmware
pio test -e native
```

Alternativa sin PlatformIO (g++ + Unity, descarga Unity desde GitHub la primera vez):

```bash
cd firmware
./test/run_native_gpp.sh
```

### Sonda TLS (`esp32_probe`)

El entorno `esp32_probe` agrega al firmware una conexión TLS de prueba
(`https://www.google.com/generate_204`) cada 10 minutos, con el escaneo BLE en
pausa, y registra el heap mínimo durante la conexión. Sirve para medir el peor
caso de RAM antes de escribir la sincronización y las alertas (fase 5).

```bash
pio run -e esp32_probe -t upload && pio device monitor
```

## API

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/` | Página mínima: tarjetas por canal, refresco cada 10 s, sensores sin asignar |
| GET | `/api/latest` | Último valor por canal. Formato v1 estable (lo usa el Roku) |
| GET | `/api/status` | Diagnóstico: heap libre y mínimo, WiFi, hora, BLE, sensores, RTD (T, R, raw, fallas), últimos eventos |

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

- `ts`: epoch UTC, o `null` mientras no haya hora por NTP.
- Cada canal trae siempre las 8 claves; un dato que falta va como `null`, nunca como 0.
- `ok`: hay temperatura y tiene menos de 15 min.
- `delta_ext`: canal menos exterior, solo para canales `ok` y si el exterior está `ok`.
- `unassigned`: sensores BTHome cuya MAC no está en ningún canal (ver
  [docs/FLASHEO_PVVX.md](docs/FLASHEO_PVVX.md)).
- Compatibilidad: se pueden **agregar** campos. Quitar o renombrar un campo obliga a subir `v`.

## Particiones (4 MB, con OTA)

| Partición | Offset | Tamaño |
|---|---|---|
| nvs | 0x9000 | 20 KiB |
| otadata | 0xE000 | 8 KiB |
| app0 | 0x10000 | 1,375 MiB |
| app1 | 0x170000 | 1,375 MiB |
| LittleFS (`spiffs`) | 0x2D0000 | 1,125 MiB (288 bloques) |
| coredump | 0x3F0000 | 64 KiB |

**Plan B** si el binario supera 1,375 MiB: app0/app1 de `0x170000` (1,4375 MiB) y
LittleFS de `0x100000` (1 MiB, 256 bloques).

Retención estimada con el registro de 29 B (4 B de hora + 7 × 3 B BLE + 2 × 2 B RTD):
288 registros/día = 8.352 B → 3 bloques de 4 KiB por día. Con ~265 bloques útiles
dan ~88 días (plan B: ~78 días). Objetivo: 60–75 días. Se confirma en la fase 3.

## Precauciones de hardware

- **SPI lento (≤ 500 kHz–1 MHz):** SDI, SCLK y CS llegan al MAX31865 por diodos
  con pull-ups; los flancos de subida son lentos.
- **No se puede flashear por USB** (en download mode la flash no responde). El
  eFuse `set_flash_voltage 3.3V` ya está quemado y no lo resolvió. MicroPython
  v1.22.1 está instalado y el código se sube por el REPL. Detalle en
  [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md#flasheo-por-usb-no-es-posible-en-esta-tarjeta).
- **GPIO2 (CS de RTD #1)** debe estar en bajo o flotante para el modo descarga.
  Si el flasheo por USB falla, mantener presionado BOOT durante la carga.
- **GPIO9/GPIO10 (RS232)** son de la flash interna: el RS232 queda fuera de servicio.
- Diagnóstico detallado (GPIO12 y eFuse, SSID con espacio, alimentación por USB,
  PT100): [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).
- **WiFi + BLE:** con ambos activos, el modo de ahorro del módem WiFi debe quedar
  encendido (`WiFi.setSleep(true)`, el valor por defecto); desactivarlo provoca
  un abort en el coexistidor.

## Presupuesto de recursos

Compilado con Arduino-ESP32 2.0.17 (`espressif32 @ 6.9.0`), NimBLE-Arduino 2.6.0,
AsyncTCP 3.6.1, ESPAsyncWebServer 3.12.1 y ArduinoJson 7.4.3.

| Medida | Valor | Fuente |
|---|---|---|
| Binario fase 1 (sistema + WiFi + NTP) | 753.161 B (52,2 % de 1,375 MiB) | `pio run` |
| Binario fase 1.5 (`esp32`: + NimBLE + web + JSON) | 1.009.121 B (70,0 %) | `pio run` |
| Binario fase 1.5 + sonda TLS (`esp32_probe`) | 1.169.241 B (81,1 %) | `pio run` |
| Binario fase 2 (`esp32`: + MAX31865 + `/api/status`) | 1.024.241 B (71,0 %) | `pio run` |
| Binario fase 2 + sonda TLS | 1.184.169 B (82,1 %) | `pio run` |
| RAM estática fase 2 / con sonda | 63.576 B / 65.376 B | `pio run` |
| Heap libre tras WiFi | — | serial: `tras WiFi` |
| Heap libre tras NimBLE | — | serial: `tras NimBLE` |
| Heap libre tras servidor web | — | serial: `tras web` |
| Heap mínimo durante TLS | — | serial: `TLS GET` (sonda) |

Margen estimado para las fases 2–5 (MAX31865, LittleFS, sincronización, alertas,
API): ~270 KB sobre la sonda. Se mantiene el plan A de particiones (con OTA).

### Validación en la tarjeta (fases 1, 1.5 y 2)

1. `cp include/secrets.example.h include/secrets.h` y poner el WiFi.
2. `pio run -e esp32_probe -t upload && pio device monitor`
3. En el serial: motivo del reset, `conectado: IP …`, `hora sincronizada`, las
   líneas `heap tras …` y `TLS GET → 204`. Copiar los valores de heap a la tabla.
4. LED: parpadeo lento sin WiFi → doble destello esperando NTP → latido cada 3 s.
5. Cada minuto sale una línea `ble: anuncios … BTHome …`. Con los sensores
   flasheados, "nuevos" debe crecer y "cifrados" e "inválidos" deben quedar en 0.
6. Abrir `http://<ip>/`: los sensores aparecen en "Sensores sin asignar".
   Asignar las MAC según [docs/FLASHEO_PVVX.md](docs/FLASHEO_PVVX.md).
7. `http://<ip>/api/latest` devuelve el JSON descrito arriba.
8. PT100: cada 30 s el serial imprime `RTD1 culata: T=… R=… raw=…` y lo mismo para
   `RTD2 exterior`. Comparar con la referencia de MicroPython (RTD1 27,50 °C /
   110,70 Ω; RTD2 28,83 °C / 111,21 Ω, con la temperatura del momento).
   `/api/status` → `rtd[].health` debe ser `ok` y `spi_errors` debe quedar en 0.
9. Heap con WiFi + NimBLE + web: `/api/status` → `heap.free` y `heap.min`. Copiarlos
   a la tabla de arriba.

## Pendientes

- [x] Rref 430 Ω coherente con la medición en MicroPython (110,70 Ω a 27,50 °C).
- [ ] Comparar las lecturas del firmware con la referencia de MicroPython.
- [ ] Confirmar si GPIO34 lee el selector RS232/RS485.
- [ ] Nombre final del proyecto.
- [ ] MAC de cada LYWSD03MMC después del flasheo (anotarlas en `src/core/channels.cpp`).
- [ ] Bot de Telegram (token y chat_id) y Google Sheet de destino.
- [ ] Cuotas vigentes de Apps Script (fase 5).
