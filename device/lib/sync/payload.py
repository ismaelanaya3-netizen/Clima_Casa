# payload.py — Cuerpo JSON del lote para Apps Script (0.7.4: separado de
# sync/post.py; solo se carga cuando hay datos que mandar).
#   {"token": …, "device": "clima-casa", "fw": …, "cols": [...], "rows": [[ts, …], …]}
# Columnas: <canal>_t y <canal>_h de cada BLE, luego <canal>_t de cada PT100,
# en el orden de config.CHANNELS (el mismo del registro binario).
import json

import config
from storage import record


def cols():
    ble = [c[0] for c in config.CHANNELS if c[2] == "ble"]
    rtd = [c[0] for c in config.CHANNELS if c[2] == "rtd"]
    out = []
    for c in ble:
        out.append(c + "_t")
        out.append(c + "_h")
    for c in rtd:
        out.append(c + "_t")
    return out, len(ble), len(rtd)


def _c100(v):
    if v is None:
        return "null"
    s = "-" if v < 0 else ""
    v = -v if v < 0 else v
    return "%s%d.%02d" % (s, v // 100, v % 100)


def _p100(v):
    return "null" if v is None else "%d.%d" % (v // 100, (v % 100) // 10)


def row(buf, n_ble, n_rtd):
    """Registro binario → '[ts,T,H,…,T]' (str), como lo espera Code.gs."""
    ts, tb, hb, tr = record.unpack(buf, n_ble, n_rtd)
    parts = [str(ts)]
    for i in range(n_ble):
        parts.append(_c100(tb[i]))
        parts.append(_p100(hb[i]))
    for v in tr:
        parts.append(_c100(v))
    return "[" + ",".join(parts) + "]"


def head(tok, names):
    return '{"token":%s,"device":"clima-casa","fw":%s,"cols":%s,"rows":[' % (
        json.dumps(tok), json.dumps(config.FW_VERSION), json.dumps(names))


def scan(store, cursor, limit, n_ble, n_rtd):
    """1.ª pasada: → (filas, bytes de las filas con sus comas, ts del último)."""
    n = size = last = 0
    for r in store.iter_after(cursor, limit):
        size += len(row(r, n_ble, n_rtd)) + (1 if n else 0)
        last = record.ts_of(r)
        n += 1
    return n, size, last
