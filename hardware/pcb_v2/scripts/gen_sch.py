# gen_sch.py - Genera el esquematico KiCad 7 (.kicad_sch) a partir de design.py
# Estilo "etiquetas en cada pin": cada pin lleva una etiqueta local con su red,
# los pines sin uso llevan bandera de no-conexion.
import copy, uuid, sys
sys.path.insert(0, '/home/claude/pcb')
from kiutils.schematic import Schematic
from kiutils.items.schitems import (SchematicSymbol, LocalLabel, NoConnect, Text,
                                    SymbolProjectInstance, SymbolProjectPath)
from kiutils.items.common import Position, Property, Effects, Font, Justify, PageSettings
from symlib import lib
import design

PROJECT = "ClimaCasa_v2"
U = lambda: str(uuid.uuid4())
G = 2.54


def snap(v):
    return round(v / G) * G


def flatten(libname, name):
    L = lib(libname)
    s = [x for x in L.symbols if x.entryName == name][0]
    if s.extends:
        base = copy.deepcopy(flatten(libname, s.extends))
        # propiedades del derivado sobreescriben las del base
        for p in s.properties:
            for bp in base.properties:
                if bp.key == p.key:
                    bp.value = p.value
        base.entryName = name
        for u in base.units:
            u.entryName = name
        return base
    return copy.deepcopy(s)


sch = Schematic.create_new()
sch.version = 20230121
sch.generator = "eeschema"
sch.paper = PageSettings(paperSize="A0")
root_uuid = U()
sch.uuid = root_uuid

libcache = {}


def libsym(p):
    key = p["lib"] + ":" + p["sym"]
    if key not in libcache:
        s = flatten(p["lib"], p["sym"])
        s.libraryNickname = p["lib"]
        s.entryName = p["sym"]
        for u in s.units:
            u.libraryNickname = None
            u.entryName = p["sym"]
        libcache[key] = s
        sch.libSymbols.append(s)
    return libcache[key]


def pins_of(s):
    out = []
    for u in s.units:
        for pn in u.pins:
            out.append(pn)
    return out


# --- Agrupar por seccion para ordenar el dibujo ---
sections = [
    ("ESP32", lambda p: p["ref"] in ("U1", "C1", "C2", "C3", "R1", "C4", "U10", "R2", "R3", "SW1", "SW2", "R4", "D1")),
    ("USB / CP2102N / auto-reset", lambda p: p["ref"] in ("J1", "R5", "R6", "U2", "U3", "R7", "R8", "R9", "C5", "C6", "Q1", "Q2", "R10", "R11")),
    ("Alimentacion", lambda p: p["ref"] in ("J2", "F1", "D2", "D3", "C7", "C8", "C9", "U4", "C10", "L1", "C11", "C12", "D4", "D5", "C13", "C14", "U5", "C15", "R12", "D6")),
    ("RTD 1", lambda p: p["ref"] in ("U6", "FB1", "C31", "C32", "C33", "R31", "R32", "R33", "JP31", "JP32", "JP33", "J3")),
    ("RTD 2", lambda p: p["ref"] in ("U7", "FB2", "C41", "C42", "C43", "R41", "R42", "R43", "JP41", "JP42", "JP43", "J4")),
    ("RS485", lambda p: p["ref"] in ("U8", "C50", "R13", "R50", "R51", "R52", "JP50", "J5")),
    ("RS232", lambda p: p["ref"] in ("U9", "C60", "C61", "C62", "C63", "C64", "J6")),
    ("Pruebas y mecanica", lambda p: p["ref"].startswith(("TP", "H"))),
]
assigned = set()
grouped = []
for title, f in sections:
    g = [p for p in design.parts if f(p)]
    assigned |= {p["ref"] for p in g}
    grouped.append((title, g))
left = [p for p in design.parts if p["ref"] not in assigned]
assert not left, [p["ref"] for p in left]

PAGE_W = 1150
x0, y = 20.32, 30.48
for title, group in grouped:
    sch.texts.append(Text(text="== " + title + " ==", position=Position(snap(x0), snap(y - 10), 0),
                          effects=Effects(font=Font(height=3, width=3, bold=True)), uuid=U()))
    x = x0
    rowh = 0
    for p in group:
        s = libsym(p)
        pl = pins_of(s)
        if pl:
            xs = [pn.position.X for pn in pl]
            ys = [-pn.position.Y for pn in pl]
            minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
        else:
            minx = maxx = miny = maxy = 0
        w = (maxx - minx) + 45  # margen para etiquetas a ambos lados
        h = (maxy - miny) + 20
        if x + w > PAGE_W:
            x = x0
            y += rowh
            rowh = 0
        sx = round(snap(x - minx + 22), 2)
        sy = round(snap(y - miny + 8), 2)
        props = [
            Property(key="Reference", value=p["ref"], id=0, position=Position(sx, snap(sy + miny - 4), 0),
                     effects=Effects(font=Font(height=1.27, width=1.27))),
            Property(key="Value", value=p["value"], id=1, position=Position(sx, snap(sy + maxy + 4), 0),
                     effects=Effects(font=Font(height=1.27, width=1.27))),
            Property(key="Footprint", value=p["fp"], id=2, position=Position(sx, sy, 0),
                     effects=Effects(font=Font(height=1.27, width=1.27), hide=True)),
            Property(key="Datasheet", value="", id=3, position=Position(sx, sy, 0),
                     effects=Effects(font=Font(height=1.27, width=1.27), hide=True)),
            Property(key="LCSC", value=p["lcsc"], id=4, position=Position(sx, sy, 0),
                     effects=Effects(font=Font(height=1.27, width=1.27), hide=True)),
        ]
        sym_uuid = U()
        ss = SchematicSymbol(libraryNickname=p["lib"], entryName=p["sym"],
                             position=Position(sx, sy, 0), unit=1, inBom=True, onBoard=True,
                             uuid=sym_uuid, properties=props,
                             pins={pn.number: U() for pn in pl})
        ss.instances = [SymbolProjectInstance(name=PROJECT, paths=[
            SymbolProjectPath(sheetInstancePath="/" + root_uuid, reference=p["ref"], unit=1)])]
        sch.schematicSymbols.append(ss)
        for pn in pl:
            ax = round(sx + pn.position.X, 2)
            ay = round(sy - pn.position.Y, 2)
            net = p["pins"].get(pn.number)
            if net:
                ang = (pn.position.angle + 180) % 360
                sch.labels.append(LocalLabel(text=net, position=Position(ax, ay, ang),
                                             effects=Effects(font=Font(height=1.27, width=1.27),
                                                             justify=Justify(horizontally="right" if ang == 180 else "left" if ang == 0 else None)),
                                             uuid=U()))
            else:
                sch.noConnects.append(NoConnect(position=Position(ax, ay), uuid=U()))
        x += w
        rowh = max(rowh, h)
    y += rowh + 25

sch.to_file('/home/claude/pcb/ClimaCasa_v2/ClimaCasa_v2.kicad_sch')
print("partes:", len(design.parts), "simbolos de libreria:", len(libcache), "alto usado:", y)
