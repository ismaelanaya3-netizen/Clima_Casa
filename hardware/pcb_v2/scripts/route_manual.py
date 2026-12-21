"""Ruteo manual de la PCB v2: lazo del buck, VIN y par USB.

Uso: python3 route_manual.py <pcb>
Mueve unas pocas piezas del buck (y H4) y agrega pistas y vías bloqueadas
(locked), que Freerouting respeta. Es idempotente: borra antes lo que
haya en las redes que rutea.
"""
import math
import sys
import pcbnew

F, B = pcbnew.F_Cu, pcbnew.B_Cu

def pt(x, y):
    return pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))


b = pcbnew.LoadBoard(sys.argv[1])

# --- Colocación: piezas que se mueven (ref: x, y, rotación) ---
MOVES = {
    "H4": (172.5, 162.5, 0),        # esquina inferior derecha
    "L1": (158.6, 136.7, 0),        # bobina junto a U4 (antes 161.03, 135.93)
    "C10": (154.6, 141.85, 270),    # bootstrap pegado a BST/SW de U4
    "C9": (151.15, 145.55, 0),      # 100 nF de entrada bajo VIN/GND de U4
    "C8": (149.075, 147.72, 0),     # 10 uF de entrada, 0,5 mm más abajo
    "C12": (157.325, 146.925, 180),  # GND de la salida hacia GND de U4
    "F1": (163.56, 148.745, 180),   # VIN_F hacia la izquierda
}
for ref, (x, y, rot) in MOVES.items():
    fp = b.FindFootprintByReference(ref)
    fp.SetPosition(pt(x, y))
    fp.SetOrientationDegrees(rot)



def rect(bb, m=0.0):
    r = pcbnew.SHAPE_POLY_SET()
    r.NewOutline()
    for x, y in ((bb.GetX(), bb.GetY()), (bb.GetRight(), bb.GetY()),
                 (bb.GetRight(), bb.GetBottom()), (bb.GetX(), bb.GetBottom())):
        r.Append(x, y)
    if m:
        r.Inflate(pcbnew.FromMM(m), 8)
    return r


def busy(skip):
    """Pads, serigrafía y referencias de todas las huellas menos skip."""
    s = pcbnew.SHAPE_POLY_SET()
    for f in b.GetFootprints():
        if f.GetReference() == skip:
            continue
        s.BooleanAdd(rect(f.Reference().GetBoundingBox()), pcbnew.SHAPE_POLY_SET.PM_FAST)
        for it in f.GraphicalItems():
            if it.GetLayer() == pcbnew.F_SilkS:
                s.BooleanAdd(rect(it.GetBoundingBox()), pcbnew.SHAPE_POLY_SET.PM_FAST)
        for pd in f.Pads():
            s.BooleanAdd(rect(pd.GetBoundingBox()), pcbnew.SHAPE_POLY_SET.PM_FAST)
    return s


def place_ref(f):
    """Referencia en el primer lugar libre de pads, serigrafía y otras referencias."""
    t, c = f.Reference(), f.GetPosition()
    if not t.IsVisible() or t.GetLayer() != pcbnew.F_SilkS:
        return
    other = busy(f.GetReference())
    own = pcbnew.SHAPE_POLY_SET()
    for pd in f.Pads():
        own.BooleanAdd(rect(pd.GetBoundingBox()), pcbnew.SHAPE_POLY_SET.PM_FAST)
    for it in f.GraphicalItems():
        if it.GetLayer() == pcbnew.F_SilkS:
            own.BooleanAdd(rect(it.GetBoundingBox()), pcbnew.SHAPE_POLY_SET.PM_FAST)
    eb = b.GetBoardEdgesBoundingBox()
    for k in range(4, 40):
        r = k * 0.25
        for a in range(-90, 270, 30):
            for ang in (0, 90):
                t.SetTextAngleDegrees(ang)
                t.SetPosition(pcbnew.VECTOR2I(c.x + pcbnew.FromMM(r * math.cos(math.radians(a))),
                                              c.y + pcbnew.FromMM(r * math.sin(math.radians(a)))))
                bb = t.GetBoundingBox()
                if not eb.Contains(bb.GetOrigin()) or not eb.Contains(bb.GetEnd()):
                    continue
                g = rect(bb, 0.15)
                g.BooleanIntersection(other, pcbnew.SHAPE_POLY_SET.PM_FAST)
                h = rect(bb, 0.15)
                h.BooleanIntersection(own, pcbnew.SHAPE_POLY_SET.PM_FAST)
                if g.OutlineCount() == 0 and h.OutlineCount() == 0:
                    return


for ref in MOVES:
    place_ref(b.FindFootprintByReference(ref))
for ref in ("D5", "TP2"):     # vecinas cuya referencia quedó tocando a una pieza movida
    place_ref(b.FindFootprintByReference(ref))

NETS = ["SW", "BST", "5V_BUCK", "VIN", "VIN_F", "VIN_RAW", "USB_DP", "USB_DN"]
for t in list(b.GetTracks()):
    if t.GetNetname() in NETS or (t.IsLocked() and t.GetNetname() in ("GND", "VBUS")):
        b.Remove(t)


def track(net, w, layer, *pts):
    n = b.FindNet(net)
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(pt(x0, y0))
        t.SetEnd(pt(x1, y1))
        t.SetWidth(pcbnew.FromMM(w))
        t.SetLayer(layer)
        t.SetNet(n)
        t.SetLocked(True)
        b.Add(t)


def via(net, x, y, d=0.6, drill=0.3):
    v = pcbnew.PCB_VIA(b)
    v.SetPosition(pt(x, y))
    v.SetWidth(pcbnew.FromMM(d))
    v.SetDrill(pcbnew.FromMM(drill))
    v.SetLayerPair(F, B)
    v.SetViaType(pcbnew.VIATYPE_THROUGH)
    v.SetNet(b.FindNet(net))
    v.SetLocked(True)
    b.Add(v)


# --- Buck AP63205 (U4) ---
# SW: pin 5 -> C10 -> L1 (lo más corto posible)
track("SW", 0.5, F, (152.46, 142.82), (153.6, 142.82))
track("SW", 0.8, F, (153.6, 142.82), (156.5, 142.82), (156.5, 139.0))
# BST: pin 6 -> C10 pad 1
track("BST", 0.4, F, (152.46, 141.88), (153.4, 141.88), (154.6, 140.9))
# 5V_BUCK: L1 -> entre los pads de D5 -> C12; L1 -> D4 y C11
track("5V_BUCK", 0.8, F, (160.68, 137.0), (161.07, 137.6), (161.07, 146.925), (158.8, 146.925))
track("5V_BUCK", 0.8, F, (161.6, 137.0), (172.0, 137.0), (172.0, 143.2), (167.1, 143.2), (167.1, 144.93))
# FB (pin 1) tomado en C12 (Kelvin), por B.Cu
track("5V_BUCK", 0.3, F, (158.8, 146.925), (159.9, 148.3))
via("5V_BUCK", 159.9, 148.3)
track("5V_BUCK", 0.3, B, (159.9, 148.3), (155.3, 143.7), (151.0, 140.6), (150.19, 140.6))
via("5V_BUCK", 150.19, 140.6)
track("5V_BUCK", 0.3, F, (150.19, 140.6), (150.19, 141.88))
# GND del buck: U4 pin 4 -> C9 -> C8 y C12, con vías a B.Cu
track("GND", 0.5, F, (152.46, 143.78), (152.3, 144.6))
track("GND", 0.8, F, (152.3, 144.6), (152.1, 145.55), (150.55, 147.72))
track("GND", 0.8, F, (152.1, 145.55), (155.85, 146.925))
for x, y in ((153.6, 145.3), (152.0, 148.3), (154.6, 147.9)):
    via("GND", x, y)
track("GND", 0.5, F, (154.6, 147.9), (155.85, 146.925))

# --- VIN: J2 -> F1 -> D2 -> U4/C8/C9, y C7 ---
track("VIN_RAW", 1.0, F, (162.25, 161.4), (162.25, 156.5), (165.9, 156.5), (165.9, 148.745), (164.96, 148.745))
track("VIN_F", 1.0, F, (162.16, 148.745), (162.16, 149.5), (145.9, 149.5), (145.9, 142.7))
track("VIN", 1.0, F, (142.07, 142.7), (142.07, 140.4), (148.3, 140.4), (148.3, 147.72), (147.6, 147.72))
track("VIN", 0.6, F, (148.3, 142.82), (150.19, 142.82), (150.19, 143.78), (150.2, 145.55))
track("VIN", 0.6, F, (148.3, 143.78), (150.19, 143.78))
track("VIN", 1.0, F, (148.3, 140.4), (148.3, 131.6), (153.78, 131.6), (153.78, 127.4))

# --- USB: J1 -> U2 (USBLC6, paso directo) -> U3 ---
W = 0.25
# J1: DP B6/A6 unidos por la izquierda; DN A7/B7 por debajo del conector
track("USB_DP", 0.2, F, (168.35, 113.25), (167.25, 113.25), (167.25, 114.25), (168.35, 114.25))
track("USB_DN", 0.2, F, (168.35, 113.75), (169.45, 113.75), (169.45, 114.75), (168.35, 114.75))
# par hacia U2 (pads 6 y 4), y cruce por debajo de U2 hacia los pads 1 y 3
track("USB_DP", W, F, (167.25, 113.25), (165.3, 113.25), (161.25, 109.2), (154.19, 109.2))
track("USB_DN", W, F, (168.35, 114.75), (165.3, 114.75), (161.65, 111.1), (154.19, 111.1))
# DN a U3 pad 4 por F.Cu
track("USB_DN", W, F, (154.19, 111.1), (152.9, 111.1), (152.9, 104.38), (153.94, 104.38))
# DP a U3 pad 3: salto corto por B.Cu (los pads de U2 y U3 obligan a un cruce)
via("USB_DP", 158.0, 109.2)
track("USB_DP", W, B, (158.0, 109.2), (158.0, 102.9), (152.2, 102.9), (152.2, 103.88))
via("USB_DP", 152.2, 103.88)
track("USB_DP", W, F, (152.2, 103.88), (153.94, 103.88))
# VBUS de U2 (pad 5, entre DP y DN): vía y B.Cu hasta los pads VBUS de J1
track("VBUS", 0.3, F, (156.46, 110.15), (158.9, 110.15))
via("VBUS", 158.9, 110.15)
track("VBUS", 0.4, B, (158.9, 110.15), (166.4, 111.55), (166.4, 116.45))
via("VBUS", 166.4, 111.55)
via("VBUS", 166.4, 116.45)
track("VBUS", 0.6, F, (168.35, 111.55), (166.4, 111.55))
track("VBUS", 0.6, F, (168.35, 116.45), (166.4, 116.45))

pcbnew.SaveBoard(sys.argv[1], b)
print("ok")
