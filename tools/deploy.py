#!/usr/bin/env python3
"""deploy.py — Sube el firmware MicroPython de Clima Casa a la tarjeta por el REPL.

Esta tarjeta NO tiene download mode: el REPL es la única vía para cambiar el
código, y el watchdog de hardware (90 s) NO se detiene con soft reboot.
Desde 0.5.6 la app desactiva Ctrl-C (ruido en RX0 sin USB): para detenerla se
le envía por el serial una ORDEN de 17 bytes (TOKEN_SAFE, ver
device/lib/system/console.py). Cada despliegue sigue esta secuencia:

  1. envía la orden: la app crea /safemode y hace machine.reset() (reset de
     hardware: apaga el WDT). Si la tarjeta ya está en el REPL o tiene un
     firmware anterior, se usa el camino viejo (Ctrl-C + /safemode + reset);
  2. espera el arranque en modo seguro (main.py no inicia la app ni el WDT) y
     llama a safemode.hold(): el modo seguro volvería solo al normal a los
     10 min; con hold() el plazo pasa a 30 min;
  3. copia los archivos (lib/ y app.py precompilados a .mpy con mpy-cross 1.22,
     www/ comprimido con gzip) y borra la variante .py/.mpy que sobre;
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
  python tools/deploy.py sync         reinicia en MODO ENVÍO ahora (sin BLE ni web)
                                      y abre el monitor serial para ver el resultado

Puerto: --port COM7 (por defecto), o variable de entorno CLIMA_PORT
(p. ej. /dev/ttyUSB0 en Linux).

⚠ Cierra Thonny (o cualquier monitor serial) antes: el puerto COM solo admite
un programa a la vez.

Requisitos: pip install -r tools/requirements.txt  (mpremote, mpy-cross==1.22.2)
"""
import argparse
import gzip
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEVICE = os.path.join(ROOT, "device")
BUILD = os.path.join(ROOT, "build", "device")

# Se suben como .py: main/boot los busca el intérprete por nombre y secrets se
# edita a mano en la tarjeta. config.py SÍ se precompila (ahorra RAM al
# importarlo): para cambiarlo, editar en el PC y volver a desplegar.
KEEP_PY = {"main.py", "boot.py", "secrets.py"}
# Módulos que ya no existen: se borran de la tarjeta en cada despliegue.
OBSOLETE = ("lib/system/tlsprobe", "lib/system/reset", "lib/system/wdt", "lib/system/mem")
# No se suben: referencia o plantillas.
SKIP_DIRS = {"legacy", "__pycache__"}
SKIP_FILES = {"secrets_example.py"}
# Archivos del usuario en la tarjeta que nunca se tocan.
PRESERVE = {"Clean_Max31865.py", "Dirty_Max31865.py"}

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


def _thonny_hint():
    print("\n⚠ ¿Thonny u otro monitor serial está abierto? Ciérralo: el puerto solo admite"
          " un programa a la vez.", file=sys.stderr)


def mpremote(port, *args, check=True, quiet=False):
    cmd = [sys.executable, "-m", "mpremote", "connect", port] + list(args)
    r = subprocess.run(cmd, capture_output=quiet, text=True)
    if check and r.returncode != 0:
        if quiet:
            sys.stderr.write((r.stdout or "") + (r.stderr or ""))
        _thonny_hint()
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
            if expect in seen:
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


# Se ejecuta EN la tarjeta (modo seguro, sin WDT ni radios): importa los
# módulos de la app uno a uno y mide la memoria viva del montón de Python.
MEMPROFILE = r"""
import gc
try:
    import esp32
except ImportError:
    esp32 = None
def big():
    if esp32 is None:
        return 0
    return max(b for _t, _f, b, _m in esp32.idf_heap_info(esp32.HEAP_DATA))
# Primero los módulos del sistema (congelados o en C): así su costo no se
# atribuye al primer módulo de la app que los importa.
BASE = ("micropython", "struct", "json", "machine", "asyncio", "network", "bluetooth",
        "ntptime", "socket", "ssl")
MODS = BASE + ("config", "core.clock", "core.timeutil", "system.log", "system.rtcstate",
        "system.health", "system.bootinfo", "system.console", "system.events", "core.channels", "core.jump", "core.latest", "ble.bthome", "ble.sensors",
        "storage.record", "storage.store", "core.aggregate", "core.settings", "core.history", "system.led", "system.wifi",
        "system.ntp", "sync.trigger", "rtd.pt100", "rtd.max31865", "rtd.manager",
        "web.jsonstream", "ble.capture", "ble.scanner", "web.query", "web.server", "web.watchdog", "web.api", "app", "sync.runner")
gc.collect()
base = gc.mem_alloc()
print("MEMPROFILE inicio: vivo %d B, bloque idf %d B" % (base, big()))
for m in MODS:
    gc.collect()
    a = gc.mem_alloc()
    try:
        __import__(m)
        err = ""
    except Exception as e:
        err = " ERROR %r" % e
    gc.collect()
    b = gc.mem_alloc()
    print("  %-16s +%6d B   vivo %6d B   bloque idf %6d%s" % (m, b - a, b, big(), err))
print("MEMPROFILE total: %d B vivos tras importar todo (montón inicial de Python: 57344 B)" % b)
"""


def memprofile(port):
    enter_safe(port)
    print("→ midiendo importaciones en la tarjeta…")
    mpremote(port, "exec", MEMPROFILE, check=False)
    leave_safe(port)


# ---------------------------------------------------------------- compilación

def find_mpy_cross():
    exe = shutil.which("mpy-cross")
    cmd = [exe] if exe else [sys.executable, "-m", "mpy_cross"]
    try:
        out = subprocess.run(cmd + ["--version"], capture_output=True, text=True).stdout
    except OSError:
        return None, ""
    if "v6.2" not in out:
        return None, out.strip()
    return cmd, out.strip()


def build(use_mpy):
    """Arma build/device/: lista de (archivo_local, ruta_en_tarjeta)."""
    if os.path.isdir(BUILD):
        shutil.rmtree(BUILD)
    os.makedirs(BUILD)
    mpy_cmd = None
    if use_mpy:
        mpy_cmd, ver = find_mpy_cross()
        if mpy_cmd is None:
            print("⚠ mpy-cross 1.22 (mpy v6.2) no encontrado%s; se suben .py."
                  " Instala: pip install mpy-cross==1.22.2" % (" (hay: %s)" % ver if ver else ""))
    files = []
    for dirpath, dirnames, filenames in os.walk(DEVICE):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        rel_dir = os.path.relpath(dirpath, DEVICE).replace(os.sep, "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        for name in sorted(filenames):
            if name in SKIP_FILES or name.endswith((".pyc", ".gz")) or name.startswith("."):
                continue
            src = os.path.join(dirpath, name)
            remote = (rel_dir + "/" + name) if rel_dir else name
            dst_dir = os.path.join(BUILD, rel_dir)
            os.makedirs(dst_dir, exist_ok=True)
            if rel_dir.startswith("www"):
                dst = os.path.join(dst_dir, name + ".gz")
                with open(src, "rb") as fi, gzip.open(dst, "wb", 9) as fo:
                    fo.write(fi.read())
                files.append((dst, remote + ".gz"))
            elif name.endswith(".py") and mpy_cmd and name not in KEEP_PY:
                dst = os.path.join(dst_dir, name[:-3] + ".mpy")
                subprocess.run(mpy_cmd + ["-o", dst, "-s", remote, src], check=True)
                files.append((dst, remote[:-3] + ".mpy"))
            else:
                dst = os.path.join(dst_dir, name)
                shutil.copy2(src, dst)
                files.append((dst, remote))
    return files


def counterpart(remote):
    """Ruta que hay que borrar en la tarjeta para que no quede una versión vieja."""
    if remote.endswith(".mpy"):
        return remote[:-4] + ".py"
    if remote.endswith(".py") and remote.split("/")[-1] not in KEEP_PY:
        return remote[:-3] + ".mpy"
    if remote.endswith(".gz"):
        return remote[:-3]
    return None


def deploy(port, use_mpy):
    files = build(use_mpy)
    secrets = os.path.join(DEVICE, "secrets.py")
    if not os.path.exists(secrets):
        print("⚠ device/secrets.py no existe: se conserva el que haya en la tarjeta."
              " (Plantilla: device/secrets_example.py)")
    total = sum(os.path.getsize(f) for f, _ in files)
    print("→ %d archivos, %.1f KB" % (len(files), total / 1024))

    enter_safe(port)

    dirs = sorted({"/" + r.rsplit("/", 1)[0] for _, r in files if "/" in r}, key=len)
    stale = [counterpart(r) for _, r in files]
    stale += [o + ext for o in OBSOLETE for ext in (".py", ".mpy")]
    stale = ["/" + s for s in stale if s and s.split("/")[-1] not in PRESERVE]
    prep = ("import os\nfor d in %r:\n try:\n  os.mkdir(d)\n except OSError:\n  pass\n"
            "for f in %r:\n try:\n  os.remove(f)\n except OSError:\n  pass\n") % (dirs, stale)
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

    r = mpremote(port, "exec", "import os; s=os.statvfs('/'); print(s[0]*s[3]//1024)",
                 check=False, quiet=True)
    if r.stdout.strip().isdigit():
        print("  espacio libre en la tarjeta: %s KB" % r.stdout.strip())

    leave_safe(port)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("action", nargs="?", default="deploy",
                    choices=("deploy", "safe", "run", "logs", "lasterror", "memprofile", "sync"))
    ap.add_argument("--port", default=os.environ.get("CLIMA_PORT", "COM7"),
                    help="puerto serial (por defecto COM7 o $CLIMA_PORT)")
    ap.add_argument("--no-mpy", action="store_true", help="subir .py sin compilar")
    a = ap.parse_args()

    import importlib.util

    if importlib.util.find_spec("mpremote") is None:
        raise SystemExit(
            "Falta mpremote en este Python (%s).\nInstálalo en ESTE intérprete:\n"
            "  \"%s\" -m pip install -r tools/requirements.txt\n"
            "o ejecuta deploy.py con el Python donde ya está instalado." % (sys.executable,
                                                                         sys.executable))
    if a.action == "deploy" and not a.no_mpy and find_mpy_cross()[0] is None:
        raise SystemExit(
            "Falta mpy-cross 1.22 en este Python (%s). Subir .py sin compilar gasta más RAM\n"
            "al importar (y en esta tarjeta la RAM es el límite). Instálalo:\n"
            "  \"%s\" -m pip install mpy-cross==1.22.2\n"
            "o usa --no-mpy para subir .py a propósito." % (sys.executable, sys.executable))
    print("Puerto: %s  (⚠ cierra Thonny antes de continuar)" % a.port)
    if a.action == "deploy":
        deploy(a.port, not a.no_mpy)
    elif a.action == "safe":
        enter_safe(a.port)
    elif a.action == "run":
        leave_safe(a.port)
    elif a.action == "sync":
        print("→ reinicio en modo envío (sync=1 en la RTC)…")
        if send_order(a.port, TOKEN_SYNC, b"clima-casa:") != "ok":
            mpremote(a.port, "exec", "--no-follow", SYNC_CODE, check=False, quiet=True)
            time.sleep(1)
        print("Monitor serial; Ctrl-] para salir. El modo envío dura como mucho"
              " SYNC_MAX_S y vuelve solo al modo normal.")
        subprocess.run([sys.executable, "-m", "mpremote", "connect", a.port, "resume", "repl"])
    elif a.action == "logs":
        print("Monitor serial; Ctrl-] para salir. Lo que escribas (Ctrl-C incluido) la app"
              " lo ignora; solo cuenta en /api/status → console.")
        subprocess.run([sys.executable, "-m", "mpremote", "connect", a.port, "resume", "repl"])
    elif a.action == "memprofile":
        memprofile(a.port)
    elif a.action == "lasterror":
        enter_safe(a.port)
        mpremote(a.port, "fs", "cat", ":lasterror.txt", check=False)
        print("--- /events.txt (epoch unix, s desde el arranque, tipo, detalle)")
        mpremote(a.port, "fs", "cat", ":events.txt", check=False)
        leave_safe(a.port)


if __name__ == "__main__":
    main()
