import os,sys
sys.path.insert(0,os.path.abspath(os.environ.get("DCPS_SRC","src")))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import mesh_engine as m, model_workflow as w, quick_paint as q, smart_ui as ui, lasso_paint as l
u.register();ctx=bpy.context;p=ctx.scene.u1cs_props
ctx.scene.unit_settings.scale_length=.001
raw=ctx.active_object;raw.data.materials.clear()
p.edit_active_toolhead='3';p.manual_base_head='AUTO'
class Region: width=1440;height=900
def actions(tab):
 p.active_tab=tab;ui._STATE['scroll']=0;ws,_=ui._build_layout(ctx,Region())
 return [(x.get('text',''),x['act'][1]) for x in ws if x.get('act') and x['act'][0]=='op']
assert 'u1cs.prepare_for_paint' in [a[1][0] for a in actions('SEG')]
p.edit_tool_tab='BRUSH'; assert 'u1cs.choose_paint_tool' in [a[1][0] for a in actions('EDIT')]
assert w.color_source(raw)=='NONE'
p.active_tab='SEG'
old=set(bpy.data.objects)
assert bpy.ops.u1cs.prepare_for_paint()=={'FINISHED'}
work=ctx.active_object
assert work!=raw and raw.hide_get() and raw.get('u1cs_paint_backup')
assert work.matrix_world==raw.matrix_world and len(work.data.polygons)==len(raw.data.polygons)
assert w.source_of(work)==raw and not raw.data.attributes.get('u1_tool_id')
base=int(m.read_mesh_toolheads(work)[0]);assert base!=3
assert bpy.ops.u1cs.compare_original()=={'FINISHED'} and ctx.active_object==raw
assert bpy.ops.u1cs.compare_original()=={'FINISHED'} and ctx.active_object==work and raw.hide_get()
p.edit_replace_from=str(base);setattr(p,f'edit_protect_t{base}',True)
assert bpy.ops.u1cs.replace_head()=={'CANCELLED'}
assert np.all(m.read_mesh_toolheads(work)==base)
setattr(p,f'edit_protect_t{base}',False)
assert bpy.ops.u1cs.replace_head()=={'FINISHED'} and np.all(m.read_mesh_toolheads(work)==3)
assert bpy.ops.u1cs.isolate_head()=={'FINISHED'}
assert m.is_preview_active()
layer=m._PREVIEW['view'];assert sum(len(x[0]) for x in layer.chunks(p,m._PREVIEW))==36
m.cancel_preview(ctx);assert not work.hide_get()
print('RAW MODEL, SAME POSITION, ORIGINAL, LOCK/REPLACE, ISOLATION PASS',flush=True)
bpy.ops.mesh.primitive_cube_add(location=(4,0,0));raw2=ctx.active_object;raw2.data.materials.clear()
for i,c in enumerate(((.7,.1,.1,1),(.1,.2,.7,1))):
 mat=bpy.data.materials.new('Source_'+str(i));mat.diffuse_color=c;raw2.data.materials.append(mat)
for f in raw2.data.polygons:f.material_index=int(f.index>=2)
assert w.color_source(raw2)=='MATERIALS'
assert len(w.material_rows(raw2,p))==2
wc=q.new_paint_copy(ctx,raw2,3,mode='MAP',mapping={0:2,1:2})
assert np.all(m.read_mesh_toolheads(wc)==2)
lab,n=m.read_mesh_segments(wc);assert n>=2 and len(set(lab))>=2
print('MATERIAL SLOTS',len(raw2.data.materials),len(wc.data.materials),flush=True);assert len(raw2.data.materials)==2 and len(wc.data.materials)>=4
print('MATERIAL MAP, SAME HEAD INDEPENDENT REGIONS PASS',flush=True)
bpy.ops.mesh.primitive_cube_add(location=(8,0,0));raw3=ctx.active_object;raw3.data.materials.clear()
c=raw3.data.color_attributes.new(name='SourceColor',type='FLOAT_COLOR',domain='CORNER')
for d in c.data:d.color=(.5,.1,.2,1)
assert w.color_source(raw3)=='VERTEX'
rgb,_=m.extract_face_linear_colors(raw3,'VERTEX');assert np.allclose(rgb,[.5,.1,.2],atol=1e-4),rgb
assert bpy.ops.u1cs.prepare_for_paint()=={'FINISHED'}
print('VERTEX COLORS PASS',flush=True)
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath('tmp/test230.blend'))
bpy.ops.wm.open_mainfile(filepath=os.path.abspath('tmp/test230.blend'))
ctx=bpy.context;assert w.source_of(ctx.active_object).hide_get()
print('SAVE REOPEN PASS',flush=True)

p=ctx.scene.u1cs_props
from u1_color_audit import operators as op
def sync(self,ctx,title,stage,job):
 job["result"]=self._run_background(job);self._finish_main_thread(ctx,job);return {'FINISHED'}
op._U1CS_AsyncJobBase._start_async=sync
bpy.ops.mesh.primitive_cube_add(location=(12,0,0));source=ctx.active_object;source.data.materials.clear()
p.active_tab='SEG';p.seg_color_source='NONE';p.seg_method='SHAPE';p.seg_shape_kind='CREASES';p.seg_count=3;p.edit_active_toolhead='4'
assert bpy.ops.u1cs.seg_preview_build()=={'FINISHED'}
assert m.is_preview_active()
assert bpy.ops.u1cs.seg_confirm()=={'FINISHED'}
assert source.hide_get() and w.source_of(ctx.active_object)==source
assert np.all(m.read_mesh_toolheads(ctx.active_object)==4)
print('SHAPE SEGMENTATION ON SELECTED RAW OBJECT PASS',flush=True)
bpy.ops.mesh.primitive_cube_add(location=(16,0,0));source=ctx.active_object;source.data.materials.clear()
mat=bpy.data.materials.new('UV-source');mat.use_nodes=True;source.data.materials.append(mat)
nodes=mat.node_tree.nodes;im=bpy.data.images.new('UV test',8,8,alpha=False);im.pixels[:]=[.8,.1,.1,1]*64
tex=nodes.new('ShaderNodeTexImage');tex.image=im
mat.node_tree.links.new(tex.outputs['Color'],nodes.get('Principled BSDF').inputs['Base Color'])
p.active_tab='SEG';p.seg_color_source='AUTO';p.seg_method='UV';p.uv_primary=True
assert w.color_source(source)=='TEXTURE'
assert bpy.ops.u1cs.seg_preview_build()=={'FINISHED'}
assert bpy.ops.u1cs.seg_confirm()=={'FINISHED'}
assert source.hide_get() and w.source_of(ctx.active_object)==source
print('EXACT UV SELECTED RAW OBJECT PASS',flush=True)
u.unregister()

