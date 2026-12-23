"""Detail lasso: concave seams, convex rims, stepped backgrounds and commit safety."""
import os,sys
sys.path.insert(0,os.path.abspath(os.environ.get('DCPS_SRC','src')))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import detail_geometry as dg, lasso_paint as l, quick_paint as q, mesh_engine as m, smart_ui as ui, i18n
u.register()
ctx=bpy.context;p=ctx.scene.u1cs_props;ctx.scene.unit_settings.scale_length=.001
# grid of two base heights, with a continuous raised shape crossing the step
v=[];lookup={};faces=[];kinds=[];centers=[]
def vert(i,j,z):
    key=(i,j,z)
    if key not in lookup:lookup[key]=len(v);v.append((i*.25,j*.25,z))
    return lookup[key]
def quad(coords,kind):
    fv=[vert(*co) for co in coords]
    for f in (fv[:3],[fv[0],fv[2],fv[3]]):
        faces.append(f);kinds.append(kind);centers.append(np.mean([v[i] for i in f],axis=0))
def bird(i,j):
    return (-5<=i<=5 and -1<=j<=1) or (-1<=i<=1 and -4<=j<=4)
def h(i,j):return 1.4 if bird(i,j) else (.45 if i>=0 else 0.)
# Split the entire vertical edge at each potential intermediate height to
# ensure both sides of the step agree on shared edge topology.
for i in range(-10,10):
    for j in range(-10,10):
        ht=h(i,j)
        quad([(i,j,ht),(i+1,j,ht),(i+1,j+1,ht),(i,j+1,ht)],'top' if bird(i,j) else 'base')
        for di,dj,ends in ((-1,0,((i,j+1),(i,j))),(1,0,((i+1,j),(i+1,j+1))),(0,-1,((i,j),(i+1,j))),(0,1,((i+1,j+1),(i,j+1)))):
            lo=h(i+di,j+dj)
            if ht>lo:
                a,b=ends;levels=sorted({lo,ht} | ({.45} if lo<.45<ht else set()))
                for low,high in zip(levels,levels[1:]):
                    # outward-facing wall: a high, a low, b low, b high
                    quad([(*a,high),(*a,low),(*b,low),(*b,high)],'wall' if bird(i,j) else 'basewall')
        quad([(i,j,-1),(i,j+1,-1),(i+1,j+1,-1),(i+1,j,-1)],'back')
me=bpy.data.meshes.new('Detail stepped test');me.from_pydata(v,[],faces);me.update()
ob=bpy.data.objects.new('Detail stepped test',me);ctx.collection.objects.link(ob)
ctx.view_layer.objects.active=ob;ob.select_set(True)
work=q.new_paint_copy(ctx,ob,1)
g=dg.DetailGraph(work,ctx.scene);k=np.array(kinds);c=np.array(centers)
ids=np.flatnonzero((abs(c[:,0])<1.8)&(abs(c[:,1])<1.55)).astype(np.int32)
visible=np.isin(k[ids],['top','base'])
facing=g.norm[ids,2];gap=np.where(k[ids]=='back',2.,.1)
scope=g.scope(ids,visible,facing,gap,True)
pos=[int(np.flatnonzero(k=='top')[len(np.flatnonzero(k=='top'))//2])]
# Test color independence, explicit negative, and no leakage to a rear shell.
neg=[int(np.flatnonzero((k=='base')&(c[:,0]>1.4)&(c[:,0]<1.6)&(c[:,1]>.8)&(c[:,1]<1.2))[0])]
result=scope.select(pos,neg,75.,True,False)
want=ids[np.isin(k[ids],['top','wall'])]
print('synthetic selected',len(result),'want',len(want),'missed',dict(zip(*np.unique(k[np.setdiff1d(want,result)],return_counts=True))),'extras',dict(zip(*np.unique(k[np.setdiff1d(result,want)],return_counts=True))))
assert all(i in result for i in pos) and not any(i in result for i in neg)
assert not np.any(k[result]=='back')
assert len(np.intersect1d(want,result))>=.90*len(want)
assert not np.any(np.isin(k[result],['base','basewall']))
field=scope.boundary_offset(result,neg)
shrink=field.selection(-.30);grow=field.selection(.30)
assert len(shrink)<len(result)<len(grow),(len(shrink),len(result),len(grow))
assert np.all(np.isin(shrink,result)) and np.all(np.isin(result,grow))
assert np.all(np.isin(grow,scope.ids)) and not np.any(k[grow]=='back')
assert not any(f in grow for f in neg)
assert np.array_equal(field.selection(0),result)
print('offset fixture',len(shrink),len(result),len(grow))

assert not len(scope.select([],neg))
no_walls=g.scope(ids,visible,facing,gap,False).select(pos,neg,75.,True,False)
assert not np.any(k[no_walls]=='wall')
result=grow
before=m.read_mesh_toolheads(work).copy();nf=len(work.data.polygons);nv=len(work.data.vertices)
p.edit_auto_join=True;p.edit_protect_t1=True
try:l._commit(ctx,work,result,2);raise AssertionError('locked color')
except ValueError:pass
assert np.array_equal(before,m.read_mesh_toolheads(work))
p.edit_protect_t1=False
assert l._commit(ctx,work,result,2)==len(result)
after=m.read_mesh_toolheads(work)
assert np.all(after[result]==2) and np.all(after[np.setdiff1d(np.arange(nf),result)]==1)
assert len(work.data.vertices)==nv and len(work.data.polygons)==nf
# Both legacy modes and new mode are distinct UI routes.
p.active_tab='EDIT';p.edit_tool_tab='LASSO'
class Region: width=1440;height=900
for mode,name in [('SURFACE','LASSO'),('RELIEF','RELIEF_LASSO'),('DETAIL','DETAIL_LASSO')]:
    p.edit_lasso_mode=mode;items,_=ui._build_layout(ctx,Region())
    found={i['act'][1][1].get('tool') for i in items if i.get('act',('',))[0]=='op' and i['act'][1][0]=='u1cs.choose_paint_tool'}
    assert name in found
    if mode=='DETAIL':assert 'AREA' in found
    assert not ({'LASSO','RELIEF_LASSO','DETAIL_LASSO'}-{name})&found
assert bpy.ops.u1cs.detail_lasso.get_rna_type()
assert i18n.english('По детали')=='By detail'
u.unregister()
print('PASS detail selection, stepped base, protected colors, unchanged topology, three modes, localization')
