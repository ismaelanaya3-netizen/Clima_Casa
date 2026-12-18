# bootinfo.py — Motivo de CADA arranque, anotado lo primero (boot.py, antes de
# WiFi y BLE), contador de arranques y modo degradado ante un ciclo.
#
# machine.reset_cause() de MicroPython 1.22 junta causas distintas: un BROWNOUT
# (caída de tensión) sale como PWRON_RESET y un pánico como HARD_RESET. Por eso
# se lee además el registro de hardware RTC_CNTL_RESET_STATE_REG (bits 0-5 =
# causa de la CPU PRO), que sí distingue el brownout (15). El "hint" con que
# ESP-IDF separa SW / PANIC / TASK_WDT ya está borrado cuando corre Python: se
# deduce de reset_cause() y de la marca why= de los reinicios planeados.
#
# Etapa (RTC sg=): boot → rtd → wifi → ble → web → app (app.py la avanza ANTES
# de cada paso; main.py pone safe / sync). Tras un reinicio, la que quedó
# escrita es donde murió el arranque anterior.
#
# Ciclo: más de LOOP_N arranques NO planeados en LOOP_WINDOW_S → boot_loop y
# modo degradado (RTC dg=): 1 = sin BLE, WiFi a WIFI_TXPOWER_DEGRADED dBm y sin
# modo envío; si el ciclo sigue (más de LOOP_N2 arranques) 2 = también sin
# WiFi (la tarjeta al menos se queda arriba y sigue guardando). dg se borra
# con un despliegue (deploy.py run/deploy) o un corte de energía.
#
# Número de arranque (RTC bc=): cuenta todos los arranques (no los soft reset)
# desde el último despliegue o corte real de energía; las líneas de /events.txt
# y /api/status lo muestran como #N. Cuando el modo degradado SUBE de nivel se
# anota un evento forzado "degraded" con el nivel, el arranque (#N) y la hora
# (RTC d1= / d2= = arranque en que se activó cada nivel, dt= = epoch); app.py
# anota "degraded_ok" tras 2 min arriba EN modo degradado. Así «no se reinició
# más» no se confunde con «se arregló»: sin radios, el disparador sigue ahí.
#
# /events.txt: UNA línea "boot" por arranque; con el contador en ciclo, las
# demás anotaciones se silencian (events.QUIET) y pasados LOOP_QUIET arranques
# solo se escribe uno de cada 10: poca escritura en flash aunque el ciclo dure.
import time

import machine

from system import events, rtcstate

RESET_STATE_REG = 0x3FF48034
LOOP_N = 3
LOOP_N2 = 8
LOOP_WINDOW_S = 120
LOOP_QUIET = 10
_RAW = {1: "POWERON", 3: "SW_SYS", 4: "OWDT", 5: "DEEPSLEEP", 6: "SDIO", 7: "TG0WDT_SYS",
        8: "TG1WDT_SYS", 9: "RTCWDT_SYS", 10: "INTRUSION", 11: "TGWDT_CPU", 12: "SW_CPU",
        13: "RTCWDT_CPU", 14: "EXT_CPU", 15: "RTCWDT_BROWN_OUT", 16: "RTCWDT_RTC"}
# why= que NO cuentan para el ciclo: reinicios planeados normales.
PLANNED_OK = ("deploy", "sync_req", "sync_ok", "sync_fail", "sync_err", "safe_timeout")

cause = None        # machine.reset_cause() en texto (pwron, hard, wdt, soft, deepsleep)
raw = None          # registro de hardware (número)
idf = None          # nombre al estilo esp_reset_reason: POWERON, BROWNOUT, PANIC…
prev = None         # etapa alcanzada por el arranque anterior
gpio0 = None
boots = 0           # arranques no planeados en la ventana
boot_loop = False
degraded = 0        # 0 normal, 1 sin BLE/WiFi baja, 2 sin radios
boot_no = 0         # número de arranque (RTC bc)
deg_boot = {}       # nivel → arranque en que se activó (RTC d1/d2)
deg_ts = None       # epoch Unix en que subió el nivel por última vez (RTC dt)
deg_new = False     # este arranque activó (o subió) el modo degradado


def _cause_name(c):
    for n in ("PWRON_RESET", "HARD_RESET", "WDT_RESET", "DEEPSLEEP_RESET", "SOFT_RESET"):
        if c == getattr(machine, n, None):
            return n[:-6].lower()
    return "?%s" % c


def read_raw():
    try:
        return machine.mem32[RESET_STATE_REG] & 0x3F
    except Exception:  # noqa: BLE001 — CPython / otro chip
        return None


def idf_name(r, c, planned):
    """Equivalente de esp_reset_reason() a partir del registro y de reset_cause()."""
    if r == 1:
        return "POWERON"          # encendido o pin EN (el ESP32 no los distingue)
    if r == 15:
        return "BROWNOUT"
    if r == 5:
        return "DEEPSLEEP"
    if r == 7:
        return "TASK_WDT"
    if r == 8:
        return "INT_WDT"
    if r in (4, 9, 11, 13, 16):
        return "WDT"
    if r in (3, 12, 14):          # reinicio por software: esp_restart()
        if c == "wdt":
            return "TASK_WDT"     # (o INT_WDT: MicroPython los junta)
        return "SW" if planned else "PANIC"
    return "UNKNOWN" if r is None else "R%d" % r


def stage(name):
    """Etapa del arranque en curso (RTC); un reinicio la deja como 'prev'."""
    rtcstate.update(sg=name)


def _int(st, k):
    try:
        return int(st.get(k) or 0)
    except ValueError:
        return 0


def _load_deg(st):
    global degraded, deg_ts, boot_no
    degraded = _int(st, "dg")
    boot_no = _int(st, "bc")
    deg_ts = _int(st, "dt") or None
    deg_boot.clear()
    for lv in (1, 2):
        if _int(st, "d%d" % lv):
            deg_boot[lv] = _int(st, "d%d" % lv)


def record(now=None):
    """boot.py, lo primero. Devuelve el detalle anotado (o None en soft reset)."""
    global cause, raw, idf, prev, gpio0, boots, boot_loop, degraded, boot_no, deg_ts, deg_new
    cause = _cause_name(machine.reset_cause())
    st = rtcstate.read()          # vacío tras un corte real (la RTC se pierde)
    _load_deg(st)
    if cause == "soft":           # Ctrl-D / mpremote: no es un arranque; nada se cuenta
        idf, prev = "SOFT", st.get("sg")
        return None
    boot_no += 1
    raw = read_raw()
    why = st.get("why")
    planned = why is not None
    idf = idf_name(raw, cause, planned)
    prev = st.get("sg")
    try:
        gpio0 = machine.Pin(0, machine.Pin.IN, machine.Pin.PULL_UP).value()
    except Exception:  # noqa: BLE001
        gpio0 = None
    now = int(time.time()) if now is None else now
    try:
        bt, bn = int(st["bt"]), int(st["bn"])
    except (KeyError, ValueError):
        bt, bn = now, 0
    if not 0 <= now - bt <= LOOP_WINDOW_S:
        bt, bn = now, 0
    if why not in PLANNED_OK:
        bn += 1
    boot_loop = bn > LOOP_N
    old = degraded
    if boot_loop:
        degraded = max(degraded, 2 if bn > LOOP_N2 else 1)
    deg_new = degraded > old
    kw = {}
    if deg_new:
        for lv in range(old + 1, degraded + 1):
            deg_boot[lv] = boot_no
            kw["d%d" % lv] = boot_no
        u = now + events._OFF     # epoch Unix; None si la tarjeta aún no tiene hora
        deg_ts = u if u >= 1600000000 else None
        kw["dt"] = deg_ts
    rtcstate.update(sg="boot", bt=bt, bn=bn, dg=degraded or None, bc=boot_no, **kw)
    boots = bn
    detail = "#%d %s/%s(%s) gpio0=%s prev=%s n=%d%s%s" % (
        boot_no, cause, idf, raw, gpio0, prev or "-", bn, " LOOP" if boot_loop else "",
        " dg=%d" % degraded if degraded else "")
    events.QUIET = bn > 1         # en ciclo: solo esta línea por arranque
    if bn <= LOOP_QUIET or bn % 10 == 0:
        events.add("boot", detail, force=True)
    if deg_new:                   # siempre, aunque el ciclo silencie lo demás
        events.add("degraded", "nivel %d activado en el arranque #%d (%d arranques en "
                   "%d s): %s" % (degraded, boot_no, bn, LOOP_WINDOW_S, LEVEL_TEXT[degraded]),
                   force=True)
    print("[boot] %s" % detail)
    return detail


LEVEL_TEXT = {1: "sin BLE, WiFi a potencia baja, sin modo envío",
              2: "sin BLE ni WiFi"}


def degraded_text():
    """Resumen legible del modo degradado (None si no está activo)."""
    if not degraded:
        return None
    since = deg_boot.get(degraded)
    return "nivel %d (%s) desde el arranque #%s%s; arranque actual #%d" % (
        degraded, LEVEL_TEXT.get(degraded, "?"), since if since else "?",
        (", nivel 1 desde #%d" % deg_boot[1]) if degraded == 2 and 1 in deg_boot else "",
        boot_no)


def as_dict():
    return {"cause": cause, "idf": idf, "raw": raw, "prev_stage": prev, "gpio0": gpio0,
            "boots": boots, "boot_loop": boot_loop, "degraded": degraded,
            "boot_no": boot_no,
            "degraded_since_boot": deg_boot.get(degraded) if degraded else None,
            "degraded_levels": {str(k): v for k, v in deg_boot.items()} if degraded else None,
            "degraded_ts": deg_ts if degraded else None,
            "degraded_new": deg_new,
            "degraded_text": degraded_text()}
