#!/usr/bin/env python3
"""check_services.py — Prueba desde el PC el Apps Script y el bot de Telegram.

Lee device/secrets.py (no imprime los tokens). Solo usa la biblioteca estándar.

  python tools/check_services.py            prueba Apps Script (sin escribir) y
                                            manda un mensaje de prueba por Telegram
  python tools/check_services.py --chat-id  lista los chats que le escribieron al
                                            bot (para obtener TELEGRAM_CHAT_ID)

Ver docs/ENVIO_REAL.md.
"""
import argparse
import json
import os
import runpy
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECRETS = os.path.join(ROOT, "device", "secrets.py")
PLACEHOLDERS = ("XXXX", "cambiar-este-token", "123456:ABC...", "123456789", "")


def load():
    if not os.path.exists(SECRETS):
        raise SystemExit("No existe device/secrets.py (copiar de device/secrets_example.py).")
    return runpy.run_path(SECRETS)


def missing(v):
    return not v or v in PLACEHOLDERS or "XXXX" in v


def http(url, data=None, timeout=30):
    """GET o POST JSON. urllib sigue el 302 de Apps Script con un GET, como el gateway."""
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def check_apps_script(s):
    url, token = s.get("APPS_SCRIPT_URL", ""), s.get("APPS_SCRIPT_TOKEN", "")
    print("Apps Script")
    if missing(url) or missing(token):
        print("  ✗ faltan APPS_SCRIPT_URL / APPS_SCRIPT_TOKEN en secrets.py")
        return False
    if not url.rstrip("/").endswith("/exec"):
        print("  ⚠ la URL debería terminar en /exec (la de /dev solo sirve con tu sesión)")
    st, txt = http(url, {"token": token, "test": True})
    try:
        j = json.loads(txt)
    except ValueError:
        print("  ✗ HTTP %d, la respuesta no es JSON (¿acceso no es 'Cualquier persona'?):" % st)
        print("    " + txt[:200].replace("\n", " "))
        return False
    if j.get("ok"):
        print("  ✓ token aceptado; hoja: %s" % j.get("sheet"))
        return True
    print("  ✗ %s" % j.get("error"))
    if j.get("error") == "token":
        print("    El TOKEN de las propiedades del script no coincide con APPS_SCRIPT_TOKEN.")
    return False


def tg(s, method, **params):
    url = "https://api.telegram.org/bot%s/%s" % (s.get("TELEGRAM_BOT_TOKEN", ""), method)
    if params:
        url += "?" + urllib.parse.urlencode(params)
    st, txt = http(url)
    try:
        return json.loads(txt)
    except ValueError:
        return {"ok": False, "description": "HTTP %d" % st}


def check_telegram(s):
    print("Telegram")
    if missing(s.get("TELEGRAM_BOT_TOKEN", "")):
        print("  ✗ falta TELEGRAM_BOT_TOKEN en secrets.py")
        return False
    me = tg(s, "getMe")
    if not me.get("ok"):
        print("  ✗ token del bot rechazado: %s" % me.get("description"))
        return False
    print("  ✓ bot @%s" % me["result"]["username"])
    chat = str(s.get("TELEGRAM_CHAT_ID", ""))
    if missing(chat):
        print("  ✗ falta TELEGRAM_CHAT_ID: escríbele al bot y corre --chat-id")
        return False
    r = tg(s, "sendMessage", chat_id=chat, text="Clima Casa: prueba de conexión ✓")
    if r.get("ok"):
        print("  ✓ mensaje de prueba enviado al chat %s" % chat)
        return True
    print("  ✗ %s" % r.get("description"))
    return False


def list_chats(s):
    r = tg(s, "getUpdates")
    if not r.get("ok"):
        raise SystemExit("✗ %s" % r.get("description"))
    seen = {}
    for u in r["result"]:
        m = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
        c = m.get("chat")
        if c:
            seen[c["id"]] = c.get("title") or " ".join(
                x for x in (c.get("first_name"), c.get("last_name")) if x) or c.get("type")
    if not seen:
        print("Sin mensajes recientes: abre el chat con el bot, envía 'hola' y repite.")
    for cid, name in seen.items():
        print("TELEGRAM_CHAT_ID = \"%s\"   # %s" % (cid, name))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--chat-id", action="store_true", help="listar chats para TELEGRAM_CHAT_ID")
    a = ap.parse_args()
    s = load()
    if a.chat_id:
        list_chats(s)
        return
    ok = check_apps_script(s)
    ok = check_telegram(s) and ok
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
