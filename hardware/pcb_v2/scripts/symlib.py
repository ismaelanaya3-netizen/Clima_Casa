from kiutils.symbol import SymbolLib
import functools
SYMDIR='/usr/share/kicad/symbols/'
@functools.lru_cache(None)
def lib(name): return SymbolLib.from_file(SYMDIR+name+'.kicad_sym')
def get(libname, sym):
    L=lib(libname)
    s=[x for x in L.symbols if x.entryName==sym][0]
    return L,s
def pins(libname, sym):
    L,s=get(libname,sym)
    base=s
    while base.extends:
        base=[x for x in L.symbols if x.entryName==base.extends][0]
    out=[]
    for u in base.units:
        for p in u.pins: out.append((p.number,p.name,p.electricalType,p.position.X,p.position.Y,p.position.angle, u.unitId))
    return out
