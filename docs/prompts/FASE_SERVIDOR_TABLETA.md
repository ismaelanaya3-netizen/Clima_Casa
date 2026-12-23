# Prompt — Fase S: servidor Clima Casa en la tableta NuVision

> Para Claude Code ejecutándose **en el PC de Ismael**, administrando la tableta
> **por SSH** (`ssh ismael@192.168.1.16`). La tableta tiene solo 2 GB de RAM
> (Claude Code pide 4 GB), así que Claude Code no corre en ella.
> **Antes de escribir código:** lee este documento y el `README.md`, identifica
> los archivos afectados y propón un plan de cambios por fases. Espera mi
> aprobación antes de crear o modificar archivos.

## 1. Contexto

`Clima_Casa` hoy es un **gateway ESP32 en MicroPython 1.22.1** (`device/`):
sensores BLE LYWSD03MMC (BTHome v2) y dos PT100, agregado cada 5 min,
almacenamiento en flash (~100 días), `/api/latest` v1 (contrato con el canal
Roku "Clima TV") y `/api/status`. Las fases 4–6 del gateway siguen pendientes.

El ESP32 tiene límites reales: el montón de ESP-IDF se queda corto para TLS
(por eso los envíos HTTPS van en un "modo envío" por reinicio), poca flash y
un solo hilo que se congela en llamadas bloqueantes.

**Objetivo de esta fase:** un servidor complementario en la tableta, dentro de
este mismo repo, en una carpeta nueva `server/`. El ESP32 sigue siendo la fuente
de datos de los sensores; el servidor:

1. Lee periódicamente el `/api/latest` del ESP32 y guarda el historial completo.
2. Descarga el pronóstico de Medellín (Open-Meteo, sin API key).
3. Entrega a la Roku y al navegador **un solo JSON combinado** (sensores + pronóstico).
4. Sirve un dashboard local, visible también de forma remota por Tailscale.

## 2. Hardware y sistema de la tableta

| Dato | Valor |
|---|---|
| Equipo | NuVision TM101W545L, Intel Atom Z3735F (Bay Trail, 4 núcleos 1,33 GHz) |
| RAM / disco | 2 GB / eMMC 32 GB (`mmcblk1`; raíz en `mmcblk1p2`, ~21 GB libres) |
| SO | Debian 12.15 (bookworm) amd64, Xfce, UEFI de 32 bits (`grub-efi-ia32`, también en la ruta de respaldo `EFI/BOOT/BOOTIA32.EFI`) |
| Hostname / usuario | `nuvision` / `ismael` |
| Acceso | SSH (servidor instalado). IP fija reservada en el router: `192.168.1.16` |
| Energía | Batería AXP288 recuperada (carga al 100 %); trabajará **siempre conectada** |
| microSD | La que tenía es **falsa** (f3probe: 120 MB reales de 3,77 GB anunciados). No usarla. Sin almacenamiento extra por ahora |

### Ya resuelto (no repetir)

- **Táctil Goodix:** el panel está montado en vertical (ABS_X 0–799, ABS_Y 0–1279
  sobre una pantalla de 1280×800). Calibrado con
  `/etc/X11/xorg.conf.d/99-calibration.conf` →
  `Option "CalibrationMatrix" "0 -1 1 -1 0 1 0 0 1"`. Funciona.
  Ojo: `xinput` solo sirve desde una terminal **dentro del escritorio**; desde
  una consola tty o por SSH, X suelta los dispositivos (`floating slave`).
- **Audio:** `firmware-intel-sound` + `alsa-ucm-conf`; tarjeta `bytcr-rt5640`. Funciona.
- **WiFi (RTL8723BS, solo 2,4 GHz):** conexión NetworkManager `IA-KJ`
  (UUID `ce352ddb-ae18-46aa-95e3-00b296432057`; el SSID real lleva espacio al
  final, usar el UUID), con `802-11-wireless.band bg`, `autoconnect yes`,
  `autoconnect-retries 0`, y `wifi.powersave = 2` en
  `/etc/NetworkManager/conf.d/wifi-powersave.conf`. Líneas de `wlan0` en
  `/etc/network/interfaces` comentadas. El router (Hitron) usa band steering, desactivado para la tableta con "Don't Steer" (un solo
  SSID para 2,4 y 5 GHz); si aún falla al arrancar, se creará un SSID solo de 2,4 GHz.
- **Instalación incompleta reparada:** `dpkg --configure -a` ya corrido; Xfce, terminal, `xinput`, `evtest`, `f3` instalados.

Consecuencias de diseño:

- **Liviano:** nada de Docker ni de bases de datos con servidor. Presupuesto de RAM del servicio: < 150 MB.
- **Tolerante a cortes de energía:** SQLite en modo WAL, escrituras atómicas, el servicio debe recuperarse solo al arrancar.
- **eMMC:** evitar escrituras innecesarias (no loguear cada lectura a disco; rotar logs).

## 3. Fase T0 — Preparación de la tableta como servidor (por SSH)

Cada comando se ejecuta en la tableta con `ssh ismael@192.168.1.16 '...'`.
**Los que usan `sudo`:** si yo no configuré sudo sin contraseña, propónmelos y
yo los ejecuto con `ssh -t`. Muestra la salida de verificación de cada paso.

1. **Sin suspensión:** `systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target`;
   en `/etc/systemd/logind.conf.d/` ignorar tapa y botón de encendido corto.
2. **Hora:** `timedatectl set-timezone America/Bogota` y NTP activo (`timedatectl`).
3. **Consola silenciosa:** `kernel.printk = 3 4 1 3` en `/etc/sysctl.d/20-quiet.conf`.
4. **Tailscale:** instalar, `tailscale up` (yo abro el enlace de autorización),
   anotar el nombre MagicDNS. SSH solo por la red local y por Tailscale (no abrir puertos en el router).
5. **Swap:** verificar que hay ~1 GB; si el servidor lo necesita, agregar un swapfile de 1 GB.
6. **Batería:** script de diagnóstico que lea `/sys/class/power_supply/axp288_fuel_gauge/`
   (`voltage_now`, `current_now`, `status`, `capacity`) para exponerlo en `/api/status`.
7. **Actualizar el sistema:** `apt update && apt upgrade`.

## 4. Fase S1 — Servidor `server/`

### Stack

- Python 3.11 (el de Debian 12), **FastAPI + Uvicorn**, `httpx` para HTTP, SQLite (`sqlite3` estándar).
- Entorno virtual en `runtime/` y código en `release/`, igual que mis dashboards (esquema release/runtime, sin compilar a .exe).
- **systemd** con `Restart=always` y arranque al iniciar.

### Estructura propuesta (ajústala en tu plan si ves algo mejor)

```
server/
  README.md
  requirements.txt
  config.example.toml       IP del ESP32, coordenadas, intervalos, puerto (config.toml no se versiona)
  app/
    main.py                 crea la app FastAPI y arranca las tareas de fondo
    settings.py             carga y valida config.toml
    db.py                   conexión SQLite (WAL), migraciones simples
    collectors/
      gateway.py            sondea http://<esp32>/api/latest cada 60 s
      forecast.py           Open-Meteo cada 15 min (Medellín 6.2442, -75.5812)
      power.py              lee la batería AXP288 de la tableta
    services/
      combined.py           arma el JSON combinado para Roku
      history.py            consultas de historial y agregados
    api/
      routes_clima.py       /api/clima, /api/history
      routes_status.py      /api/status, /health
    web/
      static/               dashboard (HTML/JS/CSS sin build)
  deploy/
    clima-server.service    unidad systemd
    install.sh              crea runtime/, instala dependencias, instala el servicio
  tests/                    unittest/pytest con respuestas simuladas del ESP32 y de Open-Meteo
```

Reglas del repo que aplican aquí: **ningún archivo de más de ~400 líneas**;
configuración en un solo lugar (`config.toml`); secretos nunca en el repo
(agregar `server/config.toml` y `server/data/` al `.gitignore`).

### Datos

- Tabla `readings`: `ts` (epoch UTC), `channel_id`, `t`, `h`, `bat`, `rssi`, `ok`.
  Guardar solo si el valor cambió o pasaron ≥ 5 min (alineado con el agregador del ESP32).
  Clave única (`ts`, `channel_id`) para no duplicar.
- Tabla `forecast`: última respuesta de Open-Meteo normalizada (hora a hora 48 h + diario 7 días) y `fetched_at`.
- Si el ESP32 no responde: registrar el fallo, no borrar el último dato, marcar `gateway_ok=false`.
- Retención: sin límite práctico (la eMMC alcanza para años), pero con índice por `ts`.

### API

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/clima` | **v1 nuevo**: `{v, ts, gateway: {ok, age_s, channels…}, forecast: {now, hourly, daily}, tablet: {bat_v, charging}}` |
| GET | `/api/latest` | **Proxy fiel** del `/api/latest` v1 del ESP32 (mismo formato), para que la Roku pueda apuntar a la tableta sin cambiar código |
| GET | `/api/history?channel=&from=&to=&step=` | Serie histórica, con agregación por paso (5 min, 1 h, 1 día) |
| GET | `/api/status` | Estado del servidor: último sondeo al ESP32, último pronóstico, tamaño de BD, batería de la tableta, uptime |
| GET | `/health` | `200 ok` para monitoreo |
| GET | `/` | Dashboard: tarjetas por canal, pronóstico, gráfica de 24 h / 7 días |

Contrato: igual que en el ESP32, se pueden **agregar** campos; quitar o
renombrar obliga a subir `v`. Datos faltantes como `null`, nunca 0.
CORS abierto solo para GET (la Roku y el dashboard lo necesitan).

### Dashboard

Ligero (la tableta es lenta): sin frameworks pesados, una librería de gráficas
por CDN o servida localmente. Pensado también para mostrarse a pantalla completa
en la propia tableta (Chromium en modo kiosco) y usarse con el táctil.

## 5. Decisiones abiertas (pregúntame antes de implementarlas)

1. **¿Quién envía a Google Sheets y Telegram?** Hoy está planeado en el ESP32
   (fase 5, modo envío por reinicio, por falta de memoria para TLS). Moverlo a
   la tableta simplificaría el ESP32. Presenta pros y contras; no lo muevas sin mi visto bueno.
2. **¿La Roku apunta a la tableta o sigue al ESP32?** El proxy `/api/latest`
   permite cambiarlo sin tocar el canal; `/api/clima` sería la evolución.
3. **Alertas con histéresis:** ¿en el ESP32 (fase 5) o en el servidor?

## 6. Criterios de aceptación de la Fase S1

- `systemctl status clima-server` activo y se recupera tras `sudo reboot` y tras cortar la energía.
- `/api/latest` de la tableta devuelve lo mismo que el del ESP32 (prueba comparando ambos).
- `/api/clima` trae sensores y pronóstico; si el ESP32 está apagado, responde con `gateway.ok=false` y el pronóstico.
- `/api/history` devuelve al menos 24 h tras un día de funcionamiento.
- Dashboard accesible en `http://nuvision:8000` por la red local y por Tailscale.
- Pruebas pasando (`python -m pytest server/tests` o `unittest`).
- RAM del servicio < 150 MB en `systemctl status`.
- `README.md` raíz actualizado: nueva fila en la tabla de fases y sección del servidor.

## 7. Forma de trabajo

- Plan primero, con la lista de archivos a crear o tocar. Luego implementar por pasos pequeños.
- El código se desarrolla y prueba en el PC (este repo) y se despliega a la tableta
  por SSH (`rsync`/`scp` de `server/` a `~/clima_casa/release/` o `git pull` en la
  tableta), con `deploy/install.sh` ejecutado allá. Propón cuál de las dos vías usar.
- No tocar `device/` en esta fase salvo que yo lo apruebe.
- Commits pequeños y descriptivos, en español.
- Si algo del hardware de la tableta falla (WiFi, energía), reportarlo con el comando y su salida, sin improvisar cambios del sistema.
