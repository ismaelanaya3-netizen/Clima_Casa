# max31865.py — Driver MAX31865 (one-shot, asíncrono, sin dependencias de pines).
#
# Recibe un objeto SPI (machine.SPI o machine.SoftSPI ya configurado en modo 1:
# polarity=0, phase=1, ≤ 500 kHz) y un pin CS (machine.Pin, o cualquier objeto
# con value()). Las esperas usan asyncio: una lectura tarda ~80 ms sin bloquear.
#
# Ciclo de medición (read()):
#   1. escribe config con bias apagado + borrar fallas, y la lee de vuelta
#      (si no coincide → SPI_ERROR: chip ausente, MISO suelto, flancos lentos);
#   2. bias encendido, espera 10 ms (carga del filtro RC de entrada);
#   3. one-shot, espera 65 ms (conversión: 52 ms con filtro de 60 Hz);
#   4. lee el registro RTD DOS veces: si difieren → SPI_ERROR;
#   5. si el bit 0 (falla) está en 1, lee el registro de fallas 0x07;
#   6. bias apagado (siempre, también ante error): evita autocalentamiento.
import asyncio

_REG_CONFIG = 0x00
_REG_RTD_MSB = 0x01
_REG_HFT_MSB = 0x03
_REG_FAULT = 0x07

_BIAS = 0x80
_ONESHOT = 0x20
_3WIRE = 0x10
_FAULT_CLEAR = 0x02
_50HZ = 0x01

OK, FAULT, SPI_ERROR = 0, 1, 2

_FAULT_TEXT = (
    (0x80, "umbral alto"),
    (0x40, "umbral bajo"),
    (0x20, "REFIN- alto"),
    (0x10, "REFIN- bajo (FORCE- abierto)"),
    (0x08, "RTDIN- bajo (FORCE- abierto)"),
    (0x04, "sobre/subtensión"),
)


def fault_text(bits):
    parts = [t for b, t in _FAULT_TEXT if bits & b]
    return ", ".join(parts) if parts else "ninguna"


async def _sleep_ms(ms):
    f = getattr(asyncio, "sleep_ms", None)
    if f is not None:
        await f(ms)
    else:  # CPython (pruebas)
        await asyncio.sleep(ms / 1000)


class MAX31865:
    def __init__(self, spi, cs, wires=3, filter_50hz=False):
        self._spi = spi
        self._cs = cs
        self._base = (_3WIRE if wires == 3 else 0) | (_50HZ if filter_50hz else 0)
        self._tx = bytearray(3)
        self._rx = bytearray(3)
        self._cs.value(1)

    # -- acceso a registros (sin reservar memoria) --
    def _read(self, reg, n):
        self._tx[0] = reg & 0x7F
        self._cs.value(0)
        try:
            self._spi.write(memoryview(self._tx)[:1])
            mv = memoryview(self._rx)[:n]
            self._spi.readinto(mv, 0xFF)
        finally:
            self._cs.value(1)
        return self._rx

    def _write(self, reg, val):
        self._tx[0] = (reg | 0x80) & 0xFF
        self._tx[1] = val & 0xFF
        self._cs.value(0)
        try:
            self._spi.write(memoryview(self._tx)[:2])
        finally:
            self._cs.value(1)

    def read_config(self):
        return self._read(_REG_CONFIG, 1)[0]

    def setup(self):
        """Umbrales al rango completo (las fallas por rango las decide el
        software) y config base con bias apagado. True si el chip responde."""
        for i, v in enumerate((0xFF, 0xFF, 0x00, 0x00)):
            self._write(_REG_HFT_MSB + i, v)
        self._write(_REG_CONFIG, self._base | _FAULT_CLEAR)
        return self.read_config() == self._base

    def bias_off(self):
        try:
            self._write(_REG_CONFIG, self._base)
        except OSError:
            pass

    async def read(self):
        """→ (estado, raw15, bits_de_falla, config_leída)."""
        try:
            self._write(_REG_CONFIG, self._base | _FAULT_CLEAR)
            cfg = self.read_config()
            if cfg != self._base:
                return SPI_ERROR, 0, 0, cfg
            self._write(_REG_CONFIG, self._base | _BIAS)
            await _sleep_ms(10)
            self._write(_REG_CONFIG, self._base | _BIAS | _ONESHOT)
            await _sleep_ms(65)
            b = self._read(_REG_RTD_MSB, 2)
            v1 = (b[0] << 8) | b[1]
            b = self._read(_REG_RTD_MSB, 2)
            v2 = (b[0] << 8) | b[1]
            if v1 != v2:
                return SPI_ERROR, v1 >> 1, 0, cfg
            if v1 & 0x01:
                bits = self._read(_REG_FAULT, 1)[0]
                return FAULT, v1 >> 1, bits, cfg
            return OK, v1 >> 1, 0, cfg
        finally:
            self.bias_off()
