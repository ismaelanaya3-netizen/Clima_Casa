#!/usr/bin/env python3
"""firmware.py — Firmware propio de Clima Casa (MicroPython 1.23.0 + código congelado).

  python tools/firmware.py build            compila en Docker (espressif/idf:v5.0.4)
                                            → firmware/out/clima-casa-firmware.bin
  python tools/firmware.py check [--bin X]  revisa la imagen (tamaño contra la partición
                                            de la app, tabla de particiones, SHA-256)

Para flashear: python tools/deploy.py firmware [--erase] [--bin X]   (115200 baudios)
Respaldo antes de un --erase: python tools/deploy.py backup
Ver docs/FIRMWARE.md.
"""
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "firmware", "out")
BIN = os.path.join(OUT, "clima-casa-firmware.bin")
IMAGE = "espressif/idf:v5.0.4"   # ESP-IDF de MicroPython 1.23.0
VOLUME = "clima-mp"              # fuente de MicroPython (se clona una vez)
BAUD = 115200                    # el CP2102 de esta placa falla a más velocidad
FLASH_AT = 0x1000                # firmware.bin = bootloader + tabla + app desde 0x1000
PT_AT = 0x8000
FLASH_SIZES = {0: "1MB", 1: "2MB", 2: "4MB", 3: "8MB", 4: "16MB"}

# Lo que va congelado en firmware/boards/CLIMA_CASA/manifest.py (rutas del VFS).
FROZEN = ("lib/", "app.py", "appboot.py")

# Sonda en la tarjeta: versión de MicroPython y, si hay firmware propio, su build.
PROBE = ("import sys\nprint('MPYVER %d.%d.%d' % sys.implementation.version[:3])\n"
         "try:\n import clima_build as b\n print('FROZEN', b.FW_VERSION, b.COMMIT, b.DIRTY)\n"
         "except ImportError:\n print('FROZEN -')\n")

# Con firmware propio, lo congelado que quede en el VFS lo tapa (raíz) o sobra (/lib):
# se borra todo .py/.mpy de /lib (salvo los de PRESERVE), app/appboot de la raíz y
# /lib/.override. Las carpetas vacías quedan (inofensivas).
CLEAN = ("import os\nkeep=%r\nn=0\n"
         "def walk(d):\n global n\n try:\n  ls=list(os.ilistdir(d))\n except OSError:\n  return\n"
         " for e in ls:\n  p=d+'/'+e[0]\n  if e[1]==0x4000:\n   walk(p)\n"
         "  elif e[0] not in keep and (e[0].endswith('.py') or e[0].endswith('.mpy') or e[0]=='.override'):\n"
         "   os.remove(p); n+=1\n"
         "walk('/lib')\n"
         "for f in ('/app.py','/app.mpy','/appboot.py','/appboot.mpy'):\n"
         " try:\n  os.remove(f); n+=1\n except OSError:\n  pass\n"
         "print('CLEAN', n)\n")
OVERRIDE_ON = "f=open('/lib/.override','w'); f.write('hotfix'); f.close(); print('OVERRIDE ok')"


def is_frozen(remote):
    return remote.startswith(FROZEN[0]) or remote.split(".")[0] + ".py" in FROZEN[1:]


def parse_probe(text):
    """Salida de PROBE → (versión (1, 23, 0) o None, {'version','commit','dirty'} o None)."""
    m = re.search(r"MPYVER (\d+)\.(\d+)\.(\d+)", text or "")
    ver = tuple(int(x) for x in m.groups()) if m else None
    m = re.search(r"FROZEN (\S+) (\S+) (\S+)", text or "")
    frozen = {"version": m.group(1), "commit": m.group(2),
              "dirty": m.group(3) == "True"} if m else None
    return ver, frozen


def stale_note(frozen):
    """Aviso si device/lib, app o appboot cambiaron desde el commit congelado."""
    c = frozen.get("commit", "?")
    if c == "?":
        return None
    r = subprocess.run(["git", "diff", "--quiet", c, "--", "device/lib", "device/app.py",
                        "device/appboot.py"], cwd=ROOT, capture_output=True)
    if r.returncode == 0 and not frozen.get("dirty"):
        return None
    why = "cambios sin commit al compilarlo" if r.returncode == 0 else (
        "device/lib, app.py o appboot.py cambiaron desde %s" % c if r.returncode == 1
        else "no se encontró el commit %s en este repo" % c)
    return ("⚠ El código congelado en el firmware (%s, %s) no es el de este repo: %s.\n"
            "  Para que la tarjeta corra lo nuevo: tools/firmware.py build + deploy.py firmware,\n"
            "  o un arreglo rápido sin reflashear: deploy.py --hotfix (ver docs/FIRMWARE.md)."
            % (frozen.get("version"), c, why))


# --- Imagen ------------------------------------------------------------------------

def partitions(img):
    """Tabla de particiones dentro de firmware.bin (en 0x8000 de la flash)."""
    out, off = {}, PT_AT - FLASH_AT
    for i in range(0, 0xC00, 32):
        e = img[off + i:off + i + 32]
        if len(e) < 32 or e[:2] != b"\xaa\x50":
            break
        _, typ, sub, start, size = struct.unpack("<HBBII", e[:12])
        label = e[12:28].split(b"\0")[0].decode()
        out[label] = (typ, sub, start, size)
    return out


def check(path=BIN, quiet=False):
    """Revisa la imagen antes de flashear. → None si está bien, o el motivo."""
    if not os.path.isfile(path):
        return "no existe %s (compílalo con: python tools/firmware.py build)" % path
    img = open(path, "rb").read()
    if img[:1] != b"\xe9":
        return "%s no es una imagen de ESP32 para 0x1000 (falta el bootloader)" % path
    flash = FLASH_SIZES.get(img[3] >> 4, "?")
    pt = partitions(img)
    app = pt.get("factory")
    if app is None:
        return "la imagen no trae tabla de particiones con 'factory' (¿es micropython.bin?)"
    app_bytes = len(img) - (app[2] - FLASH_AT)
    if app_bytes > app[3]:
        return ("la app ocupa %d B y la partición factory tiene %d B (%.0f %%): no cabe"
                % (app_bytes, app[3], 100.0 * app_bytes / app[3]))
    sums = os.path.join(os.path.dirname(path), "SHA256SUMS")
    digest = hashlib.sha256(img).hexdigest()
    if os.path.isfile(sums):
        want = dict(reversed(ln.split()) for ln in open(sums) if ln.strip())
        name = os.path.basename(path)
        if name in want and want[name] != digest:
            return "el SHA-256 de %s no coincide con SHA256SUMS (¿copia a medias?)" % name
    if not quiet:
        print("  imagen: %s (%d B), flash %s, sha256 %s…" % (os.path.basename(path), len(img),
                                                             flash, digest[:16]))
        print("  app: %d B de %d B en factory (%.1f %%, libres %d KB)"
              % (app_bytes, app[3], 100.0 * app_bytes / app[3], (app[3] - app_bytes) // 1024))
        for label, (typ, sub, start, size) in sorted(pt.items(), key=lambda x: x[1][2]):
            print("    %-9s 0x%06X  %6d KB" % (label, start, size // 1024))
        if "coredump" not in pt or flash != "16MB":
            print("  ⚠ no es la imagen de CLIMA_CASA (16 MB + coredump): ¿el genérico?")
    return None


def esptool_cmd(port, path, erase):
    cmd = [sys.executable, "-m", "esptool", "--chip", "esp32", "--port", port,
           "--baud", str(BAUD), "write_flash", "-z"]
    return cmd + (["--erase-all"] if erase else []) + ["0x%x" % FLASH_AT, path]


def flash(port, path=BIN, erase=False):
    """Flashea a 115200 con esptool, tras revisar tamaño y tabla. GPIO2 a GND."""
    import importlib.util

    why = check(path)
    if why:
        raise SystemExit("✗ No se flasheó: " + why)
    if importlib.util.find_spec("esptool") is None:
        raise SystemExit("Falta esptool:\n  \"%s\" -m pip install -r tools/requirements.txt"
                         % sys.executable)
    if erase:
        print("⚠ --erase BORRA TODA la flash: VFS (/data, /config.json, secrets.py), NVS.\n"
              "  Respaldo antes: python tools/deploy.py backup")
    print("→ Pon el jumper GPIO2→GND (CS de RTD1; si no, no entra al modo descarga).\n"
          "  Se puede quitar cuando esptool diga «Stub flasher running» / «Uploading stub».")
    input("  Enter para flashear (Ctrl-C cancela)… ")
    cmd = esptool_cmd(port, path, erase)
    print("  " + " ".join(cmd[1:]))
    if subprocess.run(cmd).returncode != 0:
        raise SystemExit("✗ esptool falló. ¿Jumper en GPIO2? ¿Thonny cerrado? ¿Puerto %s?"
                         " (ver docs/FIRMWARE.md)" % port)
    print("✓ Flasheado. Quita el jumper. Luego: python tools/deploy.py (sube boot/main/config/"
          "www/certs; con --erase, también secrets.py) y la verificación de docs/FIRMWARE.md.")


# --- Respaldo ------------------------------------------------------------------------

def backup(port, mpremote, dest=None):
    """Copia /config.json, /data, /events.txt… de la tarjeta (en modo seguro) a backup/."""
    import time

    dest = dest or os.path.join(ROOT, "backup", time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(dest, exist_ok=True)
    for f in ("config.json", "events.txt", "lasterror.txt", "sync_last.json", "tlstest.json",
              "secrets.py"):
        mpremote(port, "fs", "cp", ":" + f, os.path.join(dest, f), check=False, quiet=True)
    mpremote(port, "fs", "cp", "-r", ":data", dest, check=False, quiet=True)
    n = sum(len(fs) for _, _, fs in os.walk(dest))
    print("✓ %d archivos en %s (backup/ está en .gitignore: trae secrets.py)" % (n, dest))
    return dest


# --- Build en Docker ---------------------------------------------------------------

def _fw_version():
    text = open(os.path.join(ROOT, "device", "config.py"), encoding="utf-8").read()
    m = re.search(r'^FW_VERSION = "([^"]+)"', text, re.M)
    return m.group(1) if m else "?"


def build():
    if shutil.which("docker") is None:
        raise SystemExit("Falta Docker (Docker Desktop en Windows): ver docs/FIRMWARE.md")
    if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
        raise SystemExit("Docker no responde: abre Docker Desktop y espera «Engine running».")

    def git(*a):
        r = subprocess.run(["git"] + list(a), cwd=ROOT, capture_output=True, text=True)
        return r.stdout.strip()
    commit = git("rev-parse", "--short", "HEAD") or "?"
    dirty = bool(git("status", "--porcelain", "--", "device", "firmware"))
    ver = _fw_version()
    print("→ Firmware %s (commit %s%s) en %s…" % (ver, commit, ", con cambios sin commit"
                                                  if dirty else "", IMAGE))
    print("  la 1.ª vez clona MicroPython 1.23.0 y sus submódulos (~10–20 min)")
    cmd = ["docker", "run", "--rm", "-v", "%s:/clima" % ROOT, "-v", "%s:/mp" % VOLUME,
           "-e", "CLIMA_FW_VERSION=" + ver, "-e", "CLIMA_COMMIT=" + commit,
           "-e", "CLIMA_DIRTY=" + str(dirty), IMAGE, "bash", "/clima/firmware/build.sh"]
    if subprocess.run(cmd).returncode != 0:
        raise SystemExit("✗ El build falló (ver la salida de arriba y docs/FIRMWARE.md)")
    why = check()
    if why:
        raise SystemExit("✗ " + why)


def main():
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("action", choices=("build", "check"))
    ap.add_argument("--bin", default=BIN)
    a = ap.parse_args()
    if a.action == "build":
        build()
    else:
        why = check(a.bin)
        if why:
            raise SystemExit("✗ " + why)
        print("✓ lista para flashear")


if __name__ == "__main__":
    main()
