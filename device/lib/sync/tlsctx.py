# tlsctx.py — Contexto TLS de MicroPython ≥1.23 (ssl.SSLContext) con respaldo
# a ssl.wrap_socket para firmwares viejos. Lo usan el modo envío (runner), la
# prueba de TLS en vivo (tlstest) y el envío en vivo (live/post).
#
# 0.7.3: get() reutiliza UN contexto por CA (p. ej. script.google.com y su
# redirección a script.googleusercontent.com comparten la CA "gts"): la CA se
# analiza una sola vez por envío. drop() lo libera al terminar (en reposo no
# queda nada de TLS en memoria).
_ca_cache = {}
_ctx_cache = {}


def ca(name):
    if name not in _ca_cache:
        with open("/certs/%s.pem" % name, "rb") as f:
            _ca_cache[name] = f.read()
    return _ca_cache[name]


def context(ca_name, verify):
    """ssl.SSLContext cliente NUEVO, o None si el firmware no lo tiene."""
    import ssl

    if not hasattr(ssl, "SSLContext"):
        return None
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if verify:
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_verify_locations(cadata=ca(ca_name))
    else:
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def get(ca_name, verify):
    """El contexto de esa CA, creado una vez y reutilizado hasta drop()."""
    k = (ca_name, bool(verify))
    c = _ctx_cache.get(k)
    if c is None:
        c = _ctx_cache[k] = context(ca_name, verify)
    return c


def drop():
    """Libera los contextos y los PEM leídos."""
    _ctx_cache.clear()
    _ca_cache.clear()


def wrap(sock, host, ca_name, verify):
    """Socket TCP conectado → socket TLS (handshake hecho)."""
    ctx = context(ca_name, verify)
    if ctx is not None:
        return ctx.wrap_socket(sock, server_hostname=host)
    import ssl

    kw = {"server_hostname": host}
    if verify:
        kw["cert_reqs"] = ssl.CERT_REQUIRED
        kw["cadata"] = ca(ca_name)
    return ssl.wrap_socket(sock, **kw)
