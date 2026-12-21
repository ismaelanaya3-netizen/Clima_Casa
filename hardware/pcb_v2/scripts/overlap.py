import pcbnew,sys,itertools
b=pcbnew.LoadBoard(sys.argv[1])
ec=b.GetBoardEdgesBoundingBox()
L=[]
for f in b.GetFootprints():
    c=f.GetCourtyard(pcbnew.F_CrtYd)
    if c.OutlineCount()==0:
        c=pcbnew.SHAPE_POLY_SET(); bb=f.GetBoundingBox(False,False)
        c.NewOutline(); [c.Append(x,y) for x,y in [(bb.GetX(),bb.GetY()),(bb.GetRight(),bb.GetY()),(bb.GetRight(),bb.GetBottom()),(bb.GetX(),bb.GetBottom())]]
    L.append((f.GetReference(),c))
n=0
for (a,ca),(r,cr) in itertools.combinations(L,2):
    i=ca.CloneDropTriangulation() if hasattr(ca,'CloneDropTriangulation') else pcbnew.SHAPE_POLY_SET(ca)
    i.BooleanIntersection(cr,pcbnew.SHAPE_POLY_SET.PM_FAST)
    if i.OutlineCount() and i.Area()>pcbnew.FromMM(0.05)**2: print('SOLAPE',a,r,round(i.Area()/1e12,2),'mm2'); n+=1
print('solapes de courtyard:',n,'| tablero',round(pcbnew.ToMM(ec.GetWidth())),'x',round(pcbnew.ToMM(ec.GetHeight())),'mm')
