"""Semantic map compatibility, editing, geometry, paint independence and mocked AI fusion."""
import os,sys,tempfile,json
from pathlib import Path
sys.path.insert(0,os.path.abspath(os.environ.get('DCPS_SRC','src')))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import semantic_map as s, semantic_core as core, mesh_engine as m, quick_paint as q, lasso_paint as l
u.register();ctx=bpy.context;p=ctx.scene.u1cs_props
for i in range(1,5):p.set_slot(i,role='MODEL' if i==1 else 'ACCENT',enabled=True)
orig=ctx.active_object;nv=len(orig.data.vertices);nf=len(orig.data.polygons)
assert bpy.ops.u1cs.semantic_build(mode='SEGMENTS')=={'FINISHED'}
obj=ctx.active_object
assert obj!=orig and len(orig.data.polygons)==nf and len(obj.data.vertices)==nv and s.has(obj)
assert p.edit_tool_tab=='OBJECTS' and p.edit_view_mode=='SEMANTIC'
# Legacy version from #19 including id zero.
lab=np.array([0,0,1,1,2,2],np.int32)
obj.data.attributes[s.ATTR].data.foreach_set('value',lab)
obj.data[s.META]=json.dumps({0:['Base',0],1:['Face',2],2:['Hair',1]})
s._STATS.clear();assert s.records(obj)[1]['name']=='Face'
assert bpy.ops.u1cs.semantic_action(action='SELECT',sid=1)=={'FINISHED'}
p.edit_active_toolhead='3';assert bpy.ops.u1cs.semantic_action(action='PAINT')=={'FINISHED'}
assert np.array_equal(s.labels(obj),lab)
assert np.all(m.read_mesh_toolheads(obj)[lab==1]==3)
assert bpy.ops.u1cs.semantic_action(action='LOCK',sid=1)=={'FINISHED'}
before=m.read_mesh_toolheads(obj).copy()
try:s.assign(ctx,obj,lab==1,2)
except ValueError:pass
else:raise AssertionError('Locked object changed')
assert np.array_equal(before,m.read_mesh_toolheads(obj))
assert bpy.ops.u1cs.semantic_action(action='LOCK',sid=1)=={'FINISHED'}
assert bpy.ops.u1cs.semantic_action(action='MARK',sid=2)=={'FINISHED'}
assert bpy.ops.u1cs.semantic_action(action='MERGE',sid=1)=={'FINISHED'}
assert set(s.labels(obj))=={0,1};assert not (2 in s.records(obj))
# Outliner mirror is collections only; does not add geometry or targets.
num=len(ctx.scene.objects)
assert bpy.ops.u1cs.semantic_action(action='OUTLINER')=={'FINISHED'}
assert len(ctx.scene.objects)==num
assert bpy.ops.u1cs.semantic_action(action='OUTLINER')=={'FINISHED'}
assert len([c for c in ctx.scene.collection.children if c.get('dcps_semantic_owner')==obj])==1
from u1_color_audit import smart_ui as ui
class Region: width=1440;height=1000
p.active_tab='EDIT';p.edit_tool_tab='OBJECTS';widgets,_=ui._build_layout(ctx,Region())
assert len([w for w in widgets if w['kind']=='edit_tab'])==7
assert any(w.get('act',('',))[0]=='op' and w['act'][1][0]=='u1cs.semantic_action' for w in widgets)
p.active_tab='SEG';ui._STATE['open'].add('semantic_build');widgets,_=ui._build_layout(ctx,Region())
assert any(w.get('act',('',))[0]=='op' and w['act'][1][0]=='u1cs.semantic_build' for w in widgets)
p.active_tab='EDIT'
# Toggle viewport labels safely; tool ids unchanged.
p.edit_view_mode='TOOLHEADS';p.edit_view_mode='SEMANTIC'
assert np.array_equal(before,m.read_mesh_toolheads(obj))
# Mesh edit selected subset -> new semantic region, preserve heads.
obj.data.polygons.foreach_set('select',np.array([False,False,True,False,False,False]))
assert bpy.ops.u1cs.semantic_name(create=True,name='New detail')=={'FINISHED'}
assert len(set(s.labels(obj)))==3
assert np.array_equal(before,m.read_mesh_toolheads(obj))
# Explicit refinement using existing paint transaction adopts touched faces only.
current=s.labels(obj).copy();sid=int(current[2]);obj['dcps_semantic_active']=sid
p.semantic_edit_with_paint=True
mask=np.array([True,False,False,False,False,False])
oldlabels,n=m.read_mesh_segments(obj);tools=m.read_mesh_toolheads(obj)
l.commit_region_plan(ctx,obj,oldlabels,n,l._seams(obj.data),tools,mask)
assert s.labels(obj)[0]==sid and np.array_equal(s.labels(obj)[1:],current[1:])
assert np.array_equal(m.read_mesh_toolheads(obj),before)
p.semantic_edit_with_paint=False
# Independent projection votes: specific label wins; unseen face gets strong
# edge support; visible negative stays unclassified.
score=np.array([[.9,0,0,0],[.95,.9,0,0]],np.float32)
seen=np.array([8,8,0,8],np.float32);a=np.array([0,1,2]);b=np.array([1,2,3])
norm=np.tile([0,0,1.],(4,1));area=np.ones(4)
got=core.fuse(score,seen,a,b,norm,area,.5)
assert got.tolist()==[0,1,1,-1],got
assert core.complete_shapes(np.array([0,0,0,0,-1,1,-1]),np.array([0,0,0,0,0,1,1]),np.ones(7)).tolist()==[0,0,0,0,0,1,-1]
with tempfile.TemporaryDirectory() as td:
 path=Path(td)/'map.png'
 assert bpy.ops.u1cs.semantic_export(filepath=str(path))=={'FINISHED'}
 assert path.read_bytes()[:8]==b'\x89PNG\r\n\x1a\n' and path.with_suffix('.json').is_file()
 blend=Path(td)/'check.blend';actual=s.labels(obj).copy()
 bpy.ops.wm.save_as_mainfile(filepath=str(blend))
 bpy.ops.wm.open_mainfile(filepath=str(blend))
 obj=bpy.context.active_object
 assert np.array_equal(s.labels(obj),actual) and len(obj.data.vertices)==nv
 assert np.array_equal(m.read_mesh_toolheads(obj),before)
print('SEMANTIC TEST PASS: Outliner, Smart Card, legacy map, labels, paint, lock, merge, split, PNG, save/reload, mocked AI')
u.unregister()
