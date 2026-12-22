"""Cierre de la PCB v2 después del ruteo automático.

1. Borra tramos sin bloquear con un extremo suelto (sobras de Freerouting).
2. Vías de cosido de GND (0,6/0,3 mm):
   - perímetro, ~1 mm adentro del borde, cada ~3,5 mm;
   - borde superior junto a la antena del ESP32, cada ~2 mm (la zona de exclusión
     de la antena queda fuera de la placa, y=99,95; no se toca);
   - una o más en cada isla de GND de F.Cu que quede sin conexión.
   Una vía solo se pone donde el plano relleno de F.Cu y B.Cu cubre todo su
   anillo: así no choca con cobre de otra red ni con el borde.
3. Las islas que no admiten vía se eliminan del relleno (no quedan sueltas).

Uso: python3 scripts/finish_pcb.py ClimaCasa_v2/ClimaCasa_v2.kicad_pcb
"""
import math
import re
import sys

import pcbnew

P = sys.argv[1]
b = pcbnew.LoadBoard(P)
mm, MM = pcbnew.ToMM, pcbnew.FromMM
F, B = pcbnew.F_Cu, pcbnew.B_Cu
GND = b.FindNet("GND")
VIA_D, VIA_H = 0.6, 0.3


# ---------------------------------------------------------------- 1. colgantes
# En KiCad 7, BOARD.Remove() deja inválidos los objetos SWIG: los tramos se
# identifican por su tstamp y se borran del archivo como texto.
removed = 0
while True:
    tracks = [t for t in b.GetTracks() if t.GetClass() == "PCB_TRACK" and not t.IsLocked()]
    b.BuildConnectivity()
    conn = b.GetConnectivity()
    bad = {t.m_Uuid.AsString() for t in tracks if conn.TestTrackEndpointDangling(t, False)}
    # Copias de Freerouting encima de pistas bloqueadas (corridas unos µm):
    # sobra todo tramo libre que quede entero dentro de cobre fijo de su red.
    fixed = [t for t in b.GetTracks() if t.GetClass() == "PCB_TRACK" and t.IsLocked()]
    pads = [p for fp in b.GetFootprints() for p in fp.Pads()]

    def on_fixed(t, q):
        n, ly = t.GetNetCode(), t.GetLayer()
        return any(o.GetNetCode() == n and o.GetLayer() == ly and o.HitTest(q, 0) for o in fixed) \
            or any(p.GetNetCode() == n and p.IsOnLayer(ly) and p.HitTest(q, 0) for p in pads)

    for t in tracks:
        s, e = t.GetStart(), t.GetEnd()
        mid = pcbnew.VECTOR2I((s.x + e.x) // 2, (s.y + e.y) // 2)
        if all(on_fixed(t, q) for q in (s, e, mid)):
            bad.add(t.m_Uuid.AsString())
    if not bad:
        break
    txt = open(P).read()
    n0 = len(txt)
    for u in bad:
        txt = re.sub(r"\n\s*\(segment [^\n]*\(tstamp %s\)\)" % re.escape(u), "", txt)
    assert len(txt) < n0
    open(P, "w").write(txt)
    removed += len(bad)
    b = pcbnew.LoadBoard(P)
print("tramos colgantes borrados:", removed)
GND = b.FindNet("GND")


# ---------------------------------------------------------------- 2. cosido
def gnd_zones():
    return [z for z in b.Zones() if z.GetNetname() == "GND" and not z.GetIsRuleArea()]


def fill():
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())


def covered(x, y, r):
    """El anillo de la vía (radio r) cae dentro del relleno en las dos capas."""
    pts = [(x, y)] + [(x + r * math.cos(a * math.pi / 8), y + r * math.sin(a * math.pi / 8))
                      for a in range(16)]
    for layer in (F, B):
        polys = [z.GetFilledPolysList(layer) for z in gnd_zones() if z.IsOnLayer(layer)]
        for px, py in pts:
            v = pcbnew.VECTOR2I(MM(px), MM(py))
            if not any(p.Contains(v) for p in polys):
                return False
    return True


holes = []  # (x, y, radio) de todo agujero o vía existente


def refresh_holes():
    holes.clear()
    for t in b.GetTracks():
        if t.GetClass() == "PCB_VIA":
            q = t.GetPosition()
            holes.append((mm(q.x), mm(q.y), mm(t.GetWidth()) / 2))
    for fp in b.GetFootprints():
        for pad in fp.Pads():
            if pad.HasHole():
                q = pad.GetPosition()
                holes.append((mm(q.x), mm(q.y), max(mm(pad.GetSizeX()), mm(pad.GetSizeY())) / 2))


def courtyard_hit(x, y):
    v = pcbnew.VECTOR2I(MM(x), MM(y))
    for fp in b.GetFootprints():
        for layer in (pcbnew.F_CrtYd, pcbnew.B_CrtYd):
            cy = fp.GetCourtyard(layer)
            if cy.OutlineCount() and cy.Contains(v):
                return True
    return False


added = []


def try_via(x, y, min_sep, allow_courtyard=False):
    r = VIA_D / 2
    for hx, hy, hr in holes:
        if math.hypot(hx - x, hy - y) < hr + r + max(0.3, min_sep - hr - r):
            return False
    if not allow_courtyard and courtyard_hit(x, y):
        return False
    if not covered(x, y, r + 0.02):
        return False
    v = pcbnew.PCB_VIA(b)
    v.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
    v.SetWidth(MM(VIA_D))
    v.SetDrill(MM(VIA_H))
    v.SetNet(GND)
    v.SetLocked(True)
    b.Add(v)
    holes.append((x, y, r))
    added.append((x, y))
    return True


bb = b.GetBoardEdgesBoundingBox()
X0, Y0, X1, Y1 = mm(bb.GetLeft()), mm(bb.GetTop()), mm(bb.GetRight()), mm(bb.GetBottom())
INSET = 1.0
U1 = b.FindFootprintByReference("U1").GetCourtyard(pcbnew.F_CrtYd).BBox()
ANT_X1 = mm(U1.GetRight())  # borde derecho del módulo

# Durante el cosido las islas se ven (sin borrado): así se les pone vía en vez de
# perderlas; al final se borra solo lo que siga suelto.
for z in gnd_zones():
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
fill()
refresh_holes()


def run_line(p0, p1, step, sep):
    n = max(1, int(math.hypot(p1[0] - p0[0], p1[1] - p0[1]) / step))
    for i in range(n + 1):
        x = p0[0] + (p1[0] - p0[0]) * i / n
        y = p0[1] + (p1[1] - p0[1]) * i / n
        # si el punto exacto no sirve, prueba corrido hacia adentro
        for dx, dy in ((0, 0), (0.5, 0), (-0.5, 0), (0, 0.5), (0, -0.5), (0.8, 0.8)):
            if try_via(x + dx, y + dy, sep):
                break


# junto a la antena: borde superior a la derecha del módulo, paso fino
run_line((ANT_X1 + 0.8, Y0 + INSET), (ANT_X1 + 12, Y0 + INSET), 2.0, 1.8)
# perímetro
c = [(X0 + INSET, Y0 + INSET), (X1 - INSET, Y0 + INSET),
     (X1 - INSET, Y1 - INSET), (X0 + INSET, Y1 - INSET)]
for p0, p1 in zip(c, c[1:] + c[:1]):
    run_line(p0, p1, 3.5, 3.0)
print("vías de perímetro/antena:", len(added))

# ---------------------------------------------------------------- 3. islas
n_perim = len(added)
for _ in range(3):
    fill()
    todo = 0
    # Cada contorno relleno (F.Cu o B.Cu) sin vía GND adentro es una isla (o una
    # parte unida solo por pads): se le buscan puntos que admitan vía, una cada
    # ~25 mm² para que una franja larga entre pistas no quede como antena.
    for ly in (F, B):
        for z in [z for z in gnd_zones() if z.IsOnLayer(ly)]:
            polys = z.GetFilledPolysList(ly)
            for i in range(polys.OutlineCount()):
                ol = polys.Outline(i)
                bx = ol.BBox()
                inside = [t for t in b.GetTracks() if t.GetClass() == "PCB_VIA"
                          and t.GetNetCode() == GND.GetNetCode() and ol.PointInside(t.GetPosition())]
                want = 1 + int(ol.Area() / 1e12 / 25) if ol.Area() / 1e12 < 300 else 1
                if len(inside) >= want:
                    continue
                todo += 1
                got = len(inside)
                x0, x1 = mm(bx.GetLeft()), mm(bx.GetRight())
                y0, y1 = mm(bx.GetTop()), mm(bx.GetBottom())
                yy = y0 + 0.4
                while yy < y1 and got < want:
                    xx = x0 + 0.4
                    while xx < x1 and got < want:
                        if ol.PointInside(pcbnew.VECTOR2I(MM(xx), MM(yy))) and \
                                try_via(xx, yy, 1.0 if not got else 5.0, allow_courtyard=True):
                            got += 1
                        xx += 0.15
                    yy += 0.15
    if not todo:
        break
print("vías en islas:", len(added) - n_perim)


# ---------------------------------------------------------------- 4. grupos
# Un bolsillo de B.Cu cerrado por pistas, con sus fragmentos de F.Cu, puede
# quedar unido entre sí pero no al plano principal. Se buscan puntos donde una
# vía toque el grupo en una capa y el plano principal en la otra.
def groups():
    nodes = []
    for ly in (F, B):
        for z in gnd_zones():
            if z.IsOnLayer(ly):
                ps = z.GetFilledPolysList(ly)
                nodes += [(ly, ps.Outline(i)) for i in range(ps.OutlineCount())]
    par = list(range(len(nodes)))

    def root(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    pts = [t.GetPosition() for t in b.GetTracks()
           if t.GetClass() == "PCB_VIA" and t.GetNetCode() == GND.GetNetCode()]
    pts += [p.GetPosition() for fp in b.GetFootprints() for p in fp.Pads()
            if p.GetNetCode() == GND.GetNetCode() and p.HasHole()]
    for q in pts:
        hit = [k for k, (_, ol) in enumerate(nodes) if ol.PointInside(q)]
        for k in hit[1:]:
            par[root(k)] = root(hit[0])
    g = {}
    for k in range(len(nodes)):
        g.setdefault(root(k), []).append(nodes[k])
    g = sorted(g.values(), key=lambda m: -sum(ol.Area() for _, ol in m))
    return g[0], g[1:]


def ring_in(ol, x, y, r):
    return all(ol.PointInside(pcbnew.VECTOR2I(MM(px), MM(py))) for px, py in
               [(x, y)] + [(x + r * math.cos(a * math.pi / 8), y + r * math.sin(a * math.pi / 8))
                           for a in range(16)])


n_before = len(added)
for _ in range(4):
    fill()
    main, loose = groups()
    if not loose:
        break
    for grp in loose:
        done = False
        for ly, ol in grp:
            other = [o for l2, o in main if l2 != ly]
            bx = ol.BBox()
            yy = mm(bx.GetTop()) + 0.35
            while yy < mm(bx.GetBottom()) and not done:
                xx = mm(bx.GetLeft()) + 0.35
                while xx < mm(bx.GetRight()) and not done:
                    if ring_in(ol, xx, yy, 0.32) and any(ring_in(o, xx, yy, 0.32) for o in other):
                        done = try_via(xx, yy, 0.0, allow_courtyard=True)
                    xx += 0.15
                yy += 0.15
            if done:
                break
        if not done:
            bx = grp[0][1].BBox()
            if sum(ol.Area() for _, ol in grp) > 2e12:   # astillas: se borran al final
                print("grupo sin punto de unión cerca de", mm(bx.GetCenter()))
print("vías de unión de grupos:", len(added) - n_before)

# lo que quede suelto se elimina del relleno
for z in gnd_zones():
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
fill()

# Vía de cosido que no quedó en el plano principal de ninguna capa (cayó en una
# astilla que el relleno acaba de borrar): se quita del archivo.
main, _ = groups()
loose = [(x, y) for x, y in added
         if not any(ol.PointInside(pcbnew.VECTOR2I(MM(x), MM(y))) for _, ol in main)]
pcbnew.SaveBoard(P, b)
if loose:
    gnd = GND.GetNetCode()

    def keep(m):
        vx, vy, net = float(m.group(1)), float(m.group(2)), int(m.group(3))
        hit = net == gnd and any(abs(vx - x) < 0.006 and abs(vy - y) < 0.006 for x, y in loose)
        return "" if hit else m.group(0)
    txt = re.sub(r"\n\s*\(via locked \(at ([-\d.]+) ([-\d.]+)\)[^\n]*\(net (\d+)\)[^\n]*",
                 keep, open(P).read())
    open(P, "w").write(txt)
    b = pcbnew.LoadBoard(P)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    pcbnew.SaveBoard(P, b)
print("total vías de cosido:", len(added) - len(loose), "(quitadas sueltas: %d)" % len(loose))
