# Solución de problemas — gateway Clima Casa

> **Plataforma:** **MicroPython v1.23.0** ESP32_GENERIC (desde 0.6.1; hasta
> 0.5.7 fue v1.22.1 y la 0.6.0 corrió en v1.29.0). El firmware C++/Arduino queda
> en la rama `arduino-legacy`. Receta de flasheo y versiones probadas: ver
> «Flasheo de MicroPython».

Primero, el diagnóstico rápido:

- **Serial** (`python tools/deploy.py logs`): al arrancar imprime el
  motivo del reset (`reinicio: hw=… app=…`), la memoria tras cada etapa
  (`mem: tras …`), el WiFi y la hora NTP. Cada minuto imprime las líneas `estado`
  (memoria, WiFi, BLE y una por sensor).
- **`http://<ip>/api/status`:** memoria (actual y mínimo), WiFi, hora, BLE,
  sensores, RTD y los últimos 32 eventos del log.
- **`python tools/deploy.py lasterror`:** último error de la app (`/lasterror.txt`).

---

## Motivo del reinicio

`machine.reset_cause()` de v1.22 (y de 1.29) da `hard` tanto para un `machine.reset()` planeado
como para un cuelgue (Guru Meditation). Para distinguirlos se usa la **memoria RTC**
(`system/rtcstate`), que sobrevive a `machine.reset()`, a un cuelgue y al WDT,
pero **no** a un encendido ni al pulsador EN:

- todo reinicio planeado escribe `why=<motivo>` antes de `machine.reset()`;
- antes de una operación riesgosa se escribe `risk=<operación>` y se borra al terminar.

El arranque informa `reinicio: hw=<hardware> app=<motivo>` (también en
`/api/status` → `reset`):

| `app` | Significado | ¿Anómalo? |
|---|---|---|
| `deploy` | `tools/deploy.py` (despliegue, `safe`, `run`, `memprofile`) | no |
| `sync_req` | el modo normal pidió el modo envío (solo se ve si main.py no llegó a leerlo) | no |
| `sync_ok` / `sync_fail` / `sync_err` | fin del modo envío: todo OK / alguna conexión falló / error antes de las conexiones (WiFi, flash…). Detalle en `/api/status` → `sync.last` | no (el envío sí falló) |
| `mem_low` | memoria crítica: reinicio de protección | **sí** |
| `crash` / `sync_crash` | excepción en la app / en el modo envío (ver `deploy.py lasterror`) | **sí** |
| `hard@<op>` | cuelgue (Guru Meditation) durante `<op>`: `ble_init`, `sync`, `sync:wifi`, `sync:ntp`, `sync:flash`, `sync:tls:<host>` | **sí** |
| `wdt@<op>` | el WDT cortó `<op>`. En el modo envío = se excedió `SYNC_MAX_S` (60 s); los datos siguen en la cola | **sí** |
| `web_hung` | el servidor web no sirvió nada en 2 min con clientes esperando, ni tras reiniciarlo | **sí** |
| `wdt@web:close` | el WDT cortó el cierre de un socket (lwIP sin memoria de ESP-IDF; ver abajo) | **sí** |
| `hard?` | reinicio por hardware sin marca: cuelgue fuera de una operación marcada | **sí** |
| `wdt` | el WDT del modo normal (90 s) venció: el lazo se trabó | **sí** |
| `none` con `hw=pwron` | encendido, pulsador EN **o autoreset por USB** (ver abajo) | — |

### `POWERON_RESET` sin que nadie toque la tarjeta (con USB conectado)

Observado el 2026-12-15 entre 04:31 y 04:48: varios `hw=pwron` seguidos con la
tarjeta conectada al PC. Causa probable: **Windows suspende y reactiva el puerto
USB**; al hacerlo el CP2102 mueve DTR/RTS, y el circuito de autoreset de la tarjeta
pulsa **EN**, que el ESP32 informa como `POWERON_RESET` (igual que un corte de
energía). No es una falla del firmware ni de la fuente.

- En operación la tarjeta va **solo con la fuente de 12 V, sin USB**: no aplica.
- Si molesta durante pruebas largas con USB: desactivar la suspensión selectiva de
  USB en Windows (Opciones de energía → Configuración de USB) o la opción "Permitir
  que el equipo apague este dispositivo" del puerto en el Administrador de dispositivos.
- Un `pwron` con la tarjeta en 12 V sin USB sí indica un corte o caída de la fuente.

---

## WiFi

### El SSID termina en espacio (`"IA-KJ "`)

El SSID de la casa tiene un **espacio al final**. En `device/secrets.py` hay que
escribirlo exacto, con el espacio dentro de las comillas:

```python
WIFI_SSID = "IA-KJ "   # ← el espacio final es parte del nombre
```

El firmware no recorta el SSID. Para comprobarlo, al conectar imprime el largo:

```
[wifi] conectando a "IA-KJ " (6 caracteres)…
```

Si dice **5 caracteres**, falta el espacio. El síntoma es que nunca conecta y el
serial muestra `sin conexión tras 20 s: no_ap_found (…)`.

### La conexión se cae al iniciar el WiFi con alimentación solo por USB

Al encender la radio WiFi, el ESP32 tiene picos de consumo de varios cientos de mA.
Por el micro-USB, sobre todo con cables largos o puertos de PC, el voltaje cae y
pasa una de estas cosas:

- el chip se reinicia (el siguiente arranque muestra un reset inesperado), o
- el puerto serial se desconecta y la consola se cae.

**Solución:** alimentar la tarjeta con una **fuente externa de 9–12 V y al menos 1 A**
por la entrada de 5–24 VDC (el regulador de la tarjeta la baja). El USB se puede
dejar conectado al mismo tiempo para la consola y el REPL. MicroPython 1.22 no
distingue el brownout en `machine.reset_cause()`: un reinicio con `hw` distinto de
`pwron`/`soft` y sin motivo de la app apunta a la alimentación.

---

## Flasheo de MicroPython (esta tarjeta)

La tarjeta corre **MicroPython 1.23.0 ESP32_GENERIC** desde 0.6.1 (antes: 1.22.1
hasta 0.5.7, y 1.29.0 brevemente con 0.6.0). Se flashea por USB con esptool; el
código del proyecto se sube después con `tools/deploy.py` (por el REPL), con
`mpy-cross==1.23.0` (`deploy.py` se niega si no coincide con la tarjeta).

### Versiones probadas

| | 1.22.1 (hasta 0.5.7) | **1.23.0 (desde 0.6.1)** | 1.29.0 (0.6.0) |
|---|---|---|---|
| ESP-IDF | v5.0.4 | **v5.0.4** | más nuevo |
| Tabla / VFS con 16 MB | `4MiB`: 2048 KB | **`4MiB`: 2048 KB fijos** | `4MiBplus`: 14336 KB |
| mpy / TLS | v6.2 / `ssl` (C) con `SSLContext` | **v6.3 / `tls` + `ssl.py`** | v6.3 / `tls` + `ssl.py` |
| ESP-IDF libre por etapa (arranque / rtd / wifi / ble / web) | 81624 / 79800 / 47108 / 17296 / 16848 | **81820 / 79988 / 47076 / 15216 / 14768** | sin medir con la app |
| ESP-IDF en reposo (bloque mayor) | ~10 KB | **~7,8–8,3 KB (5,4–7,2 KB)** | — |
| Montón de Python vivo en reposo | ~97 KB (0.5.6) | **106,6 KB con 0.6.0** (libre real 5,4 KB); 0.6.1 recorta ~12 KB | — |
| Consola, sin WiFi ni BLE | `gc.mem_free` ~84000, ESP-IDF ~82 KB | — | `gc.mem_free` 162160, ESP-IDF ~142 KB (bloque 110 KB) |

**Por qué 1.23:** usa exactamente el mismo ESP-IDF (5.0.4) que 1.22.1, con el
que WiFi, BLE y los umbrales de memoria de la 0.5.x quedaron probados en esta
tarjeta, y a la vez trae lo que la 0.6 necesita (mpy v6.3, módulo `tls` con
`SSLContext`, `asyncio.open_connection(ssl=…)`, `TCP_NODELAY`). La 0.6.x corre
sin cambios (solo se evitó `str.startswith` con tupla, que llegó en 1.25;
`ipconfig` llegó en 1.24 y el código cae a `ifconfig`). Lo que se pierde frente a
1.29: el VFS queda en **2 MB** (≈ 95–100 días de historial, no 2 años: ver
README → Almacenamiento) y el reposo de ESP-IDF es ~2 KB menor que en 1.22.1.
Si 1.23 no alcanzara, la siguiente es **1.25.0** (ESP-IDF 5.2.2, misma tabla
de 2 MB, con `ipconfig` y `startswith` con tupla); hay que volver a medir.

### Datos de esta tarjeta

| Dato | Valor |
|---|---|
| Módulo | ESP32-WROOM-32D sin PSRAM, flash de **16 MB** |
| Adaptador | CP2102 en **COM7**, con auto-reset por DTR/RTS |
| Firmware | **`ESP32_GENERIC-20240602-v1.23.0.bin`** de micropython.org/download/ESP32_GENERIC, sha256 `5e442176c7e90347aa102915077dda59f795af190f907f3919ee1e4e57984716`. **No** la variante `ESP32_GENERIC-D2WD` (para el ESP32-D2WD de 2 MB) **ni** el `.app-bin` (solo la aplicación, para actualizar por OTA: sin bootloader ni tabla de particiones) |
| Tabla de particiones | la del genérico 1.23, `partitions-4MiB.csv`: nvs, phy, factory (1984 KB) y **VFS de 2048 KB** en 0x200000, aunque la flash sea de 16 MB (`4MiBplus` llegó en 1.26) |
| Velocidad | **115200** siempre: a 230400 o más se pierden bytes y esptool falla a mitad |
| eFuse | `XPD_SDIO_FORCE` ya quemado (flash fija a 3,3 V; irreversible, correcto para el WROOM-32D) |

### Receta

**GPIO2 debe estar en GND durante el reinicio** a download mode. En esta tarjeta
GPIO2 es el CS de la RTD1 y queda en alto por diseño (pull-up del MAX31865): con
GPIO2 en alto el ROM no entra bien en download mode. Muy probablemente eso
explica el diagnóstico del 2026-12-15 (flash_id `00`/`FF`, atribuido entonces al
MAX3232 en GPIO9/10): con GPIO2 a GND el flasheo funciona.

1. Cerrar Thonny y cualquier monitor serial (COM7 admite un solo programa).
2. Respaldar lo que se quiera conservar: el borrado se lleva `/config.json`
   (nombres, MAC, offsets, umbrales), `/data` (registros), `/events.txt` y
   `/secrets.py`:
   ```bash
   python tools/deploy.py safe
   ```
   ```bash
   python -m mpremote connect COM7 fs cp :config.json config_respaldo.json
   ```
3. Puentear **GPIO2 a GND** (cable dupont al pin del CS de la RTD1).
4. Borrar toda la flash. El auto-reset del CP2102 pone GPIO0 en bajo y reinicia;
   **cuando aparezca `Stub flasher running` se puede soltar el puente** (el resto
   del comando ya no depende de GPIO2):
   ```bash
   python -m esptool --chip esp32 --port COM7 --baud 115200 erase-flash
   ```
   Si esptool queda en `Connecting....`: revisar el puente y repetir; si el
   auto-reset no actúa, mantener BOOT, pulsar EN y soltar BOOT.
5. Repetir el puente para escribir el firmware en **0x1000** (cada comando vuelve
   a reiniciar):
   ```bash
   python -m esptool --chip esp32 --port COM7 --baud 115200 write-flash 0x1000 ESP32_GENERIC-20240602-v1.23.0.bin
   ```
   (esptool 4.x usa `erase_flash` / `write_flash` con guion bajo; 5.x acepta los
   dos.)
6. Comprobar con mpremote: versión 1.23.0 y VFS de ~2048 KB:
   ```bash
   python -m mpremote connect COM7 exec "import sys,os; print(sys.implementation); s=os.statvfs('/'); print(s[0]*s[2]//1024, 'KB')"
   ```
7. Desplegar el proyecto con las herramientas de `tools/requirements.txt`
   (`mpy-cross==1.23.0`; la tarjeta vacía no tiene `main.py`: `deploy.py` lo
   detecta por el `>>>` y usa el camino del raw REPL; crea las carpetas):
   ```bash
   python tools/deploy.py
   ```
   y volver a cargar la configuración en el dashboard (Configuración) o subir el
   respaldo: `python tools/deploy.py safe`, luego
   `python -m mpremote connect COM7 fs cp config_respaldo.json :config.json`,
   luego `python tools/deploy.py run`.

### Cambiar entre 1.23 y 1.29 (o volver al genérico si algo falla)

Pasar entre 1.23 (VFS de 2 MB en 0x200000) y 1.29 (`4MiBplus`, VFS de 14 MB)
**exige erase-flash** en los dos sentidos: un VFS de un firmware no sirve en la
partición del otro. Repetir la receta completa (**erase-flash** y
**write-flash 0x1000**, ambos con GPIO2 a GND y a 115200), instalar el
`mpy-cross` de la misma versión que el firmware y desplegar de nuevo. Lo mismo si
un firmware propio o una actualización no arranca, o arranca en ciclo. Conservar
una copia local del `.bin` para no depender de la descarga.

Firmware propio (0.7.0, código congelado, tabla de 16 MB): compilar, flashear,
verificar, hotfix y **cómo volver al genérico 1.23.0 + 0.6.x** en
[FIRMWARE.md](FIRMWARE.md) (§3 y §7).

### Cómo recuperar acceso si el programa se cuelga

El REPL es la vía de acceso diaria (reflashear borra todo). El watchdog de ESP32
no se detiene con soft reboot (Ctrl-D): solo un reset de hardware lo apaga. Desde
0.5.6 Ctrl-C no detiene la app (ver «Caída sin USB» más abajo).

1. `python tools/deploy.py safe` (envía la orden por el serial: la app crea
   `/safemode` y hace `machine.reset()`).
2. Si eso no responde: mantener **BOOT** presionado, pulsar **EN**, soltar BOOT
   a los ~3 s. `main.py` ve el botón y no arranca la app ni el WDT.
3. Ya en modo seguro, el REPL queda libre para Thonny o `mpremote`. Para volver:
   `python tools/deploy.py run`. Si nadie se conecta, vuelve solo a los 10 min;
   para trabajar más tiempo a mano: `from system import safemode; safemode.hold()`
   (30 min más; se puede repetir).

## PT100 / MAX31865

Cada 30 s el serial imprime una línea por canal (no va al log de `/api/status`
para no llenarlo; los cambios de estado sí):

```
[rtd] RTD1 Superficie culata: T=27.49 °C  R=110.70 Ω  raw=8436  (ok, hw)
[rtd] RTD2 Exterior sombra: T=28.81 °C  R=111.21 Ω  raw=8475  (ok, hw)
```

**Referencia** (medida en esta tarjeta con MicroPython y SoftSPI en los mismos pines):

| Canal | T | R | raw esperado con Rref 430 Ω |
|---|---|---|---|
| RTD1 (HSPI 14/13/12, CS 2) | 27,50 °C | 110,70 Ω | 8436 |
| RTD2 (VSPI 18/23/19, CS 5) | 28,83 °C | 111,21 Ω | 8475 |

### Rref: comparar el raw, no solo la temperatura

Las librerías legacy traen Rref **distintas por defecto**: `Clean_Max31865.py`
usa 429,5 Ω y `Dirty_Max31865.py` 431,2 Ω. El firmware usa 430 Ω en ambos canales
(`config.RTD_REF_OHMS`). Si la medición de referencia se hizo con esos valores por
defecto, el **mismo** chip daría:

| Canal | raw (Rref legacy) | T con Rref 430 Ω |
|---|---|---|
| RTD1 (Clean, 429,5 Ω) | ~8446 | ~27,83 °C (+0,33) |
| RTD2 (Dirty, 431,2 Ω) | ~8451 | ~28,03 °C (−0,80) |

**Resultado en la tarjeta (2026-12-14, firmware M2, ya estable):** RTD1 raw 8438
(27,56 °C) y RTD2 raw 8472 (28,71 °C), casi idénticos a los raw esperados con
430 Ω (8436 / 8475). La referencia se tomó con 430 Ω, así que la hipótesis de la
Rref de las librerías queda **descartada**. La diferencia de ~1,1–1,3 °C entre
sondas es real (sonda o ubicación): se mide con las dos juntas y se corrige con
un offset por canal en la calibración, no en el driver.

### Una serie cae a −30 °C (o a otro valor imposible)

Observado el 2026-12-15 entre ~14:00 y ~16:00. No es un centinela (un dato
faltante se guarda como `-32768` y la API lo entrega como `null`; si se colara
como número sería −327,68 °C, no −30) ni una mezcla de posiciones: el cambio de
canales de ese día solo renombró y asignó MAC, sin cambiar el orden ni la cantidad
(7 BLE + 2 PT100), así que cada posición del registro siguió siendo el mismo canal.
Antes de las 16:04 ningún BLE tenía MAC: esas posiciones estaban vacías, de modo
que la serie solo puede ser una **PT100**.

Una PT100 a −30 °C mide ≈ 88,2 Ω (raw ≈ 6723): dentro del rango válido
(`RTD_MIN_VALID_C` = −40), por eso se guardó. En 3 hilos, un hilo de compensación
flojo o un borne mal apretado mientras se manipula el cableado da justo eso: una
lectura baja y estable que el MAX31865 no marca como falla. Para confirmarlo:

```
http://<ip>/api/history?ch=rtd_culata,rtd_exterior&from=<epoch 13:30>&to=<epoch 16:30>&step=300
```

y en el log, las líneas `[rtd] … R=… raw=…` de esa hora. Si el valor es plano y R
≈ 88 Ω, fue el cableado. El dashboard ya no dibuja esos puntos (ver
[API → Dashboard](API.md#dashboard)).

### PT100 al arrancar

Observado el 2026-12-15: tras algunos reinicios, el exterior arrancó ~1–2 °C más alto
(~31 °C) y luego bajó. Los datos de ese día no apuntan a un error de inicialización
de esa sonda en particular:

- a las 12:24 el exterior subió de 28,2 a 31,2 °C **sin reinicio**, y la culata subió a
  la vez (27,2 → 28,7 °C);
- tras el reinicio de las 12:26, **las dos** arrancaron algo más altas y bajaron.

Para separar un artefacto de la primera conversión de un valor real, desde la fase 4
la tarea de las PT100 hace al arrancar **una conversión de calentamiento que se
descarta** y se registra:

```
rtd: RTD2 Exterior sombra: 1.ª conversión descartada: raw=8539 T=30.98 °C
[rtd] RTD2 Exterior sombra: T=30.95 °C  R=112.04 Ω  raw=8538  (ok, hw)
```

- Si los dos valores son **casi iguales** (±0,05 °C) en varios reinicios, el valor de
  arranque es real: la sonda de verdad estaba así (sol, aire de la ventana, la mano
  al revisar el cableado…). Mira cuánto tarda en bajar: a una sonda en aire le toma
  minutos.
- Si la **descartada difiere** y la siguiente ya coincide con la tendencia, era la
  primera conversión: queda filtrada.
- Si las dos son altas y bajan durante minutos en **cada** reinicio, sin importar la
  hora, anota los raw y avisa: habría que medir más tiempo de bias (hoy 10 ms) o
  revisar el filtro RC de entrada de ese canal.

### Estados (`/api/status` → `rtd[].health`)

| Estado / mensaje | Causa probable | Qué hacer |
|---|---|---|
| `no_response` (config leída `0xFF` o `0x00`) | MISO sin señal, CS o reloj mal, chip sin alimentación | Revisar `config.RTD` y los 5 V del MAX31865 |
| `sin respuesta por SPI hw` → funciona con `soft` | El periférico hw no tolera los flancos lentos | Bajar `RTD_SPI_BAUD` (p. ej. 200000) o fijar `RTD_SPI_MODE = "soft"` |
| `spi_error` intermitente | Las dos lecturas del RTD difieren: ruido o reloj alto | Bajar `RTD_SPI_BAUD` |
| `fault` 0x10/0x08 `FORCE- abierto` | FORCE− o RTDIN− sueltos | Revisar el jumper 2/3 y las borneras (rojo F+, rojo RTDIN+, azul RTDIN−) |
| `out_of_range` con R≈430 Ω (`sonda abierta`) | Sonda abierta | Revisar el cable de la PT100 |
| `out_of_range` con R≈0 Ω (`sonda en corto`) | Sonda en corto | Revisar el cable de la PT100 |
| T estable pero ~2,5 °C de diferencia | Rref distinta de 430 Ω o jumpers en 2 hilos | Medir Rref, revisar jumpers ("3" y "2/3 wire" cerrado, "2 Wire" abierto) |
| `jump` | Salto de más de `JUMP_C` respecto de la última aceptada (ver «Saltos») | Si se repite: cableado/conector |
| `confirming` | Sin referencia (arranque sin registro reciente, o tras 3 fallos): espera 3 lecturas coherentes | Normal ~1 min tras arrancar; si no sale de ahí, la sonda da valores erráticos |

Tras 3 errores seguidos el canal queda sin dato (`"t": null`); mientras tanto se
conserva la última lectura buena. Al volver, pasa por `confirming` (3 lecturas
coherentes) antes de dar dato otra vez. El bias solo se enciende durante cada medición
(~75 ms) para evitar autocalentamiento.

---

## NTP

Se prueban en orden `time.google.com`, `co.pool.ntp.org`, `pool.ntp.org` y
`time.cloudflare.com` (3 s por intento), empezando por el último que funcionó. El
log dice `hora sincronizada con <servidor>`; los fallos salen como
`<servidor> falló: OSError(116)` (116 = ETIMEDOUT). Si fallan todos, se reintenta
cada 60 s. Cada intento bloquea el lazo hasta ~3 s más el DNS.

---

## BLE

La línea `BLE: N anuncios, N BTHome, N nuevos, N dup, N perdidos, N sensores` sale
cada minuto; el detalle está en `/api/status` → `ble`.

| Síntoma | Qué revisar |
|---|---|
| `0 BTHome` | Los sensores no están en BTHome v2. Ver `docs/FLASHEO_PVVX.md` |
| `encrypted` sube | El sensor tiene bindkey: quitar el cifrado en pvvx |
| `invalid` sube | Formato BTHome v1 o anuncio mal formado |
| `dropped` sube mucho | La tarea no vacía la cola a tiempo (lazo bloqueado); subir `BLE_RING_SLOTS` |
| `el escaneo se detuvo; relanzando` frecuente | Revisar la memoria en `/api/status`; no es lo normal |
| `no arrancó` en el log `ble` | Poca memoria al iniciar NimBLE: revisar `/api/status` → `mem.stages` |
| `hard@ble_init` al arrancar | Cuelgue dentro de `bluetooth.BLE().active(True)`; si se repite, anotar memoria de `mem.stages` antes de BLE |
| Cuelgue tras apagar/encender BLE | Conocido en 1.22.1 (3.er ciclo `active(False)`/`active(True)` → `StoreProhibited`). El firmware ya no apaga BLE nunca; los envíos van en el modo envío |
| Sensor en "sin asignar" | Copiar la MAC en `device/config.py` → `CHANNELS` y desplegar |

### Captura baja (pocos anuncios por sensor)

Cada minuto el log trae `BLE min HH:MM: hab_principal 3 (hueco 41s), sala 2 (52s) |
todos 140 | idf mín 7400`, y `/api/status` → `ble_min` guarda los últimos 10
minutos. Esperado con pvvx a 2,5 s: **24 anuncios/min por sensor** con escucha
continua. Qué limita la captura, en orden:

1. **Ventana de escaneo**: con 30/100 ms la radio escuchaba el 30 % del tiempo
   (techo ~7/min). Desde 0.5.4 el valor por defecto es **87,5/96,875 ms (90 %)**.
   Prueba B en la tarjeta (90/100): 10–17 capturas/min por sensor, huecos típicos de
   5–19 s (máx. 42 s), sin minutos vacíos.
1b. **Aliasing** (minutos en cero y sensores que se turnan, prueba A): con un
   intervalo de escaneo que divide el de anuncio (100 ms y 2500 ms), un sensor que
   anuncia **sin** el retardo aleatorio de 0–10 ms de la norma BLE queda con la fase
   casi fija respecto a la ventana y solo deriva con el error de su reloj: entra y
   sale de la ventana en rachas de minutos. Simulación (60–120 min, 200 fases):
   sin retardo y reloj +50 ppm, 30/100 da 67 % de minutos en cero (rachas de ~22
   min) y 30/96,875 ninguno; con el retardo de la norma, ninguna configuración da
   minutos en cero. Por eso el intervalo es 96,875 ms: no divide 2500 ni 10 000 ms
   y no está cerca del beacon WiFi (102,4 ms). NimBLE trunca a múltiplos de 625 µs:
   poner valores exactos (155 × 625 = 96 875).
2. **Coexistencia con WiFi**: ESP32 tiene una sola radio; mientras WiFi transmite o
   espera un beacon, BLE no escucha. Con tráfico web (dashboard) baja más.
3. **RSSI**: por debajo de ~−80 dBm se pierden paquetes aunque la radio escuche.
   Antena del ESP32 lejos de metal, del cable de 12 V y de la caja; probar girar la
   tarjeta.

¿Y la memoria? El controlador BLE del ESP32 usa memoria propia reservada al
arrancar, y NimBLE (el host) reserva sus búferes de eventos al iniciar: no piden
memoria a ESP-IDF por cada anuncio. Si el host se atrasa, NimBLE descarta
informes de anuncio, pero eso depende de que el lazo de Python atienda a tiempo,
no del ESP-IDF libre. Para confirmarlo con datos: en `ble_min`, si `all` (todos los
dispositivos) **no baja** en los minutos con `idf_min` bajo, la memoria no influye.

Con 90 % de ventana la captura media simulada (sin WiFi ni pérdidas de radio) es
~22/min; lo que falta hasta las 10–17/min medidas es coexistencia con WiFi y RSSI.

## Memoria del montón de Python que sube en los primeros minutos

`mem.gc_alloc` sube unos KB en los primeros ~15 min y se estabiliza: son los
anillos que se llenan, no una fuga. Desde 0.5.4 casi todo es de tamaño fijo:

| Qué | Antes (lleno) | Desde 0.5.4 |
|---|---|---|
| `ble_min` | ~4 KB (listas y dicts por minuto, 15 min) | ~1 KB fijo reservado al arrancar (10 min) |
| Log en `/api/status` → `events` | 24 × hasta 160 car., con la línea de estado de cada minuto | 16 × hasta 100 car., sin la línea de estado |
| `core.settings` | ~4 KB siempre cargado | se carga al editar o pedir `/api/channels` y se descarga |
| `core.history` | ~2 KB siempre cargado | se carga en cada `/api/history` y se libera al terminar |

Para distinguir llenado de fuga: anotar `gc_alloc` a los 20, 60 y 180 min con el
dashboard cerrado. Llenado = plano después de ~20 min; fuga = sigue subiendo.

## Modo envío (sync)

| Síntoma | Causa y solución |
|---|---|
| `sync.last.steps[].detail` = `OSError(12)` o `-17040` | Sin memoria para TLS. Mirar `idf_free`/`idf_largest` antes del handshake. Si solo falla con verificación: `SYNC_TLS_VERIFY = False` y avisar |
| `detail` con `verify` / `X509` | La CA raíz del servicio cambió: ver README → Certificados y comprobar con `openssl s_client` |
| `detail` = `sin hora válida` | Sin hora no se verifican certificados. Ocurre tras un corte de energía sin NTP: el modo envío prueba NTP; revisar el WiFi |
| `detail` = `FileNotFoundError` / `ENOENT` | Falta `/certs/*.pem` en la tarjeta: volver a desplegar |
| `app=wdt@sync:…` | Se pasó de `SYNC_MAX_S`. La operación de la marca es la que se colgó. Los datos siguen pendientes |
| `detail` = `dns: OSError(-202) tras 3 intentos` | `-202` = `EAI_FAIL` de lwIP: **falló el DNS**, no TLS ni memoria (servidor DNS que no responde, el DHCP no dio DNS, tiempo agotado). Desde 0.7.2 el modo envío anota `sync.last.net` (`ip`, `gw`, `dns`) y reintenta `SYNC_DNS_TRIES` veces; si un host los agota, los siguientes prueban una vez (el WDT de `SYNC_MAX_S` no espera). Probar desde el REPL: `w.ifconfig()[3]` y `socket.getaddrinfo("script.google.com", 443)`; revisar el DNS del router |
| `sync.live.ok` = `false` (envío en vivo, 0.7.3) | Ver `sync.live.error`: `OSError(12...)` = sin memoria de ESP-IDF en el handshake (revisar `idf_min`, `idf_largest_min`); `MemoryError` o `growths` > 0 = Python sin margen (`gc_headroom_min`); `HTTP 4xx/5xx` o `apps: token` = URL o token de Apps Script; `timeout 45 s` = red. Tras `SYNC_LIVE_FAILS_MAX` (2) fallos seguidos la tarjeta se reinicia en modo envío (`reset.app` = `sync_req`, `sync.live.fallback` = `true`). Para volver al envío por reinicio: `SYNC_MODE = "reboot"` en `config.py` y `deploy.py` |
| `sync.live.aborted` = `idf_pre_hs … < 24576` o `el montón de Python creció` (0.7.4) | El envío en vivo no intentó el handshake: no había memoria y pasó directo al respaldo por reinicio (normal si ocurre de vez en cuando). Si es siempre, volver a `SYNC_MODE = "reboot"` y mandar el resultado de `tlstest` (`idf_pre_hs_min`, `gc_headroom_min`, `gc_grew`, `phase_gc_max`) |
| El dashboard dice «reconectando…» unos segundos (0.7.7) | Una petición se cortó sin respuesta (típico durante un envío en vivo); se reintenta cada 3 s y se conservan los valores. Si pasa de ~20 s dice «Sin conexión con el gateway»: revisar WiFi/IP. `web.hold_lost` y `web.dropped` cuentan los cortes durante envíos |
| El dashboard dice «sincronizando…» unos segundos (0.7.5) | Normal con `SYNC_MODE = "live"`: durante el envío la tarjeta responde 503 con `X-Clima-Sync: 1`; se conservan los valores y se vuelve a pedir a los 10 s |
| `ValueError: certificate is not correctly signed` en un envío o en tlstest | Si salió como `mem: …` (0.7.5) o con `gc_grew` > 0 / `idf_free_min` < 8 KB, es **falta de memoria** durante la verificación, no un certificado malo. Si no, revisar la hora (NTP) y `/certs/*.pem` |
| `invalid cert` / paso `ca` en un envío en vivo o en tlstest (0.7.8) | MicroPython 1.23 da «invalid cert» ante **cualquier** error al analizar la CA (también memoria). Mirar la línea `paso ca: fallo al cargar …`: `PEM INCOMPLETO` o `stat` ≠ tamaño = archivo dañado (volver a subir `/certs` con deploy.py); PEM completo = algo de mbedTLS al analizar (cuál certificado, cuánto desde el arranque, si era el primer contexto). Se reintenta una vez; si sale, el envío es OK y queda en `retries`. Reproducir: reiniciar y `deploy.py tlstest --path ca` |
| `OSError(12)` en un envío en vivo o en tlstest (0.7.6: con `fail.step`) | `wrap` o `handshake` = mbedTLS sin un bloque **contiguo** de ESP-IDF (~16,7 KB para el búfer de entrada): mirar `fail.big` / `big_pre` y `idf_pre_hs_big_min`, no solo el libre total. `socket` con `OSError(23)` = sin sockets de lwIP (10); `connect` = sin PCB TCP. `web_tw` alto = muchas conexiones web recién cerradas en TIME_WAIT (fragmentan el montón): desde 0.7.6 duran 10 s. Un fallo por memoria se reintenta una vez (`retries`); si se repite, con `--gate` se ve cuántos envíos irían por reinicio |
| `MBEDTLS_ERR_MD_ALLOC_FAILED` u otro `MBEDTLS_ERR_*_ALLOC_FAILED` | Falló una reserva de mbedTLS en el montón de **ESP-IDF**, normalmente porque el montón de Python creció y le quitó un bloque (ver [FIRMWARE.md](FIRMWARE.md)); mirar `gc_grew` y `gc_alloc_max` frente a `gc_cap` |
| `sync_err` con `WiFi sin conexión` | El WiFi no conectó en `SYNC_WIFI_TIMEOUT_S` (15 s) |
| Nunca corre cada hora | `SYNC_ENABLED = False` (por defecto), sin hora válida (no se guardan registros) o WiFi caído en el momento del registro de las :55 |

### Telegram: alertas y resúmenes (0.8.0)

| Síntoma | Causa y solución |
|---|---|
| No llega nada y `alerts.outbox` está vacío | `TG_ENABLED = False` (el valor de 0.8.0): nada se encola. Probar con `deploy.py tlstest --path tg --summary` |
| `tlstest --summary` no empieza: «necesita TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID» | Faltan en `secrets.py`, o siguen los de la plantilla. `tools/check_services.py --chat-id` da el chat. Después, `deploy.py` |
| `alerts.outbox` crece y `sync.live.tg.error` = `HTTP 400 …` | Telegram rechaza el mensaje: casi siempre un `TELEGRAM_CHAT_ID` malo, o el bot no tiene chat contigo (escríbele «hola»). `HTTP 401` = token malo. Lo que lleva más de 2 días se descarta solo |
| `tlstest --summary` dice «sin dato» en el resumen de prueba | El monitor no vio `[sync] Telegram …` en 120 s tras el reinicio en modo envío (`sr=tgtest`). Ver `/api/status` → `sync.last` (`reason` = `tgtest`, paso `telegram`) |
| Con `SYNC_MODE = "live"`, un envío horario fue por reinicio | Normal desde 0.8.1 si había mensajes de Telegram en la cola (log: «envío hourly por reinicio: Telegram en cola») |
| `tg.error` = `sin tiempo` (modo por reinicio) | Quedaban menos de `TG_MIN_LEFT_S` del tope de 60 s: sale en el envío siguiente |
| Se activó la alerta y no llegó el aviso | Mirar `alerts`: `told` = `false` con `on` = `true` significa silencio (22–06; va en el resumen de las 7:00) o cooldown (`last_alert` hace menos de 2 h). Si `told` = `true`, el aviso está en `outbox` esperando el envío urgente (uno cada 15 min) o el horario |
| Los umbrales no son los de `config.py` | `/config.json` los pisa: `POST /api/config` con los nuevos (ver [FIRMWARE.md](FIRMWARE.md#080-alertas-de-telegram-fase-5)) |
| Llega el resumen pero falta un canal | Solo salen los canales con datos en el tramo. Los que tienen MAC o PT100 y no tuvieron ningún registro aparecen en «⚠️ Sin datos» |

### Prueba de TLS en vivo (`deploy.py tlstest`, desde 0.6.0)

Decide si el envío puede hacerse **sin el reinicio horario** (commit C): con la
app completa corriendo hace 20 conexiones HTTPS (`HEAD /` a `SYNC_TEST_HOSTS`)
con `asyncio.open_connection(ssl=SSLContext)` y muestrea cada 20 ms el ESP-IDF
libre y el bloque mayor durante cada handshake.

```bash
python tools/deploy.py tlstest --load http://192.168.1.5
```

`--load` hace que el PC actúe como un dashboard exigente mientras dura la prueba
(`/api/latest` cada 2 s y el historial de 7 días completo cada 20 s): es el peor
caso real. Abrir además el dashboard en el navegador también suma. Sin
peticiones web durante la prueba el resultado lo advierte.

| Resultado | Lectura |
|---|---|
| `PASA ✓` (20/20 OK y ESP-IDF libre mín ≥ 16 KB) | el envío en vivo es viable: commit C |
| `errores {"ENOMEM": n}` | `OSError(12)`: falta memoria de ESP-IDF para el handshake → se queda el envío por reinicio |
| 20/20 OK pero mínimo < 16 KB | funciona con poco margen: no se cambia sin recortar memoria (commit B) |
| `timeout` / `OSError(113…)` | red o DNS, no memoria: repetir |
| la tarjeta se reinicia | `deploy.py lasterror`: `reset.app` = `…@tlstest:<i>` dice en qué intento; `/tlstest.json` guarda hasta dónde llegó |

Durante la prueba el envío horario queda en pausa. El resultado queda en
`/api/status` → `tlstest` y en `/tlstest.json` (sobrevive a reinicios).

## Servidor web colgado / WDT con ambos núcleos en IDLE (0.5.2)

Síntoma: la web deja de responder, ~13 min después el WDT reinicia
(`reset hw=wdt app=wdt`, backtrace con CPU0/CPU1 en IDLE). Ambos núcleos ociosos
significa que el hilo de MicroPython estaba bloqueado esperando a ESP-IDF/lwIP.
En MicroPython 1.22.1 (y 1.29) `drain()` no tiene timeout (un cliente que no confirma lo
deja esperando para siempre) y `close()` bloquea hasta que lwIP puede encolar el
FIN, cosa que no ocurre con ESP-IDF agotado (`idf_min_resp` 1760 B). No hay
`SO_LINGER` ni `SO_SNDBUF` en esta versión.

Medidas desde 0.5.5: piso de memoria antes de cada trozo (ver API.md, `http`),
`wait_for` en lecturas y en toda la respuesta, marca `risk=web:close` durante el
cierre (si el WDT lo corta se verá `wdt@web:close`) y watchdog lógico
(`web_hung`). Si `aborted` o `mem_busy` suben mucho, ESP-IDF base está por debajo
de ~7,2 KB: hay que recortar memoria, no bajar el piso.

## Saltos de temperatura (`suspect`, `jumps`)

Una lectura que difiere más de `JUMP_C` (3 °C) de la anterior aceptada se marca
sospechosa: no se guarda, el log dice `salto X → Y °C … sospechoso, no se guarda
(n/3)` con R y raw (PT100) y la tarjeta conserva el último valor. Un nivel nuevo
se confirma (`nuevo nivel … confirmado`) solo si (desde 0.6.0):

- se repite **3 lecturas seguidas** y las tres están a **±`JUMP_COHERENT_C`
  (0,5 °C)** de la primera: una sonda errática o a la deriva no se confirma;
- está **dentro del rango plausible** del canal (`PLAUSIBLE_C` o el editado en el
  dashboard); fuera, la lectura se rechaza y la cuenta vuelve a 0 (el log añade
  `fuera del rango plausible`);
- **no hubo fallos** entre medio (fault, fuera de rango, SPI): un fallo reinicia la
  cuenta.

**Al arrancar**, la referencia es el último registro guardado si tiene menos de
`JUMP_REF_MAX_S` (30 min); sin él (o tras 5 min sin lecturas aceptadas, o tras
3 fallos seguidos de una PT100) no hay referencia y se exigen 3 lecturas
coherentes y plausibles antes del primer dato (`health` = `confirming`, ~1 min en
las PT100). Desde 0.6.1, si nunca hubo un valor aceptado (almacenamiento vacío) esas
lecturas **no cuentan como saltos**: `jumps` queda en 0, sin `suspect`, y
`/api/latest` marca `"confirming": true` (antes una placa recién borrada mostraba
`jumps` 1–2 por sensor sin que hubiera salto real). Saltos frecuentes en una PT100 → revisar cableado/conector (R fuera de
lo esperado); en un BLE → sensor junto a una fuente de calor o corriente de aire.

**BLE con «T conf n/3» (antes «T -») en la línea de estado tras un reinicio.** El
sensor no tiene referencia y espera 3 lecturas coherentes; la humedad sí se
muestra porque no pasa por el detector de saltos. Mientras dura (1–2 min, más con
RSSI bajo), `/api/latest` da la T en `null` con `"confirming": true` y esas muestras
no entran al promedio de 5 min; el registro solo queda sin T si **toda** la
ventana estuvo así, y entonces tampoco va a Sheets ni al motor de alertas. Pasaba
tras los reinicios del modo envío cuando el último registro no traía la T del BLE
(arranque sin hora, BLE pausado por `tlstest`). Desde 0.8.3 cada reinicio
planeado deja en la RTC (clave `bt`) el último valor aceptado de cada BLE, y al
volver el sensor arranca «(precargado)». Tras un corte de energía la RTC se borra
y sigue habiendo esos 1–2 min: es normal.

## Caída sin USB: LED fijo, sin WiFi, el WDT no la recupera (hasta 0.5.5)

Causa: sin el adaptador USB-serial alimentado, RX0 (GPIO3) queda flotando y
entra basura por la UART del REPL. Un byte 0x03 era Ctrl-C:

1. con la app corriendo → `KeyboardInterrupt`, la app se detiene (LED congelado,
   web y WiFi muertos); el WDT reinicia a los 90 s;
2. en la ventana de 2 s de `main.py` → otro 0x03 mata `main.py` antes de arrancar
   la app: queda el REPL **sin app y sin WDT, para siempre**. El LED (GPIO15, con
   pull-up interno tras el reset) queda **fijo**. Al conectar el USB y abrir el
   puerto se reinicia y el estado se pierde.

Desde 0.5.6:

- `micropython.kbd_intr(-1)` en `boot.py` y en la primera línea de `main.py`:
  ningún byte de la UART detiene la app. La tarea `system/console.py` vacía stdin
  y cuenta lo recibido: `/api/status` → `console` = `{rx, ctrl_c}`. Con USB
  desconectado, `rx` > 0 confirma RX0 flotando (la pull-up de 10 kΩ a 3,3 V lo
  corrige). La primera vez por arranque se anota `uart_rx` en `/events.txt`.
- Modo seguro solo por **BOOT**, **/safemode** o la orden exacta de `deploy.py`
  (17 bytes, `#clima:safe:…#`; el ruido no la forma). Vuelve solo al modo normal a
  los **10 min** (`safe_timeout` en `/events.txt` y `reset.app`). El plazo vive en
  la RTC: un Ctrl-D o el soft reset de mpremote no lo alargan.
- `main.py` nunca termina en el REPL salvo en modo seguro: un error o un
  `KeyboardInterrupt` inesperado → `/lasterror.txt`, evento y `machine.reset()` a
  los 10 s (`reset.app` = `kbd`, `crash` o `main_err`).

`/events.txt` (`/api/status` → `boot_events`, o `deploy.py lasterror`), últimas
20 líneas: `safe` (entrada a modo seguro y motivo), `safe_timeout`, `kbd`,
`uart_rx` / `uart_rx_boot` (bytes recibidos sin pedirlos), `uart_safe` /
`uart_sync` (órdenes de deploy.py). `ts` es null si la tarjeta no tenía hora
(tras un encendido); `up` = segundos desde el arranque.

## LED de estado (GPIO15)

| LED | Estado |
|---|---|
| fijo ~1–3 s tras el reset | arranque: ROM/`boot.py` (pull-up de GPIO15) y ventana de 2 s de `main.py` (aquí se lee BOOT) |
| apagado ~5–20 s | la app arranca (WiFi, BLE, web) |
| lento 0,5 s / 0,5 s | app sin WiFi |
| doble destello cada ~2 s | app con WiFi, esperando hora NTP |
| destello corto cada 3 s | app OK |
| apagado ≤ 60 s | modo envío (sync), luego reinicio |
| triple destello cada 2 s | modo seguro (vuelve solo a la app a los 10 min) |
| **fijo o apagado sin cambiar > 1 min** | código detenido: cuelgue (el WDT lo corta en ≤ 90 s) o REPL sin app (no debería pasar desde 0.5.6) |

## `deploy.py`: la tarjeta se reinicia al abrir el puerto (hw=pwron)

pyserial abre el puerto con DTR y RTS activos y los suelta al cerrar; con el
circuito de auto-reset del adaptador eso pulsa EN → `POWERON_RESET` (y se pierde
la memoria RTC). mpremote en Windows los pone en False antes de abrir y no
reinicia. En 0.5.6 (c 7cd96c1) `send_order` abría con pyserial por defecto: al
cerrar reiniciaba la tarjeta y el Ctrl-C de mpremote (camino viejo, para
firmware ≤ 0.5.5) caía durante el arranque de la ROM → "could not enter raw
repl". Desde 0.5.6b `deploy.py` abre con DTR/RTS en False (`open_serial`), repite
la orden cada 0,25 s durante 20 s (llega aunque la tarjeta se reinicie y avisa
si ve un arranque), reintenta el camino viejo 3 veces, y `main.py` crea
`/safemode` al recibir la orden en la ventana de arranque.

## Ciclo de reinicios (solo con la fuente, sin USB)

Desde 0.5.7, `boot.py` anota **lo primero**, antes de WiFi y BLE, una línea
`boot` en `/events.txt` por arranque (últimas 30; `/api/status` →
`boot_events` y `reset`; también en el serial: `[boot] …`):

```
#12 pwron/BROWNOUT(15) gpio0=1 prev=wifi n=4 LOOP dg=1
```

= número de arranque (desde 0.6.0: cuenta desde el último despliegue o corte
real de energía; RTC `bc`), `machine.reset_cause()` / motivo estilo ESP-IDF
(registro de hardware), nivel de GPIO0, etapa que alcanzó el arranque ANTERIOR,
arranques no planeados en 2 min.

⚠ `machine.reset_cause()` de MicroPython 1.22 **y 1.29** da **`pwron` también para un
brownout** (caída de tensión). Por eso se lee el registro de hardware: `15` =
`BROWNOUT`. Un multímetro no ve las caídas de microsegundos que provoca la
calibración de la radio WiFi al encenderse (picos de ~400–500 mA): 3,34 V
estables en el multímetro no descartan un brownout.

| `idf` | `prev` | Lectura |
|---|---|---|
| `BROWNOUT` | `wifi` o `ble` | la fuente no aguanta el pico de la radio: condensador de 470–1000 µF + 100 nF entre 3,3 V y GND junto al módulo, cables cortos, regulador de ≥ 1 A |
| `PANIC` | cualquiera | cuelgue (Guru Meditation): ver serial y `/lasterror.txt` |
| `TASK_WDT` | cualquiera | el WDT de 90 s cortó un bloqueo |
| `POWERON` | `-` | encendido real o pin EN (la RTC se pierde) |

#### Firma del brownout: `pwron` con registro 12 (desde 0.6.2)

El detector de brownout de ESP-IDF tiene su propia interrupción: marca el
motivo `BROWNOUT` y reinicia **por software** (`esp_restart`). El registro de
hardware queda entonces en **12** (o 3/14), no en 15, y MicroPython 1.23 traduce
`ESP_RST_BROWNOUT` a `pwron`. Un `PANIC` real sale como `hard`, y un encendido
real como `pwron` con registro **1**. Por eso **`pwron` + 12 solo puede ser un
brownout**:

| Línea `boot` | Antes de 0.6.2 | Lectura correcta |
|---|---|---|
| `pwron/PANIC(12)` | se anotaba así | **brownout** (releer así los registros viejos) |
| `pwron/BROWNOUT(12)` | desde 0.6.2 | brownout por la interrupción de ESP-IDF |
| `pwron/BROWNOUT(15)` | igual | brownout detectado por el hardware |
| `hard/PANIC(12)` | igual | cuelgue real (Guru Meditation) |

Como un brownout conserva la RTC, desde 0.6.2 la línea guarda más contexto del
arranque anterior: `prev=wifi.act@9s` (paso y segundos desde su arranque) y
`risk=sync:tls:<host>` (paso riesgoso en curso), y `reset.app` pasa a ser p. ej.
`brownout@sync:tls:<host>`. El WiFi marca dos pasos: `wifi.act` (`WLAN.active(True)`:
calibración de RF, el pico de corriente mayor, antes de asociarse al router) y
`wifi.tx` (fijar la potencia de TX). Un ciclo con `prev=wifi.act` **no** depende
del router ni de la potencia de TX (se fija después): es la fuente.

Qué revisar: condensador de 470–1000 µF de baja ESR + 100 nF entre 3V3 y GND
junto al módulo, el regulador de 5 V (buck) y el de 3,3 V (≥ 1 A, temperatura),
cables y conectores de los 12 V, y si se puede, osciloscopio en 3V3 al encender el
WiFi (disparo por flanco de bajada ~3,0 V). Con el USB, un registrador serial
abierto muestra `Brownout detector was triggered`.

Más de 3 arranques no planeados en 2 min → `boot_loop` y **modo degradado**
(sobrevive a reinicios; se borra con `deploy.py run`/despliegue o un corte):

- **1**: sin BLE, WiFi con potencia de TX limitada (`WIFI_TXPOWER_DEGRADED`,
  8,5 dBm) y sin modo envío. La web queda disponible.
- **2** (más de 8 arranques): también sin WiFi; la tarjeta sigue arriba y
  guardando PT100. Si con 2 deja de reiniciarse, la radio WiFi es el disparador.

Durante el ciclo solo se escribe la línea `boot` (y pasados 10 arranques, una
de cada 10). Tras 2 min arriba el contador vuelve a 0.

### Modo degradado: «no se reinició más» ≠ «se arregló» (desde 0.6.0)

Que el ciclo se detenga con el modo degradado activo solo dice que **sin esa
radio** la tarjeta aguanta; el disparador sigue ahí. Para no confundirlo:

- Al **activarse o subir** el nivel se anota SIEMPRE (aunque el ciclo silencie lo
  demás) un evento `degraded` en `/events.txt`:
  `nivel 1 activado en el arranque #4 (4 arranques en 120 s): sin BLE, WiFi a potencia baja, sin modo envío`.
- Tras **2 min arriba en modo degradado** se anota `degraded_ok`:
  `2 min arriba EN modo degradado nivel 1 (…) desde el arranque #4; arranque actual #6`.
  Esa línea significa «estable SIN la radio», no «arreglado».
- `/api/status` → `reset`: `degraded` (nivel), `degraded_since_boot` (arranque en
  que se activó el nivel actual), `degraded_levels` (`{"1": 4, "2": 9}`),
  `degraded_ts` (epoch, `null` si aún no había hora), `degraded_new` (este
  arranque lo activó), `degraded_text` (resumen) y `boot_no` (arranque actual).
- Serial: `MODO DEGRADADO nivel 1 (…) desde el arranque #4; arranque actual #6`,
  con `— ACTIVADO AHORA` en el arranque que lo activó.

El modo degradado sigue hasta un despliegue (`deploy.py`/`run`, que borra la RTC)
o un corte real de energía. Para probar si se arregló: quitar la causa
sospechada, `deploy.py run` (vuelve a modo normal) y repetir la prueba con solo
la fuente.

### Nivel 2: reintento del WiFi (desde 0.6.2)

El nivel 2 ya no deja la placa sin WiFi para siempre. Tras `WIFI_RETRY_AFTER_S`
(10 min) arriba en nivel 2, `system/degraded.py` enciende el WiFi **una vez**, a
potencia baja (`WIFI_TXPOWER_DEGRADED`):

- `/events.txt`: `wifi_retry` (`intento N tras 600 s en nivel 2`).
- Si aguanta `WIFI_RETRY_OK_S` (2 min) con la radio encendida → **nivel 1**
  (WiFi sí, BLE no) y `wifi_retry_ok` (`nivel 2 → 1 …, conectado 192.168.x.y`).
- Si la placa se reinicia en el intento (etapa `wifi.retry.*`), el arranque
  siguiente anota `wifi_retry_fail` (`intento N: BROWNOUT en wifi.retry.act@605s`)
  y **sigue en nivel 2**; la espera se duplica en cada fallo (10, 20, 40 min…
  hasta `WIFI_RETRY_MAX_S`, 2 h). El contador (`reset.wifi_retries` en
  `/api/status`, RTC `wr`) se borra con un despliegue o al pasar a nivel 1.


### Hipótesis: el CP2102 sin alimentación pulsa EN

Con el USB desconectado el CP2102 queda sin alimentar, pero se alimenta a medias
por TX0 del ESP32 (diodos de protección de su RX). Sus salidas DTR/RTS quedan
flotando y los transistores del auto-reset pueden dar pulsos cortos en EN o en
GPIO0. `bootinfo` separa las causas:

| Línea `boot` | Lectura |
|---|---|
| `POWERON(1)` con `prev=` presente y `#N` subiendo | pulso en EN (la RTC sobrevivió: no fue un corte real) → apoya la hipótesis |
| `BROWNOUT(15)` o `pwron/BROWNOUT(12)` (antes `pwron/PANIC(12)`) | caída de tensión (fuente/condensadores), no el CP2102 |
| `gpio0=0` | GPIO0 en bajo al arrancar: el transistor de DTR |
| `strap=0x..` (0.7.9) | Pines de arranque leídos por el chip en el reset (como el `boot:0x..` del ROM). Bits 5→0: GPIO12, GPIO0, GPIO2, GPIO4, GPIO15, GPIO5. En esta placa lo esperado es `0x1b` (GPIO2 y GPIO5 en alto por los CS del MAX31865); `0x19` = el LED dejó GPIO15 en bajo; con GPIO0 en 0 el chip no habría arrancado la app. Un valor que cambia entre arranques = un pin de arranque a medio nivel |
| `POWERON(1)` con `prev=-` y `#1` | corte real de energía (la RTC se perdió) |

Prueba de confirmación: desoldar o puentear la resistencia de base de los
transistores del auto-reset (o quitar el puente a EN) y repetir con solo la
fuente.

Modo seguro con el botón: BOOT presionado **≥ 1 s seguido** al terminar la
ventana de 2 s (un nivel bajo momentáneo ya no basta).
