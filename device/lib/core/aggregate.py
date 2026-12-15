# aggregate.py — Promedios de 5 min por canal (lógica pura, igual en CPython).
#
# Cada config.AGG_SAMPLE_S (30 s) se toma una muestra de cada canal: el último
# valor, si tiene menos de config.AGG_FRESH_S (mismo criterio y calibración que
# /api/latest). Las muestras se suman en la ventana en curso, alineada al reloj
# (…:00, :05, :10 UTC). Al cambiar de ventana se cierra la anterior y sale un
# registro (storage.record) con el promedio de cada canal; un canal sin
# muestras queda "sin dato". No se guardan mínimos ni máximos.
#
# Orden de los canales en el registro: primero los BLE y luego las PT100, cada
# grupo en el orden de config.CHANNELS.
from core import timeutil
from storage import record


def layout(channels):
    """→ (canales BLE, canales RTD) en el orden del registro."""
    ble = [c for c in channels.items if c.kind == "ble"]
    rtd = [c for c in channels.items if c.kind == "rtd"]
    return ble, rtd


def _clamp_h(p100):
    return 0 if p100 < 0 else (10000 if p100 > 10000 else p100)


def sample(ble, rtd_chs, table, rtd, now_ms, fresh_ms):
    """Último valor fresco de cada canal → (t_ble, h_ble, t_rtd) (None = sin dato)."""
    t_ble, h_ble, t_rtd = [], [], []
    for c in ble:
        s = table.get(c.mac) if c.mac is not None else None
        t = h = None
        # un valor precargado tras reiniciar (seeded) no vuelve a promediarse
        if s is not None and not s.seeded and now_ms - s.last_value_ms <= fresh_ms:
            if s.temp_c100 is not None and not s.suspect:    # salto brusco: no se guarda
                t = s.temp_c100 + c.t_offset_c100
            if s.hum_p100 is not None:
                h = _clamp_h(s.hum_p100 + c.h_offset_p100)
        t_ble.append(t)
        h_ble.append(h)
    for c in rtd_chs:
        t = None
        if rtd is not None and c.rtd_index is not None and c.rtd_index < len(rtd):
            r = rtd[c.rtd_index]
            if r.valid and not getattr(r, "suspect", False) and now_ms - r.last_ms <= fresh_ms:
                t = r.temp_c100 + c.t_offset_c100
        t_rtd.append(t)
    return t_ble, h_ble, t_rtd


def _avg(s, n):
    if not n:
        return None
    if s >= 0:                       # redondeo al más cercano (mitades lejos del 0)
        return (2 * s + n) // (2 * n)
    return -((-2 * s + n) // (2 * n))


class Aggregator:
    def __init__(self, n_ble, n_rtd, window_s):
        self.n_ble = n_ble
        self.n_rtd = n_rtd
        self.window_s = window_s
        self.window = None      # inicio de la ventana en curso (epoch Unix)
        self.samples = 0        # muestras tomadas en la ventana en curso
        self._reset()

    def _reset(self):
        n = self.n_ble + self.n_rtd
        self.t_sum = [0] * n
        self.t_n = [0] * n
        self.h_sum = [0] * self.n_ble
        self.h_n = [0] * self.n_ble
        self.samples = 0

    def _close(self):
        if not self.samples:
            return None
        nb = self.n_ble
        t = [_avg(self.t_sum[i], self.t_n[i]) for i in range(nb + self.n_rtd)]
        h = [_avg(self.h_sum[i], self.h_n[i]) for i in range(nb)]
        return record.pack(self.window, t[:nb], h, t[nb:])

    def add(self, ts, t_ble, h_ble, t_rtd):
        """Suma una muestra. Si ts ya es de otra ventana, devuelve el registro
        (bytes) de la ventana cerrada; si no, None."""
        w = timeutil.window_start(ts, self.window_s)
        out = None
        if self.window is not None and w != self.window:
            out = self._close()
            self._reset()
        self.window = w
        vals = list(t_ble) + list(t_rtd)
        for i, v in enumerate(vals):
            if v is not None:
                self.t_sum[i] += v
                self.t_n[i] += 1
        for i, v in enumerate(h_ble):
            if v is not None:
                self.h_sum[i] += v
                self.h_n[i] += 1
        self.samples += 1
        return out

    # Ventana en curso ↔ texto, para guardarla en la memoria RTC antes de un
    # reinicio PLANEADO (modo envío) y completarla al volver. Sin ';' ni '='.
    def dump(self):
        if self.window is None or not self.samples:
            return None
        j = lambda v: ",".join(str(x) for x in v)  # noqa: E731
        return "%d/%d/%s/%s/%s/%s" % (self.window, self.samples, j(self.t_sum), j(self.t_n),
                                      j(self.h_sum), j(self.h_n))

    def load(self, text):
        """Restaura lo de dump(). False (y no cambia nada) si no corresponde a
        esta cantidad de canales o está dañado."""
        try:
            p = text.split("/")
            v = [[int(x) for x in q.split(",")] if q else [] for q in p[2:]]
            n = self.n_ble + self.n_rtd
            if len(v) != 4 or [len(x) for x in v] != [n, n, self.n_ble, self.n_ble]:
                return False
            w, smp = int(p[0]), int(p[1])
        except (ValueError, IndexError, AttributeError):
            return False
        self.window, self.samples = w, smp
        self.t_sum, self.t_n, self.h_sum, self.h_n = v
        return True


def seed(ble, table, rec, n_rtd, at_ms):
    """Precarga la tabla BLE con el último registro guardado, para que la página
    no muestre "sin datos" justo después de un reinicio. Los valores del
    registro traen la calibración: se descuenta para no aplicarla dos veces.
    Devuelve cuántos canales se precargaron."""
    _ts, t_ble, h_ble, _t_rtd = record.unpack(rec, len(ble), n_rtd)
    n = 0
    for i, c in enumerate(ble):
        if c.mac is None or t_ble[i] is None:
            continue
        h = h_ble[i] - c.h_offset_p100 if h_ble[i] is not None else None
        if table.seed(c.mac, t_ble[i] - c.t_offset_c100, h, at_ms):
            n += 1
    return n
