"""Driver MAX31865 + manager contra un chip simulado (registro a registro)."""
import asyncio
import unittest

import _path  # noqa: F401

# config y system.log importan módulos de la tarjeta: stubs mínimos.
from tests_stubs import install  # noqa: E402

install()

from rtd import manager, max31865, pt100, setup  # noqa: E402


class FakeChip:
    """Simula el bus SPI + CS de un MAX31865."""

    def __init__(self, ohms=110.70, ref=430.0):
        self.regs = bytearray(8)
        self.set_ohms(ohms, ref)
        self.addr = None
        self.selected = False
        self.dead = False          # MISO sin señal → lee 0xFF
        self.flaky = False         # la segunda lectura del RTD difiere
        self.fault_bits = 0
        self.bias_log = []
        self._rtd_reads = 0

    def set_ohms(self, ohms, ref=430.0):
        self.raw = pt100.raw_for(ohms, ref)

    # Pin CS
    def value(self, v):
        if v == 0:
            self.selected, self.addr = True, None
        else:
            self.selected = False

    # SPI
    def write(self, buf):
        buf = bytes(buf)
        assert self.selected
        if self.addr is None:
            self.addr = buf[0]
            buf = buf[1:]
        for b in buf:
            reg = self.addr & 0x7F
            if self.addr & 0x80:
                self._write_reg(reg, b)
            self.addr += 1

    def _write_reg(self, reg, val):
        if reg == 0:
            self.bias_log.append(bool(val & 0x80))
            if val & 0x02:
                self.regs[7] = 0
            if val & 0x20:  # one-shot: conversión
                rtd = (self.raw << 1) | (1 if self.fault_bits else 0)
                self.regs[1], self.regs[2] = rtd >> 8, rtd & 0xFF
                self.regs[7] = self.fault_bits
            val &= ~0x22  # bits que se borran solos
        self.regs[reg] = val

    def readinto(self, buf, write=0):
        reg = self.addr & 0x7F
        if reg == 1:
            self._rtd_reads += 1
        for i in range(len(buf)):
            if self.dead:
                buf[i] = 0xFF
                continue
            v = self.regs[(reg + i) & 7]
            if reg == 1 and self.flaky:
                if self._rtd_reads % 2 == 0 and i == 1:
                    v ^= 0x02
            buf[i] = v
        self.addr += len(buf)


def run(coro):
    return asyncio.run(coro)


class DriverTest(unittest.TestCase):
    def test_reading_and_bias(self):
        chip = FakeChip(110.70)
        d = max31865.MAX31865(chip, chip, wires=3)
        self.assertTrue(d.setup())
        st, raw, bits, cfg = run(d.read())
        self.assertEqual((st, raw, bits, cfg), (max31865.OK, 8436, 0, 0x10))
        self.assertTrue(any(chip.bias_log))
        self.assertFalse(chip.bias_log[-1])           # bias apagado al final
        self.assertFalse(chip.regs[0] & 0x80)

    def test_no_response(self):
        chip = FakeChip()
        chip.dead = True
        d = max31865.MAX31865(chip, chip)
        self.assertFalse(d.setup())
        st, _raw, _bits, cfg = run(d.read())
        self.assertEqual((st, cfg), (max31865.SPI_ERROR, 0xFF))

    def test_double_read_mismatch(self):
        chip = FakeChip()
        chip.flaky = True
        d = max31865.MAX31865(chip, chip)
        d.setup()
        self.assertEqual(run(d.read())[0], max31865.SPI_ERROR)
        self.assertFalse(chip.bias_log[-1])

    def test_fault(self):
        chip = FakeChip(430.0)
        chip.fault_bits = 0x10
        d = max31865.MAX31865(chip, chip)
        d.setup()
        st, _raw, bits, _cfg = run(d.read())
        self.assertEqual((st, bits), (max31865.FAULT, 0x10))
        self.assertIn("FORCE- abierto", max31865.fault_text(bits))

    def test_50hz_2wire_config(self):
        chip = FakeChip()
        d = max31865.MAX31865(chip, chip, wires=2, filter_50hz=True)
        self.assertTrue(d.setup())
        self.assertEqual(chip.regs[0], 0x01)


class ManagerTest(unittest.TestCase):
    def _ch(self, ohms=110.70, ref=True):
        chip = FakeChip(ohms)
        d = max31865.MAX31865(chip, chip)
        d.setup()
        ch = manager.RtdChannel("rtd_culata", "RTD1 Superficie culata", d, "hw")
        if ref:                    # como app._seed con un registro de hace <30 min
            ch.jump_ref = int(round(pt100.temperature(ohms, 100.0) * 100))
        return chip, ch

    def test_reference_values(self):
        for ohms, t in ((110.70, 27.50), (111.21, 28.83)):
            _chip, ch = self._ch(ohms)
            run(manager.read_channel(ch, lambda: 5000))
            self.assertEqual(ch.health, "ok")
            self.assertTrue(ch.valid)
            self.assertAlmostEqual(ch.temp_c100 / 100, t, delta=0.03)
            self.assertAlmostEqual(ch.ohms, ohms, delta=0.01)
            self.assertEqual(ch.last_ms, 5000)

    def test_keeps_last_good_until_fail_limit(self):
        chip, ch = self._ch()
        run(manager.read_channel(ch, lambda: 1000))
        chip.dead = True
        for i in range(manager.FAIL_LIMIT - 1):
            run(manager.read_channel(ch, lambda: 2000))
            self.assertTrue(ch.valid)
        run(manager.read_channel(ch, lambda: 3000))
        self.assertFalse(ch.valid)
        self.assertEqual(ch.health, "no_response")
        self.assertEqual(ch.last_ms, 1000)
        chip.dead = False
        # sin lectura válida ni referencia: 3 lecturas coherentes para volver
        run(manager.read_channel(ch, lambda: 4000))
        self.assertEqual((ch.valid, ch.health), (False, "confirming"))
        run(manager.read_channel(ch, lambda: 5000))
        run(manager.read_channel(ch, lambda: 6000))
        self.assertTrue(ch.valid)
        self.assertEqual(ch.fails_in_row, 0)

    def test_jump_spike_kept_out_then_level_confirmed(self):
        chip, ch = self._ch(pt100.ohms_for(22.3) if hasattr(pt100, "ohms_for") else 108.67)
        run(manager.read_channel(ch, lambda: 0))
        base = ch.temp_c100
        chip.raw = pt100.raw_for(105.57, 430.0)          # ≈ 14,3 °C: −8 °C en 30 s
        run(manager.read_channel(ch, lambda: 30000))
        self.assertEqual((ch.temp_c100, ch.suspect, ch.health, ch.jumps), (base, True, "jump", 1))
        self.assertEqual(ch.last_ms, 0)                  # el valor aceptado no se refresca
        run(manager.read_channel(ch, lambda: 60000))
        run(manager.read_channel(ch, lambda: 90000))     # 3.ª lectura seguida: nivel real
        self.assertEqual((ch.suspect, ch.health, ch.jumps), (False, "ok", 2))
        self.assertAlmostEqual(ch.temp_c100 / 100, 14.3, delta=0.1)

    def _at(self, chip, t):
        chip.raw = pt100.raw_for(pt100.resistance(t), 430.0)

    def test_boot_without_reference_needs_coherent_readings(self):
        chip, ch = self._ch(110.70, ref=False)
        for k, t in enumerate((27.5, 27.6, 27.4)):
            self.assertFalse(ch.valid)
            self._at(chip, t)
            run(manager.read_channel(ch, lambda: k * 30000))
            if k < 2:                     # sin referencia: no es un salto
                self.assertEqual((ch.health, ch.suspect, ch.jumps), ("confirming", False, 0))
        self.assertEqual((ch.health, ch.suspect, ch.jumps), ("ok", False, 0))
        self.assertTrue(ch.valid)
        self.assertAlmostEqual(ch.temp_c100 / 100, 27.4, delta=0.05)

    def test_incoherent_or_implausible_level_never_confirmed(self):
        chip, ch = self._ch(110.70)              # referencia 27,5 °C
        run(manager.read_channel(ch, lambda: 0))
        for k, t in enumerate((40.0, 41.0, 39.9, 41.2, 40.0)):   # saltan ±1 °C
            self._at(chip, t)
            run(manager.read_channel(ch, lambda: (k + 1) * 30000))
        self.assertTrue(ch.suspect)
        self.assertAlmostEqual(ch.temp_c100 / 100, 27.5, delta=0.05)
        ch.chan = type("C", (), {"t_min": 5, "t_max": 45})()
        for k in range(4):                        # 60 °C estable pero fuera de 5..45
            self._at(chip, 60.0)
            run(manager.read_channel(ch, lambda: (k + 10) * 30000))
        self.assertEqual((ch.suspect, ch.jump_n), (True, 0))
        self.assertAlmostEqual(ch.temp_c100 / 100, 27.5, delta=0.05)

    def test_fault_between_confirmations_restarts_count(self):
        chip, ch = self._ch(110.70)
        run(manager.read_channel(ch, lambda: 0))
        self._at(chip, 15.0)
        run(manager.read_channel(ch, lambda: 30000))
        run(manager.read_channel(ch, lambda: 60000))
        self.assertEqual(ch.jump_n, 2)
        chip.dead = True
        run(manager.read_channel(ch, lambda: 90000))
        chip.dead = False
        self.assertEqual(ch.jump_n, 0)
        run(manager.read_channel(ch, lambda: 120000))
        self.assertTrue(ch.suspect)              # vuelve a contar desde 1
        run(manager.read_channel(ch, lambda: 150000))
        run(manager.read_channel(ch, lambda: 180000))
        self.assertFalse(ch.suspect)
        self.assertAlmostEqual(ch.temp_c100 / 100, 15.0, delta=0.05)

    def test_warmup_discards_without_touching_state(self):
        chip, ch = self._ch(110.70)
        raw, t = run(setup.warmup(ch))
        self.assertEqual(raw, chip.raw)
        self.assertAlmostEqual(t, 27.50, delta=0.05)
        self.assertEqual((ch.reads, ch.valid, ch.health), (0, False, "not_started"))
        self.assertFalse(chip.bias_log[-1])            # bias apagado al terminar
        chip.dead = True
        self.assertIsNone(run(setup.warmup(ch)))

    def test_open_probe_out_of_range(self):
        _chip, ch = self._ch(429.0)
        run(manager.read_channel(ch, lambda: 1))
        self.assertEqual(ch.health, "out_of_range")
        self.assertEqual(ch.out_of_range, 1)

    def test_latest_shows_rtd(self):
        import json

        from ble.sensors import SensorTable
        from core.channels import Channels
        from core.latest import build_latest

        import config

        _c1, ch1 = self._ch(110.70)
        _c2, ch2 = self._ch(111.21)
        run(manager.read_channel(ch1, lambda: 10000))
        run(manager.read_channel(ch2, lambda: 10000))
        d = build_latest(Channels(config.CHANNELS), SensorTable(4), [ch1, ch2], 40000,
                         1765684800, 40, 900, "rtd_exterior")
        by = {c["id"]: c for c in d["channels"]}
        self.assertEqual(by["rtd_culata"]["t"], 27.49)
        self.assertEqual(by["rtd_exterior"]["t"], 28.81)
        self.assertTrue(by["rtd_culata"]["ok"])
        self.assertEqual(by["rtd_culata"]["age_s"], 30)
        self.assertEqual(d["delta_ext"], {"rtd_culata": -1.32})
        json.dumps(ch1.as_dict(40000))


if __name__ == "__main__":
    unittest.main()
