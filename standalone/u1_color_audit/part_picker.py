# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive shape and semantic selection. No edits until confirmation."""

from .i18n import tr, english, items, prop_text, op_text
import numpy as np
import bpy
import gpu
from . import mesh_engine as m, lasso_paint as l, quick_paint as q, prefs, presets
from .part_geometry import PartMesh

MODES={"RELIEF":"Рельеф","SHAPE":"По стыкам","ISLAND":"Остров"}
_RUNNING={'RUNNING_MODAL'}

def ready(ctx):
    return q.ready(ctx) and q.is_workable(ctx.active_object) and q.idle(ctx)

def stop_jobs():
    pass

class U1CS_OT_part_pick(bpy.types.Operator):
    bl_idname="u1cs.part_pick"
    bl_label=english("Выбрать деталь целиком")
    bl_description=english("Выбрать детали по форме и назначить им одну голову")
    bl_options={'UNDO','BLOCKING'}
    _active=l._AreaPaint._active
    def _overlay(self):
        if not self._active():return
        for layer in self._layers:
            self._positions,self._tint,self._batch,self._shader=layer
            l._AreaPaint._overlay(self)
            layer[2:]=[self._batch,self._shader]
        self._positions=self._batch=self._shader=None

    @classmethod
    def poll(cls,ctx):return ready(ctx)

    def invoke(self,ctx,event):
        from . import history
        if not ctx.region or ctx.region.type!='WINDOW' or not ctx.region_data or ctx.region_data.use_clip_planes:
            self.report({'WARNING'},tr("Откройте обычный 3D-вид без отсечения Alt+B"))
            return {'CANCELLED'}
        self._handles=[];self._timer=self._job=None
        self._positions=self._batch=self._shader=None
        self._obj=ctx.active_object
        self._area=ctx.area;self._reg=ctx.region;self._rv=ctx.region_data
        self._region_key=self._reg.as_pointer()
        self._generation=history.generation
        self._key=self._obj.data.as_pointer()
        self._matrix=self._obj.matrix_world.copy()
        self._chosen=set();self._changes=[];self._layers=[]
        self._groups=None;self._scores=None;self._part=None
        self._xray=False;self._base=None
        p=ctx.scene.u1cs_props
        self._dominant=p.part_dominant
        self._mode=p.part_mode if p.part_mode in MODES else "RELIEF"
        self._tol=p.part_tolerance_mm
        self._angle=p.part_concavity_deg
        self._msg=""
        self._swatches=[(i,presets.linear_rgb_to_srgb(p.get_slot(i)['color'])) for i in range(1,5)]
        try:
            self._target=q.target(p)
            ctx.window.cursor_set("WAIT")
            self._part=PartMesh(self._obj,ctx.scene)
            if self._mode=='ISLAND':self._groups=self._part.islands()
            if self._mode=='SHAPE':self._groups=self._part.shapes(self._angle)
            self._refresh(ctx)
            for fn,stage in ((self._overlay,"POST_VIEW"),(self._hud,"POST_PIXEL")):
                self._handles.append(bpy.types.SpaceView3D.draw_handler_add(fn,(),"WINDOW",stage))
            ctx.window_manager.modal_handler_add(self)
            return _RUNNING
        except Exception as exc:
            self.cancel(ctx)
            self.report({'WARNING'},tr(str(exc)))
            return {'CANCELLED'}
        finally:ctx.window.cursor_set("DEFAULT")

    def _refresh(self,ctx):
        self._positions=self._batch=self._shader=None
        self._layers.clear()
        count=0
        if self._chosen:
            ids=np.flatnonzero(np.isin(self._groups,list(self._chosen)))
            count=len(ids)
            heads=self._part.dominant(self._obj,self._groups)[self._groups[ids]] if self._dominant else None
            for t,rgb in self._swatches:
                if heads is None and t!=self._target:continue
                batch_ids=ids if heads is None else ids[heads==t]
                if not len(batch_ids):continue
                positions=l._preview_positions(self._part.geo,batch_ids)
                self._layers.append([positions,(*rgb[:3],.90 if not self._xray else .37),None,None])
        name="Авто" if self._dominant else f"T{self._target}"
        self._title=f"{MODES[self._mode]} · {name} · {len(self._chosen)} дет. · {count:,} граней"
        if count==self._part.n:self._title+=" · ВСЯ МОДЕЛЬ"
        if self._groups is None:info="ЛКМ по плоскости рядом с буквами · Esc отменить"
        else:
            info="ЛКМ +/− деталь · 1–4 цвет · Enter принять · Esc отменить"
        self._subtitle=self._msg or info
        m.set_active_modal_tool("part",self._title)
        if ctx.workspace:ctx.workspace.status_text_set(self._subtitle+" · A все · C очистить · Ctrl+Z назад")
        self._area.tag_redraw()

    def _hud(self):
        if not self._active():return
        from . import operators as op
        saved=gpu.state.blend_get(),gpu.state.line_width_get()
        try:op._draw_hud_banner(bpy.context,self._title,self._subtitle,self._swatches,0 if self._dominant else self._target)
        finally:
            gpu.state.blend_set(saved[0]);gpu.state.line_width_set(saved[1])

    def cancel(self,ctx):
        for h in self._handles:
            try:bpy.types.SpaceView3D.draw_handler_remove(h,'WINDOW')
            except (ValueError,ReferenceError):pass
        self._handles=[];self._layers.clear()
        self._positions=self._shader=self._batch=self._scores=self._groups=self._part=None
        m.set_active_modal_tool()
        if ctx.workspace:ctx.workspace.status_text_set(None)
        if ctx.area:ctx.area.tag_redraw()

    def modal(self,ctx,event):
        try:return self._event(ctx,event)
        except Exception as exc:
            self.cancel(ctx)
            self.report({'WARNING'},tr(str(exc)))
            return {'CANCELLED'}

    def _event(self,ctx,event):
        from . import history,operators as op
        key=event.type
        press=event.value=='PRESS'
        if (self._generation!=history.generation or ctx.active_object!=self._obj or ctx.area!=self._area
              or ctx.mode!='OBJECT' or self._key!=self._obj.data.as_pointer()
              or self._part.n!=len(self._obj.data.polygons) or self._obj.matrix_world!=self._matrix
              or (press and key in {'ESC','RIGHTMOUSE'})):
            self.cancel(ctx);return {'CANCELLED'}
        if key in op._NAV_EVENTS:return {'PASS_THROUGH'}
        if not press or getattr(event,'is_repeat',False):return _RUNNING
        self._msg=""
        if key in l._NUMBERS:
            t=l._NUMBERS[key]
            if t in {s['idx'] for s in ctx.scene.u1cs_props.get_active_slots(False)}:
                self._target=t;self._dominant=False
            else:self._msg=f"Голова T{t} недоступна"
        elif key=='D':self._dominant=not self._dominant
        elif key=='Z' and event.alt:self._xray=not self._xray
        elif (key=='Z' and (event.ctrl or event.oskey)) or key=='BACK_SPACE':
            if self._changes:self._chosen=self._changes.pop()
            elif self._mode=="RELIEF":
                self._groups=None;self._chosen.clear();self._base=None
        elif key=='LEFTMOUSE':
            xy=(event.mouse_x-self._reg.x,event.mouse_y-self._reg.y)
            if not (0<=xy[0]<self._reg.width and 0<=xy[1]<self._reg.height):return _RUNNING
            view=l._View(ctx,self._obj,self._rv.perspective_matrix,(self._reg.width,self._reg.height),[xy],False)
            face=view.sample(xy)
            if face<0:return _RUNNING
            if self._groups is None:
                self._groups=self._part.relief(face,self._tol)
                self._base=face
                if self._groups.max()<0:
                    self._groups=None;self._msg="Нет выступов. Выберите другое основание или уменьшите допуск"
            else:
                g=int(self._groups[face])
                if g<0:self._msg="Вне найденной области"
                else:
                    self._changes.append(self._chosen.copy())
                    self._chosen.symmetric_difference_update([g])
        elif self._groups is not None and key in ('A','C'):
            self._changes.append(self._chosen.copy())
            self._chosen=set(range(int(self._groups.max())+1)) if key=='A' else set()
        elif key in l._ENTER:
            if not self._chosen:self._msg="Выберите хотя бы одну деталь"
            else:
                ctx.window.cursor_set('WAIT')
                try:
                    n=self._part.assign(ctx,self._obj,self._groups,self._chosen,None if self._dominant else self._target)
                    ctx.scene.u1cs_props.edit_active_toolhead=str(self._target)
                except (ValueError,RuntimeError,MemoryError) as exc:
                    self._msg=str(exc) or "Не удалось окрасить детали"
                    self.report({'WARNING'},tr(self._msg))
                    self._refresh(ctx)
                    return _RUNNING
                finally:ctx.window.cursor_set('DEFAULT')
                self.cancel(ctx)
                fill="по площади" if self._dominant else f"T{self._target}"
                msg=f"Деталей {len(self._chosen)} · {fill} · {n:,} граней"
                op._notify_ui(msg);self.report({'INFO'},tr(msg))
                return {'FINISHED'}
        else:return _RUNNING
        del self._changes[:-16]
        self._refresh(ctx)
        return _RUNNING


CLASSES=(U1CS_OT_part_pick,)
