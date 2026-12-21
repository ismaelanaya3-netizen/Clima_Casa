# verify_net.py - Compara la netlist exportada por KiCad con design.py
import sys, collections, xml.etree.ElementTree as ET
sys.path.insert(0, '/home/claude/pcb')
import design

root = ET.parse(sys.argv[1]).getroot()
got = {}
for net in root.iter('net'):
    name = net.get('name').lstrip('/')
    for nd in net.iter('node'):
        got[(nd.get('ref'), nd.get('pin'))] = name
want = {}
for p in design.parts:
    for pin, n in p['pins'].items():
        want[(p['ref'], pin)] = n
errs = []
for k, n in want.items():
    g = got.get(k)
    if g != n:
        errs.append(("esperado", k, n, "obtenido", g))
# pines sin red de diseno pero conectados a una red con nombre (no "unconnected")
for k, g in got.items():
    if k not in want and not g.startswith('unconnected'):
        errs.append(("extra", k, g))
nets = collections.defaultdict(list)
for k, n in want.items():
    nets[n].append(k)
single = {n: v for n, v in nets.items() if len(v) < 2}
comps = {c.get('ref') for c in root.iter('comp')}
print("componentes en netlist:", len(comps), "/ diseno:", len(design.parts))
print("redes de diseno:", len(nets), "| pines conectados:", len(want))
print("redes con un solo pin:", single)
print("discrepancias:", len(errs))
for e in errs[:40]:
    print("  ", e)
sys.exit(1 if errs or single else 0)
