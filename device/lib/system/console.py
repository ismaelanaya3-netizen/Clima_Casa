# console.py — La UART0 (REPL) mientras corre la app.
#
# Sin USB, RX0 (GPIO3) queda flotando y entra basura. Con el Ctrl-C normal, un
# 0x03 de ruido lanzaba KeyboardInterrupt y DETENÍA la app (y en la ventana de
# arranque mataba main.py: REPL sin app ni WDT, para siempre). Por eso main.py
# hace micropython.kbd_intr(-1) antes de todo: el 0x03 pasa a ser un byte más
# de stdin y nada lo interpreta.
#
# Esta tarea vacía stdin, CUENTA lo recibido (rx, ctrl_c: evidencia de ruido en
# /api/status → "console") y busca las órdenes de tools/deploy.py, que ya no
# puede detener la app con Ctrl-C:
#   TOKEN_SAFE → crea /safemode y reinicia (modo seguro)
#   TOKEN_SYNC → un envío: en vivo o reiniciando en modo envío (SYNC_MODE)
#   TOKEN_TLS  → prueba de TLS en vivo sin reiniciar (sync/tlstest.py). Desde
#                0.7.6 puede seguirle hasta 8 letras de opciones, hasta "\r",
#                "\n" o "#": a (Apps Script), t (Telegram), b (los dos), h (HEAD
#                a SYNC_TEST_HOSTS), g (con gate), s (resumen de prueba a
#                Telegram, 0.8.0). Sin letras: como antes.
# 0.7.4: al aceptar una orden imprime "[console] orden <x> aceptada" (deploy.py
# deja de repetirla al verla). Las repeticiones de sync/tls mientras hay un envío
# en vivo o tlstest en curso, o durante ORDER_COOLDOWN_MS, se ignoran: solo suman
# console.dup (sin evento ni tarea por cada una).
# Son cadenas de 17 bytes concretas: el ruido no las forma por azar. Empiezan
# con "#" para que en el REPL (si la tarjeta ya está en modo seguro) sean un
# comentario inofensivo.
TOKEN_SAFE = b"#clima:safe:9d4e#"
TOKEN_SYNC = b"#clima:sync:9d4e#"
TOKEN_TLS = b"#clima:tlst:9d4e#"
PER_TICK = 32          # bytes leídos cada 100 ms como mucho (el resto se pierde)
ORDER_COOLDOWN_MS = 30000
_last = {}             # orden → ticks_ms de la última aceptada


class Matcher:
    def __init__(self, tokens=((TOKEN_SAFE, "safe"), (TOKEN_SYNC, "sync"), (TOKEN_TLS, "tls"))):
        self.tokens = tokens
        self.idx = [0] * len(tokens)
        self.rx = 0
        self.ctrl_c = 0
        self.dup = 0           # órdenes repetidas ignoradas
        self.args = None       # opciones de tls mientras llegan
        self.tls_args = b""    # opciones de la última orden tls

    def byte(self, b):
        """Procesa un byte; devuelve "safe", "sync", "tls" o None."""
        self.rx += 1
        if b == 3:
            self.ctrl_c += 1
        if self.args is not None:        # opciones tras TOKEN_TLS (0.7.6)
            if 97 <= b <= 122 and len(self.args) < 8:
                self.args.append(b)
                return None
            self.tls_args, self.args = bytes(self.args), None
            self.idx = [0] * len(self.tokens)
            return "tls"
        found = None
        for i in range(len(self.tokens)):
            tok, name = self.tokens[i]
            j = self.idx[i]
            if tok[j] == b:
                j += 1
                if j == len(tok):
                    j = 0
                    found = name
            else:
                j = 1 if tok[0] == b else 0
            self.idx[i] = j
        if found == "tls":
            self.args = bytearray()      # la orden sale con su terminador
            return None
        return found


def reader():
    """Función sin bloqueo: siguiente byte de stdin o -1."""
    import select
    import sys

    p = select.poll()
    p.register(sys.stdin, select.POLLIN)
    s = sys.stdin.buffer
    one = bytearray(1)

    def read():
        if not p.poll(0):
            return -1
        if s.readinto(one) != 1:
            return -1
        return one[0]

    return read


matcher = Matcher()


def stats():
    return {"rx": matcher.rx, "ctrl_c": matcher.ctrl_c, "dup": matcher.dup}


def _busy():
    import sys

    t = sys.modules.get("sync.trigger")
    s = sys.modules.get("sync.tlstest")
    return bool((t is not None and t.live_busy) or (s is not None and s.running))


def accept(what, now_ms):
    """¿Se ejecuta esta orden? Las repetidas (envío en curso o dentro del plazo)
    solo cuentan en matcher.dup."""
    if what in ("sync", "tls"):
        import time

        t = _last.get(what)
        if _busy() or (t is not None and time.ticks_diff(now_ms, t) < ORDER_COOLDOWN_MS):
            matcher.dup += 1
            return False
        _last[what] = now_ms
    print("[console] orden %s aceptada" % what)
    return True


def tls_opts(a):
    """Letras tras TOKEN_TLS → (camino o None, gate)."""
    routes = {97: "apps", 116: "tg", 98: "all", 104: "head", 99: "ca"}
    r = [routes[c] for c in a if c in routes]
    return (r[0] if r else None), 103 in a


def act(what):
    """Ejecuta una orden recibida por la UART (safe y sync por reinicio no retornan)."""
    import time

    if not accept(what, time.ticks_ms()):
        return
    from core.lazy import event
    from system import health

    if what == "tls":
        import asyncio

        from sync import tlstest
        route, gate = tls_opts(matcher.tls_args)
        # s (0.8.0): además, un resumen [PRUEBA] de las últimas 15 h a Telegram
        asyncio.create_task(tlstest.run(route=route, gate=gate,
                                        summary=115 in matcher.tls_args))
        return
    event("uart_" + what, "orden de tools/deploy.py")
    if what == "safe":
        with open("/safemode", "w") as f:
            f.write("deploy")
        health.restart("deploy")
    from sync import trigger

    trigger.request_manual()


async def task():
    import asyncio

    from system import log

    read = reader()
    noted = False
    while True:
        for _ in range(PER_TICK):
            b = read()
            if b < 0:
                break
            what = matcher.byte(b)
            if what:
                act(what)
        if matcher.rx and not noted:
            noted = True                  # una sola escritura en flash por arranque
            await asyncio.sleep(5)        # juntar unos segundos antes de anotar
            log.warn("sys", "UART: %d bytes recibidos (%d Ctrl-C) sin pedirlos: ¿RX0 flotando?",
                     matcher.rx, matcher.ctrl_c)
            from core.lazy import event

            event("uart_rx", "%d bytes, %d Ctrl-C (ignorados)" % (matcher.rx, matcher.ctrl_c))
        await asyncio.sleep_ms(100)
