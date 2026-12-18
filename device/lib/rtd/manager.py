# manager.py — Lectura periódica de las PT100 (tarea asyncio).
#
# Cada config.RTD_READ_EVERY_S lee los canales de config.RTD uno tras otro e
# imprime por serial T, R y raw de cada uno (para comparar con la referencia).
# samples[i] es el RtdSample que consume /api/latest (índice = 4.º campo del
# canal "rtd" en config.CHANNELS).
#
# Ante un error se conserva la última lectura buena; tras FAIL_LIMIT errores
# seguidos el canal pasa a inválido ("t": null en /api/latest). Además "ok"
# cae solo si la lectura tiene más de config.SENSOR_STALE_S.
import asyncio

import config
from core import clock
from core.jump import c100_range
from core.jump import check as jump_check
from core.latest import RtdSample
from rtd import max31865, pt100
from system import log

FAIL_LIMIT = 3


class RtdChannel(RtdSample):
    def __init__(self, cid, label, driver=None, bus=""):
        RtdSample.__init__(self)
        self.id = cid
        self.label = label
        self.driver = driver
        self.bus = bus             # "hw" | "soft" | "" (no inicializado)
        self.health = "not_started"
        self.ohms = None
        self.raw = None
        self.temp_c = None         # última T calculada (aunque esté fuera de rango)
        self.fault_bits = 0
        self.last_config = None
        self.reads = 0
        self.ok_reads = 0
        self.spi_errors = 0
        self.faults = 0
        self.out_of_range = 0
        self.fails_in_row = 0
        self.jump_cand = None      # salto brusco: nivel candidato y lecturas seguidas
        self.jump_n = 0
        self.jumps = 0             # lecturas rechazadas por salto
        self.jump_ref = None       # referencia al arrancar: último registro (<30 min)
        self.chan = None           # core.channels.Channel: rango plausible (t_min/t_max)
        j = getattr(config, "JUMP_C", {})
        self.jump_max = int(round((j.get(cid) or j.get("rtd") or 0) * 100))

    def as_dict(self, now_ms):
        return {"id": self.id, "bus": self.bus, "health": self.health, "valid": self.valid,
                "t": round(self.temp_c100 / 100, 2) if self.valid else None,
                "ohms": round(self.ohms, 2) if self.ohms is not None else None,
                "raw": self.raw,
                "age_s": (now_ms - self.last_ms) // 1000 if self.last_ms else None,
                "fault": self.fault_bits, "fault_text": max31865.fault_text(self.fault_bits),
                "reads": self.reads, "ok_reads": self.ok_reads,
                "spi_errors": self.spi_errors, "faults": self.faults,
                "out_of_range": self.out_of_range, "jumps": self.jumps,
                "suspect": self.suspect}


samples = []


def _set_health(ch, health, detail=""):
    if health != ch.health:
        fn = log.info if health == "ok" else log.warn
        fn("rtd", "%s: %s%s", ch.label, health, (" — " + detail) if detail else "")
    ch.health = health


def _fail(ch):
    ch.fails_in_row += 1
    ch.jump_cand = None            # un fallo entre lecturas de confirmación las anula
    ch.jump_n = 0
    if ch.fails_in_row >= FAIL_LIMIT:
        ch.valid = False


async def read_channel(ch, now_ms_fn=None, ref_ohms=None, r0=None):
    """Una medición completa de un canal. Lógica separada del hardware (probable)."""
    ref = ref_ohms if ref_ohms is not None else config.RTD_REF_OHMS
    r0 = r0 if r0 is not None else config.RTD_R0_OHMS
    status, raw, bits, cfg = await ch.driver.read()
    now = now_ms_fn() if now_ms_fn else clock.ms()
    ch.reads += 1
    ch.last_config = cfg
    ch.fault_bits = bits
    if status == max31865.SPI_ERROR:
        ch.spi_errors += 1
        _fail(ch)
        if cfg in (0x00, 0xFF):
            _set_health(ch, "no_response", "config leída 0x%02X" % cfg)
        else:
            _set_health(ch, "spi_error", "config 0x%02X / lecturas distintas" % cfg)
        return
    ch.raw = raw
    ch.ohms = pt100.ohms(raw, ref)
    if status == max31865.FAULT:
        ch.faults += 1
        ch.temp_c = None
        _fail(ch)
        _set_health(ch, "fault", "0x%02X: %s (R=%.2f Ω)" % (bits, max31865.fault_text(bits), ch.ohms))
        return
    t = pt100.temperature(ch.ohms, r0)
    ch.temp_c = t
    if t is None or t < config.RTD_MIN_VALID_C or t > config.RTD_MAX_VALID_C:
        ch.out_of_range += 1
        _fail(ch)
        hint = "sonda abierta" if ch.ohms > 0.9 * ref else ("sonda en corto" if ch.ohms < 20 else "")
        _set_health(ch, "out_of_range", "R=%.2f Ω %s" % (ch.ohms, hint))
        return
    c100 = int(round(t * 100))
    if ch.valid:
        prev, prev_ms = ch.temp_c100, ch.last_ms
    else:                          # sin lectura aceptada: la del arranque, si la hay
        prev, prev_ms = ch.jump_ref, now
    confirm = getattr(config, "JUMP_CONFIRM", 3)
    lo, hi = c100_range(ch.chan)
    acc, ch.jump_cand, n = jump_check(prev, prev_ms, ch.jump_cand, ch.jump_n, c100, now,
                                      ch.jump_max, confirm, 300000,
                                      int(getattr(config, "JUMP_COHERENT_C", 0.5) * 100), lo, hi)
    if not acc:
        ch.jump_n = n
        ch.jumps += 1
        ch.suspect = True          # se conserva el último valor aceptado; no se guarda
        if prev is None:
            log.info("rtd", "%s: %.2f °C sin referencia, esperando lecturas coherentes "
                     "(%d/%d)", ch.label, t, n, confirm)
        else:
            log.warn("rtd", "%s: salto %.2f → %.2f °C en una lectura (R=%.2f Ω, raw=%d): "
                     "sospechoso, no se guarda (%d/%d)%s", ch.label, prev / 100, t, ch.ohms,
                     raw, n, confirm, "" if n else " — fuera del rango plausible")
        _set_health(ch, "jump" if prev is not None else "confirming")
        return
    if prev is not None and ch.jump_max and abs(c100 - prev) > ch.jump_max:
        log.warn("rtd", "%s: nuevo nivel %.2f °C confirmado tras el salto (era %.2f)",
                 ch.label, t, prev / 100)
    ch.jump_n = 0
    ch.jump_ref = None
    ch.suspect = False
    ch.valid = True
    ch.temp_c100 = c100
    ch.last_ms = now
    ch.ok_reads += 1
    ch.fails_in_row = 0
    _set_health(ch, "ok")


def _make_bus(mode, spi_id, sck, mosi, miso):
    import machine

    kw = {"baudrate": config.RTD_SPI_BAUD, "polarity": 0, "phase": 1,
          "sck": machine.Pin(sck), "mosi": machine.Pin(mosi), "miso": machine.Pin(miso)}
    if mode == "hw":
        return machine.SPI(spi_id, **kw)
    return machine.SoftSPI(**kw)


def _open(cid, spi_id, sck, mosi, miso, cs_pin):
    """Crea el driver; con hw que no responde, prueba SoftSPI si está permitido."""
    import machine

    cs = machine.Pin(cs_pin, machine.Pin.OUT, value=1)
    modes = [config.RTD_SPI_MODE]
    if config.RTD_SPI_MODE == "hw" and config.RTD_SPI_FALLBACK_SOFT:
        modes.append("soft")
    fallback = None   # último driver creado que no respondió: se sigue intentando
    for mode in modes:
        try:
            bus = _make_bus(mode, spi_id, sck, mosi, miso)
        except Exception as e:  # noqa: BLE001 — ValueError/OSError según el puerto
            log.error("rtd", "%s: no se pudo abrir SPI %s: %r", cid, mode, e)
            continue
        drv = max31865.MAX31865(bus, cs, config.RTD_WIRES, config.RTD_FILTER_50HZ)
        if drv.setup():
            return drv, mode
        log.warn("rtd", "%s: sin respuesta por SPI %s (config 0x%02X)", cid, mode,
                 drv.read_config())
        fallback = (drv, mode)
        if mode == "hw" and len(modes) > 1:
            try:
                bus.deinit()
            except Exception:  # noqa: BLE001
                pass
    return fallback if fallback else (None, "")


def _label(cid):
    for c in config.CHANNELS:
        if c[0] == cid:
            return c[1]
    return cid


def start():
    """Abre los MAX31865. Devuelve la lista de RtdChannel (también en samples)."""
    samples.clear()
    for i, (cid, spi_id, sck, mosi, miso, cs) in enumerate(config.RTD):
        drv, mode = _open(cid, spi_id, sck, mosi, miso, cs)
        ch = RtdChannel(cid, "RTD%d %s" % (i + 1, _label(cid)), drv, mode if drv else "")
        if drv is None:
            ch.health = "no_bus"
        log.info("rtd", "%s: SPI %s %d kHz (SCK %d MOSI %d MISO %d CS %d)", ch.label, ch.bus or "-",
                 config.RTD_SPI_BAUD // 1000, sck, mosi, miso, cs)
        samples.append(ch)
    return samples


def _print(ch):
    if ch.health in ("ok", "out_of_range", "fault") and ch.ohms is not None:
        t = "%.2f °C" % ch.temp_c if ch.temp_c is not None else "--"
        print("[rtd] %s: T=%s  R=%.2f Ω  raw=%d  (%s, %s)" % (ch.label, t, ch.ohms, ch.raw,
                                                              ch.health, ch.bus))
    else:
        print("[rtd] %s: %s (config 0x%02X)" % (ch.label, ch.health, ch.last_config or 0))


async def warmup(ch):
    """Primera conversión tras arrancar: se DESCARTA y se registra.

    Diagnóstico (2026-12-15): tras algunos reinicios el exterior arrancó ~1–2 °C
    más alto y luego bajó. Comparar esta línea con la primera lectura real
    (~100 ms después) dice si es un artefacto de la primera conversión (bias o
    filtro RC sin asentar desde el reposo del chip) o un valor real.
    → (raw, temperatura) o None."""
    try:
        status, raw, _bits, _cfg = await ch.driver.read()
    except Exception:  # noqa: BLE001
        return None
    if status != max31865.OK:
        return None
    t = pt100.temperature(pt100.ohms(raw, config.RTD_REF_OHMS), config.RTD_R0_OHMS)
    log.info("rtd", "%s: 1.ª conversión descartada: raw=%d T=%s", ch.label, raw,
             "%.2f °C" % t if t is not None else "--")
    return raw, t


async def task():
    for ch in samples:
        if ch.driver is not None:
            await warmup(ch)
    while True:
        for ch in samples:
            if ch.driver is None:
                continue
            try:
                await read_channel(ch)
            except Exception as e:  # noqa: BLE001 — un canal no tumba la tarea
                ch.spi_errors += 1
                _fail(ch)
                _set_health(ch, "spi_error", repr(e))
            _print(ch)
        await asyncio.sleep(config.RTD_READ_EVERY_S)
