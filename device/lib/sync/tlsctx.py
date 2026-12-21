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
#   - cada certificado de un PEM se carga APARTE (0.7.8): gts.pem trae dos raíces
#     (GTS R1 RSA-4096 y GTS R4 EC P-384; analizar R4 ya hace cálculo de curva
#     con el acelerador MPI). Se lee el archivo una vez para ubicar los bloques y
#     luego cada bloque con seek + read (el pico de Python no sube).
#   - MicroPython 1.23 convierte CUALQUIER error de mbedtls_x509_crt_parse (memoria
#     incluida) en ValueError("invalid cert"): por eso un fallo al cargar sale como
#     CAError con el diagnóstico (archivo, certificado, tamaños, BEGIN/END, memoria,
#     tiempo desde el arranque y contextos/handshakes desde el arranque) y el
#     contexto a medias se suelta y se recoge en el acto.
import gc

_ctx = None
_key = None


BEGIN = b"-----BEGIN CERTIFICATE-----"
END = b"-----END CERTIFICATE-----"


class CAError(ValueError):
    """Fallo al cargar una CA; .info: el diagnóstico (dict)."""

    def __init__(self, info):
        super().__init__("ca %s: %s" % (info["file"], info["err"]))
        self.info = info


ROOT = "/certs"


def path(name):
    return "%s/%s.pem" % (ROOT, name)


def ca(name):
    """Lee el PEM (bytes). No se guarda: quien lo pide lo suelta tras usarlo."""
    with open(path(name), "rb") as f:
        return f.read()


def blocks(pem):
    """[(inicio, fin)] de cada certificado del PEM y n.º de BEGIN (para el
    diagnóstico: un PEM leído a medias tiene menos END que BEGIN)."""
    out, i = [], 0
    while True:
        a = pem.find(BEGIN, i)
        if a < 0:
            break
        b = pem.find(END, a)
        if b < 0:
            break
        i = b + len(END)
        out.append((a, i))
    return out, pem.count(BEGIN)


def _info(name, size, bl, nbegin, k, err):
    """Diagnóstico de un fallo al cargar (0.7.8)."""
    import os

    from core import clock
    from system import health

    try:
        st = os.stat(path(name))[6]
    except OSError:
        st = None
    f, b, _ = health.idf()
    return {"file": path(name), "size": size, "stat": st, "certs": len(bl),
            "begin": nbegin, "pem_ok": bool(bl) and len(bl) == nbegin and size == st,
            "cert": k + 1, "cert_len": bl[k][1] - bl[k][0] if k < len(bl) else None,
            "err": repr(err)[:40], "up_s": clock.uptime_s(), "ctx_n": health.tls_ctx,
            "first": health.tls_ctx == 1, "hs_n": health.tls_hs, "idf": f, "big": b,
            "gc_free": gc.mem_free()}


def _load(ctx, name):
    """Carga los certificados de /certs/<name>.pem de a uno (0.7.8)."""
    with open(path(name), "rb") as fh:
        pem = fh.read()
        size = len(pem)
        bl, nbegin = blocks(pem)
        pem = None
        gc.collect()
        if not bl or len(bl) != nbegin:
            raise CAError(_info(name, size, bl, nbegin, 0, ValueError("PEM incompleto")))
        for k, (a, b) in enumerate(bl):
            fh.seek(a)
            blk = fh.read(b - a)
            try:
                ctx.load_verify_locations(cadata=blk)   # mbedTLS la copia a ESP-IDF
            except (ValueError, OSError) as e:
                blk = None
                raise CAError(_info(name, size, bl, nbegin, k, e))
            blk = None


def context(ca_name, verify):
    """ssl.SSLContext cliente NUEVO, o None si el firmware no lo tiene."""
    import ssl

    if not hasattr(ssl, "SSLContext"):
        return None
    from system import health

    gc.collect()
    health.tls_ctx += 1                  # contextos desde el arranque (diagnóstico)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if verify:
        ctx.verify_mode = ssl.CERT_REQUIRED
        try:
            for name in (ca_name if isinstance(ca_name, tuple) else (ca_name,)):
                _load(ctx, name)
                gc.collect()
        except CAError:
            ctx = None                   # el finalizador libera la cadena a medias
            gc.collect()
            raise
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
