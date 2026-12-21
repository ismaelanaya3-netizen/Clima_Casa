# bootinfo.py — Motivo de CADA arranque, anotado lo primero (boot.py, antes de
# WiFi y BLE), contador de arranques y modo degradado ante un ciclo.
#
# machine.reset_cause() de MicroPython (1.22–1.29) junta causas distintas:
# esp_reset_reason() POWERON y BROWNOUT salen como PWRON_RESET; SW y PANIC como
# HARD_RESET. Por eso se lee además el registro de hardware
# RTC_CNTL_RESET_STATE_REG (bits 0-5 = causa de la CPU PRO).
#
# ⚠ BROWNOUT en ESP32 casi nunca es el registro 15: el detector de ESP-IDF atiende
# la caída en una interrupción, deja la pista BROWNOUT y reinicia POR SOFTWARE →
# registro 12 (SW_CPU). Así, «pwron» con registro 3/12/14 SOLO puede ser
# BROWNOUT (un encendido real deja registro 1). Hasta 0.6.1 eso se anotaba como
# PANIC. Un pánico real sale «hard» con registro 12 y sin why= planeado.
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
# Los resultados viven en system/bootstate.py (queda cargado, ~1 KB) y se leen
# con system/bootview.py (texto y dict de /api/status). Este módulo (~4 KB en
# RAM) solo corre en boot.py, que lo descarga en seguida.
#
# /events.txt: UNA línea "boot" por arranque; con el contador en ciclo, las
# demás anotaciones se silencian (bootstate.quiet) y pasados LOOP_QUIET arranques
# solo se escribe uno de cada 10: poca escritura en flash aunque el ciclo dure.
import time

import machine

from system import bootstate as bs
from system import events, rtcstate
from system.bootview import LEVEL_TEXT, as_dict, degraded_text  # noqa: F401 — API previa

RESET_STATE_REG = 0x3FF48034
# Pines de arranque (0.7.9): GPIO_STRAP_REG guarda lo que el chip leyó en esos pines
# en su último reset de sistema (encendido, EN, brownout, watchdog RTC). Es el
# "boot:0x13" que imprime el ROM. Bits 5..0 = GPIO12 (MTDI), GPIO0, GPIO2, GPIO4,
# GPIO15 (MTDO), GPIO5. Normal 0x13; GPIO0 = 0 y GPIO2 = 0 → descarga (0x03). En
# esta placa GPIO2 (CS RTD1) y GPIO5 (CS RTD2) suben por el MAX31865 y GPIO15 tiene
# el LED a GND: lo esperado es 0x1b (o 0x19 si el LED baja MTDO).
STRAP_REG = 0x3FF44038
STRAP_PINS = ("gpio12", "gpio0", "gpio2", "gpio4", "gpio15", "gpio5")   # bit 5 → bit 0
LOOP_N = 3
LOOP_N2 = 8
LOOP_WINDOW_S = bs.LOOP_WINDOW_S
LOOP_QUIET = 10
_RAW = {1: "POWERON", 3: "SW_SYS", 4: "OWDT", 5: "DEEPSLEEP", 6: "SDIO", 7: "TG0WDT_SYS",
        8: "TG1WDT_SYS", 9: "RTCWDT_SYS", 10: "INTRUSION", 11: "TGWDT_CPU", 12: "SW_CPU",
        13: "RTCWDT_CPU", 14: "EXT_CPU", 15: "RTCWDT_BROWN_OUT", 16: "RTCWDT_RTC"}
# why= que NO cuentan para el ciclo: reinicios planeados normales.
PLANNED_OK = ("deploy", "sync_req", "sync_ok", "sync_fail", "sync_err", "safe_timeout")
stage = bs.stage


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


def read_strap():
    try:
        return machine.mem32[STRAP_REG] & 0x3F
    except Exception:  # noqa: BLE001 — CPython / otro chip
        return None


def strap_pins(v):
    """0x1b → {"gpio12": 0, "gpio0": 1, "gpio2": 1, …} (None si no se leyó)."""
    if v is None:
        return None
    return {n: (v >> (5 - i)) & 1 for i, n in enumerate(STRAP_PINS)}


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
        if c == "pwron":
            return "BROWNOUT"     # ISR del detector de ESP-IDF (ver arriba)
        if c == "wdt":
            return "TASK_WDT"     # (o INT_WDT: MicroPython los junta)
        return "SW" if planned else "PANIC"
    return "UNKNOWN" if r is None else "R%d" % r


def _int(st, k):
    try:
        return int(st.get(k) or 0)
    except ValueError:
        return 0


def _load_deg(st):
    bs.degraded = _int(st, "dg")
    bs.boot_no = _int(st, "bc")
    bs.deg_ts = _int(st, "dt") or None
    bs.deg_boot.clear()
    for lv in (1, 2):
        if _int(st, "d%d" % lv):
            bs.deg_boot[lv] = _int(st, "d%d" % lv)


def record(now=None):
    """boot.py, lo primero. Devuelve el detalle anotado (o None en soft reset)."""
    bs.cause = cause = _cause_name(machine.reset_cause())
    st = rtcstate.read()          # vacío tras un corte real (la RTC se pierde)
    _load_deg(st)
    if cause == "soft":           # Ctrl-D / mpremote: no es un arranque; nada se cuenta
        bs.idf, bs.prev = "SOFT", st.get("sg")
        return None
    bs.boot_no += 1
    bs.raw = raw = read_raw()
    why = st.get("why")
    bs.idf = idf = idf_name(raw, cause, why is not None)
    bs.prev = prev = st.get("sg")
    bs.strap = read_strap()
    try:
        bs.gpio0 = machine.Pin(0, machine.Pin.IN, machine.Pin.PULL_UP).value()
    except Exception:  # noqa: BLE001
        bs.gpio0 = None
    now = int(time.time()) if now is None else now
    try:
        bt, bn = int(st["bt"]), int(st["bn"])
    except (KeyError, ValueError):
        bt, bn = now, 0
    if not 0 <= now - bt <= LOOP_WINDOW_S:
        bt, bn = now, 0
    if why not in PLANNED_OK:
        bn += 1
    bs.boot_loop = bn > LOOP_N
    old = bs.degraded
    if bs.boot_loop:
        bs.degraded = max(old, 2 if bn > LOOP_N2 else 1)
    dg = bs.degraded
    bs.deg_new = dg > old
    kw = {}
    if bs.deg_new:
        for lv in range(old + 1, dg + 1):
            bs.deg_boot[lv] = bs.boot_no
            kw["d%d" % lv] = bs.boot_no
        u = now + events._OFF     # epoch Unix; None si la tarjeta aún no tiene hora
        bs.deg_ts = u if u >= 1600000000 else None
        kw["dt"] = bs.deg_ts
    rtcstate.update(sg="boot", su=None, bt=bt, bn=bn, dg=dg or None, bc=bs.boot_no, **kw)
    bs.boots = bn
    # Contexto del arranque anterior: etapa@segundos desde su arranque (su=) y el
    # paso riesgoso en curso (risk=: sync:tls:<host>, ble_init…).
    at = st.get("su")
    risk = st.get("risk")
    detail = "#%d %s/%s(%s) gpio0=%s strap=%s prev=%s%s%s n=%d%s%s" % (
        bs.boot_no, cause, idf, raw, bs.gpio0,
        "0x%02x" % bs.strap if bs.strap is not None else "?", prev or "-", "@%ss" % at if at else "",
        " risk=%s" % risk if risk else "", bn,
        " LOOP" if bs.boot_loop else "", " dg=%d" % dg if dg else "")
    bs.quiet = bn > 1             # en ciclo: solo esta línea por arranque
    if bn <= LOOP_QUIET or bn % 10 == 0:
        events.add("boot", detail, force=True)
    if prev and prev.startswith("wifi.retry") and why is None:   # el reintento de WiFi en nivel 2 cayó
        events.add("wifi_retry_fail", "intento %s: %s en %s; sigue el nivel 2 sin WiFi" % (
            st.get("wr", "?"), idf, prev + ("@%ss" % at if at else "")), force=True)
    if bs.deg_new:                # siempre, aunque el ciclo silencie lo demás
        events.add("degraded", "nivel %d activado en el arranque #%d (%d arranques en "
                   "%d s): %s" % (dg, bs.boot_no, bn, LOOP_WINDOW_S, LEVEL_TEXT[dg]),
                   force=True)
    print("[boot] %s" % detail)
    return detail
