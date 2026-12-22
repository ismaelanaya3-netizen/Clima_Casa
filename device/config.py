# config.py — Configuración del gateway Clima Casa (MicroPython v1.22.1).
#
# ÚNICO lugar con números de GPIO. Lo que se edite en caliente (nombres,
# offsets, umbrales, MACs) pasará a /config.json en la fase 4; aquí quedan los
# valores por defecto.
#
# Tarjeta: diseño propio (esquemático Soil_Dev_Ms.sch), ESP32-WROOM-32D.

FW_NAME = "clima-casa"
FW_VERSION = "0.8.1-mpy"

# ---------------------------------------------------------------------------
# Pines
# ---------------------------------------------------------------------------
PIN_BOOT = 0            # botón BOOT: presionado al arrancar = modo seguro
PIN_LED = 15            # activo en alto (1 kΩ)
LED_ACTIVE_HIGH = True

# MAX31865 (fase M2). Cada uno en su bus; los pines coinciden con los buses
# por hardware: SPI(1)=HSPI 14/13/12 y SPI(2)=VSPI 18/23/19.
# MAX31865: modo 1 (polarity=0, phase=1), reloj ≤ 500 kHz (flancos lentos por
# los diodos de adaptación de nivel).
#   "hw"   = machine.SPI(id) (SPI(1)/SPI(2) con sus pines nativos)
#   "soft" = machine.SoftSPI en los mismos pines (lo validado con las librerías legacy)
RTD_SPI_MODE = "hw"
RTD_SPI_FALLBACK_SOFT = True   # si el chip no responde por hw, reintenta con SoftSPI
RTD_SPI_BAUD = 400000
RTD = (
    # canal,          spi_id, sck, mosi, miso, cs
    ("rtd_culata",   1,      14,  13,   12,   2),   # TEMP CLEAN  (borneras X7)
    ("rtd_exterior", 2,      18,  23,   19,   5),   # TEMP DIRTY  (borneras X6)
)
RTD_REF_OHMS = 430.0      # Rref 430 Ω 0,1 %
RTD_R0_OHMS = 100.0       # PT100
RTD_WIRES = 3             # jumpers en "3" y "2/3 wire" cerrado
RTD_FILTER_50HZ = False   # red de Colombia: 60 Hz
RTD_READ_EVERY_S = 30
# Salto brusco: una lectura que se aleja más de esto (°C) de la última aceptada
# se marca sospechosa y NO se guarda; si el nuevo nivel se repite JUMP_CONFIRM
# lecturas seguidas (~90 s) se acepta (cambio real). 0 = sin detección.
# Clave = tipo ("ble"/"rtd") o id de canal PT100 (gana el id). Ver core/jump.py.
JUMP_C = {"ble": 3.0, "rtd": 3.0}
JUMP_CONFIRM = 3
JUMP_COHERENT_C = 0.5      # las lecturas que confirman un nivel nuevo: todas a ≤ esto
                           # de la primera (y dentro de PLAUSIBLE_C, sin fallos entre medio)
JUMP_REF_MAX_S = 30 * 60   # al arrancar, el último registro sirve de referencia si es
                           # más nuevo que esto; si no, JUMP_CONFIRM lecturas coherentes
RTD_MIN_VALID_C = -40.0
RTD_MAX_VALID_C = 125.0

# Libres (E/S): 25, 26, 27, 32, 33 · solo entrada: 34 (¿selector?), 35, 36, 39.
# Prohibidos: 6–11 (flash interna; 9/10 van al MAX3232) y 1/3 (USB-serial).

# ---------------------------------------------------------------------------
# Canales: (id, nombre, tipo, MAC o índice RTD)
# MAC "" = sin asignar: el sensor aparece en /api/latest → "unassigned".
# Ver docs/FLASHEO_PVVX.md para obtener cada MAC.
# ---------------------------------------------------------------------------
CHANNELS = (
    ("hab_principal",   "Habitación principal (cuna)",  "ble", "A4:C1:38:74:5A:BE"),
    ("hab_culata_aire", "Habitación (junto a culata)",  "ble", ""),
    ("sala",            "Sala",                         "ble", "A4:C1:38:2C:31:89"),
    ("hab_bebe",        "Habitación bebé",              "ble", ""),
    ("fachada",         "Junto a fachada frente",       "ble", ""),
    ("cielo_falso",     "Sobre cielo falso",            "ble", ""),
    ("cocina",          "Cocina / pasillo",             "ble", ""),
    ("rtd_culata",      "Superficie culata",            "rtd", 0),
    ("rtd_exterior",    "Exterior sombra",              "rtd", 1),
)
# Lo editable en caliente (nombre, MAC y offsets de cada canal; umbrales) se
# guarda en /config.json con POST /api/config y PISA estos valores al arrancar.
# Los canales (id, tipo, orden) NO se editan por la API: definen el formato del
# registro de 5 min.
EXTERIOR_ID = "rtd_exterior"   # referencia para delta_ext y "¿Ventilar ahora?"
# Canal donde duerme el bebé (hoy la cuna en la habitación principal). De aquí
# salen el color de su tarjeta (baby_amber/baby_red), la referencia interior de
# "¿Ventilar ahora?" y las alertas de temperatura (fase 5): nada lo fija en el código.
BABY_ID = "hab_principal"
SENSOR_STALE_S = 15 * 60       # sin datos más tiempo → "ok": false

# Rango PLAUSIBLE de temperatura (°C) por canal: fuera de él el dato se guarda
# igual, pero el dashboard no lo grafica, la tarjeta dice "Fuera de rango" y
# (fase 5) no dispara alertas. Clave = tipo ("ble"/"rtd") o id de canal (gana
# el id). Editable por canal en el dashboard. Debe caber en el rango del
# sensor: BLE 0 a 60 °C, PT100 RTD_MIN_VALID_C a RTD_MAX_VALID_C.
PLAUSIBLE_C = {
    "ble": (10, 45),            # interiores
    "rtd": (5, 45),             # exterior
    "rtd_culata": (5, 70),      # superficie al sol: puede pasar de 45
}

# Umbrales por defecto (editables por POST /api/config → /config.json).
THRESHOLDS = {
    "baby_amber": 24.0,       # °C: tarjeta del canal BABY_ID en ámbar desde aquí
    "baby_red": 26.0,         # °C: en rojo por encima
    "adult_amber": 26.0,      # °C: demás tarjetas BLE (adultos) en ámbar desde aquí…
    "adult_red": 28.0,        # …y en rojo desde aquí. Las PT100 no llevan estado.
    "vent_margin": 0.5,       # °C: "¿Ventilar?" = sí si afuera está al menos esto más fresco
    "alert_t_on": 30.0,       # °C: «cuna muy caliente» (canal BABY_ID, fase 5)…
    "alert_t_off": 29.0,      # …se libera (y avisa «ya bajó») al bajar de aquí
    "alert_min_s": 900,       # tiempo sostenido ≥ alert_t_on antes de avisar
    "alert_cooldown_s": 7200, # mínimo entre dos avisos de alerta
    "stale_alert_s": 900,     # sensor sin datos → alerta
    "bat_low": 15,            # % batería baja (aviso una vez al día)
}
HISTORY_MAX_DAYS = 7          # /api/history: máximo por consulta

# ---------------------------------------------------------------------------
# BLE (escaneo pasivo continuo; convive con WiFi por la coexistencia del ESP32)
# ---------------------------------------------------------------------------
# Valores en múltiplos de 625 µs (NimBLE los trunca a esa unidad). Intervalo
# 96,875 ms: NO divide 2500 ms (el intervalo de pvvx) ni 10 000 ms, ni está
# cerca de 102,4 ms (beacon WiFi). Con 100 ms la fase de un sensor sin retardo
# aleatorio quedaba fija respecto a la ventana: minutos en cero y sensores que
# se turnaban (prueba A, 30/100). Ventana 87,5 ms = 90 % (prueba B: 10–17
# capturas/min por sensor, sin minutos vacíos). Ver TROUBLESHOOTING → BLE.
BLE_SCAN_INTERVAL_US = 96875     # 155 × 625 µs
BLE_SCAN_WINDOW_US = 87500       # 140 × 625 µs (90 %)
BLE_RING_SLOTS = 16       # anuncios BTHome en cola entre la IRQ y la tarea
BLE_MAX_SENSORS = 16      # asignados + vecinos BTHome (~300 B de RAM c/u)
# Minutos de capturas por sensor en /api/status → ble_min. 0 = apagado (por
# defecto desde 0.6.1: ahorra ~2,5 KB del montón en la 1.23); 10 para
# diagnosticar huecos de recepción BLE.
BLE_PERMIN_KEEP = 0

# ---------------------------------------------------------------------------
# Red y hora
# ---------------------------------------------------------------------------
HOSTNAME = "clima-casa"
WIFI_CONNECT_TIMEOUT_S = 20
WIFI_BACKOFF_MIN_S = 5
WIFI_BACKOFF_MAX_S = 300
NTP_HOSTS = ("time.google.com", "co.pool.ntp.org", "pool.ntp.org", "time.cloudflare.com")
NTP_TIMEOUT_S = 3         # por intento (DNS aparte); se rota al siguiente servidor
NTP_RESYNC_S = 6 * 3600
NTP_RETRY_S = 60
TZ_OFFSET_S = -5 * 3600   # Colombia, sin horario de verano (solo para mostrar)

# ---------------------------------------------------------------------------
# Web
# ---------------------------------------------------------------------------
HTTP_PORT = 80
HTTP_MAX_CONN = 1         # respuestas a la vez; otra petición recibe 503 (memoria ESP-IDF)
HTTP_MAX_OPEN = 2         # sockets abiertos (incl. preconexiones del navegador); más → se cierran
HTTP_TIMEOUT_S = 3        # para recibir la petición completa
# Durante un envío en vivo (hold, 0.7.6): sockets web abiertos como mucho (más →
# se cierran sin respuesta) y plazo para leer la petición antes del 503 (0.7.7:
# 3 s; con 1 s el handshake, que bloquea el bucle ~1 s, lo hacía vencer).
WEB_SYNC_MAX_OPEN = 2
WEB_SYNC_READ_S = 3
# TIME_WAIT de lwIP = 2 × CONFIG_LWIP_TCP_MSL (sdkconfig.board: 5000 desde 0.7.6;
# antes 60000 → 120 s). Solo para estimar PCB en TIME_WAIT (web.server.tw()).
LWIP_TIME_WAIT_MS = 10000
HTTP_CHUNK = 384          # bytes por escritura (ver el freno por memoria en web/server.py)
HTTP_PACE_MS = 0          # pausa extra entre trozos (el freno por memoria ya regula)
HTTP_IDF_FLOOR = 5120     # ESP-IDF libre que una respuesta nunca debe perforar: un trozo
                          # se escribe solo si hay FLOOR + 2 × CHUNK libres (5888 B)…
                          # 1.23: era 6144 + 1024 = 7168, casi todo el reposo (~8 KB) →
                          # esperas (idf_waits). Bajarlo solo si memprofile y
                          # /api/status lo justifican: este piso evitó los cuelgues de 0.5.2.
HTTP_IDF_WAIT_MS = 2000   # …si no vuelve en este tiempo, la respuesta se corta
HTTP_RESPONSE_MAX_S = 20  # respuesta completa; más → se corta y se cierra
HTTP_BUSY_MAX_S = 30      # watchdog lógico: respuesta en curso más tiempo → se cancela
HTTP_STALL_S = 120        # clientes rechazados y nada servido → reiniciar servidor (2.ª vez: tarjeta)

# ---------------------------------------------------------------------------
# Robustez
# ---------------------------------------------------------------------------
# WDT ≥ 60 s: requests es bloqueante (DNS + TLS + 302 pueden tardar varios
# segundos y congelan el loop); además se alimenta antes y después de cada
# llamada bloqueante. ⚠ En ESP32 el WDT no se puede detener y sobrevive al
# soft reboot (Ctrl-D): para trabajar en el REPL usar el modo seguro.
WDT_TIMEOUT_MS = 90000
# Ciclo de reinicios (system/bootinfo.py): en modo degradado 1, BLE apagado y
# WiFi con la potencia de TX limitada a esto (dBm; de fábrica ~20).
WIFI_TXPOWER_DEGRADED = 8.5
# Nivel 2 (sin WiFi): tras este tiempo estable se reintenta el WiFi UNA vez
# (system/degraded.py). Si la placa se reinicia en el intento, sigue en nivel 2
# y la espera se duplica hasta WIFI_RETRY_MAX_S; si aguanta WIFI_RETRY_OK_S → nivel 1.
WIFI_RETRY_AFTER_S = 600
WIFI_RETRY_MAX_S = 7200
WIFI_RETRY_OK_S = 120
MEM_CHECK_S = 10
# Umbrales sobre el libre REAL del montón (/api/status → mem.gc_real_free_est =
# gc.mem_free() menos el bloque de ESP-IDF que la 1.23 suma). Provisionales para
# la 1.23 (0.6.1): ajustar con memprofile y /api/status.
MEM_WARN_BYTES = 12000      # por debajo → aviso
MEM_CRITICAL_BYTES = 4000   # por debajo durante MEM_CRITICAL_CHECKS → reinicio
MEM_CRITICAL_CHECKS = 3
LOG_RING = 16               # últimos eventos en /api/status (sin la línea de estado)
STATUS_LOG_S = 60           # línea de estado por serial
GC_THRESHOLD_BYTES = 8192   # gc.threshold(): recolecta cada N bytes asignados
MEM_MARKS_S = (180, 600, 1800, 3600, 6 * 3600, 24 * 3600)  # fotos de memoria
IDF_WARN_BYTES = 6000       # ESP-IDF libre por debajo → aviso (WiFi/BLE/TLS reservan ahí;
                            # en la 1.23 el reposo ronda 8 KB)

# ---------------------------------------------------------------------------
# Agregación y almacenamiento (fase 3)
# ---------------------------------------------------------------------------
AGG_WINDOW_S = 300          # registro de 5 min, alineado al reloj UTC
AGG_SAMPLE_S = 30           # una muestra de cada canal cada 30 s
AGG_FRESH_S = 90            # valor más viejo que esto = sin dato en la muestra
STORE_DIR = "/data"
STORE_DAYS = 730            # retención: 2 años (29 B × 288/día ≈ 8,2 KB → 3 bloques de
                            # LittleFS = 12 KB/día → ~8,8 MB; /data/AAAAMM/DD.bin).
                            # Con el VFS fijo de 2 MB de la 1.23 caben ~95–100 días.
STORE_MIN_FREE_KB = 1024    # por debajo se borran los días más viejos; el piso real es
                            # el menor entre esto y el 25 % del VFS (/api/status →
                            # storage.min_free_kb)

# ---------------------------------------------------------------------------
# Envío por reinicio (modo envío: arranque aparte sin BLE ni web)
# ---------------------------------------------------------------------------
# Con BLE activo, TLS falla siempre por memoria de ESP-IDF (OSError 12), y
# apagar/encender BLE cuelga la tarjeta. Cada envío es un reinicio: RTC sync=1
# + machine.reset() → main.py corre sync/runner.py → machine.reset() a normal.
# Ver README "Envío por reinicio".
SYNC_ENABLED = True        # False: solo se envía con tools/deploy.py sync
SYNC_EVERY_S = 3600         # tras guardar el registro que cierra la hora
SYNC_MAX_S = 60             # tope TOTAL del modo envío (WDT que no se alimenta)
SYNC_WIFI_TIMEOUT_S = 15
SYNC_TLS_TIMEOUT_S = 15
SYNC_TLS_VERIFY = True      # verificar certificados con las CA de /certs/*.pem
# DNS en el modo envío (0.7.2): reintentos de getaddrinfo antes de dar el host por
# fallido (OSError(-202) = EAI_FAIL de lwIP: el DNS no respondió).
SYNC_DNS_TRIES = 3
SYNC_DNS_RETRY_MS = 1500
# Envío TLS en vivo (sync/quiet.py, 0.7.1): durante cada handshake la web responde
# 503 + Retry-After: 5 y el escaneo BLE se pausa (~5 s por envío).
TLS_WEB_HOLD = True
TLS_PAUSE_BLE = True
SYNC_DRY_RUN = True         # True: sin datos (prueba TLS / POST de prueba a Apps Script)
# Cómo se envía (0.7.3). "reboot": reinicio en modo envío (sin BLE ni web), como
# hasta 0.7.2. "live": sin reiniciar (sync/live.py): POST por partes, respuesta en
# un búfer fijo, un SSLContext para Apps Script y su redirección, quiet durante
# cada handshake; tras SYNC_LIVE_FAILS_MAX fallos seguidos, respaldo por reinicio.
# Pasar a "live" solo si tools/deploy.py tlstest --path apps --gate PASA (0.7.7:
# OK + gate = 20, 0 fallos reales, margen vivo ≥ 5 KB).
SYNC_MODE = "reboot"
SYNC_LIVE_TIMEOUT_S = 45    # tope de un envío en vivo (POST + redirección)
SYNC_LIVE_FAILS_MAX = 2     # fallos seguidos antes del respaldo por reinicio
SYNC_LIVE_BATCH = 72        # registros por envío (6 h); el resto, en el siguiente
SYNC_LIVE_RESP_B = 384      # búfer fijo de lectura (readinto) y de escritura del cuerpo
SYNC_LIVE_LOC_B = 512       # búfer fijo para Location (la URL de redirección)
SYNC_LIVE_BODY_B = 256      # búfer fijo para el JSON de Code.gs
SYNC_MEM_FAIL_IDF = 8192    # fallo TLS con ESP-IDF mínimo < esto (o montón crecido) = memoria
# Gate (0.7.4, 0.7.5): justo antes de cada handshake en vivo, si ESP-IDF libre <
# SYNC_LIVE_PRE_HS_MIN, el bloque mayor < SYNC_LIVE_PRE_HS_BIG_MIN (el búfer de
# entrada de mbedTLS pide ~16,7 KB contiguos) o el montón de Python ya creció, el
# envío no se intenta: esa ventana sale por el modo por reinicio, sin error.
# (0.7.4: un handshake falló con 28 152 B libres; con 32 032 B entró justo.)
SYNC_LIVE_PRE_HS_MIN = 36864
SYNC_LIVE_PRE_HS_BIG_MIN = 18432
# Reintento (0.7.6): un salto que falla por memoria antes de mandar HTTP (socket,
# connect, wrap_socket o handshake) se repite UNA vez tras esto y gc.collect().
SYNC_LIVE_RETRY_MS = 500
# Telegram (alertas): host y CA. tlstest prueba este camino aparte (0.7.6).
SYNC_TG_HOST = "api.telegram.org"
SYNC_TG_CA = "godaddy"
SYNC_TEST_HOSTS = (         # (host, archivo de CA raíz en /certs sin .pem)
    ("script.google.com", "gts"),
    ("script.googleusercontent.com", "gts"),
    ("api.telegram.org", "godaddy"),
)
SYNC_URGENT_MIN_S = 900     # alertas: como mucho un envío urgente cada 15 min

# ---------------------------------------------------------------------------
# Telegram (fase 5, 0.8.0): alertas y resúmenes. alerts/ arma los textos y los
# deja en la cola /tg_out/; el envío horario (o uno urgente) los manda con el
# mismo contexto TLS de Apps Script (gts + godaddy). No depende de SYNC_DRY_RUN.
# ---------------------------------------------------------------------------
TG_ENABLED = False          # True tras pasar «deploy.py tlstest --path tg --summary»
QUIET_START_H = 22          # silencio (hora local): no se manda nada de 22:00…
QUIET_END_H = 6             # …a 06:00; lo silenciado va en el resumen de las 7:00
SUMMARY_AT_H = (7, 21)      # resúmenes: noche (22–06) a las 7:00, día (06–21) a las 21:00
TG_PER_SEND = 3             # mensajes como mucho por envío (el resto, en el siguiente)
TG_MIN_LEFT_S = 15          # modo envío por reinicio: sin Telegram si queda menos
