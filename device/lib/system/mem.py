# mem.py — Memoria: gc periódico, mínimos, crecimiento del montón y reinicio.
#
# Dos montones en MicroPython 1.22 para ESP32 (sin PSRAM):
#   - el de Python: arranca con 56 KB y CRECE solo si una asignación falla tras
#     recolectar; entonces intenta duplicarse (+56 KB) tomando memoria de
#     ESP-IDF (o el bloque libre mayor completo, si no hay 56 KB). Una zona
#     agregada solo se devuelve si queda totalmente vacía.
#   - el de ESP-IDF: WiFi, NimBLE, lwIP y TLS (mbedTLS) reservan ahí. Para TLS
#     importa el BLOQUE CONTIGUO más grande.
#
# ⚠ gc.mem_free() en 1.22 suma lo que el montón PODRÍA crecer (el bloque mayor
# de ESP-IDF). Por eso se estima el montón real:
#   libre_real ≈ mem_free − bloque_mayor_idf ;  montón ≈ mem_alloc + libre_real
import gc

import config
from core import clock
from system import log, reset

try:
    import esp32
except ImportError:  # CPython
    esp32 = None

stages = []         # [(etapa, gc_free, idf_free, idf_largest, heap_est)] al arrancar
marks = []          # fotos a los config.MEM_MARKS_S segundos
growths = 0         # veces que el montón de Python creció
min_gc_free = None
_last_heap = None
_next_mark = 0
_critical = 0
_idf_low = False


def idf():
    """(libre, bloque_mayor, mínimo_histórico) del heap de datos de ESP-IDF.

    El mínimo es la SUMA de los mínimos de cada región, que pueden haber
    ocurrido en momentos distintos: es una cota inferior (pesimista).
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
    """Detecta saltos del montón de Python (≥ 8 KB) y los registra."""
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


def check():
    """Llamar cada config.MEM_CHECK_S."""
    global _critical, _idf_low
    s = snapshot()
    _watch_growth(s)
    _mark(s)
    if s["gc_free"] < config.MEM_CRITICAL_BYTES:
        _critical += 1
        log.error("mem", "crítica: gc libre %d (%d/%d)", s["gc_free"], _critical,
                  config.MEM_CRITICAL_CHECKS)
        if _critical >= config.MEM_CRITICAL_CHECKS:
            reset.restart("mem_low")
    else:
        _critical = 0
        if s["gc_free"] < config.MEM_WARN_BYTES:
            log.warn("mem", "baja: gc libre %d", s["gc_free"])
    low = s["idf_free"] < config.IDF_WARN_BYTES
    if low != _idf_low:   # solo al cruzar el umbral, para no llenar el log
        _idf_low = low
        fn = log.warn if low else log.info
        fn("mem", "ESP-IDF %s: libre %d, bloque %d", "bajo" if low else "recuperado",
           s["idf_free"], s["idf_largest"])
    return s
