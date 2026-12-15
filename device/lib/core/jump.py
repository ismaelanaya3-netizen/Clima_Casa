# jump.py — Detección de saltos bruscos entre lecturas consecutivas (lógica pura).
#
# Una lectura que se aleja más de `max_c100` de la última ACEPTADA se marca
# sospechosa y no se usa (ni como valor nuevo en /api/latest ni en el promedio
# de 5 min). Si el nuevo nivel se repite `confirm` lecturas seguidas (cada una
# a ≤ max_c100 de la candidata anterior) se acepta: un cambio real y sostenido
# (lluvia, sol) entra con un retraso de confirm × intervalo. Si vuelve cerca
# del valor aceptado, el salto era un pico. Tras `reset_ms` sin lecturas
# aceptadas no hay referencia y la siguiente entra.
#
# Es una función (no un objeto por sensor) para no gastar memoria: el estado
# vive en el sensor (valor aceptado, su hora, candidato y cuenta).


def check(ok, ok_ms, cand, n, v, now_ms, max_c100, confirm=3, reset_ms=300000):
    """→ (aceptada, candidato, cuenta). Si aceptada, el llamador guarda v como
    nuevo valor aceptado y pone candidato None y cuenta 0 (ya devueltos así)."""
    if (not max_c100 or ok is None or now_ms - ok_ms > reset_ms
            or abs(v - ok) <= max_c100):
        return True, None, 0
    n = n + 1 if cand is not None and abs(v - cand) <= max_c100 else 1
    if n >= confirm:
        return True, None, 0
    return False, v, n
