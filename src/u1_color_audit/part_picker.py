# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive shape and semantic selection. No edits until confirmation."""

from .i18n import tr, english, items, prop_text, op_text
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import numpy as np
import bpy
import gpu
from . import mesh_engine as m, lasso_paint as l, quick_paint as q, prefs, presets
from .part_geometry import PartMesh

PROMPTS={"FACE":"human face","HAIR":"hair","HAND":"hand","ARM":"arm","LEG":"leg",
         "DRESS":"dress","CLOTHES":"clothing","SHIRT":"shirt","SHOES":"shoe",
         "HAT":"hat","TEXT":"lettering"}
MODES={"RELIEF":"Рельеф","SHAPE":"По стыкам","ISLAND":"Остров","AI":"SAM 3"}
_RUNNING={'RUNNING_MODAL'}
_JOBS=set()


def ready(ctx):
    return q.ready(ctx) and q.is_workable(ctx.active_object) and q.idle(ctx)


def paths(ctx):
    pref=prefs.get_addon_prefs(ctx)
    root=Path.home()/"U1-SAM3"
    python=getattr(pref,'part_python','').strip()
    model=getattr(pref,'part_model','').strip()
    from .sam3_paths import absolute, selected_model
    exe=absolute(python) if python else root/".venv"/("Scripts/python.exe" if os.name=="nt" else "bin/python")
    if not exe.is_absolute() or not exe.is_file():
        raise ValueError("Нет Python для SAM 3. Откройте настройки дополнения и укажите Python окружения")
    mdl,_=selected_model(model,getattr(pref,'part_checkpoint',''))
    return exe,mdl


class U1CS_OT_part_check(bpy.types.Operator):
    bl_idname="u1cs.part_check"
    bl_label=english("Проверить локальные пути")
    bl_description=english("Проверяет наличие файлов, не загружает модель в память и не скачивает веса")
    def execute(self,ctx):
        try:
            exe,mdl=paths(ctx)
            mode="Native" if mdl.is_file() else "Transformers"
            self.report({'INFO'},tr(f"SAM 3 · {mode} · файлы найдены, проверка CUDA отдельно"))
            return {'FINISHED'}
        except Exception as exc:
            self.report({'WARNING'},tr(str(exc)))
            return {'CANCELLED'}



class Job:
    """Subprocess ownership is never stored in the blend. No shell, no sockets."""
    def __init__(self,exe,mdl,part,view,query,views,conf,queries=None,rgb=None):
        self.proc=None
        self.dir=Path(tempfile.mkdtemp(prefix="u1parts_"))
        try:
            own=np.arange(part.n,dtype=np.int32) if part.owner is None else part.owner
            xyz=part.xyz@np.asarray(view,dtype=np.float64)[:3,:3].T
            data=dict(xyz=xyz,tri=part.tri,owner=own)
            if rgb is not None:data["rgb"]=rgb
            np.savez(self.dir/"input.npz",**data)
            task=dict(n=part.n,query=query,views=int(views),confidence=float(conf))
            if queries is not None:task["queries"]=list(queries)
            (self.dir/"task.json").write_text(json.dumps(task),encoding="utf-8")
            env=os.environ.copy()
            for k in ("PYTHONPATH","PYTHONHOME","PYTHONSTARTUP","PYTHONUSERBASE"):env.pop(k,None)
            env.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1")
            args=[str(exe),"-I",str(Path(__file__).with_name("sam3_local.py")),str(self.dir),str(mdl)]
            with (self.dir/"worker.log").open("wb") as stream:
                self.proc=subprocess.Popen(args,cwd=str(self.dir),env=env,stdin=subprocess.DEVNULL,
                     stdout=stream,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            _JOBS.add(self)
        except Exception:
            self.close()
            raise
    def status(self):
        try:return (self.dir/"progress.txt").read_text(encoding="utf-8")[:80] or "Подготовка"
        except (OSError,UnicodeError):return "Запуск локальной модели"
    def result(self):
        if self.proc.poll() is None:return None
        if self.proc.returncode:
            path=self.dir/"error.txt"
            if not path.exists():path=self.dir/"worker.log"
            text=path.read_text(encoding="utf-8",errors="replace").strip()
            raise ValueError("SAM 3 · "+(text[-240:] or "Процесс остановлен. Проверьте установку и память GPU"))
        with np.load(self.dir/"result.npz",allow_pickle=False) as data:
            return data["score"],data["seen"]
    def close(self):
        _JOBS.discard(self)
        proc=self.proc
        self.proc=None
        if proc and proc.poll() is None:
            try:proc.terminate();proc.wait(timeout=1.)
            except (OSError,subprocess.TimeoutExpired):
                try:proc.kill();proc.wait(timeout=1.)
                except (OSError,subprocess.TimeoutExpired):pass
        shutil.rmtree(self.dir,ignore_errors=True)


def stop_jobs():
    for job in list(_JOBS):job.close()


class U1CS_OT_part_query(bpy.types.Operator):
    bl_idname="u1cs.part_query"
    bl_label=english("Что найти на модели")
    query:bpy.props.StringProperty(name=english("По-английски"),maxlen=120,default="jacket sleeve")
    def invoke(self,ctx,event):
        self.query=ctx.scene.u1cs_props.part_custom
        return ctx.window_manager.invoke_props_dialog(self,width=360)
    def draw(self,ctx):
        self.layout.prop(self,"query", text=prop_text(self,"query"))
        self.layout.label(text=tr("Например, jacket sleeve, belt или backpack"))
    def execute(self,ctx):
        if not self.query.strip():return {'CANCELLED'}
        ctx.scene.u1cs_props.part_custom=self.query.strip()
        ctx.scene.u1cs_props.part_prompt='CUSTOM'
        return {'FINISHED'}


class U1CS_OT_part_pick(bpy.types.Operator):
    bl_idname="u1cs.part_pick"
    bl_label=english("Выбрать деталь целиком")
    bl_description=english("Выбрать детали по форме или локальной маске SAM 3 и назначить им одну голову")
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
        self._mode=p.part_mode
        self._gate=p.part_vote
        self._tol=p.part_tolerance_mm
        self._angle=p.part_concavity_deg
        self._msg=""
        self._swatches=[(i,presets.linear_rgb_to_srgb(p.get_slot(i)['color'])) for i in range(1,5)]
        try:
            self._target=q.target(p)
            if self._mode=='AI':
                exe,mdl=paths(ctx)
                query=PROMPTS.get(p.part_prompt,p.part_custom).strip()
                if not query:raise ValueError("Введите короткий запрос на английском")
            ctx.window.cursor_set("WAIT")
            self._part=PartMesh(self._obj,ctx.scene)
            if self._mode=='ISLAND':self._groups=self._part.islands()
            if self._mode=='SHAPE':self._groups=self._part.shapes(self._angle)
            if self._mode=='AI':
                self._job=Job(exe,mdl,self._part,self._rv.view_matrix,query,p.part_views,p.part_confidence)
                self._timer=ctx.window_manager.event_timer_add(.3,window=ctx.window)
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
        if self._job:info=self._job.status()+" · Esc остановить"
        elif self._groups is None:info="ЛКМ по плоскости рядом с буквами · Esc отменить"
        else:
            info="ЛКМ +/− деталь · 1–4 цвет · Enter принять · Esc отменить"
            if self._mode=='AI':info=f"Порог {self._gate:.2f} [ / ] · "+info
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

    def _ai_groups(self):
        self._groups=self._part.from_scores(*self._scores,self._gate)
        self._changes.clear()
        self._chosen=set(map(int,np.unique(self._groups[self._groups>=0])))
        if not self._chosen:self._msg="Нет совпадений · [ снизить порог · Esc выйти"

    def _close_job(self,ctx):
        if self._job is not None:self._job.close();self._job=None
        if self._timer is not None:
            try:ctx.window_manager.event_timer_remove(self._timer)
            except (RuntimeError,ReferenceError):pass
            self._timer=None

    def cancel(self,ctx):
        self._close_job(ctx)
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
        if self._job:
            if key=='TIMER':
                result=self._job.result()
                if result is not None:
                    self._close_job(ctx);self._scores=result
                    self._ai_groups()
                self._refresh(ctx)
            return _RUNNING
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
        elif key in ("LEFT_BRACKET","RIGHT_BRACKET") and self._scores is not None:
            self._gate=float(np.clip(self._gate+(.05 if key=="RIGHT_BRACKET" else -.05),.10,.95))
            self._ai_groups()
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


CLASSES=(U1CS_OT_part_check,U1CS_OT_part_query,U1CS_OT_part_pick)
