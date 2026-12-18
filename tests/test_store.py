# Pruebas del almacenamiento por día (en un directorio temporal).
import os
import shutil
import tempfile
import unittest

import _path  # noqa: F401
from storage import record
from storage.store import HDR, Store

DAY = 86400
T0 = 1765065600          # 2025-12-07T00:00:00Z


def rec(ts, t=2000):
    return record.pack(ts, [t, None], [5000, None], [t])


class TestStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.root = os.path.join(self.dir, "data")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def store(self, days=100, min_free_kb=0):
        return Store(self.root, 2, 1, days, min_free_kb)

    def test_append_files_and_last(self):
        st = self.store()
        self.assertIsNone(st.last())
        for k in range(5):
            self.assertTrue(st.append(rec(T0 + k * 300, 2000 + k)))
        self.assertTrue(st.append(rec(T0 + DAY)))
        self.assertEqual(st.files(), ["202512/07.bin", "202512/08.bin"])
        self.assertEqual(os.path.getsize(os.path.join(self.root, "202512", "07.bin")),
                         HDR + 5 * st.rec)
        self.assertEqual(record.ts_of(st.last()), T0 + DAY)
        self.assertFalse(st.append(rec(T0 + 600)))    # no posterior al último
        s = st.stats()
        self.assertEqual((s["days"], s["records"], s["written"], s["skipped"]), (2, 6, 6, 1))
        # otro objeto (tras un reinicio) ve lo mismo
        self.assertEqual(record.ts_of(self.store().last()), T0 + DAY)

    def test_cursor_and_pending(self):
        st = self.store()
        ts = [T0 + k * 300 for k in range(10)] + [T0 + DAY + k * 300 for k in range(4)]
        for t in ts:
            st.append(rec(t))
        self.assertEqual(st.cursor(), 0)
        self.assertEqual(st.count_after(0), 14)
        st.set_cursor(ts[6])
        self.assertEqual(st.cursor(), ts[6])
        self.assertEqual(st.count_after(st.cursor()), 7)
        got = [record.ts_of(r) for r in st.read_after(ts[6], 5)]
        self.assertEqual(got, ts[7:12])
        self.assertEqual(st.count_after(ts[-1]), 0)
        self.assertEqual(st.read_after(ts[-1], 5), [])

    def test_retention(self):
        st = self.store(days=3)
        for d in range(6):
            st.append(rec(T0 + d * DAY))
        self.assertEqual(st.files(), ["202512/09.bin", "202512/10.bin", "202512/11.bin",
                                      "202512/12.bin"])
        self.assertEqual(st.pruned, 2)

    def test_header_change_moves_file_aside(self):
        st = self.store()
        st.append(rec(T0))
        other = Store(self.root, 3, 1, 100, 0)
        self.assertTrue(other.append(record.pack(T0 + 300, [1, 2, 3], [0, 0, 0], [4])))
        self.assertTrue(os.path.exists(os.path.join(self.root, "202512", "07.bin.old")))
        self.assertEqual(other.count_after(0), 1)

    def test_truncated_tail(self):
        st = self.store()
        st.append(rec(T0))
        with open(os.path.join(self.root, "202512", "07.bin"), "ab") as f:
            f.write(b"\x01\x02")                      # corte a mitad de registro
        st2 = self.store()
        self.assertTrue(st2.append(rec(T0 + 300)))
        self.assertEqual(st2.count_after(0), 1)

    def test_month_dirs_and_cross_month_retention(self):
        st = self.store(days=40)
        t = 1764460800                       # 2025-11-30
        for d in range(45):                  # 30 nov .. 13 ene
            st.append(rec(t + d * DAY))
        self.assertEqual(sorted(os.listdir(self.root)), ["202512", "202601"])
        self.assertEqual(st.files()[0], "202512/04.bin")
        self.assertEqual(st.files()[-1], "202601/13.bin")
        self.assertEqual(st.stats()["first_day"], 20251204)
        got = [record.ts_of(r) for r in st.iter_range(t + 31 * DAY, t + 33 * DAY)]
        self.assertEqual(got, [t + 31 * DAY, t + 32 * DAY, t + 33 * DAY])
        self.assertEqual(st.count_after(t + 40 * DAY), 4)

    def test_low_space_removes_oldest_and_empty_month(self):
        st = self.store()
        t = 1764460800
        for d in range(3):
            st.append(rec(t + d * DAY))
        st.min_free = 1 << 62                # «sin espacio»
        st.prune(t + 2 * DAY)
        self.assertEqual(st.files(), ["202512/02.bin"])
        self.assertEqual(os.listdir(self.root), ["202512"])


class TestMinFree(unittest.TestCase):
    """Piso libre = min(STORE_MIN_FREE_KB, 25 % del VFS)."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self._sv = os.statvfs
        self.addCleanup(setattr, os, "statvfs", self._sv)

    def with_vfs(self, kb):
        os.statvfs = lambda p: (4096, 4096, kb // 4, 0, 0, 0, 0, 0, 0, 255)

    def test_small_vfs_caps_floor(self):
        self.with_vfs(2048)                          # 1.23: VFS fijo de 2 MB
        st = Store(self.root, 2, 1, 730, 1024)
        self.assertEqual(st.min_free, 512 * 1024)
        s = st.stats()
        self.assertEqual((s["vfs_kb"], s["min_free_kb"]), (2048, 512))

    def test_big_vfs_keeps_config(self):
        self.with_vfs(14336)                         # VFS que llena 16 MB (≥ 1.26)
        st = Store(self.root, 2, 1, 730, 1024)
        self.assertEqual(st.min_free, 1024 * 1024)

    def test_unknown_vfs_keeps_config(self):
        del os.statvfs
        self.addCleanup(setattr, os, "statvfs", self._sv)
        st = Store(self.root, 2, 1, 730, 1024)
        self.assertEqual(st.min_free, 1024 * 1024)
        self.assertEqual(st.stats()["vfs_kb"], 0)


if __name__ == "__main__":
    unittest.main()
