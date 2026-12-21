# add_parts.py - Agrega a la PCB las partes de design.py que aun no tiene, SIN mover
# las colocadas: cada una va al hueco libre mas cercano a un punto de referencia
# (sin tocar courtyards ajenos, dentro del contorno). Redes desde la netlist exportada.
# Uso: python3 add_parts.py <pcb> <net.xml> REF=x,y [REF=x,y ...]
import math
import sys
import xml.etree.ElementTree as ET

import pcbnew

sys.path.insert(0, '/home/claude/pcb')
import design  # noqa: E402

FPDIR = '/usr/share/kicad/footprints/'
MM = pcbnew.FromMM
MARGIN = 0.25      # mm entre courtyards
EDGE = 1.0         # mm al borde

pcb, netfile = sys.argv[1], sys.argv[2]
targets = {a.split('=')[0]: tuple(float(v) for v in a.split('=')[1].split(',')) for a in sys.argv[3:]}
b = pcbnew.LoadBoard(pcb)
have = {f.GetReference() for f in b.GetFootprints()}
pinnet = {}
for n in ET.parse(netfile).getroot().iter('net'):
    for nd in n.iter('node'):
        pinnet[(nd.get('ref'), nd.get('pin'))] = n.get('name').lstrip('/')
nets = {b.GetNetInfo().GetNetItem(i).GetNetname(): b.GetNetInfo().GetNetItem(i)
        for i in range(b.GetNetCount())}


def crt(f):
    f.BuildCourtyardCaches()
    c = f.GetCourtyard(pcbnew.F_CrtYd)
    return pcbnew.SHAPE_POLY_SET(c)


def rect(bb, m=0.0):
    r = pcbnew.SHAPE_POLY_SET()
    r.NewOutline()
    for x, y in ((bb.GetX(), bb.GetY()), (bb.GetRight(), bb.GetY()),
                 (bb.GetRight(), bb.GetBottom()), (bb.GetX(), bb.GetBottom())):
        r.Append(x, y)
    if m:
        r.Inflate(MM(m), 8)
    return r


def silk(f):
    """Lo que ocupa la serigrafia de una huella: su referencia y sus dibujos."""
    s = rect(f.Reference().GetBoundingBox())
    for it in f.GraphicalItems():
        if it.GetLayer() == pcbnew.F_SilkS:
            s.BooleanAdd(rect(it.GetBoundingBox()), pcbnew.SHAPE_POLY_SET.PM_FAST)
    return s


taken = pcbnew.SHAPE_POLY_SET()     # courtyards + textos de referencia ajenos
pads = pcbnew.SHAPE_POLY_SET()      # pads y serigrafia ajenos (para ubicar la referencia nueva)
for f in b.GetFootprints():
    taken.BooleanAdd(crt(f), pcbnew.SHAPE_POLY_SET.PM_FAST)
    taken.BooleanAdd(rect(f.Reference().GetBoundingBox()), pcbnew.SHAPE_POLY_SET.PM_FAST)
    pads.BooleanAdd(silk(f), pcbnew.SHAPE_POLY_SET.PM_FAST)
    for pd in f.Pads():
        pads.BooleanAdd(rect(pd.GetBoundingBox()), pcbnew.SHAPE_POLY_SET.PM_FAST)


def free(poly, against, m):
    g = pcbnew.SHAPE_POLY_SET(poly)
    g.Inflate(MM(m), 8)
    g.BooleanIntersection(against, pcbnew.SHAPE_POLY_SET.PM_FAST)
    return g.OutlineCount() == 0


def place_ref(f):
    """Referencia de la huella nueva en el primer lugar sin pads ni serigrafia."""
    t = f.Reference()
    c = f.GetPosition()
    own = pcbnew.SHAPE_POLY_SET()
    for pd in f.Pads():
        own.BooleanAdd(rect(pd.GetBoundingBox()), pcbnew.SHAPE_POLY_SET.PM_FAST)
    for it in f.GraphicalItems():
        if it.GetLayer() == pcbnew.F_SilkS:
            own.BooleanAdd(rect(it.GetBoundingBox()), pcbnew.SHAPE_POLY_SET.PM_FAST)
    for k in range(1, 40):
        r = k * 0.25
        for a in range(0, 360, 30):
            for ang in (0, 90):
                t.SetTextAngleDegrees(ang)
                t.SetPosition(pcbnew.VECTOR2I(c.x + MM(r * math.cos(math.radians(a))),
                                              c.y + MM(r * math.sin(math.radians(a)))))
                bb = rect(t.GetBoundingBox())
                tb = bb.BBox()
                if (pcbnew.ToMM(tb.GetX()) < x0 - EDGE or pcbnew.ToMM(tb.GetRight()) > x1 + EDGE or
                        pcbnew.ToMM(tb.GetY()) < y0 - EDGE or pcbnew.ToMM(tb.GetBottom()) > y1 + EDGE):
                    continue
                if free(bb, pads, 0.15) and free(bb, own, 0.15):
                    pads.BooleanAdd(bb, pcbnew.SHAPE_POLY_SET.PM_FAST)
                    return r
    return None
eb = b.GetBoardEdgesBoundingBox()
x0, y0 = pcbnew.ToMM(eb.GetX()) + EDGE, pcbnew.ToMM(eb.GetY()) + EDGE
x1, y1 = pcbnew.ToMM(eb.GetRight()) - EDGE, pcbnew.ToMM(eb.GetBottom()) - EDGE

new = [p for p in design.parts if p['ref'] not in have]
assert {p['ref'] for p in new} == set(targets), ({p['ref'] for p in new}, set(targets))
for p in new:
    lib, name = p['fp'].split(':')
    f = pcbnew.FootprintLoad(FPDIR + lib + '.pretty', name)
    f.SetReference(p['ref'])
    f.SetValue(p['value'])
    f.SetFPID(pcbnew.LIB_ID(lib, name))
    f.SetProperty("LCSC", p['lcsc'])
    b.Add(f)
    for pad in f.Pads():
        n = pinnet.get((p['ref'], pad.GetNumber()))
        if n and not n.startswith('unconnected'):
            pad.SetNet(nets[n])
    tx, ty = targets[p['ref']]
    best = None
    for rot in (0, 90):
        f.SetOrientationDegrees(rot)
        for k in range(0, 160):          # espiral de 0,25 mm hasta ~20 mm
            r = k * 0.125
            for a in range(0, 360, 15 if k else 360):
                x, y = tx + r * math.cos(math.radians(a)), ty + r * math.sin(math.radians(a))
                f.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
                c = crt(f)
                bb = c.BBox()
                if (pcbnew.ToMM(bb.GetX()) < x0 or pcbnew.ToMM(bb.GetY()) < y0 or
                        pcbnew.ToMM(bb.GetRight()) > x1 or pcbnew.ToMM(bb.GetBottom()) > y1):
                    continue
                g = pcbnew.SHAPE_POLY_SET(c)
                g.Inflate(MM(MARGIN), 8)
                g.BooleanIntersection(taken, pcbnew.SHAPE_POLY_SET.PM_FAST)
                if g.OutlineCount() == 0:
                    if best is None or r < best[0]:
                        best = (r, x, y, rot)
                    break
            if best is not None and best[3] == rot:
                break
    assert best, p['ref']
    r, x, y, rot = best
    f.SetOrientationDegrees(rot)
    f.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
    taken.BooleanAdd(crt(f), pcbnew.SHAPE_POLY_SET.PM_FAST)
    for pd in f.Pads():
        pads.BooleanAdd(rect(pd.GetBoundingBox()), pcbnew.SHAPE_POLY_SET.PM_FAST)
    rr = place_ref(f)
    taken.BooleanAdd(rect(f.Reference().GetBoundingBox()), pcbnew.SHAPE_POLY_SET.PM_FAST)
    print("%s en (%.2f, %.2f) rot %d, a %.1f mm del punto pedido; referencia a %s mm" % (
        p['ref'], x, y, rot, r, rr))
pcbnew.SaveBoard(pcb, b)
