# tlsctx.py — Contexto TLS de MicroPython ≥1.23 (ssl.SSLContext) con respaldo
# a ssl.wrap_socket para firmwares viejos. Lo usan el modo envío (runner), la
# prueba de TLS en vivo (tlstest) y el envío en vivo (live/post).
#
# Memoria (0.7.4). El SSLContext vive en el montón de PYTHON (~2,2 KB: lleva
# dentro la config de mbedTLS, la entropía y el DRBG); lo que mbedTLS reserva al
# analizar la CA y en el handshake va al montón de ESP-IDF. Por eso:
#   - el PEM NO se guarda: se lee, se analiza y se suelta (gts.pem son 2,7 KB);
#   - gc.collect() justo antes de crear el contexto;
#   - get() deja UN solo contexto vivo (pedir otra CA libera el anterior) y se
#     reutiliza entre hosts de la misma CA (script.google.com y su redirección);
#   - drop() lo libera al terminar el envío.
#   - varias CA en UN contexto (0.7.7): ca_name puede ser una tupla, p. ej.
#     ("gts", "godaddy") para un envío a Google y a Telegram: load_verify_locations
#     AGREGA a la cadena (mbedtls_x509_crt_parse), así que se cargan de a un PEM
#     (el pico de Python no sube) y no hace falta crear otro contexto a mitad del
#     envío (ahí crecía el montón en tlstest 0.7.6).
import gc

_ctx = None
_key = None


def ca(name):
    """Lee el PEM (bytes). No se guarda: quien lo pide lo suelta tras usarlo."""
    with open("/certs/%s.pem" % name, "rb") as f:
        return f.read()


def context(ca_name, verify):
    """ssl.SSLContext cliente NUEVO, o None si el firmware no lo tiene."""
    import ssl

    if not hasattr(ssl, "SSLContext"):
        return None
    gc.collect()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if verify:
        ctx.verify_mode = ssl.CERT_REQUIRED
        for name in (ca_name if isinstance(ca_name, tuple) else (ca_name,)):
            pem = ca(name)
            ctx.load_verify_locations(cadata=pem)   # mbedTLS la copia a ESP-IDF
            pem = None
            gc.collect()
    else:
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def get(ca_name, verify):
    """El contexto de esa CA: creado una vez y reutilizado hasta drop() o hasta
    que se pida otra CA (entonces se libera el anterior antes de crear el nuevo)."""
    global _ctx, _key
    k = (ca_name, bool(verify))
    if _key != k or _ctx is None:
        drop()
        _ctx = context(ca_name, verify)
        _key = k
    return _ctx


def drop():
    """Libera el contexto (y con él la CA analizada en ESP-IDF)."""
    global _ctx, _key
    _ctx = _key = None
    gc.collect()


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
