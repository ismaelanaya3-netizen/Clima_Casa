# Pruebas de tools/firmware.py: revisión de la imagen antes de flashear, sonda de la
# tarjeta y qué rutas van congeladas.
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import firmware  # noqa: E402


def _entry(label, typ, sub, off, size):
    return struct.pack("<HBBII16sI", 0x50AA, typ, sub, off, size, label.encode(), 0)


def _image(app_bytes, factory=0x1F0000, flash_nibble=4, coredump=True):
    """firmware.bin sintético: bootloader (0x1000) + tabla (0x8000) + app (0x10000)."""
    img = bytearray(b"\xff" * (0x10000 - 0x1000))
    img[0:4] = bytes((0xE9, 3, 2, (flash_nibble << 4) | 0x0F))
    pt = (_entry("nvs", 1, 2, 0x9000, 0x6000) + _entry("phy_init", 1, 1, 0xF000, 0x1000)
          + _entry("factory", 0, 0, 0x10000, factory)
          + _entry("vfs", 1, 0x81, 0x200000, 0xDF0000))
    if coredump:
        pt += _entry("coredump", 1, 3, 0xFF0000, 0x10000)
    img[0x7000:0x7000 + len(pt)] = pt
    return bytes(img) + b"\x00" * app_bytes


class TestFirmware(unittest.TestCase):
    def write(self, data, name="clima-casa-firmware.bin"):
        d = tempfile.mkdtemp()
        p = os.path.join(d, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_partitions_from_image(self):
        pt = firmware.partitions(_image(100))
        self.assertEqual(pt["factory"][2:], (0x10000, 0x1F0000))
        self.assertEqual(pt["coredump"][2], 0xFF0000)

    def test_check_size(self):
        self.assertIsNone(firmware.check(self.write(_image(1800000)), quiet=True))
        why = firmware.check(self.write(_image(0x1F0000 + 1)), quiet=True)
        self.assertIn("no cabe", why)
        self.assertIn("no es una imagen", firmware.check(self.write(b"\x00" * 64), quiet=True))
        self.assertIn("no existe", firmware.check("/no/existe.bin", quiet=True))

    def test_check_sha(self):
        p = self.write(_image(1000))
        with open(os.path.join(os.path.dirname(p), "SHA256SUMS"), "w") as f:
            f.write("%s  clima-casa-firmware.bin\n" % ("0" * 64))
        self.assertIn("SHA-256", firmware.check(p, quiet=True))

    def test_esptool_115200(self):
        cmd = firmware.esptool_cmd("COM7", "x.bin", True)
        self.assertEqual(cmd[cmd.index("--baud") + 1], "115200")
        self.assertIn("--erase-all", cmd)
        self.assertEqual(cmd[-2:], ["0x1000", "x.bin"])
        self.assertNotIn("--erase-all", firmware.esptool_cmd("COM7", "x.bin", False))

    def test_probe_and_frozen_paths(self):
        self.assertEqual(firmware.parse_probe("MPYVER 1.23.0\nFROZEN -\n"), ((1, 23, 0), None))
        v, fr = firmware.parse_probe("MPYVER 1.23.0\nFROZEN 0.7.0-mpy abc1234 False\n")
        self.assertEqual(fr, {"version": "0.7.0-mpy", "commit": "abc1234", "dirty": False})
        for r in ("lib/core/clock.mpy", "app.mpy", "appboot.mpy", "lib/system/start.mpy"):
            self.assertTrue(firmware.is_frozen(r), r)
        for r in ("main.py", "boot.py", "config.mpy", "www/index.html.gz", "certs/gts.pem",
                  "secrets.py"):
            self.assertFalse(firmware.is_frozen(r), r)

    def test_manifest_matches_frozen(self):
        """Todo lo que deploy.py deja de subir con firmware propio está en el manifest."""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        man = open(os.path.join(root, "firmware", "boards", "CLIMA_CASA", "manifest.py")).read()
        lib = os.path.join(root, "device", "lib")
        for pkg in sorted(os.listdir(lib)):
            if os.path.isdir(os.path.join(lib, pkg)) and not pkg.startswith("_"):
                self.assertIn('package("%s"' % pkg, man)
        for m in ("app.py", "appboot.py"):
            self.assertIn('module("%s"' % m, man)
        code = "\n".join(ln for ln in man.splitlines() if not ln.lstrip().startswith("#"))
        self.assertNotIn("config", code)
        self.assertNotIn("secrets", code)
        self.assertNotIn("legacy", code.split("#")[0])


if __name__ == "__main__":
    unittest.main()
