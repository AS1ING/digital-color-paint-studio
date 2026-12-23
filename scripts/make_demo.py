"""Generate an original demo medallion and render the actual DCPS material mapping.
Run: blender -b --factory-startup --python scripts/make_demo.py
This is a demo scene, not a production-ready print profile.
"""
import os,sys,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import bpy
from mathutils import Vector
import u1_color_audit as u
from u1_color_audit import quick_paint as q,mesh_engine as m
u.register()
ctx=bpy.context;p=ctx.scene.u1cs_props
bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
ctx.scene.unit_settings.system='METRIC';ctx.scene.unit_settings.scale_length=.001
# A single closed disk with raised concentric bands and a stylized relief rosette.
N=128
radii=[.55,9.3,18.3,20,23.5,26,28,30]
verts=[(0,0,3.8)];faces=[];slots=[]
for k,r in enumerate(radii):
    for i in range(N):
        a=2*math.pi*i/N
        z=[3.8,4.2,3.5,2.4,2.4,3.1,3.1,1.9][k]
        if k in [1,2]:z += (.65 if k==1 else .27)*math.cos(4*a)
        verts.append((r*math.cos(a),r*math.sin(a),z))
def idx(k,i):return 1+k*N+i%N
for i in range(N):
    faces.append((0,idx(0,i),idx(0,i+1)));slots.append(1)
for k in range(len(radii)-1):
    for i in range(N):
        # Alternating center quarters and consistent outer bands.
        faces.append((idx(k,i),idx(k+1,i),idx(k+1,i+1),idx(k,i+1)))
        if k in [0,1]:slot=(1 if (i//16)%2==0 else (3 if k==1 else 2))
        elif k in [2,3]:slot=0
        elif k in [4,5]:slot=1
        else:slot=0
        slots.append(slot)
start=len(verts)
for i in range(N):
    a=2*math.pi*i/N;verts.append((30*math.cos(a),30*math.sin(a),0))
bottom=len(verts);verts.append((0,0,0))
for i in range(N):
    j=(i+1)%N
    faces.append((idx(7,i),start+i,start+j,idx(7,j)));slots.append(0)
    faces.append((bottom,start+j,start+i));slots.append(0)
mesh=bpy.data.meshes.new("DCPS_Original_60mm");mesh.from_pydata(verts,[],faces);mesh.update()
obj=bpy.data.objects.new("Source | 60 mm",mesh);ctx.collection.objects.link(obj)
for i in range(4):
    a=bpy.data.materials.new(f"Source material {i+1}");a.diffuse_color=(.42,.42,.42,1);a.use_nodes=True
    a.node_tree.nodes.get('Principled BSDF').inputs['Base Color'].default_value=(.42,.42,.42,1)
    a.node_tree.nodes.get('Principled BSDF').inputs['Roughness'].default_value=.4
    mesh.materials.append(a)
for face,s in zip(mesh.polygons,slots):face.material_index=s
obj.select_set(True);ctx.view_layer.objects.active=obj
colors=[(.024,.043,.066),(.86,.43,.075),(.78,.045,.03),(.9,.86,.75)]
for i,c in enumerate(colors,1):p.set_slot(i,color=c,name=['Navy','Gold','Coral','Ivory'][i-1])
work=q.new_paint_copy(ctx,obj,1,mode='MAP',mapping={i:i+1 for i in range(4)})
assert set(m.read_mesh_toolheads(work))=={1,2,3,4}
# Render a before (source material slots) and after (real DCPS assign) comparison.
work.location.x=34;obj.hide_set(False);obj.hide_render=False;obj.location.x=-34
# Use actual add-on materials and color; make specular subdued.
for mat in work.data.materials:
    if mat and mat.use_nodes:
        bs=next((x for x in mat.node_tree.nodes if x.type=='BSDF_PRINCIPLED'),None)
        if bs:bs.inputs['Roughness'].default_value=.38
bpy.ops.mesh.primitive_plane_add(size=400,location=(0,0,-.3))
floor=ctx.active_object;floor.name="Render backdrop"
mat=bpy.data.materials.new('Backdrop');mat.use_nodes=True
mat.node_tree.nodes.get('Principled BSDF').inputs['Base Color'].default_value=(.10,.125,.16,1)
mat.node_tree.nodes.get('Principled BSDF').inputs['Roughness'].default_value=.7
floor.data.materials.append(mat)
def target(obj,point):obj.rotation_euler=(Vector(point)-obj.location).to_track_quat('-Z','Y').to_euler()
bpy.ops.object.camera_add(location=(0,-107,175));camera=ctx.active_object;target(camera,(0,0,0));camera.data.type='ORTHO';camera.data.ortho_scale=144;ctx.scene.camera=camera
for pos,power,size in [((-50,-36,90),100000,75),((75,35,100),75000,55),((0,85,80),82000,50)]:
    bpy.ops.object.light_add(type='AREA',location=pos);o=ctx.active_object;o.data.energy=power;o.data.shape='DISK';o.data.size=size;target(o,(0,0,0))
scene=ctx.scene;scene.render.engine='CYCLES';scene.cycles.samples=24;scene.cycles.use_denoising=False
scene.world.color=(.15,.15,.15)
scene.render.resolution_x=1440;scene.render.resolution_y=810;scene.render.resolution_percentage=100
scene.render.image_settings.file_format='PNG';scene.render.filepath=str(Path(__file__).resolve().parents[1]/'docs'/'demo.png')
# Only mark the painted object active for a subsequent genuine viewport capture.
for o in bpy.context.selected_objects:o.select_set(False)
work.select_set(True);ctx.view_layer.objects.active=work;p.active_tab='EDIT';p.edit_tool_tab='SEGMENTS'
bpy.ops.render.render(write_still=True)
print('DEMO: verified four head attributes on original synthetic model',flush=True)
u.unregister()
