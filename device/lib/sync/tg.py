# tg.py — sendMessage de Telegram (fase 5, 0.8.0) desde la cola en flash.
#
# Corre dentro de sync/post.py, con su Conn: el contexto ya trae la CA de
# Telegram (gts + godaddy en un solo SSLContext). Cada mensaje es un salto
# HTTP/1.0 (POST /bot<token>/sendMessage) cuyo cuerpo JSON sale por el búfer
# fijo de conn.Out: el prefijo, el texto leído del archivo en trozos de CHUNK y
# "}". El archivo se borra solo con HTTP 200; si no, se deja para el envío
# siguiente (sin duplicar: el nombre es la clave) y se corta aquí.
import json
import time

import config
from alerts import outbox
from sync.conn import hop

CHUNK = 128


def creds():
    """(token, chat_id) de secrets.py, o None si faltan o son la plantilla."""
    try:
        import secrets

        tok = getattr(secrets, "TELEGRAM_BOT_TOKEN", "") or ""
        chat = str(getattr(secrets, "TELEGRAM_CHAT_ID", "") or "")
    except ImportError:
        return None
    if ":" not in tok or "ABC" in tok or not chat or chat == "123456789":
        return None
    return tok, chat


def wanted(kinds=None, force=False):
    # (cuenta también los registros sin armar: render los arma antes de mandar)
    """¿Hay algo que mandar? (TG_ENABLED salvo force, credenciales y cola)."""
    return (force or config.TG_ENABLED) and creds() is not None and bool(outbox.pending(kinds))


async def flush(c, res, kinds=None, until=None, limit=None):
    """Manda la cola (o solo esos tipos). until: ticks_ms límite para EMPEZAR un
    mensaje. → n.º enviados; res["tg"] = {"sent", "left", "error"}."""
    tok, chat = creds()
    names = [n for n in outbox.pending(kinds) if not outbox.is_spec(n)]   # ya armados
    r = {"sent": 0, "left": len(names)}
    res["tg"] = r
    pre = '{"chat_id":%s,"disable_web_page_preview":true,"text":' % json.dumps(chat)
    for name in names[:limit or config.TG_PER_SEND]:
        if until is not None and time.ticks_diff(until, time.ticks_ms()) < 0:
            r["error"] = "sin tiempo"
            break
        p = outbox.path(name)
        length = len(pre) + outbox.size(name) + 1

        async def write(out, p=p):
            await out.put(pre)
            with open(p, "rb") as f:
                while True:
                    b = f.read(CHUNK)
                    if not b:
                        break
                    await out.put(b)
            await out.put("}")

        st, resp, sent, ms = await hop(c, config.SYNC_TG_HOST, "POST",
                                       "/bot%s/sendMessage" % tok, (length, write))
        res["bytes"] += sent
        res["hops"].append(["tg:" + name[-1], st, ms, c.big])
        if st != 200 or not resp.data().startswith(b'{"ok":true'):
            r["error"] = "HTTP %d %s" % (st, bytes(resp.data()[:40]))
            break
        outbox.done(name)
        r["sent"] += 1
        r["left"] -= 1
    return r["sent"]
