# -*- coding: utf-8 -*-
# Modified for the UV Color audit build, 2026-12-16. See NOTICE.txt.
"""Операторы Snapmaker U1 Color Studio v2.0 (Подготовка → Сегментация → Редактирование → Экспорт)."""

from .i18n import tr, english, items, prop_text, op_text

import math
import os
import threading
import time
import numpy as np

import bpy
import blf
import gpu
from bpy.props import IntProperty, StringProperty, BoolProperty
from bpy.types import Operator
from gpu_extras.batch import batch_for_shader
from mathutils.bvhtree import BVHTree

from . import (
    export_3mf_u1,
    mesh_engine as me_eng,
    prefs,
    presets,
    progress_state,
    slicer_import,
    slot_editor,
    saved_model,
)

_NAV_EVENTS = {
    'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM',
    'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'WHEELINMOUSE', 'WHEELOUTMOUSE',
    'NUMPAD_1', 'NUMPAD_2', 'NUMPAD_3', 'NUMPAD_4', 'NUMPAD_5',
    'NUMPAD_6', 'NUMPAD_7', 'NUMPAD_8', 'NUMPAD_9', 'NUMPAD_0',
    'NUMPAD_PERIOD', 'NUMPAD_SLASH',
}


def _notify_ui(msg, is_error=False):
    try:
        from . import smart_ui
        smart_ui.push_note(msg, is_error=is_error)
        smart_ui.redraw_all_view3d()
    except Exception:
        pass


def _tag_redraw(context=None):
    try:
        from . import smart_ui
        smart_ui.redraw_all_view3d()
    except Exception:
        pass
    if context and getattr(context, "area", None):
        context.area.tag_redraw()


def _ensure_object_mode(context):
    if context.mode != 'OBJECT':
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except Exception:
            pass


def _get_active_mesh(context):
    obj = context.active_object
    if obj and obj.type == 'MESH' and not me_eng.is_service_obj(obj):
        return obj
    for o in context.selected_objects:
        if o.type == 'MESH' and not me_eng.is_service_obj(o):
            context.view_layer.objects.active = o
            return o
    return None


def _collect_slots_info(u1p):
    return [u1p.get_slot(i) for i in range(1, 5)]


def _collect_printer_cfg(u1p):
    info = presets.NOZZLE_DB.get(u1p.nozzle_diameter, presets.NOZZLE_DB["0.4"])
    return {
        "printer_name": u1p.printer_name or "Snapmaker U1",
        "export_slicer": u1p.export_slicer,
        "bed_x_mm": float(u1p.bed_x_mm),
        "bed_y_mm": float(u1p.bed_y_mm),
        "bed_z_mm": float(u1p.bed_z_mm),
        "nozzle_mm": float(info["dia_mm"]),
        "layer_height_mm": float(u1p.layer_height_mm),
        "line_width_mm": float(u1p.line_width_mm),
    }


def _find_color_source_obj(obj):
    """Если у рабочего дубликата есть исходный объект _ОРИГ с тем же числом граней, читаем текстуру оттуда."""
    orig_name = obj.get("u1cs_orig_name", "")
    if orig_name and orig_name in bpy.data.objects:
        cand = bpy.data.objects[orig_name]
        if cand.type == 'MESH' and len(cand.data.polygons) == len(obj.data.polygons):
            return cand
    return obj


# =====================================================================
# GPU HUD И РЕЙКАСТ ДЛЯ 3D-ИНСТРУМЕНТОВ РЕДАКТИРОВАНИЯ
# =====================================================================

def _hud_rect(x, y, w, h, color):
    if w <= 1 or h <= 1:
        return
    gpu.state.blend_set('ALPHA')
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    batch = batch_for_shader(sh, 'TRI_FAN', {"pos": [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]})
    sh.bind()
    sh.uniform_float("color", color)
    batch.draw(sh)


def _hud_border(x, y, w, h, color, lw=1.4):
    gpu.state.blend_set('ALPHA')
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.line_width_set(lw)
    batch = batch_for_shader(sh, 'LINE_STRIP', {"pos": [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]})
    sh.bind()
    sh.uniform_float("color", color)
    batch.draw(sh)
    gpu.state.line_width_set(1.0)


def _hud_circle(cx, cy, r, color, lw=1.8, segs=40):
    gpu.state.blend_set('ALPHA')
    pts = [(cx + r * math.cos(2.0 * math.pi * i / segs), cy + r * math.sin(2.0 * math.pi * i / segs)) for i in range(segs + 1)]
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.line_width_set(lw)
    batch = batch_for_shader(sh, 'LINE_STRIP', {"pos": pts})
    sh.bind()
    sh.uniform_float("color", color)
    batch.draw(sh)
    gpu.state.line_width_set(1.0)


def _draw_hud_banner(context, title, subtitle, swatches=None, active_slot=0):
    title, subtitle = tr(title), tr(subtitle)
    reg = getattr(context, "region", None)
    if reg is None:
        return
    scale = context.preferences.system.ui_scale or 1.0
    bw = min(reg.width - 40.0, 590.0 * scale)
    from .smart_ui import _trim_text
    if bw < 536.0 * scale:
        swatches = None
    if bw <= 40. * scale:
        return
    title = _trim_text(title, bw-(240. if swatches else 28.)*scale, 12., scale)
    subtitle = _trim_text(subtitle, bw-28.*scale, 10., scale)
    bh = (58.0 if swatches else 46.0) * scale
    bx = (reg.width - bw) * 0.5
    by = 18.0 * scale

    _hud_rect(bx, by, bw, bh, (0.08, 0.09, 0.11, 0.94))
    _hud_border(bx, by, bw, bh, (1.0, 0.58, 0.08, 0.90), lw=1.5)

    gpu.state.blend_set('ALPHA')
    blf.size(0, int(round(12.0 * scale)))
    blf.color(0, 0.96, 0.97, 0.99, 1.0)
    blf.position(0, bx + 14.0 * scale, by + bh - 20.0 * scale, 0)
    blf.draw(0, title)

    blf.size(0, int(round(10.0 * scale)))
    blf.color(0, 0.72, 0.77, 0.85, 1.0)
    blf.position(0, bx + 14.0 * scale, by + 10.0 * scale, 0)
    blf.draw(0, subtitle)

    if swatches:
        sw_w = 48.0 * scale
        sw_h = 18.0 * scale
        gap = 5.0 * scale
        sx = bx + bw - 12.0 * scale - len(swatches) * (sw_w + gap) + gap
        sy = by + bh - 24.0 * scale
        for idx_1, srgb in swatches:
            is_act = (idx_1 == active_slot)
            _hud_rect(sx, sy, sw_w, sw_h, (srgb[0], srgb[1], srgb[2], 1.0))
            _hud_border(sx, sy, sw_w, sw_h, (1.0, 1.0, 1.0, 1.0) if is_act else (0.12, 0.12, 0.14, 0.85), lw=2.3 if is_act else 1.0)
            from .smart_ui import _ink
            tc = _ink(srgb)
            blf.size(0, int(round(10.0 * scale)))
            blf.color(0, *tc)
            blf.position(0, sx + 14.0 * scale, sy + 4.0 * scale, 0)
            blf.draw(0, f"T{idx_1}")
            sx += sw_w + gap


# =====================================================================
# БАЗОВЫЙ АСИНХРОННЫЙ ОПЕРАТОР С ЖИВЫМ ПРОГРЕСС-БАРОМ И ESC
# =====================================================================

class _U1CS_AsyncJobBase(Operator):
    _timer = None
    _thread = None
    _job = None
    _ending = False

    def _run_background(self, job):
        raise NotImplementedError

    def _finish_main_thread(self, context, job):
        raise NotImplementedError

    def _start_async(self, context, title, stage, job):
        if progress_state.PROGRESS["busy"]:
            self.report({'WARNING'}, tr("Дождитесь завершения текущей операции (или нажмите Esc)"))
            return {'CANCELLED'}

        from . import history
        self._generation = history.generation
        if 'obj_name' in job:
            from .preview_view import signature, uid
            target = bpy.data.objects.get(job['obj_name'])
            if target is None or target.type != 'MESH':
                return {'CANCELLED'}
            job['_target'] = (uid(context.scene), context.view_layer.name, signature(target))
        self._job = job
        self._ending = False
        job["error"] = None
        job["cancelled"] = False
        job["result"] = None

        self._token = token = progress_state.start_progress(title, stage)

        # No Blender Operator (RNA) access from the worker or after a history change.
        run_background = type(self)._run_background
        def _worker():
            progress_state.bind(token)
            try:
                job["result"] = run_background(None, job)
            except me_eng.CancelledError:
                job["cancelled"] = True
            except Exception as exc:
                job["error"] = str(exc)
            finally:
                progress_state.unbind()
                progress_state.untrack(threading.current_thread())

        self._thread = threading.Thread(target=_worker, daemon=True)
        progress_state.track(self._thread)
        self._thread.start()

        wm = context.window_manager
        self._timer = wm.event_timer_add(0.05, window=context.window)
        wm.modal_handler_add(self)
        self._update_status(context)
        return {'RUNNING_MODAL'}

    def _update_status(self, context):
        try:
            context.workspace.status_text_set(progress_state.format_status_text())
        except Exception:
            pass
        _tag_redraw(context)

    def _cleanup(self, context):
        if self._timer is not None:
            try:
                context.window_manager.event_timer_remove(self._timer)
            except Exception:
                pass
            self._timer = None
        if not progress_state.stop_progress(self._token):return
        try:
            context.workspace.status_text_set(None)
        except Exception:
            pass
        _tag_redraw(context)

    def modal(self, context, event):
        from . import history
        stale = self._generation != history.generation or not progress_state.current(self._token)
        if stale:
            progress_state.request_cancel(self._token)
            self._cleanup(context)
            return {'CANCELLED'}
        preview = isinstance(self, U1CS_OT_seg_preview_build)
        undo = event.type == 'Z' and (event.ctrl or event.oskey) and not event.shift and not event.alt
        if event.value == 'PRESS' and (event.type == 'ESC' or (preview and undo)):
            if self._ending and preview:
                if not stale:
                    me_eng.cancel_preview(context)
                self._cleanup(context)
                return {'CANCELLED'}
            progress_state.request_cancel(self._token)
            self._update_status(context)
            return {'RUNNING_MODAL'}

        if event.type != 'TIMER':
            return {'PASS_THROUGH'}

        if self._thread is not None and self._thread.is_alive():
            progress_state.ease_progress(ending=False)
            self._update_status(context)
            return {'PASS_THROUGH'}

        job = self._job
        if not stale and not self._ending and '_target' in job:
            from .preview_view import signature, uid
            target = bpy.data.objects.get(job["obj_name"])
            stale = (target is None or target.type != 'MESH' or target.mode != 'OBJECT'
                     or job['_target'] != (uid(context.scene), context.view_layer.name, signature(target)))
        if preview and not stale and not self._ending and '_target' in job:
            stale = saved_model.selected(context) != target
        if stale:
            self._cleanup(context)
            _notify_ui("Сцена изменилась. Расчёт остановлен")
            return {'CANCELLED'}
        if not self._ending:
            if job.get("cancelled") or progress_state.is_cancelled(self._token):
                self._cleanup(context)
                _notify_ui("Операция отменена", is_error=True)
                self.report({'WARNING'}, tr("Операция отменена"))
                return {'CANCELLED'}
            if job.get("error"):
                err = job["error"]
                self._cleanup(context)
                _notify_ui(f"Ошибка: {err}", is_error=True)
                self.report({'ERROR'}, tr(f"Ошибка: {err}"))
                return {'CANCELLED'}

            progress_state.update_progress(0.92, "Применение результата в Blender")
            try:
                self._finish_main_thread(context, job)
            except Exception as exc:
                self._cleanup(context)
                _notify_ui(f"Ошибка: {exc}", is_error=True)
                self.report({'ERROR'}, tr(f"Ошибка: {exc}"))
                return {'CANCELLED'}

            progress_state.update_progress(1.0, "Готово!")
            self._ending = True
            self._update_status(context)
            return {'PASS_THROUGH'}

        if progress_state.ease_progress(ending=True):
            self._cleanup(context)
            return {'FINISHED'}

        self._update_status(context)
        return {'PASS_THROUGH'}

    def cancel(self, context):
        progress_state.request_cancel(self._token)
        self._cleanup(context)


# =====================================================================
# СЛУЖЕБНЫЕ ОПЕРАТОРЫ UI И PREFERENCES
# =====================================================================

class U1CS_OT_open_addon_prefs(Operator):
    bl_idname = "u1cs.open_addon_prefs"
    bl_label = english("Настройки аддона")
    bl_description = english("Открыть настройки Digital Color Paint Studio")

    def execute(self, context):
        try:
            bpy.ops.preferences.addon_show(module=__package__)
        except Exception:
            bpy.ops.screen.userpref_show('INVOKE_DEFAULT')
        return {'FINISHED'}


class U1CS_OT_toggle_card_ui(Operator):
    bl_idname = "u1cs.toggle_card_ui"
    bl_label = english("Переключить Smart Card UI")
    bl_description = english("Переключить между карточкой Smart Card UI и классической панелью Blender")

    def execute(self, context):
        p = prefs.get_addon_prefs(context)
        if p is not None:
            p.classic_panel = not p.classic_panel
            try:
                bpy.ops.wm.save_userpref()
            except Exception:
                pass
        from . import ui_panel
        res = ui_panel.apply_panel_placement(context, raise_other_tabs=True)
        _notify_ui(res)
        return {'FINISHED'}


class U1CS_OT_apply_panel_placement(Operator):
    bl_idname = "u1cs.apply_panel_placement"
    bl_label = english("Применить расположение панели")

    def execute(self, context):
        from . import ui_panel
        res = ui_panel.apply_panel_placement(context, raise_other_tabs=True)
        self.report({'INFO'}, tr(res))
        return {'FINISHED'}


# =====================================================================
# ВКЛАДКА 1: ПОДГОТОВКА (ИМПОРТ ПРОЕКТА СЛАЙСЕРА, ПРЕСЕТЫ, ГОЛОВЫ T1–T4)
# =====================================================================

def _apply_slicer_settings(u1p, data):
    u1p.printer_name = data["printer_name"]
    u1p.bed_x_mm = float(data["bed_x_mm"])
    u1p.bed_y_mm = float(data["bed_y_mm"])
    u1p.bed_z_mm = float(data["bed_z_mm"])
    u1p.nozzle_diameter = data["nozzle_enum"]
    u1p.layer_height_mm = float(data["layer_height_mm"])
    u1p.line_width_mm = float(data["line_width_mm"])
    u1p.slicer_project_file = data["project_file"]
    if data.get("export_slicer"):u1p.export_slicer=data["export_slicer"]
    u1p.slicer_summary = data["summary"]
    u1p.palette_mode = "MATCH_SPOOLS"
    for s in data["slots"]:
        u1p.set_slot(s["idx"], enabled=s["enabled"], color=s["color"],
                     type=s["type"], role=s["role"], name=s["name"],
                     nozzle_c=s["nozzle_c"], bed_c=s["bed_c"], profile=s["orca_profile"], profile_json=s.get("profile_json",""),
                     faces=0, pct=0.0)


class U1CS_OT_import_slicer_project(Operator):
    bl_idname = "u1cs.import_slicer_project"
    bl_label = english("Импорт цветного проекта 3MF")
    bl_description = (english("Импортирует геометрию, палитру и существующую покраску T1–T4. "
                      "Открывает вкладку Покрас без повторной сегментации"))
    bl_options = {'REGISTER', 'UNDO'}

    filepath: StringProperty(subtype='FILE_PATH')
    filter_glob: StringProperty(default="*.3mf", options={'HIDDEN'})
    load_geometry: BoolProperty(name=english("Импортировать модель и цвета"), default=True,
                                description=english("Отключите для загрузки только настроек принтера и катушек"))

    def invoke(self, context, event):
        d = export_3mf_u1.resolve_export_dir(context.scene.u1cs_props)
        if not self.filepath:
            self.filepath = os.path.join(d, "")
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        from . import paint_import
        from .lasso_paint import _stats
        if (context.mode != 'OBJECT' or progress_state.PROGRESS['busy'] or
                me_eng.is_modal_tool_active() or slot_editor.active(context) or me_eng.is_preview_active()):
            self.report({'WARNING'}, tr("Завершите прежнюю операцию и вернитесь в режим объекта"))
            return {'CANCELLED'}
        fp = bpy.path.abspath(self.filepath)
        created = []
        p = context.scene.u1cs_props
        try:
            data = slicer_import.parse_slicer_3mf(fp)
            if self.load_geometry:
                records = paint_import.read_geometry(fp, data['slots'])
                created = paint_import.make_objects(records,context,fp)
            # All geometry and painting data are validated before settings or selection change.
            _apply_slicer_settings(p,data)
            if self.load_geometry:
                for obj in created:
                    context.collection.objects.link(obj)
                for obj in tuple(context.selected_objects):
                    obj.select_set(False)
                act = created[0]
                act.select_set(True)
                context.view_layer.objects.active = act
                p.edit_view_mode = 'TOOLHEADS'
                for obj in created:
                    me_eng.apply_mesh_view_mode(obj,p,context)
                _stats(act, me_eng.read_mesh_toolheads(act),p)
                p.edit_active_toolhead = str(int(records[0]['tools'][0]))
                p.export_lay_back_flat = False
                p.export_drop_to_bed = False
                p.export_center_bed = False
                p.export_mode = 'SNAPMAKER_PAINT'
                p.active_tab = 'EDIT'
                p.seg_status = "3MF · существующая покраска сохранена"
                # Show the selected imported model even when the previous workspace
                # was zoomed in on another object. Never change selection by name.
                if not bpy.app.background and context.screen is not None:
                    try:
                        area = next((a for a in context.screen.areas if a.type=='VIEW_3D'),None)
                        region = next((r for r in area.regions if r.type=='WINDOW'),None) if area else None
                        if region:
                            with context.temp_override(area=area,region=region):
                                bpy.ops.view3d.view_selected(use_all_regions=False)
                    except (RuntimeError, ValueError):
                        pass
                msg = f"3MF: {len(created)} мод. · {sum(len(o.data.polygons) for o in created):,} граней · Покрас"
            else:
                act = _get_active_mesh(context)
                if act is not None and me_eng.has_mesh_segments(act):
                    me_eng.apply_mesh_view_mode(act,p,context)
                    _stats(act, me_eng.read_mesh_toolheads(act),p)
                msg = f"Настройки: {data['project_file']} ({data['active_count']} гол.)"
        except Exception as exc:
            if created:
                paint_import.discard(created)
            msg = str(exc) or "Не удалось импортировать 3MF"
            _notify_ui(msg[:100], is_error=True)
            self.report({'ERROR'}, tr(msg))
            return {'CANCELLED'}
        _notify_ui(msg)
        _tag_redraw(context)
        self.report({'INFO'}, tr(msg))
        return {'FINISHED'}


class U1CS_OT_apply_palette_preset(Operator):
    bl_idname = "u1cs.apply_palette_preset"
    bl_label = english("Применить пресет")
    bl_description = english("Загрузить выбранный пресет цветов, пластиков и ролей в головы T1–T4")
    bl_options = {'REGISTER'}

    def execute(self, context):
        u1p = context.scene.u1cs_props
        pr = presets.PALETTE_PRESETS.get(u1p.palette_preset)
        if not pr:
            return {'CANCELLED'}
        for i, sdata in enumerate(pr["slots"], start=1):
            finfo = presets.FILAMENT_DB.get(sdata["type"], presets.FILAMENT_DB["PLA"])
            u1p.set_slot(
                i,
                enabled=sdata["enabled"],
                color=presets.hex_to_linear_rgb(sdata["hex"]),
                type=sdata["type"],
                role=sdata["role"],
                name=sdata["name"],
                nozzle_c=finfo["nozzle_c"],
                bed_c=finfo["bed_c"],
                profile=finfo["orca_profile"], profile_json="",
            )
        act = _get_active_mesh(context)
        if act is not None and me_eng.has_mesh_segments(act):
            me_eng.apply_mesh_view_mode(act, u1p, context)
        u1p.head_preset_id="builtin:"+u1p.palette_preset
        msg = f"Пресет применён: {pr['label']}"
        _notify_ui(msg)
        self.report({'INFO'}, tr(msg))
        return {'FINISHED'}


class U1CS_OT_edit_slot_popup(Operator):
    # Keep the original operator ID for panel buttons and shortcuts.
    bl_idname = "u1cs.edit_slot_popup"
    bl_label = english("Изменить цвет катушки")
    bl_description = english("Открыть постоянный редактор цвета и настроек катушки в боковой панели")
    bl_options = {'INTERNAL'}

    slot_idx: IntProperty(name=english("Катушка"), default=1, min=1, max=4, options={'SKIP_SAVE'})

    def execute(self, context):
        if not slot_editor.begin(context, self.slot_idx):
            return {'CANCELLED'}
        return {'FINISHED'}


class U1CS_OT_cancel_slot_color(Operator):
    bl_idname = "u1cs.cancel_slot_color"
    bl_label = english("Отмена")
    bl_description = english("Закрыть редактор без изменения цвета и настроек")
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return slot_editor.active(context)

    def execute(self, context):
        slot_editor.close(context)
        return {'FINISHED'}


class U1CS_OT_apply_slot_color(Operator):
    bl_idname = "u1cs.apply_slot_color"
    bl_label = english("Применить цвет катушки")
    bl_description = english("Применить настройки ко всем участкам этой катушки. Границы и номера катушек сохранятся")
    bl_options = {'UNDO', 'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return slot_editor.active(context)

    def execute(self, context):
        d = context.window_manager.u1cs_slot_editor
        if d.hex_error:
            self.report({'WARNING'}, tr("Укажите цвет в виде #RRGGBB"))
            return {'CANCELLED'}
        p = context.scene.u1cs_props
        i = d.slot_idx
        new = slot_editor.values(d)
        old = {key: getattr(p, f't{i}_{key}') for key in new}
        old['color'] = tuple(old['color'])
        old_profile_json = p.get_slot(i)['profile_json']
        changed = {key: value for key, value in new.items() if old[key] != value}
        if not changed:
            slot_editor.close(context)
            return {'FINISHED'}
        try:
            p.set_slot(i, **changed)
            # All U1 copies share the spool material. A colour change requires
            # no remeshing, reassignment, rewriting of pins or segment preview.
            if 'color' in changed or 'type' in changed:
                slot = p.get_slot(i)
                mat = me_eng.get_or_create_u1_material(slot)
                obj = context.active_object
                if obj and obj.type == 'MESH' and me_eng.has_mesh_segments(obj):
                    for other in obj.data.materials:
                        if other and other != mat and other.get('u1cs_toolhead') == i:
                            me_eng.update_u1_material(other, slot)
            if me_eng.is_preview_active():
                if me_eng._PREVIEW['saved'] or me_eng._PREVIEW['keep_tools'] is not None:
                    pass  # The preview reads the palette on draw. Saved assignments never get recomputed.
                elif not p.get_active_slots(False):
                    me_eng.cancel_preview(context)
                elif me_eng._PREVIEW.get("uv_result") is not None:
                    if _uv_options(p) != me_eng._PREVIEW["uv_result"]["options"]:
                        p.seg_status = "Палитра изменилась. Обновите просмотр перед подтверждением"
                else:
                    if 'enabled' in changed or 'role' in changed:
                        me_eng.update_preview_from_hierarchy(context)
                    if 'color' in changed:
                        me_eng._PREVIEW['updated_colors'].pop(i, None)
                        me_eng.get_or_create_u1_material(p.get_slot(i))
        except Exception as exc:
            p.set_slot(i, **{key: old[key] for key in changed}, profile_json=old_profile_json)
            if 'color' in changed or 'type' in changed:
                try:
                    me_eng.get_or_create_u1_material(p.get_slot(i))
                except Exception:
                    pass
            self.report({'WARNING'}, tr(f"Не удалось изменить T{i} · {exc}"))
            return {'CANCELLED'}
        slot_editor.close(context)
        _notify_ui(f"Катушка T{i} · {presets.rgb_to_hex(new['color'])}")
        return {'FINISHED'}


class U1CS_OT_sync_materials(Operator):
    bl_idname = "u1cs.sync_materials"
    bl_label = english("Обновить цвета на модели")
    bl_description = english("Синхронизировать цвета/пластики голов T1–T4 с материалами на модели и обновить проценты")

    def execute(self, context):
        u1p = context.scene.u1cs_props
        for i in range(1, 5):
            me_eng.get_or_create_u1_material(u1p.get_slot(i))
        act = _get_active_mesh(context)
        if act is not None:
            if me_eng.has_mesh_segments(act):
                me_eng.apply_mesh_view_mode(act, u1p, context)
                me_eng.update_slot_stats(act, u1p)
        _notify_ui("Цвета голов T1–T4 синхронизированы")
        return {'FINISHED'}


# =====================================================================
# ВКЛАДКА 2: СЕГМЕНТАЦИЯ (ПРЕДПРОСМОТР + ВЗРЫВ-СХЕМА + ПОДТВЕРЖДЕНИЕ)
# =====================================================================

def _saved_preview(op, context, obj):
    try:
        p = context.scene.u1cs_props
        snapshot = saved_model.read(obj)
        p.seg_explode_amount = 0.
        p.seg_preview_mode = 'TOOLHEADS'
        me_eng.start_preview_session(context, obj, None, None, None, saved=snapshot)
        _notify_ui("Выбрано · " + obj.name)
        return {'FINISHED'}
    except (ValueError, RuntimeError, MemoryError) as err:
        msg = str(err) or "Недостаточно памяти для просмотра"
        _notify_ui(msg, is_error=True)
        op.report({'WARNING'}, tr(msg))
        return {'CANCELLED'}


def _continue_edit(op, context, obj):
    from .lasso_paint import _stats
    try:
        if not saved_model.kind(obj):
            raise ValueError("Выберите модель с разметкой U1")
        if me_eng.is_preview_active():
            view = me_eng._PREVIEW['view']
            if (not view.matches_context(context) or view.source_object() != obj
                    or not me_eng._PREVIEW['saved']):
                raise ValueError("Закройте предыдущий просмотр и выберите нужную модель")
        p = context.scene.u1cs_props
        # Read current attributes again. A viewport snapshot must never overwrite a later edit.
        tools, missing = saved_model.assignments(obj)
        if missing or not me_eng.has_mesh_segments(obj):
            saved_model.repair(obj, saved_model.read(obj))
        else:
            attr = obj.data.attributes[me_eng.SEG_ID_ATTR]
            if attr.domain != 'FACE' or attr.data_type != 'INT' or len(attr.data) != len(tools):
                raise ValueError("Проверьте атрибут сегментов выбранной сетки")
        me_eng.cancel_preview(context)
        p.active_tab = 'EDIT'
        p.seg_status = "Покрас · " + obj.name
        try:
            _stats(obj, tools, p)
        except (MemoryError, RuntimeError, ValueError):
            op.report({'WARNING'}, tr("Не удалось обновить статистику катушек"))
        _notify_ui(p.seg_status)
        return {'FINISHED'}
    except (RuntimeError, ValueError, MemoryError) as err:
        msg = str(err) or "Недостаточно памяти"
        _notify_ui(msg, is_error=True)
        op.report({'WARNING'}, tr(msg))
        return {'CANCELLED'}


class U1CS_OT_resume_edit(Operator):
    bl_idname = "u1cs.resume_edit"
    bl_label = english("Продолжить правку")
    bl_description = english("Открыть выделенную модель для правки. Если разметка потеряна, собрать её из материалов U1 на этой сетке")
    bl_options = {'UNDO', 'INTERNAL'}

    def execute(self, context):
        if (progress_state.PROGRESS['busy'] or me_eng.is_modal_tool_active() or
                slot_editor.active(context) or context.mode != 'OBJECT'):
            self.report({'WARNING'}, tr("Завершите текущую операцию и вернитесь в режим объекта"))
            return {'CANCELLED'}
        obj = saved_model.selected(context, activate=True)
        return _continue_edit(self, context, obj)


class U1CS_OT_seg_preview_build(_U1CS_AsyncJobBase):
    bl_idname = "u1cs.seg_preview_build"
    bl_label = english("Предварительный просмотр")
    bl_description = english("Показать разметку выделенной сетки. Для модели без разметки выполнить первичный анализ")
    bl_options = {'INTERNAL'}
    fresh: BoolProperty(name=english("Новая разбивка"), default=False, options={'SKIP_SAVE', 'HIDDEN'})

    def execute(self, context):
        if progress_state.PROGRESS['busy'] or me_eng.is_modal_tool_active() or slot_editor.active(context):
            self.report({'WARNING'}, tr("Завершите текущую операцию перед просмотром"))
            return {'CANCELLED'}
        _ensure_object_mode(context)
        if me_eng.is_preview_active():
            me_eng.cancel_preview(context)
        obj = saved_model.selected(context, activate=True)
        if obj is None or not len(obj.data.polygons):
            self.report({'WARNING'}, tr("Выделите видимую модель для просмотра"))
            return {'CANCELLED'}

        u1p = context.scene.u1cs_props
        known = saved_model.kind(obj)
        if known and not self.fresh:
            return _saved_preview(self, context, obj)
        if not known and not u1p.get_active_slots(include_support=False):
            self.report({'WARNING'}, tr("Нет активных модельных катушек"))
            return {'CANCELLED'}
        from . import model_workflow as wf
        if any(mod.show_viewport for mod in obj.modifiers) or obj.data.shape_keys:
            self.report({'WARNING'}, tr("Для анализа видимой формы нажмите «Без сегментации → Покрас»: создастся копия с применёнными модификаторами. Затем выберите новую разбивку"))
            return {'CANCELLED'}
        if not known and u1p.seg_method=='UV' and not me_eng.use_uv_path(obj,u1p):
            self.report({'WARNING'},tr("Точная UV требует прямого Image Texture → Base Color. Выберите другой источник или метод"))
            return {'CANCELLED'}
        if not known and me_eng.use_uv_path(obj, u1p):
            return _run_uv(self, context, "PREVIEW")
        t0 = time.time()
        keep_tools = None
        uncolored_head=0
        if known:
            try:
                keep_tools, _ = saved_model.assignments(obj)
            except ValueError as exc:
                self.report({'WARNING'}, tr(str(exc)))
                return {'CANCELLED'}
            palette = np.asarray([u1p.get_slot(i)['color'] for i in range(1,5)], np.float32)
            face_rgb = palette[keep_tools-1]
        else:
            try:
                mode=wf.color_source(obj) if u1p.seg_color_source=='AUTO' else u1p.seg_color_source
                face_rgb,_=me_eng.extract_face_linear_colors(obj,mode)
                if mode=='NONE':
                    uncolored_head=int(u1p.edit_active_toolhead)
                    if uncolored_head not in {slot["idx"] for slot in u1p.get_active_slots(False)}:
                        uncolored_head=u1p.get_active_slots(False)[0]["idx"]
            except (ValueError,RuntimeError,MemoryError) as err:
                self.report({'WARNING'},tr(str(err)));return {'CANCELLED'}
        areas_mm2 = me_eng.compute_mesh_areas_mm2(obj, context.scene)
        me = obj.data
        npoly = len(me.polygons)

        method = u1p.seg_method
        if method in {"AUTO","UV"}:method="SHAPE" if uncolored_head else "HYBRID"
        if uncolored_head and method=="COLOR":method="SHAPE"
        shape_kind = u1p.seg_shape_kind

        # Ветка 1: Чистая техника (CREASES) прямо на оригинальной сетке
        if method == "SHAPE" and shape_kind == "CREASES":
            nloop, nedge = len(me.loops), len(me.edges)
            if nedge == 0 or nloop == 0:
                self.report({'ERROR'}, tr("У модели нет рёбер для анализа"))
                return {'CANCELLED'}
            le = np.empty(nloop, dtype=np.int32)
            me.loops.foreach_get("edge_index", le)
            lt = np.empty(npoly, dtype=np.int32)
            me.polygons.foreach_get("loop_total", lt)
            nrm = np.empty(npoly * 3, dtype=np.float32)
            me.polygons.foreach_get("normal", nrm)
            nrm = nrm.reshape((npoly, 3))
            fol = np.repeat(np.arange(npoly, dtype=np.int32), lt)
            order = np.argsort(le, kind="stable")
            by_edge, faces_sorted = le[order], fol[order]
            used = np.bincount(le, minlength=nedge)
            start = np.searchsorted(by_edge, np.arange(nedge))
            shared = np.flatnonzero(used == 2)
            if len(shared) == 0:
                self.report({'ERROR'}, tr("Нет смежных граней на сетке"))
                return {'CANCELLED'}
            fa, fb = faces_sorted[start[shared]], faces_sorted[start[shared] + 1]
            dot = np.clip(np.einsum("ij,ij->i", nrm[fa], nrm[fb]), -1.0, 1.0)
            angles_deg = np.degrees(np.arccos(dot)).astype(np.float32)
            vco = np.empty(len(me.vertices) * 3, dtype=np.float64)
            me.vertices.foreach_get("co", vco)
            vco = vco.reshape((-1, 3))
            ev = np.empty(nedge * 2, dtype=np.int32)
            me.edges.foreach_get("vertices", ev)
            ev = ev.reshape((-1, 2))
            elen = np.linalg.norm(vco[ev[shared, 0]] - vco[ev[shared, 1]], axis=1)
            farea = np.empty(npoly, dtype=np.float64)
            me.polygons.foreach_get("area", farea)
            centers = np.empty(npoly * 3, dtype=np.float64)
            me.polygons.foreach_get("center", centers)
            centers = centers.reshape((npoly, 3))

            job = {
                "branch": "CREASES", "keep_tools": keep_tools, "uncolored_head":uncolored_head,
                "obj_name": obj.name,
                "t0": t0,
                "npoly": npoly,
                "fa": fa, "fb": fb, "angles_deg": angles_deg,
                "elen": elen, "farea": farea, "centers": centers,
                "crease_angle": float(u1p.seg_crease_angle),
                "face_rgb": face_rgb,
                "areas_mm2": areas_mm2,
                "method_lbl": "Форма (Грани)",
            }
            return self._start_async(context, "Сегментация (Грани)", "Поиск острых рёбер и панелей", job)

        # Ветка 2: Прокси + Гибрид / Цвет / Форма (SDF)
        verts, faces = me_eng.build_proxy_mesh(context, obj, target_faces=int(u1p.seg_proxy_faces))
        if len(faces) < 4:
            self.report({'ERROR'}, tr("Слишком мало полигонов для сегментации"))
            return {'CANCELLED'}
        p_cen, p_nrm, p_area = me_eng.face_geometry(verts, faces)
        bvh = BVHTree.FromPolygons([tuple(v) for v in verts], [tuple(f) for f in faces], all_triangles=True, epsilon=0.0)
        scale = max(1e-6, float(np.linalg.norm(verts.max(axis=0) - verts.min(axis=0))))

        orig_centers = np.empty(npoly * 3, dtype=np.float64)
        me.polygons.foreach_get("center", orig_centers)
        orig_centers = orig_centers.reshape((npoly, 3))

        method_lbl = "Гибрид" if method == "HYBRID" else ("По цвету" if method == "COLOR" else "Форма (SDF)")
        job = {
            "branch": "PROXY",
            "keep_tools": keep_tools, "uncolored_head":uncolored_head, "obj_name": obj.name,
            "t0": t0,
            "method": method,
            "shape_kind": shape_kind,
            "hybrid_cw": float(u1p.seg_hybrid_color_w),
            "delight": float(u1p.delight_strength),
            "npoly": npoly,
            "verts": verts, "faces": faces,
            "p_cen": p_cen, "p_nrm": p_nrm, "p_area": p_area,
            "bvh": bvh, "scale": scale,
            "orig_centers": orig_centers,
            "face_rgb": face_rgb,
            "areas_mm2": areas_mm2,
            "method_lbl": method_lbl,
        }
        return self._start_async(context, f"Сегментация ({method_lbl})", "Построение модели анализа", job)

    def _run_background(self, job):
        cb = progress_state.update_progress
        cc = progress_state.is_cancelled

        if job["branch"] == "CREASES":
            hist, costs = me_eng.analyze_creases_hierarchy_np(
                job["npoly"], job["fa"], job["fb"], job["angles_deg"],
                job["elen"], job["farea"], job["centers"],
                crease_angle=job["crease_angle"], progress_cb=cb, cancel_check=cc,
            )
            return me_eng.SegHierarchy(
                job["npoly"], job["npoly"], hist, costs,
                np.arange(job["npoly"], dtype=np.int32), method="CREASES",
            )

        method = job["method"]
        mapping = me_eng.map_orig_to_proxy_bvh(job["orig_centers"], job["bvh"], progress_cb=cb, cancel_check=cc)
        pairs = me_eng.build_proxy_pairs(job["verts"], job["faces"], job["p_cen"], job["p_nrm"], convex_eta=0.12)

        p_lab = None
        if method in ("COLOR", "HYBRID"):
            cb(0.22, "Анализ цветов текстуры в CIE Lab")
            orig_lab = me_eng.linear_rgb_to_lab_np(job["face_rgb"])
            if job["delight"] > 0.0:
                orig_lab = me_eng.delight_lab(orig_lab, strength=job["delight"])
            p_lab = me_eng.project_orig_lab_to_proxy(orig_lab, job["areas_mm2"], mapping, len(job["faces"]))

        sdf = None
        if method == "SHAPE" or (method == "HYBRID" and job["shape_kind"] == "ORGANIC"):
            sdf = me_eng.compute_sdf_bvh(
                job["verts"], job["faces"], job["p_cen"], job["p_nrm"],
                job["scale"], job["bvh"], ray_count=14, progress_cb=cb, cancel_check=cc,
            )
            sdf = me_eng.smooth_sdf(sdf, pairs, iterations=4, sigma=0.18)

        if method == "COLOR":
            w_sdf, w_ang, w_col = 0.0, 0.20, 2.0
        elif method == "SHAPE":
            w_sdf, w_ang, w_col = 1.0, 1.15, 0.0
        else:
            cw = job["hybrid_cw"]
            gw = 1.0 - cw
            w_sdf = (1.1 * gw) if sdf is not None else 0.0
            w_ang = 1.4 * gw
            w_col = 2.2 * cw

        hist, costs = me_eng.cluster_hybrid_hierarchy(
            job["p_area"], sdf, p_lab, job["p_cen"], pairs,
            w_sdf=w_sdf, w_ang=w_ang, w_col=w_col,
            stop_at=1, progress_cb=cb, cancel_check=cc,
        )
        return me_eng.SegHierarchy(job["npoly"], len(job["faces"]), hist, costs, mapping, method=method)

    def _finish_main_thread(self, context, job):
        obj = bpy.data.objects.get(job["obj_name"])
        if obj is None:
            return
        hier = job["result"]
        u1p = context.scene.u1cs_props
        u1p.seg_explode_amount = 0.0
        if job.get("keep_tools") is not None:
            u1p.seg_preview_mode = 'SEGMENTS'
        me_eng.start_preview_session(context, obj, hier, job["face_rgb"], job["areas_mm2"],
                                     keep_tools=job.get("keep_tools"),uncolored_head=job.get("uncolored_head",0))
        dt = time.time() - job["t0"]
        msg = f"Предпросмотр ({job['method_lbl']}) готов за {dt:.1f}с — оцените и нажмите «Подтвердить»"
        _notify_ui(msg)
        self.report({'INFO'}, tr(msg))


class U1CS_OT_seg_auto_count(Operator):
    bl_idname = "u1cs.seg_auto_count"
    bl_label = english("Авто-число")
    bl_description = english("Автоматически подобрать оптимальное число сегментов по иерархии модели")

    def execute(self, context):
        if not me_eng.is_preview_active() or me_eng._PREVIEW["hierarchy"] is None:
            self.report({'WARNING'}, tr("Сначала нажмите «Предварительный просмотр»"))
            return {'CANCELLED'}
        u1p = context.scene.u1cs_props
        best_k = me_eng._PREVIEW["hierarchy"].auto_k(lo=3, hi=24)
        u1p.seg_count = max(2, min(64, int(best_k)))
        _notify_ui(f"Авто-подбор: {u1p.seg_count} сегментов")
        return {'FINISHED'}


class U1CS_OT_seg_preview_cancel(Operator):
    bl_idname = "u1cs.seg_preview_cancel"
    bl_label = english("Отменить превью")
    bl_description = english("Закрыть предпросмотр без изменения модели (в окне 3D — Esc или Ctrl+Z)")
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return (me_eng.is_preview_active() and me_eng._PREVIEW['view'].matches_context(context)
                and context.mode == 'OBJECT' and not me_eng.is_modal_tool_active()
                and not progress_state.PROGRESS["busy"] and not slot_editor.active(context))

    def execute(self, context):
        me_eng.cancel_preview(context)
        context.scene.u1cs_props.seg_status = "Просмотр закрыт · разметка сохранена"
        _notify_ui("Предпросмотр закрыт")
        return {'FINISHED'}


class U1CS_OT_seg_confirm(Operator):
    bl_idname = "u1cs.seg_confirm"
    bl_label = english("Подтвердить сегментацию")
    bl_description = english("Продолжить правку сохранённой модели или применить результат нового расчёта")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if not me_eng.is_preview_active():
            self.report({'WARNING'}, tr("Сначала нажмите «Предварительный просмотр»"))
            return {'CANCELLED'}

        layer = me_eng._PREVIEW['view']
        if not layer.matches_context(context) or context.mode != 'OBJECT' or progress_state.PROGRESS['busy']:
            self.report({'WARNING'}, tr("Вернитесь в исходную сцену и режим объекта"))
            return {'CANCELLED'}
        src_obj = layer.source_object()
        if src_obj is None or src_obj.mode != 'OBJECT':
            me_eng.cancel_preview(context)
            self.report({'WARNING'}, tr("Модель изменилась. Повторите просмотр"))
            return {'CANCELLED'}
        if (context.view_layer.objects.active != src_obj or
                (not layer.overridden and saved_model.selected(context) != src_obj)):
            me_eng.cancel_preview(context)
            self.report({'WARNING'}, tr("Выбор изменился. Обновите просмотр"))
            return {'CANCELLED'}
        if me_eng._PREVIEW["saved"]:
            return _continue_edit(self, context, src_obj)
        keep = me_eng._PREVIEW["keep_tools"] is not None
        rec=me_eng._PREVIEW.get("uv_result")
        if rec is not None:
            if src_obj is None:
                me_eng.cancel_preview(context)
                self.report({'WARNING'},tr("Исходный объект не найден"))
                return {'CANCELLED'}
            if _uv_options(context.scene.u1cs_props)!=rec["options"] or _uv_fingerprint(src_obj.data)!=rec["signature"]:
                self.report({'WARNING'},tr("Палитра, сетка или параметры изменились. Обновите просмотр"))
                return {'CANCELLED'}
            me_eng.cancel_preview(context)
            try:
                _commit_uv(context,src_obj,rec)
            except (ValueError,RuntimeError,MemoryError) as err:
                self.report({'WARNING'},tr(str(err) or "Недостаточно памяти"))
                return {'CANCELLED'}
            self.report({'INFO'},tr(context.scene.u1cs_props.seg_status))
            return {'FINISHED'}
        labels = me_eng._PREVIEW["labels"]
        tool_per_face = me_eng._PREVIEW["tool_per_face"]
        upd_colors = dict(me_eng._PREVIEW["updated_colors"] or {})
        me_eng.cancel_preview(context)

        if src_obj is None or labels is None:
            self.report({'ERROR'}, tr("Исходный объект не найден"))
            return {'CANCELLED'}

        u1p = context.scene.u1cs_props
        from . import model_workflow as wf
        state=wf.source_state(src_obj,context)
        old_colors={i:tuple(u1p.get_slot(i)['color']) for i in upd_colors}
        old_mode=u1p.edit_view_mode
        work_obj=None
        try:
            for slot_idx,lin_rgb in upd_colors.items():
                u1p.set_slot(slot_idx,color=lin_rgb)
            work_obj=wf.seg_copy(context,src_obj,"U1_Разбивка" if keep else "U1_Сегм")
            if not keep:work_obj["u1cs_orig_name"]=src_obj.name
            n_segs=me_eng.write_mesh_segments_and_seams(work_obj,labels)
            u1p.edit_view_mode="TOOLHEADS"
            me_eng.write_mesh_toolheads(work_obj,tool_per_face,u1p,context)
            work_obj["u1cs_seam_stamp"]=int(work_obj.get("u1cs_seam_stamp",0))+1
        except (ValueError,RuntimeError,MemoryError) as err:
            wf.discard_copy(context,src_obj,work_obj,state)
            for i,c in old_colors.items():u1p.set_slot(i,color=c)
            u1p.edit_view_mode=old_mode
            self.report({'WARNING'},tr(str(err) or "Не удалось создать рабочую копию"))
            return {'CANCELLED'}

        # Переходим сразу на вкладку «Редактирование»!
        u1p.active_tab = "EDIT"
        u1p.seg_status = f"Подтверждено: {work_obj.name} ({n_segs} сегм.)"
        msg = f"Готово · {work_obj.name} · {n_segs} сегм."
        _notify_ui(msg)
        self.report({'INFO'}, tr(msg))
        return {'FINISHED'}


# =====================================================================
# ВКЛАДКА 3: РЕДАКТИРОВАНИЕ (НА ПОСТОЯННЫХ ДАННЫХ u1_seg_id + UV SEAMS)
# =====================================================================

def _require_segmented_mesh(op, context):
    _ensure_object_mode(context)
    if me_eng.is_preview_active():
        op.report({'WARNING'}, tr("Сначала подтвердите или закройте предпросмотр на вкладке «Сегментация»"))
        return None
    obj = _get_active_mesh(context)
    if obj is None:
        op.report({'ERROR'}, tr("Выберите сегментированную модель"))
        return None
    if not me_eng.has_mesh_segments(obj):
        op.report({'WARNING'}, tr("На этой модели нет сегментов — сначала выполните шаг на вкладке «Сегментация»"))
        return None
    return obj


class U1CS_OT_edit_auto_color_segments(Operator):
    bl_idname = "u1cs.edit_auto_color_segments"
    bl_label = english("Перекрасить сегменты с текстуры")
    bl_description = english("Заново распределить текущие сегменты по головам T1–T4 из текстуры модели «ОРИГ» (удобно после слияния/разделения или смены катушек)")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        obj = _require_segmented_mesh(self, context)
        if obj is None:
            return {'CANCELLED'}
        u1p = context.scene.u1cs_props
        model_slots = u1p.get_active_slots(include_support=False)
        if not model_slots:
            self.report({'ERROR'}, tr("Нет активных модельных голов (T1–T4)"))
            return {'CANCELLED'}

        src_obj = _find_color_source_obj(obj)
        if obj.get('u1cs_import_3mf') and src_obj == obj:
            self.report({'WARNING'}, tr("Цвета уже взяты из 3MF. Используйте инструменты Правки"))
            return {'CANCELLED'}
        if (src_obj!=obj and me_eng.use_uv_path(src_obj,u1p) and "u1_uv_lab" not in obj.data.attributes
                and len(np.unique(me_eng.read_mesh_toolheads(obj)))==1 and len(model_slots)>1):
            return _run_uv(self,context,"RESTORE")
        if "u1_uv_lab" in obj.data.attributes:
            face_rgb = me_eng.lab_to_linear_rgb_np(_uv_faces(obj))
        else:
            face_rgb, _ = me_eng.extract_face_linear_colors(src_obj)
        areas_mm2 = me_eng.compute_mesh_areas_mm2(obj, context.scene)
        labels, n_segs = me_eng.read_mesh_segments(obj)

        tool_per_face, upd_colors = me_eng.auto_color_segments_np(
            labels, face_rgb, areas_mm2, model_slots,
            palette_mode=u1p.palette_mode, delight_strength=u1p.delight_strength,
        )
        fixed = _protected(obj.data)
        if np.any(fixed):
            if not set(fixed[fixed>0].tolist()).issubset({s["idx"] for s in model_slots}):
                self.report({'WARNING'},tr("Закреплённая катушка недоступна. Снимите закрепления или включите её"))
                return {'CANCELLED'}
            if u1p.palette_mode!="MATCH_SPOOLS":
                self.report({'WARNING'},tr("Для закреплённых граней используйте режим «Мои катушки»"))
                return {'CANCELLED'}
            tool_per_face[fixed>0]=fixed[fixed>0]
            try:
                from .model_workflow import guard_change
                guard_change(u1p,me_eng.read_mesh_toolheads(obj),tool_per_face)
            except ValueError as exc:
                self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
            keys = labels.astype(np.int64)*5 + tool_per_face
            n_segs = me_eng.write_mesh_segments_and_seams(obj,_connected_components(obj.data,keys))
        try:
            from .model_workflow import guard_change
            guard_change(u1p,me_eng.read_mesh_toolheads(obj),tool_per_face)
        except ValueError as exc:
            self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
        for slot_idx, lin_rgb in upd_colors.items():
            u1p.set_slot(slot_idx, color=lin_rgb)

        u1p.edit_view_mode = "TOOLHEADS"
        me_eng.write_mesh_toolheads(obj, tool_per_face, u1p, context)
        n_used = len(np.unique(tool_per_face))
        msg = f"Перекрашено {n_segs} сегментов в {n_used} цв. U1"
        _notify_ui(msg)
        self.report({'INFO'}, tr(msg))
        return {'FINISHED'}


# =====================================================================
# ВКЛАДКА 4: ЭКСПОРТ .3MF
# =====================================================================

class U1CS_OT_choose_export_dir(Operator):
    bl_idname = "u1cs.choose_export_dir"
    bl_label = english("Выбрать папку")
    bl_description = english("Выбрать папку сохранения файлов .3MF")

    directory: StringProperty(subtype='DIR_PATH')

    def invoke(self, context, event):
        self.directory = export_3mf_u1.resolve_export_dir(context.scene.u1cs_props)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        if self.directory:
            context.scene.u1cs_props.export_dir = self.directory
            _notify_ui(f"Папка: {os.path.basename(os.path.normpath(self.directory))}")
        return {'FINISHED'}


class U1CS_OT_open_export_folder(Operator):
    bl_idname = "u1cs.open_export_folder"
    bl_label = english("Открыть папку")
    bl_description = english("Открыть папку с готовыми .3MF файлами в проводнике")

    def execute(self, context):
        folder = export_3mf_u1.resolve_export_dir(context.scene.u1cs_props)
        os.makedirs(folder, exist_ok=True)
        try:
            bpy.ops.wm.path_open(filepath=folder)
        except Exception:
            pass
        return {'FINISHED'}


class U1CS_OT_export_3mf(_U1CS_AsyncJobBase):
    bl_idname = "u1cs.export_3mf"
    bl_label = english("Экспорт .3MF (U1)")
    bl_description = english("Экспортирует выделенную модель в цветной .3MF с сохранением голов T1–T4 и настроек печати")
    bl_options = {'REGISTER'}

    def execute(self, context):
        _ensure_object_mode(context)
        if me_eng.is_preview_active():
            self.report({'WARNING'}, tr("Сначала подтвердите сегментацию перед экспортом!"))
            return {'CANCELLED'}
        objs = export_3mf_u1.collect_target_meshes(context)
        if not objs:
            self.report({'ERROR'}, tr("Выделите модель для экспорта в .3MF"))
            return {'CANCELLED'}

        if any(not saved_model.kind(o) for o in objs):
            self.report({'WARNING'}, tr("Сначала подготовьте выделенные модели во вкладке «Покрас»"))
            return {'CANCELLED'}

        u1p = context.scene.u1cs_props
        out_dir = export_3mf_u1.resolve_export_dir(u1p)
        bn = export_3mf_u1.build_export_basename(objs, u1p)
        out_path = export_3mf_u1.resolve_export_path(out_dir, bn, "3mf", auto_version=bool(u1p.export_auto_version))
        try:
            entries = export_3mf_u1.extract_evaluated_triangles_mm(objs, context, lay_back_flat=bool(u1p.export_lay_back_flat))
        except ValueError as exc:
            self.report({'ERROR'},tr(str(exc)))
            return {'CANCELLED'}

        job = {
            "entries": entries,
            "slots_info": _collect_slots_info(u1p),
            "printer_cfg": _collect_printer_cfg(u1p),
            "out_path": out_path,
            "title": bn,
            "export_mode": u1p.export_mode,
            "embed_project": False,
            "drop_to_bed": bool(u1p.export_drop_to_bed),
            "center_bed": bool(u1p.export_center_bed),
            "save_txt": bool(u1p.export_save_spool_txt),
        }
        return self._start_async(context, "Экспорт .3MF", "Подготовка треугольников и цветов", job)

    def _run_background(self, job):
        return export_3mf_u1.write_snapmaker_u1_3mf(
            job["entries"], job["slots_info"], job["out_path"],
            printer_cfg=job["printer_cfg"],
            title=job["title"],
            export_mode=job["export_mode"],
            embed_project_settings=job["embed_project"],
            drop_to_bed=job["drop_to_bed"],
            center_bed=job["center_bed"],
            save_spool_txt=job["save_txt"],
            progress_cb=progress_state.update_progress,
            cancel_check=progress_state.is_cancelled,
        )

    def _finish_main_thread(self, context, job):
        res = job["result"]
        u1p = context.scene.u1cs_props
        fn = os.path.basename(res["path"])
        u1p.export_last_file = fn
        fit = "" if res["fits_bed"] else " (ВЫХОДИТ ЗА СТОЛ!)"
        msg = f"Сохранён {fn} ({res['total_tris']:,} тр., {len(res['used_tools'])} цв.){fit}"
        _notify_ui(msg, is_error=not res["fits_bed"])
        self.report({'INFO'}, tr(msg))


class U1CS_OT_export_3mf_as(_U1CS_AsyncJobBase):
    bl_idname = "u1cs.export_3mf_as"
    bl_label = english("Сохранить .3MF как…")
    bl_description = english("Открыть диалог выбора имени и папки для экспорта .3MF")
    bl_options = {'REGISTER'}

    filepath: StringProperty(subtype='FILE_PATH')
    filename_ext = ".3mf"
    filter_glob: StringProperty(default="*.3mf", options={'HIDDEN'})

    def invoke(self, context, event):
        _ensure_object_mode(context)
        objs = export_3mf_u1.collect_target_meshes(context)
        if not objs:
            self.report({'ERROR'}, tr("Выделите модель для экспорта"))
            return {'CANCELLED'}
        if any(not saved_model.kind(o) for o in objs):
            self.report({'WARNING'}, tr("Сначала подготовьте выделенные модели во вкладке «Покрас»"))
            return {'CANCELLED'}

        u1p = context.scene.u1cs_props
        out_dir = export_3mf_u1.resolve_export_dir(u1p)
        bn = export_3mf_u1.build_export_basename(objs, u1p)
        self.filepath = export_3mf_u1.resolve_export_path(out_dir, bn, "3mf", auto_version=bool(u1p.export_auto_version))
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        _ensure_object_mode(context)
        if me_eng.is_preview_active():
            self.report({'ERROR'}, tr("Сначала подтвердите или закройте предпросмотр"))
            return {'CANCELLED'}
        objs = export_3mf_u1.collect_target_meshes(context)
        if not objs:
            return {'CANCELLED'}
        if any(not saved_model.kind(o) for o in objs):
            self.report({'WARNING'}, tr("Сначала подготовьте выделенные модели во вкладке «Покрас»"))
            return {'CANCELLED'}

        u1p = context.scene.u1cs_props
        out_path = bpy.path.ensure_ext(bpy.path.abspath(self.filepath), ".3mf")
        u1p.export_dir = os.path.dirname(out_path)
        try:
            entries = export_3mf_u1.extract_evaluated_triangles_mm(objs, context, lay_back_flat=bool(u1p.export_lay_back_flat))
        except ValueError as exc:
            self.report({'ERROR'},tr(str(exc)))
            return {'CANCELLED'}
        job = {
            "entries": entries,
            "slots_info": _collect_slots_info(u1p),
            "printer_cfg": _collect_printer_cfg(u1p),
            "out_path": out_path,
            "title": os.path.splitext(os.path.basename(out_path))[0],
            "export_mode": u1p.export_mode,
            "embed_project": False,
            "drop_to_bed": bool(u1p.export_drop_to_bed),
            "center_bed": bool(u1p.export_center_bed),
            "save_txt": bool(u1p.export_save_spool_txt),
        }
        return self._start_async(context, "Экспорт .3MF", "Сборка файла .3MF", job)

    def _run_background(self, job):
        return export_3mf_u1.write_snapmaker_u1_3mf(
            job["entries"], job["slots_info"], job["out_path"],
            printer_cfg=job["printer_cfg"],
            title=job["title"],
            export_mode=job["export_mode"],
            embed_project_settings=job["embed_project"],
            drop_to_bed=job["drop_to_bed"],
            center_bed=job["center_bed"],
            save_spool_txt=job["save_txt"],
            progress_cb=progress_state.update_progress,
            cancel_check=progress_state.is_cancelled,
        )

    def _finish_main_thread(self, context, job):
        res = job["result"]
        u1p = context.scene.u1cs_props
        fn = os.path.basename(res["path"])
        u1p.export_last_file = fn
        fit = "" if res["fits_bed"] else " (ВЫХОДИТ ЗА СТОЛ!)"
        msg = f"Сохранён {fn} ({res['total_tris']:,} тр., {len(res['used_tools'])} цв.){fit}"
        _notify_ui(msg,is_error=not res['fits_bed'])
        self.report({'INFO'}, tr(msg))



def _uv_fingerprint(me, topology_only=False):
    import hashlib
    digest=hashlib.blake2b(digest_size=16)
    def feed(items,key,size,typ):
        data=np.empty(len(items)*size,typ)
        items.foreach_get(key,data)
        digest.update(data)
    digest.update(str((len(me.vertices),len(me.loops),len(me.polygons))).encode())
    corners=np.empty(len(me.loops),np.int32)
    me_eng._read_corners(me,"vertex_index",corners)
    digest.update(corners)
    if len(me.loops)==3*len(me.polygons):
        digest.update(np.full(len(me.polygons),3,np.int32))
    else:
        feed(me.polygons,"loop_total",1,np.int32)
    if not topology_only:
        feed(me.vertices,"co",3,np.float32)
        feed(me.polygons,"material_index",1,np.int32)
        for layer in me.uv_layers:
            digest.update(layer.name.encode("utf-8"))
            feed(layer.data,"uv",2,np.float32)
    return digest.digest()


def _uv_options(p):
    return (p.uv_shadow,p.uv_min_area,p.uv_bridge,
            tuple((s['idx'],tuple(s['color'])) for s in p.get_active_slots(False)))


def _uv_record(src,p,context):
    slots=p.get_active_slots(False)
    if not slots:
        raise ValueError("Нет активных катушек для модели")
    if src is None or me_eng.has_mesh_segments(src):
        raise ValueError("Выберите исходную модель с текстурой Base Color")
    snap={}
    wm=context.window_manager
    def progress(fraction):
        if wm and not bpy.app.background:
            wm.progress_update(100*fraction)
    if wm and not bpy.app.background:
        wm.progress_begin(0,100)
    try:
        tools,labels,conf=me_eng.texture_regions(src,slots,shadow=p.uv_shadow,snapshot=snap,
            minimum=p.uv_min_area,stitch=p.uv_bridge,scene=context.scene,progress=progress)
    finally:
        if wm and not bpy.app.background:
            wm.progress_end()
    snap.update(tools=tools,labels=labels,conf=conf,count=int(labels.max()+1),
                signature=_uv_fingerprint(src.data),options=_uv_options(p))
    snap["message"]=_uv_status(snap)
    return snap


def _uv_status(rec):
    n=len(np.unique(rec['tools']))
    msg=f"UV · {n} цв. · {rec['count']} обл."
    if n==1: msg+=" · Проверьте палитру и Base Color"
    return msg


def _set_uv_attribute(me,name,dtype,field,arr):
    old=me.attributes.get(name)
    if old is not None:
        me.attributes.remove(old)
    a=me.attributes.new(name,dtype,'FACE')
    a.data.foreach_set(field,np.ascontiguousarray(arr,dtype=np.float32).ravel())


def _commit_uv(context,src,rec,work=None):
    p=context.scene.u1cs_props
    if _uv_options(p)!=rec['options'] or _uv_fingerprint(src.data)!=rec['signature']:
        raise ValueError("Сетка или настройки изменились. Обновите просмотр")
    repairing=work is not None
    if repairing:
        mapped=bool(work.data.get('u1_cut_copy',False))
        if mapped:
            if src==work or work.data.get('u1_source_hash','') != _uv_fingerprint(src.data,True).hex():
                raise ValueError("Изменена исходная сетка. Не удалось сопоставить разрезанные грани")
            link=work.data.attributes.get('u1_source_face')
            if link is None or link.domain!='FACE' or link.data_type!='INT':
                raise ValueError("Нет связи между разрезанными гранями и ОРИГ")
            index=np.empty(len(work.data.polygons),np.int32)
            link.data.foreach_get('value',index)
            if np.any(index<0) or np.any(index>=len(src.data.polygons)):
                raise ValueError("Некорректная связь с ОРИГ")
            for key in ('tools','lab','conf'):
                rec[key]=rec[key][index]
        elif src==work or _uv_fingerprint(work.data,True)!=_uv_fingerprint(src.data,True):
            raise ValueError("Топология копии отличается. Выберите ОРИГ и создайте новую копию")
        fixed=_protected(work.data)
        if np.any(fixed):
            if not set(np.unique(fixed[fixed>0])).issubset({s["idx"] for s in p.get_active_slots(False)}):
                raise ValueError("Есть закрепления за недоступной катушкой")
            mask=fixed>0
            rec['tools'][mask]=fixed[mask]
        from .model_workflow import guard_change
        guard_change(p,me_eng.read_mesh_toolheads(work),rec['tools'])
        if mapped or np.any(fixed):
            rec['labels']=me_eng._texture_components(work,rec['tools'],None,stitch=rec['stitch'])
            rec['count']=int(rec['labels'].max())+1
        old=work.data
        work.data=old.copy()
    else:
        from . import model_workflow as wf
        state=wf.source_state(src,context)
        work=wf.seg_copy(context,src,"U1_Сегм_UV")
        work["u1cs_orig_name"]=src.name
    try:
        me=work.data
        me['u1_join_uv']=rec['stitch']
        me['u1_uv_pairs']=rec['paired']
        me['u1_uv_cleaned_faces']=rec['changed']
        me['u1_uv_source']=src.name
        me_eng.write_mesh_segments_and_seams(work,rec['labels'])
        _set_uv_attribute(me,"u1_vote_share","FLOAT","value",rec['conf'])
        _set_uv_attribute(me,"u1_uv_lab","FLOAT_VECTOR","vector",rec['lab'])
        work["u1cs_seam_stamp"]=int(work.get("u1cs_seam_stamp",0))+1
        p.palette_mode='MATCH_SPOOLS'
        if p.edit_view_mode!='TOOLHEADS':
            p.edit_view_mode='TOOLHEADS'
        me_eng.write_mesh_toolheads(work,rec['tools'],p,context)
        me.update()
    except Exception:
        dirty=work.data
        if repairing:
            work.data=old
        else:
            wf.discard_copy(context,src,work,state)
        if repairing and dirty.users==0: bpy.data.meshes.remove(dirty)
        raise
    if repairing and old.users==0:
        bpy.data.meshes.remove(old)
    p.active_tab='EDIT'
    p.seg_status=_uv_status(rec)
    _notify_ui(p.seg_status)
    return work


def _run_uv(op,context,mode):
    _ensure_object_mode(context)
    p=context.scene.u1cs_props
    if me_eng.is_preview_active() or progress_state.PROGRESS['busy'] or me_eng.is_modal_tool_active():
        op.report({'WARNING'},tr("Завершите прежнюю операцию или закройте предпросмотр"))
        return {'CANCELLED'}
    active=saved_model.selected(context, activate=True)
    if active is None:
        op.report({'WARNING'},tr("Выберите сетку с текстурой"))
        return {'CANCELLED'}
    src=active
    if mode=='RESTORE':
        # The only UV command allowed to follow the link back to the original.
        parent=bpy.data.objects.get(active.get('u1cs_orig_name',''))
        if parent and parent.type=='MESH':
            src=parent
    elif saved_model.kind(active):
        if mode=='PREVIEW':
            return _saved_preview(op,context,active)
        op.report({'WARNING'},tr("Выберите исходную текстурированную модель или продолжите правку выделенной"))
        return {'CANCELLED'}
    if mode=='RESTORE' and (src==active or not me_eng.has_mesh_segments(active)):
        op.report({'WARNING'},tr("Для восстановления выберите правую копию, связанную с ОРИГ"))
        return {'CANCELLED'}
    try:
        rec=_uv_record(src,p,context)
        if mode=='PREVIEW':
            p.seg_explode_amount=0.0
            p.seg_preview_mode='TOOLHEADS'
            me_eng.start_preview_session(context,src,None,None,None,uv_result=rec)
            _notify_ui(p.seg_status)
        else:
            _commit_uv(context,src,rec,active if mode=='RESTORE' else None)
        op.report({'INFO'},tr(p.seg_status))
        return {'FINISHED'}
    except (ValueError,RuntimeError,MemoryError) as err:
        if mode=='PREVIEW' and me_eng.is_preview_active(): me_eng.cancel_preview(context)
        p.seg_status=str(err) or "Недостаточно памяти для текстуры"
        op.report({'WARNING'},tr(p.seg_status))
        return {'CANCELLED'}


class U1CS_OT_texture_detail(Operator):
    bl_idname="u1cs.texture_detail"
    bl_label=english("Создать цветную копию")
    bl_description=english("По исходной текстуре Base Color назначить активные катушки на новой рабочей копии. Число областей автоматическое")
    bl_options={'REGISTER','UNDO'}

    def execute(self,context):
        return _run_uv(self,context,'COPY')


class U1CS_OT_restore_uv(Operator):
    bl_idname="u1cs.restore_uv"
    bl_label=english("Восстановить цвета из ОРИГ")
    bl_description=english("Пересчитать разметку выбранной рабочей копии по исходной текстуре. Ручные назначения без закрепления будут заменены. Отмена через Ctrl+Z")
    bl_options={'REGISTER','UNDO'}

    def execute(self,context):
        return _run_uv(self,context,'RESTORE')


def _uv_faces(obj):
    a = obj.data.attributes.get("u1_uv_lab")
    if a is None or a.domain!="FACE" or a.data_type!="FLOAT_VECTOR":
        raise ValueError("Нет снимка текстуры UV")
    x = np.empty(len(obj.data.polygons)*3,np.float32)
    a.data.foreach_get("vector",x)
    return x.reshape(-1,3)


def _protected(me):
    attr=me.attributes.get('u1_fixed_tool')
    t=np.zeros(len(me.polygons),np.int32)
    if attr is not None and attr.domain=='FACE' and attr.data_type=='INT':
        attr.data.foreach_get('value',t)
    return t


def _set_protected(me,t):
    a=me.attributes.get('u1_fixed_tool')
    if a is None:
        a=me.attributes.new("u1_fixed_tool",'INT','FACE')
    a.data.foreach_set("value",np.ascontiguousarray(t,dtype=np.int32))


def _connected_components(me,values):
    if me.get("u1_join_uv",False):
        a,b,_,_,_=me_eng._uv_links(me,True)
        return me_eng._face_components(values,a,b,len(me.polygons))
    le=np.empty(len(me.loops),np.int32)
    lt=np.empty(len(me.polygons),np.int32)
    me.loops.foreach_get("edge_index",le)
    me.polygons.foreach_get("loop_total",lt)
    own=np.repeat(np.arange(len(lt),dtype=np.int32),lt)
    order=np.argsort(le,kind="stable")
    uses=np.bincount(le,minlength=len(me.edges))
    end=np.cumsum(uses)[uses==2]
    return me_eng._face_components(values,own[order[end-2]],own[order[end-1]],len(lt))


class U1CS_OT_uv_unpin(Operator):
    bl_idname="u1cs.uv_unpin"
    bl_label=english("Снять все закрепления")
    bl_description=english("Оставить цвета и разрешить автоперекраске изменять все грани этой модели")
    bl_options={'REGISTER','UNDO'}

    def execute(self,ctx):
        obj=_require_segmented_mesh(self,ctx)
        if not obj:
            return {'CANCELLED'}
        _set_protected(obj.data,np.zeros(len(obj.data.polygons),np.int32))
        obj.data.update()
        return {'FINISHED'}


from .lasso_paint import U1CS_OT_lasso_paint, U1CS_OT_brush_select
from .area_adjust import U1CS_OT_edit_area
from .color_cleanup import U1CS_OT_cleanup_colors
from .segment_tools import (U1CS_OT_edit_paint_segment, U1CS_OT_edit_merge_segments,
                            U1CS_OT_edit_split_segment)


from .filament_profiles import U1CS_OT_import_filament
from .quick_paint import CLASSES as QUICK_PAINT_CLASSES
from .volume_paint import CLASSES as VOLUME_PAINT_CLASSES

from .part_picker import CLASSES as PART_CLASSES
from .model_workflow import CLASSES as MODEL_CLASSES
from .smart_fill import CLASSES as SMART_FILL_CLASSES

from .relief_lasso import CLASSES as RELIEF_LASSO_CLASSES

from .detail_lasso import CLASSES as DETAIL_LASSO_CLASSES

from .semantic_map import CLASSES as SEMANTIC_CLASSES

CLASSES = SEMANTIC_CLASSES + DETAIL_LASSO_CLASSES + RELIEF_LASSO_CLASSES + SMART_FILL_CLASSES + MODEL_CLASSES + QUICK_PAINT_CLASSES + VOLUME_PAINT_CLASSES + PART_CLASSES + (
    U1CS_OT_import_filament,
    U1CS_OT_lasso_paint,
    U1CS_OT_brush_select,
    U1CS_OT_uv_unpin,
    U1CS_OT_texture_detail,
    U1CS_OT_restore_uv,
    U1CS_OT_open_addon_prefs,
    U1CS_OT_toggle_card_ui,
    U1CS_OT_apply_panel_placement,
    U1CS_OT_import_slicer_project,
    U1CS_OT_apply_palette_preset,
    U1CS_OT_edit_slot_popup,
    U1CS_OT_apply_slot_color,
    U1CS_OT_cancel_slot_color,
    U1CS_OT_sync_materials,
    U1CS_OT_resume_edit,
    U1CS_OT_seg_preview_build,
    U1CS_OT_seg_auto_count,
    U1CS_OT_seg_preview_cancel,
    U1CS_OT_seg_confirm,
    U1CS_OT_edit_paint_segment,
    U1CS_OT_edit_merge_segments,
    U1CS_OT_edit_split_segment,
    U1CS_OT_edit_area,
    U1CS_OT_cleanup_colors,
    U1CS_OT_edit_auto_color_segments,
    U1CS_OT_choose_export_dir,
    U1CS_OT_open_export_folder,
    U1CS_OT_export_3mf,
    U1CS_OT_export_3mf_as,
)
