# store.py — Registros de 5 min en flash: un archivo por día UTC.
#
#   /data/AAAAMM/DD.bin  cabecera de 8 B + registros de storage.record
#                        (una subcarpeta por mes: con 730 días, un solo
#                        os.listdir de 730 nombres ocuparía ~23 KB de heap)
#                        cabecera: b"CCR1", n_ble (1 B), n_rtd (1 B), tamaño (2 B LE)
#   /data/cursor         epoch Unix del último registro ENVIADO (fase 5)
#
# La cola de envío no es un archivo aparte: son los registros con ts > cursor.
# Así, si un envío falla o el WDT corta el modo envío, los datos siguen ahí
# para el ciclo siguiente.
#
# Escritura: cada registro se agrega con open("ab") + write + close (LittleFS
# confirma el archivo al cerrar; un corte de energía pierde como mucho el
# registro en curso). Retención: config.STORE_DAYS días; además se borran los
# días más viejos si el espacio libre baja del mínimo: el menor entre
# config.STORE_MIN_FREE_KB y el 25 % del VFS (la 1.23 trae un VFS fijo de 2 MB;
# con 1 MB libre de piso quedaría la mitad para datos).
#
# Espacio: un día son 288 registros de 29 B (~8,2 KB), pero LittleFS asigna
# bloques de 4 KB → 3 bloques = 12 KB/día. 730 días ≈ 8,8 MB: no caben en el
# VFS fijo de 2 MB de la 1.23; ahí manda el piso libre (~95–100 días).
#
# Sin hardware ni asyncio: lo usan el modo normal, el modo envío y las pruebas.
import os
import struct

from core import timeutil
from storage import record

MAGIC = b"CCR1"
HDR = 8


def _exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def _size(path):
    return os.stat(path)[6]


def _day(name):
    """'AAAAMM/DD.bin' -> AAAAMMDD (int)."""
    return int(name[:6] + name[7:9])


def _name(day):
    """AAAAMMDD (int) -> 'AAAAMM/DD.bin'."""
    s = "%08d" % day
    return s[:6] + "/" + s[6:] + ".bin"


class Store:
    def __init__(self, root, n_ble, n_rtd, days, min_free_kb=1024):
        self.root = root
        self.n_ble = n_ble
        self.n_rtd = n_rtd
        self.days = days
        if not _exists(root):
            os.mkdir(root)
        self.vfs = self.vfs_bytes()
        self.min_free = min_free_kb * 1024
        if self.vfs:                         # piso adaptado: ≤ 25 % del VFS
            self.min_free = min(self.min_free, self.vfs // 4)
        self.rec = record.size(n_ble, n_rtd)
        self.header = MAGIC + bytes((n_ble, n_rtd)) + struct.pack("<H", self.rec)
        self.last_ts = None      # ts del último registro guardado (se carga al usarlo)
        self.written = 0
        self.skipped = 0
        self.pruned = 0

    # ------------------------------------------------------------ archivos

    def _path(self, name):
        return self.root + "/" + name

    def months(self):
        out = [m for m in os.listdir(self.root) if len(m) == 6 and m.isdigit()]
        out.sort()
        return out

    def files(self):
        """Archivos de días ('AAAAMM/DD.bin'), del más viejo al más nuevo."""
        out = []
        for m in self.months():
            days = [n for n in os.listdir(self._path(m))
                    if len(n) == 6 and n.endswith(".bin") and n[:2].isdigit()]
            days.sort()
            for n in days:
                out.append(m + "/" + n)
        return out

    def _count(self, name):
        """Registros completos del archivo (−1 si la cabecera no coincide)."""
        p = self._path(name)
        with open(p, "rb") as f:
            if f.read(HDR) != self.header:
                return -1
        return (_size(p) - HDR) // self.rec

    def _read_at(self, name, i):
        with open(self._path(name), "rb") as f:
            f.seek(HDR + i * self.rec)
            return f.read(self.rec)

    def vfs_bytes(self):
        """Tamaño total del sistema de archivos (None si no se sabe)."""
        try:
            s = os.statvfs(self.root)
            return s[0] * s[2]
        except (OSError, AttributeError):
            return None

    def free_bytes(self):
        try:
            s = os.statvfs(self.root)
            return s[0] * s[3]
        except (OSError, AttributeError):
            return None

    # ------------------------------------------------------------ escritura

    def last(self):
        """Último registro guardado (bytes) o None."""
        for name in reversed(self.files()):
            n = self._count(name)
            if n > 0:
                return self._read_at(name, n - 1)
        return None

    def append(self, rec):
        """Agrega un registro. False si su ts no es posterior al último (se omite)."""
        ts = record.ts_of(rec)
        if self.last_ts is None:
            r = self.last()
            self.last_ts = record.ts_of(r) if r else 0
        if ts <= self.last_ts:
            self.skipped += 1
            return False
        name = _name(timeutil.yyyymmdd(ts))
        p = self._path(name)
        new = not _exists(p)
        if new and not _exists(self._path(name[:6])):
            os.mkdir(self._path(name[:6]))
        if not new and (self._count(name) < 0 or (_size(p) - HDR) % self.rec):
            # Cabecera distinta (cambió config.CHANNELS) o cola cortada: se aparta.
            os.rename(p, p + ".old")
            new = True
        with open(p, "ab") as f:
            if new:
                f.write(self.header)
            f.write(rec)
        self.last_ts = ts
        self.written += 1
        if new:
            self.prune(ts)
        return True

    def prune(self, now_ts):
        """Borra días fuera de la retención y, si falta espacio, los más viejos."""
        limit = timeutil.yyyymmdd(now_ts - self.days * 86400)
        names = self.files()
        for name in names[:-1]:            # nunca el día en curso
            if _day(name) < limit:
                self._remove(name)
        names = self.files()
        while len(names) > 1:
            free = self.free_bytes()
            if free is None or free >= self.min_free:
                break
            self._remove(names.pop(0))

    def _remove(self, name):
        os.remove(self._path(name))
        self.pruned += 1
        d = self._path(name[:6])
        try:
            left = os.listdir(d)
            if any(n.endswith(".bin") for n in left):
                return                       # quedan días de ese mes
            for n in left:                   # restos (.old) del mes que se va
                os.remove(d + "/" + n)
            os.rmdir(d)
        except OSError:
            pass

    # ------------------------------------------------------------ lectura

    def _first_after(self, name, n, after_ts):
        """Índice del primer registro con ts > after_ts (búsqueda binaria)."""
        lo, hi = 0, n
        with open(self._path(name), "rb") as f:
            while lo < hi:
                mid = (lo + hi) // 2
                f.seek(HDR + mid * self.rec)
                if record.ts_of(f.read(4)) <= after_ts:
                    lo = mid + 1
                else:
                    hi = mid
        return lo

    def _span(self, after_ts):
        """[(archivo, desde, n)] de los registros con ts > after_ts."""
        out = []
        day = timeutil.yyyymmdd(after_ts) if after_ts else 0
        for name in self.files():
            if _day(name) < day:
                continue
            n = self._count(name)
            if n <= 0:
                continue
            i = self._first_after(name, n, after_ts) if _day(name) == day else 0
            if i < n:
                out.append((name, i, n))
        return out

    def count_after(self, after_ts):
        return sum(n - i for _name, i, n in self._span(after_ts))

    def read_after(self, after_ts, limit):
        """Hasta `limit` registros (bytes) con ts > after_ts, en orden."""
        out = []
        for name, i, n in self._span(after_ts):
            with open(self._path(name), "rb") as f:
                f.seek(HDR + i * self.rec)
                while i < n and len(out) < limit:
                    out.append(f.read(self.rec))
                    i += 1
            if len(out) >= limit:
                break
        return out

    def iter_after(self, after_ts, limit):
        """Como read_after, pero de a UNO (el envío en vivo recorre el lote dos
        veces: para el Content-Length y para mandarlo, sin tenerlo en RAM)."""
        k = 0
        for name, i, n in self._span(after_ts):
            with open(self._path(name), "rb") as f:
                f.seek(HDR + i * self.rec)
                while i < n and k < limit:
                    r = f.read(self.rec)
                    if len(r) < self.rec:
                        break
                    yield r
                    i += 1
                    k += 1
            if k >= limit:
                return

    def iter_range(self, frm, to):
        """Registros (bytes) con frm <= ts <= to, en orden, de a UNO: nunca se
        carga un archivo completo en RAM (lo usa /api/history por partes)."""
        d0 = timeutil.yyyymmdd(frm)
        d1 = timeutil.yyyymmdd(to)
        for name in self.files():
            day = _day(name)
            if day < d0 or day > d1:
                continue
            n = self._count(name)
            if n <= 0:
                continue
            i = self._first_after(name, n, frm - 1) if day == d0 else 0
            if i >= n:
                continue
            with open(self._path(name), "rb") as f:
                f.seek(HDR + i * self.rec)
                while i < n:
                    r = f.read(self.rec)
                    if len(r) < self.rec:
                        break
                    if record.ts_of(r) > to:
                        return
                    yield r
                    i += 1

    def stats(self):
        names = self.files()
        total = 0
        for name in names:
            c = self._count(name)
            total += c if c > 0 else 0
        r = self.last()
        return {"days": len(names), "records": total, "record_bytes": self.rec,
                "first_day": _day(names[0]) if names else None,
                "last_ts": record.ts_of(r) if r else None,
                "written": self.written, "skipped": self.skipped, "pruned": self.pruned,
                "free_kb": (self.free_bytes() or 0) // 1024,
                "vfs_kb": (self.vfs or 0) // 1024, "min_free_kb": self.min_free // 1024}

    # ------------------------------------------------------------ cursor de envío

    def cursor(self):
        try:
            with open(self._path("cursor")) as f:
                return int(f.read().strip() or 0)
        except (OSError, ValueError):
            return 0

    def set_cursor(self, ts):
        tmp = self._path("cursor.tmp")
        with open(tmp, "w") as f:
            f.write(str(ts))
        try:
            os.remove(self._path("cursor"))
        except OSError:
            pass
        os.rename(tmp, self._path("cursor"))
