"""Optional ~4-million-triangle synthetic benchmark, not an interactive latency test."""
import sys,os,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import bpy,numpy as np
from u1_color_audit.smart_fill_geometry import FillGraph
n=1415
N=(n+1)**2;F=2*n*n
mesh=bpy.data.meshes.new("Dense flat test")
mesh.vertices.add(N);mesh.loops.add(3*F);mesh.polygons.add(F)
index=np.arange(N,dtype=np.int32)
xyz=np.zeros((N,3),np.float32);xyz[:,0]=index%(n+1)*(60/n);xyz[:,1]=index//(n+1)*(60/n)
mesh.vertices.foreach_set('co',xyz.ravel())
c=np.arange(n*n,dtype=np.int32);a=c//n*(n+1)+c%n;b=a+1;d=a+n+1;e=d+1
tri=np.empty((F,3),np.int32)
tri[0::2]=np.column_stack([a,b,e]);tri[1::2]=np.column_stack([a,e,d])
mesh.loops.foreach_set('vertex_index',tri.ravel())
mesh.polygons.foreach_set('loop_start',np.arange(F,dtype=np.int32)*3)
mesh.polygons.foreach_set('loop_total',np.full(F,3,np.int32))
del xyz,index,c,a,b,d,e,tri
mesh.update(calc_edges=True)
obj=bpy.data.objects.new('Dense flat test',mesh);bpy.context.collection.objects.link(obj)
bpy.context.scene.unit_settings.scale_length=.001
t=time.perf_counter();g=FillGraph(obj,bpy.context.scene);build=time.perf_counter()-t
seed=2*(n//2*n+n//2)
t=time.perf_counter();sel=g.pick(seed,'RELIEF',30,.05,5.);query=time.perf_counter()-t
assert seed in sel and len(sel)<F
print(f'BENCHMARK {F:,} triangles · 60 mm flat sheet · 5 mm local radius · {len(sel):,} selected · index {build:.3f}s · geometry query {query:.3f}s (no BVH/preview/commit)')
