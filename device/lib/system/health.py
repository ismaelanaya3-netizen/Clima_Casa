# health.py — Motivo del reinicio, watchdog y memoria (antes reset/wdt/mem:
# fusionados para ahorrar RAM de módulos).
#
# --- Motivo del reinicio -----------------------------------------------------
# machine.reset_cause() de v1.22 da "hard" tanto para machine.reset() como para
# un cuelgue (Guru Meditation). Para distinguirlos se usa la memoria RTC
# (system/rtcstate):
#   - todo reinicio PLANEADO escribe why=<motivo> antes de machine.reset();
#   - antes de una operación riesgosa se escribe risk=<op> y se borra al terminar.
# Al arrancar:
#   why presente            → app = why                 (planeado)
#   risk presente           → app = "<hw>@<op>"         (cuelgue o WDT durante op)
#   hw hard/wdt sin nada    → app = "hard?" / "wdt"     (cuelgue sin marca)
#   encendido (pwron)       → app = "none" (la RTC no sobrevive a un corte)
#
# --- Memoria -----------------------------------------------------------------
# Dos montones en MicroPython 1.22 para ESP32 (sin PSRAM):
#   - el de Python: arranca con 56 KB y CRECE solo si una asignación falla tras
#     recolectar; entonces intenta duplicarse (+56 KB) tomando memoria de
#     ESP-IDF. Una zona agregada solo se devuelve si queda totalmente vacía.
#   - el de ESP-IDF: WiFi, NimBLE, lwIP y TLS (mbedTLS) reservan ahí. Para TLS
#     importa el BLOQUE CONTIGUO más grande.
# ⚠ gc.mem_free() en 1.22 suma lo que el montón PODRÍA crecer (el bloque mayor
# de ESP-IDF). Por eso se estima el montón real:
#   libre_real ≈ mem_free − bloque_mayor_idf ;  montón ≈ mem_alloc + libre_real
import gc

import machine

import config
from core import clock
from system import log, rtcstate

try:
    import esp32
except ImportError:  # CPython
    esp32 = None

# ----------------------------------------------------------------- reinicio

_CAUSES = {}
for _name in ("PWRON_RESET", "HARD_RESET", "WDT_RESET", "DEEPSLEEP_RESET", "SOFT_RESET"):
    _v = getattr(machine, _name, None)
    if _v is not None:
        _CAUSES[_v] = _name.lower().replace("_reset", "")

hw = "unknown"
app = "none"
_UNEXPECTED = ("mem_low", "crash", "sync_crash", "hard?", "wdt", "kbd", "main_err", "safe_timeout",
               "web_hung")


# Tras un encendido solo siguen valiendo los contadores de arranques, la etapa y
# el modo degradado (el ciclo con solo la fuente se ve como encendidos por EN).
_KEEP_PWRON = ("bt", "bn", "dg", "sg", "su", "lu", "bc", "d1", "d2", "dt", "wr")


def begin():
    """Leer el motivo y dejar en la RTC solo las claves persistentes."""
    global hw, app
    from system import bootstate as bs

    c = machine.reset_cause()
    hw = _CAUSES.get(c, "unknown(%d)" % c)
    # reset_cause() da "pwron" también para un BROWNOUT: el registro de hardware
    # lo separa (bootinfo → bootstate). Tras un brownout la RTC SÍ conserva su contenido.
    if bs.idf == "BROWNOUT":
        hw = "brownout"
    st = rtcstate.read()
    why = st.pop("why", None)
    risk = st.pop("risk", None)
    st.pop("sync", None)
    st.pop("sr", None)
    if hw == "pwron":       # encendido o pin EN: lo de la RTC es de antes del corte
        why = risk = None
        st = {k: v for k, v in st.items() if k in _KEEP_PWRON}
    if why:
        app = why
    elif risk:
        app = "%s@%s" % ("hard" if hw == "hard" else hw, risk)
    elif hw == "brownout":
        app = "brownout@%s" % (bs.prev or "?")
    elif hw == "hard":
        app = "hard?"
    elif hw == "wdt":
        app = "wdt"
    rtcstate.write(st)


def unexpected():
    """True si el reinicio anterior fue anómalo (para avisar por Telegram)."""
    return app in _UNEXPECTED or "@" in app


def risk(op):
    """Marca una operación riesgosa en curso (None = terminó)."""
    rtcstate.update(risk=op)


def restart(why, **extra):
    """Reinicio planeado: guarda el motivo y llama a machine.reset() (no retorna)."""
    rtcstate.update(why=why, risk=None, **extra)
    log.warn("sys", "reinicio planeado: %s", why)
    import time

    time.sleep_ms(200)
    machine.reset()


# ----------------------------------------------------------------- watchdog

_wdt = None


def wdt_start(timeout_ms):
    """⚠ En ESP32 el WDT no se puede detener y sobrevive al soft reboot."""
    global _wdt
    if _wdt is None:
        _wdt = machine.WDT(timeout=timeout_ms)


def feed():
    if _wdt is not None:
        _wdt.feed()


# ----------------------------------------------------------------- memoria

stages = []         # [(etapa, gc_free, idf_free, idf_largest, heap_est)] al arrancar
marks = []          # fotos a los config.MEM_MARKS_S segundos
growths = 0         # veces que el montón de Python creció
tls_ctx = 0         # contextos TLS creados desde el arranque (sync/tlsctx, 0.7.8)
tls_hs = 0          # handshakes TLS completos desde el arranque (sync/conn, 0.7.8)
min_gc_free = None
_last_heap = None
_next_mark = 0
_critical = 0
_idf_low = False


def idf():
    """(libre, bloque_mayor, mínimo_histórico) del heap de datos de ESP-IDF.

    El mínimo es la SUMA de los mínimos de cada región (cota pesimista).
    """
    if esp32 is None:
        return 0, 0, 0
    free = largest = low = 0
    for _total, f, big, lowest in esp32.idf_heap_info(esp32.HEAP_DATA):
        free += f
        low += lowest
        if big > largest:
            largest = big
    return free, largest, low


def snapshot(collect=True):
    global min_gc_free
    if collect:
        gc.collect()
    f = gc.mem_free()
    a = gc.mem_alloc()
    if min_gc_free is None or f < min_gc_free:
        min_gc_free = f
    i_free, i_big, i_min = idf()
    real_free = f - i_big if f > i_big else 0
    return {"gc_free": f, "gc_alloc": a, "gc_min_free": min_gc_free,
            "gc_real_free_est": real_free, "gc_heap_est": a + real_free,
            "idf_free": i_free, "idf_largest": i_big, "idf_min_free": i_min}


def _watch_growth(s):
    global _last_heap, growths
    h = s["gc_heap_est"]
    if _last_heap is not None and h > _last_heap + 8192:
        growths += 1
        log.warn("mem", "el montón de Python creció %d → %d KB (idf libre %d, bloque %d)",
                 _last_heap // 1024, h // 1024, s["idf_free"], s["idf_largest"])
    if _last_heap is None or h > _last_heap:
        _last_heap = h


def stage(name):
    s = snapshot()
    _watch_growth(s)
    stages.append((name, s["gc_free"], s["idf_free"], s["idf_largest"], s["gc_heap_est"]))
    log.info("mem", "tras %-8s gc vivo %6d, montón ~%6d | idf %6d, bloque %6d",
             name, s["gc_alloc"], s["gc_heap_est"], s["idf_free"], s["idf_largest"])


def _mark(s):
    global _next_mark
    up = clock.uptime_s()
    while _next_mark < len(config.MEM_MARKS_S) and up >= config.MEM_MARKS_S[_next_mark]:
        t = config.MEM_MARKS_S[_next_mark]
        _next_mark += 1
        marks.append({"at_s": t, "up_s": up, "gc_alloc": s["gc_alloc"],
                      "gc_heap_est": s["gc_heap_est"], "idf_free": s["idf_free"],
                      "idf_largest": s["idf_largest"], "idf_min_free": s["idf_min_free"]})
        log.info("mem", "a los %d min: gc vivo %d, montón ~%d | idf %d, bloque %d, mín %d",
                 t // 60, s["gc_alloc"], s["gc_heap_est"], s["idf_free"],
                 s["idf_largest"], s["idf_min_free"])


def watch():
    """¿Creció el montón? Ya, sin esperar a check() (tlstest, envío en vivo)."""
    _watch_growth(snapshot(False))


def check():
    """Llamar cada config.MEM_CHECK_S."""
    global _critical, _idf_low
    s = snapshot()
    _watch_growth(s)
    _mark(s)
    # Sobre el libre REAL: gc.mem_free() de la 1.23 cuenta también el bloque de
    # ESP-IDF al que el montón podría crecer (y que WiFi/BLE/TLS necesitan).
    real = s["gc_real_free_est"]
    if real < config.MEM_CRITICAL_BYTES:
        _critical += 1
        log.error("mem", "crítica: gc libre real %d (%d/%d)", real, _critical,
                  config.MEM_CRITICAL_CHECKS)
        if _critical >= config.MEM_CRITICAL_CHECKS:
            restart("mem_low")
    else:
        _critical = 0
        if real < config.MEM_WARN_BYTES:
            log.warn("mem", "baja: gc libre real %d", real)
    low = s["idf_free"] < config.IDF_WARN_BYTES
    if low != _idf_low:   # solo al cruzar el umbral
        _idf_low = low
        (log.warn if low else log.info)("mem", "ESP-IDF %s: libre %d, bloque %d",
                                        "bajo" if low else "recuperado",
                                        s["idf_free"], s["idf_largest"])
    return s
