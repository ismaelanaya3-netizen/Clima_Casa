"""Stubs para importar módulos de la tarjeta en CPython (machine, config…)."""
import os
import sys
import types

DEVICE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "device")


def install():
    if DEVICE not in sys.path:
        sys.path.insert(0, DEVICE)   # config.py real
    if "machine" not in sys.modules:
        sys.modules["machine"] = types.ModuleType("machine")
