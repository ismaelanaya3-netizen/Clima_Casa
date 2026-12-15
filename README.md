# Clima Casa — monitoreo térmico del apartamento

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
| 1 | Sistema (watchdog, LED, logs, heap, motivo del reset), WiFi, NTP, sonda de tamaño | ✅ compila · ⏳ validar en tarjeta |
| 1.5 | Corte vertical: escaneo NimBLE + parser BTHome + tabla por MAC + `/api/latest` + página mínima | ⏳ |
| 2 | RTD (MAX31865) | ⏳ |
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

### Medir tamaño (sonda de la fase 1)

El entorno `esp32_probe` enlaza NimBLE, AsyncWebServer, ArduinoJson y una
conexión TLS de prueba, para conocer el tamaño real del binario antes de cerrar
las particiones:

```bash
pio run -e esp32_probe -t size
pio run -e esp32_probe -t upload && pio device monitor
```

Por serial imprime el heap libre/mínimo después de iniciar cada componente. Anotar
los resultados en la sección "Presupuesto de recursos".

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
- **GPIO12 (MISO de RTD #1) es pin de arranque MTDI.** Si está en alto al
  encender, la flash se configura a 1,8 V y el ESP32 no arranca. Si aparecen
  fallas de arranque (`flash read err` o el chip no arranca con la PT100
  conectada), fijar el voltaje de la flash por eFuse:
  `espefuse.py --port <PUERTO> set_flash_voltage 3.3V`.
  **Es irreversible.** Hacerlo solo si es necesario y dejarlo anotado aquí.
- **GPIO2 (CS de RTD #1)** debe estar en bajo o flotante para el modo descarga.
  Si el flasheo por USB falla, mantener presionado BOOT durante la carga.
- **GPIO9/GPIO10 (RS232)** son de la flash interna: el RS232 queda fuera de servicio.
- **WiFi + BLE:** con ambos activos, el modo de ahorro del módem WiFi debe quedar
  encendido (`WiFi.setSleep(true)`, el valor por defecto); desactivarlo provoca
  un abort en el coexistidor.

## Presupuesto de recursos

Compilado con Arduino-ESP32 2.0.17 (`espressif32 @ 6.9.0`), NimBLE-Arduino 2.6.0,
AsyncTCP 3.6.1, ESPAsyncWebServer 3.12.1 y ArduinoJson 7.4.3.

| Medida | Valor | Fuente |
|---|---|---|
| Binario firmware fase 1 (`esp32`) | 753.161 B (52,2 % de 1,375 MiB) | `pio run` |
| Binario sonda (`esp32_probe`: + NimBLE, web, JSON, TLS) | 1.158.761 B (80,4 %) | `pio run` |
| RAM estática fase 1 / sonda | 48.524 B / 57.376 B | `pio run` |
| Heap libre tras WiFi | — | serial, sonda |
| Heap libre tras NimBLE | — | serial, sonda |
| Heap libre tras servidor web | — | serial, sonda |
| Heap mínimo durante TLS | — | serial, sonda |

Margen estimado para las fases 2–5 (MAX31865, LittleFS, sincronización, alertas,
API): ~280 KB. Se mantiene el plan A de particiones (con OTA).

### Validación de la fase 1 en la tarjeta

1. `pio run -e esp32_probe -t upload && pio device monitor`
2. Verificar en el serial: motivo del reset, conexión WiFi, `hora sincronizada`,
   las líneas `heap tras …` y la línea `TLS GET … → 204`.
3. Copiar los valores de heap a la tabla de arriba.
4. Con los sensores ya flasheados, la línea `BLE: … BTHome` debe contar anuncios.
5. `http://<ip>/probe` devuelve el heap y los contadores en JSON.
6. LED: parpadeo lento sin WiFi → doble destello esperando NTP → latido cada 3 s.

## Pendientes

- [ ] Verificar Rref (430 Ω): a ~25 °C la PT100 debe marcar ~109,7 Ω.
- [ ] Confirmar si GPIO34 lee el selector RS232/RS485.
- [ ] Nombre final del proyecto.
- [ ] MAC de cada LYWSD03MMC después del flasheo.
- [ ] Bot de Telegram (token y chat_id) y Google Sheet de destino.
- [ ] Cuotas vigentes de Apps Script (fase 5).
