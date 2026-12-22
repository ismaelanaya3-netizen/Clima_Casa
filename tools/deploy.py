#!/usr/bin/env python3
"""deploy.py — Sube el firmware MicroPython de Clima Casa a la tarjeta por el REPL.

El código se sube por el REPL (el firmware se flashea aparte con esptool: ver
docs/TROUBLESHOOTING.md → Flasheo), y el watchdog de hardware (90 s) NO se
detiene con soft reboot.
Desde 0.5.6 la app desactiva Ctrl-C (ruido en RX0 sin USB): para detenerla se
le envía por el serial una ORDEN de 17 bytes (TOKEN_SAFE, ver
device/lib/system/console.py). Cada despliegue sigue esta secuencia:

  1. envía la orden: la app crea /safemode y hace machine.reset() (reset de
     hardware: apaga el WDT). Si la tarjeta ya está en el REPL o tiene un
     firmware anterior, se usa el camino viejo (Ctrl-C + /safemode + reset);
  2. espera el arranque en modo seguro (main.py no inicia la app ni el WDT) y
     llama a safemode.hold(): el modo seguro volvería solo al normal a los
     10 min; con hold() el plazo pasa a 30 min;
  3. verifica que mpy-cross sea de la misma versión mayor.menor que la tarjeta
     (sys.implementation); si no, no copia nada y vuelve a la app;
     copia los archivos (lib/ y app.py precompilados a .mpy, www/ comprimido con
     gzip) y borra la variante .py/.mpy que sobre;
  4. borra /safemode y hace machine.reset(): arranca la app nueva.

Uso (desde la raíz del repo):
  python tools/deploy.py              despliegue completo
  python tools/deploy.py --no-mpy     sube .py sin compilar (más RAM al importar)
  python tools/deploy.py safe         solo entra a modo seguro (REPL libre)
  python tools/deploy.py run          sale del modo seguro y arranca la app
  python tools/deploy.py logs         monitor serial sin interrumpir (Ctrl-] sale)
  python tools/deploy.py lasterror    muestra /lasterror.txt y /events.txt
                                      (pasa por modo seguro y vuelve a la app)
  python tools/deploy.py memprofile   RAM que ocupa cada módulo al importarse
                                      (en modo seguro; al final arranca la app)
  python tools/deploy.py sync         un envío ahora (SYNC_MODE: en vivo o reinicio)
                                      y abre el monitor serial para ver el resultado
  python tools/deploy.py tlstest [--load http://192.168.1.6] [--path apps|tg|all|head|ca] [--gate]
                                 [--summary]   (0.8.0: con --path tg, resumen de prueba al chat)
                                      prueba de TLS en vivo SIN reiniciar (20 HTTPS
                                      con WiFi+BLE+web); --load simula el dashboard
                                      (ver tools/devtests.py)
  python tools/deploy.py firmware [--erase] [--bin X]
                                      flashea el firmware propio (115200; antes
                                      revisa la imagen contra la partición)
  python tools/deploy.py backup       copia /config.json, /data… a backup/
  python tools/deploy.py --hotfix     con firmware propio: sube también lib/ y
                                      app (y /lib/.override: /lib tapa lo congelado)

Firmware propio (0.7.0, ver docs/FIRMWARE.md): lib/, app y appboot van congelados;
deploy.py lo detecta (clima_build), no los sube y borra sus copias del VFS.

Tarjeta recién flasheada (sin main.py): la orden no tiene quién la reciba y el
REPL responde ">>>": se usa el camino viejo (raw REPL) y el despliegue sigue.

Puerto: --port COM7 (por defecto), o variable de entorno CLIMA_PORT
(p. ej. /dev/ttyUSB0 en Linux).

⚠ Cierra Thonny (o cualquier monitor serial) antes: el puerto COM solo admite
un programa a la vez.

Requisitos: pip install -r tools/requirements.txt  (mpremote 1.29.0, mpy-cross 1.23.0)
La tarjeta tiene MicroPython 1.23.0 (mpy v6.3): mpy-cross debe ser 1.23.x.
"""
import argparse
import os
import subprocess
import sys
import time

import firmware
from deploy_build import (DEVICE, MKDIRS, OBSOLETE, PIP_MPY_CROSS, PRESERVE, build,
                          check_versions, counterpart, find_mpy_cross, remote_dirs)

# Antes de reiniciar se anota el motivo en la memoria RTC (system/rtcstate):
# así el arranque siguiente informa app=deploy y no "hard?" (cuelgue).
RESET_CODE = ("import time, machine; machine.RTC().memory(b'why=deploy');"
              " time.sleep_ms(100); machine.reset()")
SYNC_CODE = ("import time, machine; machine.RTC().memory(b'why=sync_req;sync=1;sr=manual');"
             " time.sleep_ms(100); machine.reset()")
# Órdenes por la UART (iguales a device/lib/system/console.py; lo comprueba
# tests/test_console.py). Empiezan con "#": en el REPL son un comentario.
TOKEN_SAFE = b"#clima:safe:9d4e#"
TOKEN_SYNC = b"#clima:sync:9d4e#"
SAFE_ON = "f=open('/safemode','w'); f.write('deploy'); f.close()"
SAFE_OFF = "import os\ntry:\n os.remove('/safemode')\nexcept OSError:\n pass"


THONNY = ("⚠ ¿Thonny u otro monitor serial está abierto? Ciérralo: el puerto solo admite"
          " un programa a la vez.")
# Texto de mpremote/pyserial cuando el puerto está tomado o no existe.
_PORT_BUSY = ("failed to access", "could not open port", "access is denied", "permissionerror",
              "resource busy", "acceso denegado", "no se pudo abrir")


def _thonny_hint():
    print("\n" + THONNY, file=sys.stderr)


def diagnose(text):
    """Pista según la salida de mpremote (None si no hay una clara)."""
    t = (text or "").lower()
    if any(k in t for k in _PORT_BUSY):
        return THONNY
    if "no such file" in t or "enoent" in t:
        return ("⚠ Falta un archivo o una CARPETA en la tarjeta (o en el PC): revisa la ruta"
                " de la línea anterior.")
    if "could not enter raw repl" in t:
        return ("⚠ La tarjeta no entró al raw REPL: la app sigue corriendo o se reinició"
                " (prueba: python tools/deploy.py safe).")
    return None


def mpremote(port, *args, check=True, quiet=False):
    cmd = [sys.executable, "-m", "mpremote", "connect", port] + list(args)
    r = subprocess.run(cmd, capture_output=quiet, text=True)
    if check and r.returncode != 0:
        if quiet:
            out = (r.stdout or "") + (r.stderr or "")
            sys.stderr.write(out)
            hint = diagnose(out)
        else:                     # la salida ya se vio en pantalla: no se puede leer
            hint = ("(Si arriba dice «failed to access» o «could not open port»: " + THONNY
                    + ")")
        if hint:
            print("\n" + hint, file=sys.stderr)
        raise SystemExit("mpremote falló (código %d): %s" % (r.returncode, " ".join(args[:3])))
    return r


def hard_reset(port):
    """machine.reset() sin esperar respuesta (la conexión se corta)."""
    mpremote(port, "exec", "--no-follow", RESET_CODE, check=False, quiet=True)


# En modo seguro: alargar el plazo de vuelta automática (si el firmware lo tiene).
PROBE = ("try:\n from system import safemode\n safemode.hold()\nexcept ImportError:\n pass\n"
         "import os; print('SAFE' if 'safemode' in os.listdir('/') else 'APP')")


def open_serial(port):
    """Abre el puerto SIN reiniciar la tarjeta.

    pyserial abre con DTR y RTS activos y los suelta al cerrar: con el circuito
    de auto-reset del adaptador eso es un pulso en EN → POWERON_RESET (al abrir
    y otra vez al cerrar). mpremote, en Windows, los pone en False antes de
    abrir; aquí se hace igual en todos los sistemas.
    """
    import serial

    s = serial.Serial()
    s.port = port
    s.baudrate = 115200
    s.timeout = 0.1
    s.dtr = False         # DTR False = GPIO0 alto = arranque normal
    s.rts = False         # RTS False = EN alto = sin reset (también al cerrar)
    try:
        s.open()
    except serial.SerialException as e:
        _thonny_hint()
        raise SystemExit("No se pudo abrir %s: %s" % (port, e))
    close = s.close

    def safe_close():     # como mpremote 1.29: RTS antes que DTR, luego cerrar
        try:
            s.rts = False
            s.dtr = False
        except Exception:  # noqa: BLE001
            pass
        close()

    s.close = safe_close
    return s


def send_order(port, token, expect, timeout_s=20):
    """Repite la orden por el serial hasta ver `expect` en la salida.

    La orden se repite cada 0,25 s durante todo el plazo: si la tarjeta se
    reinicia (por el puerto, el WDT o un error), las copias enviadas antes de
    que arranque se pierden sin efecto, y las siguientes caen en la ventana de
    2 s de main.py o en la app ya corriendo (system/console.py). Si en la salida
    aparece un arranque (ROM "rst:" o "[main] clima-casa:"), se avisa.

    → "ok", "repl" (la tarjeta ya está en el REPL: la orden no aplica) o "timeout".
    """
    s = open_serial(port)
    seen = b""
    t0 = time.time()
    last = 0
    booted = False
    try:
        while time.time() - t0 < timeout_s:
            if time.time() - last >= 0.25:
                s.write(b"\r" + token + b"\r")
                last = time.time()
            seen = (seen + s.read(256))[-4096:]
            if not booted and (b"rst:0x" in seen or b"clima-casa:" in seen):
                booted = True
                i = seen.find(b"rst:0x")
                print("  · la tarjeta arrancó durante la orden%s" % (
                      " (" + seen[i:i + 30].split(b",")[0].decode("ascii", "replace") + ")"
                      if i >= 0 else ""))
            if any(e in seen for e in (expect if isinstance(expect, tuple) else (expect,))):
                return "ok"
            if b">>> " in seen and time.time() - t0 > 1.5:
                return "repl"
    finally:
        s.close()
    return "timeout"


def wait_safe(port, timeout_s=25):
    """Espera a que la tarjeta responda en modo seguro (existe /safemode)."""
    time.sleep(1)
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        r = mpremote(port, "exec", PROBE, check=False, quiet=True)
        if "SAFE" in (r.stdout or ""):
            return True
        time.sleep(2)
    return False


def enter_safe(port):
    print("→ orden de modo seguro por el serial…")
    r = send_order(port, TOKEN_SAFE, b"MODO SEGURO")
    if r != "ok":
        print("  (%s) → camino anterior: Ctrl-C, /safemode y machine.reset()…"
              % ("ya estaba en el REPL" if r == "repl" else "sin respuesta a la orden"))
        for i in range(3):
            r = mpremote(port, "exec", SAFE_ON, check=False, quiet=True)
            if r.returncode == 0:
                break
            print("  · no entró al raw REPL (intento %d/3); reintento en 2 s" % (i + 1))
            time.sleep(2)
        else:
            raise SystemExit("No se pudo detener la app. Mantén BOOT presionado, pulsa EN,"
                             " suelta BOOT a los ~3 s y vuelve a intentar.")
        hard_reset(port)
        time.sleep(4)  # ventana de 2 s de main.py + arranque
    if not wait_safe(port):
        raise SystemExit("La tarjeta no respondió en modo seguro. Mantén BOOT presionado,"
                         " pulsa EN y vuelve a intentar.")
    print("✓ modo seguro: WDT apagado, REPL libre (vuelve solo a la app en 30 min)")


def leave_safe(port):
    print("→ borrando /safemode y machine.reset()…")
    mpremote(port, "exec", SAFE_OFF, quiet=True)
    hard_reset(port)
    print("✓ la app arranca en ~3 s (ver: python tools/deploy.py logs)")


def deploy(port, use_mpy, hotfix=False):
    files = build(use_mpy)
    secrets = os.path.join(DEVICE, "secrets.py")
    if not os.path.exists(secrets):
        print("⚠ device/secrets.py no existe: se conserva el que haya en la tarjeta."
              " (Plantilla: device/secrets_example.py)")
    total = sum(os.path.getsize(f) for f, _ in files)
    print("→ %d archivos, %.1f KB" % (len(files), total / 1024))

    enter_safe(port)
    why, frozen = check_versions(port, use_mpy, mpremote)
    if why:
        leave_safe(port)
        raise SystemExit("✗ No se copió nada: " + why)
    if frozen:
        note = firmware.stale_note(frozen)
        if note:
            print(note)
        if not hotfix:      # lo congelado no se sube; sus copias en el VFS se borran
            files = [(f, r) for f, r in files if not firmware.is_frozen(r)]
            r = mpremote(port, "exec", firmware.CLEAN % (sorted(PRESERVE),), quiet=True)
            print("  ✓ firmware propio: lib/ y app congelados (%s .py/.mpy viejos borrados)"
                  % (r.stdout or "").split("CLEAN")[-1].strip())
    elif hotfix:
        print("  (firmware genérico: --hotfix no hace falta, lib/ se sube siempre)")

    # Carpetas primero, padres incluidos: en una tarjeta recién flasheada no existe ni
    # /lib (antes solo se creaban las que tienen archivos, y el error se ignoraba).
    dirs = remote_dirs(r for _, r in files)
    r = mpremote(port, "exec", MKDIRS % (dirs,), quiet=True)
    if "MKDIR_FAIL []" not in (r.stdout or ""):
        raise SystemExit("No se pudieron crear carpetas en la tarjeta: %s"
                         % (r.stdout or r.stderr).strip())
    print("  ✓ %d carpetas listas" % len(dirs))
    stale = [counterpart(r) for _, r in files]
    stale += [o + ext for o in OBSOLETE for ext in (".py", ".mpy")]
    stale = ["/" + s for s in stale if s and s.split("/")[-1] not in PRESERVE]
    prep = "import os\nfor f in %r:\n try:\n  os.remove(f)\n except OSError:\n  pass\n" % (stale,)
    mpremote(port, "exec", prep, quiet=True)

    # Copia en tandas (límite de largo de línea de comandos en Windows).
    batch = 12
    for i in range(0, len(files), batch):
        args = []
        for local, remote in files[i:i + batch]:
            if args:
                args.append("+")
            args += ["fs", "cp", local, ":" + remote]
        mpremote(port, *args, quiet=True)
        for _, remote in files[i:i + batch]:
            print("  ✓", remote)
    if frozen and hotfix:
        mpremote(port, "exec", firmware.OVERRIDE_ON, quiet=True)
        print("  ✓ /lib/.override: /lib tapa lo congelado hasta el próximo deploy sin --hotfix")

    r = mpremote(port, "exec", "import os; s=os.statvfs('/'); print(s[0]*s[3]//1024)",
                 check=False, quiet=True)
    if r.stdout.strip().isdigit():
        print("  espacio libre en la tarjeta: %s KB" % r.stdout.strip())

    leave_safe(port)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("action", nargs="?", default="deploy",
                    choices=("deploy", "safe", "run", "logs", "lasterror", "memprofile", "sync",
                             "tlstest", "firmware", "backup"))
    ap.add_argument("--port", default=os.environ.get("CLIMA_PORT", "COM7"),
                    help="puerto serial (por defecto COM7 o $CLIMA_PORT)")
    ap.add_argument("--no-mpy", action="store_true", help="subir .py sin compilar")
    ap.add_argument("--hotfix", action="store_true", help="firmware propio: subir también lib/")
    ap.add_argument("--erase", action="store_true", help="firmware: borrar toda la flash")
    ap.add_argument("--bin", default=firmware.BIN, help="firmware: imagen para 0x1000")
    ap.add_argument("--load", metavar="URL", help="tlstest: carga tipo dashboard contra"
                    " http://<ip> de la tarjeta durante la prueba")
    ap.add_argument("--path", choices=("apps", "tg", "all", "head", "ca"),
                    help="tlstest: camino (apps = Apps Script, 2 saltos; tg = Telegram;"
                    " all = los dos, 3 saltos; head = HEAD a los hosts de prueba;"
                    " ca = solo cargar las CA, sin red)")
    ap.add_argument("--gate", action="store_true", help="tlstest: con el gate del envío en"
                    " vivo (cuenta cuántos envíos irían al modo por reinicio)")
    ap.add_argument("--summary", action="store_true", help="tlstest (0.8.0, con --path tg o"
                    " all): manda al chat un resumen [PRUEBA] de las últimas 15 h, aunque"
                    " TG_ENABLED sea False")
    a = ap.parse_args()

    import importlib.util

    if a.action == "firmware":
        return firmware.flash(a.port, a.bin, a.erase)
    if importlib.util.find_spec("mpremote") is None:
        raise SystemExit(
            "Falta mpremote en este Python (%s).\nInstálalo en ESTE intérprete:\n"
            "  \"%s\" -m pip install -r tools/requirements.txt\n"
            "o ejecuta deploy.py con el Python donde ya está instalado." % (sys.executable,
                                                                         sys.executable))
    if a.action == "deploy" and not a.no_mpy and find_mpy_cross()[0] is None:
        raise SystemExit(
            "Falta mpy-cross (mpy v6.3) en este Python (%s). Subir .py sin compilar gasta\n"
            "más RAM al importar (y en esta tarjeta la RAM es el límite). Instálalo:\n"
            "  \"%s\" -m pip install %s\n"
            "o usa --no-mpy para subir .py a propósito." % (sys.executable, sys.executable,
                                                         PIP_MPY_CROSS))
    print("Puerto: %s  (⚠ cierra Thonny antes de continuar)" % a.port)
    if a.action == "deploy":
        deploy(a.port, not a.no_mpy, a.hotfix)
    elif a.action == "backup":
        enter_safe(a.port)
        firmware.backup(a.port, mpremote)
        leave_safe(a.port)
    elif a.action == "safe":
        enter_safe(a.port)
    elif a.action == "run":
        leave_safe(a.port)
    elif a.action == "sync":
        print("→ orden de envío (SYNC_MODE \"live\": en vivo; \"reboot\": reinicio en modo envío)…")
        # 0.7.4: la tarjeta confirma "[console] orden sync aceptada" y deja de
        # repetirse; con firmware anterior basta el arranque (modo por reinicio)
        if send_order(a.port, TOKEN_SYNC, (b"orden sync aceptada", b"clima-casa:")) != "ok":
            mpremote(a.port, "exec", "--no-follow", SYNC_CODE, check=False, quiet=True)
            time.sleep(1)
        print("Monitor serial; Ctrl-] para salir. En vivo: línea \"[sync] en vivo …\". Por"
              " reinicio: dura como mucho SYNC_MAX_S y vuelve solo al modo normal.")
        subprocess.run([sys.executable, "-m", "mpremote", "connect", a.port, "resume", "repl"])
    elif a.action == "logs":
        print("Monitor serial; Ctrl-] para salir. Lo que escribas (Ctrl-C incluido) la app"
              " lo ignora; solo cuenta en /api/status → console.")
        subprocess.run([sys.executable, "-m", "mpremote", "connect", a.port, "resume", "repl"])
    elif a.action == "memprofile":
        import devtests
        devtests.memprofile(a.port, enter_safe, leave_safe, mpremote)
    elif a.action == "tlstest":
        import devtests
        ok = devtests.tlstest(a.port, open_serial, a.load, path=a.path, gate=a.gate,
                              summary=a.summary)
        if not a.load:
            print("    (para el peor caso: repetir con --load http://<ip> o con el dashboard"
                  " abierto)")
        sys.exit(0 if ok else 1)
    elif a.action == "lasterror":
        enter_safe(a.port)
        mpremote(a.port, "fs", "cat", ":lasterror.txt", check=False)
        print("--- /events.txt (epoch unix, s desde el arranque, tipo, detalle)")
        mpremote(a.port, "fs", "cat", ":events.txt", check=False)
        leave_safe(a.port)


if __name__ == "__main__":
    main()
