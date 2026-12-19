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
para el `Content-Length`, otra para mandarlo por un búfer fijo de
`SYNC_LIVE_CHUNK_B`), respuesta con `readinto` en un búfer fijo de
`SYNC_LIVE_RESP_B`, un solo `SSLContext` para `script.google.com` y su
redirección a `script.googleusercontent.com`, `quiet` durante cada handshake. Tras
`SYNC_LIVE_FAILS_MAX` (2) fallos seguidos se reinicia en modo envío
(`sr=live_fallback`); el contador vive en RAM, así que el envío siguiente vuelve a
intentar en vivo. Con `SYNC_DRY_RUN = True` el envío en vivo manda
`{"token":…, "test": true}` (Code.gs lo valida sin escribir); sin
`APPS_SCRIPT_URL` en `secrets.py`, HEAD a los hosts de prueba. Resultado en
`/api/status` → `sync.live` y `/sync_live.json`.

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
