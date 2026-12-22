"""Importa el .ses de Freerouting a la PCB sin abrir pcbnew (KiCad 7 solo lo
permite desde el editor).

Uso: python3 ses_import.py <pcb> <ses>
Borra las pistas y vías no bloqueadas, conserva las bloqueadas (ruteo manual)
y agrega las del .ses que no coinciden con ellas.
"""
import re
import sys
import pcbnew

pcb, ses = sys.argv[1], sys.argv[2]
b = pcbnew.LoadBoard(pcb)
s = open(ses).read()
res = float(re.search(r'\(resolution um (\d+)\)', s).group(1))


def mm(v):
    return float(v) / res / 1000.0


def pt(x, y):
    return pcbnew.VECTOR2I(pcbnew.FromMM(mm(x)), pcbnew.FromMM(-mm(y)))


# padstacks de vía: "Via[0-1]_600:300_um" -> (diámetro, taladro)
VIA = {}
for name in re.findall(r'\(padstack "?(Via\[0-1\]_(\d+):(\d+)_um)"?', s):
    VIA[name[0]] = (int(name[1]) / 1000.0, int(name[2]) / 1000.0)

keep_seg, keep_via = set(), set()
for t in list(b.GetTracks()):
    if t.IsLocked():
        if t.GetClass() == "PCB_VIA":
            p = t.GetPosition()
            keep_via.add((round(pcbnew.ToMM(p.x), 2), round(pcbnew.ToMM(p.y), 2)))
        else:
            a, c = t.GetStart(), t.GetEnd()
            k = tuple(sorted([(round(pcbnew.ToMM(a.x), 2), round(pcbnew.ToMM(a.y), 2)),
                              (round(pcbnew.ToMM(c.x), 2), round(pcbnew.ToMM(c.y), 2))]))
            keep_seg.add((t.GetLayerName(), k))
    else:
        b.Remove(t)

added_t = added_v = 0
net_re = re.compile(r'\(net ("[^"]*"|\S+)\s')
pos = s.find("(network_out")
for m in net_re.finditer(s, pos):
    name = m.group(1).strip('"')
    # cuerpo de la red: hasta el próximo "(net " o el final
    nxt = net_re.search(s, m.end())
    body = s[m.end(): nxt.start() if nxt else len(s)]
    net = b.FindNet(name)
    if net is None:
        print("red desconocida:", name)
        continue
    for layer, width, coords in re.findall(r'\(path (\S+) (\d+)\s+([-\d\s]+)\)', body):
        xy = coords.split()
        pts = [(xy[i], xy[i + 1]) for i in range(0, len(xy), 2)]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            k = tuple(sorted([(round(mm(x0), 2), round(-mm(y0), 2)), (round(mm(x1), 2), round(-mm(y1), 2))]))
            if k[0] == k[1] or (layer, k) in keep_seg:
                continue
            t = pcbnew.PCB_TRACK(b)
            t.SetStart(pt(x0, y0))
            t.SetEnd(pt(x1, y1))
            t.SetWidth(pcbnew.FromMM(mm(width)))
            t.SetLayer(b.GetLayerID(layer))
            t.SetNet(net)
            b.Add(t)
            added_t += 1
    for stack, x, y in re.findall(r'\(via "?(Via\[0-1\]_\d+:\d+_um)"?\s+(-?\d+) (-?\d+)', body):
        if (round(mm(x), 2), round(-mm(y), 2)) in keep_via:
            continue
        d, drill = VIA[stack]
        v = pcbnew.PCB_VIA(b)
        v.SetPosition(pt(x, y))
        v.SetWidth(pcbnew.FromMM(d))
        v.SetDrill(pcbnew.FromMM(drill))
        v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        v.SetViaType(pcbnew.VIATYPE_THROUGH)
        v.SetNet(net)
        b.Add(v)
        added_v += 1

pcbnew.SaveBoard(pcb, b)
print("pistas agregadas: %d, vías: %d" % (added_t, added_v))
