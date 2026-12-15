# Agrega device/lib al path para importar los módulos de la tarjeta.
import os
import sys

_LIB = os.path.join(os.path.dirname(__file__), "..", "device", "lib")
if _LIB not in sys.path:
    sys.path.insert(0, os.path.abspath(_LIB))
