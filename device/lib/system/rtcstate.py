# rtcstate.py — Estado pequeño en la memoria RTC: sobrevive a machine.reset(),
# a un cuelgue (Guru Meditation) y al WDT, pero NO a un corte de energía ni al
# pulsador EN (POWERON_RESET).
#
# Formato texto "clave=valor;clave=valor" (sin json: main.py lo lee antes de
# importar nada más). Claves en uso:
#   why    motivo de un reinicio PLANEADO (deploy, mem_low, sync_ok, …)
#   risk   operación riesgosa en curso (ble_init, sync:tls:<host>, …); si al
#          arrancar sigue escrita, el reinicio la interrumpió → cuelgue
#   sync   "1" = el próximo arranque es en modo envío (main.py la BORRA antes
#          de intentar nada, para no quedar atrapado en ese modo)
#   lu     epoch Unix del último envío urgente (límite de frecuencia)
#   sr     motivo pedido para el envío (hourly, urgent, manual)
#   ag     ventana de 5 min en curso al pedir el modo envío (Aggregator.dump);
#          app.py la retoma y la borra al volver al modo normal
#   bt     último valor aceptado de cada BLE al reiniciar (trigger.ble_dump,
#          0.8.3): "t,h,ts/…"; appboot lo precarga y lo borra
try:
    import machine
except ImportError:  # CPython (pruebas)
    machine = None


def parse(raw):
    out = {}
    try:
        text = bytes(raw).decode()
    except Exception:  # noqa: BLE001 — basura tras un encendido
        return out
    for part in text.split(";"):
        k, sep, v = part.partition("=")
        if sep and k:
            out[k] = v
    return out


def dump(d):
    return ";".join("%s=%s" % (k, v) for k, v in d.items() if v is not None).encode()


def read():
    if machine is None:
        return {}
    try:
        return parse(machine.RTC().memory())
    except Exception:  # noqa: BLE001
        return {}


def write(d):
    if machine is None:
        return
    try:
        machine.RTC().memory(dump(d))
    except Exception:  # noqa: BLE001
        pass


def update(**kw):
    """Cambia claves (valor None = borrar) conservando las demás."""
    d = read()
    for k, v in kw.items():
        if v is None:
            d.pop(k, None)
        else:
            d[k] = str(v)
    write(d)
    return d
