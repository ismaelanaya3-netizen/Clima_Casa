# jump.py — Detección de saltos bruscos entre lecturas consecutivas (lógica pura).
#
# Una lectura que se aleja más de `max_c100` de la última ACEPTADA se marca
# sospechosa y no se usa (ni como valor nuevo en /api/latest ni en el promedio
# de 5 min). Un nivel nuevo se acepta solo si se repite `confirm` lecturas
# seguidas y esas lecturas son COHERENTES entre sí (todas a ≤ coh_c100 de la
# primera candidata): un cambio real y sostenido (lluvia, sol) entra con un
# retraso de confirm × intervalo; valores erráticos no llegan a confirmarse.
# Si vuelve cerca del valor aceptado, el salto era un pico.
#
# Un nivel nuevo fuera del rango plausible del canal (lo..hi en c100;
# config.PLAUSIBLE_C o el editado en el dashboard) nunca se confirma: la
# lectura se rechaza y la cuenta vuelve a cero. Un fallo del sensor entre las
# lecturas de confirmación (fault, fuera de rango, SPI) también la reinicia:
# eso lo hace el llamador poniendo candidato None y cuenta 0.
#
# SIN REFERENCIA (al arrancar sin un registro guardado de hace <30 min, o tras
# `reset_ms` sin lecturas aceptadas) la primera lectura no entra sola: se
# exigen `confirm` lecturas coherentes y plausibles, igual que un nivel nuevo.
# Si NUNCA hubo un valor aceptado (almacenamiento vacío, sin precarga) no es un
# salto: el llamador no suma `jumps` ni marca `suspect`; el canal queda
# «confirming». Una referencia vieja (> reset_ms) sí cuenta como salto.
#
# Es una función (no un objeto por sensor) para no gastar memoria: el estado
# vive en el sensor (valor aceptado, su hora, candidato y cuenta).


def has_ref(ok, ok_ms, now_ms, reset_ms=300000):
    """¿Hay un valor aceptado reciente contra el cual medir un salto?"""
    return ok is not None and now_ms - ok_ms <= reset_ms


def check(ok, ok_ms, cand, n, v, now_ms, max_c100, confirm=3, reset_ms=300000,
          coh_c100=50, lo=None, hi=None):
    """→ (aceptada, candidato, cuenta). Si aceptada, el llamador guarda v como
    nuevo valor aceptado y pone candidato None y cuenta 0 (ya devueltos así).
    ok None, o más viejo que reset_ms, = sin referencia."""
    if not max_c100:
        return True, None, 0
    if has_ref(ok, ok_ms, now_ms, reset_ms) and abs(v - ok) <= max_c100:
        return True, None, 0
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        return False, None, 0          # no plausible: no cuenta para confirmar
    if cand is not None and abs(v - cand) <= coh_c100:
        n += 1
    else:
        cand, n = v, 1                 # la primera candidata fija el nivel
    if n >= confirm:
        return True, None, 0
    return False, cand, n


def c100_range(c):
    """Rango plausible de un canal (core.channels.Channel) en c100, o (None, None)."""
    if c is None:
        return None, None
    lo, hi = c.t_min, c.t_max
    return (int(lo * 100) if lo is not None else None,
            int(hi * 100) if hi is not None else None)
