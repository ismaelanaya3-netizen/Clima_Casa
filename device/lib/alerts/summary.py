# summary.py — Textos de Telegram (fase 5, 0.8.0): alerta, «ya bajó» y el
# resumen de las 7:00 (noche QUIET_START_H–QUIET_END_H) y de las 21:00 (día
# QUIET_END_H–21:00). Lógica pura: build() recibe las filas ya leídas y corre
# igual en CPython (pruebas). text() lee el almacenamiento registro a registro
# (iter_range: nunca un día entero en RAM). 0.8.2: solo se importa en el MODO
# ENVÍO por reinicio (alerts/render.py), nunca en el modo normal.
import config
from core import timeutil

DAYS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def c(c100, sign=False):
    """2784 → "27,8" (con sign: "+27,8")."""
    t = (abs(c100) + 5) // 10           # décimas, redondeo hacia arriba en ,05 (sin float)
    neg = c100 < 0 and t
    return ("-" if neg else ("+" if sign else "")) + "%d,%d" % (t // 10, t % 10)


def hhmm(ts, off):
    return "%02d:%02d" % timeutil.civil(ts, off)[3:5]


def _dur(s):
    h, m = s // 3600, (s % 3600) // 60
    return "%d h %02d min" % (h, m) if h else "%d min" % m


def alert_text(t, since, ts, ext, th, off):
    s = "🔥 Cuna muy caliente: %s °C\n≥ %s °C desde las %s (%s)." % (
        c(t), c(round(th["alert_t_on"] * 100)), hhmm(since, off), _dur(ts - since))
    if ext is not None:
        s += " Exterior: %s °C." % c(ext)
    return s


def down_text(t, peak, peak_ts, since, th, off):
    return "✅ La cuna ya bajó: %s °C (< %s °C).\nPico %s °C a las %s; caliente desde las %s." % (
        c(t), c(round(th["alert_t_off"] * 100)), c(peak), hhmm(peak_ts, off), hhmm(since, off))


def vs_out(d):
    """Diferencia cuna − exterior (c100) → «3,0 °C más fresca que afuera»."""
    if (abs(d) + 5) // 10 == 0:
        return "igual que afuera"
    return "%s °C más %s que afuera" % (c(abs(d)), "caliente" if d > 0 else "fresca")


def bounds(end_ts, off):
    """end_ts: instante de las 7:00 o de las 21:00 locales. → (tipo, desde, hasta
    exclusivo): 7:00 → noche QUIET_START_H–QUIET_END_H; si no → día QUIET_END_H–end."""
    h = timeutil.civil(end_ts, off)[3]
    if h == config.SUMMARY_AT_H[0]:
        return ("noche", end_ts - ((h - config.QUIET_START_H) % 24) * 3600,
                end_ts - ((h - config.QUIET_END_H) % 24) * 3600)
    return "día", end_ts - ((h - config.QUIET_END_H) % 24) * 3600, end_ts


def _weekday(ts, off):
    """0 = lunes … 6 = domingo (aquí y no en core.timeutil, que es residente)."""
    import time

    return time.gmtime(ts + off - timeutil.EPOCH_OFFSET)[6]


def head(kind, frm, to, off, test=False):
    y, mo, d = timeutil.civil(to - 1, off)[:3]
    wd = DAYS[_weekday(to - 1, off)]
    icon = {"noche": "🌙 Noche", "día": "☀️ Día"}.get(kind, "🧪 [PRUEBA] Últimas %d h" % (
        (to - frm) // 3600))
    return "%s %s–%s · %s %d/%02d" % (icon, hhmm(frm, off), hhmm(to, off), wd, d, mo)


def build(title, rows, chans, baby, ext, th, off, sil=(), active=None, missing=(),
          low_bat=(), window_s=300):
    """rows: (ts, [T c100 | None, …]) o (ts, [T…], HR p100 de la cuna | None), T en
    el orden de pos. chans: [(id, nombre, pos,
    t_min, t_max)] (rango plausible en °C, o None). baby/ext: id de la cuna y del
    exterior. sil: [[tipo "a"|"b", ts, t]]. active: (desde, pico c100) o None."""
    st = {}
    on = int(round(th["alert_t_on"] * 100))
    hot = 0
    pk = None                           # (T, ts, exterior en ese registro)
    bpos = epos = None
    for cid, _n, pos, lo, hi in chans:
        if cid == baby:
            bpos = pos
        if cid == ext:
            epos = pos
    hr = None                           # [mín, máx] HR de la cuna (p100)
    for row in rows:
        ts, v = row[0], row[1]
        h = row[2] if len(row) > 2 else None
        if h is not None:
            if hr is None:
                hr = [h, h]
            elif h < hr[0]:
                hr[0] = h
            elif h > hr[1]:
                hr[1] = h
        for cid, _n, pos, lo, hi in chans:
            t = v[pos]
            if t is None or (lo is not None and not lo * 100 <= t <= hi * 100):
                v[pos] = None
                continue
            s = st.get(pos)
            if s is None:
                st[pos] = [1, t, t, t]
            else:
                s[0] += 1
                s[1] += t
                if t < s[2]:
                    s[2] = t
                if t > s[3]:
                    s[3] = t
        t = v[bpos] if bpos is not None else None
        if t is not None:
            if t >= on:
                hot += 1
            if pk is None or t > pk[0]:
                pk = (t, ts, v[epos] if epos is not None else None)
    out = [title]
    for cid, name, pos, _lo, _hi in chans:
        s = st.get(pos)
        if s is None:
            continue
        avg = (2 * s[1] + s[0]) // (2 * s[0])          # redondeo hacia arriba en ,5
        line = "%s%s: %s–%s °C · prom %s" % ("👶 " if cid == baby else "", name, c(s[2]),
                                             c(s[3]), c(avg))
        if cid == baby and hr is not None:
            line += " · HR %d–%d %%" % ((hr[0] + 50) // 100, (hr[1] + 50) // 100)
        out.append(line)
        if cid == baby and pk is not None:
            d = "≥ %s °C: %s · pico %s a las %s" % (c(on), _dur(hot * window_s), c(pk[0]),
                                                     hhmm(pk[1], off))
            if pk[2] is not None:
                d += " (%s)" % vs_out(pk[0] - pk[2])
            out.append("   " + d)
    if not st:
        out.append("Sin datos en este tramo.")
    if sil:
        out.append("🔕 Silenciadas: " + "; ".join(
            "%s %s (%s °C)" % ("alerta" if k == "a" else "ya bajó", hhmm(ts, off), c(t))
            for k, ts, t in sil))
    if active is not None:
        out.append("⚠️ Alerta activa desde las %s (pico %s °C)" % (hhmm(active[0], off),
                                                                 c(active[1])))
    if missing:
        out.append("⚠️ Sin datos: " + ", ".join(missing))
    if low_bat:
        out.append("🪫 Batería baja: " + ", ".join("%s %d %%" % x for x in low_bat))
    return "\n".join(out)


# ---------------------------------------------------------------- tarjeta

def _rows(store, frm, to, n_ble, n_rtd, hpos=None):
    """→ (ts, T de BLE + RTD, HR de la cuna o None). hpos: posición BLE de la cuna."""
    from storage import record

    for r in store.iter_range(frm, to - 1):
        ts, tb, hb, tr = record.unpack(r, n_ble, n_rtd)
        yield ts, tb + tr, hb[hpos] if hpos is not None else None


def text(store, ble, rtd, th, end_ts, test=False, sens=None):
    """El resumen que termina en end_ts (0.8.2: se arma en el MODO ENVÍO, leyendo
    la flash). test: últimas 15 h con «[PRUEBA]» (no toca las silenciadas ni la
    alerta activa). ble, rtd: canales en el orden del registro. sens: lo que dejó
    el modo normal al marcar el resumen, {id: [batería %, ts del último dato]}."""
    from alerts import engine

    off = config.TZ_OFFSET_S
    sens = sens or {}
    if test:
        kind, frm, to = "prueba", end_ts - 15 * 3600, end_ts
    else:
        kind, frm, to = bounds(end_ts, off)
    chans, low = [], []
    for pos, ch in enumerate(ble + rtd):
        if ch.kind == "ble" and ch.mac is None:
            continue                    # sin sensor asignado
        chans.append((ch.id, ch.name, pos, ch.t_min, ch.t_max))
        b = (sens.get(ch.id) or (None,))[0]
        if b is not None and b < th["bat_low"]:
            low.append((ch.name, b))
    sil = engine.silenced(clear=not test)
    e = engine.state()
    active = (e["since"], int(e["peak"] * 100)) if e["on"] and not test else None
    seen = set()
    hpos = None
    for i, ch in enumerate(ble):
        if ch.id == config.BABY_ID:
            hpos = i

    def rows():
        for ts, v, h in _rows(store, frm, to, len(ble), len(rtd), hpos):
            for _i, _n, pos, _a, _b in chans:
                if v[pos] is not None:
                    seen.add(pos)
            yield ts, v, h

    out = build(head(kind, frm, to, off, test), rows(), chans, config.BABY_ID,
                config.EXTERIOR_ID, th, off, sil, active, (), low, config.AGG_WINDOW_S)
    missing = []
    for cid, n, pos, _a, _b in chans:
        if pos not in seen:
            last = (sens.get(cid) or (None, None))[1]
            missing.append("%s (último %s)" % (n, hhmm(last, off)) if last else n)
    if missing:
        out += "\n⚠️ Sin datos: " + ", ".join(missing)
    if active is not None:
        engine.mark_told()
    return out
