# tlsctx.py — Contexto TLS de MicroPython ≥1.23 (ssl.SSLContext) con respaldo
# a ssl.wrap_socket para firmwares viejos. Lo usan el modo envío (runner) y la
# prueba de TLS en vivo (tlstest).
_ca_cache = {}


def ca(name):
    if name not in _ca_cache:
        with open("/certs/%s.pem" % name, "rb") as f:
            _ca_cache[name] = f.read()
    return _ca_cache[name]


def context(ca_name, verify):
    """ssl.SSLContext cliente, o None si el firmware no lo tiene."""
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
