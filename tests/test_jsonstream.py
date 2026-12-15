import json
import unittest

import _path  # noqa: F401
from web.jsonstream import Lazy, chunks


class JsonStreamTest(unittest.TestCase):
    def test_roundtrip(self):
        d = {"v": 1, "ts": None, "channels": [{"id": "a", "t": 27.5, "ok": True},
                                             {"id": "b", "t": None, "ok": False}],
             "delta_ext": {}, "unassigned": [], "s": "año \"x\""}
        for depth in (0, 1, 2, 3):
            out = "".join(chunks(d, depth))
            self.assertEqual(json.loads(out), d)

    def test_small_pieces(self):
        d = {"channels": [{"id": "x" * 50} for _ in range(10)]}
        parts = list(chunks(d, 2))
        self.assertLess(max(len(p) for p in parts), 80)

    def test_lazy(self):
        calls = []

        def gen():
            for k in ("a", "b"):
                calls.append(k)
                yield k, {"n": len(calls), "l": [1, 2]}

        out = "".join(chunks(Lazy(gen), 3))
        self.assertEqual(json.loads(out), {"a": {"n": 1, "l": [1, 2]}, "b": {"n": 2, "l": [1, 2]}})
        self.assertEqual(calls, ["a", "b"])


if __name__ == "__main__":
    unittest.main()
