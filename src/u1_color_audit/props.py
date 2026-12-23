# -*- coding: utf-8 -*-
# Modified for the UV Color audit build, 2026-12-16. See NOTICE.txt.
"""Свойства сцены для Snapmaker U1 Color Studio v2.0 (4 вкладки: Подготовка → Сегментация → Редактирование → Экспорт)."""

from .i18n import tr, english, items, prop_text, op_text

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import PropertyGroup

from . import presets, lasso_shapes


def _on_head_color(self,context,head):
    # Keep stored viewport object color in sync as well as the live GPU
    # overlay. Do not touch the cutter's actual mesh/materials.
    scene=self.id_data
    if not isinstance(scene,bpy.types.Scene):return
    value=(*getattr(self,f"t{head}_color"),1.)
    for obj in scene.objects:
        if obj.get("u1cs_volume_mask") and obj.get("u1cs_mask_head")==head and obj.is_editable:
            obj.color=value

def _on_nozzle_update(self, context):
    info = presets.NOZZLE_DB.get(self.nozzle_diameter, presets.NOZZLE_DB["0.4"])
    self.line_width_mm = info["line_w_mm"]
    self.layer_height_mm = info["layer_h_mm"]
    self.min_island_area_mm2 = info["min_island_mm2"]


def _on_seg_count_update(self, context):
    try:
        from . import mesh_engine
        if mesh_engine.is_preview_active():
            mesh_engine.update_preview_from_hierarchy(context)
    except Exception:
        pass


def _on_seg_preview_mode_update(self, context):
    try:
        from . import mesh_engine
        if mesh_engine.is_preview_active():
            mesh_engine.apply_preview_display_mode(context)
    except Exception:
        pass


def _on_seg_explode_update(self, context):
    try:
        from . import mesh_engine
        if mesh_engine.is_preview_active():
            mesh_engine.update_preview_explode(context, self.seg_explode_amount)
    except Exception:
        pass


def _on_seg_seams_vis_update(self, context):
    try:
        from . import smart_ui
        smart_ui.redraw_all_view3d()
    except Exception:
        pass


def _on_edit_view_mode_update(self, context):
    try:
        from . import mesh_engine
        obj = context.active_object
        if obj and obj.type == 'MESH' and mesh_engine.has_mesh_segments(obj):
            mesh_engine.apply_mesh_view_mode(obj, self, context)
    except Exception:
        pass


def _on_tab_changed(self, context):
    # A saved preview has no pending changes. Release it before editing or exporting.
    from . import mesh_engine, smart_ui
    self.head_presets_open=False
    smart_ui._STATE["scroll"]=0.0
    if mesh_engine._PREVIEW.get('isolate_head') or (self.active_tab != 'SEG' and mesh_engine._PREVIEW.get('saved')):
        mesh_engine.cancel_preview(context)
        smart_ui.redraw_all_view3d()


class U1CS_Properties(PropertyGroup):
    # --- 4 ЧИСТЫЕ ВКЛАДКИ ---
    active_tab: EnumProperty(
        name=english("Вкладка"),
        items=items([
            ("PREP", "Подгот.", "Импорт проекта слайсера (.3mf), размер сопла, настройка 4 голов T1–T4 и палитры", 'PREFERENCES', 0),
            ("SEG", "Сегм.", "Выбор числа сегментов, способа (Цвет/Форма/Гибрид), 3D-превью со взрыв-схемой и подтверждение", 'MOD_EXPLODE', 1),
            ("EDIT", "Покрас", "Лассо, кисть и покраска сегментов T1–T4, объединение и ножницы", 'SCULPTMODE_HLT', 2),
            ("EXPORT", "Экспорт", "Экспорт .3MF с сохранением цветов и пластиков T1–T4 для Snapmaker Orca", 'EXPORT', 3),
        ]),
        default="PREP", update=_on_tab_changed,
    )

    # ===== ВКЛАДКА 1: ПОДГОТОВКА (Принтер, Слайсер, Сопло, 4 головы T1–T4) =====
    prep_print_open: BoolProperty(name=english("Параметры печати"),default=False,options={'SKIP_SAVE'})
    printer_name: StringProperty(name=english("Принтер"), default="Snapmaker U1")
    bed_x_mm: FloatProperty(name=english("Стол X (мм)"), default=270.0, min=50.0, max=1000.0)
    bed_y_mm: FloatProperty(name=english("Стол Y (мм)"), default=270.0, min=50.0, max=1000.0)
    bed_z_mm: FloatProperty(name=english("Стол Z (мм)"), default=270.0, min=50.0, max=1000.0)

    slicer_project_file: StringProperty(name=english("Проект слайсера"), default="")
    slicer_summary: StringProperty(
        name=english("Профиль печати"),
        default="Snapmaker U1 · Сопло 0.4 мм · Стол 270×270×270 мм",
    )

    nozzle_diameter: EnumProperty(
        name=english("Размер сопла"),
        description=(
            english("Диаметр сопла на принтере — автоматически рассчитывает минимальный размер цветных деталей (пятен):\n"
            "• 0.2 мм — ювелирные детали (мин. пятно 0.35 мм²).\n"
            "• 0.4 мм — стандарт Snapmaker U1 (мин. пятно 1.2 мм²).\n"
            "• 0.6–0.8 мм — быстрая крупная печать.")
        ),
        items=items(presets.NOZZLE_ENUM_ITEMS),
        default="0.4",
        update=_on_nozzle_update,
    )
    layer_height_mm: FloatProperty(
        name=english("Высота слоя (мм)"),
        description=english("Высота слоя печати (автоматически считывается из проекта слайсера .3mf или от диаметра сопла)"),
        default=0.20,
        min=0.04,
        max=0.60,
        step=2,
        precision=2,
    )
    line_width_mm: FloatProperty(
        name=english("Ширина линии (мм)"),
        description=english("Ширина экструзии (автоматически подбирается под сопло или из проекта слайсера)"),
        default=0.42,
        min=0.16,
        max=1.20,
        step=2,
        precision=2,
    )
    min_island_area_mm2: FloatProperty(
        name=english("Мин. деталь сопла (мм²)"),
        description=english("Минимальная площадь цветного фрагмента под выбранное сопло: меньшие «брызги» автоматически сливаются с соседом"),
        default=1.20,
        min=0.0,
        max=25.0,
        step=10,
        precision=2,
    )

    palette_preset: EnumProperty(
        name=english("Пресет катушек"),
        description=english("Готовые наборы цветов и пластиков для 4 голов Snapmaker U1"),
        items=items(presets.PALETTE_PRESET_ITEMS),
        default="CLASSIC_4C_PLA",
    )

    palette_mode: EnumProperty(
        name=english("Режим цветов"),
        description=(
            english("Как подбирать цвета для T1–T4 при сегментации:\n"
            "• Подобрать с модели — алгоритм сам вытянет главные цвета текстуры в активные головы (учитывая замочки Lock).\n"
            "• Строго мои катушки — красит сегменты ТОЛЬКО в те цвета, которые вы задали или импортировали из слайсера.")
        ),
        items=items([
            ("AUTO_LAB", "С модели (Авто)", "Автопоиск главных цветов текстуры в CIE Lab (с учётом Lock)"),
            ("MATCH_SPOOLS", "Мои катушки", "Красить строго в заданные / импортированные цвета T1–T4"),
        ]),
        default="MATCH_SPOOLS",
    )

    delight_strength: FloatProperty(
        name=english("Убрать тени текстуры"),
        description=english("Осветляет запечённые тени в складках (Meshy/Tripo AI), чтобы тени не превращались в чёрный пластик (0.25–0.45 оптимально)"),
        default=0.25,
        min=0.0,
        max=0.80,
        step=5,
        precision=2,
    )

    work_on_duplicate: BoolProperty(
        name=english("Дубликат справа от ОРИГ"),
        description=(
            english("ВКЛ (реком.): при подтверждении сегментации исходная модель подписывается «ОРИГ» и остаётся на месте, "
            "а рабочий дубликат сдвигается вправо (+X) на ширину модели, чтобы не перекрывать оригинал.")
        ),
        default=True,
    )

    # 4 головы принтера (T1..T4)
    t1_enabled: BoolProperty(name=english("T1"), default=True)
    t1_color: FloatVectorProperty(name=english("Цвет T1"), subtype='COLOR', size=3, min=0.0, max=1.0, default=(0.88, 0.88, 0.84), update=lambda self,ctx: _on_head_color(self,ctx,1))
    t1_type: EnumProperty(name=english("Пластик T1"), items=items(presets.FILAMENT_ENUM_ITEMS), default="PLA")
    t1_role: EnumProperty(name=english("Роль T1"), items=items(presets.ROLE_ENUM_ITEMS), default="MODEL")
    t1_name: StringProperty(name=english("Имя T1"), default="Белый")
    t1_locked: BoolProperty(name=english("Lock T1"), default=False)
    t1_nozzle_c: IntProperty(name=english("Сопло T1 °C"), default=210, min=150, max=350)
    t1_bed_c: IntProperty(name=english("Стол T1 °C"), default=55, min=20, max=130)
    t1_profile: StringProperty(name=english("Профиль T1"), default="Snapmaker PLA")
    t1_profile_json: StringProperty(default="", options={"HIDDEN"}, description=english("Импортированный JSON профиля катушки"))
    t1_pct: FloatProperty(name=english("% T1"), default=0.0)
    t1_faces: IntProperty(name=english("Граней T1"), default=0)

    t2_enabled: BoolProperty(name=english("T2"), default=True)
    t2_color: FloatVectorProperty(name=english("Цвет T2"), subtype='COLOR', size=3, min=0.0, max=1.0, default=(0.015, 0.015, 0.02), update=lambda self,ctx: _on_head_color(self,ctx,2))
    t2_type: EnumProperty(name=english("Пластик T2"), items=items(presets.FILAMENT_ENUM_ITEMS), default="PLA")
    t2_role: EnumProperty(name=english("Роль T2"), items=items(presets.ROLE_ENUM_ITEMS), default="ACCENT")
    t2_name: StringProperty(name=english("Имя T2"), default="Чёрный")
    t2_locked: BoolProperty(name=english("Lock T2"), default=False)
    t2_nozzle_c: IntProperty(name=english("Сопло T2 °C"), default=210, min=150, max=350)
    t2_bed_c: IntProperty(name=english("Стол T2 °C"), default=55, min=20, max=130)
    t2_profile: StringProperty(name=english("Профиль T2"), default="Snapmaker PLA")
    t2_profile_json: StringProperty(default="", options={"HIDDEN"}, description=english("Импортированный JSON профиля катушки"))
    t2_pct: FloatProperty(name=english("% T2"), default=0.0)
    t2_faces: IntProperty(name=english("Граней T2"), default=0)

    t3_enabled: BoolProperty(name=english("T3"), default=True)
    t3_color: FloatVectorProperty(name=english("Цвет T3"), subtype='COLOR', size=3, min=0.0, max=1.0, default=(0.58, 0.022, 0.018), update=lambda self,ctx: _on_head_color(self,ctx,3))
    t3_type: EnumProperty(name=english("Пластик T3"), items=items(presets.FILAMENT_ENUM_ITEMS), default="PLA")
    t3_role: EnumProperty(name=english("Роль T3"), items=items(presets.ROLE_ENUM_ITEMS), default="ACCENT")
    t3_name: StringProperty(name=english("Имя T3"), default="Красный")
    t3_locked: BoolProperty(name=english("Lock T3"), default=False)
    t3_nozzle_c: IntProperty(name=english("Сопло T3 °C"), default=210, min=150, max=350)
    t3_bed_c: IntProperty(name=english("Стол T3 °C"), default=55, min=20, max=130)
    t3_profile: StringProperty(name=english("Профиль T3"), default="Snapmaker PLA")
    t3_profile_json: StringProperty(default="", options={"HIDDEN"}, description=english("Импортированный JSON профиля катушки"))
    t3_pct: FloatProperty(name=english("% T3"), default=0.0)
    t3_faces: IntProperty(name=english("Граней T3"), default=0)

    t4_enabled: BoolProperty(name=english("T4"), default=True)
    t4_color: FloatVectorProperty(name=english("Цвет T4"), subtype='COLOR', size=3, min=0.0, max=1.0, default=(0.82, 0.48, 0.018), update=lambda self,ctx: _on_head_color(self,ctx,4))
    t4_type: EnumProperty(name=english("Пластик T4"), items=items(presets.FILAMENT_ENUM_ITEMS), default="PLA")
    t4_role: EnumProperty(name=english("Роль T4"), items=items(presets.ROLE_ENUM_ITEMS), default="ACCENT")
    t4_name: StringProperty(name=english("Имя T4"), default="Жёлтый")
    t4_locked: BoolProperty(name=english("Lock T4"), default=False)
    t4_nozzle_c: IntProperty(name=english("Сопло T4 °C"), default=210, min=150, max=350)
    t4_bed_c: IntProperty(name=english("Стол T4 °C"), default=55, min=20, max=130)
    t4_profile: StringProperty(name=english("Профиль T4"), default="Snapmaker PLA")
    t4_profile_json: StringProperty(default="", options={"HIDDEN"}, description=english("Импортированный JSON профиля катушки"))
    t4_pct: FloatProperty(name=english("% T4"), default=0.0)
    t4_faces: IntProperty(name=english("Граней T4"), default=0)

    # ===== ВКЛАДКА 2: СЕГМЕНТАЦИЯ =====
    seg_color_source: EnumProperty(
        name=english("Источник цвета"), items=items([
            ("AUTO","Автоматически","Текстура, затем цвета вершин, затем материалы"),
            ("TEXTURE","UV-текстура","Цвет изображения Base Color"),
            ("MATERIALS","Материалы","Цвета назначенных материалов Blender"),
            ("VERTEX","Цвета вершин","Цветовой атрибут сетки"),
            ("NONE","Без цвета","Разметить геометрию, не анализируя исходный цвет"),
        ]), default="AUTO")
    seg_copy_mode: EnumProperty(name=english("Рабочая копия"),
        items=items([("HIDDEN","На месте","Скрыть исходник, работать на копии в той же позиции"),
               ("SIDE","Рядом","Сохранить исходник рядом для сравнения")]),default="HIDDEN")
    manual_base_head: EnumProperty(name=english("Основа ручной покраски"),
        items=items([("AUTO","Авто","Сохранить приближённые исходные цвета; для меша без цвета — другая включённая голова"),
               *[(str(i),f"T{i}","Одноцветная основа") for i in range(1,5)]]),default="AUTO")
    edit_replace_from: EnumProperty(name=english("Заменить цвет"),items=items([(str(i),f"T{i}","") for i in range(1,5)]),default="1")
    edit_protect_t1: BoolProperty(name=english("Защитить T1"),default=False)
    edit_protect_t2: BoolProperty(name=english("Защитить T2"),default=False)
    edit_protect_t3: BoolProperty(name=english("Защитить T3"),default=False)
    edit_protect_t4: BoolProperty(name=english("Защитить T4"),default=False)
    compare_work: PointerProperty(type=bpy.types.Object,options={'HIDDEN'})
    compare_source: PointerProperty(type=bpy.types.Object,options={'HIDDEN'})
    compare_source_hidden: BoolProperty(default=True,options={'HIDDEN'})
    compare_source_selected: BoolProperty(default=False,options={'HIDDEN'})
    seg_show_recalc: BoolProperty(name=english("Параметры новой разбивки"), default=False, options={'SKIP_SAVE'},
        description=english("Изменить границы сегментов на отдельной копии, сохранив текущие цвета граней"))
    uv_primary: BoolProperty(name=english("Цвета из текстуры"),default=True,
        description=english("Для Meshy с прямой текстурой Base Color. Назначает ваши катушки на исходных треугольниках, число областей определяется автоматически. Выключите для классических режимов"))
    uv_min_area: FloatProperty(name=english("Убрать пятна до (мм²)"),default=0.20,min=0,max=5,precision=2,step=5,
        description=english("Присоединить пятна меньше этой площади к соседям по длине общей границы. Ноль сохраняет все пятна"))
    uv_bridge: BoolProperty(name=english("Связать края UV"),default=True,
        description=english("Сопоставить строго совпадающие пары рёбер на стыках UV без перемещения вершин. Для 3MF использовать общие индексы, только если результат замкнут"))
    uv_shadow: BoolProperty(name=english("Сильные тени (тест)"), default=False, description=english("Для разметки по текстуре. Допустить более тёмные варианты каждой катушки. Проверьте чёрные элементы"))
    seg_count: IntProperty(
        name=english("Кол-во сегментов"),
        description=english("На сколько логических частей разделить модель (2–64). При активном превью меняется колесом мыши в реальном времени!"),
        default=10,
        min=2,
        max=64,
        update=_on_seg_count_update,
    )

    seg_method: EnumProperty(
        name=english("Способ сегментации"),
        description=(
            english("Принцип разделения модели на сегменты:\n"
            "• Гибрид — одновременно учитывает цвет текстуры (CIE Lab) и рельеф/складки 3D-формы.\n"
            "• По цвету — делит строго по цветовым зонам текстуры.\n"
            "• По форме — чистая 3D-геометрия (толщина SDF или острые грани), без зависимости от текстуры.")
        ),
        items=items([
            ("HYBRID", "Гибрид", "Цвет текстуры (CIE Lab) + 3D-рельеф и складки"),
            ("COLOR", "По цвету", "Деление по цветовым областям текстуры (отлично для контрастных моделей)"),
            ("SHAPE", "По форме", "Чистая геометрия (Органика SDF или Грани/Техника) без текстуры"),
            ("AUTO", "Авто", "UV для прямой текстуры, гибрид для цвета, форма для модели без цвета"),
            ("UV", "Точная UV", "Прямое назначение голов по текстуре без ограничения числа областей"),
        ]),
        default="AUTO",
    )

    seg_shape_kind: EnumProperty(
        name=english("Тип геометрии"),
        description=english("Как анализировать форму (для режимов «По форме» и «Гибрид»): Органика (фигурки/одежда) или Техника (острые грани/значки)"),
        items=items([
            ("ORGANIC", "Органика (SDF)", "По толщине и вогнутым складкам — для фигурок, персонажей, одежды"),
            ("CREASES", "Техника (Грани)", "По углам перегиба граней с поглощением фасок — для значков, техники, CAD"),
        ]),
        default="ORGANIC",
    )

    seg_hybrid_color_w: FloatProperty(
        name=english("Баланс: Форма ↔ Цвет"),
        description=english("В гибридном режиме: 0.2 — сильнее опора на 3D-форму, 0.5 — поровну, 0.8 — сильнее опора на цвет текстуры"),
        default=0.55,
        min=0.10,
        max=0.90,
        step=5,
        precision=2,
    )

    seg_crease_angle: FloatProperty(
        name=english("Угол складки (°)"),
        description=english("Порог угла перегиба между гранями для режима «Техника (Грани)» (обычно 22°–35°)"),
        default=28.0,
        min=5.0,
        max=85.0,
        step=100,
        precision=1,
    )

    seg_proxy_faces: IntProperty(
        name=english("Точность анализа"),
        description=english("Число треугольников прокси-сетки при первичном анализе (3500–5000 быстро, 7000+ детальнее)"),
        default=4200,
        min=1500,
        max=10000,
    )

    seg_preview_mode: EnumProperty(
        name=english("Вид предпросмотра"),
        items=items([
            ("SEGMENTS", "Сегменты", "Каждый сегмент своим контрастным цветом + швы границ"),
            ("TOOLHEADS", "Цвета U1", "Как модель реально покрасится в ваши головы T1–T4"),
            ("ORIGINAL", "Оригинал", "Показать исходный вид модели для сравнения"),
        ]),
        default="SEGMENTS",
        update=_on_seg_preview_mode_update,
    )

    seg_explode_amount: FloatProperty(
        name=english("Взрыв-схема"),
        description=english("Раздвигает сегменты в предпросмотре от центра модели, чтобы проверить чистоту отделения деталей (0.00 = собрано)"),
        default=0.0,
        min=0.0,
        max=1.0,
        step=5,
        precision=2,
        update=_on_seg_explode_update,
    )

    seg_show_seams: BoolProperty(
        name=english("Подсветка 3D-границ"),
        description=english("Рисовать яркие 3D-линии по всем границам сегментов поверх модели"),
        default=True,
        update=_on_seg_seams_vis_update,
    )

    seg_status: StringProperty(
        name=english("Статус сегментации"),
        default="Выберите модель и нажмите «Предварительный просмотр»",
    )

    # Global preset identity is per project; library contents live in Blender CONFIG.
    head_preset_id: StringProperty(default="", options={'HIDDEN'})
    head_preset_auto_apply: BoolProperty(
        name=english("Применять при выборе"), default=True,
        description=english("Сразу применять выбранный комплект. Отключите для просмотра и редактирования без изменения модели."),
    )
    head_preset_choice: StringProperty(default="", options={'HIDDEN','SKIP_SAVE'})
    about_open: BoolProperty(default=False, options={'SKIP_SAVE'})
    head_presets_open: BoolProperty(default=False, options={'SKIP_SAVE'})
    edit_tool_tab: EnumProperty(name=english("Инструмент правки"), items=items([
        ('BRUSH','Кисть','Покраска кистью'),('LASSO','Лассо','Произвольное выделение'),
        ('VOLUME','Объём','Покраска объёмной фигурой'),('SEGMENTS','Заливка','Детали, заливка, объединение, ножницы'),
        ('AREA','Граница','Площадь и сглаживание'),('CLEANUP','Очистка','Мелкие цветовые островки'),('OBJECTS','Объекты','Семантическая карта')]), default='BRUSH')
    semantic_detail: EnumProperty(name=english("Уровень детализации"),items=items([("OBJECTS","Объекты","Крупные объекты"),("DETAILS","Детали","Части тела и предметы"),("MICRO","Микродетали","Мелкие признаки")]),default="DETAILS")
    semantic_min_area: FloatProperty(name=english("Мин. площадь объекта, мм²"),default=.10,min=.001,max=100.,precision=3)
    semantic_auto_paint: BoolProperty(name=english("Окрасить объекты целиком"),default=False)
    semantic_prompts: StringProperty(name=english("Дополнительные запросы EN"),default="",maxlen=512)
    semantic_edit_with_paint: BoolProperty(name=english("Уточнять карту при покраске"),default=False)
    semantic_dim: BoolProperty(name=english("Изолировать выделение"),default=False)
    semantic_page: IntProperty(default=1,min=1,max=100,options={'SKIP_SAVE'})
    semantic_status: StringProperty(default="",options={'SKIP_SAVE'})
    cleanup_mode: EnumProperty(name=english('Область очистки'),items=items([('SELECTED','В сегменте','Щёлкните по сегменту; только внутренние островки'),('ALL','Вся модель','Малые островки среди одного цвета'),('EDGE','На стыках','Малые островки на границе нескольких цветов')]),default='SELECTED')
    cleanup_area_mm2: FloatProperty(name=english('Макс. площадь, мм²'),default=.10,min=.001,max=100.,precision=3,description=english('Максимальная суммарная площадь отдельного островка или связной группы островков'))
    cleanup_protect_pins: BoolProperty(name=english('Беречь закреплённые'),default=True,description=english('Не менять островки с ручными закреплениями. После покраски объёмом все грани могут быть закреплены; снимите галочку только для этой операции'))
    cleanup_protect_thin: BoolProperty(name=english('Беречь вытянутые детали'),default=True,description=english('Эвристика компактности контура: сохраняет вытянутые пятна и тонкие линии. Не является распознаванием букв'))
    cleanup_xray: BoolProperty(name=english('Предпросмотр насквозь'),default=True,description=english('Показывать найденные островки с обеих сторон модели. Клик всегда выбирает один видимый сегмент'))

    edit_segment_mode: EnumProperty(name=english("Выбор сегмента"),items=items([
        ("SMART","Умная","Умная заливка по границам поверхности"),
        ("REGION","Целиком","Окрасить существующий сегмент"),
        ("DETAIL","По форме","Выбор детали целиком")]),default="SMART")
    fill_mode: EnumProperty(name=english("Определение границ"),items=items([
        ("AUTO","Авто","Геометрия, рельеф и опционально исходный цвет"),
        ("ANGLE","По углу","Связанная поверхность до резких перегибов"),
        ("RELIEF","По рельефу","Плоскость выбранной поверхности в пределах допуска высоты"),
        ("COLOR","По цвету","Связанный исходный цвет, допуск ΔE")]),default="RELIEF")
    fill_angle: FloatProperty(name=english("Угол границы"),min=5.,max=90.,default=30.,precision=0)
    fill_tolerance: FloatProperty(name=english("Допуск рельефа"),min=.005,max=2.,default=.05,precision=3)
    fill_scope: EnumProperty(name=english("Область поиска"),items=items([
        ("LOCAL","Локально","Ограничить поиск радиусом в миллиметрах"),
        ("WHOLE","Весь объект","Искать по всей связанной поверхности")]),default="LOCAL")
    fill_radius: FloatProperty(name=english("Радиус поиска"),min=.1,max=100.,default=5.,precision=1)
    fill_color_tol: FloatProperty(name=english("Допуск ΔE"),min=1.,max=100.,default=12.,precision=1)
    fill_auto_color: BoolProperty(name=english("Учитывать исходный цвет"),default=False)
    fill_hover: BoolProperty(name=english("Предпросмотр при наведении"),default=True)
    fill_xray: BoolProperty(name=english("Насквозь (X-Ray)"),default=False)

    edit_segment_detail: BoolProperty(name=english("Деталь по форме"),default=False)
    edit_model_options: BoolProperty(name=english("Модель и отображение"),default=False)

    # ===== ВКЛАДКА 3: РЕДАКТИРОВАНИЕ (На подтверждённой модели: u1_seg_id + UV Seams) =====
    edit_view_mode: EnumProperty(
        name=english("Отображение"),
        items=items([
            ("TOOLHEADS", "Цвета U1 (T1–T4)", "Реальные цвета пластиков T1–T4 на модели"),
            ("SEGMENTS", "Сегменты (Радуга)", "Каждый сегмент своим ярким цветом — удобно объединять и править швы"),
            ("SEMANTIC", "Объекты", "Семантическая карта независимо от цветов печати"),
        ]),
        default="TOOLHEADS",
        update=_on_edit_view_mode_update,
    )

    edit_active_toolhead: EnumProperty(
        name=english("Активная голова"),
        items=items([("1", "T1", ""), ("2", "T2", ""), ("3", "T3", ""), ("4", "T4", "")]),
        default="1",
    )

    part_mode: EnumProperty(name=english("Выбор детали"),items=items([
        ("RELIEF","Буквы и рельеф","Укажите плоскость под выступом, затем выберите букву с боковинами"),
        ("SHAPE","По стыкам","Граница на вогнутых рёбрах, внешние углы остаются внутри детали"),
        ("ISLAND","Связная деталь","Вся связная часть сетки независимо от цветов"),
        ("AI","По названию · SAM 3","Опциональная локальная сегментация по нескольким ракурсам")]),default="RELIEF")
    part_tolerance_mm: FloatProperty(name=english("Допуск основания, мм"),min=.001,max=2.,default=.05,precision=3)
    part_concavity_deg: FloatProperty(name=english("Угол стыка, °"),min=1.,max=150.,default=35.,precision=1)
    part_dominant: BoolProperty(name=english("Главный цвет каждой детали"),default=False,
        description=english("Одна голова на деталь по площади уже окрашенных граней. Клавиши 1–4 задают общий цвет вручную"))
    part_prompt: EnumProperty(name=english("Искать"),items=items([
        ("FACE","Лицо",""),("HAIR","Волосы",""),("HAND","Кисти рук",""),("ARM","Руки",""),
        ("LEG","Ноги",""),("DRESS","Платье",""),("CLOTHES","Одежда",""),("SHIRT","Рубашка",""),
        ("SHOES","Обувь",""),("HAT","Головной убор",""),("TEXT","Надпись",""),("CUSTOM","Свой запрос","")]),default="FACE")
    part_custom: StringProperty(name=english("Запрос на английском"),maxlen=120,default="jacket sleeve")
    part_views: EnumProperty(name=english("Ракурсы"),items=items([("1","1 · текущий",""),("6","6 · быстро",""),
        ("10","10 · обычно",""),("14","14 · с наклоном","")]),default="10")
    part_confidence: FloatProperty(name=english("Порог SAM 3"),min=.1,max=.95,default=.4,precision=2)
    part_vote: FloatProperty(name=english("Порог переноса"),min=.1,max=.95,default=.50,precision=2)

    volume_mask_object: PointerProperty(
        name=english("Фигура покраски"),
        description=english("Отдельная фигура, назначенная цветовым трафаретом"),
        type=bpy.types.Object,
        poll=lambda self,obj: bool(obj.get("u1cs_volume_mask")),
    )

    volume_target_object: PointerProperty(
        name=english("Целевая модель"), description=english("Модель, пересечение с которой показывается при перемещении фигуры"),
        type=bpy.types.Object,
        poll=lambda self,obj: obj.type=='MESH' and not bool(obj.get("u1cs_volume_mask")),
    )
    volume_live_preview: BoolProperty(
        name=english("Живой предпросмотр"), description=english("Показывать полупрозрачную цветную фигуру и зону пересечения без изменения модели"),
        default=True,
    )
    volume_preview_xray: BoolProperty(
        name=english("Просмотр насквозь"), description=english("Показывать обратную сторону зоны пересечения и фигуру внутри модели"),
        default=True,
    )
    volume_preview_opacity: FloatProperty(
        name=english("Непрозрачность фигуры"), description=english("Интенсивность полупрозрачной цветной оболочки"),
        min=.04,max=.65,default=.23,subtype='FACTOR',precision=2,
    )

    volume_paint_mode: EnumProperty(
        name=english("Режим покраски объёмом"),
        items=items([
            ("SURFACE","Поверхность","Прежняя точная разметка поверхности; глубину определяет слайсер"),
            ("VOLUME","Внутренний объём","Пересечение маски и модели становится отдельным полноценным телом"),
            ("PERIMETER","Внешний периметр","Отделить тело в пределах толщины от наружной поверхности"),
        ]), default="SURFACE",
    )
    volume_separate_meshes: BoolProperty(
        name=english("Раздельные меши"),
        description=english("Выкл.: один объект значка с сохранёнными объёмами пластиков. Вкл.: отдельные объекты основы и вставок"),
        default=False,
    )
    volume_base_head: EnumProperty(
        name=english("Материал основы"),
        description=english("Катушка оставшегося объёма; Auto сохраняет голову существующего тела или выбирает преобладающий цвет поверхности"),
        items=items([("AUTO","Авто","Сохранить основную голову либо определить по площади поверхности"),
               ("1","T1",""),("2","T2",""),("3","T3",""),("4","T4","")]),
        default="AUTO",
    )
    volume_perimeter_mm: FloatProperty(
        name=english("Толщина периметра (мм)"),description=english("Толщина слоя от поверхности модели в физических миллиметрах; аппроксимация внутренней границы"),
        default=.8,min=.1,max=20.,precision=2,
    )

    edit_auto_join: BoolProperty(
        name=english("Сливать соседние одного цвета"),
        description=english("После окраски объединяет с соседними сегментами той же катушки. Незатронутые разрезы сохраняются"),
        default=True,
    )
    edit_area_step_mm: FloatProperty(
        name=english("Шаг границы (мм)"), description=english("Смещение границы по поверхности на один щелчок колеса"),
        default=.20, min=.01, max=5., precision=2,
    )
    edit_area_smooth: BoolProperty(
        name=english("Сглаживать край"), description=english("Сглаживает цветовую границу на поверхности без изменения формы модели"),
        default=False,
    )
    edit_area_smooth_passes: IntProperty(
        name=english("Проходы сглаживания"), default=3, min=1, max=8,
        description=english("Число проходов сглаживания локального поля цветовой границы"),
    )

    edit_exact_edge: BoolProperty(
        name=english("Ровный край"),
        description=english("Лассо, кисть и изменение площади разрезают треугольники по контуру. При первом разрезе создаётся рабочая копия"),
        default=True,
    )


    edit_lasso_mode: EnumProperty(name=english("Режим лассо"),items=items([
        ("SURFACE","Обычное","Обычное лассо по поверхности"),
        ("RELIEF","По рельефу","Выделить выступающие детали над основанием"),
        ("DETAIL","По детали","Выделить деталь по геометрии и опорным точкам")]),default="SURFACE")
    detail_contour_mode: EnumProperty(name=english("Контур детали"), items=items([
        ('HYBRID','Комби','Клики — прямые отрезки, протяжка ЛКМ — свободный контур. Enter замыкает'),
        ('FREE','От руки','Свободная обводка одним штрихом, замыкается при отпускании ЛКМ')]),default='HYBRID')
    detail_sensitivity: FloatProperty(name=english("Чувствительность к границам"),min=0.,max=100.,default=75.,precision=0)
    detail_fill: FloatProperty(name=english("Заполнение детали"),min=0.,max=100.,default=75.,precision=0)
    detail_step_mm: FloatProperty(name=english("Шаг границы детали"),description=english("Расширение или сжатие предпросмотра вдоль поверхности за щелчок колеса, в миллиметрах"),min=.01,max=2.,default=.05,precision=2)
    detail_walls: BoolProperty(name=english("Включать скрытые боковины"),default=True)
    detail_color: BoolProperty(name=english("Учитывать текущие цвета"),default=False)
    detail_auto_bg: BoolProperty(name=english("Автофон по контуру"),default=True)
    relief_base_mode: EnumProperty(name=english("Форма основания"),items=items([
        ("AUTO","Авто","Автоматический выбор плоскости или кривой по опорам"),
        ("PLANE","Плоскость","Локальная плоскость по образцу и контуру"),
        ("CURVED","Изогнутая","Квадратичная поверхность по нескольким опорам")]),default="AUTO")
    relief_base_tol: FloatProperty(name=english("Допуск основания"),min=.005,max=2.,default=.05,precision=3)
    relief_max_height: FloatProperty(name=english("Макс. высота рельефа"),min=.1,max=50.,default=5.,precision=2,
        description=english("Ограничение глубины выбора над основанием в миллиметрах"))
    relief_snap: BoolProperty(name=english("Привязка границы к основанию"),default=True)
    relief_walls: BoolProperty(name=english("Включать боковые стенки"),default=True)
    relief_preview: BoolProperty(name=english("Предпросмотр выделения"),default=True)

    edit_lasso_shape: EnumProperty(
        name=english("Форма лассо"),
        description=english("Способ обводки области для покраски"),
        items=items(lasso_shapes.SHAPES),
        default="FREE",
    )

    edit_brush_radius: IntProperty(
        name=english("Радиус кисти (px)"),
        description=english("Радиус на экране. Shift + колесо меняет размер, Ctrl + Shift + колесо меняет по одному пикселю"),
        default=18, min=1, max=320,
    )

    edit_brush_xray: BoolProperty(
        name=english("Насквозь (X-Ray)"),
        description=english("Лассо, кисть, заливка, объединение и ножницы захватывают обратную сторону активной модели. Alt+Z переключает режим"),
        default=True,
    )

    edit_show_seams: BoolProperty(
        name=english("Показать границы сегментов"),
        description=english("Подсвечивать границы сегментов яркими 3D-линиями поверх модели"),
        default=True,
        update=_on_seg_seams_vis_update,
    )

    # ===== ВКЛАДКА 4: ЭКСПОРТ .3MF =====
    export_mode: EnumProperty(
        name=english("Формат .3MF"),
        items=items([
            ("SNAPMAKER_PAINT", "Покраска (1 меш)", "Разметка paint_color на исходной сетке. Проверяйте раскраску и траектории в слайсере"),
            ("MULTI_PART", "По частям (Пластики)", "Только готовые замкнутые объёмы с отдельными материалами"),
            ("UNIVERSAL_3MF", "Стандарт 3MF", "Универсальный .3MF с цветовыми <basematerials>"),
        ]),
        default="SNAPMAKER_PAINT",
    )

    export_slicer: EnumProperty(
        name=english("Слайсер"),
        items=items([
            ("ORCA254", "OrcaSlicer 2.5.4", "OrcaSlicer 2.5.4 geometry and paint format; select printer and filament profiles in slicer"),
            ("SNAPMAKER", "Snapmaker Orca", "Snapmaker Orca geometry and paint format"),
        ]),
        default="ORCA254",
    )

    embed_project_settings: BoolProperty(
        name=english("Вшить настройки слайсера"),
        description=english("Legacy setting, not available in the standalone edition"),
        default=False,
    )
    export_drop_to_bed: BoolProperty(name=english("Положить на стол (Z = 0)"), default=True)
    export_center_bed: BoolProperty(name=english("Центр стола принтера"), default=True)
    export_lay_back_flat: BoolProperty(name=english("Спинкой на стол (-90° X)"), default=False)
    export_auto_version: BoolProperty(name=english("Автонумерация (_v2, _v3)"), default=True)
    export_save_spool_txt: BoolProperty(name=english("Карта катушек рядом (.txt)"), default=True)
    export_dir: StringProperty(name=english("Папка"), subtype='DIR_PATH', default="//")
    export_last_file: StringProperty(name=english("Последний экспорт"), default="")

    # ===== Вспомогательные методы доступа к головам T1..T4 =====
    def get_slot(self, idx):
        i = max(1, min(4, int(idx)))
        return {
            "idx": i,
            "enabled": bool(getattr(self, f"t{i}_enabled")),
            "color": tuple(getattr(self, f"t{i}_color")),
            "type": getattr(self, f"t{i}_type"),
            "role": getattr(self, f"t{i}_role"),
            "name": getattr(self, f"t{i}_name") or f"T{i}",
            "locked": bool(getattr(self, f"t{i}_locked")),
            "nozzle_c": int(getattr(self, f"t{i}_nozzle_c")),
            "bed_c": int(getattr(self, f"t{i}_bed_c")),
            "profile": getattr(self, f"t{i}_profile") or presets.FILAMENT_DB.get(getattr(self, f"t{i}_type"), presets.FILAMENT_DB["PLA"])["orca_profile"],
            "profile_json": getattr(self, f"t{i}_profile_json"),
            "pct": float(getattr(self, f"t{i}_pct")),
            "faces": int(getattr(self, f"t{i}_faces")),
        }

    def set_slot(self, idx, **kwargs):
        i = max(1, min(4, int(idx)))
        if "profile_json" not in kwargs and (("profile" in kwargs and kwargs["profile"] != getattr(self, f"t{i}_profile")) or ("type" in kwargs and kwargs["type"] != getattr(self, f"t{i}_type"))):
            setattr(self, f"t{i}_profile_json", "")
        for k, v in kwargs.items():
            attr = f"t{i}_{k}"
            if hasattr(self, attr):
                setattr(self, attr, v)

    def get_active_slots(self, include_support=True):
        out = []
        for i in range(1, 5):
            s = self.get_slot(i)
            if not s["enabled"]:
                continue
            if not include_support and s["role"] == "SUPPORT":
                continue
            out.append(s)
        return out
