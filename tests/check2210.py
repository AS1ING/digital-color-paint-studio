import os,sys,zipfile,xml.etree.ElementTree as ET
sys.path.insert(0,os.path.abspath(os.environ.get("DCPS_SRC","src")))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import volume_paint as vp, solid_paint as sp, mesh_engine as m, export_3mf_u1 as ex, operators as op, quick_paint as qp, smart_ui as ui
u.register()
ctx=bpy.context;p=ctx.scene.u1cs_props
ctx.scene.unit_settings.scale_length=.001
p.edit_active_toolhead='1'
assert bpy.ops.u1cs.paint_object()=={'FINISHED'}
obj=ctx.active_object;p.volume_target_object=obj
bpy.ops.mesh.primitive_cube_add(size=1,location=(.75,0,0))
mk=ctx.active_object
p.edit_active_toolhead='3';assert bpy.ops.u1cs.mark_volume_mask()=={'FINISHED'}
assert bpy.ops.u1cs.volume_target()=={'FINISHED'}
assert not p.volume_separate_meshes
p.volume_paint_mode='VOLUME'
d=vp.plan(ctx,obj,mk);assert len(d['bodies'])==2
assert bpy.ops.u1cs.volume_paint()=={'FINISHED'}
joined=ctx.active_object
assert joined!=obj and obj.hide_get()
assert ex.collect_target_meshes(ctx)==[joined]
assert sp.body_arrays(joined.data) is not None
assert len(ctx.selected_objects)==1
def entries(obj):
    e=ex.extract_evaluated_triangles_mm([obj],ctx)
    for k in e:assert ex._closed_edge_pairs(k['tris'])
    return e
def totals(e):
    r={}
    for k in e:r[k['solid_head']]=r.get(k['solid_head'],0)+sp.signed_volume(k['verts'],k['tris'])
    return r
e=entries(joined);v=totals(e);assert abs(v[1]-7.25)<1e-5 and abs(v[3]-.75)<1e-5,v
print('DEFAULT single selected mesh, 2 closed bodies, exact volume',v,flush=True)
# Save and reopen, re-extract from attributes.
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath('tmp/test2210.blend'))
bpy.ops.wm.open_mainfile(filepath=os.path.abspath('tmp/test2210.blend'))
ctx=bpy.context;p=ctx.scene.u1cs_props;joined=ctx.active_object;mk=p.volume_mask_object
assert not p.volume_separate_meshes and len(entries(joined))==2
# Change mask so it crosses the two bodies, paint another head.
mk.hide_set(False);mk.location=(.55,.37,.11);mk.scale=(.73,.63,.66);mk['u1cs_mask_head']=2;ctx.view_layer.update()
d=vp.plan(ctx,joined,mk);assert len(d['bodies'])>=3
assert bpy.ops.u1cs.volume_paint()=={'FINISHED'}
joined=ctx.active_object;e=entries(joined);v=totals(e)
assert set(v)=={1,2,3} and abs(sum(v.values())-8)<1e-4,v
assert len(ex.collect_target_meshes(ctx))==1
print('REOPEN + repeated paint crossing existing material interface',v,flush=True)
# Exact surface paint must keep physical labels.
mk.hide_set(False);mk.location=(.9,-.35,.17);mk.scale=(.7,.6,.7);mk['u1cs_mask_head']=4;ctx.view_layer.update()
p.volume_paint_mode='SURFACE'
assert bpy.ops.u1cs.volume_paint()=={'FINISHED'}
joined=ctx.active_object;e=entries(joined)
assert set(totals(e))=={1,2,3} and 4 in set(np.concatenate([k['tri_tools'] for k in e])),totals(e)
print('EXACT surface edits preserve material bodies',flush=True)
# Export actual Orca254 archive; verify assembly and real extruders.
p.export_slicer='ORCA254';p.nozzle_diameter='0.2'
out=os.path.abspath('tmp/test2210.3mf')
if os.path.exists(out):os.unlink(out)
ex.write_snapmaker_u1_3mf(e,op._collect_slots_info(p),out,printer_cfg=op._collect_printer_cfg(p),save_spool_txt=False)
with zipfile.ZipFile(out) as z:
    assert z.testzip() is None
    config=ET.fromstring(z.read('Metadata/model_settings.config'))
    heads={int(x.get('value')) for x in config.iter('metadata') if x.get('key')=='extruder' and x.get('value')}
    assert {1,2,3}.issubset(heads),heads
print('ORCA 2.5.4 3MF archive, extruder metadata',heads,flush=True)
# Switch to separate output and back again on old-style assembly.
mk.hide_set(False);mk.location=(-.7,.19,.15);mk.scale=(.72,.61,.8);mk['u1cs_mask_head']=4;ctx.view_layer.update()
p.volume_paint_mode='VOLUME';p.volume_separate_meshes=True
assert bpy.ops.u1cs.volume_paint()=={'FINISHED'}
parts=ex.collect_target_meshes(ctx)
assert len(parts)>1 and all(o.get(sp.HEAD) for o in parts)
assert abs(sum(totals(ex.extract_evaluated_triangles_mm(parts,ctx)).values())-8)<1e-4
print('SWITCH enabled: separate meshes',len(parts),flush=True)
mk.hide_set(False);mk.location=(-.61,.14,-.38);mk.scale=(.43,.41,.42);mk['u1cs_mask_head']=2;ctx.view_layer.update()
p.volume_separate_meshes=False
assert bpy.ops.u1cs.volume_paint()=={'FINISHED'}
joined=ctx.active_object;assert ex.collect_target_meshes(ctx)==[joined]
assert abs(sum(totals(entries(joined)).values())-8)<1e-4
print('LEGACY assembly reunited',flush=True)
# GUI switch not omitted.
p.active_tab='EDIT';p.edit_tool_tab='VOLUME'
class R:width=1440;height=900
w,_=ui._build_layout(ctx,R())
assert any(x.get('text')=='Раздельные меши' for x in w)
# Whole object recolor updates physical base heads as well.
qp.paint_entire(ctx,joined,1)
assert {x['solid_head'] for x in entries(joined)}=={1}
print('UI + full fill PASS',flush=True)
u.unregister()
