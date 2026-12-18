# query.py — Petición HTTP y decodificación de la query (lógica pura).


class Request:
    def __init__(self, method, path, query, headers=None):
        self.method = method
        self.path = path
        self.query = query
        self.headers = headers or {}
        self.body = None


def unquote(s):
    """Decodifica %XX y '+' (lo que manda URLSearchParams del navegador)."""
    if "%" not in s and "+" not in s:
        return s
    s = s.replace("+", " ")
    parts = s.split("%")
    out = bytearray(parts[0].encode())
    for p in parts[1:]:
        try:
            out.append(int(p[:2], 16))
            out.extend(p[2:].encode())
        except ValueError:
            out.extend(b"%" + p.encode())
    return bytes(out).decode()


def parse_query(q):
    out = {}
    for part in q.split("&"):
        if part:
            k, _, v = part.partition("=")
            out[unquote(k)] = unquote(v)
    return out


def nodelay(writer):
    """TCP_NODELAY en el socket del cliente (MicroPython ≥1.23 en ESP32): cada
    trozo de la respuesta sale sin esperar el ACK del anterior (Nagle)."""
    try:
        import socket

        writer.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return True
    except (AttributeError, OSError, ImportError):
        return False
