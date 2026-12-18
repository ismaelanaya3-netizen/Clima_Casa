"""deploy_build.py — Arma build/device/ para tools/deploy.py: lib/ y app.py a .mpy con
mpy-cross (misma versión que la tarjeta: 1.23), www/ en gzip; y las rutas que hay que
preparar en la tarjeta.
"""
import gzip
import os
import shutil
import subprocess
import sys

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

# Versión de MicroPython que corre la tarjeta (decisión 0.6.1: nos quedamos en 1.23).
# mpy-cross debe ser de la MISMA versión mayor.menor: lo verifica deploy.py contra
# sys.implementation de la tarjeta antes de copiar.
BOARD_MPY = "1.23.0"
PIP_MPY_CROSS = "mpy-cross==1.23.0"


def version_of(text):
    """'MicroPython v1.23.0 on …' / '1.23.0' → (1, 23, 0), o None."""
    import re

    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def same_minor(a, b):
    return a is not None and b is not None and a[:2] == b[:2]


def find_mpy_cross():
    """→ (comando, texto de --version); comando None si falta o no emite mpy v6.3."""
    exe = shutil.which("mpy-cross")
    cmd = [exe] if exe else [sys.executable, "-m", "mpy_cross"]
    try:
        out = subprocess.run(cmd + ["--version"], capture_output=True, text=True).stdout
    except OSError:
        return None, ""
    if "v6.3" not in out:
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
            print("⚠ mpy-cross (mpy v6.3) no encontrado%s; se suben .py."
                  " Instala: pip install %s" % (" (hay: %s)" % ver if ver else "",
                                                PIP_MPY_CROSS))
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


def remote_dirs(remotes):
    """Todas las carpetas que necesitan esas rutas, padres incluidos, de la más corta a
    la más larga ("lib/core/x.mpy" → /lib, /lib/core)."""
    out = set()
    for r in remotes:
        parts = r.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            out.add("/" + "/".join(parts[:i]))
    return sorted(out, key=lambda d: (d.count("/"), d))


# Crea las carpetas en la tarjeta ignorando solo «ya existe» (EEXIST); cualquier
# otro error se informa y el despliegue se detiene antes de copiar.
MKDIRS = ("import os\nbad=[]\nfor d in %r:\n try:\n  os.mkdir(d)\n except OSError as e:\n"
          "  if e.errno != 17:\n   bad.append((d, e.errno))\nprint('MKDIR_FAIL', bad)")


def check_versions(port, use_mpy, mpremote):
    """MicroPython de la tarjeta vs mpy-cross: un .mpy de otra versión puede no
    importar (o importar con otro bytecode). → (None si está bien o el motivo,
    build congelado {'version','commit','dirty'} o None con el firmware genérico)."""
    import firmware

    r = mpremote(port, "exec", firmware.PROBE, check=False, quiet=True)
    out = r.stdout or ""
    board, frozen = firmware.parse_probe(out)
    if board is None:
        return "no se pudo leer la versión de MicroPython de la tarjeta: %s" % out.strip(), None
    print("  tarjeta: MicroPython %d.%d.%d, %s" % (board + (
        "firmware propio %s (commit %s)" % (frozen["version"], frozen["commit"])
        if frozen else "firmware genérico",)))
    why = _check_cross(board, use_mpy)
    return why, frozen


def _check_cross(board, use_mpy):
    if not same_minor(board, version_of(BOARD_MPY)):
        print("  ⚠ el proyecto está probado en %s (ver TROUBLESHOOTING → Versiones)"
              % BOARD_MPY)
    if not use_mpy:
        return None
    cross = version_of(find_mpy_cross()[1])
    if not same_minor(board, cross):
        return ("mpy-cross %s no corresponde a la tarjeta (%d.%d.%d). Instala la misma"
                " versión:\n  \"%s\" -m pip install mpy-cross==%d.%d.%d\n(o --no-mpy)"
                % ("%d.%d.%d" % cross if cross else "?", board[0], board[1], board[2],
                   sys.executable, board[0], board[1], board[2]))
    return None
