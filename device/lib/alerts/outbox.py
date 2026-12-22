# outbox.py — Cola de mensajes de Telegram en flash (fase 5, 0.8.0).
#
# Un archivo por mensaje en DIR, nombrado "<ts>_<tipo>" (a alerta, b ya bajó,
# r resumen, p prueba): el orden alfabético es el cronológico y el nombre es la
# clave contra duplicados (put de un nombre que ya existe no hace nada). Desde
# 0.8.2 el modo normal deja un registro mínimo («{…}», sync/trigger.tg_put) y el
# modo envío lo reemplaza por el texto (alerts/render.py), codificado como
# cadena JSON: sync/tg.py lo manda por partes, sin cargarlo entero. Solo se borra con HTTP 200 de Telegram; si
# falla, se reintenta en el siguiente envío. Tope MAX archivos y MAX_AGE_S de
# antigüedad (un mensaje viejo ya no sirve y uno que Telegram rechaza siempre no
# debe atascar la cola).
import json
import os

DIR = "/tg_out"
MAX = 10
MAX_AGE_S = 2 * 86400


def _ls():
    try:
        return sorted(n for n in os.listdir(DIR) if "_" in n and not n.endswith(".tmp"))
    except OSError:
        return []


def path(name):
    return DIR + "/" + name


def name_of(ts, kind):
    return "%d_%s" % (ts, kind)


def put(ts, kind, text):
    """Encola un mensaje. → nombre, o None si ya estaba."""
    name = name_of(ts, kind)
    try:
        os.mkdir(DIR)
    except OSError:
        pass
    if name in _ls():
        return None
    tmp = path(name + ".tmp")
    with open(tmp, "w") as f:
        f.write(json.dumps(text))
    os.rename(tmp, path(name))
    prune()
    return name


def is_spec(name):
    """0.8.2: ¿registro mínimo («{…}», lo arma alerts/render.py) o texto listo?"""
    try:
        with open(path(name)) as f:
            return f.read(1) == "{"
    except OSError:
        return False


def replace(name, text):
    """El registro mínimo pasa a ser el texto (cadena JSON) del mismo mensaje."""
    tmp = path(name + ".tmp")
    with open(tmp, "w") as f:
        f.write(json.dumps(text))
    done(name)
    os.rename(tmp, path(name))


def done(name):
    try:
        os.remove(path(name))
    except OSError:
        pass


def prune(now=None):
    names = _ls()
    for n in names[:max(0, len(names) - MAX)]:
        done(n)
    if now:
        for n in names:
            try:
                if now - int(n.split("_")[0]) > MAX_AGE_S:
                    done(n)
            except ValueError:
                done(n)


def pending(kinds=None):
    """Nombres en cola (los más viejos primero); kinds: solo esos tipos."""
    return [n for n in _ls() if kinds is None or n.split("_")[1] in kinds]


def size(name):
    return os.stat(path(name))[6]
