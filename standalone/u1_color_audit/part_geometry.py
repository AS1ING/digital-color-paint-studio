# SPDX-License-Identifier: GPL-3.0-or-later
"""Shape and AI part filters. All labels index original polygons, including n-gons."""
import numpy as np
from . import mesh_engine as m, lasso_paint as l, region_edit


def components(n, a, b, keep):
    """-1 means outside the candidate set. Different shells stay independent."""
    out=np.full(n,-1,np.int32)
    if not keep.any():return out
    idx=np.cumsum(keep,dtype=np.int32)-1
    valid=keep[a]&keep[b]
    lab=m._face_components(np.zeros(int(idx[-1]+1),np.uint8),idx[a[valid]],idx[b[valid]],int(idx[-1]+1))
    out[keep]=region_edit.dense(lab)[0]
    return out


class PartMesh:
    def __init__(self,obj,scene):
        me=obj.data
        self.n=len(me.polygons)
        me.calc_loop_triangles()
        self.geo=l._tri_geometry(me)
        x,self.tri,self.owner=self.geo
        scale=1000.*scene.unit_settings.scale_length
        t=np.asarray(obj.matrix_world,np.float64)[:3,:3]*scale
        if not np.isfinite(t).all() or abs(np.linalg.det(t))<1.e-16:
            raise ValueError("Проверьте масштаб объекта")
        self.xyz=(x.astype(np.float64)-x.mean(0,dtype=np.float64))@t.T
        self.norm=l._get(me.polygons,"normal",np.float32,3).astype(np.float64)@np.linalg.inv(t)
        self.norm/=np.maximum(1.e-20,np.linalg.norm(self.norm,axis=1))[:,None]
        self.center=(l._get(me.polygons,"center",np.float32,3).astype(np.float64)-x.mean(0,dtype=np.float64))@t.T
        self.a,self.b,self.ea,self.eb,_=region_edit.links(me)
        self.edge=l._get(me.edges,"vertices",np.int32,2)
        areas=np.empty(len(self.tri),np.float64)
        for j in range(0,len(self.tri),100000):
            r=self.xyz[self.tri[j:j+100000]]
            areas[j:j+len(r)]=np.linalg.norm(np.cross(r[:,1]-r[:,0],r[:,2]-r[:,0]),axis=1)*.5
        self.area=areas if self.owner is None else np.bincount(self.owner,weights=areas,minlength=self.n)
        self.valid=self.area>1.e-14
        if not self.valid.any():raise ValueError("Нет граней с площадью")
    def islands(self):
        return components(self.n,self.a,self.b,self.valid)
    def shapes(self,angle):
        # A convex corner, e.g. the upper rim of a letter or a cube, is
        # deliberately traversable. Only concave edges serve as barriers.
        a,b=self.a,self.b
        dot=np.einsum('ij,ij->i',self.norm[a],self.norm[b])
        idx=np.flatnonzero(dot<np.cos(np.deg2rad(angle)))
        keep=np.ones(len(a),bool)
        ai,bi=a[idx],b[idx]
        fold=np.einsum('ij,ij->i',self.norm[ai]-self.norm[bi],self.center[bi]-self.center[ai])
        keep[idx[fold>0]]=False
        return components(self.n,a[keep],b[keep],self.valid)
    def relief(self,base,tol):
        if not self.valid[base]:raise ValueError("Выберите плоскую часть основания")
        # A wall can have two endpoints on the base. Classify from the
        # extreme vertices rather than the face centre or its normal.
        h=(self.xyz-self.center[base])@self.norm[base]
        upper=h[self.tri].max(1);lower=h[self.tri].min(1)
        if self.owner is not None:
            hi=np.full(self.n,-np.inf);lo=np.full(self.n,np.inf)
            np.maximum.at(hi,self.owner,upper);np.minimum.at(lo,self.owner,lower)
            upper,lower=hi,lo
        keep=(upper>tol)&(lower>=-tol)&self.valid
        keep[base]=False
        # A shared edge belonging entirely to the base plane cannot join
        # two different characters.
        bridge=h[self.edge[self.ea]].max(1)>tol
        return components(self.n,self.a[bridge],self.b[bridge],keep)
    def from_scores(self,score,seen,threshold):
        if score.shape!=(self.n,) or seen.shape!=(self.n,) or not np.isfinite(score).all() or not np.isfinite(seen).all():
            raise ValueError("Повреждён ответ локальной модели")
        if np.any((score<0)|(score>1.00001)|(seen<0)):
            raise ValueError("Неверные веса маски")
        a,b=self.a,self.b
        cos=np.einsum('ij,ij->i',self.norm[a],self.norm[b])
        # Fill sampling holes only over actual edges. Limit influence
        # across creases and never jump to a nearby but separate shell.
        w=np.clip((cos+.05)/1.05,.02,1.)**2
        n=self.n
        def links(v):
            return np.bincount(a,weights=w*v[b],minlength=n)+np.bincount(b,weights=w*v[a],minlength=n)
        observed=seen>0
        known=observed.copy()
        p=score.astype(np.float64).copy()
        for _ in range(5):
            support=links(known)
            add=(~known)&(support>.15)&self.valid
            if not add.any():break
            p[add]=links(p*known)[add]/support[add]
            known|=add
        boundary=known & (np.abs(p-threshold)<.23)
        if boundary.any():
            neigh=links(p*known)/np.maximum(links(known),1.e-12)
            p[boundary]=.6*p[boundary]+.4*neigh[boundary]
        keep=known & (p>=threshold)&self.valid
        # Propagate to unseen faces of a discrete shell only with strong
        # geometric evidence. Preserve explicit negative observations.
        if keep.any():
            island=self.islands()
            idx=island+1
            total=np.bincount(idx,weights=self.area)
            ok=np.bincount(idx,weights=self.area*keep)
            fill=(ok>=.80*total)&(total>0.)
            keep|=fill[idx]&self.valid&(~observed)
        return components(n,a,b,keep)
    def dominant(self,obj,groups):
        """One current tool per group, weighted by mm², never triangle count."""
        colors=m.read_mesh_toolheads(obj)
        mask=groups>=0
        if not mask.any():return np.empty(0,np.int32)
        keys=groups[mask].astype(np.int64)*4+colors[mask]-1
        counts=np.bincount(keys,weights=self.area[mask],minlength=4*(int(groups.max())+1))
        return counts.reshape(-1,4).argmax(1).astype(np.int32)+1

    def assign(self,ctx,obj,groups,chosen,head):
        """One color per selected connected part, including former multicolor fragments.
        Preserve all other colors and deliberate boundaries. Neighboring
        parts of the same color can still be selected individually later.
        """
        active=np.isin(groups,list(chosen)) & (groups>=0)
        if not active.any():raise ValueError("Нет выбранных деталей")
        values=self.dominant(obj,groups)[groups[active]] if head is None else head
        if not set(np.unique(values)).issubset({s['idx'] for s in ctx.scene.u1cs_props.get_active_slots(False)}):
            raise ValueError("Выберите включённую голову модели")
        me=obj.data
        old,count=m.read_mesh_segments(obj)
        tools=m.read_mesh_toolheads(obj).copy()
        tools[active]=values
        desired=old.copy()
        desired[active]=int(old.max())+1+groups[active]
        new,n,flags=region_edit.changed_partition(me,old,desired,tools,active,l._seams(me))
        # Explicit seam refresh at original group borders, including seams
        # within a differently colored area being unified now.
        touch=active[self.a]|active[self.b]
        seam=new[self.a[touch]]!=new[self.b[touch]]
        flags[self.ea[touch]]=seam;flags[self.eb[touch]]=seam
        return l.commit_region_plan(ctx,obj,new,n,flags,tools,active)
