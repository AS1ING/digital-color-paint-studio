# SPDX-License-Identifier: GPL-3.0-or-later
"""Geometric flood fill on the original mesh, in physical millimetres.

The per-session index uses compact sorted arrays, not Python objects per face.
No mesh edits, texture downloads, remeshing or dependencies on SciPy/SAM.
"""
import numpy as np
from . import mesh_engine as m, lasso_paint as l


def _dot(x, y):
    return np.einsum('ij,ij->i', x, y)


class FillGraph:
    def __init__(self, obj, scene, color=False, store_edges=False):
        me = obj.data
        self.n = len(me.polygons)
        me.calc_loop_triangles()
        self.geo = l._tri_geometry(me)
        self.centers = l._centers(me, self.geo)
        transform = np.asarray(obj.matrix_world, np.float64)[:3, :3] * (1000. * scene.unit_settings.scale_length)
        if not np.isfinite(transform).all() or abs(np.linalg.det(transform)) < 1e-16:
            raise ValueError("Проверьте масштаб объекта")
        origin = self.centers.mean(axis=0, dtype=np.float64)
        self.mm = ((self.centers.astype(np.float64) - origin) @ transform.T).astype(np.float32)
        self.norm = (l._get(me.polygons, 'normal', np.float32, 3) @ np.linalg.inv(transform)).astype(np.float32)
        lengths = np.linalg.norm(self.norm, axis=1)
        self.valid = lengths > 1e-9
        self.norm /= np.maximum(lengths, 1e-20)[:, None]
        # True manifold neighbours only: never jump across separate shells.
        a, b, edge, _, _ = m._uv_links(me, False)
        left, right = np.minimum(a,b), np.maximum(a,b)
        perm = np.argsort(left, kind='stable')
        self.a, self.b = left[perm], right[perm]
        if store_edges:self.edge_index=edge[perm].astype(np.int32,copy=False)
        self.offset = np.r_[0, np.cumsum(np.bincount(self.a, minlength=self.n), dtype=np.int64)]
        self.cos = np.empty(len(self.a), np.float32)
        for i in range(0, len(self.a), 200000):
            sl = slice(i,i+200000)
            self.cos[sl] = _dot(self.norm[self.a[sl]],self.norm[self.b[sl]])
        # Sweep index for local radius. Use axis with largest span.
        self.axis = int(np.argmax(np.ptp(self.mm,axis=0)))
        self.order = np.argsort(self.mm[:,self.axis], kind='stable').astype(np.int32)
        self.sweep = self.mm[self.order,self.axis]
        self.lab = None
        self.color_source = ''
        self._global = None
        if color:
            self._scene=scene
            self._read_color(obj)
            self._scene=None

    def _read_color(self,obj):
        from . import model_workflow
        root = model_workflow.root_source(obj)
        src = None
        # Original must really match face order. A refined or cut mesh may
        # have a different topology even when a polygon count happens to match.
        if root is not None and root.type == 'MESH':
            a,b = root.data,obj.data
            if (len(a.polygons)==len(b.polygons) and len(a.vertices)==len(b.vertices)
                    and len(a.loops)==len(b.loops)):
                if np.array_equal(l._get(a.loops,'vertex_index'),l._get(b.loops,'vertex_index')) and np.allclose(l._get(a.vertices,'co',np.float32,3),self.geo[0],rtol=0,atol=1e-6):
                    src=root
        if src is None and (model_workflow.color_source(obj) in ('TEXTURE','VERTEX')):
            src=obj
        if src is None:
            self.color_source='HEADS'
            colors=np.asarray([self._scene.u1cs_props.get_slot(i)['color'][:3] for i in range(1,5)],np.float32)
            self.lab=m.linear_rgb_to_lab_np(colors)[np.clip(m.read_mesh_toolheads(obj)-1,0,3)]
        else:
            rgb,kind=m.extract_face_linear_colors(src)
            self.lab=m.linear_rgb_to_lab_np(rgb)
            self.color_source=kind

    def nearby(self,seed,radius):
        pos=self.mm[seed]
        lo,hi=np.searchsorted(self.sweep,[pos[self.axis]-radius,pos[self.axis]+radius],side='left')
        ids=self.order[lo:hi]
        delta=self.mm[ids]-pos
        return np.sort(ids[_dot(delta,delta)<=radius*radius])

    def _edges(self,ids):
        """Edges within the candidate subset; local indices, not global faces."""
        start=self.offset[ids]; count=self.offset[ids+1]-start
        total=int(count.sum())
        if not total:return (np.empty(0,np.int32),)*3
        ai=np.repeat(np.arange(len(ids),dtype=np.int32),count)
        begin=np.cumsum(count)-count
        edges=np.repeat(start-begin,count)+np.arange(total,dtype=np.int64)
        target=self.b[edges]
        bi=np.searchsorted(ids,target)
        ok=bi<len(ids)
        ok[ok]=ids[bi[ok]]==target[ok]
        return ai[ok],bi[ok].astype(np.int32),edges[ok]

    def _flat_filter(self,ids,seed,tol,angle,auto=False):
        # Reject steep walls AND drift over a chain of small bevels.
        # Estimate a stable local reference normal from the immediate floor.
        around=self.nearby(seed,max(.12,min(.5,tol*4)))
        align=np.einsum('ij,j->i',self.norm[around],self.norm[seed])
        near=around[(align>.92)&self.valid[around]]
        ref=self.norm[near].mean(0) if len(near) else self.norm[seed]
        ref=ref/max(float(np.linalg.norm(ref)),1e-20)
        normal_cos=np.einsum('ij,j->i',self.norm[ids],ref)
        heights=np.einsum('ij,j->i',self.mm[ids]-self.mm[seed],ref)
        if auto and len(near)>3:
            h=np.einsum('ij,j->i',self.mm[near]-self.mm[seed],ref)
            # Mild noise allowance, never unbounded growth across a raised letter.
            tol=max(tol,min(2*tol,3*float(np.median(np.abs(h)))))
        return (np.abs(heights)<=tol)&(normal_cos>=np.cos(np.deg2rad(angle)))

    def select(self,seed,mode,angle,tol,radius,ids=None,all_floor=False,color_tol=12.,auto_color=False):
        if not 0<=seed<self.n or not self.valid[seed]:return np.empty(0,np.int32)
        if ids is None:
            ids=self.nearby(seed,radius) if radius is not None else np.arange(self.n,dtype=np.int32)
        else:
            ids=np.unique(np.asarray(ids,dtype=np.int32))
        if not len(ids):return ids
        at=int(np.searchsorted(ids,seed))
        if at==len(ids) or ids[at]!=seed:return np.empty(0,np.int32)
        keep=self.valid[ids].copy()
        if mode in ('RELIEF','AUTO') or all_floor:
            keep &= self._flat_filter(ids,seed,tol,angle,mode=='AUTO')
        if not all_floor and (mode=='COLOR' or (mode=='AUTO' and auto_color)):
            if self.lab is None:raise ValueError("Нет данных исходного цвета")
            diff=self.lab[ids]-self.lab[seed]
            keep &= _dot(diff,diff)<=color_tol**2
        if not keep[at]:return np.empty(0,np.int32)
        if all_floor:
            # Several disconnected recesses may belong to the same floor.
            return ids[keep]
        # Local flood fill restricted by physical edge angles and seed filters.
        aa,bb,edge=self._edges(ids)
        link=keep[aa]&keep[bb]
        if mode!='COLOR':link &= self.cos[edge]>=np.cos(np.deg2rad(angle))
        aa,bb=aa[link],bb[link]
        comp=m._face_components(np.zeros(len(ids),np.uint8),aa,bb,len(ids))
        return ids[keep&(comp==comp[at])]

    def pick(self,seed,mode,angle,tol,radius,**kwargs):
        # Global angular mode has seed-independent components: cache once
        # per angle; hover over other areas is then just a label lookup.
        if radius is None and mode=='ANGLE':
            if self._global is None or self._global[0]!=angle:
                good=(self.cos>=np.cos(np.deg2rad(angle)))&self.valid[self.a]&self.valid[self.b]
                lab=m._face_components(np.zeros(self.n,np.uint8),self.a[good],self.b[good],self.n).astype(np.int32)
                order=np.argsort(lab,kind='stable').astype(np.int32)
                self._global=(angle,lab,order,lab[order])
            _,lab,order,sorted_labels=self._global
            if not self.valid[seed]:return np.empty(0,np.int32)
            lo,hi=np.searchsorted(sorted_labels,lab[seed],side='left'),np.searchsorted(sorted_labels,lab[seed],side='right')
            return order[lo:hi]
        return self.select(seed,mode,angle,tol,radius,**kwargs)
