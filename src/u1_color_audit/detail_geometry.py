# SPDX-License-Identifier: GPL-3.0-or-later
"""Seeded, contour-constrained geometric selection on original polygon IDs.

No common base plane, topology edits or AI dependency. Concave creases are
barriers; convex corners are traversable. Competition uses physical distances
and optional weak material cues. All graph work is restricted to the lasso.
"""
import heapq
import numpy as np
from .smart_fill_geometry import FillGraph
from . import mesh_engine as m

EMPTY = np.empty(0, np.int32)

def _local(ids, faces):
    f=np.asarray(faces,np.int32)
    ix=np.searchsorted(ids,f)
    ok=ix<len(ids);ok[ok]=ids[ix[ok]]==f[ok]
    return np.unique(ix[ok]).astype(np.int32)

class DetailScope:
    def __init__(self, graph, ids, visible, facing, gap, walls):
        ids=np.asarray(ids,np.int32)
        # Camera-facing first surface plus nearby, connected hidden sidewalls.
        # Rear-facing faces and the distant rear of the badge are not x-rayed.
        keep=graph.valid[ids] & (visible | (walls & (facing>=-.42) & (gap<=1.0)))
        self.ids=ids[keep]
        self.visible=visible[keep]
        self.facing=facing[keep]
        self.walls=bool(walls)
        aa,bb,edge=graph._edges(self.ids)
        delta=graph.mm[self.ids[bb]]-graph.mm[self.ids[aa]]
        dist=np.maximum(np.linalg.norm(delta,axis=1),.0001)
        na,nb=graph.norm[self.ids[aa]],graph.norm[self.ids[bb]]
        concave=np.einsum('ij,ij->i',na-nb,delta)>1e-8
        angle=np.arccos(np.clip(graph.cos[edge],-1,1))
        # Cap sensitivity to extremely tiny or degenerate triangles.
        self.barrier=np.where(concave,angle/np.maximum(dist,.035),0.).astype(np.float32)
        self.angle=np.where(concave,angle,0.).astype(np.float32)
        self.distance=dist.astype(np.float32)
        self.a,self.b=aa,bb
        # A boundary is a true topological adjacency crossing the lasso,
        # not a visibility edge. Don't treat hidden wall transitions as seeds.
        scope=np.zeros(graph.n,bool);scope[ids]=True
        border=scope[graph.a]^scope[graph.b]
        boundary=np.r_[graph.a[border&scope[graph.a]],graph.b[border&scope[graph.b]]]
        self.border=_local(self.ids,boundary)
        self.border=self.border[self.visible[self.border]]
        # Erosion also has a boundary where the admissible visible/wall
        # surface ends. Keep it separate from automatic background seeds.
        allowed=np.zeros(graph.n,bool);allowed[self.ids]=True
        outside=allowed[graph.a]^allowed[graph.b]
        x,y=graph.a[outside],graph.b[outside]
        inside_ids=np.where(allowed[x],x,y)
        self.outer_index=np.searchsorted(self.ids,inside_ids).astype(np.int32)
        self.outer_distance=.5*np.maximum(np.linalg.norm(graph.mm[x]-graph.mm[y],axis=1),.0001)
        self.heads=graph.heads[self.ids] if graph.heads is not None else None
        self.n=len(self.ids)

    def boundary_offset(self, selected, negative=()):
        """Cache an edge-connected signed field for wheel adjustment."""
        return BoundaryOffset(self,selected,negative)

    def select(self, positive, negative, sensitivity=75., auto_background=True, color=False, fill=75.):
        if not self.n:return EMPTY
        pos=_local(self.ids,positive);neg=_local(self.ids,negative)
        if not len(pos):return EMPTY
        if auto_background:neg=np.union1d(neg,self.border).astype(np.int32)
        # Explicit positive seeds override an accidental automatic border seed;
        # explicit negative seeds always win on the same polygon.
        neg=np.setdiff1d(neg,np.setdiff1d(pos,_local(self.ids,negative)))
        pos=np.setdiff1d(pos,neg)
        if not len(pos):return EMPTY
        k=float(np.clip(sensitivity,0,100))/100.
        a,b=self.a,self.b
        # Link across smooth and convex transitions, but stop at concave
        # grooves like the seam between a feather and the background.
        threshold=4.0-3.5*k
        good=(self.barrier<threshold)&(self.angle<np.deg2rad(40-30*k))
        if color and self.heads is not None:
            good &= (self.heads[a]==self.heads[b]) | (self.barrier<.25)
        comp=m._face_components(np.zeros(self.n,np.uint8),a[good],b[good],self.n)
        pc=np.unique(comp[pos]);nc=np.unique(comp[neg])
        fore=np.isin(comp,pc);back=np.isin(comp,nc)
        # An unambiguous component is filled as a whole; this gets long thin
        # details and sidewalls even far from the clicked point.
        fixed_pos=fore&~back;fixed_neg=back&~fore
        fixed_pos[pos]=True;fixed_neg[neg]=True
        fixed_pos[neg]=False;fixed_neg[pos]=False
        if not len(neg):
            # With automatic background disabled still respect concave
            # barriers and do not silently paint the entire lasso projection.
            return self.ids[fore]
        if (fixed_pos|fixed_neg).all():return self.ids[fixed_pos]
        # Remaining mixed/neutral components: multi-source geodesic watershed.
        # Distances in mm, not face count. Concavity has a higher cost than
        # convex rims. Color is only a small optional cost, never a hard gate.
        w=self.distance*(1.+(1.+24*k)*np.minimum(self.barrier,12.)**1.5)
        w += (.03+.26*k)*np.minimum(self.angle,1.6)**1.5
        if color and self.heads is not None:
            w += .025*(self.heads[a]!=self.heads[b])
        idx=np.r_[a,b];to=np.r_[b,a];weights=np.r_[w,w]
        order=np.argsort(idx,kind='stable')
        to=to[order];weights=weights[order]
        offsets=np.r_[0,np.cumsum(np.bincount(idx,minlength=self.n))]
        # Only enqueue assigned faces bordering undecided faces, not a million
        # already-solved faces. Hard seeds cannot be crossed by the other label.
        labels=np.zeros(self.n,np.int8);labels[fixed_pos]=1;labels[fixed_neg]=-1
        boundary= (labels[a]!=0)&(labels[b]==0) | (labels[b]!=0)&(labels[a]==0)
        start=np.unique(np.r_[a[boundary],b[boundary]])
        start=start[labels[start]!=0]
        distances=np.full(self.n,np.inf);distances[labels!=0]=0
        # Favor background on exact cost ties; prefer predictable conservative paint.
        bias=.90-.80*float(np.clip(fill,0.,100.))/100.
        pq=[(0.,int(labels[i]),int(i)) for i in start];heapq.heapify(pq)
        # list access is substantially faster inside heap search than NumPy scalars.
        dest=to.tolist();cost=weights.tolist();off=offsets.tolist()
        while pq:
            d,lab,i=heapq.heappop(pq)
            if d!=distances[i] or labels[i]!=lab:continue
            for j in range(off[i],off[i+1]):
                b0=dest[j]
                if distances[b0]==0:continue
                nd=d+cost[j]*(bias if lab==1 else 1.)
                if nd<distances[b0]:
                    distances[b0]=nd;labels[b0]=lab
                    heapq.heappush(pq,(nd,lab,b0))
        # Ensure each resulting island directly connects to a positive seed.
        # No jump across a separate shell or across a negative region.
        keep=labels==1
        if keep.any():
            link=keep[a]&keep[b]
            c=m._face_components(np.zeros(self.n,np.uint8),a[link],b[link],self.n)
            keep &= np.isin(c,c[pos])
        return self.ids[keep]


class BoundaryOffset:
    """Approximate signed geodesic offset on original face centers in mm.

    Keep the zero mask unchanged. Lazy Dijkstra visits only the requested
    band; reversing the wheel reuses the same distances, not a series of
    irreversible dilations. Scope, visibility, explicit background points
    and disconnected shells are hard limits.
    """
    def __init__(self,scope,selected,negative=()):
        self.ids=scope.ids
        n=scope.n
        self.base=np.zeros(n,bool)
        self.base[_local(self.ids,selected)]=True
        self.blocked=np.zeros(n,bool)
        self.blocked[_local(self.ids,negative)]=True
        self.base[self.blocked]=False
        a,b=scope.a,scope.b
        length=scope.distance.astype(np.float64,copy=False)
        # One shared graph, but propagation never crosses the starting
        # boundary or an explicit negative face. Distances on each side
        # originate independently at the halfway point of a crossing.
        crossing=self.base[a]!=self.base[b]
        x,y=a[crossing],b[crossing]
        starts=np.r_[x,y]
        costs=np.r_[length[crossing],length[crossing]]*.5
        self.dist=np.full(n,np.inf)
        np.minimum.at(self.dist,starts,costs)
        outer=scope.outer_index[self.base[scope.outer_index]]
        od=scope.outer_distance[self.base[scope.outer_index]]
        np.minimum.at(self.dist,outer,od)
        self.dist[self.blocked]=np.inf
        same=(~crossing)&(~self.blocked[a])&(~self.blocked[b])
        aa,bb=a[same],b[same]
        src=np.r_[aa,bb];dst=np.r_[bb,aa]
        order=np.argsort(src,kind='stable')
        self.dst=dst[order].tolist()
        self.cost=np.r_[length[same],length[same]][order].tolist()
        self.ptr=np.r_[0,np.cumsum(np.bincount(src,minlength=n),dtype=np.int64)].tolist()
        # Separate fronts allow a positive offset to avoid calculating the
        # entire interior of a large selected detail, and vice versa.
        known=np.flatnonzero(np.isfinite(self.dist))
        self.queues=[]
        for inside in (False,True):
            q=[(float(self.dist[i]),int(i)) for i in known[self.base[known]==inside]]
            heapq.heapify(q);self.queues.append(q)
        self.radius=[-1.,-1.]

    def _extend(self,side,radius):
        if radius<=self.radius[side]:return
        pq=self.queues[side];dist=self.dist
        ptr,dst,cost=self.ptr,self.dst,self.cost
        while pq and pq[0][0]<=radius:
            d,u=heapq.heappop(pq)
            if d!=dist[u]:continue
            for j in range(ptr[u],ptr[u+1]):
                v=dst[j];nd=d+cost[j]
                if nd<dist[v]:
                    dist[v]=nd;heapq.heappush(pq,(nd,v))
        self.radius[side]=radius

    def selection(self,offset):
        offset=float(offset)
        if abs(offset)<1e-10:return self.ids[self.base]
        r=abs(offset)+1e-8*max(1.,abs(offset))
        if offset>0:
            self._extend(0,r)
            keep=self.base | ((self.dist<=r)&(~self.blocked))
        else:
            self._extend(1,r)
            keep=self.base & (self.dist>r)
        return self.ids[keep]

class DetailGraph(FillGraph):
    def __init__(self,obj,scene):
        super().__init__(obj,scene)
        self.heads=m.read_mesh_toolheads(obj)
        self.transform=np.asarray(obj.matrix_world,np.float64)[:3,:3]*(1000.*scene.unit_settings.scale_length)

    def scope(self,ids,visible,facing,gap,walls=True):
        return DetailScope(self,ids,visible,facing,gap,walls)
