# Validación en la tarjeta, por fase

Pasos para comprobar cada fase en la tarjeta real. Comandos desde la raíz del repo,
con Thonny cerrado.

## M0 + M1)

1. Cerrar Thonny. `python tools/deploy.py`. Debe terminar con `✓ la app arranca…`.
2. `python tools/deploy.py logs`: motivo del reset, `watchdog activo: 90 s`, las
   líneas `mem: tras …`, `conectando a "IA-KJ " (6 caracteres)`, `conectado: IP …`
   y `hora sincronizada`. Copiar la memoria a la tabla de arriba.
3. LED: parpadeo lento sin WiFi → doble destello esperando NTP → destello cada 3 s.
4. Cada minuto: línea `estado` y `BLE: N anuncios, N BTHome, N nuevos…`, más una
   línea por sensor (MAC, canal, T, H, batería, RSSI).
5. `http://<ip>/`: los sensores aparecen en "Sensores sin asignar". Asignar las MAC
   en `device/config.py` → `CHANNELS` según [FLASHEO_PVVX.md](FLASHEO_PVVX.md)
   y volver a desplegar.
6. `http://<ip>/api/latest` y `http://<ip>/api/status` responden JSON.
7. Modo seguro: `python tools/deploy.py safe` → la consola dice `MODO SEGURO`;
   esperar 2 minutos: no debe haber reinicio por WDT. `python tools/deploy.py run`.
8. Recuperación con BOOT: mantener BOOT, pulsar EN → `MODO SEGURO (botón BOOT presionado)`.

## M2)

1. `python tools/deploy.py` y `python tools/deploy.py logs`.
2. Al arrancar: `RTD1 Superficie culata: SPI hw 400 kHz (SCK 14 MOSI 13 MISO 12 CS 2)`
   y lo mismo para RTD2. Si dice `sin respuesta por SPI hw` y luego `SPI soft`, el
   respaldo funcionó: anotarlo (los flancos lentos no le sirven al periférico hw).
3. Cada 30 s: `[rtd] RTD1 Superficie culata: T=27.50 °C  R=110.70 Ω  raw=8436  (ok, hw)`.
   Comparar con la referencia y, sobre todo, el **raw** (ver [TROUBLESHOOTING → Rref](TROUBLESHOOTING.md)).
4. `http://<ip>/`: "Superficie culata" y "Exterior sombra" muestran T (sin humedad).
   `/api/latest` trae su `t`; `delta_ext` aparece con el exterior `ok`.
5. `/api/status` → `rtd[]`: `health: "ok"`, `spi_errors` en 0, `bus` (`hw` o `soft`).
6. NTP: el log dice `hora sincronizada con <servidor>`; `/api/status` → `time.ntp_host`.

## fase 3)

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
8. Confirmar las raíces con `openssl s_client` (README → Certificados).

## fase 4)

Después de la prueba de 24 h del modo envío (rama `fase-4`):

1. `secrets.py` con `API_TOKEN` propio (no el de la plantilla).
2. `git checkout fase-4`, `python tools/deploy.py` y luego `python tools/deploy.py memprofile`:
   anotar `core.settings`, `core.history`, `web.api`, `web.server` y el total.
   Estimado: ~8 KB más que la fase 3 (medido en MicroPython 1.22.1 unix: +12,8 KB en
   64 bits; factor ~0,65 a la tarjeta).
3. Logs: `rtd: … 1.ª conversión descartada: raw=… T=…` seguido de la primera lectura
   real. Comparar los dos valores (ver [TROUBLESHOOTING → PT100 al arrancar](TROUBLESHOOTING.md#pt100-al-arrancar)).
4. `http://<ip>/` en el teléfono: tarjetas, «¿Ventilar ahora?», gráfica de 24 h.
5. Configuración: token → cambiar un nombre → «✓ Guardado»; reiniciar (EN) y
   confirmar que el nombre se conserva (`/config.json aplicado` en el log).
6. `/api/history?ch=rtd_exterior&step=1800` en el navegador: JSON con filas.
7. Memoria tras 30 min con la página abierta: `mem.marks` y `growths` = 0.
8. Roku: `/api/latest` sin cambios de formato (`"v": 1`).

