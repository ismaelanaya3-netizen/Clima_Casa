# Firmware propio (0.7.0): MicroPython 1.23.0 con el código congelado

El firmware genérico carga cada `.mpy` en el montón de Python: el código, sus
qstr y constantes ocupan ~80 KB y el montón crece de 56 a 112 KB al arrancar,
memoria que ESP-IDF (WiFi, BLE, TLS) ya no recupera. El firmware propio lleva
`device/lib`, `app.py` y `appboot.py` **congelados** (bytecode en la flash): en el
montón solo quedan los objetos de cada módulo.

Medido en MicroPython 1.23 (unix 32 bits, la app completa, mismo arnés):

| | genérico + .mpy | congelado |
|---|---|---|
| Módulos residentes | 81,2 KB | 26,1 KB |
| Tras la etapa web | 104,3 KB | 39,1 KB |
| Reposo | 96,9 KB | 38,0 KB |
| Pico de `/api/status` | ~104,5 KB | 43,9 KB |

En la tarjeta se espera: `gc_alloc` en reposo ~38–42 KB, el montón **sin crecer**
(`growths` = 0, `gc_heap_est` ~56 KB) y ~55 KB más libres en ESP-IDF
(`idf_free` ~60 KB en reposo; `idf_largest` 30–50 KB, por confirmar).

## Qué va dónde

| Congelado en el firmware | En el VFS (se sube con `deploy.py`) |
|---|---|
| `lib/` entero (salvo `rtd/legacy`), `app.py`, `appboot.py`, `clima_build` (versión y commit) | `boot.py`, `main.py` (2 líneas: llama a `system/start.py`), `config.py` (se cambia sin reflashear), `secrets.py` (**nunca** en el firmware), `www/`, `certs/`, datos (`/data`, `/config.json`, `/events.txt`) |

Placa: `firmware/boards/CLIMA_CASA/` (ESP32 genérico + BLE, flash de 16 MB,
montón inicial de 56 KB que crece solo si hace falta, como la 1.23 genérica).
Tabla de particiones `partitions-clima-16MiB.csv`:

| Partición | Dirección | Tamaño |
|---|---|---|
| nvs | 0x9000 | 24 KB |
| phy_init | 0xF000 | 4 KB |
| factory (app) | 0x10000 | 1984 KB (la imagen usa ~1,77 MB: 87 %) |
| vfs | 0x200000 | ~14 MB |
| coredump | 0xFF0000 | 64 KB (volcado tras un PANIC) |

## 1. Docker Desktop en Windows (una vez)

1. Requisitos: Windows 10 22H2 u 11 de 64 bits, virtualización activada en la BIOS
   (Administrador de tareas → Rendimiento → CPU → «Virtualización: habilitado»),
   ~10 GB libres.
2. PowerShell **como administrador**:
   ```powershell
   wsl --install
   ```
   (si ya está: `wsl --update`). Reiniciar.
3. Descargar Docker Desktop desde https://docs.docker.com/desktop/setup/install/windows-install/
   e instalar con **«Use WSL 2 instead of Hyper-V»** marcado. Reiniciar si lo pide.
4. Abrir Docker Desktop, aceptar los términos (sin cuenta: «Skip»), esperar
   **«Engine running»** abajo a la izquierda.
5. Probar en una terminal nueva:
   ```powershell
   docker run --rm hello-world
   ```
6. Opcional: Settings → Resources → límite de disco/memoria (el build usa ~4 GB de RAM).

## 2. Compilar

Desde la raíz del repo (Docker Desktop abierto):

```powershell
python tools/firmware.py build
```

- La 1.ª vez descarga la imagen `espressif/idf:v5.0.4` (~2 GB) y clona MicroPython
  1.23.0 con sus submódulos en el volumen de Docker `clima-mp` (~10–20 min). Las
  siguientes, ~3–5 min.
- Necesita internet: GitHub y el registro de componentes de Espressif
  (`components.espressif.com`, para el componente `mdns`).
- Resultado en `firmware/out/` (fuera de git): `clima-casa-firmware.bin` (va en
  0x1000), `clima-casa-app.bin`, `clima-casa.elf` (para leer un volcado),
  `SHA256SUMS` y `clima_build.py`.
- Al final revisa la imagen: tamaño de la app contra la partición factory, tabla
  y SHA-256. A mano: `python tools/firmware.py check`.
- El firmware lleva el commit actual (`clima_build.COMMIT`); con cambios sin commit
  en `device/` o `firmware/`, `DIRTY = True`.

Problemas:

| Síntoma | Causa / arreglo |
|---|---|
| `Docker no responde` | abrir Docker Desktop y esperar «Engine running» |
| `bash\r: No such file` | `build.sh` con fin de línea CRLF: `git config core.autocrlf input` y volver a sacar el archivo (`.gitattributes` ya lo fija en LF) |
| falla en `idf_component.yml` / `mdns` | sin acceso a `components.espressif.com` (proxy, firewall) |
| quedó a medias la 1.ª vez | `docker volume rm clima-mp` y repetir |

## 3. Primer flasheo (borra toda la flash)

La tabla de particiones cambia (VFS de 2 → 14 MB): **la 1.ª vez hay que borrar
la flash**, y con ella `/data`, `/config.json`, `/events.txt` y `secrets.py`.

1. Respaldo (modo seguro, copia a `backup/<fecha>/`, fuera de git):
   ```powershell
   python tools/deploy.py backup
   ```
2. Flashear (revisa la imagen y escribe a **115200**):
   ```powershell
   python tools/deploy.py firmware --erase
   ```
   Pide el **jumper GPIO2 → GND** (GPIO2 es el CS de RTD1 y sin el jumper el
   ESP32 no entra al modo descarga). Se puede quitar cuando esptool dice
   «Stub flasher running».
3. Quitar el jumper. Subir lo del VFS (incluye `secrets.py` si está en `device/`):
   ```powershell
   python tools/deploy.py
   ```
   `deploy.py` detecta el firmware propio (`clima_build`), **no** sube `lib/` ni
   `app`/`appboot`, y borra cualquier copia vieja de ellos del VFS.
4. Si hacía falta, recuperar la configuración guardada: abrir el dashboard y
   reaplicarla, o copiar el respaldo:
   ```powershell
   mpremote connect COM7 fs cp backup/<fecha>/config.json :config.json
   ```
   (en modo seguro: `python tools/deploy.py safe` antes, `run` después). El
   historial de `/data` se puede volver a subir igual (`fs cp -r`).

**Actualizaciones** (la tabla ya es la de 16 MB): sin `--erase`; el VFS se conserva.

```powershell
python tools/firmware.py build
python tools/deploy.py firmware
python tools/deploy.py
```

## 4. Verificación tras el primer flasheo

Con la app corriendo ≥ 5 min (la marca de 3 min ya tomada), `http://<ip>/api/status`:

| Campo | Esperado | Si no |
|---|---|---|
| `firmware.frozen` / `firmware.commit` | `true` / el commit compilado | no es el firmware propio |
| `firmware.override` | `false` | hay un hotfix activo (`/lib` tapa lo congelado) |
| `mem.marks[]` (3 min) → `gc_alloc` | ~38–42 KB (antes 95 968) | `deploy.py memprofile`: ¿quedó un `.mpy` en el VFS tapando lo congelado? |
| `mem.growths` | **0** | el montón creció: anotar `mem.stages` (en qué etapa) |
| `mem.stages[]` → `gc_heap_est` | ~56 KB en todas (antes 112 000 desde «arranque») | ídem |
| `mem.idf_free` en reposo | ~60 KB (antes 8 276) | pasar `mem` completo |
| `mem.idf_largest` | 30–50 KB (antes 7 424) | ídem |
| `reset.prev_stage`, `reset.idf` | sin `BROWNOUT` | ver TROUBLESHOOTING → Firma del brownout |

Luego, la prueba de TLS en vivo (sin reiniciar; WiFi + BLE + web activos):

```powershell
python tools/deploy.py tlstest
python tools/deploy.py tlstest --load http://<ip>
```

Desde 0.7.1 cada intento corre como el envío en vivo (`sync/quiet.py`): la web
responde 503 con `Retry-After: 5` (`http_held`), el escaneo BLE se pausa y se
recolecta antes del handshake. Con `--load` el dashboard recibe esos 503 y
reintenta.

**Decisión del commit C (TLS en vivo, sin el reinicio a modo envío):** si las dos
pasan (`pass: true`) se hace el commit C. Criterio (`criterion` en el resultado):

| Dato | Piso |
|---|---|
| intentos OK | 20/20, sin `ENOMEM` |
| `idf_free_min` (ESP-IDF libre en el peor momento) | ≥ 16 384 B |
| `idf_largest_min` (bloque mayor) | ≥ 6 144 B |
| `gc_free_min` (libre REAL del montón: `gc.mem_free()` menos el bloque de ESP-IDF) | ≥ 8 192 B |
| `growths` (el montón creció durante la prueba) | 0 |

Ojo al comparar con 0.7.0: allí `gc_min` incluía el bloque de ESP-IDF que la 1.23
suma a `gc.mem_free()` (unos KB de más). Si alguna prueba no pasa, se queda el
modo envío por reinicio y se anotan `errors`, `idf_free_min`, `idf_largest_min`,
`gc_free_min` y `growths`. El commit C deja además el reinicio como respaldo: si
el envío en vivo falla dos veces seguidas, esa hora se envía por reinicio.

### 0.8.0: alertas de Telegram (fase 5)

Módulos nuevos, congelados con `package("alerts")`:

- `alerts/engine.py`: residente, ~1 KB. Recibe la muestra de la cuna cada 30 s y
  guarda su estado en la RTC (clave `al`).
- `alerts/summary.py`: bajo demanda. Arma el resumen leyendo el almacenamiento
  registro a registro.
- `alerts/outbox.py`: bajo demanda. La cola en flash, `/tg_out/`.
- `sync/tg.py`: bajo demanda. `sendMessage` con el texto leído del archivo en
  trozos de 128 B por el búfer fijo de 384 B, sin cargar el mensaje entero.

En un envío con cola, el contexto TLS se crea una sola vez con gts + godaddy, y
Telegram va después de Apps Script. Cada mensaje es un salto, con su handshake y
el gate de siempre.

Después de flashear:

```powershell
python tools/firmware.py build
python tools/deploy.py firmware
python tools/deploy.py
python tools/deploy.py tlstest --path tg --summary
```

El último paso manda el resumen de prueba aunque `TG_ENABLED = False`. Si llegó
bien, pon `TG_ENABLED = True` y vuelve a correr `deploy.py`.

**0.8.1.** En la placa, la 0.8.0 mandó el resumen de prueba en vivo con ESP-IDF en
1 384 B (bloque 544 B): el montón de Python creció en pleno envío. Además, el
margen vivo de los 20 envíos bajó a 4,3–4,7 KB (~6 KB con la 0.7.8). Las causas,
medidas con el port unix 1.23 y los mismos módulos congelados (64 bits; en el
ESP32 es más o menos la mitad):

| Qué | 64 bits | ESP32 (aprox.) | Dónde pesaba |
|---|---|---|---|
| `alerts.engine` + paquete `alerts` + el estado del motor | 1 568 B | ~0,8 KB | residente, siempre |
| `alerts.outbox` (y `sync.tg`, de tamaño parecido) | 896 B | ~0,45 KB cada uno | en cada envío en vivo, aunque la cola estuviera vacía |

Qué cambia:

- Telegram sale **solo por reinicio**. Con mensajes en la cola, o si es urgente, el
  envío va por reinicio (Apps Script + Telegram en la misma sesión). El envío en
  vivo queda para Apps Script y no importa nada de Telegram.
- `alerts.engine` ya no es residente. Su estado vive en la RTC: `app.py` lo carga
  solo si la cuna está ≥ `alert_t_on` o hay una cuenta o alerta en curso, y lo
  descarga después. `/api/status` también lo descarga.
- `timeutil.weekday` pasó a `alerts/summary.py`.
- `tlstest --summary` hace los envíos en vivo solo con `getMe` y, al terminar,
  reinicia en modo envío (`sr=tgtest`) para mandar el resumen.

En reposo, lo único residente nuevo frente a la 0.7.9 son las funciones de
`app.py` y `trigger.tg_queued` y 6 constantes de `config.py`: unos cientos de bytes.

Medido en la placa (`tlstest --path tg`, sin carga ni `--summary`): 20/20, margen
vivo de 6 288–7 280 B (la 0.8.0 daba 4,3–4,7 KB), 0 crecimientos y un envío 1
limpio. La caída del envío 1 en las corridas con `--summary` venía de **armar el
resumen en el modo normal**.

**0.8.2: nada de Telegram se arma en el modo normal.**

- A las 07:00 y 21:00 `app.py` solo deja la marca `/tg_out/<ts>_r`, con la batería
  y el último dato de cada sensor (`app.sens`), y pide el envío.
- Una alerta deja `/tg_out/<ts>_a` o `_b`, con sus números (`trigger.tg_put`: solo
  `os` y `json`, que es de C).
- El modo envío por reinicio, antes de conectarse, arma los textos
  (`alerts/render.py` con `core.settings`, `alerts.summary` y la flash), los
  descarga y recolecta. Después manda Apps Script y Telegram en la misma sesión.
- `tlstest --summary` también solo marca; el armado y el envío ocurren en `sr=tgtest`.

**Umbrales:** `/config.json` pisa los valores de `config.py`. Si `/api/channels` →
`thresholds` muestra todavía `alert_t_on` 27, `alert_t_off` 26,5, `alert_min_s`
600 y `alert_cooldown_s` 1800, fíjalos:

En el `cmd` de Windows (`curl.exe` viene con Windows 10/11; en PowerShell usa `curl.exe`, no `curl`):

```bat
curl -X POST http://192.168.1.6/api/config -H "Authorization: Bearer TU_API_TOKEN" -H "Content-Type: application/json" -d "{\"thresholds\": {\"alert_t_on\": 30.0, \"alert_t_off\": 29.0, \"alert_min_s\": 900, \"alert_cooldown_s\": 7200}}"
```

En bash:

```bash
curl -X POST http://<ip>/api/config -H "Authorization: Bearer <API_TOKEN>" -d '{"thresholds": {"alert_t_on": 30.0, "alert_t_off": 29.0, "alert_min_s": 900, "alert_cooldown_s": 7200}}'
```

### Medición de Python en 0.7.3 y envío en vivo (commit C)

Con 0.7.2 `tlstest` pasó 20/20 sin pánico (ESP-IDF mínimo 15 780 B sin carga y
18 576 B con carga), pero la métrica de Python (`gc_free_min` ≈ 3,2–3,4 KB) estaba
inflada: contaba basura —entre otras, las listas del propio muestreo cada 20 ms— y
restaba un bloque de ESP-IDF leído en otro momento que el de `gc.mem_free()`. La
basura no hace crecer el montón (la 1.23 crece solo si una asignación falla TRAS
recolectar). Desde 0.7.3 (`sync/memwatch.py`):

| Campo | Qué es |
|---|---|
| `gc_cap` | capacidad del montón (vivo + libre real) en reposo, con el bloque de ESP-IDF leído antes y después de `mem_free()` |
| `gc_alloc_max` | máximo asignado SIN recolectar (incluye basura) |
| `gc_live_max` | máximo VIVO: `gc.collect()` cada ~100 ms y en cada cambio de fase |
| `gc_headroom_min` | `gc_cap − gc_live_max`: **lo que decide** (≥ 8 192 B) |
| `gc_free_min` | la métrica vieja, solo para comparar |
| `phase_gc_max` / `phase_idf_max` | consumo por fase (Python vivo / ESP-IDF): contexto+CA, conexión+handshake, respuesta |

Criterio de `tlstest` 0.7.3: 20/20, ESP-IDF ≥ 16 384 B, bloque ≥ 6 144 B, margen
vivo ≥ 8 192 B y `growths` = 0.

**Envío en vivo (desactivado por defecto).** `config.SYNC_MODE = "reboot"` deja
todo como en 0.7.2. Con `"live"` (solo `config.py`: se sube con `deploy.py`, sin
reflashear) el envío horario corre sin reiniciar (`sync/live.py` + `sync/post.py`):
POST a Apps Script por partes (el lote se recorre dos veces desde la flash: una
para el `Content-Length`, otra para mandarlo por un búfer fijo), respuesta con
`readinto` en un búfer fijo de `SYNC_LIVE_RESP_B`, un solo `SSLContext` para
`script.google.com` y su redirección a `script.googleusercontent.com`, `quiet`
durante el envío (desde 0.7.5, todo el envío). Tras
`SYNC_LIVE_FAILS_MAX` (2) fallos seguidos se reinicia en modo envío
(`sr=live_fallback`); el contador vive en RAM, así que el envío siguiente vuelve a
intentar en vivo. Con `SYNC_DRY_RUN = True` el envío en vivo manda
`{"token":…, "test": true}` (Code.gs lo valida sin escribir); sin
`APPS_SCRIPT_URL` en `secrets.py`, HEAD a los hosts de prueba. Resultado en
`/api/status` → `sync.live` y `/sync_live.json`.

### tlstest de 0.7.7 y cambios de 0.7.8

`apps` con gate y carga: 19/20 OK, 0 gate, 0 reintentos, margen vivo 5 088–6 224 B,
web 0 cortadas. El único fallo fue el intento 1: `ValueError('invalid cert')` en
74 ms, antes de conectar, con ESP-IDF holgado (`idf_min` 55 896 B, bloque 53 248 B)
y siendo el **primer contexto TLS desde el arranque** (arranque 17:04, prueba 17:05).
MicroPython 1.23 convierte cualquier error de `mbedtls_x509_crt_parse` en
«invalid cert», así que no dice qué pasó. Analizar `gts.pem` es más que leer:
trae GTS R1 (RSA-4096) y GTS R4 (EC P-384), y para R4 mbedTLS ya corre
`mbedtls_ecp_check_pubkey` (multiplicaciones con el acelerador MPI del ESP32,
`MBEDTLS_MPI_MUL_MPI_ALT`). Sin handshakes previos, es el primer uso del MPI tras
el arranque.

| Cambio 0.7.8 | Dónde |
|---|---|
| quiet (web 503, BLE en pausa) empieza ANTES de crear el contexto: la CA se analiza sin tráfico web | `sync/post.py` |
| cada certificado se carga aparte (seek + read, sin subir el pico de Python): el fallo dice cuál (gts n.º 1 = R1 RSA, n.º 2 = R4 EC) | `sync/tlsctx.py` |
| fallo al cargar → `CAError` con archivo, certificado, tamaño leído y de `stat`, BEGIN/END, s desde el arranque, n.º de contexto y de handshakes desde el arranque, ESP-IDF libre/bloque y gc libre; el contexto a medias se suelta y se recoge en el acto | `sync/tlsctx.py`, `system/health.py` (`tls_ctx`, `tls_hs`) |
| un reintento del paso `ca` (gc.collect + `SYNC_LIVE_RETRY_MS`); si sale queda en `retries` y el diagnóstico en `ca_fail` (log del envío en vivo y de tlstest) | `sync/post.py`, `sync/conn.py`, `sync/live.py`, `sync/tlstest.py` |
| `tlstest --path ca`: solo crea el contexto con todas las CA, sin red ni hora (para reproducir justo tras el arranque) | `sync/post.py`, `system/console.py`, `tools/deploy.py`, `tools/devtests.py` |

### tlstest de 0.7.6 y cambios de 0.7.7

Con carga: `head` sin gate 20/20 (0 ENOMEM, 0 reintentos, margen vivo mín
5 520 B); `head` con gate 17 en vivo + 3 gate (2 por crecimiento del montón antes
de api.telegram.org, 1 por bloque 16 384 < 18 432 B antes de googleusercontent),
0 fallos; `tg` 20/20, margen mín 5 952 B. El ENOMEM de 0.7.5 desapareció con el
TIME_WAIT corto. Quedaron 5–6 errores en el generador de carga.

| Cambio 0.7.7 | Dónde |
|---|---|
| plazo de lectura de la petición durante el envío de 1 s a 3 s (`WEB_SYNC_READ_S`): el handshake bloquea el bucle ~1 s y con 1 s vencía → cierre sin respuesta; ahora se cuenta (`web.hold_lost`) y tlstest muestra `http_dropped` / `http_lost` | `web/server.py`, `config.py` |
| dashboard: una conexión cortada se reintenta cada 3 s hasta 6 veces (~20 s) con «· reconectando…»; solo después «Sin conexión» (las tarjetas nunca se vacían) | `www/index.html` |
| UN contexto con varias CA: `load_verify_locations` agrega a la cadena (comprobado en MicroPython 1.23); `all` usa gts + godaddy y `head` todas las de `SYNC_TEST_HOSTS`: no se crea otro contexto a mitad del envío (ahí crecía el montón) | `sync/tlsctx.py`, `sync/post.py` |
| tlstest valida la configuración antes de empezar (URL y token de Apps Script, token de Telegram, hora, WiFi) y se corta si el mismo error de configuración se repite 2 veces | `sync/tlstest.py` |
| criterio final con gate: OK + gate = N, 0 fallos reales, margen vivo ≥ 5 120 B; `gc_grew` (memwatch) es el dato de crecimientos (`health.growths` no ve los transitorios) | `sync/tlstest.py`, `tools/devtests.py` |

Por qué no se reutiliza el contexto entre envíos: los ~2,2 KB de la fase de
contexto son el propio objeto `SSLContext` (configuración de mbedTLS, entropía y
DRBG dentro del objeto Python). Guardarlo entre envíos ocuparía eso y la CA
analizada en ESP-IDF todo el tiempo, sin bajar el pico del envío.

### tlstest de 0.7.5 y cambios de 0.7.6

Sin carga: 20/20, margen vivo mínimo 7 328 B, 0 crecimientos, `idf_pre_hs_min`
51 760 B. Con carga: 18/20 y 19/20 (margen vivo mínimo 6 752 B, `idf_min` 20 280 B,
**bloque mínimo 14 848 B**, 52 respuestas 503). Los 3 fallos fueron iguales:
`OSError(12)` al abrir la **3.ª** conexión (`saltos=[302, 302]`) con ~51 KB libres
antes del handshake. Sin `APPS_SCRIPT_URL`, el camino era HEAD a los 3 hosts de
prueba: gts, gts y godaddy (api.telegram.org), que crea otro contexto.

**De dónde sale el ENOMEM (leído en el código de MicroPython 1.23 / ESP-IDF 5.0.4):**

- `extmod/modtls_mbedtls.c` convierte `MBEDTLS_ERR_SSL_ALLOC_FAILED` en
  `OSError(MP_ENOMEM)` = `OSError(12)`. Sale de `wrap_socket` →
  `mbedtls_ssl_setup`, que reserva el búfer de entrada (~16,7 KB **contiguos**) y
  el de salida (~4,4 KB) en el montón de ESP-IDF.
- Sin sockets de lwIP el error sería `ENFILE` (23), y `modsocket.c` antes
  recolecta y reintenta. Sin PCB TCP fallaría `connect`.
- Lo más probable es **fragmentación**: el total alcanzaba (~51 KB), pero no
  había un bloque de 16,7 KB (bloque mínimo medido: 14 848 B). lwIP reserva cada
  PCB con malloc (`MEMP_MEM_MALLOC=1`), y cada conexión que cierra la tarjeta
  (todas las de la web, incluidos los 503) queda en TIME_WAIT 2 × `TCP_MSL` =
  **120 s** con el valor por defecto, repartida por el montón.
- tlstest corría sin gate: con él, `SYNC_LIVE_PRE_HS_BIG_MIN` (18 432 B) no habría
  dejado intentar ese salto y esa ventana habría ido por reinicio.

Límites de lwIP en el sdkconfig del build: `LWIP_MAX_SOCKETS=10`,
`LWIP_MAX_ACTIVE_TCP=16`, `LWIP_MAX_LISTENING_TCP=16`, `LWIP_TCP_MSL=60000`
(ahora 5000), `FIN_WAIT_TIMEOUT=20000`, `SO_LINGER` desactivado, `SND_BUF`/`WND`
5 744.

| Cambio 0.7.6 | Dónde |
|---|---|
| conexión por pasos (`dns → socket → connect → wrap → handshake → send → response`) en lugar de `asyncio.open_connection`; si `wrap_socket` falla se cierra el socket crudo | `sync/conn.py` (`_open`, `hop`) |
| foto del fallo: host, paso, salto, ESP-IDF libre y bloque en ese momento y antes del handshake, sockets web abiertos y PCB web estimados en TIME_WAIT; va al log y a `sync.live.fail` | `sync/conn.py` (`Conn.failed`), `sync/live.py` |
| reintento único de un salto que falla por memoria (ENOMEM, ENOBUFS o `MBEDTLS_ERR_*_ALLOC_FAILED`) en socket/connect/wrap/handshake: `gc.collect()`, `SYNC_LIVE_RETRY_MS` (500 ms), gate otra vez; si sale no es un fallo (`retries`) | `sync/conn.py` |
| TIME_WAIT de 120 s a 10 s: `CONFIG_LWIP_TCP_MSL=5000` (**requiere reflashear**) | `firmware/boards/CLIMA_CASA/sdkconfig.board` |
| durante el envío: como mucho `WEB_SYNC_MAX_OPEN` (2) sockets web (el resto se cierra sin respuesta: `web.dropped`) y la petición se lee con plazo de `WEB_SYNC_READ_S` (1 s) antes del 503; `web.tw` estima los PCB en TIME_WAIT | `web/server.py`, `config.py` |
| tlstest por camino: `--path apps` (Apps Script, 2 saltos), `tg` (Telegram, 1 salto, `getMe` si hay token: no manda mensajes), `all` (los dos: 3 saltos con cambio de CA, como un envío con alerta), `head`; `--gate` cuenta cuántos envíos habrían ido al modo por reinicio | `sync/tlstest.py`, `sync/post.py`, `system/console.py`, `tools/deploy.py` |

`HTTP_MAX_OPEN` ya era 2 antes de 0.7.6: el límite de 2 sockets durante el envío
no cambia nada por defecto; `WEB_SYNC_MAX_OPEN = 1` lo bajaría solo durante el
envío. El 503 sigue leyendo la petición (con el plazo corto): cerrar con datos sin
leer hace que lwIP mande RST, y el navegador puede descartar el 503 y mostrar un
error de red en lugar de «sincronizando…».

### tlstest de 0.7.4 y cambios de 0.7.5

Con carga: 18/20. En el envío 11 el montón creció 54 → 75 KB y el handshake
siguiente quedó con 5 024 B de ESP-IDF (bloque 1 664 B): mbedTLS respondió
«certificate is not correctly signed», que en realidad era falta de memoria. En el
envío 19 hubo `OSError(12)` con 28 152 B libres antes del handshake. Margen vivo
mínimo 4 000 B; sin carga 20/20 con 4 960 B. Por fase (Python vivo máx): contexto
320, handshake 1 712, respuesta 5 344 B. `gc_grew` contó 35 con 1 crecimiento
real (falsos positivos del montón estimado).

| Cambio 0.7.5 | Dónde |
|---|---|
| `quiet` (web 503, BLE en pausa) durante TODO el envío: de la primera conexión al final de la última respuesta | `sync/post.py` (`Conn.hold`/`release`) |
| respuesta en búferes fijos sin cadenas: `readinto` sobre 384 B, estado y Location por una máquina de estados (Location a 512 B, cuerpo a 256 B); con un 3xx deja de leer al terminar las cabeceras | `sync/httpresp.py` |
| 503 de sincronización identificable: `Retry-After: 10`, `X-Clima-Sync: 1`, `{"sync":true}`; el dashboard conserva los valores y muestra «sincronizando…» | `web/server.py`, `www/index.html` |
| fallo TLS con montón crecido o ESP-IDF < `SYNC_MEM_FAIL_IDF` (8 KB) → `mem: …` (`MEM` en tlstest) | `sync/post.py`, `sync/tlstest.py` |
| `gc_grew` sin falsos positivos: asignado > capacidad, o montón estimado +16 KB en 2 muestras seguidas, o `health.growths` | `sync/memwatch.py` |
| gate: `SYNC_LIVE_PRE_HS_MIN` = 36 864 B y `SYNC_LIVE_PRE_HS_BIG_MIN` = 18 432 B; si no deja, esa ventana sale por el modo por reinicio (`sr=live_gate`) sin contar como fallo; log «gate: memoria insuficiente → reinicio» | `config.py`, `sync/live.py` |
| criterio final de `tlstest`: N/N, margen vivo ≥ 6 144 B y 0 crecimientos reales (`idf_ok` aparte) | `sync/tlstest.py` |

**Decisión:** si `tlstest --load` pasa ese criterio, se prueba `"live"` unas
horas; si no, `"reboot"` queda como modo definitivo y el código en vivo sigue en
el firmware, desactivado, para una placa futura con PSRAM.

### El fallo del envío en vivo de 0.7.3 y lo que cambia en 0.7.4

Con 0.7.3 y `SYNC_MODE = "live"`, `deploy.py sync` dio
`OSError(-20864, 'MBEDTLS_ERR_MD_ALLOC_FAILED')` en 449 ms, con `gc_alloc_max`
56 432 B > `gc_cap` 56 000 B, `phase_idf` de la fase de contexto 27 480 B y
`idf_min` 24 852 B.

- **El error viene del montón de ESP-IDF.** En ESP-IDF 5.0.4 mbedTLS reserva con
  `esp_mbedtls_mem_calloc` → `heap_caps_calloc(INTERNAL|8BIT)`. En el montón de
  Python solo viven los objetos `SSLContext` y `SSLSocket` (`mp_obj_malloc`), y
  esa asignación SÍ hace crecer el montón si falla.
- **La causa fue Python.** En la fase de contexto el montón no alcanzó y creció:
  `gc_try_add_heap` toma min(bloque mayor de ESP-IDF, montón actual) = ~27 KB.
  En el handshake, `mbedtls_ssl_setup` reserva el búfer de entrada (~16,7 KB), el
  de salida (~4,4 KB) y las estructuras; `mbedtls_md_setup` (SHA-256/384) ya no
  cupo. mbedTLS deshace todo en el acto: el muestreo cada 20 ms no ve el pico, por
  eso `idf_min` quedó alto. `growths` = 0 porque la 1.23 devuelve la zona nueva en
  cuanto queda vacía, antes de que `health.watch()` mire.
- **Por qué 4,6 KB en la fase de contexto (tlstest 2,2 KB):** el envío leía
  `gts.pem` (2 676 B) dentro de la fase y lo dejaba en caché; tlstest lo leía
  antes de medir.
- Los dos fallos seguidos no fueron simultáneos (`live_busy` lo impide):
  `deploy.py` repetía la orden cada 0,25 s durante 20 s y cada copia escribía un
  evento (que carga `/events.txt` entero en RAM).

0.7.4:

| Cambio | Dónde |
|---|---|
| un solo `SSLContext` por envío, `gc.collect()` antes de crearlo, PEM leído, analizado y soltado | `sync/tlsctx.py` |
| búfer de respuesta reservado tras el primer handshake; modo `head` agrupado por CA; cuerpo JSON en `sync/payload.py` (solo con datos) | `sync/post.py` |
| `gc_grew` (asignado > capacidad, o montón estimado +8 KB) e `idf_pre_hs` (ESP-IDF libre justo antes de cada handshake) | `sync/memwatch.py` |
| gate: si `idf_pre_hs` < `SYNC_LIVE_PRE_HS_MIN` (24 576 B) o `gc_grew` > 0, el envío en vivo se aborta **sin intentar** el handshake (`sync.live.aborted`) y pasa directo al respaldo por reinicio | `sync/post.py`, `sync/live.py` |
| `tlstest` llama a `live._send` (mismo camino; sin datos y sin gate) y su criterio añade `idf_pre_hs_min` ≥ `SYNC_LIVE_PRE_HS_MIN` y `gc_grew` = 0 | `sync/tlstest.py` |
| la tarjeta confirma `[console] orden sync aceptada` y `deploy.py` deja de repetir; repeticiones (envío en curso o < 30 s) solo suman `console.dup` | `system/console.py`, `tools/deploy.py` |

⚠ Un handshake consume ~40–45 KB de ESP-IDF (0.7.0–0.7.2), así que con 24 KB
antes del handshake fallaría igual: el umbral de 24 KB solo descarta los casos
claramente perdidos. Ajústalo con los datos de `tlstest` (`idf_pre_hs_min` y
`phase_idf_max[1]`).

### mbedTLS del firmware propio (0.7.1 → 0.7.2)

| Opción | Valor | Efecto estimado en el handshake |
|---|---|---|
| `MBEDTLS_DYNAMIC_BUFFER` | **`n` desde 0.7.2** (`y` en 0.7.1) | habría dado +15–17 KB, pero **corrompe el montón** con el TLS no bloqueante de MicroPython (ver abajo) |
| `MBEDTLS_SSL_KEEP_PEER_CERTIFICATE` | `n` | −~4 KB tras el handshake (`getpeercert()` devuelve `None`) |
| `MBEDTLS_ASYMMETRIC_CONTENT_LEN` (IN 16384 / OUT 4096) | sin cambio | ya era el valor de ESP-IDF 5.0.4 |
| `MBEDTLS_SSL_VARIABLE_BUFFER_LENGTH` | no | incompatible con el búfer dinámico; solo sirve si el servidor negocia el tamaño de fragmento |

Medido con 0.7.0 (sin esas opciones): ~45–48 KB de ESP-IDF por handshake,
`idf_free_min` 10 108 B, bloque mínimo 3 072 B. Con 0.7.2 se espera poco cambio en
el peor momento (~0–2 KB, estimación) y ~4 KB más tras el handshake.

**Pánico de 0.7.1 (búfer dinámico).** En el primer handshake de `tlstest`:
`LoadProhibited` en `tlsf_walk_pool` ← `multi_heap_get_info_impl` ←
`esp32.idf_heap_info` (la tarea que mide la memoria cada 20 ms), con
`EXCVADDR` 0x9d4c321c: la cabecera de un bloque del montón de ESP-IDF ya estaba
**sobrescrita**; recorrer el montón solo lo descubrió. Lo único en C que cambió
respecto de 0.7.0 (20/20 sin errores) fue el búfer dinámico. Probable mecanismo:
`esp_mbedtls_add_rx_buffer()` (ESP-IDF 5.0–5.4) apunta la cabecera del registro a
un arreglo en la pila y, si la lectura devuelve `WANT_READ` —lo normal con
`asyncio`—, sale dejando ese puntero colgado; el registro siguiente se arma con
una cabecera basura y el búfer reservado no coincide con lo que se escribe.

Decodificar otro pánico: con el `.elf` del MISMO build,

```bash
xtensa-esp32-elf-addr2line -pfiaC -e firmware/out/clima-casa.elf <direcciones del Backtrace>
```

(dentro de `espressif/idf:v5.0.4`), o el volcado completo con `esp-coredump`
(§6).

## 5. Arreglo rápido sin reflashear (hotfix)

Con firmware propio, `/lib` no puede reemplazar a lo congelado (`sys.path` =
`['', '.frozen', '/lib']`). Para probar un cambio sin compilar:

```powershell
python tools/deploy.py --hotfix
```

sube `lib/`, `app` y `appboot` como `.mpy` y crea `/lib/.override`: `boot.py` pone
entonces `/lib` antes que `.frozen` (serial: `[boot] /lib/.override …`,
`/api/status` → `firmware.override: true`). Gasta la RAM del firmware genérico.
Para volver a lo congelado: un `deploy.py` normal (borra `/lib` y `.override`).
`deploy.py` avisa si `device/lib` cambió desde el commit congelado.

## 6. Leer un volcado tras un PANIC

Un PANIC real (no un brownout) deja el volcado en la partición `coredump`:

```powershell
pip install esp-coredump
esp-coredump --port COM7 --baud 115200 info_corefile firmware/out/clima-casa.elf
```

(con el `.elf` del MISMO build que está en la tarjeta: guardar `firmware/out/`
de cada versión flasheada). Requiere el jumper GPIO2 como al flashear.

## 7. Volver al genérico 1.23.0 + 0.6.x

Si el firmware propio falla (no arranca, ciclo de reinicios, algo peor que con el
genérico):

1. Respaldo si la tarjeta todavía responde: `python tools/deploy.py backup`.
2. Flashear el genérico **borrando** (la tabla vuelve a la de 4 MB: VFS de 2 MB):
   ```powershell
   python -m esptool --chip esp32 --port COM7 --baud 115200 write_flash -z --erase-all 0x1000 ESP32_GENERIC-20240602-v1.23.0.bin
   ```
   (jumper GPIO2 igual; ver TROUBLESHOOTING → Flasheo).
3. Subir el código. El de este repo funciona en los dos firmwares (`deploy.py` ve
   que no hay `clima_build` y sube `lib/` completo):
   ```powershell
   python tools/deploy.py
   ```
   Para volver exactamente a 0.6.1 (lo último antes de este trabajo):
   ```powershell
   git switch --detach 8004e66
   python tools/deploy.py
   git switch fase-4
   ```
   (`mpy-cross==1.23.0`, como siempre con la 1.23).
4. Reaplicar la configuración (paso 4 del primer flasheo).
