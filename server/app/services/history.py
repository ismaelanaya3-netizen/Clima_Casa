"""Consultas de historial, con el mismo formato que /api/history del ESP32."""

STEP_S = 300
MAX_STEP_S = 86400
DEFAULT_SPAN_S = 86400
MAX_ROWS = 10000        # ~34 días a paso de 5 min; un rango mayor se recorta


class QueryError(ValueError):
    pass


def columns(channels, only=None):
    """[(id, campo)] en el orden del ESP32; las PT100 no tienen humedad."""
    known = {c["id"]: c["kind"] for c in (channels or {}).get("list", [])}
    ids = only or list(known)
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise QueryError("canal desconocido: " + ", ".join(unknown))
    return [(i, field) for i in ids for field in (("t", "h") if known[i] == "ble" else ("t",))]


def query(db, channels, now, only=None, start=None, end=None, step=None):
    step = min(max(step or STEP_S, STEP_S), MAX_STEP_S)
    step = -(-step // STEP_S) * STEP_S                  # hacia arriba, múltiplo de 5 min
    end = int(now) if end is None else end
    start = end - DEFAULT_SPAN_S if start is None else start
    if start > end:
        raise QueryError("from es mayor que to")
    start = max(start, end - MAX_ROWS * step)
    cols = columns(channels, only)
    index = {col: i + 1 for i, col in enumerate(cols)}
    ids = list(dict.fromkeys(i for i, _ in cols))
    rows = {}
    if ids:
        with db.connect() as con:
            found = con.execute(
                "SELECT ts / ? * ?, channel_id, ROUND(AVG(t), 2), ROUND(AVG(h), 1) FROM readings "
                f"WHERE ts BETWEEN ? AND ? AND channel_id IN ({','.join('?' * len(ids))}) "
                "GROUP BY 1, 2 ORDER BY 1", (step, step, start, end, *ids))
            for ts, channel, t, h in found:
                row = rows.setdefault(ts, [ts] + [None] * len(cols))
                for field, value in (("t", t), ("h", h)):
                    if (channel, field) in index:
                        row[index[channel, field]] = value
    return {"v": 1, "from": start, "to": end, "step": step,
            "tz_offset_s": (channels or {}).get("tz_offset_s"),
            "cols": [f"{i}.{field}" for i, field in cols], "rows": list(rows.values())}
