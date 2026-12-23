# -*- coding: utf-8 -*-
# Modified for the UV Color audit build, 2026-12-16. See NOTICE.txt.
"""Панели N-меню для Digital Color Paint Studio 2.3.11 (Smart Card UI + Классическая панель)."""

from .i18n import tr, english, items, prop_text, op_text

import os
import time
import bpy
from bpy.types import Panel

from . import export_3mf_u1, lasso_shapes, mesh_engine, prefs, presets, progress_state, smart_ui, slot_editor, saved_model, head_presets

_BUILTIN_V3D_TABS = {"Item", "Tool", "View", "Create", "Edit", "Grease Pencil"}
_PANEL_UPDATING = False


def _draw_hint(layout, text, show_hints=True):
    if not show_hints or not text:
        return
    col = layout.column(align=True)
    col.scale_y = 0.80
    words = tr(text).split()
    line = ""
    for w in words:
        if len(line) + len(w) + 1 > 44:
            col.label(text=tr(line))
            line = w
        else:
            line = (line + " " + w).strip()
    if line:
        col.label(text=tr(line))


def _part_controls(layout,p,ctx):
    from . import part_picker
    box=layout.box()
    box.label(text=tr("Деталь целиком"),icon='MESH_DATA')
    box.prop(p,"part_mode",text=tr("Метод"))
    if p.part_mode=="RELIEF":
        box.prop(p,"part_tolerance_mm", text=prop_text(p,"part_tolerance_mm"))
        _draw_hint(box,"ЛКМ по плоской основе, затем по буквам. Enter применяет цвет.",True)
    elif p.part_mode=="SHAPE":box.prop(p,"part_concavity_deg", text=prop_text(p,"part_concavity_deg"))
    elif p.part_mode=="AI":
        box.prop(p,"part_prompt", text=prop_text(p,"part_prompt"))
        if p.part_prompt=="CUSTOM":box.prop(p,"part_custom", text=prop_text(p,"part_custom"))
        box.prop(p,"part_views", text=prop_text(p,"part_views"))
        box.prop(p,"part_confidence", text=prop_text(p,"part_confidence"))
        box.prop(p,"part_vote", text=prop_text(p,"part_vote"))
        _draw_hint(box,"Локальная SAM 3 подключается в настройках дополнения.",True)
    box.prop(p,"part_dominant", text=prop_text(p,"part_dominant"))
    row=box.row()
    row.operator_context="INVOKE_REGION_WIN"
    from . import quick_paint
    row.enabled=quick_paint.can_prepare(ctx)
    row.operator("u1cs.choose_paint_tool",text=tr("Выбрать деталь → Авто" if p.part_dominant else f"Выбрать деталь → T{p.edit_active_toolhead}")).tool="PART"
    if not row.enabled:_draw_hint(box,"Выберите видимую модель Blender.",True)


class U1CS_PT_Tab(Panel):
    """Пустая вкладка-держатель: её пространство заполняет карточка Smart Card UI."""
    bl_label = english(" ")
    bl_idname = "U1CS_PT_tab"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "U1 Color"
    bl_options = {'HIDE_HEADER'}

    def draw(self, context):
        if head_presets.editor_active(context):
            head_presets.draw_editor(self.layout, context)
        elif slot_editor.active(context):
            slot_editor.draw(self.layout, context)


class U1CS_PT_Classic(Panel):
    """Классическая панель Blender v2.0 (4 вкладки: Подготовка / Сегментация / Редактирование / Экспорт)."""
    bl_label = english("Digital Color Paint Studio 2.3.11")
    bl_idname = "U1CS_PT_main"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "U1 Color"
    bl_order = 0

    def draw(self, context):
        layout = self.layout
        if head_presets.editor_active(context):
            head_presets.draw_editor(layout,context)
            return
        if slot_editor.active(context):
            slot_editor.draw(layout, context)
            return
        u1p = context.scene.u1cs_props
        p = prefs.get_addon_prefs(context)
        show_hints = bool(getattr(p, "show_inline_hints", True)) if p else True

        from . import about
        about.draw_classic_brand(layout, context)
        r_hdr = layout.row(align=True)
        r_hdr.operator("u1cs.toggle_card_ui", text=tr("Smart Card UI"), icon='WINDOW')
        if p is not None:
            r_hdr.prop(p, "show_inline_hints", text=tr(""), icon='QUESTION')
        r_hdr.operator("u1cs.open_addon_prefs", text=tr(""), icon='PREFERENCES')

        info = layout.row(align=True)
        info.operator("u1cs.toggle_about", text=about.text("О программе","About"), icon='TRIA_DOWN' if u1p.about_open else 'TRIA_RIGHT')
        info.operator("u1cs.open_manual", text=about.text("Руководство","Manual"), icon='HELP').chapter = about.chapter_for(u1p)
        if u1p.about_open:
            about.draw_classic_info(layout)
            return

        from . import quick_paint
        current=int(u1p.edit_active_toolhead)
        header=layout.box()
        row=header.row(align=True)
        for i in range(1,5):
            slot=u1p.get_slot(i)
            col=row.column(align=True)
            sw=col.row(align=True)
            sw.template_node_socket(color=(*slot["color"],1.))
            col.prop_enum(u1p,"edit_active_toolhead",str(i),text=tr(f"T{i}"+(" ×" if not slot["enabled"] else (" S" if slot["role"]=="SUPPORT" else ""))))
            col.label(text=tr(presets.FILAMENT_DB[slot["type"]]["label"]))
        slot=u1p.get_slot(current)
        header.label(text=tr(slot["name"]))
        from . import filament_profiles
        sizes=filament_profiles.nozzle_sizes(filament_profiles.decode(slot))
        warning=head_presets.nozzle_warning([u1p.get_slot(i) for i in range(1,5)],u1p.nozzle_diameter)
        if warning:header.label(text=tr('Профили для другого сопла!'),icon='ERROR')
        header.label(text=tr(f"{presets.FILAMENT_DB[slot['type']]['label']} · {slot['nozzle_c']}° / {slot['bed_c']}°"+(" · JSON" if slot.get("profile_json") else "")))
        if u1p.active_tab == 'PREP':
            row=header.row(align=True)
            row.operator("u1cs.edit_slot_popup",text=tr(f"Настроить T{current}"),icon='COLOR').slot_idx=current
            row.operator("u1cs.import_filament",text=tr(f"JSON → T{current}"),icon='FILE_FOLDER').slot_idx=current
            row=header.row(align=True)
            row.operator_context='INVOKE_REGION_WIN'
            row.enabled=quick_paint.ready(context) and quick_paint.idle(context)
            row.operator("u1cs.paint_pie",text=tr("Меню · Shift+Q"),icon='BRUSH_DATA').from_panel=True
            sub=row.row(align=True);sub.enabled=slot["enabled"] and slot["role"]!="SUPPORT"
            sub.operator("u1cs.paint_object",text=tr(f"Залить T{current}"),icon='MATERIAL')

        row=header.row(align=True)
        row.label(text=tr(head_presets.current_label(u1p)))
        row.operator('u1cs.preset_toggle',text=tr('Готово' if u1p.head_presets_open else 'Пресеты'),icon='PRESET')
        row_tabs = layout.row(align=True)
        row_tabs.scale_y = 1.2
        row_tabs.prop(u1p, "active_tab", expand=True, text=prop_text(u1p,"active_tab"))

        prog = progress_state.PROGRESS
        if prog["busy"]:
            pbox = layout.box()
            pct = int(round(prog["shown"] * 100.0))
            sec = max(0.0, time.time() - prog["t0"])
            if hasattr(pbox, "progress"):
                pbox.progress(factor=float(prog["shown"]), type='BAR', text=f"{prog['title']} · {pct}%")
            else:
                pbox.label(text=tr(f"{prog['title']} · {pct}%"), icon='TIME')
            pbox.label(text=tr(f"{prog['stage']} · {sec:.1f}с · Esc — стоп"))

        if mesh_engine.is_modal_tool_active():
            mb = layout.box()
            mb.label(text=tr(f"АКТИВЕН: {mesh_engine.ACTIVE_MODAL_TOOL.get('label', '')}"), icon='BRUSH_DATA')
            _draw_hint(mb, "Enter применяет, Esc и ПКМ отменяют. Alt+Z переключает X-Ray.", True)

        tab = u1p.active_tab
        from . import model_workflow as workflow
        if u1p.compare_work:layout.operator("u1cs.compare_original",text=tr("Вернуться к покрасу"))
        if mesh_engine._PREVIEW.get("isolate_head"):layout.operator("u1cs.seg_preview_cancel",text=tr("Показать всю модель · Esc"))

        if u1p.head_presets_open:
            box=layout.box();box.label(text=tr('Комплекты головок'),icon='PRESET')
            record=head_presets.selected(u1p)
            box.prop(u1p,'head_preset_auto_apply',text=tr('Применять при выборе'))
            box.menu('U1CS_MT_head_presets',text=tr(record['name']))
            row=box.row(align=True)
            for i,slot in enumerate(record['slots'],1):
                col=row.column(align=True);col.template_node_socket(color=(*slot['color'],1.));col.label(text=tr(f'T{i}'))
            applied=u1p.head_preset_id==record['id'] and head_presets.matches(u1p,record)
            box.label(text=tr('Комплект активен' if applied else 'Комплект ещё не применён'),icon='CHECKMARK' if applied else 'INFO')
            warning=head_presets.nozzle_warning(record['slots'],u1p.nozzle_diameter)
            if warning:_draw_hint(box,warning,True)
            box.operator('u1cs.preset_apply',text=tr('Применить к T1–T4')).key=record['id']
            row=box.row(align=True);row.operator('u1cs.preset_edit',text=tr('Копировать' if record['builtin'] else 'Редактировать')).new=False
            sub=row.row();sub.enabled=not record['builtin'];sub.operator('u1cs.preset_delete',text=tr('Удалить'))
            if not record['builtin']:box.operator('u1cs.preset_update',text=tr('Обновить текущими головками'))
            box.operator('u1cs.preset_edit',text=tr('+ Сохранить текущие как пресет')).new=True
            if head_presets.error():_draw_hint(box,head_presets.error(),True)
            transfer=box.column(align=True)
            transfer.operator_context='INVOKE_DEFAULT'
            valid=head_presets.idle(context);write=valid and not head_presets.error()
            row=transfer.row();row.enabled=write;op=row.operator('u1cs.preset_export',text=tr('Экспорт выбранного пресета'),icon='EXPORT');op.key=record['id'];op.whole_library=False
            row=transfer.row();row.enabled=write;row.operator('u1cs.preset_import',text=tr('Импорт пресета'),icon='IMPORT').whole_library=False
            row=transfer.row();row.enabled=write and bool(head_presets.cached());row.operator('u1cs.preset_export',text=tr('Экспорт всех пресетов'),icon='EXPORT').whole_library=True
            row=transfer.row();row.enabled=write;row.operator('u1cs.preset_import',text=tr('Импорт библиотеки'),icon='IMPORT').whole_library=True
            row=transfer.row();row.enabled=valid;row.operator('u1cs.preset_folder',text=tr('Открыть папку пресетов'),icon='FILE_FOLDER')
        elif tab == "PREP":
            b1=layout.box()
            row=b1.row();row.scale_y=1.3
            row.operator('u1cs.import_slicer_project',text=tr('Импорт настроек принтера из проекта 3MF'),icon='IMPORT').load_geometry=False
            b1.label(text=tr(f"{u1p.printer_name} · Сопло {u1p.nozzle_diameter} мм · Слой {u1p.layer_height_mm:g} мм"),icon='CHECKMARK' if u1p.slicer_project_file else 'INFO')
            if u1p.slicer_project_file:_draw_hint(b1,"Проект: "+u1p.slicer_project_file,True)
            lvl,c_title,c_tips,_=presets.analyze_material_compatibility(u1p.get_active_slots(include_support=True))
            if lvl!='OK':
                b1.label(text=tr(c_title),icon='ERROR' if lvl=='ERROR' else 'INFO')
                for t in c_tips:_draw_hint(b1,t,True)
            b1.prop(u1p,'prep_print_open',text=tr('Параметры печати'),icon='TRIA_DOWN' if u1p.prep_print_open else 'TRIA_RIGHT',emboss=False)
            if u1p.prep_print_open:
                b1.prop(u1p,'export_slicer',text=prop_text(u1p,'export_slicer'))
                b1.prop(u1p,'nozzle_diameter',expand=True,text=prop_text(u1p,'nozzle_diameter'))
                for attr in ('layer_height_mm','line_width_mm','min_island_area_mm2'):b1.prop(u1p,attr,text=prop_text(u1p,attr))
                b1.label(text=tr(f"Стол {u1p.bed_x_mm:g}×{u1p.bed_y_mm:g}×{u1p.bed_z_mm:g} мм"))
                if lvl=='OK':b1.label(text=tr(c_title),icon='CHECKMARK')

        elif tab == "SEG":
            prev_on = mesh_engine.is_preview_active()
            state = mesh_engine._PREVIEW
            obj = state['view'].source_object() if prev_on else saved_model.selected(context)
            kind = saved_model.kind(obj)
            local = bool(kind and not prev_on) or bool(state['saved'])
            recalc = state['keep_tools'] is not None
            if not prev_on:layout.operator("u1cs.import_slicer_project",text=tr("Открыть цветную модель 3MF")).load_geometry=True
            if not prev_on:
                from . import semantic_map as sem
                sem.draw_build(layout.box(),context)
            if not prev_on and quick_paint.can_prepare(context):_part_controls(layout,u1p,context)
            b1 = layout.box()
            if obj:
                b1.label(text=tr(obj.name), icon='MESH_DATA')
                n = state["n_segs"] if prev_on else obj.data.get("u1_region_count")
                info = f"{len(obj.data.polygons):,} граней"
                if n and (kind == 'SAVED' or prev_on) and isinstance(n, int):
                    info += f" · {n:,} сегм."
                b1.label(text=tr(info))
                if not kind and not prev_on:b1.label(text=tr(workflow.SOURCE_LABELS[workflow.color_source(obj)]))
            else:
                b1.label(text=tr("Выделите модель в окне 3D"),icon='INFO')
            if not prev_on and not local and quick_paint.can_prepare(context):
                b1.operator("u1cs.prepare_for_paint",text=tr("Без сегментации → Покрас"))
                b1.prop(u1p,"manual_base_head", text=prop_text(u1p,"manual_base_head"))
                if obj:b1.operator("u1cs.material_map",text=tr("По материалам → T1–T4"))
            if local:
                needs = state['repair'] if prev_on else kind == 'RECOVER'
                _draw_hint(b1,"Собрать недостающую разметку по данным и материалам T1–T4." if needs else
                           "Сохранённые цвета и границы выбранной модели.",True)
                row = b1.row()
                row.enabled = context.mode == 'OBJECT'
                row.scale_y = 1.4
                row.operator("u1cs.resume_edit",text=tr("Восстановить и править" if needs else "Продолжить покрас"),icon='GREASEPENCIL')
                b1.operator("u1cs.seg_preview_build",text=tr("Обновить предпросмотр" if prev_on else "Предпросмотр выделенной модели"),icon='HIDE_OFF')
                if prev_on:
                    if state["view"].error:
                        _draw_hint(b1,"Ошибка показа · " + state["view"].error[:64])
                    r = b1.row(align=True)
                    for key, title in (("SEGMENTS","Сегменты"),("TOOLHEADS","Цвета U1"),("ORIGINAL","Как есть")):
                        r.prop_enum(u1p, "seg_preview_mode", key, text=tr(title))
                    b1.prop(u1p, "seg_show_seams", text=prop_text(u1p,"seg_show_seams"))
                    b1.operator("u1cs.seg_preview_cancel", text=tr("Отменить предпросмотр"), icon='X')
                    _draw_hint(b1,"В окне 3D закройте просмотр клавишей Esc или Ctrl+Z.")
                else:
                    b1.prop(u1p,"seg_show_recalc", text=prop_text(u1p,"seg_show_recalc"))
                    if u1p.seg_show_recalc:
                        _draw_hint(b1,"Новые границы появятся на отдельной копии. Цвета граней сохранятся.")
            if not local or (not prev_on and u1p.seg_show_recalc):
                available,uv_on,repairable=mesh_engine.uv_panel_state(context)
                if not prev_on:
                    if not local:b1.prop(u1p,"seg_color_source", text=prop_text(u1p,"seg_color_source"))
                    b1.prop(u1p,"seg_method", text=prop_text(u1p,"seg_method"))
                    if not local and u1p.seg_method=="AUTO" and available:b1.prop(u1p,"uv_primary", text=prop_text(u1p,"uv_primary"))
                    if not local and not uv_on:
                        b1.prop(u1p,"palette_mode", text=prop_text(u1p,"palette_mode"));b1.prop(u1p,"delight_strength", text=prop_text(u1p,"delight_strength"))
                    b1.prop(u1p,"seg_copy_mode", text=prop_text(u1p,"seg_copy_mode"))
                if uv_on:
                    b1.label(text=tr("Текстура → ваши катушки"),icon='TEXTURE')
                    _draw_hint(b1,"Области определяются автоматически. Проверьте цвета на вкладке «Подгот.»",True)
                    if not prev_on:
                        b1.prop(u1p,"uv_bridge", text=prop_text(u1p,"uv_bridge"))
                        b1.prop(u1p,"uv_min_area", text=prop_text(u1p,"uv_min_area"))
                        b1.prop(u1p,"uv_shadow", text=prop_text(u1p,"uv_shadow"))
                        if repairable: b1.operator("u1cs.restore_uv",icon='FILE_REFRESH', text=op_text("u1cs.restore_uv"))
                        b1.operator("u1cs.texture_detail",icon='DUPLICATE', text=op_text("u1cs.texture_detail"))
                else:
                    b1.label(text=tr("1. Параметры сегментации"), icon='MOD_EXPLODE')
                    b1.prop(u1p, "seg_count", text=prop_text(u1p,"seg_count"))
                    if u1p.seg_method in ("SHAPE", "HYBRID","AUTO"):
                        b1.prop(u1p, "seg_shape_kind", expand=True, text=prop_text(u1p,"seg_shape_kind"))
                    if u1p.seg_method == "HYBRID":
                        b1.prop(u1p, "seg_hybrid_color_w", slider=True, text=prop_text(u1p,"seg_hybrid_color_w"))
                    if u1p.seg_method == "SHAPE" and u1p.seg_shape_kind == "CREASES":
                        b1.prop(u1p, "seg_crease_angle", text=prop_text(u1p,"seg_crease_angle"))
                    b1.prop(u1p, "seg_proxy_faces", text=prop_text(u1p,"seg_proxy_faces"))

                b2 = layout.box()
                b2.label(text=tr("Предварительный просмотр"),icon='HIDE_OFF')
                r_pv = b2.row()
                r_pv.scale_y = 1.3
                r_pv.enabled=bool(obj)
                r_pv.operator("u1cs.seg_preview_build", text=tr("Обновить превью" if prev_on else ("Новая разбивка" if local else "Предварительный просмотр")), icon='PLAY').fresh=bool(local or recalc)
                if prev_on: _draw_hint(b2, u1p.seg_status, True)

                if prev_on:
                    _draw_hint(b2, "В окне 3D закройте просмотр клавишей Esc или Ctrl+Z.", True)
                    if mesh_engine._PREVIEW["view"].error:
                        _draw_hint(b2, "Ошибка показа · " + mesh_engine._PREVIEW["view"].error[:64], True)
                    b2.prop(u1p, "seg_preview_mode", expand=True, text=prop_text(u1p,"seg_preview_mode"))
                    if not uv_on: b2.prop(u1p, "seg_explode_amount", slider=True, text=prop_text(u1p,"seg_explode_amount"))
                    b2.prop(u1p, "seg_show_seams", text=prop_text(u1p,"seg_show_seams"))
                    if not uv_on: b2.operator("u1cs.seg_auto_count", text=tr("Авто-подбор числа сегментов"), icon='AUTO')
                    r_cf = b2.row(align=True)
                    r_cf.scale_y = 1.35
                    r_cf.operator("u1cs.seg_confirm", text=tr("Создать копию" if recalc else "Подтвердить → Покрас"), icon='CHECKMARK')
                    r_cf.operator("u1cs.seg_preview_cancel", text=tr("Отмена"), icon='X')

        elif tab == "EDIT":
            act=context.active_object
            has_seg=bool(act and act.type=='MESH' and not mesh_engine.is_service_obj(act) and mesh_engine.has_mesh_segments(act))
            from . import volume_paint, volume_live
            outer=layout.row(align=True)
            nav=outer.column(align=True)
            for code,label in [('OBJECTS','Объекты'),('BRUSH','Кисть'),('LASSO','Лассо'),('VOLUME','Объём'),('SEGMENTS','Заливка'),('AREA','Граница'),('CLEANUP','Очистка')]:
                row=nav.row(align=True);row.scale_y=1.5;row.prop_enum(u1p,'edit_tool_tab',code,text=tr(label))
            body=outer.column(align=True).box();tool=u1p.edit_tool_tab;selected_slot=int(u1p.edit_active_toolhead)
            if has_seg:body.label(text=tr(f"{act.data.get('u1_region_count','—')} сегм. · T{selected_slot}"))
            elif saved_model.kind(act)=='RECOVER':body.operator('u1cs.resume_edit',text=tr('Восстановить и править'))
            elif tool!='VOLUME':
                _draw_hint(body,'Первый инструмент создаст рабочую копию.' if quick_paint.can_prepare(context) else 'Выберите модель Blender.',True)
                if quick_paint.can_prepare(context):body.prop(u1p,'manual_base_head', text=prop_text(u1p,'manual_base_head'))
            if tool=='OBJECTS':
                from . import semantic_map as sem
                sem.draw_objects(body,context)
            elif tool=='VOLUME':
                maskbox=body
                maskbox.label(text=tr("Покраска объёмом"),icon='MOD_BOOLEAN')
                maskbox.prop(u1p,"volume_mask_object",text=tr("Фигура"))
                mk=volume_paint.active_mask(context)
                if mk:maskbox.label(text=tr(f"T{volume_paint.mask_head(mk)} · "+("скрыта" if mk.hide_get() else "готова")))
                maskbox.operator("u1cs.mark_volume_mask",text=tr(f"Назначить фигуру → T{u1p.edit_active_toolhead}"))
                if mk:maskbox.operator("u1cs.select_volume_mask",text=tr("Показать / выбрать фигуру"))
                if volume_paint.marked(act):maskbox.operator("u1cs.unmark_volume_mask",text=tr("Снять роль фигуры"))
                if mk:
                    maskbox.prop(u1p,"volume_target_object",text=tr("Цель"))
                    maskbox.operator("u1cs.volume_target",text=tr("Перейти к модели" if volume_paint.marked(act) else "Запомнить модель как цель"))
                    maskbox.prop(u1p,"volume_live_preview", text=prop_text(u1p,"volume_live_preview"))
                    if u1p.volume_live_preview:
                        maskbox.prop(u1p,"volume_preview_xray", text=prop_text(u1p,"volume_preview_xray"))
                        maskbox.prop(u1p,"volume_preview_opacity",text=tr("Плотность фигуры"))
                        live_status=volume_live.status(context)
                        if live_status:_draw_hint(maskbox,live_status,True)
                maskbox.prop(u1p,"volume_paint_mode",text=tr("Режим"))
                if u1p.volume_paint_mode=="PERIMETER":
                    maskbox.prop(u1p,"volume_perimeter_mm", text=prop_text(u1p,"volume_perimeter_mm"))
                    _draw_hint(maskbox,"Наружный рельеф сохраняется, внутренний отступ приближённый.",True)
                if u1p.volume_paint_mode!="SURFACE":
                    if not (act and act.type=="MESH" and act.data.get("u1_solid_joined",False)):
                        maskbox.prop(u1p,"volume_base_head", text=prop_text(u1p,"volume_base_head"))
                    maskbox.prop(u1p,"volume_separate_meshes", text=prop_text(u1p,"volume_separate_meshes"))
                    _draw_hint(maskbox,"Отдельные меши." if u1p.volume_separate_meshes else "Один значок; внутренние объёмы сохраняются.",True)
                rvol=maskbox.row()
                rvol.operator_context='INVOKE_REGION_WIN'
                rvol.enabled=volume_paint.can_preview(context) or bool(mk and quick_paint.can_prepare(context))
                rvol.operator("u1cs.choose_paint_tool",text=tr("Точная проверка → покраска"),icon='MOD_BOOLEAN').tool="VOLUME"
                _draw_hint(maskbox,"Назначьте фигуру, переместите на цель и запустите точную проверку. Enter применяет окраску.",True)
            elif tool=='LASSO' and u1p.edit_lasso_mode=='RELIEF':
                body.prop(u1p,'edit_lasso_mode',text='',expand=True)
                body.prop(u1p,'relief_base_mode',text=tr('Форма основания'))
                body.prop(u1p,'relief_base_tol',text=tr('Допуск основания'))
                body.prop(u1p,'relief_max_height',text=tr('Макс. высота рельефа'))
                body.prop(u1p,'relief_snap',text=tr('Привязка к основанию'))
                body.prop(u1p,'relief_walls',text=tr('Включать боковые стенки'))
                body.prop(u1p,'relief_preview',text=tr('Предпросмотр выделения'))
                body.prop(u1p,'edit_auto_join',text=tr('Сливать соседние'))
                row=body.row();row.enabled=quick_paint.can_prepare(context);row.operator_context='INVOKE_REGION_WIN'
                row.operator('u1cs.choose_paint_tool',text=tr('Лассо по рельефу')).tool='RELIEF_LASSO'
                _draw_hint(body,'Основание → обводка → Enter. Shift+ЛКМ опора · колесо допуск',True)
            elif tool=='LASSO' and u1p.edit_lasso_mode=='DETAIL':
                body.prop(u1p,'edit_lasso_mode',text='',expand=True)
                body.prop(u1p,'detail_contour_mode',text='',expand=True)
                body.prop(u1p,'detail_sensitivity',text=tr('Чувствительность к границам'))
                body.prop(u1p,'detail_fill',text=tr('Заполнение детали'))
                body.prop(u1p,'detail_step_mm',text=tr('Шаг границы детали'))
                body.prop(u1p,'detail_walls',text=tr('Включать скрытые боковины'))
                body.prop(u1p,'detail_color',text=tr('Учитывать текущие цвета'))
                body.prop(u1p,'detail_auto_bg',text=tr('Автофон по контуру'))
                body.prop(u1p,'edit_auto_join',text=tr('Сливать соседние'))
                row=body.row();row.enabled=quick_paint.can_prepare(context);row.operator_context='INVOKE_REGION_WIN'
                row.operator('u1cs.choose_paint_tool',text=tr('Лассо по детали')).tool='DETAIL_LASSO'
                _draw_hint(body,'Клики/штрихи → Enter замкнуть → клик по детали → колесо → Enter покрасить' if u1p.detail_contour_mode=='HYBRID' else 'Обводка → клик → колесо ± площадь → Enter применить',True)
                row=body.row();row.enabled=quick_paint.is_workable(context.active_object) and quick_paint.idle(context);row.operator_context='INVOKE_REGION_WIN'
                row.operator('u1cs.choose_paint_tool',text=tr('Изменить уже окрашенный сегмент')).tool='AREA'
            elif tool in {'BRUSH','LASSO'}:
                if tool=='LASSO':body.prop(u1p,'edit_lasso_mode',text='',expand=True)
                body.label(text=tr('Покраска кистью' if tool=='BRUSH' else 'Покраска лассо'))
                if tool=='BRUSH':body.prop(u1p,'edit_brush_radius', text=prop_text(u1p,'edit_brush_radius'))
                else:body.prop(u1p,'edit_lasso_shape',text=tr('Форма'))
                body.prop(u1p,'edit_brush_xray',text=tr('Насквозь (X-Ray)'))
                body.prop(u1p,'edit_exact_edge', text=prop_text(u1p,'edit_exact_edge'));body.prop(u1p,'edit_auto_join',text=tr('Сливать соседние'))
                row=body.row();row.enabled=quick_paint.can_prepare(context);row.operator_context='INVOKE_REGION_WIN'
                button=row.operator('u1cs.choose_paint_tool',text=tr(('Кисть' if tool=='BRUSH' else 'Лассо')+f' → T{selected_slot}'))
                button.tool=tool;button.keep_lasso_shape=True
            elif tool=='SEGMENTS':
                body.label(text=tr('ЗАЛИВКА ОБЛАСТЕЙ'))
                body.prop(u1p,'edit_segment_mode',text='',expand=True)
                if u1p.edit_segment_mode=='SMART':
                    body.prop(u1p,'fill_mode',text=tr('Определение границ'))
                    if u1p.fill_mode!='COLOR':body.prop(u1p,'fill_angle',text=tr('Угол границы'))
                    if u1p.fill_mode in ('AUTO','RELIEF'):body.prop(u1p,'fill_tolerance',text=tr('Допуск рельефа'))
                    if u1p.fill_mode=='AUTO':body.prop(u1p,'fill_auto_color',text=tr('Учитывать исходный цвет'))
                    if u1p.fill_mode=='COLOR' or (u1p.fill_mode=='AUTO' and u1p.fill_auto_color):body.prop(u1p,'fill_color_tol',text=tr('Допуск ΔE'))
                    body.prop(u1p,'fill_scope',text='')
                    if u1p.fill_scope=='LOCAL':body.prop(u1p,'fill_radius',text=tr('Радиус поиска'))
                    body.prop(u1p,'fill_hover',text=tr('Предпросмотр при наведении'))
                    body.prop(u1p,'fill_xray',text=tr('Насквозь (X-Ray)'))
                    row=body.column(align=True);row.enabled=quick_paint.can_prepare(context);row.operator_context='INVOKE_REGION_WIN'
                    row.operator('u1cs.choose_paint_tool',text=tr('Умная заливка')).tool='SMART_FILL'
                    row.operator('u1cs.choose_paint_tool',text=tr('Заполнить все углубления')).tool='FLOOR_FILL'
                elif u1p.edit_segment_mode=='DETAIL':_part_controls(body,u1p,context)
                else:
                    row=body.row();row.enabled=quick_paint.can_prepare(context);row.operator_context='INVOKE_REGION_WIN';row.operator('u1cs.choose_paint_tool',text=tr('Покрасить кликом')).tool='REGION'
                row=body.column(align=True);row.enabled=quick_paint.can_prepare(context);row.operator_context='INVOKE_REGION_WIN'
                row.operator('u1cs.choose_paint_tool',text=tr('Объединить')).tool='MERGE';row.operator('u1cs.choose_paint_tool',text=tr('Ножницы')).tool='KNIFE'
                if u1p.edit_segment_mode!='SMART':body.prop(u1p,'edit_brush_xray',text=prop_text(u1p,'edit_brush_xray'))
                body.prop(u1p,'edit_auto_join',text=tr('Сливать соседние'))
            elif tool=='AREA':
                body.prop(u1p,'edit_area_step_mm', text=prop_text(u1p,'edit_area_step_mm'));body.prop(u1p,'edit_area_smooth', text=prop_text(u1p,'edit_area_smooth'));body.prop(u1p,'edit_exact_edge', text=prop_text(u1p,'edit_exact_edge'));body.prop(u1p,'edit_brush_xray', text=prop_text(u1p,'edit_brush_xray'))
                if u1p.edit_area_smooth:body.prop(u1p,'edit_area_smooth_passes', text=prop_text(u1p,'edit_area_smooth_passes'))
                row=body.row();row.enabled=quick_paint.can_prepare(context);row.operator_context='INVOKE_REGION_WIN';row.operator('u1cs.choose_paint_tool',text=tr('Изменить площадь')).tool='AREA'
                _draw_hint(body,'Колесо ± площадь · S сгладить · Enter',True)
            elif tool=='CLEANUP':
                from . import color_cleanup
                body.prop(u1p,'cleanup_mode',text=tr('Область'))
                body.prop(u1p,'cleanup_area_mm2', text=prop_text(u1p,'cleanup_area_mm2'))
                body.prop(u1p,'cleanup_protect_pins', text=prop_text(u1p,'cleanup_protect_pins'))
                body.prop(u1p,'cleanup_protect_thin', text=prop_text(u1p,'cleanup_protect_thin'))
                body.prop(u1p,'cleanup_xray', text=prop_text(u1p,'cleanup_xray'))
                row=body.row();row.enabled=color_cleanup.ready(context);row.operator_context='INVOKE_REGION_WIN'
                row.operator('u1cs.cleanup_colors',text=tr('Выбрать сегмент' if u1p.cleanup_mode=='SELECTED' else 'Найти островки'))
                _draw_hint(body,'Колесо — порог · Enter — применить · Esc — отменить',True)
                if u1p.cleanup_protect_pins and act and act.get('u1cs_solid_group'):_draw_hint(body,'После объёмной покраски все грани могут быть закреплены. При необходимости отключите защиту.',True)
            if workflow.source_of(act) and not u1p.compare_work:layout.operator("u1cs.compare_original",text=tr("Сравнить с исходником"))
            layout.prop(u1p,'edit_model_options',text=tr('Модель и отображение'),icon='TRIA_DOWN' if u1p.edit_model_options else 'TRIA_RIGHT',emboss=False)
            if u1p.edit_model_options:
                box=layout.box();box.operator('u1cs.import_slicer_project',text=tr('Открыть цветной 3MF')).load_geometry=True
                box.prop(u1p,'edit_view_mode',expand=True, text=prop_text(u1p,'edit_view_mode'));box.prop(u1p,'edit_show_seams', text=prop_text(u1p,'edit_show_seams'))
                box.operator('u1cs.isolate_head',text=tr(f'Изолировать T{selected_slot}'))
                box.prop(u1p,'edit_replace_from', text=prop_text(u1p,'edit_replace_from'))
                box.operator('u1cs.replace_head',text=tr(f'Заменить T{u1p.edit_replace_from} → T{selected_slot}'))
                row=box.row(align=True)
                for i in range(1,5):row.prop(u1p,f'edit_protect_t{i}',text=tr(f'T{i}'),toggle=True)
                box.operator('u1cs.paint_selected',text=tr('Залить выделенные'))
                box.operator('u1cs.check_color_detail', text=op_text('u1cs.check_color_detail'))

                if has_seg and act.get('u1cs_orig_name') and mesh_engine.has_base_texture(act,linked=True):box.operator('u1cs.restore_uv',icon='FILE_REFRESH', text=op_text('u1cs.restore_uv'))
                if has_seg and 'u1_fixed_tool' in act.data.attributes:box.operator('u1cs.uv_unpin',text=tr('Снять все закрепления'))
                if has_seg and act.get('u1cs_orig_name'):box.operator('u1cs.edit_auto_color_segments',text=tr('Перекрасить с текстуры ОРИГ'))

        elif tab == "EXPORT":
            meshes = export_3mf_u1.collect_target_meshes(context)
            b1 = layout.box()
            b1.label(text=tr("Экспорт .3MF с сохранением цветов"), icon='EXPORT')
            b1.operator("u1cs.check_color_detail", text=op_text("u1cs.check_color_detail"))
            missing=any(not o.data.attributes.get("u1_tool_id") for o in meshes)
            if missing:_draw_hint(b1,"Выбраны неокрашенные модели. Сначала подготовьте покрас.",True)
            b1.prop(u1p, "export_mode", expand=True, text=prop_text(u1p,"export_mode"))
            if any(o.get("u1cs_solid_group") for o in meshes):
                _draw_hint(b1,"Экспортируются все физические части сборки с назначенными головами.",True)
            if u1p.export_mode != "UNIVERSAL_3MF":
                b1.prop(u1p, "export_slicer", text=prop_text(u1p,"export_slicer"))
            b1.label(text=tr("Выберите профили печати в слайсере / Select profiles in slicer"))
            b1.prop(u1p, "export_drop_to_bed", text=prop_text(u1p,"export_drop_to_bed"))
            b1.prop(u1p, "export_center_bed", text=prop_text(u1p,"export_center_bed"))
            b1.prop(u1p, "export_lay_back_flat", text=prop_text(u1p,"export_lay_back_flat"))
            b1.prop(u1p, "export_auto_version", text=prop_text(u1p,"export_auto_version"))
            b1.prop(u1p, "export_save_spool_txt", text=prop_text(u1p,"export_save_spool_txt"))

            r_dir = b1.row(align=True)
            r_dir.prop(u1p, "export_dir", text=tr(""))
            r_dir.operator("u1cs.open_export_folder", text=tr(""), icon='FILE_FOLDER')

            if meshes:
                out_dir = export_3mf_u1.resolve_export_dir(u1p)
                bn = export_3mf_u1.build_export_basename(meshes, u1p)
                np_f = export_3mf_u1.resolve_export_path(out_dir, bn, "3mf", auto_version=bool(u1p.export_auto_version))
                b1.label(text=tr(os.path.basename(np_f)), icon='FILE_3D')
            else:
                b1.label(text=tr("Выделите модель для экспорта"), icon='ERROR')

            r_e = b1.row()
            r_e.scale_y = 1.4
            r_e.enabled=bool(meshes) and not missing
            r_e.operator("u1cs.export_3mf", text=tr("Экспорт .3MF для печати"), icon='EXPORT')
            row=b1.row();row.enabled=bool(meshes) and not missing
            row.operator("u1cs.export_3mf_as", text=tr("Сохранить .3MF как…"), icon='FILE_NEW')
            if u1p.export_last_file:
                b1.label(text=tr(f"Сохранено: {u1p.export_last_file}"), icon='CHECKMARK')

        foot = layout.row()
        foot.scale_y = 0.8
        foot.label(text="DCPS 2.3.11")


def _iter_panel_subclasses(base_cls=Panel):
    result, seen = [], set()

    def _walk(cls):
        for sub in cls.__subclasses__():
            if sub not in seen:
                seen.add(sub)
                result.append(sub)
                _walk(sub)

    _walk(base_cls)
    return result


def _collect_other_custom_v3d_panels():
    raw_panels = []
    for cls in _iter_panel_subclasses(Panel):
        if cls in (U1CS_PT_Classic, U1CS_PT_Tab) or not getattr(cls, "is_registered", False):
            continue
        if getattr(cls, "bl_space_type", "") != 'VIEW_3D' or getattr(cls, "bl_region_type", "") != 'UI':
            continue
        mod = getattr(cls, "__module__", "") or ""
        if mod.startswith("bl_ui") or mod.startswith("bl_operators") or mod == "__main__":
            continue
        if (getattr(cls, "bl_category", "") or "") in _BUILTIN_V3D_TABS:
            continue
        raw_panels.append(cls)

    id_to_cls = {getattr(c, "bl_idname", c.__name__): c for c in raw_panels}

    def _depth(cls):
        d, curr, vis = 0, cls, {cls}
        while d < 16:
            parent = id_to_cls.get(getattr(curr, "bl_parent_id", "") or "")
            if parent is None or parent in vis:
                break
            vis.add(parent)
            curr = parent
            d += 1
        return d

    return sorted(raw_panels, key=_depth)


def apply_panel_placement(context=None, raise_other_tabs=True):
    global _PANEL_UPDATING
    if _PANEL_UPDATING:
        return "Уже обновляется"
    _PANEL_UPDATING = True
    try:
        p = prefs.get_addon_prefs(context)
        loc_mode = p.panel_location if p else "TAB_TOP"
        custom_name = (p.custom_tab_name.strip() if p and p.custom_tab_name else "") or "DCPS"
        custom_order = int(p.panel_order) if p else 0
        use_card = smart_ui.is_card_mode_enabled(context)

        if loc_mode == "ITEM_TOP":
            target_cat, target_order, do_raise = "Item", custom_order, False
        elif loc_mode == "TOOL_TOP":
            target_cat, target_order, do_raise = "Tool", custom_order, False
        elif loc_mode == "TAB_DEFAULT":
            target_cat, target_order, do_raise = custom_name, 0, False
        else:
            target_cat, target_order, do_raise = custom_name, 0, bool(raise_other_tabs)

        for p_cls in (U1CS_PT_Classic, U1CS_PT_Tab):
            if getattr(p_cls, "is_registered", False):
                try:
                    bpy.utils.unregister_class(p_cls)
                except Exception:
                    pass

        if use_card:
            U1CS_PT_Tab.bl_category = target_cat
            bpy.utils.register_class(U1CS_PT_Tab)
            smart_ui.retint_from_prefs(context)
            smart_ui.register_draw()
        else:
            smart_ui.clear_draw()
            U1CS_PT_Classic.bl_category = target_cat
            U1CS_PT_Classic.bl_order = target_order
            bpy.utils.register_class(U1CS_PT_Classic)

        reordered_cnt = 0
        # Never unregister panels owned by other add-ons.
        smart_ui.redraw_all_view3d()
        ui_mode = "Smart Card UI" if use_card else "Классическая панель"
        return f"{ui_mode} · вкладка «{target_cat}»"
    finally:
        _PANEL_UPDATING = False


def unregister_panels():
    for p_cls in (U1CS_PT_Classic, U1CS_PT_Tab):
        try:
            if getattr(p_cls, "is_registered", False):
                bpy.utils.unregister_class(p_cls)
        except Exception:
            pass
