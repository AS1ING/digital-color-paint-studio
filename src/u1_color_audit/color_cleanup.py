# SPDX-License-Identifier: GPL-3.0-or-later
"""Conservative cleanup of colour islands on existing surface paint.
No vertices or triangles are created, moved, or removed. A click selects the
actual connected (segment, toolhead) patch, not every patch of the same colour.
All decisions are made before a single transactional commit.
"""

from .i18n import tr, english, items, prop_text, op_text
import math
import numpy as np
import bpy
import gpu
from . import mesh_engine as m, lasso_paint as l, region_edit, quick_paint

MODES=(('SELECTED','В сегменте','Удалить только маленькие замкнутые островки внутри выбранной связной области'),
       ('ALL','Вся модель','Очистить маленькие островки, окружённые одной большой цветной областью'),
       ('EDGE','На стыках','Очистить мелкие пятна между цветами, если одна большая область доминирует по общей границе'))


def dense(v):
    return np.unique(v,return_inverse=True)[1].reshape(-1).astype(np.int32)


def components(values,a,b):
    return dense(m._face_components(values,a,b,len(values)))


def reduce_edges(a,b,length,n):
    mask=a!=b
    lo=np.minimum(a[mask],b[mask]);hi=np.maximum(a[mask],b[mask])
    key=lo.astype(np.int64)*n+hi
    unique,idx=np.unique(key,return_inverse=True)
    return (unique//n).astype(np.int32),(unique%n).astype(np.int32),np.bincount(idx.reshape(-1),weights=length[mask],minlength=len(unique))


def sums(labels,weights,n):
    return np.bincount(labels,weights=weights,minlength=n)


class PlanGraph:
    """Condense triangles into connected (segment ID, tool) patches once.
    Then preview threshold changes run on the small region graph rather than
    repeatedly rebuilding a 1.5-million-triangle topology.
    """
    def __init__(self,labels,tools,area,pins,open_faces,a,b,length):
        self.labels=np.asarray(labels,np.int32);self.tools=np.asarray(tools,np.int32)
        self.face_area=np.asarray(area,np.float64);self.pins=np.asarray(pins,bool)
        self.patch=components(self.labels.astype(np.int64)*5+self.tools,a,b)
        self.n=int(self.patch.max())+1
        self.first=np.full(self.n,len(self.patch),np.int32)
        np.minimum.at(self.first,self.patch,np.arange(len(self.patch),dtype=np.int32))
        self.head=self.tools[self.first];self.segment=self.labels[self.first]
        self.area=sums(self.patch,self.face_area,self.n)
        self.fixed=sums(self.patch,self.pins,self.n)>0
        self.open=sums(self.patch,open_faces,self.n)>0
        self.a,self.b,self.length=reduce_edges(self.patch[a],self.patch[b],length,self.n)
        self._selected=None;self._select_cache=None;self._global_cache=None

    def _selected_data(self,pick):
        if self._selected==pick:return self._select_cache
        n=self.n;inside=np.arange(n)==pick
        # Connected complement: adjacent different-colour islands form ONE hole.
        comp=components(inside,self.a,self.b);parent=comp[pick];k=int(comp.max())+1
        area=sums(comp,self.area,k);fixed=sums(comp,self.fixed,k)>0;opened=sums(comp,self.open,k)>0
        hit=(self.a==pick)|(self.b==pick)
        other=np.where(self.a[hit]==pick,self.b[hit],self.a[hit]);neighbors=comp[other]
        perimeter=sums(neighbors,self.length[hit],k)
        candidate=(perimeter>0)&(~opened);candidate[parent]=False
        self._selected=pick;self._select_cache=(comp,area,fixed,perimeter,candidate)
        return self._select_cache

    def _global_data(self):
        if self._global_cache is not None:return self._global_cache
        # Ignore artificial cuts inside the same colour when finding islands.
        comp=components(self.head,self.a,self.b);k=int(comp.max())+1
        first=np.full(k,self.n,np.int32);np.minimum.at(first,comp,np.arange(self.n,dtype=np.int32))
        area=sums(comp,self.area,k);fixed=sums(comp,self.fixed,k)>0;opened=sums(comp,self.open,k)>0
        head=self.head[first];a,b,length=reduce_edges(comp[self.a],comp[self.b],self.length,k)
        src=np.r_[a,b];dst=np.r_[b,a];weights=np.r_[length,length]
        perimeter=sums(src,weights,k);degree=np.bincount(src,minlength=k)
        # For each ordered component pair store a destination base patch in the
        # same colour, choosing the one with longest actual shared edge.
        da=np.r_[self.a,self.b];db=np.r_[self.b,self.a];dl=np.tile(self.length,2)
        cross=comp[da]!=comp[db];da,db,dl=da[cross],db[cross],dl[cross]
        key=comp[da].astype(np.int64)*self.n+db
        uk,inv=np.unique(key,return_inverse=True);w=sums(inv.reshape(-1),dl,len(uk))
        cs=(uk//self.n).astype(np.int32);dest=(uk%self.n).astype(np.int32)
        self._global_cache=(comp,k,area,fixed,opened,head,src,dst,weights,perimeter,degree,cs,dest,w)
        return self._global_cache

    def plan(self,mode,limit,protect=True,thin=True,allowed=(1,2,3,4),face=None):
        target=np.full(self.n,-1,np.int32);blocked=0;thin_blocked=0;regions=0
        if mode=='SELECTED':
            if face is None:raise ValueError('Щёлкните по сегменту, внутри которого нужна очистка')
            pick=int(self.patch[int(face)])
            if self.head[pick] not in allowed:raise ValueError('Головка выбранного сегмента отключена или предназначена для поддержек')
            comp,area,fixed,perimeter,candidate=self._selected_data(pick)
            # Parent is not expanded along its external outline: only independent
            # complement components touching it, bounded by the physical area.
            mask=candidate&(area>0)&(area<=limit)&(area<self.area[pick])
            compact=4*math.pi*area/np.maximum(perimeter*perimeter,1.e-30)
            blocked=int(np.count_nonzero(mask&fixed)) if protect else 0
            if protect:mask &= ~fixed
            if thin:thin_blocked=int(np.count_nonzero(mask&(compact<.15)));mask &= compact>=.15
            target[mask[comp]]=pick;regions=int(mask.sum())
        else:
            if mode not in {'ALL','EDGE'}:raise ValueError('Неизвестный режим очистки')
            comp,k,area,fixed,opened,head,src,dst,w,perimeter,degree,cs,dest,ww=self._global_data()
            # Only vote for larger stable components. No cascades or mutual swaps.
            valid=(area[dst]>limit)&np.isin(head[dst],allowed)
            if mode=='ALL':valid &= degree[src]==1
            else:valid &= degree[src]>=2
            # Deterministic maximum boundary length and tie-break by ID.
            order=np.lexsort((dst,-w,src));order=order[valid[order]]
            if len(order):order=order[np.r_[True,src[order][1:]!=src[order][:-1]]]
            best=np.full(k,-1,np.int32);share=np.zeros(k)
            best[src[order]]=dst[order];share[src[order]]=w[order]/np.maximum(perimeter[src[order]],1.e-30)
            mask=(best>=0)&(area>0)&(area<=limit)&(~opened)&(share>=(.999999 if mode=='ALL' else .75))
            compact=4*math.pi*area/np.maximum(perimeter*perimeter,1.e-30)
            blocked=int(np.count_nonzero(mask&fixed)) if protect else 0
            if protect:mask &= ~fixed
            if thin:thin_blocked=int(np.count_nonzero(mask&(compact<.15)));mask &= compact>=.15
            good=mask[cs]&(comp[dest]==best[cs]);order=np.lexsort((dest,-ww,cs));order=order[good[order]]
            if len(order):order=order[np.r_[True,cs[order][1:]!=cs[order][:-1]]]
            dest_patch=np.full(k,-1,np.int32);dest_patch[cs[order]]=dest[order]
            target=dest_patch[comp];regions=int(np.count_nonzero(dest_patch>=0))
        changed=target[self.patch]>=0
        return dict(target=target,changed=changed,regions=regions,blocked=blocked,thin_blocked=thin_blocked,faces=int(changed.sum()),area=float(self.face_area[changed].sum()))


def ready(ctx):
    return bool(ctx.mode=='OBJECT' and quick_paint.is_workable(ctx.active_object) and quick_paint.idle(ctx) and not ctx.active_object.hide_get())


def build(ctx,obj):
    from . import operators as op
    me=obj.data;n=len(me.polygons)
    labels,_=m.read_mesh_segments(obj);tools=m.read_mesh_toolheads(obj)
    for key in (m.SEG_ID_ATTR,'u1_tool_id','u1_fixed_tool'):
        attr=me.attributes.get(key)
        if attr is not None and (attr.domain!='FACE' or attr.data_type!='INT' or len(attr.data)!=n):raise ValueError('Неверный формат '+key)
    a,b,ea,eb,_=region_edit.links(me)
    # Any unpaired open or non-manifold edge disqualifies an island. UV seams
    # successfully paired by the existing topology reader are not open edges.
    linked=np.zeros(len(me.edges),bool);linked[ea]=True;linked[eb]=True
    le=np.empty(len(me.loops),np.int32);m._read_corners(me,'edge_index',le)
    lt=l._get(me.polygons,'loop_total');owner=np.repeat(np.arange(n,dtype=np.int32),lt)
    opened=np.zeros(n,bool);opened[owner[~linked[le]]]=True
    del owner,le,lt,linked
    area=m.compute_mesh_areas_mm2(obj,ctx.scene)
    # Length matters only on patch boundaries; using all edges keeps geometry
    # independent of the number/density of triangles sharing a colour.
    edge=l._get(me.edges,'vertices',np.int32,2)[ea]
    co=l._get(me.vertices,'co',np.float32,3)
    length=np.linalg.norm((co[edge[:,0]]-co[edge[:,1]])@np.asarray(obj.matrix_world.to_3x3(),np.float64).T,axis=1)*1000*ctx.scene.unit_settings.scale_length
    return PlanGraph(labels,tools,area,op._protected(me)>0,opened,a,b,length),(a,b,ea,eb)


def commit(ctx,obj,graph,connection,plan):
    """Assign only selected patches to a neighbouring source ID, keep existing
    manual segmentation outside the changed patches and update only touched seams.
    """
    changed=plan['changed']
    if not changed.any():return 0
    target=plan['target'][graph.patch[changed]]
    labels=graph.labels.copy();tools=graph.tools.copy()
    labels[changed]=graph.segment[target];tools[changed]=graph.head[target]
    # No extra join outside the chosen islands. Existing unrelated labels may
    # be compacted numerically but their membership does not change.
    result,n=region_edit.dense(labels)
    a,b,ea,eb=connection;flags=l._seams(obj.data)
    touched=changed[a]|changed[b]
    flags[ea[touched]]=flags[eb[touched]]=result[a[touched]]!=result[b[touched]]
    return l.commit_region_plan(ctx,obj,result,n,flags,tools,changed)


class U1CS_OT_cleanup_colors(bpy.types.Operator):
    bl_idname='u1cs.cleanup_colors';bl_label=english('Очистить цветовые островки')
    bl_description=english('Выбрать сегмент или очистить всю активную модель. Колесо меняет площадь, Enter применяет, Esc отменяет')
    bl_options={'REGISTER','UNDO','BLOCKING'}
    _active=l._AreaPaint._active
    @classmethod
    def poll(cls,ctx):return ready(ctx)

    def invoke(self,ctx,event):
        from . import history
        if not ctx.region or ctx.region.type!='WINDOW' or not ctx.region_data or ctx.region_data.use_clip_planes:
            self.report({'WARNING'},tr('Запустите очистку в 3D-виде без рамки отсечения'));return {'CANCELLED'}
        self._handles=[];self._positions=self._batch=self._shader=None
        self._generation=history.generation;self._obj=ctx.active_object;self._area=ctx.area;self._reg=ctx.region;self._rv=ctx.region_data;self._region_key=self._reg.as_pointer()
        self._mesh_key=self._obj.data.as_pointer();self._matrix=self._obj.matrix_world.copy();self._stamp=self._obj.get('u1cs_seam_stamp',0)
        p=ctx.scene.u1cs_props;self._mode=p.cleanup_mode;self._limit=p.cleanup_area_mm2;self._protect=p.cleanup_protect_pins;self._thin=p.cleanup_protect_thin;self._xray=p.cleanup_xray
        self._allowed=tuple(s['idx'] for s in p.get_active_slots(False));self._face=None;self._plan=None;self._geo=None;self._message='';self._graph=None;self._connection=None
        try:
            ctx.window.cursor_set('WAIT')
            self._graph,self._connection=build(ctx,self._obj)
            if self._mode!='SELECTED':self._update()
            self._handles.append(bpy.types.SpaceView3D.draw_handler_add(self._overlay,(),'WINDOW','POST_VIEW'))
            self._handles.append(bpy.types.SpaceView3D.draw_handler_add(self._hud,(),'WINDOW','POST_PIXEL'))
            self._status(ctx);ctx.window_manager.modal_handler_add(self);self._area.tag_redraw();return {'RUNNING_MODAL'}
        except Exception as exc:
            self.cancel(ctx);self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
        finally:ctx.window.cursor_set('DEFAULT')

    def _update(self):
        if self._mode=='SELECTED' and self._face is None:return
        self._plan=self._graph.plan(self._mode,self._limit,self._protect,self._thin,self._allowed,self._face)
        ids=np.flatnonzero(self._plan['changed']);self._batch=self._shader=None;self._positions=None
        if len(ids):
            if self._geo is None:self._geo=l._tri_geometry(self._obj.data)
            # Bound preview GPU memory (actual commit always applies ALL faces).
            stride=max(1,int(math.ceil(len(ids)/350000)))
            self._positions=l._preview_positions(self._geo,ids[::stride]);self._tint=(.04,1.,.85,.75 if not self._xray else .48)

    def _status(self,ctx):
        title='Очистка · '+('ЛКМ по сегменту' if self._mode=='SELECTED' and self._face is None else f'{self._limit:.3f} мм²')
        if self._plan is not None:
            d=self._plan;title+=f" · {d['regions']} островков · {d['faces']:,} граней"
            if self._mode=='SELECTED':title+=f" · T{self._graph.tools[self._face]}"
            if d['blocked']:title+=f" · закрепл. {d['blocked']}"
            elif d['thin_blocked']:title+=f" · тонкие {d['thin_blocked']}"
        tip='ЛКМ выбрать · ' if self._mode=='SELECTED' else ''
        tip+=f'Колесо порог · P защита {"вкл" if self._protect else "выкл"} · D тонкие {"вкл" if self._thin else "выкл"} · Enter / Esc · Alt+Z'
        self._title=title;self._subtitle=self._message or tip
        if self._plan and not self._plan['faces'] and self._plan['blocked']:self._subtitle='Есть закреплённые островки: P разрешит их очистку · Enter / Esc'
        m.set_active_modal_tool('cleanup',title)
        if ctx.workspace:ctx.workspace.status_text_set(self._subtitle)

    def _overlay(self):l._AreaPaint._overlay(self)
    def _hud(self):
        if not self._active():return
        from . import operators as op
        saved=gpu.state.blend_get(),gpu.state.line_width_get()
        try:op._draw_hud_banner(bpy.context,self._title,self._subtitle)
        finally:gpu.state.line_width_set(saved[1]);gpu.state.blend_set(saved[0])

    def cancel(self,ctx):
        from . import operators as op
        for h in self._handles:
            try:bpy.types.SpaceView3D.draw_handler_remove(h,'WINDOW')
            except (ValueError,ReferenceError):pass
        self._handles.clear();self._positions=self._batch=self._shader=self._geo=self._graph=self._connection=self._plan=None
        m.set_active_modal_tool()
        if ctx.workspace:ctx.workspace.status_text_set(None)
        op._tag_redraw(ctx)

    def modal(self,ctx,event):
        from . import history,operators as op
        try:
            k=event.type;press=event.value=='PRESS'
            if (self._generation!=history.generation or ctx.active_object!=self._obj or ctx.mode!='OBJECT' or ctx.area!=self._area or self._obj.data.as_pointer()!=self._mesh_key or self._obj.get('u1cs_seam_stamp',0)!=self._stamp or self._obj.matrix_world!=self._matrix or len(self._obj.data.polygons)!=len(self._graph.tools) or (press and k in {'ESC','RIGHTMOUSE'})):
                self.cancel(ctx);return {'CANCELLED'}
            self._message=''
            if press and k in {'WHEELUPMOUSE','WHEELDOWNMOUSE'} and (self._mode!='SELECTED' or self._face is not None):
                f=1.08 if event.ctrl else (2. if event.shift else 1.35);self._limit=max(.001,min(100.,self._limit*(f if k=='WHEELUPMOUSE' else 1/f)));self._update()
            elif k in op._NAV_EVENTS:return {'PASS_THROUGH'}
            elif press and k=='LEFTMOUSE' and self._mode=='SELECTED':
                x,y=event.mouse_x-self._reg.x,event.mouse_y-self._reg.y
                if 0<=x<self._reg.width and 0<=y<self._reg.height:
                    # Intentionally pick ONE nearest visible patch, even when
                    # the preview is through-mesh. Never select multiple back faces.
                    hits=l._View(ctx,self._obj,self._rv.perspective_matrix,(self._reg.width,self._reg.height),[(x,y)],False).hits((x,y))
                    if hits:
                        old=self._face;self._face=int(hits[0])
                        try:self._update()
                        except ValueError as exc:self._face=old;self._message=str(exc)
            elif press and k=='P':self._protect=not self._protect;self._update()
            elif press and k=='D':self._thin=not self._thin;self._update()
            elif press and k=='Z' and event.alt:self._xray=not self._xray;self._update()
            elif press and k=='Z' and (event.ctrl or event.oskey):self.cancel(ctx);return {'CANCELLED'}
            elif press and k in l._ENTER:
                if self._plan is None or not self._plan['faces']:
                    self._message='Нет островков для изменения. Увеличьте порог или выберите сегмент.'
                else:
                    allowed=tuple(s['idx'] for s in ctx.scene.u1cs_props.get_active_slots(False))
                    if allowed!=self._allowed:raise ValueError('Палитра изменилась. Запустите очистку заново')
                    ctx.window.cursor_set('WAIT')
                    try:n=commit(ctx,self._obj,self._graph,self._connection,self._plan)
                    finally:ctx.window.cursor_set('DEFAULT')
                    count=self._plan['regions'];p=ctx.scene.u1cs_props;p.cleanup_area_mm2=self._limit;p.cleanup_protect_pins=self._protect;p.cleanup_protect_thin=self._thin;p.cleanup_xray=self._xray
                    self.cancel(ctx);msg=f'Очистка: {count} островков · {n:,} граней';self.report({'INFO'},tr(msg));op._notify_ui(msg);return {'FINISHED'}
            elif k in {'MOUSEMOVE','INBETWEEN_MOUSEMOVE'}:return {'PASS_THROUGH'}
            self._status(ctx);self._area.tag_redraw();return {'RUNNING_MODAL'}
        except Exception as exc:
            self.cancel(ctx);self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
