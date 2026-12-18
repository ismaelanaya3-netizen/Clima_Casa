# setup.py — Puesta en marcha de las PT100: abrir el SPI de cada MAX31865
# (con respaldo SoftSPI) y descartar la 1.ª conversión. Solo se usa al arrancar:
# appboot.py lo importa, lo espera y lo descarga (core.lazy); la lectura
# periódica queda en rtd/manager.py.
import config
from rtd import manager, max31865, pt100
from rtd.manager import RtdChannel
from system import log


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


async def start():
    """Abre los MAX31865 y descarta su 1.ª conversión. → lista de RtdChannel
    (la misma que rtd.manager.samples, que lee la tarea periódica)."""
    samples = manager.samples
    samples.clear()
    for i, (cid, spi_id, sck, mosi, miso, cs) in enumerate(config.RTD):
        drv, mode = _open(cid, spi_id, sck, mosi, miso, cs)
        ch = RtdChannel(cid, "RTD%d %s" % (i + 1, _label(cid)), drv, mode if drv else "")
        if drv is None:
            ch.health = "no_bus"
        log.info("rtd", "%s: SPI %s %d kHz (SCK %d MOSI %d MISO %d CS %d)", ch.label, ch.bus or "-",
                 config.RTD_SPI_BAUD // 1000, sck, mosi, miso, cs)
        samples.append(ch)
    for ch in samples:
        if ch.driver is not None:
            await warmup(ch)
    return samples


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
