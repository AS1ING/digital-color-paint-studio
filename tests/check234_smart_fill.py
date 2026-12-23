"""Regression for geometry-based smart fill and independently colored recesses."""
import os,sys,time
sys.path.insert(0,os.path.abspath(os.environ.get("DCPS_SRC","src")))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import smart_fill_geometry as sf, mesh_engine as m, lasso_paint as l, quick_paint as q
u.register()
ctx=bpy.context;p=ctx.scene.u1cs_props
ctx.scene.unit_settings.scale_length=.001
# two raised square rings resembling the letters Б and Ь.
# Interior floors are physically separate from background, but same level.
v=[];lookup={};faces=[];kinds=[];centers=[]
def vert(x,y,z):
    key=(x,y,z)
    if key not in lookup:lookup[key]=len(v);v.append(key)
    return lookup[key]
def quad(coords,kind):
    faces.append([vert(*co) for co in coords]);kinds.append(kind);centers.append(np.mean(coords,axis=0))
def height(x,y):
    if (1<=x<=3 or 5<=x<=7) and 1<=y<=3 and not (x in (2,6) and y==2):return .5
    return 0.
for x in range(9):
    for y in range(5):
        h=height(x,y);kind='rim' if h else ('hole' if x in (2,6) and y==2 else 'floor')
        quad([(x,y,h),(x+1,y,h),(x+1,y+1,h),(x,y+1,h)],kind)
        for dx,dy,ends in ((-1,0,((x,y+1),(x,y))),(1,0,((x+1,y),(x+1,y+1))),(0,-1,((x,y),(x+1,y))),(0,1,((x+1,y+1),(x,y+1)))):
            lo=height(x+dx,y+dy)
            if h>lo:
                a,b=ends;quad([(*a,h),(*a,lo),(*b,lo),(*b,h)],'wall')
mesh=bpy.data.meshes.new('Letter relief');mesh.from_pydata(v,[],faces);mesh.update()
obj=bpy.data.objects.new('Letter relief',mesh);ctx.collection.objects.link(obj)
ctx.view_layer.objects.active=obj;obj.select_set(True)
p.edit_active_toolhead='1'
for name,rgb in (('Original dark',(.03,.03,.03,1)),('Original light',(.85,.85,.85,1))):
    mat=bpy.data.materials.new(name);mat.diffuse_color=rgb;mesh.materials.append(mat)
mesh.polygons.foreach_set('material_index',np.isin(kinds,['rim','wall']).astype(np.int32))
work=q.new_paint_copy(ctx,obj,1);p=ctx.scene.u1cs_props
kinds=np.asarray(kinds);centers=np.asarray(centers)
holes=np.flatnonzero(kinds=='hole');floor=np.flatnonzero(kinds=='floor');rim=np.flatnonzero(kinds=='rim');walls=np.flatnonzero(kinds=='wall')
g=sf.FillGraph(work,ctx.scene)
assert len(holes)==2
seed=int(holes[0])
for mode in ('ANGLE','RELIEF','AUTO'):
    result=g.pick(seed,mode,30,.05,None)
    assert np.array_equal(result,[seed]),(mode,result)
    between=g.pick(int(floor[0]),mode,30,.05,None)
    assert set(between)==set(floor),(mode,between)
print('PASS single-hole and background separated from walls and letters')
# Batch: scope includes both disconnected holes plus intervening background,
# excludes top and wall even if their current colors are identical.
all_ids=np.arange(g.n,dtype=np.int32)
result=g.select(seed,'RELIEF',30,.05,None,ids=all_ids,all_floor=True)
assert set(result)==set(np.r_[holes,floor])
limited=g.select(seed,'RELIEF',30,.05,None,ids=holes,all_floor=True)
assert np.array_equal(limited,holes)
assert not len(g.select(seed,'RELIEF',30,.05,None,ids=rim,all_floor=True))
assert np.array_equal(g.pick(seed,'RELIEF',30,.05,.1),[seed])
print('PASS batch recess floor, outline limits, local radius')
# Source color mode honors the original even after manual paint assignments.
old=m.read_mesh_toolheads(work);old[holes]=2;old[rim]=2;old[walls]=2
m.write_mesh_toolheads(work,old,p,ctx)
g=sf.FillGraph(work,ctx.scene,color=True)
assert g.lab is not None and g.color_source=='MATERIALS'
assert np.array_equal(g.pick(seed,'COLOR',30,.05,None),[seed])
# Geometry still separates incorrectly colored recess even when letter has same color.
selected=g.pick(seed,'RELIEF',30,.05,None)
assert np.array_equal(selected,[seed])
p.edit_auto_join=True
p.edit_protect_t2=True
try:
    l._commit(ctx,work,holes,1);raise AssertionError('protected head changed')
except ValueError:pass
assert np.array_equal(m.read_mesh_toolheads(work),old)
p.edit_protect_t2=False
n=l._commit(ctx,work,holes,1)
assert n==2
out=m.read_mesh_toolheads(work)
assert set(out[holes])=={1} and set(out[rim])=={2} and set(out[walls])=={2}
assert len(work.data.polygons)==len(faces) and len(work.data.vertices)==len(v)
assert np.all(l._get(work.data.attributes['u1_fixed_tool'].data,'value')[holes]==1)
print('PASS transactional paint, fixed heads and unchanged mesh topology')
# Index and local query on a substantial synthetic triangle mesh.
bpy.ops.mesh.primitive_grid_add(x_subdivisions=350,y_subdivisions=350,size=30)
large=ctx.active_object
t=time.perf_counter();index=sf.FillGraph(large,ctx.scene);build=time.perf_counter()-t
start=index.n//2
t=time.perf_counter();hit=index.pick(start,'RELIEF',30,.05,2.);elapsed=time.perf_counter()-t
assert len(hit)>0 and len(hit)<index.n and start in hit
print(f'PASS local index {index.n:,} faces: build {build:.3f}s, query {elapsed:.3f}s ({len(hit):,} faces)')
from u1_color_audit import smart_ui as ui
ctx.view_layer.objects.active=work
work.select_set(True)
p.active_tab='EDIT';p.edit_tool_tab='SEGMENTS';p.edit_segment_mode='SMART'
class Region: width=1440;height=900
for mode in ('AUTO','ANGLE','RELIEF','COLOR'):
    p.fill_mode=mode
    widgets,_=ui._build_layout(ctx,Region())
    tools={item['act'][1][1].get('tool') for item in widgets if item.get('act',('',))[0]=='op' and item['act'][1][0]=='u1cs.choose_paint_tool'}
    assert {'SMART_FILL','FLOOR_FILL'}.issubset(tools)
print('PASS Smart Fill buttons in all four modes')
assert bpy.ops.u1cs.smart_fill.get_rna_type()
u.unregister()
