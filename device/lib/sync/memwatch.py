# memwatch.py — Memoria durante una conexión TLS (0.7.3): la usan tlstest y el
# envío en vivo (sync/live.py).
#
# Por qué no basta gc.mem_free(): en la 1.23 suma el bloque mayor de ESP-IDF (lo
# que el montón PODRÍA crecer) y cuenta la basura aún no recolectada. La métrica
# vieja (gc_free_min = mem_free − bloque, 0.7.1–0.7.2) restaba dos lecturas de
# momentos distintos y contaba basura (entre otras, las listas del propio
# muestreo cada 20 ms). Ahora:
#   gc_cap          capacidad del montón (vivo + libre real), medida en reposo:
#                   el bloque de ESP-IDF se lee antes y después de mem_free() y se
#                   repite si cambió entre medio.
#   gc_alloc_max    lo máximo asignado SIN recolectar (incluye basura).
#   gc_live_max     lo máximo VIVO: un gc.collect() cada ~100 ms y en cada cambio
#                   de fase.
#   gc_headroom_min = gc_cap − gc_live_max: lo que de verdad le queda a Python.
# La basura no hace crecer el montón (la 1.23 crece solo si una asignación falla
# TRAS recolectar), así que lo que decide es el margen VIVO.
#   gc_grew         veces que el montón CRECIÓ de verdad durante la medición. Desde
#                   0.7.5 sin falsos positivos (0.7.4 contó 35 con 1 real): cuenta
#                   si lo asignado supera gc_cap (seguro), si el montón estimado
#                   sube ≥ 16 KB respecto del inicio en 2 muestras recolectadas
#                   seguidas (una zona nueva mide ≥ 16 KB; el ruido de leer el
#                   bloque de ESP-IDF en otro momento, no dos veces), o si
#                   health.growths subió. Se toma el mayor de los tres.
#   idf_pre_hs_min  ESP-IDF libre justo ANTES de cada handshake (0.7.4): una
#                   asignación de mbedTLS que falla se deshace en el acto y el
#                   mínimo muestreado no la ve; esto dice con cuánto se entró.
# Fases (consumo por fase, recolectando entre fases):
#   0 contexto + CA · 1 conexión + handshake · 2 petición + respuesta
import asyncio
import gc

from system import health

IDF_MS = 20                 # muestreo de ESP-IDF
GC_EVERY = 5                # recolectar cada 5 muestras (~100 ms)
PHASES = ("ctx", "handshake", "response")
GROW_B = 16384              # salto del montón estimado que cuenta como crecimiento
GROW_HITS = 2               # … en tantas muestras recolectadas SEGUIDAS


def cap():
    """Capacidad del montón de Python (vivo + libre real) tras recolectar."""
    gc.collect()
    b2 = 0
    for _ in range(5):
        b1 = health.idf()[1]
        f = gc.mem_free()
        a = gc.mem_alloc()
        b2 = health.idf()[1]
        if b1 == b2:
            break
    return a + (f - b2 if f > b2 else 0)


class Watch:
    def __init__(self):
        self.cap = cap()
        f, b, _ = health.idf()
        a = gc.mem_alloc()
        self.idf_min, self.big_min = f, b
        self.alloc_max = self.live_max = a
        self.gc_free_min = gc.mem_free() - b     # métrica vieja, para comparar
        self.ph = -1
        n = len(PHASES)
        self.ph_gc0, self.ph_gc = [0] * n, [0] * n       # vivo al empezar / pico vivo
        self.ph_idf0, self.ph_idf = [0] * n, [0] * n     # ESP-IDF al empezar / mínimo
        self.grew = 0
        self._grown = False
        self._hits = 0
        self.g0 = health.growths
        self.est0 = self.cap                    # montón estimado al empezar (lectura estable)
        self.pre_hs = None                  # mínimo de ESP-IDF libre antes de un handshake
        self.pre_big = None
        self._stop = False
        self._task = None
        self._k = 0

    # ---------------------------------------------------------------- muestreo

    def sample(self, collect=False):
        a = gc.mem_alloc()
        if a > self.alloc_max:
            self.alloc_max = a
        f, b, _ = health.idf()
        if f < self.idf_min:
            self.idf_min = f
        if b < self.big_min:
            self.big_min = b
        g = gc.mem_free() - b
        if g < self.gc_free_min:
            self.gc_free_min = g
        grown = a > self.cap                 # asignado > capacidad: creció seguro
        if collect and health.idf()[1] == b:
            # montón estimado (solo si el bloque no cambió entre las dos lecturas:
            # gc.mem_free() suma el bloque de ESP-IDF de SU momento)
            self._hits = self._hits + 1 if a + g >= self.est0 + GROW_B else 0
        if self._hits >= GROW_HITS:
            grown = True
        if grown and not self._grown:
            self.grew += 1
        self._grown = grown
        p = self.ph
        if p >= 0 and f < self.ph_idf[p]:
            self.ph_idf[p] = f
        if collect:
            gc.collect()
            a = gc.mem_alloc()
            if a > self.live_max:
                self.live_max = a
            if p >= 0 and a > self.ph_gc[p]:
                self.ph_gc[p] = a

    def phase(self, i):
        """Cierra la fase en curso (recolecta y mide) y abre la fase i (-1 = ninguna)."""
        self.sample(True)
        self.ph = i
        if i >= 0:
            a = gc.mem_alloc()
            f = health.idf()[0]
            self.ph_gc0[i] = self.ph_gc[i] = a
            self.ph_idf0[i] = self.ph_idf[i] = f

    def pre_handshake(self):
        """Recolecta y mide ESP-IDF justo antes de un handshake → (libre, bloque)."""
        self.sample(True)
        f, b, _ = health.idf()
        if self.pre_hs is None or f < self.pre_hs:
            self.pre_hs = f
        if self.pre_big is None or b < self.pre_big:
            self.pre_big = b
        return f, b

    def grown(self):
        """Crecimientos reales vistos (el mayor de memwatch y health.growths)."""
        return max(self.grew, health.growths - self.g0)

    async def _run(self):
        while not self._stop:
            self._k += 1
            self.sample(self._k % GC_EVERY == 0)
            await asyncio.sleep_ms(IDF_MS)

    def start(self):
        self._task = asyncio.create_task(self._run())

    async def stop(self):
        self._stop = True
        if self._task is not None:
            try:
                await self._task
            except Exception:  # noqa: BLE001 — cancelada con el envío
                pass
            self._task = None
        self.phase(-1)

    # ---------------------------------------------------------------- resultado

    def phase_gc(self):
        """Python VIVO que sumó cada fase (pico − inicio), en B."""
        return [self.ph_gc[i] - self.ph_gc0[i] for i in range(len(PHASES))]

    def phase_idf(self):
        """ESP-IDF que consumió cada fase (inicio − mínimo), en B."""
        return [self.ph_idf0[i] - self.ph_idf[i] for i in range(len(PHASES))]

    def result(self):
        return {"gc_cap": self.cap, "gc_alloc_max": self.alloc_max,
                "gc_live_max": self.live_max, "gc_headroom_min": self.cap - self.live_max,
                "gc_free_min": self.gc_free_min, "gc_grew": self.grown(),
                "idf_pre_hs_min": self.pre_hs, "idf_pre_hs_big_min": self.pre_big,
                "idf_free_min": self.idf_min,
                "idf_largest_min": self.big_min, "phase_gc": self.phase_gc(),
                "phase_idf": self.phase_idf()}
