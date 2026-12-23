# SPDX-License-Identifier: GPL-3.0-or-later
"""Base-sampled relief lasso, transactional material assignment on Enter."""
import numpy as np
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from .i18n import tr, english
from . import mesh_engine as m, lasso_paint as l, quick_paint as q, presets
from .relief_geometry import ReliefGraph, _NAMES

_RUN={'RUNNING_MODAL'}

def perimeter_points(path,count=64):
    pts=np.asarray(path,np.float64)
    if len(pts)<3:return pts
    a=pts;b=np.roll(pts,-1,axis=0);length=np.linalg.norm(b-a,axis=1)
    ends=np.cumsum(length)
    if ends[-1]<1e-8:return pts[:1]
    d=(np.arange(count)+.5)*ends[-1]/count
    ix=np.searchsorted(ends,d,side='right')
    t=(d-(ends-length)[ix])/np.maximum(length[ix],1e-12)
    return a[ix]+(b[ix]-a[ix])*t[:,None]

class U1CS_OT_relief_lasso(bpy.types.Operator):
    bl_idname="u1cs.relief_lasso"
    bl_label=english("Лассо по рельефу")
    bl_description=english("Укажите основание и обведите выступающие детали вместе с боковыми стенками")
    bl_options={'UNDO','BLOCKING'}
    _active=l._AreaPaint._active

    @classmethod
    def poll(cls,ctx):
        return q.ready(ctx) and q.is_workable(ctx.active_object) and q.idle(ctx) and ctx.area and ctx.area.type=='VIEW_3D'

    def invoke(self,ctx,event):
        from . import history
        if not ctx.region or ctx.region.type!='WINDOW' or not ctx.region_data or ctx.region_data.use_clip_planes:
            self.report({'WARNING'},tr("Откройте обычный 3D-вид без отсечения Alt+B"));return {'CANCELLED'}
        self._obj=ctx.active_object;self._reg=ctx.region;self._rv=ctx.region_data;self._area=ctx.area
        self._region_key=self._reg.as_pointer();self._generation=history.generation
        self._key=self._obj.data.as_pointer();self._matrix=self._obj.matrix_world.copy()
        self._handles=[];self._graph=None;self._layers=[];self._positions=self._shader=self._batch=None
        self._selected=np.empty(0,np.int32);self._scope=None;self._samples=[];self._anchors=[]
        self._path=[];self._drawing=False;self._outline=[];self._base=None;self._msg=''
        p=ctx.scene.u1cs_props
        self._mode=p.relief_base_mode;self._tol=float(p.relief_base_tol);self._max=float(p.relief_max_height)
        self._snap=bool(p.relief_snap);self._walls=bool(p.relief_walls);self._preview=bool(p.relief_preview)
        # Through-selection is intrinsic to this tool; X-ray only affects the preview.
        self._xray=False
        self._swatches=[(i,presets.linear_rgb_to_srgb(p.get_slot(i)['color'])) for i in range(1,5)]
        try:
            self._target=q.target(p)
            ctx.window.cursor_set('WAIT')
            self._graph=ReliefGraph(self._obj,ctx.scene)
            for fn,stage in ((self._overlay,'POST_VIEW'),(self._hud,'POST_PIXEL')):
                self._handles.append(bpy.types.SpaceView3D.draw_handler_add(fn,(),'WINDOW',stage))
            self._refresh(ctx)
            ctx.window_manager.modal_handler_add(self)
            return _RUN
        except Exception as exc:
            self.cancel(ctx);self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
        finally:ctx.window.cursor_set('DEFAULT')

    def _status(self,ctx):
        self._title=f"{tr('Лассо по рельефу')} · T{self._target} · {len(self._selected):,}"
        if not self._anchors:hint="ЛКМ по основанию рядом с выступом"
        elif self._scope is None:hint="Обведите выступы ЛКМ · Shift+ЛКМ добавить опору"
        else:hint="Enter покрасить · Колесо допуск · R новый контур · B основание"
        self._subtitle=tr(self._msg or hint)+f" · {self._tol:.3f} {tr('мм')}"
        if self._base is not None:
            self._subtitle+=f" · {tr(_NAMES[self._base.method])} {self._base.support}/{self._base.total}"
        m.set_active_modal_tool('relief_lasso',self._title)
        if ctx.workspace:
            ctx.workspace.status_text_set(self._subtitle+" · "+tr("Ctrl+колесо высота · Alt+Z просмотр насквозь · Esc отменить"))
        self._area.tag_redraw()

    def _refresh(self,ctx):
        self._layers=[]
        if self._preview and len(self._selected):
            self._layers.append([l._preview_positions(self._graph.geo,self._selected),(.12,.85,1.,.72 if not self._xray else .35),None,None])
        if self._anchors:
            self._layers.append([l._preview_positions(self._graph.geo,np.asarray(self._anchors,np.int32)),(1.,.63,.12,.95),None,None])
        self._status(ctx)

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
            path=self._path if self._drawing else self._outline
            if len(path)>1:
                pts=path+[path[0]]
                shader=gpu.shader.from_builtin('UNIFORM_COLOR');batch=batch_for_shader(shader,'LINE_STRIP',{'pos':pts})
                shader.bind();gpu.state.blend_set('ALPHA')
                for w,c in ((4.,(0.,0.,0.,1.)),(2.,(1.,.73,.14,1.))):
                    gpu.state.line_width_set(w);shader.uniform_float('color',c);batch.draw(shader)
            op._draw_hud_banner(bpy.context,self._title,self._subtitle,self._swatches,self._target)
        finally:
            gpu.state.blend_set(saved[0]);gpu.state.line_width_set(saved[1])

    def _view(self,ctx,path):
        return l._View(ctx,self._obj,self._rv.perspective_matrix,(self._reg.width,self._reg.height),path,False)
    def _fit(self,ctx):
        self._selected=np.empty(0,np.int32);self._base=None;self._msg=''
        if self._scope is None or not self._anchors:return
        try:
            self._base=self._graph.surface(self._anchors,self._samples,self._mode,self._tol)
            self._selected=self._graph.select_relief(self._scope,self._base,self._tol,self._max,self._snap,self._walls,self._anchors)
            if not len(self._selected):self._msg="Нет выступов в контуре. Измените допуск или выберите другое основание"
        except (ValueError,np.linalg.LinAlgError) as exc:self._msg=str(exc)
    def _reset_outline(self):
        self._scope=None;self._samples=[];self._outline=[];self._path=[];self._drawing=False
        self._selected=np.empty(0,np.int32);self._base=None
    def cancel(self,ctx):
        for h in self._handles:
            try:bpy.types.SpaceView3D.draw_handler_remove(h,'WINDOW')
            except (ValueError,ReferenceError):pass
        self._handles=[];self._layers=[];self._positions=self._batch=self._shader=None
        self._graph=self._scope=self._selected=self._base=None
        m.set_active_modal_tool()
        if ctx.workspace:ctx.workspace.status_text_set(None)
        if ctx.area:ctx.area.tag_redraw()

    def modal(self,ctx,event):
        try:return self._event(ctx,event)
        except Exception as exc:
            self.cancel(ctx);self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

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
        if key in {'WHEELUPMOUSE','WHEELDOWNMOUSE'} and not event.shift:
            if not press or self._drawing:return _RUN
            delta=1 if key=='WHEELUPMOUSE' else -1
            if event.ctrl:self._max=float(np.clip(self._max+delta*.25,.1,50.))
            else:self._tol=float(np.clip(self._tol+delta*.01,.005,2.))
            ctx.window.cursor_set('WAIT')
            try:self._fit(ctx);self._refresh(ctx)
            finally:ctx.window.cursor_set('DEFAULT')
            return _RUN
        if key in op._NAV_EVENTS:
            if self._drawing:return _RUN
            self._outline=[];self._area.tag_redraw();return {'PASS_THROUGH'}
        if key=='MOUSEMOVE' and self._drawing:
            if inside and (not self._path or np.linalg.norm(np.asarray(xy)-self._path[-1])>=2):
                self._path.append(xy);self._area.tag_redraw()
            return _RUN
        if self._drawing and key=='LEFTMOUSE' and event.value=='RELEASE':
            self._drawing=False
            if inside:self._path.append(xy)
            if len(self._path)<3 or np.ptp(np.asarray(self._path),axis=0).min()<3:
                self._path=[];self._msg="Обведите область целиком";self._refresh(ctx);return _RUN
            ctx.window.cursor_set('WAIT')
            try:
                view=self._view(ctx,self._path)
                self._scope=np.sort(view.candidates(self._graph.centers,self._path))
                # Sample the contour on the visible surface, not all rays through
                # the medallion. The user can add explicit anchors if needed.
                self._samples=sorted(set(int(f) for f in (view.sample(x) for x in perimeter_points(self._path)) if 0<=f<self._graph.n))
                self._outline=list(self._path);self._path=[]
                self._fit(ctx);self._refresh(ctx)
            finally:ctx.window.cursor_set('DEFAULT')
            return _RUN
        if self._drawing or not press or getattr(event,'is_repeat',False):return _RUN
        if key not in l._ENTER:self._msg=''
        if key in l._NUMBERS:
            t=l._NUMBERS[key]
            if t in {s['idx'] for s in ctx.scene.u1cs_props.get_active_slots(False)}:self._target=t
            else:self._msg=f"Голова T{t} недоступна"
        elif key=='Z' and event.alt:self._xray=not self._xray
        elif key=='R':self._reset_outline()
        elif key=='B':self._reset_outline();self._anchors=[]
        elif key=='Z' and (event.ctrl or event.oskey) or key=='BACK_SPACE':
            if self._scope is not None:self._reset_outline()
            elif self._anchors:self._anchors.pop()
        elif key=='LEFTMOUSE' and inside:
            if not self._anchors or event.shift:
                face=self._view(ctx,[xy]).sample(xy)
                if 0<=face<self._graph.n and self._graph.valid[face]:
                    if face not in self._anchors:
                        if len(self._anchors)<12:self._anchors.append(face)
                        else:self._msg="Достаточно опор. B сбросить основание"
                    ctx.window.cursor_set('WAIT')
                    try:self._fit(ctx)
                    finally:ctx.window.cursor_set('DEFAULT')
                else:self._msg="Укажите основание"
            else:
                self._drawing=True;self._path=[xy];return _RUN
        elif key in l._ENTER:
            if self._drawing:return _RUN
            if not len(self._selected):
                if not self._msg:self._msg="Выберите область для заливки"
            else:
                ctx.window.cursor_set('WAIT')
                try:
                    count=l._commit(ctx,self._obj,self._selected,self._target)
                    p=ctx.scene.u1cs_props;p.edit_active_toolhead=str(self._target)
                    p.relief_base_tol=self._tol;p.relief_max_height=self._max
                except (ValueError,RuntimeError,MemoryError) as exc:
                    self._msg=str(exc);self.report({'WARNING'},tr(self._msg));self._refresh(ctx);return _RUN
                finally:ctx.window.cursor_set('DEFAULT')
                self.cancel(ctx);msg=f"{tr('Лассо по рельефу')} · T{self._target} · {count:,}"
                self.report({'INFO'},msg);op._notify_ui(msg);return {'FINISHED'}
        else:return _RUN
        self._refresh(ctx);return _RUN

CLASSES=(U1CS_OT_relief_lasso,)
