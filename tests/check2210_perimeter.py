import os,sys
sys.path.insert(0,os.path.abspath(os.environ.get("DCPS_SRC","src")))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import volume_paint as vp, solid_paint as sp, export_3mf_u1 as ex
u.register();ctx=bpy.context;p=ctx.scene.u1cs_props
ctx.scene.unit_settings.scale_length=.001
assert bpy.ops.u1cs.paint_object()=={'FINISHED'}
obj=ctx.active_object;p.volume_target_object=obj
bpy.ops.mesh.primitive_cube_add(size=1,location=(.75,0,0))
mk=ctx.active_object;p.edit_active_toolhead='3';assert bpy.ops.u1cs.mark_volume_mask()=={'FINISHED'}
assert bpy.ops.u1cs.volume_target()=={'FINISHED'}
p.volume_paint_mode='PERIMETER';p.volume_perimeter_mm=.32
assert bpy.ops.u1cs.volume_paint()=={'FINISHED'}
obj=ctx.active_object
def check():
    e=ex.extract_evaluated_triangles_mm([obj],ctx)
    assert all(ex._closed_edge_pairs(k['tris']) for k in e)
    assert abs(sum(sp.signed_volume(k['verts'],k['tris']) for k in e)-8)<1e-4
    return e
assert len(check())==2
mk.hide_set(False);mk.location=(.1,.71,.13);mk.scale=(.77,.67,.79);mk['u1cs_mask_head']=2;ctx.view_layer.update()
assert bpy.ops.u1cs.volume_paint()=={'FINISHED'}
obj=ctx.active_object
assert {k['solid_head'] for k in check()}=={1,2,3}
print('PERIMETER, single object and repeated perimeter on complete external envelope PASS')
u.unregister()
