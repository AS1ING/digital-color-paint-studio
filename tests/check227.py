import os,sys,math
sys.path.insert(0,os.path.abspath(os.environ.get("DCPS_SRC","src")))
import bpy,numpy as np
from mathutils import Matrix
import u1_color_audit as u
from u1_color_audit import volume_paint as vp, volume_live as vl, mesh_engine as m, export_3mf_u1 as ex
u.register()
ctx=bpy.context;p=ctx.scene.u1cs_props
p.edit_active_toolhead='1'
assert bpy.ops.u1cs.paint_object()=={'FINISHED'}
obj=ctx.active_object;obj.name="Goal"
p.active_tab='EDIT'
vl.remember(ctx,obj)
# assign cutter to T3 and capture a consistent target.
bpy.ops.mesh.primitive_cube_add(size=1,location=(.75,0,0))
mk=ctx.active_object;mk.name="Cutter"
p.edit_active_toolhead='3'
assert bpy.ops.u1cs.mark_volume_mask()=={'FINISHED'}
assert p.volume_target_object==obj and vp.active_mask(ctx)==mk and m.is_service_obj(mk)
assert mk.hide_render and mk.display_type=='WIRE'
assert np.allclose(mk.color[:3],p.get_slot(3)['color'])
p.t3_color=(.8,.05,.1)
assert np.allclose(mk.color[:3],p.get_slot(3)['color'])
assert vl.target(ctx)==obj
g=vl._snap_target(obj);x,t,sh,outline=vl._snap_mask(ctx,mk)
assert len(outline)==24, len(outline)
def surface_area(a):
 a=a.reshape(-1,3,3).astype(float)
 return np.linalg.norm(np.cross(a[:,1]-a[:,0],a[:,2]-a[:,0]),axis=1).sum()/2
def calc():
 mx=vl._points(x,obj.matrix_world.inverted()@mk.matrix_world)
 return vl.preview_geometry(g,mx,t)
pos,edges,approx,n=calc()
# Cube face x=1 with cutter y,z +-0.5 -> 1 square unit.
assert not approx and abs(surface_area(pos)-1)<1e-5,(surface_area(pos),approx,n)
assert len(edges)>0
assert np.allclose(pos[:,0],1)
mk.location=(.75,.65,0);ctx.view_layer.update()
pos,edges,approx,n=calc()
assert abs(surface_area(pos)-1.60)<1e-5,surface_area(pos)
mk.location=(4,0,0);ctx.view_layer.update()
assert not len(calc()[0])
mk.location=(0,0,0);ctx.view_layer.update()
# Cutter fully internal: no surface highlight, but transparent shell remains.
assert not len(calc()[0])
mk.location=(.75,0,0);ctx.view_layer.update()
assert np.all(m.read_mesh_toolheads(obj)==1)
# Target button, exact planning and subsequent application not changed.
assert bpy.ops.u1cs.volume_target()=={'FINISHED'}
assert ctx.active_object==obj and vp.can_preview(ctx)
p.volume_paint_mode='SURFACE'
plan=vp.plan(ctx,obj,mk)
assert plan['parts'] and plan['target']==3
assert np.all(m.read_mesh_toolheads(obj)==1)
p.volume_paint_mode='VOLUME'
ctx.scene.unit_settings.scale_length=.001
plan=vp.plan(ctx,obj,mk)
assert abs(plan['volume_mm3']-.75)<1e-4,plan['volume_mm3']
assert np.all(m.read_mesh_toolheads(obj)==1)
# Preview geometry/selection never leaked into export targets.
assert ex.collect_target_meshes(ctx)==[obj]
assert bpy.ops.u1cs.select_volume_mask()=={'FINISHED'}
assert ctx.active_object==mk
p.volume_paint_mode='SURFACE'
assert vp.can_preview(ctx)
assert bpy.ops.u1cs.volume_paint()=={'FINISHED'}
assert mk.hide_get()
new=ctx.active_object
assert new is not mk and np.any(m.read_mesh_toolheads(new)==3)
assert p.volume_target_object==new
assert bpy.ops.u1cs.select_volume_mask()=={'FINISHED'}
assert not mk.hide_get() and ctx.active_object==mk
assert bpy.ops.u1cs.unmark_volume_mask()=={'FINISHED'}
assert not m.is_service_obj(mk) and mk.display_type=='TEXTURED' and not mk.hide_render
assert np.allclose(mk.color,(1,1,1,1))
print('LIVE CLIPPING, EXACT SURFACE/VOLUME, PALETTE SYNC, TARGET AND RESTORE PASS',flush=True)
u.unregister()
