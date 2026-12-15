# history.py — Serie de 5 min para /api/history (lógica pura, igual en CPython).
#
# Lee los registros de storage uno por uno (Store.iter_range) y produce el JSON
# por partes: nunca hay más de un registro y una fila en RAM. Con step > 300
# promedia los registros de cada intervalo (alineado al reloj UTC).
#
# Respuesta:
#   {"v":1, "from":…, "to":…, "step":300, "tz_offset_s":-18000,
#    "cols":["hab_principal.t","hab_principal.h","rtd_exterior.t"],
#    "rows":[[1765684800, 27.84, 61.5, 24.1], …]}
# - ts de cada fila = INICIO del intervalo (epoch Unix UTC).
# - Solo hay filas para intervalos con registro; un hueco en el tiempo = sin
#   datos guardados (gateway apagado o sin hora).
# - null = canal sin dato en ese intervalo.
# - Los valores llevan la calibración vigente CUANDO se guardaron.
from core import aggregate
from storage import record

_T, _H, _R = 0, 1, 2      # origen de cada columna: T BLE, H BLE, T PT100


def columns(channels, ids=None):
    """[(nombre, origen, índice)] de los canales pedidos (None = todos, en el
    orden de config.CHANNELS). ValueError si un id no existe."""
    ble, rtd = aggregate.layout(channels)
    pos = {}
    for i, c in enumerate(ble):
        pos[c.id] = ((c.id + ".t", _T, i), (c.id + ".h", _H, i))
    for j, c in enumerate(rtd):
        pos[c.id] = ((c.id + ".t", _R, j),)
    if ids is None:
        ids = [c.id for c in channels.items]
    cols = []
    for cid in ids:
        if cid not in pos:
            raise ValueError("canal desconocido: %s" % cid)
        cols.extend(pos[cid])
    return cols


def rows(recs, n_ble, n_rtd, cols, step):
    """(ts_intervalo, [c100 | p100 | None por columna]) por cada intervalo."""
    n = len(cols)
    bucket = None
    sums = [0] * n
    cnt = [0] * n
    for rec in recs:
        ts, tb, hb, tr = record.unpack(rec, n_ble, n_rtd)
        b = ts - ts % step
        if bucket is not None and b != bucket:
            yield bucket, [aggregate._avg(sums[k], cnt[k]) for k in range(n)]
            for k in range(n):
                sums[k] = cnt[k] = 0
        bucket = b
        for k in range(n):
            src, i = cols[k][1], cols[k][2]
            v = tb[i] if src == _T else (hb[i] if src == _H else tr[i])
            if v is not None:
                sums[k] += v
                cnt[k] += 1
    if bucket is not None:
        yield bucket, [aggregate._avg(sums[k], cnt[k]) for k in range(n)]


def _fmt(v, src):
    if v is None:
        return "null"
    if src == _H:
        return "%.1f" % (v / 100)
    return "%.2f" % (v / 100)


def stream(recs, n_ble, n_rtd, cols, frm, to, step, tz_offset_s):
    """Trozos de texto JSON de la respuesta completa."""
    yield '{"v":1,"from":%d,"to":%d,"step":%d,"tz_offset_s":%d,"cols":[%s],"rows":[' % (
        frm, to, step, tz_offset_s, ",".join('"%s"' % c[0] for c in cols))
    first = True
    for ts, vals in rows(recs, n_ble, n_rtd, cols, step):
        parts = [str(ts)]
        for k in range(len(cols)):
            parts.append(_fmt(vals[k], cols[k][1]))
        yield ("[" if first else ",[") + ",".join(parts) + "]"
        first = False
    yield "]}"


def parse_args(q, now, last_ts, max_days, base_step):
    """Valida la query de /api/history. → (ids | None, frm, to, step).
    ValueError con un texto para el cliente si algo no sirve."""
    def num(k, default):
        v = q.get(k)
        if v is None or v == "":
            return default
        try:
            return int(v)
        except ValueError:
            raise ValueError("%s: se espera un entero" % k)

    to = num("to", now or last_ts or 0)
    if not to:
        raise ValueError("sin hora válida ni registros: indique to=")
    frm = num("from", to - 86400)
    if frm > to:
        raise ValueError("from es posterior a to")
    lim = max_days * 86400
    if to - frm > lim:
        frm = to - lim                 # se recorta (la respuesta trae el from real)
    step = num("step", base_step)
    if step < base_step:
        step = base_step
    if step % base_step:
        step += base_step - step % base_step
    if step > 86400:
        step = 86400
    ch = q.get("ch")
    ids = [x for x in ch.split(",") if x] if ch else None
    return ids, frm, to, step
