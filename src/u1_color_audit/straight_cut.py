# SPDX-License-Identifier: GPL-3.0-or-later
"""Cut a projected lasso in the original triangle planes, then conform both sides of each edge."""
from collections import defaultdict
import numpy as np
from mathutils.geometry import delaunay_2d_cdt

_I = np.eye(3, dtype=np.float64)
_EPS = 2.e-7


def _cross(a, b):
    return a[..., 0]*b[..., 1]-a[..., 1]*b[..., 0]


def _crossings(geo, view, loop):
    """Clip finite stroke segments against triangle footprints in screen coordinates.
    Only triangles near the path are sent to the constrained triangulator.
    """
    xyz, tri, _ = geo
    path = np.asarray(loop, np.float64)
    low, high = path.reshape(-1,2).min(0), path.reshape(-1,2).max(0)
    if getattr(view, 'extend', False):
        small,large = low,high
    else:
        small,large = np.maximum(0.,low), np.minimum(view.size, high)
    if (small >= large).any():
        return {}
    cache = getattr(view,"cache", None)
    if cache is not None and "projected" in cache:
        pixels, w = cache["projected"]
    else:
        clip = xyz.astype(np.float64) @ view.clip[:, :3].T + view.clip[:, 3]
        w = clip[:, 3].copy()
        pixels = (clip[:, :2]/np.maximum(w[:, None], 1.e-14)+1)*(.5*view.size)
        if cache is not None:
            cache["projected"] = (pixels,w)
    # Reject off-screen triangles in chunks, without allocating a dense paths x faces array.
    chunks = []
    allowed = getattr(view,"allowed",None)
    if cache is not None and "box" not in cache:
        bounds = np.empty((4,len(tri)),np.float32)
        for off in range(0,len(tri),131072):
            t = tri[off:off+131072]
            keep = (w[t]>1.e-12).all(1)
            for k in (0,1):
                c = pixels[:,k][t]
                bounds[k,off:off+len(t)] = np.where(keep, np.minimum(np.minimum(c[:,0],c[:,1]),c[:,2]),np.inf)
                bounds[k+2,off:off+len(t)] = np.maximum(np.maximum(c[:,0],c[:,1]),c[:,2])
        cache["box"] = bounds
    if cache is not None:
        x0,y0,x1,y1=cache["box"]
        hit = (x0<=large[0]+.01)&(y0<=large[1]+.01)&(x1>=small[0]-.01)&(y1>=small[1]-.01)
        if allowed is not None:
            hit &= allowed
        if not hit.any():
            return {}
        chunks.append(np.flatnonzero(hit))
    for off in range(0, len(tri) if cache is None else 0, 131072):
        t = tri[off:off+131072]
        keep = (w[t] > 1e-12).all(axis=1)
        for k in (0,1):
            c = pixels[:, k][t]
            keep &= ((c[:,0]>=small[k]) | (c[:,1]>=small[k]) | (c[:,2]>=small[k]))
            keep &= ((c[:,0]<=large[k]) | (c[:,1]<=large[k]) | (c[:,2]<=large[k]))
        if allowed is not None:
            keep &= allowed[off:off+len(t)]
        if keep.any():
            chunks.append(np.flatnonzero(keep)+off)
    if not chunks:
        return {}
    ids = np.concatenate(chunks)
    xy = pixels[tri[ids]]
    lo = xy.min(1)
    hi = xy.max(1)
    result = defaultdict(list)
    lines = path if path.ndim == 3 else zip(np.roll(path,1,axis=0),path)
    check_stroke = getattr(view,"open_knife",False)
    for line_id,(start,end) in enumerate(lines):
        l, h = np.minimum(start,end), np.maximum(start,end)
        if np.array_equal(start,end) or (l>large).any() or (h<small).any():
            continue
        ii = np.flatnonzero((lo[:,0]<=h[0]) & (lo[:,1]<=h[1]) & (hi[:,0]>=l[0]) & (hi[:,1]>=l[1]))
        if not len(ii):
            continue
        a, b, c = xy[ii].transpose(1,0,2)
        ab, ac = b-a, c-a
        det = _cross(ab, ac)
        good = np.abs(det)>1.e-12
        det[~good]=1.
        def bary(q):
            u,v = _cross(q-a,ac)/det, _cross(ab,q-a)/det
            return np.column_stack((1.-u-v,u,v))
        s, e = bary(start), bary(end)
        d = e-s
        roots = -s/np.where(d==0.,1.,d)
        t0 = np.maximum(0.,np.max(np.where(d>0.,roots,-np.inf),1))
        t1 = np.minimum(1.,np.min(np.where(d<0.,roots, np.inf),1))
        good &= (t1-t0>1.e-12) & ~np.any((d==0.) & (s < -1e-10),axis=1)
        if not good.any():
            continue
        # For an open knife, skip both extensions and the off-screen closing edges
        # when checking whether the stroke actually passed through the selection.
        if check_stroke and 2 <= line_id <= len(path)-4:
            view.stroke_touched = True
        f = ids[ii[good]]
        uv = s[good,None,:]+np.column_stack((t0[good],t1[good]))[:,:,None]*d[good,None,:]
        # Correct the screen barycentrics for perspective before cutting the 3D plane.
        uv = np.maximum(uv, 0.)/w[tri[f]][:,None,:]
        uv /= uv.sum(2,keepdims=True)
        for face, segment in zip(f.tolist(),uv):
            result[face].append(segment)
    return result


def _triangulate(segments, prior=None):
    """One parent triangle, including interior loops, nonconvex corners and older strokes."""
    weights = [q.copy() for q in _I]
    edges = set()
    def vertex(q):
        q = q.copy()
        q[q < _EPS] = 0.
        q /= q.sum()
        for i, p in enumerate(weights):
            if max(abs(p[1]-q[1]),abs(p[2]-q[2]))<=_EPS:
                return i
        weights.append(q)
        return len(weights)-1
    def constrain(a,b):
        x,y = vertex(a),vertex(b)
        if x!=y:
            edges.add((min(x,y),max(x,y)))
    if prior is not None:
        for t in prior[0]:
            for i in range(3):
                constrain(t[i-1],t[i])
    for a,b in segments:
        constrain(a,b)
    # All edge vertices are explicit in the boundary, including the oblique side.
    boundary=[]
    for i in range(3):
        boundary.append(i)
        pts=[(q[(i+1)%3],j) for j,q in enumerate(weights) if j>=3 and q[(i+2)%3]==0.]
        boundary.extend(j for _,j in sorted(pts))
    raw = [(float(q[1]),float(q[2])) for q in weights]
    for i,b in enumerate(boundary):
        a=boundary[i-1]
        edges.discard((min(a,b),max(a,b)))
    verts, _, faces, origin, _, _ = delaunay_2d_cdt(raw, sorted(edges), [boundary], 1, 1.e-8, True)
    pts = np.array([weights[src[0]] if src else (1.-p.x-p.y,p.x,p.y)
                    for p,src in zip(verts,origin)],np.float64)
    if not faces or any(len(f)!=3 for f in faces):
        raise ValueError("Не удалось замкнуть разрез. Сместите контур на долю пикселя.")
    pieces = pts[np.asarray(faces,np.int32)]
    uv = pieces[:,:,1:]
    area = _cross(uv[:,1]-uv[:,0],uv[:,2]-uv[:,0])
    use = np.abs(area)>1.e-14
    pieces,area = pieces[use],area[use]
    pieces[area<0]=pieces[area<0,::-1]
    if abs(np.abs(area).sum()-1.)>2.e-7 or (pieces < -_EPS).any():
        raise ValueError("Контур слишком близко к вершине. Уточните обводку.")
    return pieces


def _inside_old(uv,prior):
    inside=np.zeros(len(uv),bool)
    for triangle in prior[0][prior[1]]:
        q=triangle[:,1:]
        edge=np.roll(q,-1,axis=0)-q
        inside |= (_cross(edge,uv[:,None,:]-q)>=-1.e-13).all(1)
    return inside


def region(geo, view, loop, old_full, old_parts, mode, ids):
    """Calculate a non-destructive preview. The exact same pieces are used at commit."""
    from .lasso_paint import _inside
    xyz,tri,owner=geo
    full = np.zeros(len(tri),bool) if mode=='replace' else old_full.copy()
    full[ids] = mode!='sub'
    parts = {} if mode=='replace' else old_parts.copy()
    if parts:
        covered=np.zeros(len(tri),bool)
        covered[ids]=True
        parts={k:v for k,v in parts.items() if not covered[k]}
    crossings=_crossings(geo,view,loop)
    if not crossings:
        return full,parts
    rows=[]
    for i,segments in crossings.items():
        prev=old_parts.get(i) if mode!='replace' else None
        pieces=_triangulate(segments,prev)
        rows.append((i,pieces,prev))
    keys=np.array([i for i,_,_ in rows],np.int32)
    count=np.array([len(t) for _,t,_ in rows],np.int32)
    fi=np.repeat(keys,count)
    bary=np.concatenate([t for _,t,_ in rows]).mean(axis=1)
    samples=np.einsum('ij,ijk->ik',bary,xyz[tri[fi]])
    clip=samples@view.clip[:,:3].T+view.clip[:,3]
    screen=(clip[:,:2]/clip[:,3:4]+1)*(.5*view.size)
    ok=(clip[:,3]>0)&(np.abs(clip[:,2])<=clip[:,3])
    if not getattr(view,'extend',False):
        ok &= np.all((screen>=0)&(screen<=view.size),1)
    hit=np.zeros(len(fi),bool)
    ix=_inside(screen[:,0],screen[:,1],np.asarray(loop,np.float64))
    ix=ix[ok[ix]]
    if len(ix):
        expected=fi[ix] if owner is None else owner[fi[ix]]
        hit[ix]=view.sample_visible(samples[ix],expected)
    start=0
    for i,t,prev in rows:
        stop=start+len(t)
        mask=hit[start:stop]
        if mode!='replace':
            prior=bool(old_full[i]) if prev is None else _inside_old(bary[start:stop,1:],prev)
            mask=(prior & ~mask) if mode=='sub' else (prior | mask)
        full[i]=bool(mask.all())
        parts.pop(i,None)
        if not full[i] and mask.any():
            parts[i]=(t,mask.copy())
        start=stop
    return full,parts


def preview(geo, tools, full, parts, target, source):
    xyz,tri,owner=geo
    colors=tools if owner is None else tools[owner]
    allow=colors!=target
    if source:
        allow &= colors==source
    ids=np.flatnonzero(full & allow).astype(np.int32)
    active={k:v for k,v in parts.items() if allow[k]}
    if not len(ids) and not active:
        return ids,active,None
    positions=xyz[tri[ids].ravel()]
    if active:
        side=np.concatenate([w[mask] @ xyz[tri[i]] for i,(w,mask) in active.items()])
        positions=np.vstack((positions,side.reshape(-1,3)))
    return ids,active,np.ascontiguousarray(positions,dtype=np.float32)


def _alias(xyz, stitch):
    if not stitch:
        return np.arange(len(xyz),dtype=np.int32)
    data = np.ascontiguousarray(xyz).copy()
    data[data==0]=0. # signed zero
    return np.unique(data.view('V12').ravel(),return_inverse=True)[1].reshape(-1).astype(np.int32)


def _edge_pair(a,b):
    return (a,b) if a<b else (b,a)


class Refinement:
    """A local cut and its conforming neighbours. Existing vertices never move."""
    def __init__(self, geo, ids, parts, stitch):
        xyz,tri,owner=geo
        self.xyz, self.tri = xyz,tri
        self.alias=_alias(xyz,stitch and bool(parts))
        self.params=defaultdict(list)
        self.vertex_table={}
        self.extra=[]
        self.sources=[]
        self.segments={}
        self.faces=[]
        self.weights=[]
        self.parents=[]
        self.paint=[]
        self._gather(parts)
        affected=self._neighbours(parts)
        # Process all neighbouring triangles, even across colour/UV seams and occlusion.
        for face in sorted(affected):
            src=parts.get(face)
            if src is None:
                self._face(face, _I[None,:,:], (None,))
            else:
                self._face(face, *src)
        base=np.ones(len(tri),bool)
        if affected:
            base[list(affected)]=False
        chosen=np.zeros(len(tri),bool)
        chosen[ids]=True
        self.nbase=int(base.sum())
        self.parents=np.concatenate((np.flatnonzero(base).astype(np.int32),
                                     np.asarray(self.parents,np.int32)))
        self.mask=chosen[self.parents]
        for j,flag in enumerate(self.paint,self.nbase):
            if flag is not None:
                self.mask[j]=flag
        self.coords=np.vstack((xyz,np.asarray(self.extra,np.float32).reshape(-1,3)))
        self.triangles=np.vstack((tri[base],np.asarray(self.faces,np.int32).reshape(-1,3)))
        self.weights=np.asarray(self.weights,np.float64).reshape(-1,3,3)
        self.poly=self.parents if owner is None else owner[self.parents]
        self._verify()
        self.alias=None

    def _edge(self, corners, i):
        a,b=(i+1)%3,(i+2)%3
        if self.alias[corners[a]]>self.alias[corners[b]]:
            a,b=b,a
        return a,b,(int(self.alias[corners[a]]),int(self.alias[corners[b]]))

    def _gather(self, parts):
        for face,(w,_) in parts.items():
            corners=self.tri[face]
            for p in w.reshape(-1,3):
                if p.min()>_EPS or p.max()>=1.-_EPS:
                    continue
                i=int(p.argmin())
                a,b,key=self._edge(corners,i)
                value=float(p[b]/(p[a]+p[b]))
                values=self.params[key]
                if not any(abs(v-value)<=_EPS for v in values):
                    values.append(value)
        for values in self.params.values():
            values.sort()

    def _neighbours(self,parts):
        affected=set(parts)
        if not self.params:
            return affected
        # A face sharing a newly divided edge must get the same new points.
        interesting=np.zeros(len(self.xyz),bool)
        interesting[np.array(list(self.params),np.int32).ravel()]=True
        touches=interesting[self.alias]
        for start in range(0,len(self.tri),131072):
            rows=self.tri[start:start+131072]
            flags=touches[rows]
            possible=((flags[:,0]&flags[:,1])|(flags[:,0]&flags[:,2])|(flags[:,1]&flags[:,2]))
            for off in np.flatnonzero(possible).tolist():
                if start+off in affected:
                    continue
                v=self.alias[rows[off]].tolist()
                if any(_edge_pair(v[j-1],v[j]) in self.params for j in range(3)):
                    affected.add(start+off)
        return affected

    def _new_point(self, face, weights):
        point=(weights@self.xyz[self.tri[face]]).astype(np.float32)
        idx=len(self.xyz)+len(self.extra)
        self.extra.append(point)
        self.sources.append((face,weights))
        return idx

    def _face(self, face, pieces, flags):
        corners=self.tri[face]
        local={int(c):q for c,q in zip(corners,_I)}
        boundary=[]
        by_side={}
        for i in range(3):
            a,b,key=self._edge(corners,i)
            ca,cb=int(corners[a]),int(corners[b])
            edge=(ca,cb)
            sequence=[ca]
            nodes=[]
            for t in self.params.get(key,()):
                q=(1.-t)*_I[a]+t*_I[b]
                lookup=(ca,cb,t)
                vid=self.vertex_table.get(lookup)
                if vid is None:
                    co=(q@self.xyz[corners]).astype(np.float32)
                    if np.array_equal(co,self.xyz[ca]):
                        vid=ca
                    elif np.array_equal(co,self.xyz[cb]):
                        vid=cb
                    elif sequence[-1]>=len(self.xyz) and np.array_equal(self.extra[sequence[-1]-len(self.xyz)],co):
                        vid=sequence[-1]
                    else:
                        vid=self._new_point(face,q)
                    self.vertex_table[lookup]=vid
                nodes.append((t,vid))
                if vid not in local:
                    local[vid]=q
                if sequence[-1]!=vid:
                    sequence.append(vid)
            if sequence[-1]!=cb:
                sequence.append(cb)
            if len(sequence)>2:
                for x,y in zip(sequence[:-1],sequence[1:]):
                    self.segments[_edge_pair(x,y)]=edge
            if nodes:
                by_side[i]=(a,b,nodes)
            if (i+1)%3!=a:
                sequence=sequence[::-1]
            boundary.extend(zip(sequence[:-1],sequence[1:]))

        interior=[]
        def vertex(q):
            if q.max()>=1.-_EPS:
                return int(corners[q.argmax()])
            if q.min()<=_EPS:
                i=int(q.argmin())
                a,b,nodes=by_side[i]
                u=q[b]/(q[a]+q[b])
                return min(nodes,key=lambda v:abs(v[0]-u))[1]
            for v in interior:
                if max(abs(local[v]-q))<=_EPS:
                    return v
            v=self._new_point(face,q)
            local[v]=q
            interior.append(v)
            return v

        items=[]
        for t,paint in zip(pieces,flags):
            f=tuple(vertex(q) for q in t)
            if len(set(f))==3:
                items.append((f,paint))
        # An adjoining triangle may have a cut this one did not inherit
        # (hidden, filtered by tool, already painted, or across a UV island).
        seen={v for f,_ in items for v in f}
        for side,(_,b,nodes) in by_side.items():
            for value,vid in nodes:
                if vid in seen:
                    continue
                found=False
                for n,(f,paint) in enumerate(items):
                    for j in range(3):
                        x,y,z=f[j],f[(j+1)%3],f[(j+2)%3]
                        vx,vy=local[x],local[y]
                        if (vx[side]==0. and vy[side]==0. and
                                min(vx[b],vy[b]) < value < max(vx[b],vy[b])):
                            items[n]=((x,vid,z),paint)
                            items.append(((vid,y,z),paint))
                            found=True
                            seen.add(vid)
                            break
                    if found:
                        break
                if not found:
                    raise ValueError(f"Не удалось согласовать ребро грани {face+1}. Отменено без записи.")
        # Verify that child interiors pair and their oriented boundary matches
        # the parent's three sides with the prescribed subdivision.
        net=set()
        for f,paint in items:
            for j in range(3):
                x,y=f[j-1],f[j]
                if (y,x) in net:
                    net.remove((y,x))
                elif (x,y) in net:
                    raise ValueError("Повторное ребро при разрезе. Сместите контур.")
                else:
                    net.add((x,y))
            self.faces.append(f)
            self.parents.append(face)
            self.weights.append([local[k] for k in f])
            self.paint.append(paint)
        if net!=set(boundary):
            raise ValueError(f"Не удалось замкнуть границу на грани {face+1}. Изменения отменены.")

    def _verify(self):
        if not len(self.weights):
            return
        old=self.xyz[self.tri[self.parents[self.nbase:]]].astype(np.float64)
        new=self.coords[self.triangles[self.nbase:]].astype(np.float64)
        def normals(x):
            return np.cross(x[:,1]-x[:,0],x[:,2]-x[:,0])
        dot=np.einsum('ij,ij->i',normals(old),normals(new))
        if not (dot>0).all() or not np.isfinite(dot).all():
            raise ValueError("Слишком тонкая грань у линии. Приблизьте вид и чуть сдвиньте контур.")

    def corner_values(self, data, old_loops, discrete=False):
        if old_loops is None:
            corners=data.reshape(len(self.tri),3,-1)[self.parents]
        else:
            corners=data[old_loops[self.parents]]
            if corners.ndim==2:
                corners=corners[:,:,None]
        # All original uncut corners keep their own UV and colour values.
        if len(self.weights):
            new=corners[self.nbase:]
            if discrete:
                new[:]=new[np.arange(len(new))[:,None],self.weights.argmax(axis=2)]
            else:
                new[:]=self.weights @ new
        return corners.reshape((len(self.parents)*3,)+data.shape[1:])

    def vertex_values(self, data, discrete=False):
        if not self.sources:
            return data
        faces,weights=zip(*self.sources)
        sources=data[self.tri[np.asarray(faces)]]
        weights=np.asarray(weights)
        extra=(sources[np.arange(len(sources)),weights.argmax(1)] if discrete else
               np.einsum('ij,ij...->i...',weights,sources))
        return np.concatenate((data,extra.astype(data.dtype)),axis=0)


def _edge_map(src,dst,r,loops):
    from .lasso_paint import _get
    result=np.full(len(dst.edges),-1,np.int32)
    if loops is None:
        # Blender's triangle corners are in face order, even after edge reconstruction.
        from .mesh_engine import _read_corners
        def corner_edges(me):
            out=np.empty(len(me.loops),np.int32)
            _read_corners(me,'edge_index',out)
            return out.reshape(-1,3)
        src_edges=corner_edges(src)
        dst_edges=corner_edges(dst)
        result[dst_edges[:r.nbase]]=src_edges[r.parents[:r.nbase]]
        if len(r.weights):
            du=r.weights
            side=(du==0.) & (np.roll(du,-1,axis=1)==0.)
            f,c,k=np.nonzero(side)
            result[dst_edges[r.nbase+f,c]]=src_edges[r.parents[r.nbase+f],(k+1)%3]
    else:
        def endpoints(me):
            a=me.attributes.get('.edge_verts')
            return (_get(a.data,'value',np.int32,2) if a and a.data_type=='INT32_2D'
                    else _get(me.edges,'vertices',np.int32,2))
        def key(e):
            return e.min(1).astype(np.int64)*len(r.coords)+e.max(1)
        orig=key(endpoints(src))
        perm=np.argsort(orig)
        dest=endpoints(dst)
        for i in np.flatnonzero(dest.max(1)>=len(r.xyz)):
            pair=_edge_pair(*dest[i])
            if pair in r.segments:
                dest[i]=r.segments[pair]
        want=key(dest)
        pos=np.minimum(np.searchsorted(orig[perm],want),len(orig)-1)
        ix=perm[pos]
        valid=orig[ix]==want
        result[valid]=ix[valid]
    return result


_ATTRS={'FLOAT':('value',np.float32,1),'FLOAT2':('vector',np.float32,2),
        'FLOAT_VECTOR':('vector',np.float32,3),'INT':('value',np.int32,1),
        'BOOLEAN':('value',bool,1),'FLOAT_COLOR':('color',np.float32,4),
        'BYTE_COLOR':('color',np.float32,4),'INT8':('value',np.int32,1),
        'INT32_2D':('value',np.int32,2),'INT16_2D':('value',np.int32,2)}


def _attribute(me,name,kind,domain,field,values):
    a=me.attributes.get(name)
    if a is None:
        a=me.attributes.new(name,kind,domain)
    if a.domain!=domain or a.data_type!=kind:
        raise ValueError(f"Несовместимый атрибут {name}")
    a.data.foreach_set(field,np.ascontiguousarray(values).ravel())


def _build_mesh(src,geo,r):
    import bpy
    from . import operators as op
    from .lasso_paint import _get
    dst=bpy.data.meshes.new(src.name.split('_U1cut')[0]+'_U1cut')
    try:
        # Build on an unlinked data block. Blender calculates the physical edges only once.
        dst.vertices.add(len(r.coords))
        dst.vertices.foreach_set('co',r.coords.ravel())
        dst.loops.add(r.triangles.size)
        dst.polygons.add(len(r.triangles))
        dst.loops.foreach_set('vertex_index',r.triangles.ravel())
        dst.polygons.foreach_set('loop_start',np.arange(0,r.triangles.size,3,dtype=np.int32))
        dst.update(calc_edges=True)
        for mat in src.materials:
            dst.materials.append(mat)
        for k in src.keys():
            if k!='_RNA_UI':
                dst[k]=src[k]
        loops=None if geo[2] is None else _get(src.loop_triangles,'loops',np.int32,3)
        edge_map=None
        for a in src.attributes:
            if getattr(a,'is_required',False) or a.name in {'position','custom_normal','.edge_verts','.corner_vert','.corner_edge'}:
                continue
            if a.name.startswith(('.select_', '.uv_select_', '.hide_', '.uv_pin_')):
                continue
            if a.data_type not in _ATTRS:
                if a.name.startswith('.'):
                    continue
                raise ValueError(f"Неподдерживаемый тип {a.data_type} у {a.name}. Используйте обычное лассо.")
            prop,dtype,ncol=_ATTRS[a.data_type]
            values=_get(a.data,prop,dtype,ncol)
            if a.domain=='FACE':
                dest=values[r.poly]
            elif a.domain=='CORNER':
                dest=r.corner_values(values,loops,dtype!=np.float32)
            elif a.domain=='POINT':
                dest=r.vertex_values(values,dtype!=np.float32)
            elif a.domain=='EDGE':
                if edge_map is None:
                    edge_map=_edge_map(src,dst,r,loops)
                dest=values[edge_map]
                dest[edge_map<0]=0
            else:
                raise ValueError(f"Нельзя перенести атрибут {a.name}")
            _attribute(dst,a.name,a.data_type,a.domain,prop,dest)
        if src.has_custom_normals:
            src_normals=_get(src.corner_normals,'vector',np.float32,3)
            normals=r.corner_values(src_normals,loops)
            if len(r.weights):
                new=normals[r.nbase*3:]
                new/=np.maximum(np.linalg.norm(new,axis=1)[:,None],1.e-18)
            if bpy.app.version>=(5,3,0):
                _attribute(dst,'custom_normal','FLOAT_VECTOR','CORNER','vector',normals)
            else:
                dst.normals_split_custom_set(normals)
        if src.uv_layers.active is not None:
            current=src.uv_layers.active.name
            if not dst.uv_layers.get(current):
                raise ValueError("Не удалось сохранить UV-карту")
            dst.uv_layers.active=dst.uv_layers[current]
            for uv in src.uv_layers:
                if uv.active_render:
                    dst.uv_layers[uv.name].active_render=True
        if src.color_attributes.active_color:
            active=dst.color_attributes.get(src.color_attributes.active_color.name)
            if active is not None:
                dst.color_attributes.active_color=active
        if 'u1_source_face' not in dst.attributes:
            _attribute(dst,'u1_source_face','INT','FACE','value',np.ascontiguousarray(r.poly,np.int32))
            dst['u1_source_hash']=op._uv_fingerprint(src,True).hex()
        dst['u1_cut_copy']=True
        dst.update()
        if len(dst.polygons)!=len(r.triangles) or len(dst.vertices)!=len(r.coords):
            raise ValueError("Изменилось число граней при переносе разреза")
        return dst
    except Exception:
        bpy.data.meshes.remove(dst)
        raise


def commit(ctx,obj,geo,ids,parts,target,*,split_id=None,apply_plan=None):
    """Make a single backup on the first exact stroke. Later strokes reuse the working object."""
    import bpy
    from . import lasso_paint as l
    src=obj.data
    if obj.vertex_groups:
        raise ValueError("Для сеток с группами вершин выключите «Ровный край» или используйте копию без групп.")
    r=Refinement(geo,ids,parts,bool(src.get('u1_join_uv',False)))
    if not r.mask.any():
        raise ValueError("Слишком узкая область для разреза. Увеличьте масштаб.")
    dst=_build_mesh(src,geo,r)
    first=not src.get('u1_cut_copy',False)
    work=None
    selected=list(ctx.selected_objects)
    try:
        if first:
            work=obj.copy()
            work.data=dst
            prefix=obj.name.encode('utf8')[:48].decode('utf8','ignore')
            work.name=prefix+'_Ровно'
            work['u1_before_cut']=obj.name
            for col in obj.users_collection:
                col.objects.link(work)
            if not work.users_collection:
                ctx.scene.collection.objects.link(work)
            work.hide_set(False)
            for other in selected:
                other.select_set(False)
            work.select_set(True)
            ctx.view_layer.objects.active=work
        else:
            work=obj
            work.data=dst
        if apply_plan is not None:
            count=apply_plan(work,r)
        elif split_id is None:
            count=l._commit(ctx,work,np.flatnonzero(r.mask),target)
        else:
            from .segment_tools import split_mask
            count=split_mask(ctx,work,r.mask,split_id)
        if not count:
            raise ValueError("Нет граней для замены")
        if first:
            obj.hide_set(True)
            obj.hide_render=True
        if not first and src.users==0:
            bpy.data.meshes.remove(src)
        return count
    except Exception:
        if first:
            if work is not None:
                bpy.data.objects.remove(work,do_unlink=True)
            obj.hide_set(False)
            for other in selected:
                other.select_set(True)
            ctx.view_layer.objects.active=obj
        else:
            obj.data=src
        if dst.users==0:
            bpy.data.meshes.remove(dst)
        raise
