# bootview.py — Lectura del registro de arranque (system/bootstate) en texto y
# en el dict de /api/status → "reset". Pequeño (~1 KB): lo cargan bajo demanda
# web/api_status.py, appboot.py y app.py, sin traer system/bootinfo (~4 KB).
from system import bootstate as bs

LEVEL_TEXT = {1: "sin BLE, WiFi a potencia baja, sin modo envío",
              2: "sin BLE ni WiFi"}


def degraded_text():
    """Resumen legible del modo degradado (None si no está activo)."""
    dg = bs.degraded
    if not dg:
        return None
    since = bs.deg_boot.get(dg)
    return "nivel %d (%s) desde el arranque #%s%s; arranque actual #%d" % (
        dg, LEVEL_TEXT.get(dg, "?"), since if since else "?",
        (", nivel 1 desde #%d" % bs.deg_boot[1]) if dg == 2 and 1 in bs.deg_boot else "",
        bs.boot_no)


def _pins(v):
    """Pines de arranque por nombre (mismo orden de bits que system/bootinfo)."""
    if v is None:
        return None
    names = ("gpio12", "gpio0", "gpio2", "gpio4", "gpio15", "gpio5")
    return {n: (v >> (5 - i)) & 1 for i, n in enumerate(names)}


def as_dict():
    dg = bs.degraded
    return {"cause": bs.cause, "idf": bs.idf, "raw": bs.raw, "prev_stage": bs.prev,
            "gpio0": bs.gpio0, "strap": bs.strap,
            "strap_hex": "0x%02x" % bs.strap if bs.strap is not None else None,
            "strap_pins": _pins(bs.strap), "boots": bs.boots, "boot_loop": bs.boot_loop, "degraded": dg,
            "boot_no": bs.boot_no,
            "degraded_since_boot": bs.deg_boot.get(dg) if dg else None,
            "degraded_levels": {str(k): v for k, v in bs.deg_boot.items()} if dg else None,
            "degraded_ts": bs.deg_ts if dg else None,
            "degraded_new": bs.deg_new,
            "degraded_text": degraded_text(),
            "wifi_retries": _wr()}


def _wr():
    from system import rtcstate

    try:
        return int(rtcstate.read().get("wr") or 0)
    except ValueError:
        return 0
