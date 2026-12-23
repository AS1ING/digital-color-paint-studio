"""Supported relief: raised exclamation, curved substrate, thin contact skirts."""
import os,sys,time
sys.path.insert(0,os.path.abspath(os.environ.get("DCPS_SRC","src")))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import relief_geometry as rg, relief_lasso as rl, mesh_engine as m, lasso_paint as l, quick_paint as q, smart_ui as ui
u.register()
ctx=bpy.context;p=ctx.scene.u1cs_props;ctx.scene.unit_settings.scale_length=.001

def fixture(curved,triangulate):
    v=[];lookup={};faces=[];kinds=[];centers=[]
    def z(i,j):return (.065*(i*.25)**2+.028*(j*.25)**2) if curved else 0.
    def vert(i,j,h):
        key=(i,j,round(h,6))
        if key not in lookup:lookup[key]=len(v);v.append((i*.25,j*.25,z(i,j)+h))
        return lookup[key]
    def quad(coords,kind):
        fv=[vert(*co) for co in coords]
        for face in ([fv[:3],[fv[0],fv[2],fv[3]]] if triangulate else [fv]):
            faces.append(face);kinds.append(kind);centers.append(np.mean([v[i] for i in face],axis=0))
    def h(i,j):
        # two disconnected parts plus a nearby unrelated protrusion outside scope
        return .7 if (-2<=i<=1 and (1<=j<=7 or -6<=j<=-4)) or (8<=i<=10 and -1<=j<=1) else 0.
    for i in range(-12,12):
        for j in range(-12,12):
            height=h(i,j)
            quad([(i,j,height),(i+1,j,height),(i+1,j+1,height),(i,j+1,height)],'top' if height else 'base')
            for di,dj,ends in ((-1,0,((i,j+1),(i,j))),(1,0,((i+1,j),(i+1,j+1))),(0,-1,((i,j),(i+1,j))),(0,1,((i+1,j+1),(i,j+1)))):
                if height>h(i+di,j+dj):
                    a,b=ends
                    for lo,hi in zip((0,.025,.12),(.025,.12,height)):
                        quad([(*a,hi),(*a,lo),(*b,lo),(*b,hi)],'contact' if lo==0 else 'wall')
            # back face, different surface, same screen projection
            quad([(i,j,-1.2),(i,j+1,-1.2),(i+1,j+1,-1.2),(i+1,j,-1.2)],'back')
    mesh=bpy.data.meshes.new('Exclamation relief');mesh.from_pydata(v,[],faces);mesh.update()
    obj=bpy.data.objects.new('Exclamation relief',mesh);ctx.collection.objects.link(obj)
    ctx.view_layer.objects.active=obj;obj.select_set(True)
    work=q.new_paint_copy(ctx,obj,1)
    return work,np.array(kinds),np.array(centers)

def run(curved,triangulated):
    work,k,c=fixture(curved,triangulated)
    g=rg.ReliefGraph(work,ctx.scene)
    scope=np.flatnonzero((np.abs(c[:,0])<1.6)&(np.abs(c[:,1])<2.2))
    border=np.flatnonzero((k=='base') & (np.abs(c[:,0])<1.9)&(np.abs(c[:,1])<2.5)&((np.abs(c[:,0])>1.3)|(np.abs(c[:,1])>2.0)))
    # sample evenly throughout all four sides rather than just one row
    border=border[np.linspace(0,len(border)-1,70,dtype=int)]
    anchor=min(border,key=lambda i:np.linalg.norm(c[i,:2]-[-1.5,0]))
    tops=np.flatnonzero(k=='top')
    # Deliberately contaminate perimeter with a few hits on a raised letter.
    samples=np.r_[border,tops[np.linspace(0,len(tops)//2,8,dtype=int)]]
    surface=g.surface([anchor],samples,'AUTO',.05)
    if curved:
        assert surface.method=='CURVED',(surface.method,surface.error,surface.support,surface.total)
        explicit=g.surface([anchor],samples,'CURVED',.05)
        assert explicit.method=='CURVED'
    else:assert surface.method=='PLANE',surface.method
    result=g.select_relief(scope,surface,.05,5,True,True,[anchor])
    want=scope[np.isin(k[scope],['top','contact','wall'])]
    got=set(result);expected=set(want)
    missed=np.array(sorted(expected-got),int);extra=np.array(sorted(got-expected),int)
    print('MODE',surface.method,'samples',surface.support,surface.total,'error',surface.error,'got',len(got),'expected',len(expected),'missed',dict(zip(*np.unique(k[missed],return_counts=True))),'extra',dict(zip(*np.unique(k[extra],return_counts=True))))
    assert not len(extra),('paint leaked onto base/back',k[extra])
    assert len(got&set(want[k[want]=='top']))==len(want[k[want]=='top'])
    assert len(got&set(want[k[want]=='wall']))==len(want[k[want]=='wall'])
    assert len(got&set(want[k[want]=='contact']))>=.95*len(want[k[want]=='contact'])
    onlytop=g.select_relief(scope,surface,.05,5,True,False,[anchor])
    assert all(k[onlytop]=='top')
    nosnap=g.select_relief(scope,surface,.05,5,False,True,[anchor])
    assert len(nosnap)<len(result)
    assert not np.any(k[result]=='back')
    old=m.read_mesh_toolheads(work).copy();nv=len(work.data.vertices);nf=len(work.data.polygons)
    p.edit_auto_join=True;p.edit_protect_t1=True
    try:l._commit(ctx,work,result,2);raise AssertionError('protected base color should block commit')
    except ValueError:pass
    assert np.array_equal(old,m.read_mesh_toolheads(work))
    p.edit_protect_t1=False
    n=l._commit(ctx,work,result,2)
    assert n==len(result) and len(work.data.vertices)==nv and len(work.data.polygons)==nf
    colors=m.read_mesh_toolheads(work)
    assert np.all(colors[result]==2) and np.all(colors[k=='base']==1) and np.all(colors[k=='back']==1)
    print('PASS relief walls / contact / disconnected punctuation / locked colors / topology',curved,triangulated)
    return work
work=run(False,False)
work=run(True,True)
assert len(rl.perimeter_points([(0,0),(1,0),(1,1),(0,1)],64))==64
# UI wiring, defaults and distinct mode.
ctx.view_layer.objects.active=work;work.select_set(True)
p.active_tab='EDIT';p.edit_tool_tab='LASSO';p.edit_lasso_mode='RELIEF'
class Region: width=1440;height=900
widgets,_=ui._build_layout(ctx,Region())
tools={item['act'][1][1].get('tool') for item in widgets if item.get('act',('',))[0]=='op' and item['act'][1][0]=='u1cs.choose_paint_tool'}
assert 'RELIEF_LASSO' in tools and 'LASSO' not in tools
p.edit_lasso_mode='SURFACE'
widgets,_=ui._build_layout(ctx,Region())
assert any(it.get('act',('',))[0]=='op' and it['act'][1][0]=='u1cs.choose_paint_tool' and it['act'][1][1].get('tool')=='LASSO' for it in widgets)
assert bpy.ops.u1cs.relief_lasso.get_rna_type()
print('PASS relief and ordinary lasso pages, registered operator')
u.unregister()
