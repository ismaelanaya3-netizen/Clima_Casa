# lazy.py — Descargar un módulo que solo se usa de vez en cuando.
#
# El código de un módulo .mpy vive en el montón de Python mientras esté
# importado. core.settings (~4 KB en la tarjeta) y core.history (~2 KB) solo
# se usan al editar la configuración o pedir el historial: se importan ahí y
# se descargan al terminar. Lo que el módulo importó (json, core.channels…)
# sigue cargado si otro lo usa.
import sys


def unload(name):
    sys.modules.pop(name, None)
    pkg, _, sub = name.rpartition(".")
    p = sys.modules.get(pkg)
    if p is not None and sub in dir(p):
        try:
            delattr(p, sub)
        except (AttributeError, TypeError):
            pass


def event(kind, detail="", force=False):
    """Una línea en /events.txt sin dejar system.events cargado (~1 KB)."""
    from system import events

    try:
        events.add(kind, detail, force=force)
    finally:
        unload("system.events")
