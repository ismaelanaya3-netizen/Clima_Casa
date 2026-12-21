# bootstate.py — Lo que system/bootinfo.py averiguó de ESTE arranque. Queda
# cargado (~1 KB); bootinfo (~6 KB: registro, textos, /api/status) se carga
# solo en boot.py, al armar /api/status y en los avisos, y se descarga después.
import time

from system import rtcstate

_ms = getattr(time, "ticks_ms", lambda: 0)   # CPython (pruebas): 0

LOOP_WINDOW_S = 120   # ventana del contador de arranques (y "estable" en app.py)

cause = None        # machine.reset_cause() en texto (pwron, hard, wdt, soft, deepsleep)
raw = None          # registro de hardware (número)
idf = None          # nombre al estilo esp_reset_reason: POWERON, BROWNOUT, PANIC…
prev = None         # etapa alcanzada por el arranque anterior
gpio0 = None
strap = None        # GPIO_STRAP_REG (pines de arranque leídos en el último reset; 0.7.9)
boots = 0           # arranques no planeados en la ventana
boot_loop = False
degraded = 0        # 0 normal, 1 sin BLE/WiFi baja, 2 sin radios
boot_no = 0         # número de arranque (RTC bc)
deg_boot = {}       # nivel → arranque en que se activó (RTC d1/d2)
deg_ts = None       # epoch Unix en que subió el nivel por última vez (RTC dt)
deg_new = False     # este arranque activó (o subió) el modo degradado
quiet = False       # en un ciclo de reinicios: system/events solo anota lo forzado


def stage(name):
    """Etapa del arranque en curso (RTC sg=) y segundos desde el arranque (su=);
    un reinicio las deja como 'prev' (/events.txt: prev=wifi.act@9s)."""
    rtcstate.update(sg=name, su=_ms() // 1000)
