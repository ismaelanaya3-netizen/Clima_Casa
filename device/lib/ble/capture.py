# capture.py — Capturas BLE por sensor y por minuto (lógica pura).
#
# Para saber si se pierden anuncios por la radio (ventana de escaneo,
# coexistencia con WiFi, RSSI) o por memoria. Por cada minuto se guarda:
#   all      anuncios vistos de CUALQUIER dispositivo (mide cuánto escucha la radio)
#   bthome   anuncios BTHome (todos los sensores, con repetidos)
#   idf_min  ESP-IDF libre mínimo muestreado en ese minuto (−1 = sin dato)
#   por ranura: [anuncios capturados (con repetidos), hueco máximo entre dos (ms)]
# Ranura = posición del canal BLE en config.CHANNELS; la última ("otros") junta
# los BTHome sin canal asignado.
#
# MEMORIA FIJA: todo vive en un array('l') reservado al crear el objeto (keep
# minutos × (4 + 2 × ranuras) enteros de 4 B). Con 10 minutos y 8 ranuras son
# 800 B que no crecen; la versión anterior (listas y dicts por minuto) llegaba a
# ~4 KB del montón de Python al llenarse.
from array import array

_HDR = 4    # minuto, all, bthome, idf_min


class PerMinute:
    def __init__(self, keep, n_slots):
        self.keep = keep
        self.n = n_slots + 1                  # + "otros"
        self.w = _HDR + 2 * self.n
        self.data = array("l", [0] * (keep * self.w))
        self.cur = array("l", [0] * self.w)
        self.count = 0                        # filas cerradas guardadas (≤ keep)
        self._next = 0                        # próxima fila a escribir
        self._open = False
        self._base_a = 0
        self._base_b = 0
        self._last = [None] * self.n          # ms de la última captura por ranura

    def tick(self, minute, adverts_total, bthome_total, idf_free=None):
        """Llamar cada pocos segundos. minute = epoch // 60 (o negativo sin hora)."""
        c = self.cur
        if self._open and minute != c[0]:
            c[1] = adverts_total - self._base_a
            c[2] = bthome_total - self._base_b
            o = self._next * self.w
            self.data[o:o + self.w] = c
            self._next = (self._next + 1) % self.keep
            if self.count < self.keep:
                self.count += 1
            self._open = False
        if not self._open:
            for i in range(self.w):
                c[i] = 0
            c[0] = minute
            c[3] = -1
            self._base_a = adverts_total
            self._base_b = bthome_total
            self._open = True
        if idf_free is not None and (c[3] < 0 or idf_free < c[3]):
            c[3] = idf_free

    def seen(self, slot, now_ms):
        """Un anuncio BTHome capturado en la ranura `slot` (None/fuera = "otros")."""
        if slot is None or slot < 0 or slot >= self.n - 1:
            slot = self.n - 1
        last = self._last[slot]
        self._last[slot] = now_ms
        if not self._open:
            return
        o = _HDR + 2 * slot
        c = self.cur
        c[o] += 1
        if last is not None:
            gap = now_ms - last
            if gap > c[o + 1]:
                c[o + 1] = gap if gap < 0x7FFFFFFF else 0x7FFFFFFF

    def rows(self):
        """Filas cerradas, de la más vieja a la más nueva:
        (minuto, all, bthome, idf_min | None, [(anuncios, hueco_max_s), …])."""
        start = (self._next - self.count) % self.keep
        for k in range(self.count):
            o = ((start + k) % self.keep) * self.w
            d = self.data
            per = [(d[o + _HDR + 2 * i], d[o + _HDR + 2 * i + 1] // 1000) for i in range(self.n)]
            yield d[o], d[o + 1], d[o + 2], (d[o + 3] if d[o + 3] >= 0 else None), per

    def last_row(self):
        r = None
        for r in self.rows():
            pass
        return r
