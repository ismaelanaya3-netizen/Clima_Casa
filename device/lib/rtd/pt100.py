# pt100.py — Conversión MAX31865 → resistencia → temperatura (lógica pura).
#
# IEC 60751 (Callendar-Van Dusen) con A = 3.9083e-3, B = -5.775e-7:
#   T ≥ 0 °C: R = R0·(1 + A·T + B·T²)  → se despeja T con la fórmula cuadrática.
#   T < 0 °C: polinomio de ajuste de Maxim (AN709), el mismo de Adafruit; error
#             < 0,01 °C en −40…0 °C frente a la tabla IEC.
# El ADC del MAX31865 da 15 bits: R = raw · Rref / 32768.
import math

A = 3.9083e-3
B = -5.775e-7
_Z1 = -A
_Z2 = A * A - 4 * B
_Z4 = 2 * B


def ohms(raw, ref_ohms):
    """raw de 15 bits (sin el bit de falla) → Ω."""
    return raw * ref_ohms / 32768


def raw_for(ohms_value, ref_ohms):
    """Ω → raw de 15 bits (para pruebas y para fijar umbrales)."""
    r = int(ohms_value * 32768 / ref_ohms + 0.5)
    return 0 if r < 0 else (0x7FFF if r > 0x7FFF else r)


def temperature(r, r0=100.0):
    """Ω → °C. Devuelve None si R no tiene solución física (≤ 0)."""
    if r <= 0:
        return None
    z3 = 4 * B / r0
    disc = _Z2 + z3 * r
    if disc >= 0:
        t = (math.sqrt(disc) + _Z1) / _Z4
        if t >= 0:
            return t
    # Rama negativa: el polinomio está normalizado a R0 = 100 Ω.
    x = r / r0 * 100
    return (-242.02 + 2.2228 * x + 2.5859e-3 * x ** 2 - 4.8260e-6 * x ** 3
            - 2.8183e-8 * x ** 4 + 1.5243e-10 * x ** 5)


def resistance(t, r0=100.0):
    """°C → Ω (IEC 60751, para pruebas). Para T < 0 incluye el término C."""
    if t >= 0:
        return r0 * (1 + A * t + B * t * t)
    c = -4.183e-12
    return r0 * (1 + A * t + B * t * t + c * (t - 100) * t ** 3)
