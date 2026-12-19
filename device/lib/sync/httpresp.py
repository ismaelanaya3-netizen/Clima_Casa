# httpresp.py — Respuesta HTTP del envío en vivo en búferes FIJOS (0.7.5).
#
# En 0.7.4 la fase de respuesta sumaba hasta 5,3 KB de Python vivo: copia de la
# respuesta a bytes, decode, split por líneas, partition… Aquí, nada de eso:
#   - se lee con readinto() siempre sobre el MISMO bytearray (SYNC_LIVE_RESP_B);
#   - una máquina de estados recorre los bytes (enteros: sin asignar) y saca el
#     código de estado y Location (copiado a un bytearray de SYNC_LIVE_LOC_B);
#     las demás cabeceras y el HTML del 302 se descartan sin crear cadenas;
#   - del cuerpo se guardan hasta SYNC_LIVE_BODY_B bytes (el JSON corto de
#     Code.gs); solo al final se hace UNA copia pequeña para json.loads.
# Con un 3xx se deja de leer en cuanto terminan las cabeceras.
import config

LOC = b"location:"
TE = b"transfer-encoding:"
_ST, _NAME, _LOCV, _SKIP, _BODY = 0, 1, 2, 3, 4


class Resp:
    def __init__(self):
        self.loc = bytearray(config.SYNC_LIVE_LOC_B)
        self.body = bytearray(config.SYNC_LIVE_BODY_B)
        self.reset()

    def reset(self):
        self.status = 0
        self.nloc = self.nbody = 0
        self.chunked = self.loc_cut = False
        self._st = _ST
        self._k = 0
        self._ml = self._mt = True
        self._sp = True

    def headers_done(self):
        return self._st == _BODY

    def feed(self, buf, n):
        """Procesa los primeros n bytes de buf (sin crear objetos)."""
        st, k, ml, mt = self._st, self._k, self._ml, self._mt
        for i in range(n):
            c = buf[i]
            if st == _BODY:
                if self.nbody < len(self.body):
                    self.body[self.nbody] = c
                    self.nbody += 1
            elif st == _ST:                      # "HTTP/1.1 302 …"
                if 9 <= k <= 11 and 48 <= c <= 57:
                    self.status = self.status * 10 + c - 48
                k += 1
                if c == 10:
                    st, k, ml, mt = _NAME, 0, True, True
            elif st == _NAME:                    # nombre de cabecera
                if c == 10:
                    if k == 0:
                        st = _BODY               # línea vacía: fin de cabeceras
                    else:
                        k, ml, mt = 0, True, True
                    continue
                if c == 13:
                    continue
                if 65 <= c <= 90:
                    c |= 0x20                    # minúscula
                ml = ml and k < len(LOC) and LOC[k] == c
                mt = mt and k < len(TE) and TE[k] == c
                k += 1
                if ml and k == len(LOC):
                    st, self._sp = _LOCV, True
                elif mt and k == len(TE):
                    self.chunked = True          # HTTP/1.0: no debería pasar
                    st = _SKIP
                elif not ml and not mt:
                    st = _SKIP
            elif st == _LOCV:                    # valor de Location
                if c == 10:
                    st, k, ml, mt = _NAME, 0, True, True
                elif c == 13 or (self._sp and c == 32):
                    pass
                else:
                    self._sp = False
                    if self.nloc < len(self.loc):
                        self.loc[self.nloc] = c
                        self.nloc += 1
                    else:
                        self.loc_cut = True
            elif c == 10:                        # _SKIP: fin de una línea sin interés
                st, k, ml, mt = _NAME, 0, True, True
        self._st, self._k, self._ml, self._mt = st, k, ml, mt

    def location(self):
        if self.loc_cut:
            raise ValueError("Location > %d B" % len(self.loc))
        return bytes(self.loc[:self.nloc]).decode() if self.nloc else None

    def data(self):
        b = bytes(self.body[:self.nbody])
        return dechunk(b) if self.chunked else b


def dechunk(b):
    out = b""
    while b:
        i = b.find(b"\r\n")
        if i < 0:
            break
        size = int(b[:i].decode().split(";")[0], 16)
        if not size:
            break
        out += b[i + 2:i + 2 + size]
        b = b[i + 4 + size:]
    return out


async def read(r, buf, resp):
    """Lee la respuesta con readinto(buf) hasta EOF (o, en un 3xx, hasta el fin
    de las cabeceras) y la pasa por resp. → bytes leídos."""
    total = 0
    while True:
        try:
            k = await r.readinto(buf)
        except OSError:
            if resp.headers_done():
                break                            # cierre brusco tras la respuesta
            raise
        if k is None:
            continue
        if not k:
            break
        total += k
        resp.feed(buf, k)
        if resp.headers_done() and 300 <= resp.status < 400:
            break                                # el HTML del 302 no interesa
    if not resp.status:
        raise ValueError("respuesta sin línea de estado")
    return total
