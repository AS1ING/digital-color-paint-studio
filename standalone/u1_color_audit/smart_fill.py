# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive geometric fill. Preview/selection never modify the mesh."""
import time
import numpy as np
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from .i18n import tr, english
from . import mesh_engine as m, lasso_paint as l, quick_paint as q, presets
from .smart_fill_geometry import FillGraph

MODES=(('AUTO','Авто','Геометрия, рельеф и опционально исходный цвет'),
       ('ANGLE','По углу','Связанная поверхность до резких перегибов'),
       ('RELIEF','По рельефу','Плоскость выбранной поверхности в пределах допуска высоты'),
       ('COLOR','По цвету','Связанный исходный цвет, допуск ΔE'))
_RUN={'RUNNING_MODAL'}


class U1CS_OT_smart_fill(bpy.types.Operator):
    bl_idname="u1cs.smart_fill"
    bl_label=english("Умная заливка")
    bl_description=english("Выбрать связанную поверхность по геометрическим границам и покрасить после Enter")
    bl_options={'UNDO','BLOCKING'}
    batch_floor:bpy.props.BoolProperty(default=False,options={'HIDDEN'})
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
        self._handles=[];self._timer=None;self._graph=None;self._layers=[]
        self._positions=self._shader=self._batch=None
        self._selected=np.empty(0,np.int32);self._hover=np.empty(0,np.int32)
        self._history=[];self._path=[];self._drawing=False;self._scope_ids=None
        self._cursor=None;self._hover_key=None;self._last_move=0.;self._msg=''
        p=ctx.scene.u1cs_props
        self._mode=p.fill_mode;self._angle=float(p.fill_angle);self._tol=float(p.fill_tolerance)
        self._radius=None if p.fill_scope=='WHOLE' else float(p.fill_radius)
        self._color_tol=float(p.fill_color_tol);self._auto_color=bool(p.fill_auto_color)
        self._xray=bool(p.fill_xray);self._preview=bool(p.fill_hover)
        self._swatches=[(i,presets.linear_rgb_to_srgb(p.get_slot(i)['color'])) for i in range(1,5)]
        try:
            self._target=q.target(p)
            ctx.window.cursor_set('WAIT')
            self._graph=FillGraph(self._obj,ctx.scene,color=not self.batch_floor and (self._mode=='COLOR' or (self._mode=='AUTO' and self._auto_color)))
            for fn,stage in ((self._overlay,'POST_VIEW'),(self._hud,'POST_PIXEL')):
                self._handles.append(bpy.types.SpaceView3D.draw_handler_add(fn,(),'WINDOW',stage))
            self._timer=ctx.window_manager.event_timer_add(.12,window=ctx.window)
            self._status(ctx)
            ctx.window_manager.modal_handler_add(self)
            return _RUN
        except Exception as exc:
            self.cancel(ctx);self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
        finally:ctx.window.cursor_set('DEFAULT')

    def _status(self,ctx):
        label=tr("Заполнить все углубления" if self.batch_floor else dict((k,n) for k,n,_ in MODES)[self._mode])
        self._title=f"{tr('Умная заливка')} · {label} · T{self._target} · {len(self._selected):,}"
        if self.batch_floor and self._scope_ids is None:
            hint="Обведите надпись ЛКМ · Esc отменить"
        elif self.batch_floor:
            hint="Клик по дну углубления · Shift добавить · Ctrl вычесть · R новый контур · Enter"
        else:
            hint="ЛКМ выбрать · Shift добавить · Ctrl вычесть · Колесо порог · Enter · Esc"
        unit=f"ΔE {self._color_tol:.0f}" if self._mode=='COLOR' and not self.batch_floor else f"{self._angle:.0f}° · {self._tol:.3f} {tr('мм')}"
        self._subtitle=tr(self._msg or hint)+' · '+unit+(' · X-Ray' if self._xray else '')
        if self._graph and self._graph.color_source=='HEADS':
            self._subtitle+=' · '+tr("Текущие цвета (нет исходника)")
        m.set_active_modal_tool('smart_fill',self._title)
        if ctx.workspace:ctx.workspace.status_text_set(self._subtitle+' · 1–4 · Alt+Z · Ctrl+Z')
        self._area.tag_redraw()

    def _layer(self,ids,tint):
        return [l._preview_positions(self._graph.geo,ids),tint,None,None] if len(ids) else None

    def _refresh(self,ctx,selection=True):
        if selection:
            color=self._swatches[self._target-1][1]
            self._selected_layer=self._layer(self._selected,(*color[:3],.48 if self._xray else .87))
        # Bright contrasting preview distinct from the committed selection.
        self._hover_layer=self._layer(self._hover,(.12,.85,1.,.32 if self._xray else .67))
        self._layers=[v for v in (getattr(self,'_selected_layer',None),self._hover_layer) if v is not None]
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
            if len(self._path)>1:
                path=self._path+[self._path[0]]
                shader=gpu.shader.from_builtin('UNIFORM_COLOR')
                batch=batch_for_shader(shader,'LINE_STRIP',{'pos':path})
                shader.bind();gpu.state.blend_set('ALPHA')
                for w,c in ((4.,(0.,0.,0.,1.)),(2.,(1.,.73,.14,1.))):
                    gpu.state.line_width_set(w);shader.uniform_float('color',c);batch.draw(shader)
            op._draw_hud_banner(bpy.context,self._title,self._subtitle,self._swatches,self._target)
        finally:
            gpu.state.blend_set(saved[0]);gpu.state.line_width_set(saved[1])

    def _view(self,ctx,xy,xray=False):
        return l._View(ctx,self._obj,self._rv.perspective_matrix,(self._reg.width,self._reg.height),[xy],xray)
    def _pick(self,ctx,xy):
        if self.batch_floor and self._scope_ids is None:return np.empty(0,np.int32)
        # One visible seed, even with X-Ray. X-Ray allows linked hidden faces,
        # not painting arbitrary disconnected shells behind the model.
        v=self._view(ctx,xy,self._xray)
        seed=v.sample(xy)
        if seed<0 or seed>=self._graph.n:
            self._hover_key=None;return np.empty(0,np.int32)
        key=(seed,self._angle,self._tol,self._color_tol,self._xray)
        if key==self._hover_key:return self._hover
        if self.batch_floor:
            ids=self._graph.select(seed,'RELIEF',self._angle,self._tol,None,ids=self._scope_ids,all_floor=True)
        else:
            ids=self._graph.pick(seed,self._mode,self._angle,self._tol,self._radius,color_tol=self._color_tol,auto_color=self._auto_color)
        self._hover_key=key
        return ids

    def _visible(self,ctx,ids,xy):
        if self._xray or not len(ids):return ids
        # Exact ray visibility only for confirmed picks; GPU depth testing
        # makes hover responsive without millions of ray casts per mouse move.
        v=l._View(ctx,self._obj,self._rv.perspective_matrix,(self._reg.width,self._reg.height),[(0,0),(self._reg.width,self._reg.height)],False)
        chunks=[]
        for start in range(0,len(ids),65536):
            ix=ids[start:start+65536]
            clip=l._transform(self._graph.centers[ix].astype(np.float64),v.clip)
            w=clip[:,3]
            ok=(w>0)&(np.abs(clip[:,:3])<=w[:,None]).all(1)
            if ok.any():chunks.append(v.visible(self._graph.centers,ix[ok]))
        return np.concatenate(chunks) if chunks else np.empty(0,np.int32)

    def _remember(self):
        # Bound undo memory, especially for million-face selections.
        self._history.append(self._selected.copy())
        while len(self._history)>12 or (len(self._history)>1 and sum(a.nbytes for a in self._history)>64*1024*1024):
            self._history.pop(0)
    def _clear_hover(self):
        self._hover=np.empty(0,np.int32);self._hover_key=None

    def cancel(self,ctx):
        if self._timer is not None:
            try:ctx.window_manager.event_timer_remove(self._timer)
            except (ReferenceError,RuntimeError):pass
            self._timer=None
        for h in self._handles:
            try:bpy.types.SpaceView3D.draw_handler_remove(h,'WINDOW')
            except (ValueError,ReferenceError):pass
        self._handles=[];self._layers=[];self._positions=self._batch=self._shader=None
        self._selected_layer=self._hover_layer=None;self._graph=None;self._history=[]
        self._selected=self._hover=self._scope_ids=None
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
        if (self._generation!=history.generation or ctx.active_object!=self._obj or ctx.area!=self._area
                or ctx.mode!='OBJECT' or self._key!=self._obj.data.as_pointer()
                or len(self._obj.data.polygons)!=self._graph.n or self._obj.matrix_world!=self._matrix
                or (press and key in {'ESC','RIGHTMOUSE'})):
            self.cancel(ctx);return {'CANCELLED'}
        xy=(event.mouse_x-self._reg.x,event.mouse_y-self._reg.y)
        left,right,bottom,top=q._view_bounds(ctx,self._reg)
        inside=left<=event.mouse_x<right and bottom<=event.mouse_y<top
        if key in {'WHEELUPMOUSE','WHEELDOWNMOUSE'} and not event.shift:
            if not press:return _RUN
            delta=1 if key=='WHEELUPMOUSE' else -1
            if self._mode=='COLOR' and not self.batch_floor:self._color_tol=float(np.clip(self._color_tol+delta*2,1,100))
            elif event.ctrl and (self.batch_floor or self._mode in ('AUTO','RELIEF')):self._tol=float(np.clip(self._tol+delta*.01,.005,2))
            else:self._angle=float(np.clip(self._angle+delta*5,5,90))
            self._clear_hover();self._cursor=xy if inside else None;self._last_move=time.monotonic();self._refresh(ctx,False);return _RUN
        if key in op._NAV_EVENTS:
            self._clear_hover();self._cursor=None;self._refresh(ctx,False);return {'PASS_THROUGH'}
        if key=='MOUSEMOVE':
            if self._drawing:
                if inside and (not self._path or np.linalg.norm(np.asarray(xy)-self._path[-1])>=2):
                    self._path.append(xy);self._area.tag_redraw()
            else:
                self._cursor=xy if inside else None;self._last_move=time.monotonic()
                if not inside and len(self._hover):self._clear_hover();self._refresh(ctx,False)
            return _RUN
        if key=='TIMER':
            if self._preview and not self._drawing and self._cursor is not None and time.monotonic()-self._last_move>=.14:
                xy=self._cursor;self._cursor=None
                new=self._pick(ctx,xy)
                if new is not self._hover:
                    self._hover=new;self._refresh(ctx,False)
            return _RUN
        if self.batch_floor and self._drawing and key=='LEFTMOUSE' and event.value=='RELEASE':
            self._drawing=False
            if inside:self._path.append(xy)
            if len(self._path)<3 or np.ptp(np.asarray(self._path),axis=0).min()<3:
                self._path=[];self._msg="Обведите область целиком";self._refresh(ctx);return _RUN
            view=l._View(ctx,self._obj,self._rv.perspective_matrix,(self._reg.width,self._reg.height),self._path,self._xray)
            self._scope_ids=np.sort(view.candidates(self._graph.centers,self._path))
            self._path=[];self._msg="" if len(self._scope_ids) else "В контуре нет граней"
            if not len(self._scope_ids):self._scope_ids=None
            self._refresh(ctx);return _RUN
        if not press or getattr(event,'is_repeat',False):return _RUN
        self._msg=''
        if key in l._NUMBERS:
            t=l._NUMBERS[key]
            if t in {s['idx'] for s in ctx.scene.u1cs_props.get_active_slots(False)}:self._target=t
            else:self._msg=f"Голова T{t} недоступна"
        elif key=='Z' and event.alt:
            self._xray=not self._xray;self._clear_hover()
        elif key=='Z' and (event.ctrl or event.oskey) or key=='BACK_SPACE':
            if self._history:self._selected=self._history.pop()
        elif key=='C':
            self._remember();self._selected=np.empty(0,np.int32)
        elif key=='R' and self.batch_floor:
            self._scope_ids=None;self._path=[];self._clear_hover()
        elif key=='LEFTMOUSE' and inside:
            if self.batch_floor and self._scope_ids is None:
                self._drawing=True;self._path=[xy];return _RUN
            ctx.window.cursor_set('WAIT')
            try:
                ids=self._pick(ctx,xy)
                # Cache can only be reused if the preview array was assigned.
                self._hover=ids
                ids=self._visible(ctx,ids,xy)
            finally:ctx.window.cursor_set('DEFAULT')
            if len(ids):
                self._remember()
                if event.ctrl:self._selected=np.setdiff1d(self._selected,ids,assume_unique=True)
                elif event.shift:self._selected=np.union1d(self._selected,ids)
                else:self._selected=ids.copy()
            else:self._msg="Нет подходящей поверхности"
            self._clear_hover()
        elif key in l._ENTER:
            if not len(self._selected):
                self._msg="Выберите область для заливки"
            else:
                ctx.window.cursor_set('WAIT')
                try:
                    count=l._commit(ctx,self._obj,self._selected,self._target)
                    p=ctx.scene.u1cs_props
                    p.edit_active_toolhead=str(self._target);p.fill_angle=self._angle;p.fill_tolerance=self._tol
                    p.fill_color_tol=self._color_tol;p.fill_xray=self._xray
                except (ValueError,RuntimeError,MemoryError) as exc:
                    self._msg=str(exc);self.report({'WARNING'},tr(self._msg));self._refresh(ctx);return _RUN
                finally:ctx.window.cursor_set('DEFAULT')
                self.cancel(ctx);msg=f"{tr('Умная заливка')} · T{self._target} · {count:,}"
                self.report({'INFO'},msg);op._notify_ui(msg);return {'FINISHED'}
        else:return _RUN
        self._refresh(ctx);return _RUN


CLASSES=(U1CS_OT_smart_fill,)
