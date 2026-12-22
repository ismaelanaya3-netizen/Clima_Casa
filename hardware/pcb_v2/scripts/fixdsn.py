"""Clases de red del DSN exportado por KiCad 7 (que no aplica las asignaciones por patrón).

Uso: python3 fixdsn.py <entrada.dsn> <salida.dsn>
- kicad_default (señales): 0,25 mm, clearance 0,15 mm, vía 0,6/0,3
- Power (GND, +3V3, +5V, 5V_BUCK, SW, VBUS): 0,5 mm, clearance 0,25 mm, vía 0,8/0,4
- VIN (VIN, VIN_F, VIN_RAW): 0,8 mm, clearance 0,25 mm, vía 0,9/0,45
- GND tiene planos en las dos capas (plane GND en el DSN): Freerouting lo da por
  conectado a través de ellos y no lo rutea como pista.
Freerouting usa el ancho de la clase en toda la pista: no adelgaza la potencia.
"""
import re
import sys

POWER = ["GND", "+3V3", "+5V", "5V_BUCK", "SW", "VBUS"]
VIN = ["VIN", "VIN_F", "VIN_RAW"]
SKIP = []   # redes que no se rutean (sus pistas fijas pasan a exclusiones)

s = open(sys.argv[1]).read()


def block(text, start):
    """Fin (exclusivo) del paréntesis que abre en start."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i + 1
    raise ValueError("paréntesis sin cerrar")


nets = [n.strip('"') for n in re.findall(r'\(net ("[^"]*"|\S+)\s*\n?\s*\(pins', s)]

# quitar la red GND; su cableado fijo pasa a zonas de exclusión (con margen)
MARGIN = 250   # um
keep = []
for n in SKIP:
    m = re.search(r'\(net %s\s*\n?\s*\(pins' % re.escape(n), s)
    if m:
        s = s[:m.start()] + s[block(s, m.start()):]
    for w in re.findall(r'\(wire \(path (\S+) (\d+)\s+([-\d.\s]+)\)\(net %s\)' % re.escape(n), s):
        layer, width, xy = w[0], int(w[1]), w[2].split()
        keep.append('    (keepout "" (path %s %d %s))' % (layer, width + 2 * MARGIN, " ".join(xy)))
    for v in re.findall(r'\(via "Via\[0-1\]_(\d+):\d+_um"\s+(-?[\d.]+) (-?[\d.]+) \(net %s\)' % re.escape(n), s):
        for layer in ("F.Cu", "B.Cu"):
            keep.append('    (keepout "" (circle %s %d %s %s))' % (layer, int(v[0]) + 2 * MARGIN, v[1], v[2]))
    s = re.sub(r'\n\s*\((?:wire|via)\b[^\n]*\(net %s\)[^\n]*' % re.escape(n), '', s)
m = re.search(r'\(structure', s)
end = block(s, m.start())
s = s[:end - 1] + "\n".join(keep) + "\n  " + s[end - 1:]

# quitar las clases exportadas y escribir las nuestras
while True:
    m = re.search(r'\(class ', s)
    if not m:
        break
    s = s[:m.start()] + s[block(s, m.start()):]


def cls(name, members, width, clear, via):
    lines, cur = [], ""
    for n in members:
        q = '"%s"' % n if re.search(r'[\s()"]', n) else n
        if len(cur) + len(q) > 70:
            lines.append(cur)
            cur = ""
        cur += " " + q
    lines.append(cur)
    return ('    (class %s%s\n      (circuit\n        (use_via %s)\n      )\n'
            '      (rule\n        (width %d)\n        (clearance %.1f)\n      )\n    )\n'
            % (name, "\n".join(lines), via, width, clear))


default = [n for n in nets if n not in POWER + VIN + SKIP]
classes = (cls("kicad_default", default, 250, 150.1, "Via[0-1]_600:300_um") +
           cls("Power", [n for n in POWER if n in nets], 500, 250.1, "Via[0-1]_800:400_um") +
           cls("VIN", [n for n in VIN if n in nets], 800, 250.1, "Via[0-1]_900:450_um"))
m = re.search(r'\(network', s)
end = block(s, m.start())
s = s[:end - 1] + classes + "  " + s[end - 1:]
for v in ("600:300", "800:400", "900:450"):
    assert 'padstack "Via[0-1]_%s_um"' % v in s, v

# Contorno de ruteo 0,3 mm hacia adentro: con el clearance de la clase queda el
# margen de 0,4 mm al borde que pide KiCad.
m = re.search(r'\(boundary\s*\(path pcb 0\s+([-\d\s]+)\)', s)
xy = [int(v) for v in m.group(1).split()]
xs, ys = xy[0::2], xy[1::2]
x0, x1, y0, y1 = min(xs) + 300, max(xs) - 300, min(ys) + 300, max(ys) - 300
rect = "%d %d  %d %d  %d %d  %d %d  %d %d" % (x1, y0, x0, y0, x0, y1, x1, y1, x1, y0)
s = s[:m.start(1)] + rect + s[m.end(1):]

open(sys.argv[2], "w").write(s)
