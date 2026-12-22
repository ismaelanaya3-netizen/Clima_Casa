# gen_pcb.py - Crea el .kicad_pcb (KiCad 7) desde la netlist del esquematico.
# Coloca por regiones, define contorno, reglas, zonas GND y exporta DSN para Freerouting.
import sys, xml.etree.ElementTree as ET
import pcbnew
sys.path.insert(0, '/home/claude/pcb')
import design

FPDIR = '/usr/share/kicad/footprints/'
OUT = '/home/claude/pcb/ClimaCasa_v2/ClimaCasa_v2.kicad_pcb'
NET = '/home/claude/pcb/ClimaCasa_v2/net.xml'
MM = pcbnew.FromMM

# ---------- Tablero ----------
X0, Y0 = 100.0, 100.0
GAP = float(sys.argv[4]) if len(sys.argv) > 4 else 0.9
CW = float(sys.argv[3]) if len(sys.argv) > 3 else 22.0
W, H = float(sys.argv[1]) if len(sys.argv) > 1 else 66.0, float(sys.argv[2]) if len(sys.argv) > 2 else 58.0

board = pcbnew.BOARD()
ds = board.GetDesignSettings()
ds.SetCopperLayerCount(2)
ds.m_TrackMinWidth = MM(0.15)
ds.m_ViasMinSize = MM(0.6)
ds.m_MinThroughDrill = MM(0.2)
ds.m_CopperEdgeClearance = MM(0.4)
ds.m_HoleClearance = MM(0.25)
ns = ds.m_NetSettings
dflt = ns.m_DefaultNetClass
dflt.SetClearance(MM(0.15))
dflt.SetTrackWidth(MM(0.3))
dflt.SetViaDiameter(MM(0.7))
dflt.SetViaDrill(MM(0.35))
pwr = pcbnew.NETCLASS("Power")
pwr.SetClearance(MM(0.25))
pwr.SetTrackWidth(MM(0.6))
pwr.SetViaDiameter(MM(0.9))
pwr.SetViaDrill(MM(0.45))
ns.m_NetClasses["Power"] = pwr
POWER_NETS = ["GND", "+3V3", "+5V", "5V_BUCK", "VIN", "VIN_F", "VIN_RAW", "VBUS", "SW"]

# Contorno
pts = [(X0, Y0), (X0 + W, Y0), (X0 + W, Y0 + H), (X0, Y0 + H)]
for i in range(4):
    a, b = pts[i], pts[(i + 1) % 4]
    seg = pcbnew.PCB_SHAPE(board)
    seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
    seg.SetStart(pcbnew.VECTOR2I(MM(a[0]), MM(a[1])))
    seg.SetEnd(pcbnew.VECTOR2I(MM(b[0]), MM(b[1])))
    seg.SetLayer(pcbnew.Edge_Cuts)
    seg.SetWidth(MM(0.1))
    board.Add(seg)

# ---------- Redes desde la netlist exportada ----------
root = ET.parse(NET).getroot()
pinnet = {}
for n in root.iter('net'):
    name = n.get('name').lstrip('/')
    for nd in n.iter('node'):
        pinnet[(nd.get('ref'), nd.get('pin'))] = name
netitems = {}


def netitem(name):
    if name not in netitems:
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
        netitems[name] = ni
    return netitems[name]


fps = {}
for p in design.parts:
    lib, name = p['fp'].split(':')
    fp = pcbnew.FootprintLoad(FPDIR + lib + '.pretty', name)
    assert fp, p['fp']
    fp.SetReference(p['ref'])
    fp.SetValue(p['value'])
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    fp.SetProperty("LCSC", p["lcsc"])
    board.Add(fp)
    for pad in fp.Pads():
        num = pad.GetNumber()
        n = pinnet.get((p['ref'], num))
        if n and not n.startswith('unconnected'):
            pad.SetNet(netitem(n))
    fps[p['ref']] = fp

for n in POWER_NETS:
    if n in netitems:
        netitems[n].SetNetClass(pwr)
try:
    for n in POWER_NETS:
        ns.m_NetClassPatternAssignments.append(
            (pcbnew.EDA_COMBINED_MATCHER(n, pcbnew.CTX_NETCLASS), "Power"))
except Exception as e:
    print("aviso: no se pudo registrar el patron de netclass:", e)


def place(ref, x, y, rot=0, back=False):
    f = fps[ref]
    f.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
    f.SetOrientationDegrees(rot)


def bbox(ref):
    f = fps[ref]
    b = f.GetBoundingBox(False, False)
    return pcbnew.ToMM(b.GetWidth()), pcbnew.ToMM(b.GetHeight()), \
        pcbnew.ToMM(f.GetPosition().x - b.GetX()), pcbnew.ToMM(f.GetPosition().y - b.GetY())


# ---------- Colocacion ----------
# ESP32 en la esquina superior izquierda, antena sobresaliendo del borde superior.
place("U1", X0 + 10.0, Y0 + 9.5 + 3.25 - 3.25)  # borde superior a ~9.5 mm sobre el centro del modulo
# (centro del modulo a 9.5 mm del borde: la zona de antena queda fuera del tablero)

# Borneras a lo largo del borde inferior, entrada de cable hacia afuera
xb = X0 + 7.5
for ref, npins in [("J3", 4), ("J4", 4), ("J5", 3), ("J6", 3), ("J2", 2)]:
    place(ref, xb + 1.75, Y0 + H - 4.6, 0)
    xb += npins * 3.5 + 1.0

# Agujeros M3: sin agujero en la esquina de la antena (sup. izq.)
place("H1", X0 + 3.5, Y0 + H - 3.5)
place("H2", X0 + W - 3.5, Y0 + 3.5)


# USB-C en el borde derecho
place("J1", X0 + W - 3.6, Y0 + 14.0, 90)


def pack(refs, rx, ry, rw, gap=GAP, step=0.25):
    """Empaquetado 'skyline' bottom-left: cada parte va a la x donde quede mas arriba."""
    refs = sorted(refs, key=lambda r: -(bbox(r)[0] * bbox(r)[1]))
    n = int(rw / step) + 1
    sky = [ry] * n
    top = ry
    for ref in refs:
        w, h, ox, oy = bbox(ref)
        k = int((w + gap) / step + 0.999)
        best = None
        for i in range(0, max(1, n - k + 1)):
            y = max(sky[i:i + k])
            if best is None or y < best[0] - 1e-6:
                best = (y, i)
        y, i = best
        place(ref, rx + i * step + ox, y + oy)
        for j in range(i, min(n, i + k)):
            sky[j] = y + h + gap
        top = max(top, y + h)
    return top


esp_pass = ["C1", "C2", "C3", "R1", "C4", "R2", "R3", "R4", "D1", "SW1", "SW2"]
usb = ["U3", "U2", "R5", "R6", "R7", "R8", "R9", "C5", "C6", "Q1", "Q2", "R10", "R11", "TP5", "TP6", "TP7", "TP8"]
power = ["U4", "L1", "C10", "C11", "C12", "D4", "D5", "C13", "C14", "U5", "C15", "R12", "D6",
         "F1", "D2", "D3", "C7", "C8", "C9", "TP1", "TP2", "TP3", "TP4"]
rtd1 = ["U6", "FB1", "C31", "C32", "C33", "R31", "R32", "JP31", "JP32", "JP33"]
rtd2 = ["U7", "FB2", "C41", "C42", "C43", "R41", "R42", "JP41", "JP42", "JP43"]
com = ["U8", "C50", "R50", "R51", "R52", "JP50", "U9", "C60", "C61", "C62", "C63", "C64"]

mod_bottom = Y0 + 9.5 + 10.5
XR = X0 + 21.5
RW = W - 21.5 - 12.5
yb = pack(esp_pass + usb, XR, Y0 + 1.5, RW)
ya = pack(rtd1, X0 + 1.5, mod_bottom + 1.5, 19.5)
ya = pack(rtd2, X0 + 1.5, ya + 1.5, 19.5)
yc = pack(com, X0 + 22.0, yb + 1.0, CW)
yp = pack(power + [r for r in ("H3", "H4") if r in fps], X0 + 22.5 + CW, yb + 1.0, W - 22.5 - CW - 1.0)
yc = max(yc, yp)
print("alturas: top", round(yb-Y0,1), "rtd", round(ya-Y0,1), "power", round(yp-Y0,1), "max", round(yc-Y0,1))
used = max(ya, yc) - Y0
used = max(yp, yc) - Y0
print("ALTURA_USADA", round(used, 1), "+ borneras ~11 =>", round(used + 11, 1))
# ---------- Zonas GND en ambas capas ----------
for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    z.SetNet(netitem("GND"))
    ol = z.Outline()
    ol.NewOutline()
    for (x, y) in pts:
        ol.Append(MM(x), MM(y))
    z.SetLocalClearance(MM(0.3))
    z.SetMinThickness(MM(0.25))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    z.SetThermalReliefGap(MM(0.3))
    z.SetThermalReliefSpokeWidth(MM(0.4))
    board.Add(z)

pcbnew.SaveBoard(OUT, board)
print("ok", W, H)
