# SPDX-License-Identifier: GPL-3.0-or-later
"""Paint the intersection of a target surface and an independent closed mesh.

Intersections are computed in normalized target-local coordinates. The original
triangle planes are constrained by cutter intersection segments, not Boolean
caps. The existing conforming refinement transfers UV, materials and face IDs.
"""

from .i18n import tr, english, items, prop_text, op_text
from collections import defaultdict
import math
import numpy as np
import bpy
import gpu
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from . import mesh_engine as m, lasso_paint as l, straight_cut as cut, quick_paint as q, progress_state

MASK_KEY='u1cs_volume_mask'
HEAD_KEY='u1cs_mask_head'
_TYPES={'MESH','CURVE','SURFACE','FONT','META'}
# Numeric tolerances in units where the mask's longest bounding-box side is 1.
_EPS=2.e-7
_RAYS=tuple(Vector(x).normalized() for x in ((.81931,.37107,.43771),(.14923,.93117,.33109),(.48317,-.52171,.70339)))

def marked(obj):
    return bool(obj and obj.type in _TYPES and obj.get(MASK_KEY))

def can_mark(ctx):
    obj=ctx.active_object
    return bool(ctx.mode=='OBJECT' and obj and obj.type in _TYPES and
                obj.is_editable and obj.select_get() and not obj.hide_get()
                and (marked(obj) or not m.is_service_obj(obj)))

def active_mask(ctx):
    if marked(ctx.active_object):return ctx.active_object
    selected=[obj for obj in getattr(ctx,'selected_objects',()) if marked(obj) and obj!=ctx.active_object]
    if len(selected)==1:return selected[0]
    if len(selected)>1:return None
    obj=getattr(ctx.scene.u1cs_props,'volume_mask_object',None)
    return obj if marked(obj) and obj.name in ctx.view_layer.objects else None

def mask_head(mask):
    return int(mask.get(HEAD_KEY,0)) if marked(mask) else 0

def can_preview(ctx):
    from . import volume_live
    mask=active_mask(ctx)
    act=ctx.active_object
    obj=volume_live.target(ctx) if marked(act) else act
    return bool(ctx.mode=='OBJECT' and mask and mask!=obj and not mask.hide_get()
                and not mask.hide_viewport and volume_live.workable(ctx,obj)
                and (act==mask or obj.select_get()) and q.idle(ctx))

def mask_geometry(ctx,mask,target=None):
    if mask.type not in _TYPES:raise ValueError("Для маски нужен меш или замкнутая объёмная фигура")
    dg=ctx.evaluated_depsgraph_get()
    if any(mod.show_viewport and mod.type=='NODES' for mod in mask.modifiers):
        if any(inst.is_instance and inst.parent and inst.parent.original==mask for inst in dg.object_instances):
            raise ValueError("В маске есть инстансы Geometry Nodes. Сначала Realize Instances")
    obj=mask.evaluated_get(dg)
    me=obj.to_mesh()
    if me is None:raise ValueError("Не удалось получить геометрию маски")
    try:
        me.calc_loop_triangles()
        xyz,tri,_=l._tri_geometry(me)
        if len(tri)>1_500_000:raise ValueError("Маска слишком сложная (больше 1,5 млн треугольников)")
        if not len(tri):raise ValueError("Маска не содержит полигонов")
        # Transform into the exact same coordinate frame as the working mesh.
        matrix=obj.matrix_world if target is None else target.matrix_world.inverted() @ obj.matrix_world
        mat=np.array(matrix,np.float64)
        xyz=xyz.astype(np.float64)@mat[:3,:3].T+mat[:3,3]
        if not np.isfinite(xyz).all():raise ValueError("Недопустимые координаты маски")
        # Exact duplicate positions are welded only in the numeric mask snapshot.
        # This allows closed shapes with coincident split UV boundaries.
        used,inv=np.unique(tri.ravel(),return_inverse=True)
        xyz=xyz[used]
        tri=inv.reshape(-1,3).astype(np.int32)
        uniq,alias=np.unique(xyz,axis=0,return_inverse=True)
        tri=alias.reshape(-1)[tri].astype(np.int32)
        xyz=uniq
        if not len(xyz):raise ValueError("Пустая маска")
        extent=float(np.ptp(xyz,axis=0).max())
        if not math.isfinite(extent) or extent<=0:raise ValueError("Нулевой объём маски")
        a=xyz[tri]
        if np.any(np.linalg.norm(np.cross(a[:,1]-a[:,0],a[:,2]-a[:,0]),axis=1)<=extent**2*1.e-14):
            raise ValueError("В маске есть вырожденные треугольники. Проверьте геометрию")
        # Closure and consistent winding are required, not just a visible shell.
        from .export_3mf_u1 import _closed_edge_pairs
        if not _closed_edge_pairs(tri):
            raise ValueError("Маска должна быть замкнутой: нет дыр, открытых рёбер и перевёрнутых соседних граней")
        center=(xyz.min(0)+xyz.max(0))*.5
        a=(xyz[tri]-center)/extent
        volume=float(np.einsum('ij,ij->i',a[:,0],np.cross(a[:,1],a[:,2])).sum()/6.)
        if abs(volume)<1.e-13:raise ValueError("Маска не образует объём. Добавьте толщину / проверьте нормали")
        return xyz,tri
    finally:
        obj.to_mesh_clear()

class Volume:
    def __init__(self,xyz,tri):
        self.center=(xyz.min(0)+xyz.max(0))*.5
        self.scale=float(np.ptp(xyz,axis=0).max())
        self.xyz=(xyz-self.center)/self.scale
        self.tri=tri
        self.low=self.xyz.min(0)-_EPS
        self.high=self.xyz.max(0)+_EPS
        verts=self.xyz.tolist();faces=tri.tolist()
        # Blender overlap can miss triangle contacts exactly on an edge (e.g.
        # torus equator coincident with a flat badge). Inflate only the BVH
        # broad-phase triangles; the actual intersection uses original vertices.
        mt=self.xyz[tri]
        mid=mt.mean(1,keepdims=True)
        broad=mid+(mt-mid)*1.001
        bfaces=np.arange(broad.size//3,dtype=np.int32).reshape(-1,3)
        self.bvh=BVHTree.FromPolygons(broad.reshape(-1,3).tolist(),bfaces.tolist(),all_triangles=True,epsilon=_EPS)
        # A nonzero BVH epsilon makes Blender ray_cast report zero-distance
        # hits again just outside a surface. Never use that tree for parity.
        self.surface=BVHTree.FromPolygons(verts,faces,all_triangles=True,epsilon=0.)

    def coordinates(self,x):
        return (np.asarray(x,np.float64)-self.center)/self.scale

    def _parity(self,p,ray):
        origin=Vector(p)
        distance=4.
        count=0
        # The ray travels at most the normalized volume diagonal plus margin.
        while True:
            loc,n,index,dist=self.surface.ray_cast(origin,ray,distance)
            if index is None:return (count%2)==1
            if abs(n.dot(ray))<1.e-5:return None
            advance=float(dist)+8.*_EPS
            distance-=advance
            count+=1
            if count>512:raise ValueError("Слишком много пересечений внутри маски")
            if distance<=0:return (count%2)==1
            origin=loc+ray*(8.*_EPS)

    def contains(self,points):
        points=np.asarray(points,np.float64).reshape(-1,3)
        result=np.zeros(len(points),bool)
        bounds=((points>=self.low)&(points<=self.high)).all(1)
        for i in np.flatnonzero(bounds):
            p=points[i]
            # Inclusive surface contact: e.g. a box placed exactly against the face.
            loc,n,index,dist=self.surface.find_nearest(Vector(p),2.*_EPS)
            if index is not None and dist<=2.*_EPS:
                result[i]=True
                continue
            # Two independent non-axis-aligned rays avoid edge/tangent
            # coincidences. A third settles a disagreement.
            a=self._parity(p,_RAYS[0]);b=self._parity(p,_RAYS[1])
            if a is not None and a==b:
                vote=a
            else:
                c=self._parity(p,_RAYS[2])
                votes=[v for v in (a,b,c) if v is not None]
                if not votes or sum(votes)*2==len(votes):
                    raise ValueError("Неоднозначная граница маски. Слегка сместите её")
                vote=sum(votes)*2>len(votes)
            result[i]=vote
        return result

def _bary_basis(a):
    p=a[0];u=a[1]-p;v=a[2]-p
    n=np.cross(u,v);n2=float(n@n)
    if n2<=1.e-28:return None
    # Stable even for skinny triangles: cross products avoid Gram cancellation.
    return p,u,v,n,n2

def _clip_segment(basis,p,q):
    a,u,v,n,n2=basis
    def bary(x):
        d=x-a
        y=float(np.cross(d,v)@n/n2)
        z=float(np.cross(u,d)@n/n2)
        return np.array([1.-y-z,y,z])
    s=bary(p);e=bary(q)
    d=e-s
    t0=0.;t1=1.
    for j in range(3):
        if abs(d[j])<1.e-15:
            if s[j]<-cut._EPS:return None
        elif d[j]>0:
            t0=max(t0,-s[j]/d[j])
        else:t1=min(t1,-s[j]/d[j])
    if t1-t0<=1.e-10:return None
    pair=s+np.array([t0,t1])[:,None]*d
    pair=np.maximum(pair,0.)
    pair/=pair.sum(1,keepdims=True)
    if np.max(np.abs(pair[0]-pair[1]))<=cut._EPS:return None
    return pair

def _intersections(a,b,basis=None):
    """Segments of the mask triangle in the plane and bounds of target triangle."""
    basis=basis or _bary_basis(a)
    if basis is None:return []
    p,_,_,n,n2=basis
    dist=(b-p)@n/math.sqrt(n2)
    if float(dist.min())>_EPS or float(dist.max())<-_EPS:return []
    # Fully coplanar: its boundary is restricted to the target triangle. BVH
    # may omit coplanar pairs, but a closed mask's non-coplanar side faces
    # supply the perimeter; full coincident regions are handled by contains().
    if np.abs(dist).max()<=_EPS:
        return [r for i in range(3) if (r:=_clip_segment(basis,b[i-1],b[i])) is not None]
    pts=[]
    for i in range(3):
        j=(i+1)%3
        d0,d1=dist[i],dist[j]
        if abs(d0)<=_EPS:pts.append(b[i])
        if (d0>_EPS and d1<-_EPS) or (d0<-_EPS and d1>_EPS):
            pts.append(b[i]+(b[j]-b[i])*(d0/(d0-d1)))
    if len(pts)<2:return []
    if len(pts)>2:
        i,j=max(((i,j) for i in range(len(pts)) for j in range(i+1,len(pts))),key=lambda ij:float(np.sum((pts[ij[0]]-pts[ij[1]])**2)))
        q0,q1=pts[i],pts[j]
    else:q0,q1=pts
    seg=_clip_segment(basis,q0,q1)
    return [seg] if seg is not None else []

def region(geo,volume,exact=True,centers=None):
    """Return full-triangle mask plus partial barycentric child triangles."""
    xyz,tri,owner=geo
    full=np.zeros(len(tri),bool)
    vx=volume.coordinates(xyz)
    if not exact:
        if centers is None:
            centers=xyz[tri].mean(1)
        hit=volume.contains(volume.coordinates(centers))
        return (hit if owner is None else hit[owner]),{}
    # AABB broad phase in bounded chunks (not all face pairs).
    candidates=[]
    for off in range(0,len(tri),131072):
        a=vx[tri[off:off+131072]]
        good=((a.min(1)<=volume.high)&(a.max(1)>=volume.low)).all(1)
        candidates.append(np.flatnonzero(good).astype(np.int32)+off)
    ids=np.concatenate(candidates) if candidates else np.empty(0,np.int32)
    if not len(ids):return full,{}
    used,inv=np.unique(tri[ids].ravel(),return_inverse=True)
    sub=inv.reshape(-1,3)
    target=BVHTree.FromPolygons(vx[used].tolist(),sub.tolist(),all_triangles=True,epsilon=_EPS)
    pairs=target.overlap(volume.bvh)
    if len(pairs)>3_000_000:raise ValueError("Слишком много пересечений. Упростите только сетку маски")
    crossings=defaultdict(list)
    # Grouping by target face avoids recomputing the target plane.
    seen_face=-1;basis=None;a=None
    for i,j in sorted(pairs):
        face=int(ids[i])
        if face!=seen_face:
            a=vx[tri[face]]
            basis=_bary_basis(a)
            seen_face=face
        if basis is not None:
            segs=_intersections(a,volume.xyz[volume.tri[j]],basis)
            if segs:crossings[face].extend(segs)
    del target,pairs
    # A triangle with no internal intersection is a single classification cell.
    boundary=np.zeros(len(tri),bool)
    if crossings:boundary[list(crossings)]=True
    whole=ids[~boundary[ids]]
    for off in range(0,len(whole),131072):
        batch=whole[off:off+131072]
        full[batch]=volume.contains(vx[tri[batch]].mean(1))
    parts={}
    for face,segs in crossings.items():
        w=cut._triangulate(segs)
        hit=volume.contains(w.mean(1)@vx[tri[face]])
        if hit.all():full[face]=True
        elif hit.any():parts[face]=(w,hit)
    return full,parts

def plan(ctx,obj,mask):
    if not q.is_workable(obj) or m.is_service_obj(obj):raise ValueError("Выберите отдельную окрашенную рабочую сетку значка")
    if obj==mask or not marked(mask):raise ValueError("Выберите независимую объёмную маску")
    if mask.hide_get() or mask.hide_viewport:raise ValueError("Сначала покажите маску")
    t=mask_head(mask)
    p=ctx.scene.u1cs_props
    if t not in {s['idx'] for s in p.get_active_slots(False)}:
        raise ValueError("Голова маски отключена или предназначена только для поддержек")
    if p.volume_paint_mode!='SURFACE':
        from . import solid_paint
        return solid_paint.plan(ctx,obj,mask,t,p.volume_paint_mode,p.volume_perimeter_mm,mask_geometry)
    exact=bool(p.edit_exact_edge)
    if exact and obj.vertex_groups:raise ValueError("Точный разрез требует копии без групп вершин")
    if not obj.data.is_editable or obj.data.users!=1:raise ValueError("Нужна отдельная редактируемая сетка")
    me=obj.data
    me.calc_loop_triangles()
    geo=l._tri_geometry(me)
    xyz,tri=mask_geometry(ctx,mask,obj)
    vol=Volume(xyz,tri)
    full,parts=region(geo,vol,exact,l._centers(me,geo) if not exact else None)
    if not full.any() and not parts:
        raise ValueError("Маска не захватывает поверхность модели. Сместите её к значку")
    tools=m.read_mesh_toolheads(obj)
    ids,parts,positions=cut.preview(geo,tools,full,parts,t,0)
    if not len(ids) and not parts:raise ValueError("В захваченной области уже назначена эта голова")
    return dict(geo=geo,ids=ids,parts=parts,positions=positions,target=t,exact=exact)

def apply(ctx,obj,data):
    if data.get('solid'):
        from . import solid_paint
        return solid_paint.apply(ctx,obj,data)
    if data['exact'] and (data['parts'] or data['geo'][2] is not None):
        return cut.commit(ctx,obj,data['geo'],data['ids'],data['parts'],data['target'])
    owner=data['geo'][2]
    ids=data['ids'] if owner is None else np.unique(owner[data['ids']])
    return l._commit(ctx,obj,ids,data['target'])

class U1CS_OT_mark_volume_mask(bpy.types.Operator):
    bl_idname="u1cs.mark_volume_mask"
    bl_label=english("Назначить фигуру покраски")
    bl_description=english("Выбранная фигура станет трафаретом активной головы, а не частью 3MF")
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,ctx):return can_mark(ctx)
    def execute(self,ctx):
        from . import operators as op
        if not q.idle(ctx):return {'CANCELLED'}
        obj=ctx.active_object;p=ctx.scene.u1cs_props
        try:
            t=q.target(p)
            mask_geometry(ctx,obj)
        except (ValueError,RuntimeError,MemoryError) as exc:
            self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
        if not marked(obj):
            obj['u1cs_mask_display']=obj.display_type
            obj['u1cs_mask_render']=bool(obj.hide_render)
            obj['u1cs_mask_front']=bool(obj.show_in_front)
            obj['u1cs_mask_color']=list(obj.color)
        obj[MASK_KEY]=True;obj[HEAD_KEY]=t
        obj.display_type='WIRE';obj.show_in_front=True;obj.hide_render=True
        obj.color=(*p.get_slot(t)['color'],1.)
        p.volume_mask_object=obj
        from . import volume_live
        chosen=volume_live.target(ctx)
        if chosen:p.volume_target_object=chosen
        p.volume_live_preview=True
        p.active_tab='EDIT'
        p.edit_tool_tab='VOLUME'
        msg=f"Маска · T{t} · {obj.name}"
        op._notify_ui(msg);self.report({'INFO'},tr(msg))
        op._tag_redraw(ctx)
        return {'FINISHED'}

class U1CS_OT_select_volume_mask(bpy.types.Operator):
    bl_idname="u1cs.select_volume_mask"
    bl_label=english("Показать / выбрать фигуру")
    bl_options={'REGISTER','UNDO'}
    def execute(self,ctx):
        mask=active_mask(ctx)
        if not mask or not q.idle(ctx) or ctx.mode!='OBJECT':return {'CANCELLED'}
        try:
            mask.hide_set(False)
            for obj in tuple(ctx.selected_objects):obj.select_set(False)
            mask.select_set(True);ctx.view_layer.objects.active=mask
            ctx.scene.u1cs_props.volume_mask_object=mask
        except RuntimeError as exc:
            self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
        return {'FINISHED'}

class U1CS_OT_unmark_volume_mask(bpy.types.Operator):
    bl_idname="u1cs.unmark_volume_mask"
    bl_label=english("Снять роль фигуры")
    bl_description=english("Вернуть выбранной маске изначальный вид и возможность экспорта")
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,ctx):return bool(ctx.mode=='OBJECT' and marked(ctx.active_object))
    def execute(self,ctx):
        obj=ctx.active_object;p=ctx.scene.u1cs_props
        if not q.idle(ctx):return {'CANCELLED'}
        obj.display_type=obj.get('u1cs_mask_display','TEXTURED')
        obj.hide_render=bool(obj.get('u1cs_mask_render',False))
        obj.show_in_front=bool(obj.get('u1cs_mask_front',False))
        obj.color=obj.get('u1cs_mask_color',(1.,1.,1.,1.))
        for key in (MASK_KEY,HEAD_KEY,'u1cs_mask_display','u1cs_mask_render','u1cs_mask_front','u1cs_mask_color'):
            if key in obj:del obj[key]
        if p.volume_mask_object==obj:p.volume_mask_object=None
        from . import volume_live
        volume_live.reset()
        return {'FINISHED'}

class U1CS_OT_volume_target(bpy.types.Operator):
    bl_idname="u1cs.volume_target"
    bl_label=english("Выбрать цель покраски")
    bl_description=english("Запомнить выбранную печатную модель или перейти от фигуры к уже выбранной цели")
    bl_options={'REGISTER','UNDO'}
    def execute(self,ctx):
        from . import volume_live,operators as op
        if not q.idle(ctx) or ctx.mode!='OBJECT':return {'CANCELLED'}
        obj=volume_live.target(ctx)
        if not obj and q.can_prepare(ctx) and not marked(ctx.active_object):
            result=bpy.ops.u1cs.prepare_for_paint('EXEC_DEFAULT')
            if 'FINISHED' in result:obj=ctx.active_object
        if not obj:
            self.report({'WARNING'},tr("Выберите целевую окрашенную модель"));return {'CANCELLED'}
        p=ctx.scene.u1cs_props
        p.volume_target_object=obj
        volume_live.remember(ctx,obj)
        if ctx.active_object!=obj:
            for ob in tuple(ctx.selected_objects):ob.select_set(False)
            obj.select_set(True);ctx.view_layer.objects.active=obj
        op._tag_redraw(ctx)
        return {'FINISHED'}

class U1CS_OT_volume_paint(bpy.types.Operator):
    bl_idname="u1cs.volume_paint"
    bl_label=english("Покраска объёмом")
    bl_description=english("Предпросмотр пересечения отмеченной замкнутой маски с выбранной моделью. Enter применить, Esc отменить")
    bl_options={'REGISTER','UNDO','BLOCKING'}
    _active=l._AreaPaint._active
    _overlay=l._AreaPaint._overlay
    @classmethod
    def poll(cls,ctx):return can_preview(ctx)

    def _calculate(self,ctx):
        from . import volume_live
        self._start_active=ctx.active_object
        self._mask=active_mask(ctx)
        self._obj=volume_live.target(ctx) if marked(self._start_active) else self._start_active
        if not can_preview(ctx):raise ValueError("Выберите окрашенную цель и покажите назначенную фигуру")
        if ctx.window:ctx.window.cursor_set('WAIT')
        try:self._data=plan(ctx,self._obj,self._mask)
        finally:
            if ctx.window:ctx.window.cursor_set('DEFAULT')

    def _commit_plan(self,ctx):
        # The live placement workflow can confirm directly while the cutter is
        # active. Select the model only on commit; Esc leaves selection intact.
        former=ctx.active_object;selected=tuple(ctx.selected_objects)
        changed=former!=self._obj
        try:
            if changed:
                for ob in selected:ob.select_set(False)
                self._obj.select_set(True);ctx.view_layer.objects.active=self._obj
            n=apply(ctx,self._obj,self._data)
            if not n:raise ValueError("Нет изменений цвета")
            # Remember the resulting model/body, not the pre-cut hidden copy.
            ob=ctx.active_object
            if q.is_workable(ob):ctx.scene.u1cs_props.volume_target_object=ob
            return n
        except Exception:
            if changed:
                for ob in tuple(ctx.selected_objects):ob.select_set(False)
                for ob in selected:
                    if ob.name in ctx.view_layer.objects:ob.select_set(True)
                if former and former.name in ctx.view_layer.objects:ctx.view_layer.objects.active=former
            raise

    def execute(self,ctx):
        from . import operators as op
        try:
            self._calculate(ctx)
            n=self._commit_plan(ctx)
            self._mask.hide_set(True)
            ctx.scene.u1cs_props.edit_active_toolhead=str(self._data['target'])
            ctx.scene.u1cs_props.active_tab='EDIT';ctx.scene.u1cs_props.edit_tool_tab='VOLUME'
            msg=f"{self._title()} · {n:,} граней"
            self.report({'INFO'},tr(msg));op._notify_ui(msg)
            return {'FINISHED'}
        except (ValueError,RuntimeError,MemoryError) as exc:
            self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
        finally:self._data=None

    def invoke(self,ctx,event):
        from . import history
        if not ctx.region or ctx.region.type!='WINDOW' or not ctx.region_data:
            self.report({'WARNING'},tr("Запустите инструмент в окне 3D-вида"));return {'CANCELLED'}
        self._handles=[]
        try:
            self._calculate(ctx)
            ctx.scene.u1cs_props.active_tab='EDIT';ctx.scene.u1cs_props.edit_tool_tab='VOLUME'
            self._generation=history.generation
            self._area=ctx.area;self._region_key=ctx.region.as_pointer()
            self._mesh_key=self._obj.data.as_pointer()
            self._matrix=self._obj.matrix_world.copy()
            self._mask_matrix=self._mask.matrix_world.copy()
            self._positions=self._data['positions'];self._batch=self._shader=None
            self._xray=bool(self._data.get('solid'))
            from . import volume_live
            self._tint=(*volume_live.color(ctx.scene.u1cs_props,self._mask),.46 if self._xray else .80)
            self._handles.append(bpy.types.SpaceView3D.draw_handler_add(self._overlay,(),'WINDOW','POST_VIEW'))
            self._handles.append(bpy.types.SpaceView3D.draw_handler_add(self._hud,(),'WINDOW','POST_PIXEL'))
            title=self._title()
            m.set_active_modal_tool('volume',title)
            if ctx.workspace:ctx.workspace.status_text_set("Цвет T1–T4 — рассчитанная область · Enter применить · Esc отменить")
            ctx.window_manager.modal_handler_add(self)
            self._area.tag_redraw()
            return {'RUNNING_MODAL'}
        except (ValueError,RuntimeError,MemoryError) as exc:
            self.cancel(ctx);self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

    def _title(self):
        d=self._data
        if d.get('solid'):
            mode='Объём' if d['mode']=='VOLUME' else f"Периметр {d['thickness']:.2f} мм"
            return f"{mode} · T{d['target']} · {d['volume_mm3']:.2f} мм³"
        return f"Покраска объёмом · T{d['target']}"

    def _hud(self):
        if not self._active():return
        from . import operators as op
        saved=gpu.state.blend_get(),gpu.state.line_width_get()
        try:
            op._draw_hud_banner(bpy.context,self._title(),
                    "Цвет головы → рассчитанная область  •  Enter применить  •  Esc отменить")
        finally:
            gpu.state.blend_set(saved[0]);gpu.state.line_width_set(saved[1])

    def cancel(self,ctx):
        for h in getattr(self,'_handles',[]):
            try:bpy.types.SpaceView3D.draw_handler_remove(h,'WINDOW')
            except (ValueError,ReferenceError):pass
        self._handles=[]
        self._positions=self._batch=self._shader=self._data=None
        m.set_active_modal_tool()
        if ctx.workspace:ctx.workspace.status_text_set(None)
        if ctx.area:ctx.area.tag_redraw()

    def modal(self,ctx,event):
        from . import history,operators as op
        try:
            key=event.type;press=event.value=='PRESS'
            if (self._generation!=history.generation or ctx.active_object!=self._start_active or
                    ctx.area!=self._area or ctx.mode!='OBJECT' or
                    self._mesh_key!=self._obj.data.as_pointer() or
                    self._obj.matrix_world!=self._matrix or self._mask.matrix_world!=self._mask_matrix or
                    (press and (key in {'ESC','RIGHTMOUSE'} or (key=='Z' and (event.ctrl or event.oskey))))):
                self.cancel(ctx);return {'CANCELLED'}
            if key in op._NAV_EVENTS:return {'PASS_THROUGH'}
            if press and key in l._ENTER:
                ctx.window.cursor_set('WAIT')
                try:n=self._commit_plan(ctx)
                finally:ctx.window.cursor_set('DEFAULT')
                t=self._data['target']
                if not n:raise ValueError("Нет изменений цвета")
                self._mask.hide_set(True)
                ctx.scene.u1cs_props.edit_active_toolhead=str(t)
                ctx.scene.u1cs_props.active_tab='EDIT';ctx.scene.u1cs_props.edit_tool_tab='VOLUME'
                msg=f"{self._title()} · {n:,} граней"
                self.cancel(ctx)
                self.report({'INFO'},tr(msg));op._notify_ui(msg)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}
        except (ValueError,RuntimeError,ReferenceError,MemoryError) as exc:
            self.cancel(ctx);self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

CLASSES=(U1CS_OT_mark_volume_mask,U1CS_OT_select_volume_mask,U1CS_OT_unmark_volume_mask,U1CS_OT_volume_target,U1CS_OT_volume_paint)
