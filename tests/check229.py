import sys,os,time
sys.path.insert(0,os.path.abspath(os.environ.get("DCPS_SRC","src")))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import color_cleanup as c,mesh_engine as m,lasso_paint as l,smart_ui as ui
u.register();ctx=bpy.context;p=ctx.scene.u1cs_props
# Abstract graph: each node has its own segment ID; 0 and 5 have same head,
# but are separated by a large region 4. 1 + 2 are one multicolour hole.
labels=np.arange(8,dtype=np.int32);tools=np.array([1,2,3,2,4,1,3,2],np.int32)
area=np.array([10,.025,.025,.02,20,10,.03,.03]);pins=np.array([0,0,0,1,0,0,0,0],bool)
a=np.array([0,1,2,0,0,4,5,4,5]);b=np.array([1,2,0,3,4,5,6,7,7]);w=np.array([.1,.1,.1,.2,2.,2.,.3,.9,.1])
g=c.PlanGraph(labels,tools,area,pins,np.zeros(8,bool),a,b,w)
q=g.plan('SELECTED',.1,True,False,face=0);assert np.flatnonzero(q['changed']).tolist()==[1,2],q;assert q['regions']==1 and q['blocked']==1
assert np.flatnonzero(g.plan('SELECTED',.1,False,False,face=0)['changed']).tolist()==[1,2,3]
assert np.flatnonzero(g.plan('SELECTED',.1,True,False,face=5)['changed']).tolist()==[6]
assert np.flatnonzero(g.plan('ALL',.1,True,False)['changed']).tolist()==[6]
assert np.flatnonzero(g.plan('EDGE',.1,True,False)['changed']).tolist()==[7]
assert not g.plan('SELECTED',.04,True,False,face=0)['faces']
# Actual Blender mesh, with separate same-colour region and unpaired boundary.
bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
ctx.scene.unit_settings.system='METRIC';ctx.scene.unit_settings.scale_length=.001
nx,ny=16,10
verts=[(x*.1,y*.1,0.) for y in range(ny+1) for x in range(nx+1)]
faces=[(y*(nx+1)+x,y*(nx+1)+x+1,(y+1)*(nx+1)+x+1,(y+1)*(nx+1)+x) for y in range(ny) for x in range(nx)]
mesh=bpy.data.meshes.new('Grid');mesh.from_pydata(verts,[],faces);mesh.update();obj=bpy.data.objects.new('Grid',mesh);ctx.collection.objects.link(obj);obj.select_set(True);ctx.view_layer.objects.active=obj
p.t1_enabled=p.t2_enabled=p.t3_enabled=p.t4_enabled=True
f=lambda x,y:y*nx+x
tools=np.array([1 if x<6 or x>=12 else 4 for y in range(ny) for x in range(nx)],np.int32)
# adjacent different-colour holes, pinned hole, edge notch, other gold area tiny
mut=[f(2,2),f(3,2),f(3,6),f(1,0),f(14,4),f(7,4)]
tools[mut]=[2,3,2,3,2,2]
a,b,ea,eb,_=m._uv_links(mesh,False);lab=c.components(tools,a,b);flags=np.zeros(len(mesh.edges),bool);di=lab[a]!=lab[b];flags[ea[di]]=flags[eb[di]]=True
fixed=np.zeros(len(tools),np.int32);fixed[f(3,6)]=2
for name,v in [(m.SEG_ID_ATTR,lab),('u1_tool_id',tools),('u1_fixed_tool',fixed)]:mesh.attributes.new(name,'INT','FACE').data.foreach_set('value',v)
mesh['u1_region_count']=int(lab.max()+1);l._set_seams(mesh,flags);m.ensure_u1_materials_on_object(obj,p);mesh.polygons.foreach_set('material_index',tools-1);mesh.update()
verts_before=l._get(mesh.vertices,'co',np.float32,3).copy();oldtools=m.read_mesh_toolheads(obj).copy();oldpins=l._get(mesh.attributes['u1_fixed_tool'].data,'value').copy()
g,connection=c.build(ctx,obj);q=g.plan('SELECTED',.1,True,False,face=f(1,4));assert q['faces']==2, np.flatnonzero(q['changed']);assert q['blocked']==1;assert set(np.flatnonzero(q['changed']))=={f(2,2),f(3,2)}
assert np.array_equal(oldtools,m.read_mesh_toolheads(obj)) # preview never writes
assert c.commit(ctx,obj,g,connection,q)==2
newtools=m.read_mesh_toolheads(obj);assert np.array_equal(newtools[~q['changed']],oldtools[~q['changed']]);assert np.all(newtools[q['changed']]==1)
assert np.array_equal(verts_before,l._get(mesh.vertices,'co',np.float32,3));assert len(mesh.polygons)==nx*ny
newlabels,_=m.read_mesh_segments(obj);assert newlabels[f(2,2)]==newlabels[f(1,4)]==newlabels[f(3,2)] and newlabels[f(14,4)]!=newlabels[f(1,4)]
assert np.array_equal(oldpins[~q['changed']],l._get(mesh.attributes['u1_fixed_tool'].data,'value')[~q['changed']])
# Solid-style pinning: protect on yields no edits, off permits only islands.
mesh.attributes['u1_fixed_tool'].data.foreach_set('value',newtools);g,cn=c.build(ctx,obj);q=g.plan('SELECTED',.1,True,False,face=f(1,4));assert q['faces']==0 and q['blocked']==1
assert np.flatnonzero(g.plan('SELECTED',.1,False,False,face=f(1,4))['changed']).tolist()==[f(3,6)]
p.active_tab='EDIT';p.edit_tool_tab='CLEANUP';p.head_presets_open=False
class Region:width=1440;height=900
for mode in ('SELECTED','ALL','EDGE'):
 p.cleanup_mode=mode;ui._STATE['scroll']=0;widgets,card=ui._build_layout(ctx,Region());assert len([i for i in widgets if i['kind']=='edit_tab'])==7
 assert any(i.get('act') and i['act'][0]=='op' and i['act'][1][0]=='u1cs.cleanup_colors' for i in widgets)
print('PASS: selected multicolor holes, separate same-colour segment, all, edge, area, pinned, open-boundary, no geometry change, merge, UI')
# Large graph benchmark: 1.46M triangles approximated by a 2D face grid.
nx,ny=1460,1000;n=nx*ny
ids=np.arange(n,dtype=np.int32).reshape(ny,nx);a=np.r_[ids[:,:-1].ravel(),ids[:-1].ravel()];b=np.r_[ids[:,1:].ravel(),ids[1:].ravel()]
tools=np.ones(n,np.int32);islands=ids[1:-1:20,1:-1:20].ravel();tools[islands]=2;labels=np.zeros(n,np.int32);labels[islands]=np.arange(1,len(islands)+1,dtype=np.int32)
area=np.full(n,.002,np.float64);zero=np.zeros(n,bool);length=np.full(len(a),.04,np.float32);start=time.perf_counter();g=c.PlanGraph(labels,tools,area,zero,zero,a,b,length);setup=time.perf_counter()-start
start=time.perf_counter();q=g.plan('SELECTED',.1,True,False,face=0);t=time.perf_counter()-start;assert q['faces']==len(islands),q['faces'];print(f'BENCH {n:,} faces {len(islands)} islands setup {setup:.3f}s preview {t:.3f}s',flush=True)
u.unregister()
