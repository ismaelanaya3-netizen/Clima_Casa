# capture.py — Capturas BLE por sensor y por minuto (lógica pura).
#
# Para saber si se pierden anuncios por la radio (coexistencia con WiFi,
# ventana de escaneo, RSSI) o por memoria. Por cada minuto se guarda:
#   all      anuncios vistos de CUALQUIER dispositivo (mide cuánto escucha la radio)
#   bthome   anuncios BTHome (todos los sensores, con repetidos)
#   idf_min  ESP-IDF libre mínimo muestreado en ese minuto
#   por MAC  [anuncios capturados (con repetidos), hueco máximo entre dos (s)]
# Si en los minutos con poca memoria también baja "all", la memoria influye; si
# "all" se mantiene y solo bajan los sensores lejanos, es radio/RSSI.
#
# Se guardan los últimos `keep` minutos cerrados (más el minuto en curso).


class PerMinute:
    def __init__(self, keep=15):
        self.keep = keep
        self.rows = []           # [minuto, all, bthome, idf_min, {mac: [n, gap_max_ms]}]
        self._cur = None
        self._base = (0, 0)      # contadores totales al empezar el minuto
        self._last = {}          # mac → ms de la última captura (para los huecos)

    def tick(self, minute, adverts_total, bthome_total, idf_free=None):
        """Llamar cada pocos segundos. minute = epoch // 60 (o minutos de uptime)."""
        c = self._cur
        if c is not None and minute != c[0]:
            c[1] = adverts_total - self._base[0]
            c[2] = bthome_total - self._base[1]
            self.rows.append(c)
            if len(self.rows) > self.keep:
                self.rows.pop(0)
            c = None
        if c is None:
            c = self._cur = [minute, 0, 0, None, {}]
            self._base = (adverts_total, bthome_total)
        if idf_free is not None and (c[3] is None or idf_free < c[3]):
            c[3] = idf_free

    def seen(self, mac, now_ms):
        """Un anuncio BTHome capturado de `mac` (bytes)."""
        c = self._cur
        last = self._last.get(mac)
        self._last[mac] = now_ms
        if c is None:
            return
        e = c[4].get(mac)
        if e is None:
            e = c[4][mac] = [0, 0]
        e[0] += 1
        if last is not None and now_ms - last > e[1]:
            e[1] = now_ms - last

    def forget(self, keep_macs):
        """Olvida el último visto de MAC que ya no interesan (memoria acotada)."""
        for mac in [m for m in self._last if m not in keep_macs]:
            del self._last[mac]

    def last_row(self):
        return self.rows[-1] if self.rows else None

    def as_list(self, name_of, label_of):
        """[{t, all, bthome, idf_min, sensors: {nombre: [n, hueco_max_s]}}], del más viejo al más nuevo."""
        out = []
        for m, a, b, i, per in self.rows:
            out.append({"t": label_of(m), "all": a, "bthome": b, "idf_min": i,
                        "sensors": {name_of(mac): [e[0], e[1] // 1000] for mac, e in per.items()}})
        return out
