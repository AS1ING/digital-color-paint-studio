# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive geodesic offset and optional curvature smoothing of a color region.
Surface points are never moved. Exact mode cuts at the zero level of an
interpolated distance field, with the conforming triangle refiner.
"""

from .i18n import tr, english, items, prop_text, op_text
import heapq
import numpy as np
import bpy
import gpu
from . import mesh_engine as m, lasso_paint as l, straight_cut as cut, progress_state
from .region_edit import changed_partition

_RUN={'RUNNING_MODAL'}


class Graph:
    def __init__(self,n,a,b,length):
        self.n=n
        a=np.asarray(a,np.int32); b=np.asarray(b,np.int32)
        length=np.maximum(np.asarray(length,np.float64),1.e-9)
        self.a=a;self.b=b;self.length=length
        src=np.r_[a,b]; dst=np.r_[b,a]
        order=np.argsort(src,kind='stable')
        self.dst=dst[order]
        self.weight=np.r_[length,length][order]
        self.ptr=np.r_[0,np.cumsum(np.bincount(src,minlength=n),dtype=np.int64)]
    def neighbours(self,i):
        start,end=self.ptr[i:i+2]
        return zip(self.dst[start:end],self.weight[start:end])


class Field:
    """Distance is measured along mesh edges in physical mm; lazy, bounded Dijkstra."""
    def __init__(self,geo,face_mask,basis,scale,stitch):
        xyz,tri,owner=geo
        self.tri=tri
        self.owner=owner
        self.old=face_mask if owner is None else face_mask[owner]
        self.alias=cut._alias(xyz,stitch)
        tri_alias=self.alias[tri]
        n=int(self.alias.max())+1
        coords=np.empty((n,3),np.float64)
        coords[self.alias]=(xyz.astype(np.float64)@basis.T)*scale
        vin=np.zeros(n,bool);vout=np.zeros(n,bool)
        vin[tri_alias[self.old].ravel()]=True
        vout[tri_alias[~self.old].ravel()]=True
        seed=vin&vout
        if not seed.any():
            raise ValueError("У сегмента нет общей границы с другой областью")

        # A previously cut triangle can have ALL its corners on the color
        # boundary. A vertex-only field would instantly erase its interior on
        # erosion. Add virtual edge midpoints and face centers around such
        # boundaries, including neighbours sharing the same edge. These are
        # samples only; no Blender data or geometry is changed in preview.
        mid_keys=[];mid_faces=[];local_edges=[]
        for j in range(3):
            k=(j+1)%3
            a,b=tri_alias[:,j],tri_alias[:,k]
            ids=np.flatnonzero(seed[a]&seed[b]&(a!=b))
            mid_keys.append(np.minimum(a[ids],b[ids]).astype(np.int64)*n+np.maximum(a[ids],b[ids]))
            mid_faces.append(ids)
            local_edges.append(np.full(len(ids),j,np.int32))
        raw=np.concatenate(mid_keys);parents=np.concatenate(mid_faces);sides=np.concatenate(local_edges)
        keys,inv=np.unique(raw,return_inverse=True)
        inv=inv.reshape(-1)
        nm=len(keys)
        edge_vertex=np.full((len(tri),3),-1,np.int32)
        edge_vertex[parents,sides]=n+inv
        in_mid=np.zeros(nm,bool);out_mid=np.zeros(nm,bool)
        in_mid[inv[self.old[parents]]]=True
        out_mid[inv[~self.old[parents]]]=True
        a,b=(keys//n).astype(np.int32),(keys%n).astype(np.int32)
        affected=np.flatnonzero((edge_vertex>=0).any(1))
        untouched=np.flatnonzero((edge_vertex<0).all(1))
        self.base_faces=untouched
        self.sub_faces=affected
        self.sub_ranges=[]
        virt=[tri_alias[untouched]]
        all_parents=[untouched]
        self.sub_bary=[]
        self.sub_area=[]
        I=np.eye(3,dtype=np.float64)
        center=np.full(3,1./3.)
        count=len(untouched)
        for kface,fi in enumerate(affected):
            ids=[];bary=[]
            for j in range(3):
                ids.append(int(tri_alias[fi,j]));bary.append(I[j])
                mid=int(edge_vertex[fi,j])
                if mid>=0:
                    ids.append(mid);bary.append((I[j]+I[(j+1)%3])*.5)
            ci=n+nm+kface
            child=np.array([(ci,ids[j],ids[(j+1)%len(ids)]) for j in range(len(ids))],np.int32)
            weights=np.array([(center,bary[j],bary[(j+1)%len(ids)]) for j in range(len(ids))])
            virt.append(child);self.sub_bary.append(weights)
            self.sub_area.append(np.linalg.det(weights))
            all_parents.append(np.full(len(ids),fi,np.int32))
            self.sub_ranges.append((count,count+len(ids)));count+=len(ids)
        self.tri_alias=np.concatenate(virt,axis=0)
        self.parents=np.concatenate(all_parents).astype(np.int32)
        self.virtual_old=self.old[self.parents]
        coords=np.vstack((coords,(coords[a]+coords[b])*.5,coords[tri_alias[affected]].mean(1)))
        vin=np.r_[vin,in_mid,self.old[affected]]
        vout=np.r_[vout,out_mid,~self.old[affected]]
        n=len(coords)
        pairs=np.concatenate((self.tri_alias[:,[0,1]],self.tri_alias[:,[1,2]],self.tri_alias[:,[2,0]]))
        lo=pairs.min(1);hi=pairs.max(1);del pairs
        keys=np.unique(lo[lo!=hi].astype(np.int64)*n+hi[lo!=hi])
        a,b=(keys//n).astype(np.int32),(keys%n).astype(np.int32)
        length=np.linalg.norm(coords[a]-coords[b],axis=1)
        self.graph=Graph(n,a,b,length)
        self.seed=vin&vout
        self.sign=np.where(vin&~vout,-1.,1.)
        self.dist=np.full(n,np.inf)
        nodes=np.flatnonzero(self.seed)
        self.dist[nodes]=0.
        self.queue=[(0.,int(i)) for i in nodes]
        heapq.heapify(self.queue)
        incident=self.seed[a]|self.seed[b]
        self.h=float(np.median(length[incident])) if incident.any() else .2
        self.h=max(self.h,.0001)
        self.max_edge=float(length.max(initial=.1))
        self.radius=-1.
    def extend(self,radius):
        if radius<=self.radius:
            return
        dist=self.dist;queue=self.queue
        g=self.graph
        while queue and queue[0][0]<=radius:
            d,u=heapq.heappop(queue)
            if d!=dist[u]:
                continue
            for v,w in g.neighbours(u):
                v=int(v);nd=d+float(w)
                if nd<dist[v]:
                    dist[v]=nd
                    heapq.heappush(queue,(nd,v))
        self.radius=radius
    def values(self,offset,smooth,passes):
        band=max(self.h*(passes+2)*2.,.10) if smooth else self.h
        self.extend(abs(offset)+band)
        # Vertices directly adjoining the computed band retain tentative lengths,
        # so a crossing on a long triangle still has its proper interpolation.
        far=abs(offset)+band+self.max_edge+1.e-6
        values=np.minimum(self.dist,far)*self.sign
        if smooth:
            # Weighted local Laplacian on a scalar field, not on mesh coordinates.
            # Only a band around the intended contour is updated.
            g=self.graph
            near=np.abs(values-offset)<=band
            keep=near[g.a]|near[g.b]
            a,b,w=g.a[keep],g.b[keep],1./g.length[keep]
            den=np.bincount(a,weights=w,minlength=g.n)+np.bincount(b,weights=w,minlength=g.n)
            ok=near&(den>0)
            for _ in range(passes):
                mean=np.bincount(a,weights=w*values[b],minlength=g.n)+np.bincount(b,weights=w*values[a],minlength=g.n)
                update=values.copy()
                update[ok]=.48*values[ok]+.52*mean[ok]/den[ok]
                values=update
        return values-offset


def _pieces(values):
    """Clip the original barycentric triangle by the zero level. Shared
    coordinates on both sides are identical and retain original winding.
    """
    corners=np.eye(3,dtype=np.float64)
    polygons=[[],[]]
    for i in range(3):
        j=(i+1)%3
        vi,vj=values[i],values[j]
        if vi<=0: polygons[0].append(corners[i])
        if vi>=0: polygons[1].append(corners[i])
        if (vi<0<vj) or (vj<0<vi):
            t=float(vi/(vi-vj))
            # Match the conforming refiner's vertex tolerance.
            t=0. if t<cut._EPS else (1. if t>1.-cut._EPS else t)
            q=(1.-t)*corners[i]+t*corners[j]
            polygons[0].append(q);polygons[1].append(q)
    pieces=[];mask=[]
    for inside,poly in zip((True,False),polygons):
        unique=[]
        for q in poly:
            if not any(np.array_equal(q,p) for p in unique): unique.append(q)
        for k in range(1,len(unique)-1):
            t=np.array([unique[0],unique[k],unique[k+1]])
            if np.linalg.det(t)>1.e-13:
                pieces.append(t);mask.append(inside)
    return np.asarray(pieces,np.float64).reshape(-1,3,3),np.asarray(mask,bool)


def outline(field,offset,smooth,passes,exact=True):
    """Return full selected triangles plus optional barycentric cut pieces."""
    if abs(offset)<1.e-10 and not smooth:
        return field.old.copy(),{}
    v=field.values(offset,smooth,passes)[field.tri_alias]
    if not exact:
        # Whole original face classification uses area-weighted virtual samples.
        x=v.mean(1)
        out=np.zeros(len(field.old),np.float64)
        out[field.base_faces]=x[:len(field.base_faces)]
        for fi,(a,b),area in zip(field.sub_faces,field.sub_ranges,field.sub_area):
            out[fi]=np.dot(x[a:b],area)
        return np.where(abs(out)<1.e-10,field.old,out<0),{}
    neg=(v < -1.e-11).any(1);pos=(v > 1.e-11).any(1)
    fullv=np.where(neg|pos,~pos,field.virtual_old).astype(bool)
    mixed=neg&pos
    full=np.zeros(len(field.old),bool)
    nbase=len(field.base_faces)
    full[field.base_faces]=fullv[:nbase]
    parts={}
    for i in np.flatnonzero(mixed[:nbase]):
        fi=int(field.base_faces[i])
        weights,mask=_pieces(v[i])
        if not len(mask):full[fi]=field.old[fi]
        elif mask.all():full[fi]=True
        elif mask.any():parts[fi]=(weights,mask)
    I=np.eye(3,dtype=np.float64)[None,:,:]
    for fi,(a,b),bary in zip(field.sub_faces,field.sub_ranges,field.sub_bary):
        if not mixed[a:b].any():
            if fullv[a:b].all():full[fi]=True;continue
            if not fullv[a:b].any():continue
        ww=[];mm=[]
        for j in range(a,b):
            if mixed[j]:
                w,mask=_pieces(v[j])
                if not len(mask):
                    w,mask=I,np.array([field.virtual_old[j]],bool)
            else:
                w,mask=I,np.array([fullv[j]],bool)
            ww.append(w@bary[j-a]);mm.append(mask)
        weights,mask=np.concatenate(ww),np.concatenate(mm)
        if mask.all():full[fi]=True
        elif mask.any():parts[int(fi)]=(weights,mask)
    return full,parts


def nearest_sources(mesh,selected,centers,wanted):
    """For contraction, give each removed portion to the nearest other
    segment along the dual surface graph, not to an arbitrary chosen color.
    """
    a,b,_,_,_=m._uv_links(mesh,bool(mesh.get('u1_join_uv',False)))
    n=len(selected)
    w=np.linalg.norm(centers[a]-centers[b],axis=1)
    graph=Graph(n,a,b,w)
    cross=selected[a]!=selected[b]
    x,y=a[cross],b[cross]
    src=np.where(selected[x],y,x); dst=np.where(selected[x],x,y)
    seedw=w[cross]
    dist=np.full(n,np.inf); source=np.full(n,-1,np.int32)
    queue=[]
    for v,u,d in zip(dst,src,seedw):
        v,u,d=int(v),int(u),float(d)
        if d<dist[v] or (d==dist[v] and u<source[v]):
            dist[v]=d;source[v]=u
            heapq.heappush(queue,(d,u,v))
    remain=np.zeros(n,bool);remain[wanted]=True
    count=int(remain.sum())
    while queue and count:
        d,s,u=heapq.heappop(queue)
        if d!=dist[u] or s!=source[u]: continue
        if remain[u]:
            remain[u]=False;count-=1
        for v,w in graph.neighbours(u):
            v=int(v)
            if not selected[v]:continue
            nd=d+float(w)
            if nd<dist[v] or (nd==dist[v] and s<source[v]):
                dist[v]=nd;source[v]=s
                heapq.heappush(queue,(nd,s,v))
    if count:
        raise ValueError("Часть сжимаемого сегмента не граничит с другим сегментом")
    return source


def apply_membership(ctx,obj,new_mask,sid,source,parent,old_labels,old_tools):
    lab,count=m.read_mesh_segments(obj)
    tools=m.read_mesh_toolheads(obj)
    selected=lab==sid
    grow=new_mask&~selected
    shrink=selected&~new_mask
    changed=grow|shrink
    if not changed.any():return 0
    desired=lab.copy()
    new=tools.copy()
    desired[grow]=sid
    new[grow]=old_tools[old_labels==sid][0]
    if shrink.any():
        ids=source[parent[shrink]]
        if (ids<0).any():raise ValueError("Не определён соседний цвет при сжатии")
        desired[shrink]=old_labels[ids]
        new[shrink]=old_tools[ids]
    p=ctx.scene.u1cs_props
    # Shrink preserves the explicitly selected new boundary even when both
    # sides use the same tool. Growing joins only newly painted neighbours.
    join=(grow|(shrink&(new!=tools))) if p.edit_auto_join else None
    labels,count,seams=changed_partition(obj.data,lab,desired,new,changed,l._seams(obj.data),join)
    return l.commit_region_plan(ctx,obj,labels,count,seams,new,changed)


class U1CS_OT_edit_area(bpy.types.Operator):
    bl_idname="u1cs.edit_area"
    bl_label=english("Изменить площадь сегмента")
    bl_description=(english("Кликните по сегменту, колесом расширяйте / сужайте границу по поверхности. "
                    "S — сглаживание, Shift — крупный шаг, Ctrl — точный, Enter применить, Esc отменить"))
    bl_options={'UNDO','BLOCKING'}
    _active=l._AreaPaint._active
    @classmethod
    def poll(cls,ctx):
        return l._AreaPaint.poll(ctx)

    def invoke(self,ctx,event):
        from . import history
        obj=ctx.active_object;p=ctx.scene.u1cs_props
        if m.is_modal_tool_active() or progress_state.PROGRESS['busy'] or m.is_preview_active():
            self.report({'WARNING'},tr("Завершите прежнюю операцию"));return {'CANCELLED'}
        if (obj.data.users>1 or not obj.data.is_editable or not obj.is_editable or
                obj not in ctx.visible_objects or not len(obj.data.polygons) or
                obj.data.shape_keys or any(mod.show_viewport for mod in obj.modifiers) or
                (p.edit_exact_edge and obj.vertex_groups)):
            self.report({'WARNING'},tr("Нужна отдельная видимая печатная сетка без активных модификаторов"));return {'CANCELLED'}
        if not ctx.region or ctx.region.type!='WINDOW' or not ctx.region_data or ctx.region_data.use_clip_planes:
            self.report({'WARNING'},tr("Запустите инструмент в 3D-виде без рамки отсечения"));return {'CANCELLED'}
        self._obj,self._reg,self._area,self._rv=obj,ctx.region,ctx.area,ctx.region_data
        self._generation=history.generation
        self._region_key=self._reg.as_pointer()
        self._labels,self._n=m.read_mesh_segments(obj)
        self._tools=m.read_mesh_toolheads(obj)
        self._exact=bool(p.edit_exact_edge);self._xray=bool(p.edit_brush_xray)
        self._smooth=bool(p.edit_area_smooth);self._passes=int(p.edit_area_smooth_passes)
        self._step=float(p.edit_area_step_mm)
        self._sid=None;self._offset=0.;self._history=[]
        self._field=self._geo=self._full=None;self._parts={}
        self._handles=[];self._layers=[];self._message=''
        self._basis=l._mat(obj.matrix_world)[:3,:3]
        self._scale_mm=1000.*ctx.scene.unit_settings.scale_length
        try:
            self._handles.append(bpy.types.SpaceView3D.draw_handler_add(self._overlay,(),'WINDOW','POST_VIEW'))
            self._handles.append(bpy.types.SpaceView3D.draw_handler_add(self._hud,(),'WINDOW','POST_PIXEL'))
            self._status(ctx);ctx.window_manager.modal_handler_add(self)
            self._area.tag_redraw();return _RUN
        except Exception as exc:
            self.cancel(ctx);self.report({'ERROR'},tr(str(exc)));return {'CANCELLED'}

    def _status(self,ctx):
        if self._sid is None:
            title="Площадь · выберите сегмент"
            tip="ЛКМ выбрать · затем колесо расширить/сузить"
        else:
            title=f"Площадь · T{self._color} · {self._offset:+.2f} мм · {self._area_mm:.2f} мм²"
            tip="Колесо ± · Ctrl точно · Shift крупно · S сгладить" 
            if self._smooth: title+=" · сглаживание"
        self._title=title
        self._subtitle=(self._message or tip)+" · Enter применить · Ctrl+Z назад · Esc отменить"
        m.set_active_modal_tool('area',title)
        if ctx.workspace:ctx.workspace.status_text_set(self._subtitle)

    def _overlay(self):
        if not self._active():return
        for layer in self._layers:
            self._positions,self._tint,self._batch,self._shader=layer
            l._AreaPaint._overlay(self)
            layer[2:]=[self._batch,self._shader]
        self._positions=self._batch=self._shader=None

    def _hud(self):
        if not self._active():return
        from . import operators as op
        saved=gpu.state.blend_get(),gpu.state.line_width_get()
        try:
            op._draw_hud_banner(bpy.context,self._title,self._subtitle)
        finally:
            gpu.state.line_width_set(saved[1]);gpu.state.blend_set(saved[0])

    def _pick(self,ctx,xy):
        view=l._View(ctx,self._obj,self._rv.perspective_matrix,(self._reg.width,self._reg.height),[xy],self._xray)
        hits=view.hits(xy)
        if not hits:return
        sid=int(self._labels[hits[0]])
        selected=self._labels==sid
        if len(np.unique(self._tools[selected]))!=1:
            raise ValueError("Выбранный сегмент содержит разные катушки. Сначала разделите его")
        if self._geo is None:self._geo=l._tri_geometry(self._obj.data)
        self._field=Field(self._geo,selected,self._basis,self._scale_mm,bool(self._obj.data.get('u1_join_uv',False)))
        self._sid=sid;self._color=int(self._tools[selected][0]);self._offset=0.;self._history=[]
        # Physical area based on the actual triangle geometry, regardless of scale/rotation.
        v,f,_=self._geo
        x=(v[f[:,1]].astype(np.float64)-v[f[:,0]])@self._basis.T
        y=(v[f[:,2]].astype(np.float64)-v[f[:,0]])@self._basis.T
        self._areas=.5*np.linalg.norm(np.cross(x,y),axis=1)*self._scale_mm**2
        try:self._update()
        except ValueError as exc:
            self._smooth=False
            self._update()
            self._message=str(exc)+" · сглаживание выключено"

    def _update(self):
        full,parts=outline(self._field,self._offset,self._smooth,self._passes,self._exact)
        v,f,owner=self._geo
        if not self._exact and owner is not None:
            # Whole-face mode may not give different assignments within an n-gon.
            score=np.bincount(owner,weights=self._areas*full,minlength=len(self._labels))
            area=np.bincount(owner,weights=self._areas,minlength=len(self._labels))
            full=(score>=area*.5)[owner]
        old=self._field.old
        area=float(self._areas[full].sum())
        inside=[v[f[full].ravel()]]
        removed=[v[f[old&~full].ravel()]]
        # For partial triangles render exact selected / removed subtriangles.
        if parts:
            partial=np.zeros(len(f),bool);partial[list(parts)]=True
            removed=[v[f[old&~full&~partial].ravel()]]
            for i,(pieces,mask) in parts.items():
                area+=self._areas[i]*float(np.linalg.det(pieces[mask]).sum())
                inside.append((pieces[mask]@v[f[i]]).reshape(-1,3))
                if old[i] and (~mask).any():
                    removed.append((pieces[~mask]@v[f[i]]).reshape(-1,3))
        if area<=1.e-12:
            raise ValueError("Сегмент исчезнет. Уменьшите отрицательное смещение")
        self._full,self._parts,self._area_mm=full,parts,area
        self._layers=[]
        for chunks,color in ((inside,(.02,.92,1.,.51)),(removed,(1.,.35,.04,.65))):
            pts=np.ascontiguousarray(np.concatenate(chunks),np.float32)
            if len(pts):self._layers.append([pts,color,None,None])

    def _accept(self,ctx):
        if self._sid is None:return _RUN
        old=self._field.old
        partial=np.zeros(len(old),bool)
        if self._parts:partial[list(self._parts)]=True
        if not partial.any() and np.array_equal(old,self._full):
            self._message="Граница не изменилась. Поверните колесо или включите сглаживание"
            return _RUN
        owner=self._geo[2]
        selected=self._labels==self._sid
        lost=old&~self._full
        wanted=np.unique(np.flatnonzero(lost) if owner is None else owner[lost])
        centers=l._get(self._obj.data.polygons,'center',np.float32,3).astype(np.float64)@self._basis.T
        source=np.full(len(selected),-1,np.int32)
        if len(wanted):
            source=nearest_sources(self._obj.data,selected,centers*self._scale_mm,wanted)
        ctx.window.cursor_set('WAIT')
        try:
            if self._exact and (self._parts or owner is not None):
                def callback(work,r):
                    return apply_membership(ctx,work,r.mask,self._sid,source,r.poly,self._labels,self._tools)
                n=cut.commit(ctx,self._obj,self._geo,np.flatnonzero(self._full),self._parts,None,apply_plan=callback)
            else:
                full=self._full
                if owner is not None:
                    mm=np.zeros(len(selected),bool);mm[owner[full]]=True;full=mm
                n=apply_membership(ctx,self._obj,full,self._sid,source,np.arange(len(selected)),self._labels,self._tools)
        finally:
            ctx.window.cursor_set('DEFAULT')
        if not n:
            self._message="Граница не изменилась";return _RUN
        p=ctx.scene.u1cs_props;p.edit_area_smooth=self._smooth
        self.cancel(ctx)
        self.report({'INFO'},tr(f"Площадь изменена · {n:,} граней"))
        return {'FINISHED'}

    def cancel(self,ctx):
        from . import operators as op
        for h in self._handles:
            try:bpy.types.SpaceView3D.draw_handler_remove(h,'WINDOW')
            except (ValueError,ReferenceError):pass
        self._handles.clear();self._layers.clear()
        self._field=self._geo=self._full=self._labels=self._tools=None
        self._parts={};self._history.clear()
        m.set_active_modal_tool()
        if ctx.workspace:ctx.workspace.status_text_set(None)
        op._tag_redraw(ctx)

    def modal(self,ctx,event):
        from . import history,operators as op
        try:
            key=event.type;press=event.value=='PRESS'
            if (self._generation!=history.generation or ctx.active_object!=self._obj or ctx.mode!='OBJECT'
                    or ctx.area!=self._area or len(self._obj.data.polygons)!=len(self._tools)
                    or (press and key in {'ESC','RIGHTMOUSE'})):
                self.cancel(ctx);return {'CANCELLED'}
            self._message=''
            if key in {'WHEELUPMOUSE','WHEELDOWNMOUSE'} and self._sid is not None and press:
                old=(self._offset,self._smooth)
                d=self._step*(.25 if event.ctrl else (4. if event.shift else 1.))
                self._offset+=d if key=='WHEELUPMOUSE' else -d
                try:self._update()
                except ValueError as exc:
                    self._offset,self._smooth=old;self._message=str(exc)
                else:self._history.append(old);del self._history[:-64]
            elif key in op._NAV_EVENTS:return {'PASS_THROUGH'}
            elif press and key=='S':
                old=(self._offset,self._smooth);self._smooth=not self._smooth
                if self._sid is not None:
                    try:self._update()
                    except ValueError as exc:self._offset,self._smooth=old;self._message=str(exc)
                    else:self._history.append(old);del self._history[:-64]
            elif press and key=='Z' and event.alt:
                self._xray=not self._xray
                ctx.scene.u1cs_props.edit_brush_xray=self._xray
            elif press and ((key=='Z' and (event.ctrl or event.oskey)) or key=='BACK_SPACE'):
                if self._history:
                    self._offset,self._smooth=self._history.pop();self._update()
            elif press and key in l._ENTER:
                result=self._accept(ctx)
                if result!=_RUN:return result
            elif press and key=='LEFTMOUSE':
                x,y=event.mouse_x-self._reg.x,event.mouse_y-self._reg.y
                if 0<=x<self._reg.width and 0<=y<self._reg.height:
                    try:self._pick(ctx,(float(x),float(y)))
                    except ValueError as exc:self._message=str(exc)
            elif key in {'MOUSEMOVE','INBETWEEN_MOUSEMOVE'}:
                return {'PASS_THROUGH'}
            self._status(ctx);self._area.tag_redraw();return _RUN
        except Exception as exc:
            import traceback;traceback.print_exc()
            self.cancel(ctx);self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
