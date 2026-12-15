# jsonstream.py — Serializa JSON por partes (lógica pura, probable en CPython).
#
# En vez de un json.dumps() de toda la respuesta (un string grande + copias en
# el búfer del stream), se generan trozos pequeños: hasta `depth` niveles se
# recorren dicts y listas elemento por elemento; más abajo cada valor se
# serializa entero con json.dumps. El resultado concatenado es JSON válido.
#
# Un valor puede ser un generador de pares (clave, valor) envuelto en Lazy:
# así cada valor se calcula justo antes de enviarlo y se libera después.
import json


class Lazy:
    """Objeto JSON cuyos pares (clave, valor) se producen al serializar."""

    def __init__(self, gen_fn):
        self.gen_fn = gen_fn


def chunks(obj, depth=2):
    if isinstance(obj, Lazy):
        yield "{"
        first = True
        for k, v in obj.gen_fn():
            yield ("" if first else ",") + json.dumps(k) + ":"
            first = False
            yield from chunks(v, depth - 1)
        yield "}"
    elif depth > 0 and isinstance(obj, dict):
        yield "{"
        first = True
        for k in obj:
            yield ("" if first else ",") + json.dumps(k) + ":"
            first = False
            yield from chunks(obj[k], depth - 1)
        yield "}"
    elif depth > 0 and isinstance(obj, list):
        yield "["
        for i, v in enumerate(obj):
            if i:
                yield ","
            yield from chunks(v, depth - 1)
        yield "]"
    else:
        yield json.dumps(obj)
