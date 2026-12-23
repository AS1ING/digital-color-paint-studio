# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive detail lasso; preview is read-only until one explicit commit."""
import numpy as np
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector
from .i18n import tr, english
from . import mesh_engine as m, lasso_paint as l, quick_paint as q, presets
from .relief_lasso import U1CS_OT_relief_lasso as Relief
from .detail_geometry import DetailGraph, EMPTY
from .lasso_shapes import distance, has_area, dashes

_RUN={'RUNNING_MODAL'}

def view_surface(view,graph,ids):
    """First-hit depth on the actual mesh, not a projection through the badge."""
    visible=np.zeros(len(ids),bool)
    gap=np.full(len(ids),np.inf,np.float32)
    facing=np.zeros(len(ids),np.float32)
    cast=view.mesh.ray_cast
    for start in range(0,len(ids),16384):
        part=ids[start:start+16384];sl=slice(start,start+len(part))
        pts=graph.centers[part].astype(np.float64)
        clip=l._transform(pts,view.clip)
        near=l._unproject(view.inv,clip[:,:2]/clip[:,3:4],-1.)
        delta=pts-near;length=np.maximum(np.linalg.norm(delta,axis=1),1e-14)
        direction=delta/length[:,None]
        origins=pts-direction*np.minimum(view.span,length)[:,None]
        dirs=direction@graph.transform.T
        dirs/=np.maximum(np.linalg.norm(dirs,axis=1),1e-15)[:,None]
        facing[sl]=-np.einsum('ij,ij->i',graph.norm[part],dirs)
        for i,(o,d,face) in enumerate(zip(origins,direction,part)):
            ok,hit,_,idx=cast(Vector(o),Vector(d))
            if ok:
                visible[start+i]=idx==int(face)
                gap[start+i]=np.linalg.norm(graph.transform@(pts[i]-np.asarray(hit)))
        if view.blockers:
            possible=np.flatnonzero(visible[sl] | ((facing[sl]>=-.42)&(gap[sl]<=1.)))
            if len(possible):
                allowed=view._unblocked(near[possible],pts[possible])
                bad=start+possible[~allowed];visible[bad]=False;gap[bad]=np.inf
    return visible,facing,gap

class DetailContour:
    """Independent click/drag input for one mixed open screen-space contour."""
    def __init__(self):
        self.points=[];self.steps=[];self.press=None;self.drag=False;self.hover=None

    @property
    def active(self):
        return bool(self.points) or self.press is not None

    def begin(self,xy):
        if self.press is None:
            self.press=xy;self.drag=False;self.hover=xy

    def _append(self,xy,spacing=0.):
        if not self.points or distance(self.points[-1],xy)>max(spacing,1.e-6):
            self.points.append(xy)

    def move(self,xy):
        self.hover=xy
        if self.press is None:return
        if not self.drag:
            if distance(self.press,xy)<4.:return
            self.steps.append(len(self.points));self._append(self.press);self.drag=True
        self._append(xy,1.99)

    def valid(self):
        return has_area(self.points) and min(max(p[i] for p in self.points)-min(p[i] for p in self.points) for i in (0,1))>=3.

    def end(self,xy,inside=True):
        if self.press is None:return False
        # A release at a new position is also a drag if intermediate events
        # were coalesced by the window system.
        if inside:self.move(xy)
        close=False
        if self.drag:
            if inside:self._append(xy)
        else:
            at=self.press
            close=bool(self.points and self.valid() and distance(at,self.points[0])<=8.)
            if not close and (not self.points or distance(at,self.points[-1])>1.e-6):
                self.steps.append(len(self.points));self._append(at)
        self.press=None;self.drag=False;self.hover=xy if inside else None
        return close

    def undo(self):
        if self.steps:
            del self.points[self.steps.pop():]
        self.hover=None


class U1CS_OT_detail_lasso(bpy.types.Operator):
    bl_idname="u1cs.detail_lasso"
    bl_label=english("Лассо по детали")
    bl_description=english("Обведите деталь, укажите её и фон; границы определяются геометрией без единого основания")
    bl_options={'UNDO','BLOCKING'}
    _active=l._AreaPaint._active
    _overlay=Relief._overlay
    _view=Relief._view
    poll=classmethod(Relief.poll.__func__)

    def invoke(self,ctx,event):
        from . import history
        if not ctx.region or ctx.region.type!='WINDOW' or not ctx.region_data or ctx.region_data.use_clip_planes:
            self.report({'WARNING'},tr("Откройте обычный 3D-вид без отсечения Alt+B"));return {'CANCELLED'}
        self._obj=ctx.active_object;self._reg=ctx.region;self._rv=ctx.region_data;self._area=ctx.area
        self._region_key=self._reg.as_pointer();self._generation=history.generation
        self._key=self._obj.data.as_pointer();self._matrix=self._obj.matrix_world.copy()
        self._handles=[];self._layers=[];self._graph=None;self._scope=None
        self._positions=self._shader=self._batch=None
        self._selected=EMPTY;self._base=EMPTY;self._field=None;self._offset=0.;self._contour=DetailContour();self._outline=[];self._pos=[];self._neg=[];self._history=[];self._msg=''
        self._xray=False
        p=ctx.scene.u1cs_props
        self._contour_mode=p.detail_contour_mode;self._sens=float(p.detail_sensitivity);self._fill=float(p.detail_fill);self._step=float(p.detail_step_mm);self._walls=bool(p.detail_walls);self._color=bool(p.detail_color);self._auto=bool(p.detail_auto_bg)
        self._swatches=[(i,presets.linear_rgb_to_srgb(p.get_slot(i)['color'])) for i in range(1,5)]
        try:
            self._target=q.target(p);ctx.window.cursor_set('WAIT')
            self._graph=DetailGraph(self._obj,ctx.scene)
            for fn,stage in ((self._overlay,'POST_VIEW'),(self._hud,'POST_PIXEL')):
                self._handles.append(bpy.types.SpaceView3D.draw_handler_add(fn,(),'WINDOW',stage))
            self._refresh(ctx);ctx.window_manager.modal_handler_add(self);return _RUN
        except Exception as exc:
            self.cancel(ctx);self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
        finally:ctx.window.cursor_set('DEFAULT')

    def _refresh(self,ctx):
        self._layers=[]
        if len(self._selected):
            rgb=next(c for i,c in self._swatches if i==self._target)
            self._layers.append([l._preview_positions(self._graph.geo,self._selected),(*rgb[:3],.60 if self._xray else .86),None,None])
        self._title=f"{tr('Лассо по детали')} · T{self._target} · {len(self._selected):,} · {self._offset:+.2f} {tr('мм')}"
        hint=(("Клик — точка · протяжка — штрих · Enter замкнуть" if self._contour_mode=="HYBRID" else "Обведите деталь с небольшим запасом") if self._scope is None else
              "Кликните по детали · Ctrl+ЛКМ фон" if not self._pos else
              "Колесо ± площадь · Shift+ЛКМ добавить · Ctrl+ЛКМ исключить · Enter покрасить")
        self._subtitle=tr(self._msg or hint)+f" · {self._sens:.0f}% / {self._fill:.0f}%"
        m.set_active_modal_tool('detail_lasso',self._title)
        if ctx.workspace:
            status=("Enter или клик по началу — замкнуть · Backspace — убрать последний шаг" if self._scope is None and self._contour_mode=="HYBRID" else
                    "Колесо ± площадь · Alt+колесо чувствительность · Ctrl+колесо заполнение · Shift+колесо зум")
            ctx.workspace.status_text_set(self._subtitle+" · "+tr(status))
        self._area.tag_redraw()

    def _hud(self):
        if not self._active():return
        from . import operators as op
        saved=gpu.state.blend_get(),gpu.state.line_width_get()
        try:
            shader=gpu.shader.from_builtin('UNIFORM_COLOR');shader.bind();gpu.state.blend_set('ALPHA')
            drawing=self._scope is None
            contour=self._contour
            path=contour.points if drawing else self._outline
            if len(path)>1:
                batch=batch_for_shader(shader,'LINE_STRIP',{'pos':path if drawing and self._contour_mode=='HYBRID' else path+[path[0]]})
                for w,c in ((4.,(0.,0.,0.,1.)),(2.,(1.,.73,.14,1.))):
                    gpu.state.line_width_set(w);shader.uniform_float('color',c);batch.draw(shader)
            if drawing and path:
                # The start marker makes the click-to-close target visible.
                x,y=path[0];r=6.
                ring=[(x+r*np.cos(a),y+r*np.sin(a)) for a in np.linspace(0,2*np.pi,25)]
                batch=batch_for_shader(shader,'LINE_STRIP',{'pos':ring})
                gpu.state.line_width_set(2.);shader.uniform_float('color',(1.,.73,.14,1.));batch.draw(shader)
                if self._contour_mode=='HYBRID' and contour.hover is not None and not contour.drag:
                    end=contour.hover
                    if distance(path[-1],end)>1.e-6:
                        batch=batch_for_shader(shader,'LINES',{'pos':dashes(path[-1],end,1.)})
                        shader.uniform_float('color',(1.,.73,.14,.8));batch.draw(shader)
            for ids,tint,plus in ((self._pos,(.20,.85,.35,1.),True),(self._neg,(1.,.25,.25,1.),False)):
                for f in ids:
                    xy=location_3d_to_region_2d(self._reg,self._rv,self._obj.matrix_world@Vector(self._graph.centers[f]))
                    if xy is None:continue
                    x,y=xy
                    circle=[(x+7*np.cos(a),y+7*np.sin(a)) for a in np.linspace(0,2*np.pi,25)]
                    lines=[(x-4,y),(x+4,y)]+([(x,y-4),(x,y+4)] if plus else [])
                    for mode,coords in (('LINE_STRIP',circle),('LINES',lines)):
                        batch=batch_for_shader(shader,mode,{'pos':coords})
                        for w,c in ((4.,(0.,0.,0.,1.)),(2.,tint)):
                            gpu.state.line_width_set(w);shader.uniform_float('color',c);batch.draw(shader)
            op._draw_hud_banner(bpy.context,self._title,self._subtitle,self._swatches,self._target)
        finally:
            gpu.state.blend_set(saved[0]);gpu.state.line_width_set(saved[1])

    def _fit(self):
        # Seeds and fitting settings define a new base mask; preserve the
        # user's offset but invalidate its distance cache.
        self._selected=self._base=EMPTY;self._field=None
        if self._scope is None or not self._pos:return
        self._base=self._scope.select(self._pos,self._neg,self._sens,self._auto,self._color,self._fill)
        if not len(self._base):self._msg="Нет выделения. Добавьте точку внутри детали"
        elif not self._auto and not self._neg:self._msg="Без фона выбраны связанные области. Проверьте границы"
        self._apply_offset()

    def _apply_offset(self):
        if not len(self._base):
            self._selected=EMPTY;return
        if abs(self._offset)<1e-10:
            self._selected=self._base;return
        if self._field is None:
            self._field=self._scope.boundary_offset(self._base,self._neg)
        self._selected=self._field.selection(self._offset)
        if not len(self._selected):
            self._msg="Область сжата до нуля. Колесо вверх — расширить"

    def _remember_fit(self):
        self._history.append(('fit',self._pos.copy(),self._neg.copy(),self._sens,self._fill,self._offset))

    def _wheel(self,event):
        delta=1 if event.type=='WHEELUPMOUSE' else -1
        self._msg=''
        if event.ctrl or event.alt:
            self._remember_fit()
            if event.ctrl:self._fill=float(np.clip(self._fill+5*delta,0,100))
            else:self._sens=float(np.clip(self._sens+5*delta,0,100))
            self._fit()
        elif len(self._base):
            self._history.append(('offset',self._offset))
            self._offset=round(float(np.clip(self._offset+delta*self._step,-20.,20.)),6)
            self._apply_offset()

    def _undo_step(self):
        if not self._history:
            self._reset();return
        item=self._history.pop();self._msg=''
        if item[0]=='offset':
            self._offset=item[1];self._apply_offset()
        else:
            _,self._pos,self._neg,self._sens,self._fill,self._offset=item
            self._fit()

    def _reset(self):
        self._scope=None;self._selected=self._base=EMPTY;self._field=None;self._offset=0.;self._contour=DetailContour();self._outline=[];self._pos=[];self._neg=[];self._history=[];self._msg=''

    def cancel(self,ctx):
        for h in self._handles:
            try:bpy.types.SpaceView3D.draw_handler_remove(h,'WINDOW')
            except (ValueError,ReferenceError):pass
        self._handles=[];self._layers=[];self._positions=self._batch=self._shader=None
        self._graph=self._scope=self._selected=self._base=self._field=None
        m.set_active_modal_tool()
        if ctx.workspace:ctx.workspace.status_text_set(None)
        if ctx.area:ctx.area.tag_redraw()

    def modal(self,ctx,event):
        try:return self._event(ctx,event)
        except Exception as exc:
            self.cancel(ctx);self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

    def _point(self,ctx,xy,negative):
        face=self._view(ctx,[xy]).sample(xy)
        if face<0 or self._scope is None:
            self._msg="Укажите видимую грань внутри контура";return
        ix=np.searchsorted(self._scope.ids,face)
        if ix>=self._scope.n or self._scope.ids[ix]!=face:
            self._msg="Точка вне контура. R — новый контур";return
        self._remember_fit()
        add,remove=(self._neg,self._pos) if negative else (self._pos,self._neg)
        if face in remove:remove.remove(face)
        if face not in add:add.append(face)
        self._fit()

    def _close_contour(self,ctx):
        contour=self._contour
        if not contour.valid():
            if self._contour_mode=='FREE':self._contour=DetailContour()
            self._msg="Нужен контур из трёх неколлинеарных точек";self._refresh(ctx);return
        path=list(contour.points)
        ctx.window.cursor_set('WAIT')
        try:
            view=self._view(ctx,path)
            ids=np.sort(view.candidates(self._graph.centers,path))
            if not len(ids):
                self._reset();self._msg="Нет граней в контуре";self._refresh(ctx);return
            visible,facing,gap=view_surface(view,self._graph,ids)
            scope=self._graph.scope(ids,visible,facing,gap,self._walls)
            if not scope.n:
                self._reset();self._msg="Нет видимых граней в контуре";self._refresh(ctx);return
            self._scope=scope;self._outline=path;self._contour=DetailContour();self._msg=''
            self._refresh(ctx)
        finally:ctx.window.cursor_set('DEFAULT')

    def _event(self,ctx,event):
        from . import history,operators as op
        key=event.type;press=event.value=='PRESS'
        if (self._generation!=history.generation or ctx.active_object!=self._obj or ctx.area!=self._area or ctx.mode!='OBJECT'
                or self._key!=self._obj.data.as_pointer() or len(self._obj.data.polygons)!=self._graph.n
                or self._obj.matrix_world!=self._matrix or (press and key in {'ESC','RIGHTMOUSE'})):
            self.cancel(ctx);return {'CANCELLED'}
        xy=(event.mouse_x-self._reg.x,event.mouse_y-self._reg.y)
        left,right,bottom,top=q._view_bounds(ctx,self._reg)
        inside=left<=event.mouse_x<right and bottom<=event.mouse_y<top
        # Keep the projection fixed while a mixed outline is being built.
        if self._scope is None and self._contour.active and key in op._NAV_EVENTS:
            return _RUN
        if key in {'WHEELUPMOUSE','WHEELDOWNMOUSE'} and not event.shift:
            # Before a painted preview exists, the ordinary wheel zooms.
            # Once fitted (even if eroded to empty) it offsets the boundary.
            if not (event.ctrl or event.alt or len(self._base)):
                self._outline=[];self._area.tag_redraw();return {'PASS_THROUGH'}
            if press:
                ctx.window.cursor_set('WAIT')
                try:self._wheel(event);self._refresh(ctx)
                finally:ctx.window.cursor_set('DEFAULT')
            return _RUN
        if key in op._NAV_EVENTS:
            self._outline=[];self._area.tag_redraw();return {'PASS_THROUGH'}
        if self._scope is None:
            contour=self._contour
            if key in {'MOUSEMOVE','INBETWEEN_MOUSEMOVE'}:
                if inside:contour.move(xy)
                else:contour.hover=None
                if contour.active:self._area.tag_redraw()
                return _RUN
            if key=='LEFTMOUSE':
                if event.value in {'PRESS','DOUBLE_CLICK'} and inside:
                    contour.begin(xy);self._area.tag_redraw()
                elif event.value=='RELEASE' and contour.press is not None:
                    close=contour.end(xy,inside)
                    if close or self._contour_mode=='FREE':self._close_contour(ctx)
                    else:self._msg='';self._refresh(ctx)
                return _RUN
            if contour.press is not None:return _RUN
        if not press or getattr(event,'is_repeat',False):return _RUN
        if key in l._ENTER:
            if self._scope is None:
                self._close_contour(ctx);return _RUN
            if not len(self._selected):
                if not self._msg:self._msg="Нет выделения. Добавьте точку внутри детали"
                self._refresh(ctx);return _RUN
            ctx.window.cursor_set('WAIT')
            try:
                count=l._commit(ctx,self._obj,self._selected,self._target)
                p=ctx.scene.u1cs_props;p.edit_active_toolhead=str(self._target);p.detail_sensitivity=self._sens;p.detail_fill=self._fill
            except (ValueError,RuntimeError,MemoryError) as exc:
                self._msg=str(exc);self.report({'WARNING'},tr(self._msg));self._refresh(ctx);return _RUN
            finally:ctx.window.cursor_set('DEFAULT')
            self.cancel(ctx);msg=f"{tr('Лассо по детали')} · T{self._target} · {count:,}"
            self.report({'INFO'},msg);op._notify_ui(msg);return {'FINISHED'}
        self._msg=''
        if key in l._NUMBERS:
            t=l._NUMBERS[key]
            if t in {s['idx'] for s in ctx.scene.u1cs_props.get_active_slots(False)}:self._target=t
            else:self._msg=f"Голова T{t} недоступна"
        elif key=='Z' and event.alt:self._xray=not self._xray
        elif key=='R':self._reset()
        elif key=='O' and len(self._base):
            self._history.append(('offset',self._offset));self._offset=0.;self._apply_offset()
        elif key=='Z' and (event.ctrl or event.oskey) or key=='BACK_SPACE':
            if self._scope is None:self._contour.undo()
            else:self._undo_step()
        elif key=='LEFTMOUSE' and inside:
            ctx.window.cursor_set('WAIT')
            try:self._point(ctx,xy,event.ctrl)
            finally:ctx.window.cursor_set('DEFAULT')
        else:return _RUN
        self._refresh(ctx);return _RUN

CLASSES=(U1CS_OT_detail_lasso,)
