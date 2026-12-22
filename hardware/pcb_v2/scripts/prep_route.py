"""Preparación para Freerouting de la PCB v2.

Uso: python3 prep_route.py <pcb>
- Quita H3 (quedan H1, H2 y H4).
- Conexión sólida a GND (sin thermal relief) en el EP del ESP32 y en los pads
  de GND de U3 y J1: resuelve los avisos de thermal incompleto.
- Vías en el EP de U3 y salidas cortas (pistas bloqueadas) de los pads de
  potencia y GND de paso fino, donde una pista de 0,5 mm no entra.
"""
import sys
import pcbnew

F, B = pcbnew.F_Cu, pcbnew.B_Cu


def pt(x, y):
    return pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))


b = pcbnew.LoadBoard(sys.argv[1])
h3 = b.FindFootprintByReference("H3")
if h3:
    b.Remove(h3)

# Conexión sólida a los planos (EP del ESP32 con su matriz de 12 vías, U3, J1 y la
# pata de GND del LDO U5, que además disipa por el plano; U8, U9, C2, C50 y R13 tienen
# el GND entre pistas y el alivio térmico quedaba con una sola rama)
# Las 12 vías del EP del ESP32 traen taladro de 0,2 mm en la huella de KiCad: a 0,3 mm,
# el mínimo estándar de JLCPCB en 2 capas (anillo 0,15 mm; el cobre no cambia)
for p in b.FindFootprintByReference("U1").Pads():
    if p.GetNumber() == "39" and p.HasHole() and p.GetDrillSize().x < pcbnew.FromMM(0.3):
        p.SetDrillSize(pcbnew.VECTOR2I(pcbnew.FromMM(0.3), pcbnew.FromMM(0.3)))

for ref in ("U1", "U3", "J1", "U5", "U8", "U9", "C2", "C50", "R13"):
    for p in b.FindFootprintByReference(ref).Pads():
        if p.GetNetname() == "GND":
            p.SetZoneConnection(pcbnew.ZONE_CONNECTION_FULL)

def track(net, w, layer, *pts):
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(pt(x0, y0))
        t.SetEnd(pt(x1, y1))
        t.SetWidth(pcbnew.FromMM(w))
        t.SetLayer(layer)
        t.SetNet(b.FindNet(net))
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


# U3 (CP2102N, QFN 0,5 mm)
track("GND", 0.25, F, (153.94, 103.38), (154.9, 103.38))                       # pad 2 -> EP
for x, y in ((155.3, 103.65), (156.45, 103.65), (155.3, 104.7), (156.45, 104.7)):
    via("GND", x, y)                                                           # vías en el EP
track("+3V3", 0.25, F, (153.94, 104.88), (153.94, 105.38), (154.62, 106.06))   # pads 5-6-7
track("+3V3", 0.25, F, (154.62, 106.06), (154.62, 106.6), (154.1, 107.6))
via("+3V3", 154.1, 107.6)
track("VBUS_SNS", 0.25, F, (155.12, 106.06), (155.12, 107.9))
via("VBUS_SNS", 155.12, 107.9)
track("CP_RST", 0.25, F, (155.62, 106.06), (155.62, 106.6), (156.3, 107.4))
via("CP_RST", 156.3, 107.4)

# U2 (USBLC6): GND del pad 2, encerrado por DP/DN, con vía bajo el cuerpo
track("GND", 0.3, F, (154.19, 110.15), (155.15, 110.15))
via("GND", 155.15, 110.15)
# U10 (MCP120): GND a una vía
track("GND", 0.3, F, (151.51, 109.64), (151.6, 110.9))
via("GND", 151.6, 110.9)

# U6/U7 (MAX31865, SSOP 0,65 mm): +3V3 sale por debajo del cuerpo (0,4 mm) hacia el
# centro, donde la toma Freerouting (en U7 con vía); GND a vías a la derecha
def pad(ref, num):
    q = [p for p in b.FindFootprintByReference(ref).Pads() if p.GetNumber() == num][0].GetPosition()
    return pcbnew.ToMM(q.x), pcbnew.ToMM(q.y)


for ref in ("U6", "U7"):
    x2, y2 = pad(ref, "2")
    track("+3V3", 0.4, F, (x2, y2), (105.0, y2))
    if ref == "U7":  # bajo U6, B.Cu queda sin pistas (ver plano_B_U6)
        via("+3V3", 105.0, y2, 0.8, 0.4)
    (x18, y18), (x19, y19), (x13, y13) = pad(ref, "18"), pad(ref, "19"), pad(ref, "13")
    track("GND", 0.3, F, (x19, y19), (x18, y18))
    ym = (y18 + y19) / 2
    track("GND", 0.3, F, (x18, ym), (111.4, ym))
    via("GND", 111.4, ym)
    track("GND", 0.3, F, (x13, y13), (111.4, y13))
    via("GND", 111.4, y13)

# GND de C32 y R8: pads rodeados de pistas; se fija su vía antes de rutear
for net, (x0, y0), (x1, y1) in (("GND", (109.175, 131.755), (109.175, 133.2)),
                                ("GND", (149.1175, 117.86), (149.1175, 116.55))):
    track(net, 0.4, F, (x0, y0), (x1, y1))
    via(net, x1, y1)

# Plano B.Cu continuo bajo el frente analógico de U6 (MAX31865 y sus pasivos):
# área sin pistas en B.Cu (las vías sí). Sin esto Freerouting cruza la zona en
# diagonal y deja bolsillos de GND aislados (la GND de U6 y la de C32).
ra = pcbnew.ZONE(b)
ra.SetIsRuleArea(True)
ra.SetDoNotAllowTracks(True)
ra.SetDoNotAllowVias(False)
ra.SetDoNotAllowPads(False)
ra.SetDoNotAllowCopperPour(False)
ra.SetDoNotAllowFootprints(False)
ra.SetLayer(B)
ra.SetZoneName("plano_B_U6")
ol = ra.Outline()
ol.NewOutline()
for x, y in ((103.5, 119.5), (116.0, 119.5), (116.0, 137.0), (103.5, 137.0)):
    ol.Append(pt(x, y))
b.Add(ra)

pcbnew.SaveBoard(sys.argv[1], b)
print("ok")
