# mem.py — Memoria: gc periódico, mínimos y reinicio controlado.
#
# Dos montones distintos en MicroPython 1.22 para ESP32:
#   - el de Python (gc.mem_free / gc.mem_alloc), que puede crecer pidiendo
#     bloques al de ESP-IDF;
#   - el de ESP-IDF (esp32.idf_heap_info), donde reservan NimBLE, WiFi y TLS
#     (mbedTLS). Para TLS importa el BLOQUE CONTIGUO más grande.
import gc

import config
from system import log, reset

try:
    import esp32
except ImportError:  # CPython
    esp32 = None

stages = []         # [(etapa, gc_free, idf_free, idf_largest, gc_total)] al arrancar
min_gc_free = None
_critical = 0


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


def snapshot():
    global min_gc_free
    gc.collect()
    f = gc.mem_free()
    if min_gc_free is None or f < min_gc_free:
        min_gc_free = f
    i_free, i_big, i_min = idf()
    a = gc.mem_alloc()
    # gc_total crece si MicroPython amplía su montón tomando memoria de ESP-IDF.
    return {"gc_free": f, "gc_alloc": a, "gc_total": f + a, "gc_min_free": min_gc_free,
            "idf_free": i_free, "idf_largest": i_big, "idf_min_free": i_min}


def stage(name):
    s = snapshot()
    stages.append((name, s["gc_free"], s["idf_free"], s["idf_largest"], s["gc_total"]))
    log.info("mem", "tras %-8s gc %6d/%6d | idf %6d, bloque %6d",
             name, s["gc_free"], s["gc_total"], s["idf_free"], s["idf_largest"])


def check():
    """Llamar cada config.MEM_CHECK_S."""
    global _critical
    s = snapshot()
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
    return s
