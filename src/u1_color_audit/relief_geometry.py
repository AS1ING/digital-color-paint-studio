# SPDX-License-Identifier: GPL-3.0-or-later
"""Local supported-relief selection, independent of color and global Z.
Fit an anchored tangent plane/quadratic to visible base samples along a lasso.
Classify original polygon vertices and connect low sidewall faces only across
edges above the fitted base. No geometry modification or third-party runtime.
"""
import numpy as np
from . import mesh_engine as m, lasso_paint as l
from .smart_fill_geometry import FillGraph

MODES=(('AUTO','Автоматическая поверхность','Автоматический выбор плоскости или кривой по опорам'),
       ('PLANE','Плоскость','Локальная плоскость по образцу и контуру'),
       ('CURVED','Изогнутая поверхность','Квадратичная поверхность по нескольким опорам'))
_NAMES={'PLANE':'Плоскость','CURVED':'Изогнутая поверхность','SEED':'Плоскость по образцу (мало опор)'}

def _basis(n):
    n=np.asarray(n,np.float64);n/=max(np.linalg.norm(n),1e-20)
    q=np.eye(3)[np.argmin(np.abs(n))]
    u=np.cross(q,n);u/=np.linalg.norm(u)
    return np.stack((u,np.cross(n,u),n),axis=1)

def _design(xy,degree):
    x,y=xy.T
    z=[np.ones(len(x)),x,y]
    if degree==2:z += [x*x,x*y,y*y]
    return np.column_stack(z)

def _fit_robust(xy,z,n_anchor,degree,tol):
    """Deterministic small RANSAC and inlier refinement. User anchors cannot be
    discarded; elevated perimeter outliers are not themselves a base sample."""
    a=_design(xy,degree)
    k=a.shape[1];n=len(z);amin=max(k+2,9 if degree==2 else 4)
    if n<amin:return None
    eps=max(tol*1.35,.025)
    rng=np.random.default_rng(235)
    anchors=np.arange(n_anchor,dtype=np.int32)
    other=np.arange(n_anchor,n,dtype=np.int32)
    best=None
    def trial(ix):
        try:
            if len(ix)<k or np.linalg.matrix_rank(a[ix])<k:return None
            b=np.linalg.lstsq(a[ix],z[ix],rcond=1e-8)[0]
            if not np.isfinite(b).all():return None
            err=np.abs(a@b-z)
            if np.any(err[:n_anchor]>2*eps):return None
            mask=err<=eps
            if int(mask.sum())<max(k+1,int(np.ceil(.55*n))):return None
            # A polynomial from a cluster on one side must not extrapolate wildly.
            if degree==2:
                span=np.ptp(xy[mask],axis=0);full=np.maximum(np.ptp(xy,axis=0),1e-8)
                if np.any(span<.48*full):return None
                if np.linalg.cond(a[mask])>2e3:return None
            score=(int(mask.sum()),-float(np.median(err[mask])),-float(np.linalg.norm(b[1:])))
            return score,b,mask
        except np.linalg.LinAlgError:return None
    whole=trial(np.arange(n))
    if whole is not None:best=whole
    need=max(0,k-n_anchor)
    # Include every explicit anchor in every hypothesis.
    if len(other)>=need:
        for _ in range(120 if degree==2 else 64):
            ix=np.r_[anchors,rng.choice(other,size=need,replace=False)] if need else anchors
            t=trial(ix)
            if t is not None and (best is None or t[0]>best[0]):best=t
    if best is None:return None
    _,b,mask=best
    # Weighted fit keeps the user sample(s) stable; no forced global-Z plane.
    for _ in range(3):
        err=np.abs(a@b-z)
        weights=np.where(err<=eps,1.,0.)
        weights[:n_anchor]=4.
        if np.count_nonzero(weights)<k:break
        w=np.sqrt(weights)
        b=np.linalg.lstsq(a*w[:,None],z*w,rcond=1e-8)[0]
    err=np.abs(a@b-z)
    mask=err<=eps
    if np.any(err[:n_anchor]>2*eps) or int(mask.sum())<max(k+1,int(np.ceil(.55*n))):return None
    return b,mask,float(np.median(err)),float(np.median(err[mask]))

class BaseSurface:
    def __init__(self,origin,normal,anchors,samples,mode,tol):
        self.origin=np.asarray(origin,np.float64);self.basis=_basis(normal)
        explicit=(np.asarray(anchors,np.float64)-self.origin)@self.basis
        extra=(np.asarray(samples,np.float64).reshape(-1,3)-self.origin)@self.basis
        p=np.vstack((explicit,extra));na=len(explicit)
        self.scale=max(.2,float(np.max(np.linalg.norm(p[:,:2],axis=1))))
        xy=p[:,:2]/self.scale;z=p[:,2]
        plane=_fit_robust(xy,z,na,1,tol)
        curved=_fit_robust(xy,z,na,2,tol) if mode!='PLANE' else None
        self.method='SEED';self.coeff=np.zeros(3);self.support=na;self.total=len(p);self.error=0.
        use_curved=curved is not None and (mode=='CURVED' or plane is None or
            (curved[2]+max(.005,.15*tol)<plane[2]*.75 and curved[1].sum()>=plane[1].sum()*.8))
        if mode=='CURVED' and curved is None:
            raise ValueError("Недостаточно опор для кривой. Обведите с запасом или добавьте Shift+клик по основанию")
        if use_curved:
            self.method='CURVED';fit=curved
        elif plane is not None:
            self.method='PLANE';fit=plane
        else:
            fit=None
            if len(p)>=8 or (na>1 and np.any(np.abs(z[:na])>tol*2)):
                raise ValueError("Опоры не образуют надёжную поверхность")
        if fit is not None:
            self.coeff=fit[0];self.support=int(fit[1].sum());self.error=fit[3]
    def local(self,xyz):
        return (np.asarray(xyz,np.float64)-self.origin)@self.basis
    def height(self,xy):
        shape=xy.shape[:-1]
        a=_design(np.asarray(xy).reshape(-1,2)/self.scale,2 if len(self.coeff)==6 else 1)
        return (a@self.coeff).reshape(shape)
    def residual(self,xyz):
        q=self.local(xyz);return q[...,2]-self.height(q[...,:2])
    def normal(self,xyz):
        q=self.local(xyz);x,y=(q[:,:2]/self.scale).T
        a=self.coeff
        dx=np.full(len(q),a[1]);dy=np.full(len(q),a[2])
        if len(a)==6:dx+=2*a[3]*x+a[4]*y;dy+=a[4]*x+2*a[5]*y
        norm=np.column_stack((-dx/self.scale,-dy/self.scale,np.ones(len(q))))
        norm/=np.linalg.norm(norm,axis=1)[:,None]
        return norm@self.basis.T

class ReliefGraph(FillGraph):
    def __init__(self,obj,scene):
        super().__init__(obj,scene,store_edges=True)
        self.transform=np.asarray(obj.matrix_world,np.float64)[:3,:3]*(1000.*scene.unit_settings.scale_length)
        self.origin=self.centers.mean(axis=0,dtype=np.float64)
        self.edge_vertices=l._get(obj.data.edges,'vertices',np.int32,2)
        self.loop_vertex=None
        if self.geo[2] is not None:
            self.loop_vertex=l._get(obj.data.loops,'vertex_index')
            self.loop_start=l._get(obj.data.polygons,'loop_start')
            self.loop_total=l._get(obj.data.polygons,'loop_total')
    def xyz(self,vertex_ids):
        return (self.geo[0][vertex_ids].astype(np.float64)-self.origin)@self.transform.T
    def surface(self,anchors,samples,mode,tol):
        anchors=np.unique(np.asarray(anchors,np.int32),return_index=True)
        anchors=anchors[0][np.argsort(anchors[1])]
        if not len(anchors) or not np.all(self.valid[anchors]):raise ValueError("Укажите основание")
        seed=int(anchors[0])
        around=self.nearby(seed,max(.15,min(.55,5*tol)))
        dot=self.norm[around]@self.norm[seed]
        good=around[(dot>.7)&self.valid[around]]
        ref=self.norm[good].mean(0) if len(good) else self.norm[seed].copy()
        ref=ref/max(float(np.linalg.norm(ref)),1e-20)
        samples=np.setdiff1d(np.unique(np.asarray(samples,np.int32)),anchors)
        samples=samples[self.valid[samples]&(self.norm[samples]@ref>.42)]
        # Bound fit cost for long outlines/many explicit anchors.
        if len(samples)>128:samples=samples[np.linspace(0,len(samples)-1,128,dtype=int)]
        return BaseSurface(self.mm[seed],ref,self.mm[anchors],self.mm[samples],mode,tol)
    def _bounds(self,ids,base):
        lo=np.empty(len(ids),np.float64);hi=lo.copy()
        for start in range(0,len(ids),65536):
            sub=ids[start:start+65536]
            if self.loop_vertex is None:
                residual=base.residual(self.xyz(self.geo[1][sub]))
                lo[start:start+len(sub)]=residual.min(1);hi[start:start+len(sub)]=residual.max(1)
            else:
                counts=self.loop_total[sub]
                offsets=np.cumsum(counts)-counts
                ii=np.repeat(self.loop_start[sub]-offsets,counts)+np.arange(int(counts.sum()))
                val=base.residual(self.xyz(self.loop_vertex[ii]))
                lo[start:start+len(sub)]=np.minimum.reduceat(val,offsets)
                hi[start:start+len(sub)]=np.maximum.reduceat(val,offsets)
        return lo,hi
    def select_relief(self,ids,base,tol,max_height,snap=True,walls=True,anchors=()):
        """Only polygon centers in the outline enter classification, but all
        their vertices determine height. The narrow contact skirt can extend
        to base along genuine steep, connected walls, never across base edges."""
        ids=np.unique(np.asarray(ids,np.int32))
        if not len(ids):return ids
        low,high=self._bounds(ids,base)
        center=base.residual(self.mm[ids])
        cos=np.einsum('ij,ij->i',self.norm[ids],base.normal(self.mm[ids]))
        # Numerical slack is relative to physical user tolerance.
        band=max(.003,tol*1.25)
        allowed=self.valid[ids]&(low>=-band)&(high<=max_height+band)&(~np.isin(ids,anchors))
        # Face centers seed protrusions; vertical faces with a low center
        # can still be added by edge-connected snapping.
        core=allowed&(center>tol)&(high>tol)
        if not walls:core &= cos>=.65
        if not (snap and walls) or not core.any():return ids[core]
        skirt=allowed&(cos<.72)&(high>max(.001,tol*.04))&(center>=-band)
        keep=core|skirt
        aa,bb,edge=self._edges(ids)
        ok=keep[aa]&keep[bb]
        aa,bb,edge=aa[ok],bb[ok],edge[ok]
        if len(edge):
            bridge=np.empty(len(edge),bool)
            # Reject an edge that lies at the contact plane, even if noisy
            # neighboring faces would otherwise increase the connected patch.
            for start in range(0,len(edge),65536):
                sub=edge[start:start+65536]
                height=base.residual(self.xyz(self.edge_vertices[self.edge_index[sub]])).max(1)
                bridge[start:start+len(sub)]=height>max(.001,tol*.04)
            aa,bb=aa[bridge],bb[bridge]
        comp=m._face_components(np.zeros(len(ids),np.uint8),aa,bb,len(ids))
        return ids[keep&np.isin(comp,comp[core])]
