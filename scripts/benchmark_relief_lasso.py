"""Optional ~4-million-triangle synthetic benchmark, not an interactive latency test."""
import sys,os,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import bpy,numpy as np
from u1_color_audit.relief_geometry import ReliefGraph, BaseSurface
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
t=time.perf_counter();g=ReliefGraph(obj,bpy.context.scene);build=time.perf_counter()-t
seed=2*(n//2*n+n//2)
roi=g.nearby(seed,5.)
base=BaseSurface(g.mm[seed],g.norm[seed],g.mm[[seed]],np.empty((0,3)),'PLANE',.05)
t=time.perf_counter();sel=g.select_relief(roi,base,.05,5.,True,True,[seed]);query=time.perf_counter()-t
assert len(sel)==0
print(f'BENCHMARK {F:,} triangles · 60 mm flat sheet · 5 mm local radius · {len(roi):,} candidates · index {build:.3f}s · relief vertex classification {query:.3f}s (no BVH/preview/commit)')
