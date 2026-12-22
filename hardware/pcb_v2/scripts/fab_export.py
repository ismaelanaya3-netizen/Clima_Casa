"""Archivos de fabricación de la PCB v2 para JLCPCB (2 capas, 1,6 mm).

- Gerbers (F/B.Cu, F/B.Paste, F/B.Silkscreen, F/B.Mask, Edge.Cuts) y taladros
  Excellon en mm (PTH y NPTH por separado), con kicad-cli; todo en un zip.
- CPL: posiciones desde la placa para los mismos designadores que ya tiene la
  CPL (Mid X = X − borde izq., Mid Y = borde inf. − Y, rotación de KiCad).
- BOM: se conserva; se comprueba que sus designadores existan en la placa.

Uso: python3 scripts/fab_export.py
"""
import csv
import os
import shutil
import subprocess
import zipfile

import pcbnew

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PCB = os.path.join(HERE, "ClimaCasa_v2", "ClimaCasa_v2.kicad_pcb")
OUT = os.path.join(HERE, "fabricacion")
GERB = os.path.join(OUT, "gerbers")
CPL = os.path.join(OUT, "CPL_ClimaCasa_v2_JLCPCB.csv")
BOM = os.path.join(OUT, "BOM_ClimaCasa_v2_JLCPCB.csv")
LAYERS = "F.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts"

b = pcbnew.LoadBoard(PCB)
th = pcbnew.ToMM(b.GetDesignSettings().GetBoardThickness())
assert abs(th - 1.6) < 1e-6, "espesor %.2f mm" % th
assert b.GetCopperLayerCount() == 2

# ---------------------------------------------------------------- Gerbers
shutil.rmtree(GERB, ignore_errors=True)
os.makedirs(GERB)
run = lambda *a: subprocess.run(a, check=True, capture_output=True, text=True)
run("kicad-cli", "pcb", "export", "gerbers", "--layers", LAYERS,
    "--subtract-soldermask", "--no-x2", "-o", GERB + "/", PCB)
run("kicad-cli", "pcb", "export", "drill", "--format", "excellon",
    "--excellon-units", "mm", "--excellon-separate-th", "--drill-origin", "absolute",
    "--generate-map", "--map-format", "gerberx2", "-o", GERB + "/", PCB)
files = sorted(os.listdir(GERB))
zpath = os.path.join(OUT, "ClimaCasa_v2_gerbers_JLCPCB.zip")
with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
    for f in files:
        z.write(os.path.join(GERB, f), f)
print("gerbers:", len(files), "archivos ->", os.path.relpath(zpath, HERE))

# ---------------------------------------------------------------- CPL
bb = b.GetBoardEdgesBoundingBox()
x0, y1 = pcbnew.ToMM(bb.GetLeft()), pcbnew.ToMM(bb.GetBottom())
refs = [r[0] for r in list(csv.reader(open(CPL)))[1:]]
rows = []
for ref in refs:
    fp = b.FindFootprintByReference(ref)
    assert fp, "falta %s en la placa" % ref
    q = fp.GetPosition()
    rot = fp.GetOrientationDegrees() % 360
    rows.append([ref, "%.3fmm" % (pcbnew.ToMM(q.x) - x0), "%.3fmm" % (y1 - pcbnew.ToMM(q.y)),
                 "Top" if fp.GetLayer() == pcbnew.F_Cu else "Bottom", "%g" % rot])
with open(CPL, "w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
    w.writerows(rows)
print("CPL:", len(rows), "piezas")

# ---------------------------------------------------------------- BOM
bom = list(csv.reader(open(BOM)))[1:]
ds = [d.strip() for r in bom for d in r[1].split(",")]
missing = [d for d in ds if not b.FindFootprintByReference(d)]
assert not missing, missing
assert sorted(ds) == sorted(refs), set(ds) ^ set(refs)
print("BOM:", len(bom), "líneas,", len(ds), "piezas, coincide con la placa y la CPL")
