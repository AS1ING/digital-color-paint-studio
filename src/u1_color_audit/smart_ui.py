# -*- coding: utf-8 -*-
# Modified for the UV Color audit build, 2026-12-16. See NOTICE.txt.
"""Smart Card UI (GPU Overlay) для Digital Color Paint Studio 2.3.11.

4 линейные вкладки: Подготовка → Сегментация → Редактирование → Экспорт.
Сохранены: колесо мыши на всех полях, 3-частные подсказки, встроенные пояснения/рекомендации, прогресс-бар с Esc и .3MF.
"""

from .i18n import tr, english, items, prop_text, op_text

import colorsys
import math
import os
import time

import blf
from mathutils import Vector
import bpy
import gpu
from gpu_extras.batch import batch_for_shader

from . import export_3mf_u1, lasso_shapes, mesh_engine, prefs, presets, progress_state, slot_editor, saved_model, head_presets

_CARD_HANDLE_KEY = "u1cs_v2_0_card_draw_handle"

_CARD_W = 356.0
_TAB_STRIP = 26.0
_PAD = 13.0
_GAP = 6.5
_ROW = 28.0
_TIP_W = 264.0
_TIP_DELAY = 0.30

# Операторы, открывающие File Browser (безопасный запуск вне modal() через таймер для Blender 4.2–5.x)
_FILESELECT_OPS = { 'u1cs.semantic_export',
    "u1cs.import_slicer_project",
    "u1cs.import_filament",
    "u1cs.preset_export",
    "u1cs.preset_import",
    "u1cs.export_3mf_as",
    "u1cs.choose_export_dir",
}

# Диалоговые окна и интерактивные 3D-инструменты (чистый отложенный запуск в VIEW_3D WINDOW)
_DIALOG_OPS = { 'u1cs.semantic_name','u1cs.semantic_build','u1cs.semantic_pick',
    "u1cs.open_addon_prefs",
    "u1cs.paint_pie",
    "u1cs.paint_object",
    "u1cs.edit_paint_segment",
    "u1cs.lasso_paint",
    "u1cs.edit_merge_segments",
    "u1cs.edit_split_segment",
    "u1cs.edit_area",
    "u1cs.cleanup_colors",
    "u1cs.part_pick",
    "u1cs.part_query",

    "u1cs.volume_paint",
    "u1cs.brush_select",
    "u1cs.preset_edit",
    "u1cs.preset_delete",
    "u1cs.preset_update",
    "u1cs.material_map",
    "u1cs.choose_paint_tool",
    "u1cs.paint_selected",
    "u1cs.check_color_detail",
}

# Шаги колеса мыши: prop_name -> (обычный, Shift точно, Ctrl крупно)
_WHEEL_STEPS = {
    "layer_height_mm": (0.02, 0.01, 0.08),
    "line_width_mm": (0.02, 0.01, 0.10),
    "min_island_area_mm2": (0.20, 0.05, 1.00),
    "delight_strength": (0.05, 0.01, 0.15),
    "seg_count": (1.0, 1.0, 4.0),
    "uv_min_area": (0.05,0.01,0.2),
    "seg_hybrid_color_w": (0.05, 0.01, 0.15),
    "seg_crease_angle": (2.0, 0.5, 10.0),
    "seg_proxy_faces": (500.0, 100.0, 1500.0),
    "seg_explode_amount": (0.08, 0.02, 0.25),
    "edit_brush_radius": (3.0, 1.0, 12.0),
    "edit_area_step_mm": (.05,.01,.20),
    "detail_step_mm": (.05,.01,.20),
    "cleanup_area_mm2": (.02,.005,.10),
    "part_tolerance_mm": (.01,.001,.1),
    "part_concavity_deg": (2.,.5,10.),


    "edit_area_smooth_passes": (1.,1.,2.),
    "corner": (1.0, 0.5, 2.0),
    "accent_hue": (0.025, 0.005, 0.10),
    "accent_sat": (0.04, 0.01, 0.15),
}

_COLORS = {
    "card": (0.102, 0.105, 0.116, 0.975),
    "card_sub": (0.145, 0.150, 0.168, 0.96),
    "edge": (1.0, 1.0, 1.0, 0.10),
    "control": (1.0, 1.0, 1.0, 0.06),
    "control_hover": (0.225, 0.255, 0.295, 1.0),
    "picked": (0.235, 0.157, 0.055, 1.0),
    "track": (1.0, 1.0, 1.0, 0.15),
    "rule": (1.0, 1.0, 1.0, 0.08),
    "text": (0.930, 0.935, 0.950, 1.0),
    "text_dim": (0.560, 0.575, 0.610, 1.0),
    "hint": (0.700, 0.740, 0.810, 0.95),
    "accent": (1.0, 0.576, 0.078, 1.0),
    "accent_hover": (1.0, 0.665, 0.230, 1.0),
    "accent_soft": (1.0, 0.576, 0.078, 0.16),
    "on_accent": (0.100, 0.060, 0.010, 1.0),
    "knob": (0.980, 0.980, 0.988, 1.0),
    "ok_bg": (0.11, 0.28, 0.17, 0.92),
    "ok_fg": (0.52, 0.94, 0.64, 1.0),
    "warn_bg": (0.31, 0.22, 0.08, 0.94),
    "warn_fg": (1.00, 0.80, 0.34, 1.0),
    "err_bg": (0.34, 0.11, 0.12, 0.94),
    "err_fg": (1.00, 0.52, 0.52, 1.0),
    "prev_bg": (0.09, 0.21, 0.27, 0.95),
    "prev_edge": (0.18, 0.82, 0.92, 0.92),
    "prev_fg": (0.64, 0.96, 1.00, 1.0),
    "r_card": 14.0,
    "r_ctl": 8.0,
    "r_box": 6.0,
    "r_logo": 7.0,
}

_STATE = {
    "open": set(),
    "tip": None,
    "tip_shown": None,
    "handle": None,
    "modal": False,
    "quit": False,
    "fileselect_pending": False,
    "slot_press": None,
    "token": 0,
    "widgets": [],
    "card": (0.0, 0.0, 0.0, 0.0),
    "regions": {},
    "hot": None,
    "hot_area": None,
    "hover": None,
    "drag": None,
    "dropdown": None,
    "typing": None,
    "note": None,
    "painted": 0.0,
    "beat": 0.0,
    "asked": 0.0,
    "cost": 0.02,
    "dirty": False,
    "was_up": False,
    "scroll": 0.0,
    "over": 0.0,
    "tint": None,
    "save_prefs_at": 0.0,
}

_WHEEL_NOTE = "Колесо мыши: изменить · Shift+Колесо: точно · Ctrl+Колесо: крупно · Alt+Колесо: скролл."

# =====================================================================
# ПОЛНАЯ БАЗА 3-ЧАСТНЫХ ПОДСКАЗОК: (Заголовок, Что делает, Совет / Результат)
# =====================================================================

_TIPS = {
    "header_hints": (
        "Пояснения прямо в карточке (?)",
        "Показывает или скрывает короткие подсказки (↳ ...) под основными блоками внутри карточки.",
        "Включено — сразу виден смысл каждого шага; выключено — компактный вид.",
    ),
    "header_prefs": (
        "Настройки аддона и интерфейса",
        "Открывает Preferences: цвет акцента, скругление, положение вкладки и переключение на классическую панель.",
        "Применяется мгновенно без перезапуска Blender.",
    ),
    "progress_bar": (
        "Выполняется расчёт (Esc — стоп)",
        "Тяжёлые вычисления сегментации и сборки .3MF выполняются в фоновом потоке.",
        "Нажмите Esc в любой момент, чтобы аккуратно прервать процесс.",
    ),

    # 4 вкладки
    "tab_PREP": (
        "1. Подготовка — принтер, сопло и катушки T1–T4",
        "Импорт файла проекта из слайсера (.3mf), выбор диаметра сопла, настройка 4 голов (цвет, пластик, роль, совместимость) и дубликата.",
        "Итог: аддон точно знает ваш принтер, сопло и заряженные катушки перед сегментацией.",
    ),
    "tab_SEG": (
        "2. Сегментация — разделение модели на части",
        "Выбор числа сегментов, способа (Гибрид / По цвету / По форме), 3D-предпросмотр со швами и взрыв-схемой и подтверждение.",
        "Итог: исходник подписывается «ОРИГ», а справа появляется готовый сегментированный дубликат.",
    ),
    "tab_EDIT": (
        "3. Покрас модели",
        "Кисть и лассо красят часть модели. Клик заливает сегмент. Ножницы делят выбранный сегмент по линии.",
        "Enter применяет правку, Ctrl+Z отменяет последний шаг. Alt+Z переключает X-Ray.",
    ),
    "tab_EXPORT": (
        "4. Экспорт — сохранение .3MF для печати",
        "Экспорт в .3MF для Snapmaker Orca / OrcaSlicer с сохранением цветов, пластиков, сопла, высоты слоя и карты катушек (.txt).",
        "Итог: готовый многоцветный .3MF, который сразу открывается на столе вашего принтера.",
    ),

    # Вкладка 1: Подготовка
    "import_slicer": (
        "Импорт файла проекта из слайсера (.3mf)",
        "Импортирует геометрию и готовые назначения филаментов из 3MF. Сохраняет палитру проекта и сразу открывает Покрас.",
        "Для переноса одной палитры используйте «Только настройки 3MF».",
    ),
    "slicer_info": (
        "Текущий профиль принтера и сопла",
        "Отображает активный принтер, размер стола, сопло и слой, которые будут использоваться для расчёта минимальных деталей и экспорта .3MF.",
        "Меняется автоматически при импорте проекта слайсера или смене сопла ниже.",
    ),
    "nozzle_chip": (
        "Диаметр сопла (0.2 / 0.4 / 0.6 / 0.8 мм)",
        "Автоматически выставляет ширину линии, высоту слоя и минимальную площадь печатаемого цветного пятна.",
        "Для 0.2 мм сохраняются мелкие детали (глаза, буквы), для 0.4–0.6 мм отсеивается непечатаемый «мусор».",
    ),
    "prep_print_fold": (
        "Точные параметры печати (слой, линия, мин. деталь)",
        "Позволяет подкорректировать высоту слоя, ширину линии и порог фильтрации микропятен вручную.",
        f"Обычно выставляются сами от сопла или из проекта слайсера. {_WHEEL_NOTE}",
    ),
    "layer_height_mm": ("Высота слоя (мм)", "Высота слоя печати (влияет на профиль при экспорте .3MF).", _WHEEL_NOTE),
    "line_width_mm": ("Ширина линии (мм)", "Ширина экструзии сопла.", _WHEEL_NOTE),
    "min_island_area_mm2": (
        "Мин. площадь цветного пятна (мм²)",
        "Ориентир для оценки мелких цветных областей при печати.",
        f"Зависит от сопла: 0.2 мм → ~0.35 мм², 0.4 мм → ~1.2 мм². {_WHEEL_NOTE}",
    ),
    "palette_preset": ("Готовый пресет катушек", "Быстрая загрузка проверенных наборов цветов и пластиков (PLA, PETG, TPU, PVA).", "Удобно, если не загружали проект слайсера."),
    "apply_preset": ("Применить пресет в T1–T4", "Заполняет цвета, пластики, температуры и роли 4 голов из выбранного пресета.", "Цвета всегда можно подправить кликом по квадрату цвета."),
    "slot_enable": ("Включить / выключить голову", "Выключенная голова не участвует в покраске модели.", "Оставьте включёнными только те головы, которыми печатаете."),
    "swatch_click": (
        "Настроить цвет и параметры головы",
        "Цветовой круг, пипетка, HEX и RGB откроются в боковой панели.",
        "«Применить» меняет цвет всех участков этой катушки. «Отмена» сохранит прежний цвет.",
    ),
    "slot_type": ("Тип пластика на голове", "Задаёт пластик (PLA, PETG, TPU, PVA и т.д.) для проверки совместимости и экспорта в .3MF.", "Рекомендуемые температуры подставляются автоматически."),
    "slot_role": ("Роль головы", "«Модель/Акцент/Гибкая» участвуют в покраске; «Поддержки» резервирует голову под PETG/PVA поддержки.", "Если на T4 стоит «Поддержки», модель красится только в T1–T3."),
    "slot_lock": ("Замок Lock (фиксация цвета)", "При автоподборе цветов с модели эта голова сохранит свой заданный цвет.", "Удобно зафиксировать, например, золото или чёрный."),
    "compat_box": ("Проверка совместимости пластиков", "Анализирует температуры стола и склеивание всех включённых пластиков T1–T4.", "Зелёный — отлично, жёлтый — есть нюанс, красный — конфликт температур."),
    "palette_auto": ("Подобрать цвета с модели (CIE Lab)", "При сегментации сам находит главные цвета текстуры модели и подставляет их в незаблокированные головы T1–T4.", "Лучший выбор, если катушки подберёте под цвета модели."),
    "palette_spools": ("Строго мои катушки", "НЕ меняет цвета T1–T4, а раскрашивает сегменты строго в ваши реальные/импортированные из слайсера катушки.", "Лучший выбор после импорта проекта из слайсера!"),
    "delight_strength": ("Убрать тени текстуры (De-lighting)", "Осветляет запечённые тени в складках (Meshy/Tripo AI), чтобы тёмные складки не красились чёрным пластиком.", f"0.25–0.40 обычно идеально. {_WHEEL_NOTE}"),
    "work_on_duplicate": (
        "Дубликат справа от ОРИГ",
        "При подтверждении сегментации исходная модель подписывается «ОРИГ» и остаётся на месте, а рабочий дубликат сдвигается вправо (+X) на ширину модели.",
        "Результат: оригинал и рабочая модель стоят рядом, не перекрывая друг друга!",
    ),

    # Вкладка 2: Сегментация
    "resume_edit": ("Продолжить правку", "Открывает выделенную сетку с вашими цветами, границами и закреплениями.", "Повторный анализ исходной текстуры не нужен."),
    "selected_view": ("Выбранная модель", "Просмотр текущей разметки на выделенной сетке.", "Для редактирования нажмите «Продолжить правку»."),
    "saved_plain": ("Как есть", "Показать выбранный объект без цветового слоя предпросмотра.", "Геометрия остаётся на месте."),
    "seg_recalc": ("Новая разбивка", "Меняет границы сегментов по форме и текущим цветам выделенной модели.", "Подтверждение создаст отдельную копию."),
    "uv_primary": ("Цвета из текстуры", "Включено · определить цвета на исходной сетке и распределить по вашим катушкам. Выключено · классический режим с заданным числом сегментов.", "При работе с Meshy оставьте включённым."),
    "uv_min_area": ("Очистка пятен", "Цветовые островки меньше этой площади присоединяются к крупным соседям по общей границе.", "Ноль отключает очистку. Проверьте маленькие точки и знаки."),
    "uv_bridge": ("Связать края UV", "Пройти через совпадающие парные рёбра швов без перемещения вершин.", "При экспорте общие индексы применяются, только если результат замкнут."),
    "uv_recover": ("Восстановить цвета из ОРИГ", "Обновить выбранную копию по исходной текстуре. Учитываются закрепления. Остальные ручные назначения будут заменены.", "Можно отменить через Ctrl+Z."),
    "uv_preview": ("Проверить цвета", "Анализ на исходных треугольниках. Используются катушки из подготовки. При подтверждении создаётся новая копия.", "Для большой текстуры может потребоваться время."),
    "seg_count": (
        "Предварительное количество сегментов",
        "На сколько логических частей разделить модель (2–64). Когда включён предпросмотр — крутите колесом, и части перестраиваются мгновенно!",
        f"Совет: начните с 8–14 частей, а сложные детали позже разделите на вкладке «Покрас». {_WHEEL_NOTE}",
    ),
    "seg_auto_count": ("Авто-подбор числа сегментов", "Вычисляет наиболее естественное число частей по наибольшему скачку в иерархии модели.", "Доступно при активном предпросмотре."),
    "seg_method_hybrid": (
        "Гибрид (Цвет + Форма)",
        "Одновременно учитывает перцептивный цвет текстуры (CIE Lab) и 3D-геометрию (складки и толщину формы).",
        "При малом числе областей возможна потеря цветов и мелких букв.",
    ),
    "seg_method_color": (
        "По цвету текстуры (CIE Lab)",
        "Группирует смежные грани по цвету текстуры.",
        "Отлично подходит для моделей с контрастной покраской и плоских значков.",
    ),
    "seg_method_shape": (
        "По форме (чистая 3D-геометрия)",
        "Делит модель строго по 3D-форме (толщина SDF для органики или острые грани для техники), вообще не глядя на текстуру.",
        "Идеально для неокрашенных STL/OBJ или когда текстура слишком пёстрая.",
    ),
    "seg_shape_organic": ("Органика (SDF)", "Анализ толщины и вогнутых складок (Shape Diameter Function) — идеально для персонажей, фигурок, одежды.", "Рекомендуется для моделей из Meshy / Tripo AI."),
    "seg_shape_creases": ("Техника (Грани)", "Деление по острым углам перегиба граней с автоматическим поглощением фасок.", "Идеально для техники, значков, брони, корпусов и CAD-деталей."),
    "seg_adv_fold": ("Тонкие настройки анализа", "Баланс Форма↔Цвет для гибрида, угол складки для техники и точность прокси-сетки.", "Стандартные значения уже оптимальны для большинства моделей."),
    "seg_hybrid_color_w": ("Баланс: Форма ↔ Цвет", "0.2 — больше опора на 3D-форму; 0.55 — сбалансированный гибрид; 0.8 — больше опора на цвет текстуры.", _WHEEL_NOTE),
    "seg_crease_angle": ("Угол складки (°)", "Порог остроты ребра для режима «Техника (Грани)» (обычно 22°–35°).", _WHEEL_NOTE),
    "seg_proxy_faces": ("Точность прокси-анализа", "Число граней облегчённой сетки анализа: 4000 быстро, 7000+ точнее для мелких деталей.", _WHEEL_NOTE),
    "seg_preview_build": (
        "Предварительный просмотр сегментации",
        "Показывает цвета и границы в окне 3D. Временная копия в сцене не создаётся.",
        "Исходная модель при этом НЕ изменяется!",
    ),
    "seg_prev_segments": ("Вид «Сегменты»", "Каждый сегмент показан своим контрастным цветом + 3D-линии границ.", "Удобно проверять, не слиплись ли разные детали."),
    "seg_prev_toolheads": ("Вид «Цвета U1»", "Показывает, как сегменты реально покрасятся в ваши катушки T1–T4.", "Сразу видно итоговый вид печати."),
    "seg_prev_orig": ("Вид «Оригинал»", "Временно показывает исходную модель для сравнения «До / После».", "Нажмите снова «Сегменты» или «Цвета U1», чтобы вернуться к превью."),
    "seg_explode": (
        "Взрыв-схема (0–100%)",
        "Плавно раздвигает сегменты от центра модели, чтобы осмотреть скрытые стыки (под плащом, между ногами, под руками).",
        f"Верните в 0.00, чтобы снова собрать модель. {_WHEEL_NOTE}",
    ),
    "seg_show_seams": ("Подсветка 3D-границ", "Рисует яркие 3D-линии по всем границам сегментов поверх модели.", "Отчётливо показывает каждый разрез даже на одноцветных деталях."),
    "seg_confirm": (
        "Подтвердить сегментацию → Редактирование",
        "Подписывает исходник «ОРИГ» (оставляет на месте), создаёт рабочий дубликат справа (+X на ширину модели), записывает красные швы (UV Seams) и материалы T1–T4!",
        "После подтверждения автоматически откроется вкладка «Покрас».",
    ),
    "seg_preview_cancel": ("Отменить предпросмотр", "Закрывает просмотр и сохраняет текущую разметку. В окне 3D нажмите Esc или Ctrl+Z.", "Можно поменять параметры и запустить заново."),

    # Вкладка 3: Редактирование
    "edit_view_tools": ("Отображение «Цвета U1»", "Показывает реальные цвета пластиков T1–T4 на модели.", "Работает в Solid и в Material Preview."),
    "edit_view_segs": ("Отображение «Сегменты»", "Показывает каждый сегмент своим ярким цветом — удобно видеть, что объединять или делить.", "Работает и в Solid, и в Material Preview!"),
    "edit_swatch": ("Выбор активной головы T1–T4", "Кликните по цветной плитке, чтобы выбрать голову для заливки сегментов.", "Внутри инструмента также работают клавиши 1, 2, 3, 4."),
    "cut_lasso": (
        "Ровный край · точный разрез",
        "Лассо, кисть и изменение площади режут сетку по цветовой границе. Новые вершины лежат на исходной поверхности.",
        "При первой заливке создаётся копия с суффиксом _Ровно. Прежняя версия скрывается. Следующие разрезы идут на этой копии.",
    ),
    "lasso_paint": (
        "Лассо · перекрасить часть модели",
        "Выберите форму над кнопкой. Tab переключает форму между контурами. Подсветятся грани, у которых изменится цвет.",
        "1–4 цвет · Shift+1–4 фильтр · A все · Shift добавить · Ctrl вычесть · Enter применить · Esc отменить",
    ),
    "edit_paint_seg": ("Покрасить сегмент кликом","ЛКМ заливает один или несколько сегментов. 1–4 меняют цвет, Alt+ЛКМ берёт его с модели.","Enter применяет, Esc отменяет. С X-Ray клик захватывает сегменты за видимой поверхностью."),
    "edit_auto_color": ("Перекрасить с текстуры ОРИГ", "Подбирает цвет каждой детали из исходной текстуры.", "Закреплённые цвета сохраняются."),
    "edit_merge": ("Объединить сегменты","ЛКМ добавляет сегмент, повторный клик снимает выбор. После Enter останется цвет первого.","С X-Ray выбираются все сегменты под курсором в глубину. Ctrl+Z возвращает предыдущий выбор."),
    "edit_split": ("Ножницы","Кликните по сегменту и проведите линию с зажатой ЛКМ. Shift выпрямляет линию. Можно обвести участок замкнутым контуром.","Enter разрезает только выбранный сегмент. Обе части сохранят свой цвет. Ctrl+Z убирает линию."),
    "edit_brush": ("Выделение кистью","Ведите с ЛКМ, чтобы добавить область. Shift выпрямляет мазок, Ctrl вычитает, Shift+колесо меняет радиус.","1–4 цвет · Shift+1–4 фильтр · Alt+ЛКМ пипетка · Enter применить · Esc отменить"),
    "edit_brush_radius": ("Радиус кисти (px)", "При рисовании используйте Shift+колесо. Для шага 1 px удерживайте также Ctrl.", _WHEEL_NOTE),
    "edit_brush_xray": ("Насквозь (X-Ray)","Экранные инструменты захватывают обратную сторону активной модели. Площадь меняется по связанной поверхности.","Alt+Z меняет режим для следующих действий. Для работы только спереди выключите X-Ray."),
    "edit_show_seams": ("Показать границы", "Подсветка разделяет соседние одноцветные сегменты.", "Только отображение, без изменения сетки."),

    # Вкладка 4: Экспорт
    "export_mode_paint": ("Покраска (1 меш · Реком.)", "Единый герметичный меш с paint_color (T1–T4) + basematerials — идеально для цветных моделей в Snapmaker Orca.", "Нет лишних внутренних стенок между цветами."),
    "export_mode_parts": ("Сборка по частям (Пластики)", "Отдельные части внутри одной сборки (<components>) с жёстким extruder 1–4.", "Лучший выбор для разных пластиков (PLA + TPU/PETG)."),
    "export_mode_std": ("Стандартный 3MF", "Универсальный 3MF с <basematerials> без специфических тегов Orca.", "Для сторонних программ и просмотрщиков."),
    "embed_project": ("Встроенные профили не включены в публичную редакцию", "Полный проект выбранного слайсера: принтер, палитра, температуры и параметры JSON.", "Orca 2.5.4: 0.2 мм; Snapmaker Orca: 0.2/0.4 мм."),
    "export_drop": ("Положить на стол (Z = 0)", "Опускает нижнюю точку модели на Z = 0 только внутри файла .3MF (в сцене Blender объект не двигается).", "Модель сразу стоит на столе слайсера."),
    "export_center": ("Центр стола принтера", "Ставит модель строго в центр рабочей площадки принтера из вкладки «Подготовка».", "Удобно для мгновенной нарезки."),
    "export_lay_flat": ("Спинкой на стол (-90° X)", "Кладет вертикальный значок/барельеф плоской спинкой (+Y) на стол внутри .3MF.", "В Blender модель остаётся стоять вертикально."),
    "export_ver": ("Автонумерация (_v2, _v3)", "Добавляет _v2, _v3, если файл с таким именем уже существует.", "Никогда не затрёте удачный предыдущий .3MF."),
    "export_spool_txt": ("Карта катушек рядом (.txt)", "Создаёт рядом с .3MF памятку: сопло, слой, цвета HEX, пластики и температуры по головам T1–T4.", "Удобная шпаргалка при загрузке катушек в принтер."),
    "choose_dir": ("Выбрать папку сохранения", "Открывает выбор папки на диске для всех экспортов .3MF.", "По умолчанию (//) — рядом с текущим .blend."),
    "open_dir": ("Открыть папку в проводнике", "Открывает папку с готовыми .3MF файлами.", "Сразу можно перетащить файл в Snapmaker Orca."),
    "export_3mf": ("Экспорт .3MF (с прогресс-баром)", "Асинхронно собирает цветной .3MF с сохранением голов T1–T4 и настроек печати (можно отменить по Esc).", "Имя файла автоматически содержит число цветов, пластики и сопло."),
    "export_3mf_as": ("Сохранить .3MF как…", "Открывает диалог сохранения Blender с предзаполненным именем файла.", "Выбранная папка запомнится для следующих экспортов."),
    "ui_design_fold": ("Дизайн UI и классическая панель", "Цвет акцента, скругление, встроенные пояснения и переключение на классический вид Blender.", _WHEEL_NOTE),
    "classic_switch": ("Классическая панель Blender", "Переключает на стандартный интерфейс Blender (вернуться в Smart Card UI можно кнопкой сверху).", "Все 4 вкладки работают одинаково в обоих режимах."),
}


def push_note(text, is_error=False, level=None):
    _STATE["note"] = (str(text), time.time(), level or ("ERROR" if is_error else "OK"))


def redraw_all_view3d():
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
    except Exception:
        pass
    return None


def _accent_rgb(hue, sat):
    return colorsys.hsv_to_rgb(hue % 1.0, max(0.0, min(1.0, sat)), 1.0)


def _lum(rgb):
    return sum(k*(x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4)
               for k,x in zip((.2126,.7152,.0722),rgb))


def _ink(bg):
    # Choose the higher contrast of black and white for the actual sRGB fill.
    return (0.,0.,0.,1.) if _lum(bg) > .179128785 else (1.,1.,1.,1.)


def _readable(fg,bg):
    a,b = sorted((_lum(fg),_lum(bg)))
    return fg if (b+.05) >= 4.5*(a+.05) else _ink(bg)


def retint_from_prefs(context=None):
    p = prefs.get_addon_prefs(context)
    hue = float(getattr(p, "accent_hue", prefs.ACCENT_HUE_DEF)) if p else prefs.ACCENT_HUE_DEF
    sat = float(getattr(p, "accent_sat", prefs.ACCENT_SAT_DEF)) if p else prefs.ACCENT_SAT_DEF
    corner = float(getattr(p, "corner", prefs.CORNER_DEF)) if p else prefs.CORNER_DEF
    r, g, b = _accent_rgb(hue, sat)
    _COLORS["accent"] = (r, g, b, 1.0)
    _COLORS["accent_hover"] = _accent_rgb(hue, sat * 0.78) + (1.0,)
    _COLORS["accent_soft"] = (r, g, b, 0.16)
    _COLORS["on_accent"] = _ink(_COLORS["accent"])
    _COLORS["picked"] = (r * 0.235, g * 0.235, b * 0.235, 1.0)
    _COLORS["r_ctl"] = corner
    _COLORS["r_card"] = corner * 1.75
    _COLORS["r_box"] = corner * 0.75
    _COLORS["r_logo"] = corner * 0.875


def is_card_mode_enabled(context=None):
    p = prefs.get_addon_prefs(context)
    if p is None:
        return True
    if getattr(p, "classic_panel", False):
        return False
    return getattr(p, "panel_location", "TAB_TOP") in ("TAB_TOP", "TAB_DEFAULT")


def active_tab_name(context=None):
    p = prefs.get_addon_prefs(context)
    if p is not None:
        nm = (getattr(p, "custom_tab_name", "") or "").strip()
        if nm:
            return nm
    return "U1 Color"


def _has_fileselect_window_open():
    if _STATE["fileselect_pending"]:
        return True
    try:
        wm = bpy.context.window_manager
        if wm and wm.windows:
            for win in wm.windows:
                scr = getattr(win, "screen", None)
                if scr and any(a.type == 'FILE_BROWSER' for a in scr.areas):
                    return True
    except Exception:
        pass
    return False


def _find_main_view3d_override(preferred=None):
    wm = bpy.context.window_manager
    if not wm or not wm.windows:
        return None
    if preferred:
        for win in wm.windows:
            for area in win.screen.areas:
                if area.type == "VIEW_3D":
                    for reg in area.regions:
                        if reg.type == "WINDOW" and reg.as_pointer() == preferred:
                            return (win, area, reg)
    for win in wm.windows:
        scr = getattr(win, "screen", None)
        if not scr or any(a.type == 'FILE_BROWSER' for a in scr.areas):
            continue
        for area in scr.areas:
            if area.type == 'VIEW_3D':
                reg = next((r for r in area.regions if r.type == 'WINDOW'), None)
                if reg is not None:
                    return (win, area, reg)
    return None


def _schedule_deferred_operator(op_id, op_kw=None, is_fileselect=False):
    kw = dict(op_kw or {})
    preferred = _STATE.get("hot")

    from . import history
    queued = history.generation
    def _runner():
        if _STATE["quit"] or queued != history.generation:
            _STATE["fileselect_pending"] = False
            return None
        try:
            mod_name, _, fn_name = op_id.partition(".")
            op_fn = getattr(getattr(bpy.ops, mod_name, None), fn_name, None)
            if op_fn is not None:
                ctx_tuple = _find_main_view3d_override(preferred)
                if ctx_tuple is not None:
                    win, area, win_reg = ctx_tuple
                    with bpy.context.temp_override(window=win, area=area, region=win_reg):
                        op_fn('INVOKE_DEFAULT', **kw)
                else:
                    op_fn('INVOKE_DEFAULT', **kw)
        except Exception as exc:
            push_note(str(exc)[:68], is_error=True)
        finally:
            if is_fileselect:
                _STATE["fileselect_pending"] = False
        return None

    bpy.app.timers.register(_runner, first_interval=0.04 if is_fileselect else 0.01)


def pause_for_slot_editor():
    # A native N-panel takes exclusive control until Apply or Cancel.
    _STATE.update(modal=False, token=_STATE["token"]+1, slot_press=None, drag=None,
                  hover=None, tip=None, tip_shown=None, dropdown=None, typing=None,
                  was_up=False, hot=None, hot_area=None, widgets=[], regions={})


def is_visible(context, area=None):
    if slot_editor.active(context) or head_presets.editor_active(context) or not is_card_mode_enabled(context):
        return False
    if area is None:
        area = getattr(context, "area", None)
    if area is None or area.type != "VIEW_3D":
        return False
    space = area.spaces.active
    if not getattr(space, "show_region_ui", False):
        return False
    tab_name = active_tab_name(context)
    for r in area.regions:
        if r.type == "UI":
            if r.width < 60:
                return False
            return getattr(r, "active_panel_category", "") == tab_name
    return False


def _is_showing_anywhere():
    if not is_card_mode_enabled():
        return False
    tab_name = active_tab_name()
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type != "VIEW_3D":
                    continue
                if not getattr(area.spaces.active, "show_region_ui", False):
                    continue
                for r in area.regions:
                    if r.type == "UI" and r.width >= 60 and getattr(r, "active_panel_category", "") == tab_name:
                        return True
    except Exception:
        pass
    return False


# =====================================================================
# GPU ПРИМИТИВЫ И ТЕКСТ
# =====================================================================

def _round_rect_tris(x, y, w, h, r, steps=5):
    r = max(0.0, min(r, w * 0.5, h * 0.5))
    pts = []
    corners = (
        (x + w - r, y + h - r, 0.0),
        (x + r, y + h - r, math.pi * 0.5),
        (x + r, y + r, math.pi),
        (x + w - r, y + r, math.pi * 1.5),
    )
    for cx, cy, a0 in corners:
        for i in range(steps + 1):
            a = a0 + (math.pi * 0.5) * (i / steps)
            pts.append((cx + math.cos(a) * r, cy + math.sin(a) * r))
    mid = (x + w * 0.5, y + h * 0.5)
    tris = []
    n_p = len(pts)
    for i in range(n_p):
        tris.extend((mid, pts[i], pts[(i + 1) % n_p]))
    return tris


def _fill(shader, x, y, w, h, r, color):
    if w <= 0.0 or h <= 0.0:
        return
    batch = batch_for_shader(shader, "TRIS", {"pos": _round_rect_tris(x, y, w, h, r)})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _trim_text(s, max_px, size, scale):
    if max_px is None or max_px <= 0:
        return s
    blf.size(0, size * scale)
    tw, _ = blf.dimensions(0, s)
    if tw <= max_px:
        return s
    ell = "…"
    lo, hi = 0, len(s)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        tw2, _ = blf.dimensions(0, s[:mid] + ell)
        if tw2 <= max_px:
            lo = mid
        else:
            hi = mid - 1
    return (s[:lo] + ell) if lo > 0 else ell


def _draw_text(s, x, y, size, color, scale, right=None, mid=None, bold=False, max_w=None):
    s = tr(s)
    blf.size(0, size * scale)
    if max_w is not None:
        s = _trim_text(s, max_w * scale, size, scale)
    blf.color(0, *color)
    if right is not None or mid is not None:
        tw, _ = blf.dimensions(0, s)
        x = (right - tw) if right is not None else (mid - tw * 0.5)
    blf.position(0, x, y, 0)
    blf.draw(0, s)
    if bold:
        blf.position(0, x + max(0.55, 0.45 * scale), y, 0)
        blf.draw(0, s)


def _wrap_text(text, max_w, size, scale):
    blf.size(0, size * scale)
    limit = max_w * scale
    out = []
    for para in str(tr(text)).split("\n"):
        cur = ""
        for word in para.split(" "):
            cand = (cur + " " + word) if cur else word
            tw, _ = blf.dimensions(0, cand)
            if tw <= limit or not cur:
                cur = cand
            else:
                out.append(cur)
                cur = word
        if cur:
            out.append(cur)
    return out


# =====================================================================
# ТАЙМЕРЫ, КОЛЕСО МЫШИ И ВВОД С КЛАВИАТУРЫ
# =====================================================================

def _redraw_hot(context=None, area=None):
    hot = _STATE.get("hot_area")
    if hot is not None:
        for win in bpy.context.window_manager.windows:
            for a in win.screen.areas:
                if a.as_pointer() == hot:
                    a.tag_redraw()
                    return
    if area is not None:
        area.tag_redraw()
        return
    redraw_all_view3d()


def _settle_timer():
    if not _STATE["dirty"] or _STATE["quit"]:
        _STATE["dirty"] = False
        return None
    _STATE["dirty"] = False
    _STATE["painted"] = time.time()
    _STATE["asked"] = _STATE["painted"]
    _redraw_hot()
    return None


def _tip_timer():
    if _STATE["quit"] or _STATE["tip"] is None or not _STATE["was_up"]:
        return None
    tip = _STATE["tip"]
    waited = time.time() - tip[2]
    if waited >= _TIP_DELAY:
        if _STATE.get("tip_shown") != tip:
            _STATE["tip_shown"] = tip
            _redraw_hot()
        return None
    return max(0.03, min(0.08, _TIP_DELAY - waited + 0.015))


def _schedule_tip_timer():
    if _STATE["quit"] or _STATE["tip"] is None:
        return
    try:
        if not bpy.app.timers.is_registered(_tip_timer):
            bpy.app.timers.register(_tip_timer, first_interval=0.06)
    except Exception:
        pass


def _save_prefs_timer():
    if _STATE["quit"]:
        return None
    target = _STATE.get("save_prefs_at", 0.0)
    if target <= 0.0:
        return None
    rem = target - time.time()
    if rem > 0.02:
        return min(0.5, rem)
    _STATE["save_prefs_at"] = 0.0
    try:
        bpy.ops.wm.save_userpref()
    except Exception:
        pass
    return None


def _request_save_prefs(delay=0.65):
    _STATE["save_prefs_at"] = time.time() + delay
    try:
        if not bpy.app.timers.is_registered(_save_prefs_timer):
            bpy.app.timers.register(_save_prefs_timer, first_interval=delay)
    except Exception:
        pass


def _adjust_wheel_value(widgets, over_idx, direction, shift=False, ctrl=False):
    it = widgets[over_idx]
    kind = it["kind"]
    if kind == "field":
        if over_idx + 1 < len(widgets) and widgets[over_idx + 1]["kind"] == "bar":
            bar_it = widgets[over_idx + 1]
            owner, prop = bar_it["act"][1]
            lo, hi, decimals = bar_it["lo"], bar_it["hi"], bar_it.get("decimals", 0)
            save = bool(it.get("save") or bar_it.get("save"))
        else:
            owner, prop, lo, hi, decimals = it["act"][1]
            save = bool(it.get("save"))
    elif kind in ("bar", "ramp"):
        owner, prop = it["act"][1]
        lo, hi, decimals = it["lo"], it["hi"], it.get("decimals", 0)
        save = bool(it.get("save") or kind == "ramp")
    else:
        return False

    if prop in _WHEEL_STEPS:
        base_s, fine_s, coarse_s = _WHEEL_STEPS[prop]
        step = fine_s if shift else (coarse_s if ctrl else base_s)
    else:
        span = float(hi - lo) or 1.0
        step = max(1.0, round(span / 20.0)) if not decimals else span / 25.0

    cur = float(getattr(owner, prop))
    nv = max(float(lo), min(float(hi), cur + float(direction) * float(step)))
    if not decimals:
        nv_final = int(round(nv))
        if nv_final == int(round(cur)) and direction != 0:
            nv_final = int(max(lo, min(hi, int(round(cur)) + int(direction))))
    else:
        nv_final = round(nv, max(2, int(decimals) + 1))

    if nv_final == getattr(owner, prop):
        return False
    try:
        setattr(owner, prop, nv_final)
    except Exception:
        return False
    if save:
        _request_save_prefs()
    return True


def _typing_here(it):
    t = _STATE["typing"]
    if t is None or it.get("kind") != "field":
        return False
    act = it.get("act")
    if not act or act[0] != "type" or act[1][1] != t["prop"]:
        return False
    try:
        return act[1][0].as_pointer() == t["owner"].as_pointer()
    except Exception:
        return False


def _stop_typing(context, apply_val):
    t = _STATE["typing"]
    _STATE["typing"] = None
    if t is None:
        return
    if apply_val and t["text"].strip() not in ("", "-", ".", "-."):
        try:
            val = float(t["text"].replace(",", "."))
        except ValueError:
            val = None
        if val is not None:
            lo, hi = t["lo"], t["hi"]
            val = min(max(val, lo), hi)
            try:
                setattr(t["owner"], t["prop"], int(round(val)) if not t["decimals"] else val)
            except Exception:
                pass
            if t.get("save"):
                _request_save_prefs()
    _redraw_hot(context, getattr(context, "area", None))


def _get_enum_items(owner, prop_name):
    rna_p = owner.bl_rna.properties.get(prop_name)
    if rna_p is None:
        return []
    return [(it.identifier, it.name, it.description) for it in rna_p.enum_items]


def _resolve_tip(tip_key_or_tuple):
    if tip_key_or_tuple is None:
        return None
    if isinstance(tip_key_or_tuple, tuple):
        return tuple(tr(x) for x in tip_key_or_tuple)
    tip = _TIPS.get(tip_key_or_tuple)
    return tuple(tr(x) for x in tip) if tip else None


# =====================================================================
# ПОСТРОЕНИЕ МАКЕТА SMART CARD UI v2.0 (4 ВКЛАДКИ)
# =====================================================================

def _build_layout(context, region):
    u1p = getattr(context.scene, "u1cs_props", None)
    if u1p is None:
        return [], (0.0, 0.0, 0.0, 0.0)

    p = prefs.get_addon_prefs(context)
    show_hints = bool(getattr(p, "show_inline_hints", True)) if p else True
    scale = context.preferences.system.ui_scale or 1.0

    heads = 0.0
    area = getattr(context, "area", None)
    if area is not None:
        for r in area.regions:
            if r.type in {"HEADER", "TOOL_HEADER"}:
                heads += r.height

    x = region.width / scale - _TAB_STRIP - _CARD_W
    top = (region.height - heads) / scale - 6.0
    inner = _CARD_W - _PAD * 2.0
    left = x + _PAD
    y = [top - _PAD]
    w = []

    def put(kind, h, gap=_GAP, **kw):
        kw["kind"] = kind
        kw["rect"] = (left, y[0] - h, inner, h)
        w.append(kw)
        y[0] -= h + gap
        return kw

    def section(text):
        put("section", 14.0, gap=4.0, text=text)

    def rule():
        put("rule", 1.0, gap=_GAP + 2.0)

    def hint(text, force=False):
        if not force and not show_hints:
            return
        lines = _wrap_text(text, inner - 6.0, 9.5, scale)
        for idx_l, ln in enumerate(lines):
            w.append({"kind": "hint", "rect": (left + 3.0, y[0] - 11.5, inner - 6.0, 11.5), "text": ln})
            y[0] -= 12.4 if idx_l < len(lines) - 1 else 14.8

    def badge(text, level="INFO", tip=None):
        lines = _wrap_text(text, inner - 16.0, 9.9, scale)
        h = max(24.0, 10.0 + len(lines) * 13.4)
        put("badge", h, gap=_GAP, lines=lines, level=level, tip=_resolve_tip(tip))

    def chips_weighted(items, cur, act_fn, h=28.0):
        gap_c = 4.0
        tot_wt = sum(it[3] if len(it) > 3 else 1.0 for it in items)
        avail = inner - gap_c * (len(items) - 1)
        cx = left
        for it in items:
            name, code = it[0], it[1]
            tip = it[2] if len(it) > 2 else None
            wt = it[3] if len(it) > 3 else 1.0
            cw = avail * (wt / tot_wt)
            w.append({
                "kind": "chip",
                "rect": (cx, y[0] - h, cw, h),
                "text": name,
                "on": (cur == code),
                "tip": _resolve_tip(tip),
                "act": act_fn(code),
            })
            cx += cw + gap_c
        y[0] -= h + _GAP

    def switch(text, owner, prop, tip=None, save=False):
        if owner is not None and hasattr(owner, prop):
            put("switch", 27.0, gap=1.0, text=text, tip=_resolve_tip(tip), save=save,
                on=bool(getattr(owner, prop)), act=("prop", (owner, prop)))

    def field(text, owner, prop, lo, hi, decimals=0, suffix="", tip=None, save=False):
        if owner is None or not hasattr(owner, prop):
            return
        val = getattr(owner, prop)
        shown = (f"{int(val):,}" if not decimals else f"{val:.{decimals}f}") + suffix
        rtip = _resolve_tip(tip)
        put("field", 23.0, gap=4.0, text=text, shown=shown, tip=rtip, save=save,
            act=("type", (owner, prop, lo, hi, decimals)))
        put("bar", 12.0, gap=_GAP, value=val, lo=lo, hi=hi, decimals=decimals, tip=rtip, save=save,
            act=("slide", (owner, prop)))

    def dropdown(label, owner, prop, tip=None):
        items = _get_enum_items(owner, prop)
        cur = getattr(owner, prop)
        cur_name = next((nm for ident, nm, _ in items if ident == cur), str(cur))
        put("dropdown", 26.0, gap=_GAP, label=label, text=cur_name,
            tip=_resolve_tip(tip), act=("dropdown", (owner, prop, items)))

    def btn(text, op_id, kind="btn", h=_ROW, tip=None, op_kwargs=None, enabled=True):
        kw = {"text": text, "tip": _resolve_tip(tip), "enabled": enabled}
        if enabled:
            kw["act"] = ("op", (op_id, op_kwargs or {}))
        put(kind, h, **kw)

    def btn_row(items, kind="btn", h=_ROW):
        n = len(items)
        cw = (inner - 5.0 * (n - 1)) / float(n)
        for k, item in enumerate(items):
            name, op_id = item[0], item[1]
            tip = item[2] if len(item) > 2 else None
            en = item[3] if len(item) > 3 else True
            op_kw = item[4] if len(item) > 4 else {}
            d = {
                "kind": kind,
                "rect": (left + k * (cw + 5.0), y[0] - h, cw, h),
                "text": name,
                "tip": _resolve_tip(tip),
                "enabled": en,
            }
            if en:
                d["act"] = ("op", (op_id, op_kw))
            w.append(d)
        y[0] -= h + _GAP

    def quiet_fold(key, text, tip=None):
        open_ = key in _STATE["open"]
        put("quietfold", 22.0, gap=4.0, text=text, on=open_, tip=_resolve_tip(tip), act=("fold", key))
        return open_

    def part_controls():
        from . import part_picker
        section("ДЕТАЛЬ ЦЕЛИКОМ")
        dropdown("Метод",u1p,"part_mode")
        mode=u1p.part_mode
        if mode=="RELIEF":
            field("Допуск основания",u1p,"part_tolerance_mm",.001,2.,decimals=3,suffix=" мм")
            hint("Сначала щёлкните по плоской основе, затем по выступающим буквам или фигурам.",force=True)
        elif mode=="SHAPE":
            field("Угол стыка",u1p,"part_concavity_deg",1.,150.,decimals=1,suffix="°")
            hint("Вогнутый стык ограничивает деталь. Внешние углы остаются внутри.",force=True)
        elif mode=="ISLAND":
            hint("ЛКМ выбирает весь связный фрагмент независимо от цвета.",force=True)
        else:
            dropdown("Искать",u1p,"part_prompt")
            if u1p.part_prompt=="CUSTOM":
                btn("Запрос · "+u1p.part_custom,"u1cs.part_query",kind="ghost",h=25.)
            dropdown("Ракурсы",u1p,"part_views")
            if quiet_fold("part_ai_settings","Пороги распознавания"):
                field("Порог SAM 3",u1p,"part_confidence",.1,.95,decimals=2)
                field("Порог переноса",u1p,"part_vote",.1,.95,decimals=2)
            hint("Нужны локальные веса SAM 3 и Python. Первый ракурс берётся из 3D-вида.",force=True)
        switch("Главный цвет каждой детали · D",u1p,"part_dominant")
        enabled=quick_paint.can_prepare(context)
        btn(("Найти локально" if mode=="AI" else "Выбрать деталь")+(" → Авто" if u1p.part_dominant else f" → T{u1p.edit_active_toolhead}"),
            "u1cs.choose_paint_tool",kind="run",h=30.,enabled=enabled,op_kwargs={"tool":"PART"})
        if enabled:
            hint("ЛКМ добавить или снять · 1–4 цвет · Enter применить · Esc отменить")
        elif not mesh_engine.is_modal_tool_active() and not mesh_engine.is_preview_active():
            hint("Выберите видимую модель Blender и активную голову.",force=True)

    # --- ШАПКА ---
    from . import about
    put("brand", 44.0, gap=6.0)
    w.append({"kind":"quietfold","rect":(left,y[0]-25.0,inner-142.0,24.0),
              "text":"О программе","on":u1p.about_open,
              "act":("op",("u1cs.toggle_about",{}))})
    w.append({"kind":"ghost","rect":(left+inner-144.0,y[0]-25.0,88.0,24.0),
              "text":"? Справка","act":("op",("u1cs.open_manual",{"chapter":about.chapter_for(u1p)}))})
    if p is not None:
        w.append({
            "kind": "icon_toggle", "rect": (left + inner - 54.0, y[0] - 25.0, 24.0, 24.0),
            "text": "i", "on": show_hints, "tip": _resolve_tip("header_hints"),
            "act": ("prop", (p, "show_inline_hints")), "save": True,
        })
    w.append({
        "kind": "gear", "rect": (left + inner - 26.0, y[0] - 25.0, 24.0, 24.0),
        "tip": _resolve_tip("header_prefs"), "act": ("op", ("u1cs.open_addon_prefs", {})),
    })
    y[0] -= 26.0 + _GAP + 2.0

    # Global T1–T4 palette. The body scrolls independently below the header.
    from . import quick_paint
    act_t=int(u1p.edit_active_toolhead)
    sw_h=47.0
    sw_gap=5.0
    sw_w=(inner-3*sw_gap)/4.0
    for i in range(1,5):
        slot=u1p.get_slot(i)
        suffix=" · S" if slot["role"]=="SUPPORT" else (" ×" if not slot["enabled"] else "")
        w.append({"kind":"swatch_tile",
                  "rect":(left+(i-1)*(sw_w+sw_gap),y[0]-sw_h,sw_w,sw_h),
                  "color":presets.linear_rgb_to_srgb(slot["color"])+(1.,),
                  "enabled":slot["enabled"],"on":i==act_t,
                  "tag":("● " if i==act_t else "")+f"T{i}"+suffix,
                  "filament":presets.FILAMENT_DB[slot["type"]]["label"],
                  "tip":(f"T{i} · {slot['name']}",slot['profile']+" · "+presets.rgb_to_hex(slot["color"]),
                         "S — поддержки; × — отключена. Нажмите для выбора головы."),
                  "act":("enum",(u1p,"edit_active_toolhead",str(i)))})
    y[0]-=sw_h+3.
    selected=u1p.get_slot(act_t)
    put("label",13.,gap=3.,text=f"T{act_t} · {selected['name']}",size=10.,color=_COLORS["text"],
        tip=(selected["name"],selected["profile"],f"Сопло {selected['nozzle_c']}°C · стол {selected['bed_c']}°C"))
    from . import filament_profiles
    sizes=filament_profiles.nozzle_sizes(filament_profiles.decode(selected))
    mismatch=bool(head_presets.nozzle_warning([u1p.get_slot(i) for i in range(1,5)],u1p.nozzle_diameter))
    put("label",12.,gap=4.,text=("Профили для другого сопла!" if mismatch else f"{presets.FILAMENT_DB[selected['type']]['label']} · {selected['nozzle_c']}° / {selected['bed_c']}°"+(" · JSON" if selected.get("profile_json") else "")),size=9.6,color=_COLORS["warn_fg"] if mismatch else _COLORS["text_dim"])
    # Native slot editor is opened on mouse release rather than mouse press.
    enabled=not progress_state.PROGRESS['busy'] and not mesh_engine.is_preview_active()
    if u1p.active_tab == 'PREP':
        half=(inner-5.)/2.
        w.append({"kind":"btn","rect":(left,y[0]-24.,half,24.),
                  "text":f"Настроить T{act_t}","enabled":enabled,"tip":_resolve_tip("swatch_click"),
                  **({"act":("slot",act_t)} if enabled else {})})
        w.append({"kind":"btn","rect":(left+half+5.,y[0]-24.,half,24.),
                  "text":f"JSON → T{act_t}","enabled":enabled,
                  "tip":("Загрузить пластик","Откройте JSON филамента Orca / Snapmaker Orca.","Автоматически читает цвет, тип, температуры и имя профиля."),
                  **({"act":("op",("u1cs.import_filament",{"slot_idx":act_t}))} if enabled else {})})
        y[0]-=24.+_GAP
        can_quick=quick_paint.ready(context) and quick_paint.idle(context)
        can_fill=can_quick and selected["enabled"] and selected["role"]!="SUPPORT"
        btn_row((("◉ Меню · Shift+Q", "u1cs.paint_pie", ("Круговое меню · Shift+Q","Наведите курсор на модель и нажмите Shift+Q, чтобы открыть инструменты в этой точке.","Кнопка открывает меню в свободной части вида. Первый инструмент автоматически подготовит копию."),can_quick,{"from_panel":True}),
                 (f"Залить объект T{act_t}", "u1cs.paint_object",("Заливка объекта","Окрашивает активный объект целиком. Для обычной модели создаёт копию.","После заливки можно сразу использовать локальные инструменты."),can_fill)),kind="run",h=28.)
    # One shared preset entry point, available above all four main tabs.
    preset_name=head_presets.current_label(u1p)
    preset_w=inner-100.
    w.append({"kind":"label","rect":(left,y[0]-22.,preset_w,19.),"text":preset_name,"size":10.5,"color":_COLORS['text'],
              "tip":("Комплект головок",preset_name,"* — изменённые параметры ещё не сохранены в пресете.")})
    w.append({"kind":"ghost","rect":(left+preset_w+4.,y[0]-25.,96.,25.),"text":"Готово" if u1p.head_presets_open else "Пресеты",
              "enabled":enabled and head_presets.idle(context),"act":("op",("u1cs.preset_toggle",{})) if enabled and head_presets.idle(context) else None})
    y[0]-=25.+_GAP
    # --- 4 ЧИСТЫЕ ВКЛАДКИ ---
    tab = u1p.active_tab
    chips_weighted(
        (
            ("Подгот.", "PREP", "tab_PREP", 1.05),
            ("Сегм.", "SEG", "tab_SEG", 0.90),
            ("Покрас", "EDIT", "tab_EDIT", 1.00),
            ("Экспорт", "EXPORT", "tab_EXPORT", 1.05),
        ),
        tab,
        lambda c: ("enum", (u1p, "active_tab", c)),
        h=29.0,
    )

    # Pin all controls above the tab body even when scrolling.
    header_bottom=y[0]
    header_count=len(w)
    y[0]+=_STATE["scroll"]
    # --- ЖИВОЙ ПРОГРЕСС-БАР ---
    prog = progress_state.PROGRESS
    if prog["busy"]:
        pct = int(round(prog["shown"] * 100.0))
        sec = max(0.0, time.time() - prog["t0"])
        put("progress_bar", 30.0, gap=3.0, text=f"{prog['title']} · {pct}%", frac=float(prog["shown"]), tip=_resolve_tip("progress_bar"))
        put("label", 13.0, gap=_GAP, text=f"{prog['stage']} · {sec:.1f}с · Esc — стоп", size=9.5, color=_COLORS["accent"])

    # --- БАННЕР АКТИВНОГО 3D-ИНСТРУМЕНТА ---
    if mesh_engine.is_modal_tool_active():
        m_lbl = mesh_engine.ACTIVE_MODAL_TOOL.get("label", "3D-инструмент")
        badge(f"АКТИВЕН: {m_lbl}\nEnter применить · Esc отменить · Alt+Z X-Ray", level="WARN")

    from . import model_workflow as workflow
    if u1p.compare_work:
        badge("Показан исходник модели",level="INFO")
        btn("Вернуться к покрасу","u1cs.compare_original",kind="run",h=30.)
    if mesh_engine._PREVIEW.get("isolate_head"):
        badge(f"Изоляция T{mesh_engine._PREVIEW['isolate_head']} · только просмотр",level="INFO")
        btn("Показать всю модель · Esc","u1cs.seg_preview_cancel",kind="run",h=30.)

    # =========================================================
    # ВКЛАДКА 1: ПОДГОТОВКА (Слайсер, Сопло, 4 головы T1–T4)
    # =========================================================
    if u1p.about_open:
        section("Digital Color Paint Studio")
        hint("Александр Синягин · DCPS 2.3.11",force=True)
        hint(about.edition()+" · GPL-3.0-or-later",force=True)
        hint("Доступные инструменты каждому. Будущее создаем вместе.",force=True)
        for ru,en,chapter in about.LINKS:
            btn(ru,"u1cs.open_manual",op_kwargs={"chapter":chapter})
    elif u1p.head_presets_open:
        section("КОМПЛЕКТЫ ГОЛОВОК")
        rows=head_presets.entries();choice=head_presets.selected(u1p)
        opts=[(r['id'],r['name'],'Заводской' if r['builtin'] else 'Пользовательский') for r in rows]
        switch("Применять при выборе",u1p,"head_preset_auto_apply")
        put('dropdown',27.,text=choice['name'],label='Комплект',act=('dropdown',(u1p,'head_preset_choice',opts)),
            tip=('Комплект T1–T4',choice['name'],'Применяется при выборе, если включено.'))
        # Palette preview, without touching the actual model/catушки above.
        ww=(inner-15.)/4.
        for i,slot in enumerate(choice['slots']):
            w.append({'kind':'swatch_tile','rect':(left+i*(ww+5.),y[0]-44.,ww,44.),'color':presets.linear_rgb_to_srgb(slot['color'])+(1.,),
                      'enabled':slot['enabled'],'on':False,'tag':f'T{i+1}'+(' S' if slot['role']=='SUPPORT' else (' ×' if not slot['enabled'] else '')),
                      'filament':presets.FILAMENT_DB[slot['type']]['label'],'tip':(slot['name'],slot['profile'],f"Сопло {slot['nozzle_c']}° / стол {slot['bed_c']}°")})
        y[0]-=44.+_GAP
        valid=head_presets.idle(context);user=not choice['builtin'];write=valid and not head_presets.error()
        applied=(u1p.head_preset_id==choice['id'] and head_presets.matches(u1p,choice))
        badge('Комплект активен' if applied else 'Комплект ещё не применён',level='OK' if applied else 'INFO')
        warning=head_presets.nozzle_warning(choice['slots'],u1p.nozzle_diameter)
        if warning:badge(warning,level='WARN')
        btn('Применить к T1–T4','u1cs.preset_apply',kind='run',h=31.,enabled=valid,op_kwargs={'key':choice['id']})
        btn_row((("Редактировать" if user else "Копировать",'u1cs.preset_edit',None,write,{"new":False}),
                 ('Удалить','u1cs.preset_delete',None,write and user)),h=27.)
        if user:btn('Обновить текущими головками','u1cs.preset_update',kind='ghost',h=27.,enabled=write)
        rule()
        btn('+ Сохранить текущие как пресет','u1cs.preset_edit',kind='run',h=31.,enabled=write,op_kwargs={'new':True})
        if head_presets.error():badge(head_presets.error(),level='ERROR')
        elif choice['builtin']:hint('Заводской комплект можно скопировать и изменить.',force=True)
        elif not u1p.head_preset_auto_apply:hint('Редактирование сохранённого комплекта не меняет модель до применения.',force=True)
        rule()
        section("ИМПОРТ И ЭКСПОРТ")
        btn("Экспорт выбранного пресета","u1cs.preset_export",h=28.,enabled=write,op_kwargs={'key':choice['id'],'whole_library':False})
        btn("Импорт пресета","u1cs.preset_import",h=28.,enabled=write,op_kwargs={'whole_library':False})
        btn("Экспорт всех пресетов","u1cs.preset_export",h=28.,enabled=write and bool(head_presets.cached()),op_kwargs={'whole_library':True})
        btn("Импорт библиотеки","u1cs.preset_import",h=28.,enabled=write,op_kwargs={'whole_library':True})
        btn("Открыть папку пресетов","u1cs.preset_folder",kind="ghost",h=26.,enabled=valid)
    elif tab == "PREP":
        btn("Импорт настроек принтера из проекта 3MF","u1cs.import_slicer_project",kind="run",h=40.,
            tip=("Импорт настроек принтера из проекта 3MF","Только параметры принтера, процесса и катушки. Модель Blender не заменяется.","Цветная геометрия открывается через Сегментацию."),op_kwargs={'load_geometry':False})
        w[-1]['wrap']=True
        # Always show a compact live summary; imported summaries may be stale
        # after manual nozzle edits, so read the actual scene properties.
        badge(f"{u1p.printer_name} · Сопло {u1p.nozzle_diameter} мм · Слой {u1p.layer_height_mm:g} мм",level="OK" if u1p.slicer_project_file else "INFO",tip="slicer_info")
        if u1p.slicer_project_file:hint("Проект: "+u1p.slicer_project_file,force=True)
        lvl,c_title,c_tips,_=presets.analyze_material_compatibility(u1p.get_active_slots(include_support=True))
        if lvl!="OK":
            badge(c_title+(("\n"+"\n".join("• "+t for t in c_tips)) if c_tips else ""),level=lvl,tip="compat_box")
        put("quietfold",22.,gap=4.,text="Параметры печати",on=u1p.prep_print_open,tip=_resolve_tip("prep_print_fold"),act=("prop",(u1p,"prep_print_open")))
        if u1p.prep_print_open:
            dropdown("Слайсер",u1p,"export_slicer")
            chips_weighted(tuple((f"{n} мм",n,"nozzle_chip",1.) for n in ("0.2","0.4","0.6","0.8")),
                           u1p.nozzle_diameter,lambda c:("enum",(u1p,"nozzle_diameter",c)),h=26.)
            field("Высота слоя",u1p,"layer_height_mm",.04,.60,decimals=2,suffix=" мм",tip="layer_height_mm")
            field("Ширина линии",u1p,"line_width_mm",.16,1.20,decimals=2,suffix=" мм",tip="line_width_mm")
            field("Мин. пятно сопла",u1p,"min_island_area_mm2",0.,20.,decimals=2,suffix=" мм²",tip="min_island_area_mm2")
            hint(f"Стол {u1p.bed_x_mm:g}×{u1p.bed_y_mm:g}×{u1p.bed_z_mm:g} мм",force=True)
            if lvl=="OK":badge(c_title,level=lvl,tip="compat_box")

    # =========================================================
    # ВКЛАДКА 2: СЕГМЕНТАЦИЯ (Способ, Кол-во, Превью + Взрыв, Подтвердить)
    # =========================================================
    elif tab == "SEG":
        prev_on = mesh_engine.is_preview_active()
        state = mesh_engine._PREVIEW
        obj = state['view'].source_object() if prev_on else saved_model.selected(context)
        kind = saved_model.kind(obj)
        local = bool(kind and not prev_on) or bool(state['saved'])
        recalc = state['keep_tools'] is not None
        if not prev_on:
            btn("Открыть цветную модель 3MF","u1cs.import_slicer_project",kind="ghost",h=27.,op_kwargs={"load_geometry":True})
        if not prev_on:
            from . import semantic_map as sem
            if quiet_fold('semantic_build','Семантическая карта'):
                if sem.has(context.active_object):
                    btn('Открыть объекты','u1cs.semantic_action',kind='run',op_kwargs={'action':'SELECT'},enabled=sem.valid_context(context))
                switch('Окрасить объекты целиком',u1p,'semantic_auto_paint')
                field('Мин. площадь объекта, мм²',u1p,'semantic_min_area',.001,5.,decimals=3)
                btn('Карта по сегментам','u1cs.semantic_build',op_kwargs={'mode':'SEGMENTS'},enabled=sem.valid_context(context))
                btn('Карта по форме','u1cs.semantic_build',op_kwargs={'mode':'SHAPE'},enabled=sem.valid_context(context))
                dropdown('Уровень детализации',u1p,'semantic_detail')
                dropdown('Ракурсы',u1p,'part_views')
                btn('SAM 3 · Создать карту','u1cs.semantic_build',kind='run',enabled=sem.valid_context(context),op_kwargs={'mode':'AI'})
                hint('Существующая покраска сохранится, если автоокраска выключена.',force=True)
        if mesh_engine.is_modal_tool_active() and u1p.semantic_status:
            hint(u1p.semantic_status,force=True)
        if not prev_on and quick_paint.can_prepare(context) and quiet_fold('seg_part_controls','Детали по форме / SAM 3'):part_controls()
        if obj:
            name = obj.name if len(obj.name) <= 35 else obj.name[:13] + "…" + obj.name[-20:]
            info = f"{len(obj.data.polygons):,} граней"
            n = obj.data.get("u1_region_count")
            if prev_on:
                n = state["n_segs"]
            if n and (kind == 'SAVED' or prev_on):
                info += f" · {n:,} сегм." if isinstance(n, int) else ""
            badge(name + "\n" + info, level="OK" if kind else "INFO")
            if not prev_on and not kind:
                hint("Источник: "+workflow.SOURCE_LABELS[workflow.color_source(obj)],force=True)
        else:
            badge("Выделите видимую сетку в окне 3D", level="WARN")
        if not prev_on and not local and quick_paint.can_prepare(context):
            btn("Без сегментации → Покрас","u1cs.prepare_for_paint",kind="run",h=30.)
            dropdown("Основа ручной покраски",u1p,"manual_base_head")
            if obj:
                btn("По материалам → T1–T4","u1cs.material_map",kind="btn",h=28.,
                    enabled=bool(len(obj.data.polygons) and not any(mod.show_viewport for mod in obj.modifiers) and not obj.data.shape_keys))


        if local:
            needs = state['repair'] if prev_on else kind == 'RECOVER'
            if needs:
                hint("Собрать недостающую разметку по данным и материалам T1–T4 на этой сетке.", force=True)
            else:
                hint("Сохранённые цвета и границы выбранной модели. Можно сразу продолжить работу.", force=True)
            btn("Восстановить и красить" if needs else "Продолжить покрас",
                "u1cs.resume_edit", kind="run", h=36., tip="resume_edit", enabled=context.mode=='OBJECT')
            if context.mode != 'OBJECT':
                hint("Вернитесь в режим объекта клавишей Tab.", force=True)
            btn("Обновить предпросмотр" if prev_on else "Предпросмотр выделенной модели",
                "u1cs.seg_preview_build", kind="ghost", h=30., tip="selected_view")
            if prev_on:
                if state["view"].error:
                    badge("Ошибка показа · " + state["view"].error[:64], level="WARN")
                chips_weighted((("Сегменты","SEGMENTS","seg_prev_segments",1.),
                                ("Цвета U1","TOOLHEADS","seg_prev_toolheads",1.),
                                ("Как есть","ORIGINAL","saved_plain",.9)),
                               u1p.seg_preview_mode,
                               lambda c: ("enum", (u1p, "seg_preview_mode", c)), h=26.)
                switch("Подсветка 3D-границ", u1p, "seg_show_seams", tip="seg_show_seams")
                btn("Отменить предпросмотр", "u1cs.seg_preview_cancel", h=26., tip="seg_preview_cancel")
                hint("В окне 3D закройте просмотр клавишей Esc или Ctrl+Z.")
            else:
                rule()
                switch("Параметры новой разбивки",u1p,"seg_show_recalc",tip="seg_recalc")
                if u1p.seg_show_recalc:
                    hint("Меняет границы сегментов. Цвета граней сохраняются. После подтверждения появится отдельная копия.", force=True)

        if not local or (not prev_on and u1p.seg_show_recalc):
            available,uv_on,repairable=mesh_engine.uv_panel_state(context)
            if not prev_on:
                section("ИСТОЧНИК И МЕТОД")
                if not local:dropdown("Источник цвета",u1p,"seg_color_source")
                method_items=(("Авто","AUTO",None,1.),("Точная UV","UV","uv_primary",1.3),("Гибрид","HYBRID","seg_method_hybrid",1.))
                if local:method_items=(("Авто","AUTO",None,1.),("Гибрид","HYBRID","seg_method_hybrid",1.))
                chips_weighted(method_items,u1p.seg_method,lambda c:("enum",(u1p,"seg_method",c)),h=26.)
                chips_weighted((("По цвету","COLOR","seg_method_color",1.),("По форме","SHAPE","seg_method_shape",1.)),
                    u1p.seg_method,lambda c:("enum",(u1p,"seg_method",c)),h=26.)
                if not local and u1p.seg_method=="AUTO" and available:switch("Точная UV автоматически",u1p,"uv_primary")
                if not local and not uv_on and quiet_fold("seg_palette","Палитра анализа"):
                    chips_weighted((("Мои катушки","MATCH_SPOOLS","palette_spools",1.),("С модели","AUTO_LAB","palette_auto",1.)),
                        u1p.palette_mode,lambda c:("enum",(u1p,"palette_mode",c)),h=26.)
                    field("Убрать тени",u1p,"delight_strength",0.,.8,decimals=2,tip="delight_strength")
                if u1p.seg_method=="UV" and not uv_on:hint("Нужна прямая текстура Base Color; иначе выберите Гибрид.",force=True)
                dropdown("Рабочая копия",u1p,"seg_copy_mode")
            if uv_on:
                section("1. ТЕКСТУРА И КАТУШКИ")
                active_slots=u1p.get_active_slots(False)
                hint(" · ".join(f"T{q['idx']} {q['name']}" for q in active_slots) or "Включите катушки модели",force=True)
                hint("↳ Число областей определяется автоматически. Используются цвета из «Подгот.»")
                if not prev_on:
                    switch("Связать края UV",u1p,"uv_bridge",tip="uv_bridge")
                    field("Пятна до, мм²",u1p,"uv_min_area",0.,5.,decimals=2,tip="uv_min_area")
                    switch("Сильные тени",u1p,"uv_shadow")
                    if repairable:
                        btn("Восстановить цвета из ОРИГ","u1cs.restore_uv",kind="run",h=32.,tip="uv_recover")
                        hint("↳ Заменит разметку выбранной копии. Закрепления сохранятся.")
                    btn("Создать цветную копию","u1cs.texture_detail",kind="ghost",h=28.)
            else:
                section("1. КОЛИЧЕСТВО И СПОСОБ СЕГМЕНТАЦИИ")
                field("Кол-во сегментов", u1p, "seg_count", 2, 64, decimals=0, tip="seg_count")
                hint("↳ Крутите колесом мыши: при активном превью число частей меняется мгновенно!")

                if u1p.seg_method == "HYBRID":
                    hint("Гибрид учитывает текущие цвета граней и рельеф." if local or recalc else "Гибрид учитывает цвет текстуры и рельеф.")
                elif u1p.seg_method == "COLOR":
                    hint("Используются назначения T1–T4 на выбранной модели." if local or recalc else "Используются цветовые области текстуры.")
                else:
                    hint("↳ По форме: чистая 3D-геометрия, не зависит от наличия текстуры.")

                if u1p.seg_method in ("SHAPE", "HYBRID","AUTO"):
                    chips_weighted(
                        (
                            ("Органика (SDF)", "ORGANIC", "seg_shape_organic", 1.05),
                            ("Техника (Грани)", "CREASES", "seg_shape_creases", 1.05),
                        ),
                        u1p.seg_shape_kind,
                        lambda c: ("enum", (u1p, "seg_shape_kind", c)),
                        h=26.0,
                    )

                if quiet_fold("seg_adv", "Тонкие настройки анализа", tip="seg_adv_fold"):
                    if u1p.seg_method in {"HYBRID","AUTO"}:
                        field("Баланс Форма↔Цвет", u1p, "seg_hybrid_color_w", 0.10, 0.90, decimals=2, tip="seg_hybrid_color_w")
                    if u1p.seg_method == "SHAPE" and u1p.seg_shape_kind == "CREASES":
                        field("Угол складки", u1p, "seg_crease_angle", 5.0, 85.0, decimals=1, suffix="°", tip="seg_crease_angle")
                    field("Точность прокси", u1p, "seg_proxy_faces", 1500, 10000, decimals=0, tip="seg_proxy_faces")

            section("2. ПРЕДВАРИТЕЛЬНЫЙ ПРОСМОТР")
            btn(
                "Обновить предпросмотр" if prev_on else ("Новая разбивка" if local else "Предварительный просмотр"),
                "u1cs.seg_preview_build",
                kind="ghost" if prev_on else "run",
                h=34.0,
                tip="seg_recalc" if local or recalc else ("uv_preview" if uv_on else "seg_preview_build"),
                op_kwargs={"fresh": True} if local or recalc else {}, enabled=bool(obj),
            )

            if prev_on:
                err = mesh_engine._PREVIEW["view"].error
                if err:
                    badge("Ошибка показа · " + err[:64], level="WARN")
                else:
                    badge(u1p.seg_status, level="OK")
                hint("В окне 3D закройте просмотр клавишей Esc или Ctrl+Z.")
                chips_weighted(
                    (
                        ("Сегменты", "SEGMENTS", "seg_prev_segments", 1.0),
                        ("Цвета U1", "TOOLHEADS", "seg_prev_toolheads", 1.05),
                        ("Оригинал", "ORIGINAL", "seg_prev_orig", 0.95),
                    ),
                    u1p.seg_preview_mode,
                    lambda c: ("enum", (u1p, "seg_preview_mode", c)),
                    h=25.0,
                )
                if not uv_on: field("Взрыв-схема", u1p, "seg_explode_amount", 0.0, 1.0, decimals=2, tip="seg_explode")
                if not uv_on: hint("Крутите «Взрыв-схему» колесом, чтобы раздвинуть детали и проверить швы.")
                switch("Подсветка 3D-границ", u1p, "seg_show_seams", tip="seg_show_seams")
                if not uv_on: btn("Авто-подбор числа сегментов", "u1cs.seg_auto_count", kind="btn", h=25.0, tip="seg_auto_count")

                section("3. ПОДТВЕРЖДЕНИЕ")
                btn("Создать копию с новой разбивкой" if recalc else "Подтвердить → Покрас",
                    "u1cs.seg_confirm", kind="run", h=36.0, tip="seg_recalc" if recalc else "seg_confirm")
                btn("Отменить предпросмотр", "u1cs.seg_preview_cancel", kind="btn", h=25.0, tip="seg_preview_cancel")
                if recalc:
                    hint("Текущая модель сохранится. Новые границы и цвета сохранятся на рабочей копии.")
                else:
                    hint("Рабочая копия на месте; исходник сохранится." if u1p.seg_copy_mode=="HIDDEN" else "Рабочая копия рядом с исходником.")
            elif obj and not local:
                hint("Для первичного расчёта нажмите «Предварительный просмотр».")

    # =========================================================
    # ВКЛАДКА 3: РЕДАКТИРОВАНИЕ
    # =========================================================
    elif tab == "EDIT":
        from . import volume_paint
        act=context.active_object
        has_seg=bool(act and act.type=='MESH' and not mesh_engine.is_service_obj(act) and mesh_engine.has_mesh_segments(act))
        can_edit=has_seg and context.mode=='OBJECT' and not mesh_engine.is_preview_active() and quick_paint.idle(context)
        can_start=quick_paint.can_prepare(context)
        # Keep notebook index fixed while only the chosen page scrolls.
        tab_defs=[('Объекты','OBJECTS','Семантическая карта'),('Кисть','BRUSH','Покраска кистью'),('Лассо','LASSO','Обводка области'),('Объём','VOLUME','Покраска объёмной фигурой'),('Заливка','SEGMENTS','Детали, заливка, объединение, ножницы'),('Граница','AREA','Площадь и сглаживание'),('Очистка','CLEANUP','Внутренние цветовые островки')]
        active=u1p.edit_tool_tab; original_left,original_inner=left,inner
        rail_top=y[0]-_STATE['scroll'];rail_w=86.
        for i,(name,code,desc) in enumerate(tab_defs):
            w.append({'kind':'edit_tab','rect':(left,rail_top-36.-i*40.,rail_w,36.),'text':name,'on':active==code,
                      'tip':(name,desc,'Показывает настройки только этого инструмента.'),'act':('enum',(u1p,'edit_tool_tab',code)),'pinned':True})
        left+=rail_w+9.;inner-=rail_w+9.
        act_t=int(u1p.edit_active_toolhead)
        section({'OBJECTS':'СЕМАНТИЧЕСКАЯ КАРТА','BRUSH':'ПОКРАСКА КИСТЬЮ','LASSO':'ПОКРАСКА ЛАССО','VOLUME':'ПОКРАСКА ОБЪЁМОМ','SEGMENTS':'ЗАЛИВКА ОБЛАСТЕЙ','AREA':'ГРАНИЦА СЕГМЕНТА','CLEANUP':'ОЧИСТКА ОСТРОВКОВ'}[active])
        if volume_paint.marked(act):hint(f"Фигура T{volume_paint.mask_head(act)} · {act.name}",force=True)
        elif has_seg:hint(f"{act.data.get('u1_region_count','—')} сегм. · T{act_t}",force=True)
        elif saved_model.kind(act)=='RECOVER':
            btn('Восстановить и править','u1cs.resume_edit',kind='run',enabled=context.mode=='OBJECT')
        elif active!='VOLUME':
            hint('Первый инструмент создаст копию на месте.' if can_start else 'Выберите модель Blender.',force=True)
            if can_start:dropdown('Основа',u1p,'manual_base_head')

        if active!='OBJECTS' and u1p.semantic_edit_with_paint:
            hint('Уточнение смыслового объекта включено',force=True)
            switch('Уточнять карту при покраске',u1p,'semantic_edit_with_paint')
        if active=='LASSO':
            chips_weighted((('Обычное','SURFACE',None,1.),('По рельефу','RELIEF',None,1.),('По детали','DETAIL',None,1.)),u1p.edit_lasso_mode,lambda c:('enum',(u1p,'edit_lasso_mode',c)),h=27.)
        if active=='OBJECTS':
            from . import semantic_map as sem
            if not sem.has(act):
                hint('Создайте карту во вкладке Сегментация.',force=True)
                btn('Карта по сегментам','u1cs.semantic_build',kind='run',op_kwargs={'mode':'SEGMENTS'},enabled=sem.valid_context(context))
            else:
                switch('Уточнять карту при покраске',u1p,'semantic_edit_with_paint')
                rows,sel=sem.visible_rows(act);stat=sem.stats(act)
                marks=set(sem._json_list(act,'dcps_semantic_marked'))
                chips_weighted((('Объекты','SEMANTIC',None,1.),('Пластики','TOOLHEADS',None,1.)),u1p.edit_view_mode,lambda c:('enum',(u1p,'edit_view_mode',c)),h=25.)
                btn('Выбрать объект кликом','u1cs.semantic_pick',kind='run',enabled=can_edit)
                maxpage=max(1,(len(rows)+11)//12)
                if maxpage>1:field('Страница',u1p,'semantic_page',1,maxpage,decimals=0)
                offset=(min(u1p.semantic_page,maxpage)-1)*12
                for sid,rec,depth in rows[offset:offset+12]:
                    name=('● ' if sid in marks else '')+('L ' if rec.get('locked') else '')+('▸ ' if rec.get('group') else '')+sem.display_name(rec)
                    head=stat.get(sid,(0,'—'))[1]
                    rgba=sem.core.color(sid)
                    if u1p.edit_view_mode=='TOOLHEADS' and head in ('T1','T2','T3','T4'):
                        rgba=(*presets.linear_rgb_to_srgb(u1p.get_slot(int(head[1]))['color']),1.)
                    put('semantic_row',25.,text=name,head=head,depth=depth,color=rgba,on=sid==sel,enabled=can_edit,
                        act=('op',('u1cs.semantic_action',{'action':'SELECT','sid':sid})) if can_edit else ('noop',None))
                btn(f'Покрасить объект → T{act_t}','u1cs.semantic_action',kind='run',op_kwargs={'action':'PAINT'},enabled=can_edit)
                btn_row([('Название','u1cs.semantic_name',None,can_edit),('± Отметить','u1cs.semantic_action',None,can_edit,{'action':'MARK'})],h=25.)
                btn_row([('Свернуть','u1cs.semantic_action',None,can_edit,{'action':'TOGGLE'}),('Блок','u1cs.semantic_action',None,can_edit,{'action':'LOCK'})],h=25.)
                if quiet_fold('semantic_more','Управление объектами'):
                    btn('Создать группу','u1cs.semantic_action',op_kwargs={'action':'GROUP'},enabled=can_edit)
                    btn('Обновить дерево Outliner','u1cs.semantic_action',op_kwargs={'action':'OUTLINER'},enabled=can_edit)
                    btn('Объединить отмеченные','u1cs.semantic_action',op_kwargs={'action':'MERGE'},enabled=can_edit)
                    btn('Изолировать / показать','u1cs.semantic_action',op_kwargs={'action':'DIM'},enabled=can_edit)
                    btn('Выделить грани в Edit Mode','u1cs.semantic_action',op_kwargs={'action':'EDIT'},enabled=can_edit)
                    btn('Новая деталь из выделения','u1cs.semantic_name',op_kwargs={'create':True},enabled=context.mode=='EDIT_MESH' or can_edit)
                    btn('Окрасить объекты целиком','u1cs.semantic_action',op_kwargs={'action':'AUTO'},enabled=can_edit)
                    btn('Извлечь поверхность','u1cs.semantic_action',op_kwargs={'action':'EXTRACT'},enabled=can_edit)
                    btn('Уточнить по форме','u1cs.semantic_build',op_kwargs={'mode':'SHAPE','selected_only':True},enabled=can_edit)
                    btn('Уточнить SAM 3','u1cs.semantic_build',op_kwargs={'mode':'AI','selected_only':True},enabled=can_edit)
                    btn('Экспорт карты PNG + JSON','u1cs.semantic_export',enabled=can_edit)
        elif active=='LASSO' and u1p.edit_lasso_mode=='RELIEF':
            section('ЛАССО ПО РЕЛЬЕФУ')
            chips_weighted((('Авто','AUTO',None,1.),('Плоская','PLANE',None,1.),('Кривая','CURVED',None,1.)),u1p.relief_base_mode,lambda c:('enum',(u1p,'relief_base_mode',c)),h=25.)
            field('Допуск основания',u1p,'relief_base_tol',.005,2.,decimals=3,suffix=' мм')
            field('Макс. высота рельефа',u1p,'relief_max_height',.1,50.,decimals=2,suffix=' мм')
            switch('Привязка к основанию',u1p,'relief_snap')
            switch('Включать боковые стенки',u1p,'relief_walls')
            switch('Предпросмотр выделения',u1p,'relief_preview')
            switch('Сливать соседние',u1p,'edit_auto_join')
            btn(f'Лассо по рельефу → T{act_t}','u1cs.choose_paint_tool',kind='run',h=32.,enabled=can_start,op_kwargs={'tool':'RELIEF_LASSO'},tip=('Лассо по рельефу','Клик по основанию. Обведите выступы с запасом. Выделяются детали выше основания, включая скрытые боковины.','Shift+клик добавляет опоры. Enter покрасить.'))
            hint('Основание → обводка → Enter. Shift+ЛКМ опора · колесо допуск',force=True)
        elif active=='LASSO' and u1p.edit_lasso_mode=='DETAIL':
            section('ЛАССО ПО ДЕТАЛИ')
            chips_weighted((('Комби','HYBRID',('Комби','Клики — прямые отрезки, протяжка ЛКМ — свободный контур. Enter замыкает','Можно чередовать клики и штрихи в одном контуре.'),1.),('От руки','FREE',('От руки','Свободная обводка одним штрихом, замыкается при отпускании ЛКМ',''),1.)),u1p.detail_contour_mode,lambda c:('enum',(u1p,'detail_contour_mode',c)),h=25.)
            field('Чувствительность к границам',u1p,'detail_sensitivity',0.,100.,decimals=0,suffix='%')
            field('Заполнение детали',u1p,'detail_fill',0.,100.,decimals=0,suffix='%')
            field('Шаг границы детали',u1p,'detail_step_mm',.01,2.,decimals=2,suffix=' мм')
            switch('Включать скрытые боковины',u1p,'detail_walls')
            switch('Учитывать текущие цвета',u1p,'detail_color')
            switch('Автофон по контуру',u1p,'detail_auto_bg')
            switch('Сливать соседние',u1p,'edit_auto_join')
            btn(f'Лассо по детали → T{act_t}','u1cs.choose_paint_tool',kind='run',h=32.,enabled=can_start,op_kwargs={'tool':'DETAIL_LASSO'},tip=('Лассо по детали','Контур ограничивает поиск, точки уточняют границы. Не требуется поверхность основания.','Колесо расширяет или сужает цветную область. Alt+колесо меняет чувствительность; Ctrl+колесо — заполнение. O — нулевое смещение.'))
            hint('Клики/штрихи → Enter замкнуть → клик по детали → колесо → Enter покрасить' if u1p.detail_contour_mode=='HYBRID' else 'Обводка → клик → колесо ± площадь → Enter применить',force=True)
            btn('Изменить уже окрашенный сегмент','u1cs.choose_paint_tool',kind='ghost',h=28.,enabled=can_edit and quick_paint.is_workable(act),op_kwargs={'tool':'AREA'},tip=('Изменить уже окрашенный сегмент','После Enter используйте инструмент границы сегмента.','Клик по сегменту, колесо ±, Enter. При слиянии правится весь связанный сегмент.'))
        elif active in {'BRUSH','LASSO'}:
            if active=='BRUSH':
                field('Радиус кисти',u1p,'edit_brush_radius',1,320,decimals=0,suffix=' px',tip='edit_brush_radius')
            else:
                for pair in (lasso_shapes.SHAPES[:2],lasso_shapes.SHAPES[2:]):
                    chips_weighted([(name,code,(f'Лассо · {name}',desc,'Tab переключает форму.'),1.) for code,name,desc in pair],u1p.edit_lasso_shape,lambda code:('enum',(u1p,'edit_lasso_shape',code)),h=25.)
            switch('Насквозь (X-Ray)',u1p,'edit_brush_xray',tip='edit_brush_xray')
            switch('Ровный край',u1p,'edit_exact_edge',tip='cut_lasso')
            switch('Сливать соседние',u1p,'edit_auto_join')
            if active=='BRUSH':
                btn(f'Кисть → T{act_t}','u1cs.choose_paint_tool',kind='run',h=32.,tip='edit_brush',enabled=can_start,op_kwargs={'tool':'BRUSH'})
                hint('Shift+колесо — радиус · Shift+ЛКМ — прямая · Ctrl вычитает')
            else:
                btn(f'Лассо → T{act_t}','u1cs.choose_paint_tool',kind='run',h=32.,tip='lasso_paint',enabled=can_start,op_kwargs={'tool':'LASSO','keep_lasso_shape':True})
                hint(lasso_shapes.HINTS[u1p.edit_lasso_shape])
        elif active=='VOLUME':
            from . import volume_live
            mk=volume_paint.active_mask(context)
            if mk:
                mt=volume_paint.mask_head(mk)
                suffix=" · скрыта" if mk.hide_get() or mk.hide_viewport else ""
                hint(f"{mk.name} · T{mt}"+suffix,force=True)
            btn(f"Назначить фигуру → T{u1p.edit_active_toolhead}", "u1cs.mark_volume_mask",kind="btn",h=28.,
                enabled=volume_paint.can_mark(context) and quick_paint.idle(context),
                tip=("Назначить фигуру маской","Выделите отдельный замкнутый меш и выберите голову. Фигура станет цветовым трафаретом.","Маска не попадёт в 3MF и не изменит форму значка."))
            if mk:
                btn("Показать фигуру","u1cs.select_volume_mask",kind="ghost",h=24.,enabled=quick_paint.idle(context))
            if volume_paint.marked(act):
                btn("Снять роль фигуры","u1cs.unmark_volume_mask",kind="ghost",h=24.,enabled=quick_paint.idle(context))
            if mk:
                goal=volume_live.target(context)
                hint("Цель: "+goal.name if goal else "Выберите целевую модель",force=True)
                btn("Перейти к модели" if volume_paint.marked(act) else "Запомнить модель как цель",
                    "u1cs.volume_target",kind="ghost",h=25.,enabled=bool((goal and quick_paint.idle(context)) or can_start))
                switch("Живой предпросмотр",u1p,"volume_live_preview")
                if u1p.volume_live_preview:
                    switch("Просмотр насквозь",u1p,"volume_preview_xray")
                    field("Непрозрачность",u1p,"volume_preview_opacity",.04,.65,decimals=2)
                    live_status=volume_live.status(context)
                    if live_status:hint(live_status,force=True)
            chips_weighted(
                [("Поверхн.", "SURFACE", ("Поверхность","Быстрая точная покраска без разделения объёма.",""), 1.),
                 ("Объём", "VOLUME", ("Внутренний объём","Замкнутая часть на всю глубину маски.",""), 1.),
                 ("Периметр", "PERIMETER", ("Внешний периметр","Отдельное тело заданной толщины от поверхности модели.",""), 1.1)],
                u1p.volume_paint_mode,lambda code:("enum",(u1p,"volume_paint_mode",code)),h=28.)
            if u1p.volume_paint_mode=="PERIMETER":
                field("Толщина периметра",u1p,"volume_perimeter_mm",.1,20.,decimals=2,suffix=" мм")
                hint("Внутренняя граница приближённая; наружный рельеф сохраняется.",force=True)
            elif u1p.volume_paint_mode=="VOLUME":
                hint("Замкнутые тела с отдельными головами, в том числе внутри модели.",force=True)
            if u1p.volume_paint_mode!="SURFACE":
                if not (act and act.type=="MESH" and act.data.get("u1_solid_joined",False)):
                    section("МАТЕРИАЛ ОСНОВЫ")
                    chips_weighted([("Авто" if k=="AUTO" else "T"+k,k,("Материал основы","Голова оставшегося тела. Авто — существующая или преобладающая по площади.",""),1.) for k in ("AUTO","1","2","3","4")],
                        u1p.volume_base_head,lambda code:("enum",(u1p,"volume_base_head",code)),h=24.)
                else:
                    hint("Прежние головы внутренних объёмов сохраняются.",force=True)
                switch("Раздельные меши",u1p,"volume_separate_meshes")
                if u1p.volume_separate_meshes:
                    hint("Отдельные объекты для каждого тела.",force=True)
                else:
                    hint("Один значок; объёмы пластиков сохраняются в 3MF.",force=True)
            btn("Точная проверка → покраска","u1cs.choose_paint_tool",kind="run",h=32.,
                enabled=volume_paint.can_preview(context) or bool(mk and can_start and act!=mk),op_kwargs={"tool":"VOLUME"},
                tip=("Покраска объёмом","Переместите цветную фигуру на выбранную цель. Применяется выбранный режим: поверхность, объём или наружный периметр.","Enter применяет · Esc отменяет. В объёмных режимах сохраняются внутренние тела."))
            hint("G/R/S · Enter применить · Esc отменить")

        elif active=='SEGMENTS':
            chips_weighted((('Умная','SMART',None,1.),('Целиком','REGION',None,1.),('По форме','DETAIL',None,1.)),u1p.edit_segment_mode,lambda c:('enum',(u1p,'edit_segment_mode',c)),h=27.)
            if u1p.edit_segment_mode=='SMART':
                section('УМНАЯ ЗАЛИВКА')
                chips_weighted((('Авто','AUTO',None,1.),('Угол','ANGLE',None,1.)),u1p.fill_mode,lambda c:('enum',(u1p,'fill_mode',c)),h=25.)
                chips_weighted((('Рельеф','RELIEF',None,1.),('Цвет','COLOR',None,1.)),u1p.fill_mode,lambda c:('enum',(u1p,'fill_mode',c)),h=25.)
                if u1p.fill_mode!='COLOR':
                    field('Угол границы',u1p,'fill_angle',5.,90.,decimals=0,suffix='°')
                if u1p.fill_mode in ('AUTO','RELIEF'):
                    field('Допуск рельефа',u1p,'fill_tolerance',.005,2.,decimals=3,suffix=' мм')
                if u1p.fill_mode=='AUTO':switch('Учитывать исходный цвет',u1p,'fill_auto_color')
                if u1p.fill_mode=='COLOR' or (u1p.fill_mode=='AUTO' and u1p.fill_auto_color):
                    field('Допуск ΔE',u1p,'fill_color_tol',1.,100.,decimals=1)
                chips_weighted((('Локально','LOCAL',None,1.),('Весь объект','WHOLE',None,1.)),u1p.fill_scope,lambda c:('enum',(u1p,'fill_scope',c)),h=25.)
                if u1p.fill_scope=='LOCAL':field('Радиус поиска',u1p,'fill_radius',.1,100.,decimals=1,suffix=' мм')
                switch('Предпросмотр при наведении',u1p,'fill_hover')
                switch('Насквозь (X-Ray)',u1p,'fill_xray')
                btn(f'Умная заливка → T{act_t}','u1cs.choose_paint_tool',kind='run',h=32.,enabled=can_start,op_kwargs={'tool':'SMART_FILL'})
                btn('Заполнить все углубления','u1cs.choose_paint_tool',kind='run',h=30.,enabled=can_start,op_kwargs={'tool':'FLOOR_FILL'},tip=('Заполнить все углубления','Обведите надпись, затем кликните по дну. Выбираются поверхности на уровне образца внутри контура.','Ctrl+колесо меняет допуск рельефа · Enter применяет.'))
                hint('ЛКМ выбрать · Shift добавить · Ctrl вычесть · Колесо порог · Enter',force=True)
            elif u1p.edit_segment_mode=='DETAIL':
                if not volume_paint.marked(act):part_controls()
            else:
                btn(f'Покрасить кликом → T{act_t}','u1cs.choose_paint_tool',kind='run',h=32.,tip='edit_paint_seg',enabled=can_start,op_kwargs={'tool':'REGION'})
                hint('1–4 цвет · Alt+ЛКМ пипетка · Enter применить')
            btn_row((('Объединить','u1cs.choose_paint_tool','edit_merge',can_start,{'tool':'MERGE'}),('Ножницы','u1cs.choose_paint_tool','edit_split',can_start,{'tool':'KNIFE'})),h=28.)
            if u1p.edit_segment_mode!='SMART':switch('Насквозь (X-Ray)',u1p,'edit_brush_xray',tip='edit_brush_xray')
            switch('Сливать соседние',u1p,'edit_auto_join')
        elif active=='AREA':
            field('Шаг границы',u1p,'edit_area_step_mm',.01,5.,decimals=2,suffix=' мм')
            switch('Сглаживать край',u1p,'edit_area_smooth')
            if u1p.edit_area_smooth:field('Проходы',u1p,'edit_area_smooth_passes',1,8,decimals=0)
            switch('Ровный край',u1p,'edit_exact_edge',tip='cut_lasso')
            switch('Насквозь (X-Ray)',u1p,'edit_brush_xray',tip='edit_brush_xray')
            btn('Изменить площадь','u1cs.choose_paint_tool',kind='run',h=32.,enabled=can_start,op_kwargs={'tool':'AREA'},
                tip=('Изменение площади','ЛКМ по сегменту, колесо расширяет или сужает границу в мм.','Ctrl — точнее · Shift — крупнее · S — сглаживание · Enter применить'))
            hint('Колесо ± площадь · S сгладить · Enter применить',force=True)
        elif active=='CLEANUP':
            from . import color_cleanup
            chips_weighted([(name,code,(name,desc,''),1.) for code,name,desc in color_cleanup.MODES],u1p.cleanup_mode,lambda code:('enum',(u1p,'cleanup_mode',code)),h=26.)
            field('Площадь до',u1p,'cleanup_area_mm2',.001,5.,decimals=3,suffix=' мм²',tip=('Размер островка','Площадь реальной поверхности, а не число треугольников.','Для сопла 0.2 мм начните с 0.05–0.10 мм²; колесо меняет порог в просмотре.'))
            switch('Беречь закреплённые',u1p,'cleanup_protect_pins',tip=('Защита ручных правок','После покраски объёмом все грани могут быть закреплены.','Отключите защиту при необходимости только для очистки; остальные закрепления сохраняются.'))
            switch('Беречь тонкие детали',u1p,'cleanup_protect_thin',tip=('Защита контура','Эвристика вытянутости сохраняет тонкие линии.','Не распознаёт буквы; проверьте предпросмотр.'))
            switch('Предпросмотр насквозь',u1p,'cleanup_xray')
            btn('Выбрать сегмент → очистка' if u1p.cleanup_mode=='SELECTED' else 'Найти островки', 'u1cs.cleanup_colors',kind='run',h=32.,enabled=color_cleanup.ready(context))
            hint(('ЛКМ по сегменту · ' if u1p.cleanup_mode=='SELECTED' else '')+'Колесо порог · Enter принять · Esc отменить',force=True)
            if u1p.cleanup_protect_pins and act and act.get('u1cs_solid_group'):hint('Объём: если всё закреплено, отключите защиту.',force=True)
        # Common view/edit controls are in one collapsible block, not repeated pages.
        y[0]=min(y[0],rail_top-(36.+40.*(len(tab_defs)-1))+_STATE['scroll'])
        if quiet_fold('edit_color_actions','Управление цветами'):
            btn(f'Изолировать T{act_t}','u1cs.isolate_head',kind='btn',h=27.,enabled=can_edit)
            dropdown('Заменить исходную голову',u1p,'edit_replace_from')
            btn(f'T{u1p.edit_replace_from} → T{act_t} · заменить везде','u1cs.replace_head',kind='btn',h=27.,enabled=can_edit)
            for i in range(1,5):switch(f'Защитить T{i}',u1p,f'edit_protect_t{i}')
            hint('Защита запрещает операции, меняющие цвет этих граней.',force=True)
            btn(f'Залить выделенные → T{act_t}','u1cs.paint_selected',kind='btn',h=27.,enabled=can_start and len(context.selected_objects)>1)
            btn('Проверить мелкие области','u1cs.check_color_detail',kind='ghost',h=27.,enabled=can_edit)
        if workflow.source_of(act) and not u1p.compare_work:
            btn('Сравнить с исходником','u1cs.compare_original',kind='ghost',h=27.,enabled=quick_paint.idle(context))
        if quiet_fold('edit_model_options','Модель и отображение'):
            btn('Открыть цветной 3MF','u1cs.import_slicer_project',kind='ghost',h=26.,tip='import_slicer',op_kwargs={'load_geometry':True})
            chips_weighted((('Цвета U1','TOOLHEADS','edit_view_tools',1.),('Сегменты (Радуга)','SEGMENTS','edit_view_segs',1.)),u1p.edit_view_mode,lambda c:('enum',(u1p,'edit_view_mode',c)),h=25.)
            switch('Показать границы',u1p,'edit_show_seams',tip='edit_show_seams')
            if has_seg and act.get('u1cs_orig_name') and mesh_engine.has_base_texture(act,linked=True):
                btn('Восстановить цвета из ОРИГ','u1cs.restore_uv',kind='ghost',h=27.,tip='uv_recover',enabled=can_edit)
            if has_seg and 'u1_fixed_tool' in act.data.attributes:btn('Снять все закрепления','u1cs.uv_unpin',kind='ghost',h=25.,enabled=can_edit)
            if has_seg and act.get('u1cs_orig_name'):btn('Перекрасить с текстуры ОРИГ','u1cs.edit_auto_color_segments',kind='ghost',h=26.,tip='edit_auto_color',enabled=can_edit)

    # =========================================================
    # ВКЛАДКА 4: ЭКСПОРТ .3MF
    # =========================================================
    elif tab == "EXPORT":
        meshes = export_3mf_u1.collect_target_meshes(context)

        section("1. СВОДКА МОДЕЛИ И КАТУШЕК")
        if meshes:
            # Считаем габариты в мм
            sc_mm = 1000.0 * context.scene.unit_settings.scale_length
            pts_w = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
            dx = (max(v.x for v in pts_w) - min(v.x for v in pts_w)) * sc_mm
            dy = (max(v.y for v in pts_w) - min(v.y for v in pts_w)) * sc_mm
            dz = (max(v.z for v in pts_w) - min(v.z for v in pts_w)) * sc_mm
            fits = (dx <= u1p.bed_x_mm + 0.1 and dy <= u1p.bed_y_mm + 0.1 and dz <= u1p.bed_z_mm + 0.1)
            badge(
                f"{meshes[0].name} ({len(meshes)} шт.)\n"
                f"Габарит: {dx:.1f}×{dy:.1f}×{dz:.1f} мм (стол {u1p.bed_x_mm:.0f}×{u1p.bed_y_mm:.0f}×{u1p.bed_z_mm:.0f})",
                level="OK" if fits else "WARN",
            )
            # No duplicate colour controls: export shares remain informational.
            if any(o.get("u1cs_solid_group") for o in meshes):
                hint("Физические объёмы сохраняются в 3MF.",force=True)
            else:
                hint("Площадь поверхности · "+" · ".join(f"T{i} {u1p.get_slot(i)['pct']:.0f}%" for i in range(1,5)),force=True)
        else:
            badge("Выделите готовую модель для экспорта в .3MF", level="ERROR")

        missing=any(not o.data.attributes.get("u1_tool_id") for o in meshes)
        if missing:badge("В выделении есть неокрашенные модели. Сначала подготовьте их во вкладке «Покрас».",level="WARN")
        btn("Проверить мелкие области","u1cs.check_color_detail",kind="ghost",h=27.,enabled=quick_paint.is_workable(context.active_object) and quick_paint.idle(context))
        section("2. ФОРМАТ И ПАРАМЕТРЫ .3MF")
        chips_weighted(
            (
                ("Покраска", "SNAPMAKER_PAINT", "export_mode_paint", 1.15),
                ("По частям", "MULTI_PART", "export_mode_parts", 1.10),
                ("Станд.", "UNIVERSAL_3MF", "export_mode_std", 0.85),
            ),
            u1p.export_mode,
            lambda c: ("enum", (u1p, "export_mode", c)),
            h=27.0,
        )
        if any(o.get("u1cs_solid_group") for o in meshes):
            hint("↳ Физические части экспортируются одной сборкой с отдельными головами; сохранена окраска поверхности.",force=True)
        elif u1p.export_mode == "SNAPMAKER_PAINT":
            hint("↳ Единый герметичный меш с paint_color (T1–T4). Проверьте назначение голов в слайсере.")
        elif u1p.export_mode == "MULTI_PART":
            hint("↳ Сборка с отдельными частями по головам (extruder 1–4) — идеально для PLA+TPU/PETG!")

        if u1p.export_mode != "UNIVERSAL_3MF":
            chips_weighted(
                (("Orca 2.5.4", "ORCA254", None, 1.0), ("Snapmaker Orca", "SNAPMAKER", None, 1.0)),
                u1p.export_slicer, lambda c: ("enum", (u1p, "export_slicer", c)), h=27.0)
        hint("Выберите принтер и профили пластика в слайсере.",force=True)
        switch("Положить на стол (Z = 0)", u1p, "export_drop_to_bed", tip="export_drop")
        switch("Центр стола принтера", u1p, "export_center_bed", tip="export_center")
        switch("Спинкой на стол (-90° X)", u1p, "export_lay_back_flat", tip="export_lay_flat")
        switch("Автонумерация (_v2, _v3)", u1p, "export_auto_version", tip="export_ver")
        switch("Карта катушек рядом (.txt)", u1p, "export_save_spool_txt", tip="export_spool_txt")

        section("3. ПАПКА И СОХРАНЕНИЕ")
        cur_dir = export_3mf_u1.resolve_export_dir(u1p)
        dir_short = os.path.basename(os.path.normpath(cur_dir)) or cur_dir
        hint(f"Папка: {dir_short}", force=True)
        btn_row((
            ("Выбрать папку", "u1cs.choose_export_dir", "choose_dir"),
            ("Открыть папку", "u1cs.open_export_folder", "open_dir"),
        ), h=26.0)

        if meshes:
            bn = export_3mf_u1.build_export_basename(meshes, u1p)
            next_p = export_3mf_u1.resolve_export_path(cur_dir, bn, "3mf", auto_version=bool(u1p.export_auto_version))
            hint(f"↳ {os.path.basename(next_p)}", force=True)

        btn("Экспорт .3MF для печати", "u1cs.export_3mf", kind="run", h=36.0, tip="export_3mf", enabled=bool(meshes) and not missing)
        btn("Сохранить .3MF как…", "u1cs.export_3mf_as", kind="ghost", h=27.0, tip="export_3mf_as", enabled=bool(meshes) and not missing)

        if u1p.export_last_file:
            badge(f"Сохранено: {u1p.export_last_file}", level="OK")

    # --- ДИЗАЙН UI ---
    if p is not None and quiet_fold("uidesign", "Дизайн UI и классический вид", tip="ui_design_fold"):
        hue, sat = float(p.accent_hue), float(p.accent_sat)
        steps = 28
        put("ramp", 12.0, gap=6.0, value=hue, lo=0.0, hi=1.0, decimals=3, save=True,
            ramp=[_accent_rgb(i / (steps - 1.0), max(sat, 0.25)) + (1.0,) for i in range(steps)], act=("slide", (p, "accent_hue")))
        put("ramp", 12.0, gap=6.0, value=sat, lo=0.0, hi=1.0, decimals=3, save=True,
            ramp=[_accent_rgb(hue, i / (steps - 1.0)) + (1.0,) for i in range(steps)], act=("slide", (p, "accent_sat")))
        dropdown("Язык интерфейса", p, "interface_language")
        field("Скругление углов", p, "corner", 0.0, 16.0, decimals=1, save=True)
        switch("Пояснения в карточке", p, "show_inline_hints", tip="header_hints", save=True)
        switch("Классическая панель", p, "classic_panel", tip="classic_switch", save=True)
        y[0] -= 4.0

    # --- ПОДВАЛ ---
    rule()
    note = _STATE.get("note")
    if note is not None and (time.time() - note[1] < 8.0):
        badge(note[0], level=note[2])

    act = context.active_object
    n_faces = len(act.data.polygons) if (act and act.type == 'MESH' and act.data) else 0
    w.append({
        "kind": "label", "rect": (left, y[0] - 12.0, inner, 12.0),
        "text": (f"DCPS 2.3.11 · {u1p.nozzle_diameter} мм · {n_faces:,} п." if tab=="EDIT" and not u1p.head_presets_open else f"Александр Синягин · DCPS 2.3.11 · сопло {u1p.nozzle_diameter} · {n_faces:,} п."),
        "size": 9.8, "color": _COLORS["text_dim"],
    })
    y[0] -= 14.0

    bottom = y[0] - _PAD
    full = (top + _PAD - bottom) + _STATE["scroll"]
    room = top + _PAD - 8.0
    _STATE["over"] = max(0.0, full - room)
    if _STATE["scroll"] > _STATE["over"] + 0.01:
        _STATE["scroll"] = _STATE["over"]
        return _build_layout(context, region)
    shown = min(full, room)
    card = (x, top + _PAD - shown, _CARD_W, shown)
    w = w[:header_count]+[it for it in w[header_count:] if not it.get("pinned") and it["rect"][1]+it["rect"][3] <= header_bottom+0.01]+[it for it in w[header_count:] if it.get("pinned") and it["rect"][1]+it["rect"][3] <= header_bottom+0.01]
    return w, card


# =====================================================================
# ОТРИСОВКА КАРТОЧКИ, ВЫПАДАЮЩИХ СПИСКОВ И 3-ЧАСТНЫХ ПОДСКАЗОК
# =====================================================================

def _hit_test(widgets, mx, my):
    skip = {"label", "label_right", "hint", "brand", "logo_u1", "title", "section", "rule", "tool_card_bg"}
    for i in range(len(widgets) - 1, -1, -1):
        it = widgets[i]
        if it["kind"] in skip and "act" not in it:
            continue
        x, y, w_r, h_r = it["rect"]
        if x <= mx <= x + w_r and y <= my <= y + h_r:
            return i
    return None


def _draw_tooltip_card(shader, card, scale):
    tip = _STATE["tip"]
    if tip is None:
        return
    index, data, since = tip
    if data is None or (time.time() - since < _TIP_DELAY):
        return
    widgets = _STATE["widgets"]
    if index >= len(widgets):
        return

    title = data[0]
    body = data[1] if len(data) > 1 else ""
    result = data[2] if len(data) > 2 else ""

    wx, wy, ww, wh = widgets[index]["rect"]
    gpu.state.blend_set("ALPHA")
    shader.bind()

    body_lines = _wrap_text(body, _TIP_W - 22.0, 10.2, scale) if body else []
    res_lines = _wrap_text(result, _TIP_W - 30.0, 9.8, scale) if result else []

    body_h = len(body_lines) * 14.0
    res_box_h = (len(res_lines) * 13.5 + 12.0) if res_lines else 0.0
    h = 14.0 + 18.0 + body_h + (8.0 + res_box_h if res_box_h > 0 else 0.0) + 10.0

    x = max(8.0, card[0] - _TIP_W - 10.0)
    y = min(max(wy + wh - h, 14.0), card[1] + card[3] - h)

    _fill(shader, (x - 1.0) * scale, (y - 1.0) * scale, (_TIP_W + 2.0) * scale, (h + 2.0) * scale, 12.0 * scale, _COLORS["accent"])
    _fill(shader, x * scale, y * scale, _TIP_W * scale, h * scale, 11.0 * scale, (0.085, 0.088, 0.100, 0.985))

    ty = y + h - 22.0
    _draw_text(title, (x + 11.0) * scale, ty * scale, 11.2, _readable(_COLORS["accent"], _COLORS["card"]), scale, bold=True, max_w=_TIP_W - 20.0)
    ty -= 17.0
    for ln in body_lines:
        _draw_text(ln, (x + 11.0) * scale, ty * scale, 10.2, _COLORS["text"], scale)
        ty -= 14.0

    if res_lines:
        ry = y + 10.0
        # BLF can change blend state. An opaque, precomposited fill remains legible.
        result_bg = tuple(.075 + .17*x for x in _COLORS["accent"][:3])+(1.,)
        shader.bind()
        _fill(shader, (x + 10.0) * scale, ry * scale, (_TIP_W - 20.0) * scale, res_box_h * scale, 6.0 * scale, result_bg)
        _fill(shader, (x + 10.0) * scale, (ry + 3.0) * scale, 3.0 * scale, (res_box_h - 6.0) * scale, 1.5 * scale, _COLORS["accent"])
        rty = ry + res_box_h - 15.5
        for ln in res_lines:
            _draw_text(ln, (x + 18.0) * scale, rty * scale, 9.8, _ink(result_bg), scale)
            rty -= 13.5


def _draw_dropdown_popup(shader, region, scale):
    dd = _STATE.get("dropdown")
    if not dd:
        return
    rx, ry, rw, rh = dd["rect"]
    items = dd["items"]
    if not items:
        return

    item_h = 22.0
    vis_cnt = min(len(items), 9)
    max_sc = max(0, len(items) - vis_cnt)
    sc = max(0, min(max_sc, int(dd.get("scroll", 0))))
    dd["scroll"] = sc
    dd["max_scroll"] = max_sc

    total_h = vis_cnt * item_h + 6.0
    pop_w = max(rw, 172.0)
    pop_x = min(rx, (region.width / scale) - _TAB_STRIP - pop_w - 4.0)
    if ry - total_h - 4.0 < 10.0 and (ry + rh + total_h + 4.0 < (region.height / scale) - 28.0):
        pop_y = ry + rh + 2.0
    else:
        pop_y = max(10.0, ry - total_h - 2.0)

    dd["popup_rect"] = (pop_x, pop_y, pop_w, total_h)
    _fill(shader, (pop_x - 1.0) * scale, (pop_y - 1.0) * scale, (pop_w + 2.0) * scale, (total_h + 2.0) * scale, 8.0 * scale, _COLORS["accent"])
    _fill(shader, pop_x * scale, pop_y * scale, pop_w * scale, total_h * scale, 7.0 * scale, (0.11, 0.115, 0.132, 0.995))

    cur_val = getattr(dd["owner"], dd["prop"], None)
    dd["item_rects"] = []
    for idx, (ident, nm, desc) in enumerate(items[sc:sc + vis_cnt]):
        iy = pop_y + total_h - 3.0 - (idx + 1) * item_h
        irect = (pop_x + 3.0, iy, pop_w - 6.0, item_h - 1.0)
        dd["item_rects"].append((ident, nm, desc, irect))
        is_cur = (ident == cur_val)
        is_h = (dd.get("hover_ident") == ident)
        if is_cur or is_h:
            _fill(shader, irect[0] * scale, irect[1] * scale, irect[2] * scale, irect[3] * scale, 4.5 * scale, _COLORS["accent"] if is_cur else _COLORS["control_hover"])
        _draw_text(nm, (irect[0] + 7.0) * scale, (iy + 5.5) * scale, 10.2, _COLORS["on_accent"] if is_cur else _COLORS["text"], scale, bold=is_cur, max_w=irect[2] - 18.0)


def _draw_callback():
    context = bpy.context
    region = context.region
    if region is None or not is_visible(context):
        return

    p = prefs.get_addon_prefs(context)
    if p is not None:
        t_key = (p.accent_hue, p.accent_sat, p.corner)
        if _STATE.get("tint") != t_key:
            _STATE["tint"] = t_key
            retint_from_prefs(context)

    widgets, card = _build_layout(context, region)
    if not widgets:
        return
    if _STATE["typing"] is not None and not any(_typing_here(it) for it in widgets):
        _STATE["typing"] = None

    r_key = region.as_pointer()
    _STATE["regions"][r_key] = (widgets, card)
    if _STATE.get("hot") in (None, r_key) or _STATE.get("hot") not in _STATE["regions"]:
        _STATE["hot"] = r_key
        _STATE["widgets"] = widgets
        _STATE["card"] = card

    now = time.time()
    if _STATE["asked"]:
        _STATE["cost"] = _STATE["cost"] * 0.7 + (now - _STATE["asked"]) * 0.3
        _STATE["asked"] = 0.0

    scale = context.preferences.system.ui_scale or 1.0
    hover = _STATE["hover"] if (_STATE.get("hot") == r_key and not mesh_engine.is_modal_tool_active()) else None
    C = _COLORS
    r_ctl, r_box, r_card = C["r_ctl"], C["r_box"], C["r_card"]

    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    gpu.state.blend_set("ALPHA")
    shader.bind()

    def box(rect, r, col):
        rx, ry, rw, rh = rect
        _fill(shader, rx * scale, ry * scale, rw * scale, rh * scale, r * scale, col)

    def ring(rect, r, col, t=1.0, inside=None):
        rx, ry, rw, rh = rect
        _fill(shader, rx * scale, ry * scale, rw * scale, rh * scale, r * scale, col)
        _fill(shader, (rx + t) * scale, (ry + t) * scale, (rw - t * 2.0) * scale, (rh - t * 2.0) * scale,
              max(0.0, r - t) * scale, C["card"] if inside is None else inside)

    cx, cy, cw, ch = card
    _fill(shader, (cx - 1.0) * scale, (cy - 1.0) * scale, (cw + 2.0) * scale, (ch + 2.0) * scale, (r_card + 1.0) * scale, C["edge"])
    _fill(shader, cx * scale, cy * scale, cw * scale, ch * scale, r_card * scale, C["card"])

    clipped = _STATE["over"] > 0.0
    if clipped:
        gpu.state.scissor_test_set(True)
        gpu.state.scissor_set(int(cx * scale) - 2, int(cy * scale) - 2, int(cw * scale) + 4, int(ch * scale) + 4)

    for i, it in enumerate(widgets):
        k = it["kind"]
        x, y, w_r, h_r = it["rect"]
        lit = (i == hover or (k == "field" and hover == i+1 and i+1<len(widgets)
                              and widgets[i+1]["kind"] in {"bar","ramp"}))
        en = it.get("enabled", True)

        if k == "logo_u1":
            box(it["rect"], C["r_logo"], (0.06, 0.06, 0.07, 1.0))
            cols = it["cols"]
            q = (w_r - 6.0) * 0.5
            for (qx, qy), qc in zip(
                ((x + 2.5, y + h_r - 2.5 - q), (x + 3.5 + q, y + h_r - 2.5 - q), (x + 2.5, y + 2.5), (x + 3.5 + q, y + 2.5)), cols
            ):
                _fill(shader, qx * scale, qy * scale, q * scale, q * scale, 2.5 * scale, qc)
        elif k == "progress_bar":
            ring(it["rect"], r_ctl, C["accent"], 1.0, inside=C["card_sub"])
            frac = max(0.03, min(1.0, float(it.get("frac", 0.0))))
            _fill(shader, (x + 2.0) * scale, (y + 2.0) * scale, (w_r - 4.0) * frac * scale, (h_r - 4.0) * scale, max(2.0, r_ctl - 2.0) * scale, C["accent"])
        elif k == "icon_toggle":
            if it["on"]:
                ring(it["rect"], r_box, C["accent"], 1.0, inside=C["picked"])
            else:
                box(it["rect"], r_box, C["control_hover"] if lit else C["control"])
        elif k == "gear":
            if lit:
                box(it["rect"], r_box, C["control_hover"])
            gcx, gcy = (x + w_r * 0.5) * scale, (y + h_r * 0.5) * scale
            _fill(shader, gcx - 5.2 * scale, gcy - 5.2 * scale, 10.4 * scale, 10.4 * scale, 5.2 * scale, C["accent"] if lit else C["text_dim"])
            _fill(shader, gcx - 2.3 * scale, gcy - 2.3 * scale, 4.6 * scale, 4.6 * scale, 2.3 * scale, C["card"])
        elif k == "tool_card_bg":
            box(it["rect"], r_box + 1.0, C["card_sub"] if en else (0.115, 0.118, 0.130, 0.72))
            _fill(shader, x * scale, y * scale, w_r * scale, 1.0 * scale, 0.0, C["rule"])
        elif k == "swatch_tile":
            is_on = bool(it.get("on", False))
            bg_t = C["picked"] if is_on else ((0.15, 0.155, 0.175, 0.96) if en else (0.11, 0.115, 0.125, 0.65))
            if is_on:
                ring(it["rect"], r_box, C["accent"], 1.8, inside=bg_t)
            elif lit:
                ring(it["rect"], r_box, C["accent"], 1.2, inside=bg_t)
            else:
                box(it["rect"], r_box, bg_t)
            sc_col = it["color"] if en else (it["color"][0] * 0.4, it["color"][1] * 0.4, it["color"][2] * 0.4, 0.55)
            _fill(shader, (x + 3.0) * scale, (y + h_r - 16.0) * scale, (w_r - 6.0) * scale, 13.0 * scale, 3.5 * scale, sc_col)
        elif k == "color_btn":
            ring(it["rect"], 4.5, C["accent"] if lit else C["edge"], 1.2, inside=it["color"])
        elif k == "mini_toggle":
            if it["on"]:
                ring(it["rect"], 4.5, C["accent"], 1.0, inside=C["picked"])
            else:
                box(it["rect"], 4.5, C["control_hover"] if lit else C["control"])
        elif k == "edit_tab":
            bg=C['picked'] if it['on'] else (C['control_hover'] if lit else C['card_sub'])
            box(it['rect'],4.,bg)
            if it['on']:
                _fill(shader,x*scale,y*scale,3.*scale,h_r*scale,1.4*scale,C['accent'])
                _fill(shader,(x+w_r-1.)*scale,y*scale,1.*scale,h_r*scale,0.,C['accent'])
        elif k == "chip":
            if it["on"]:
                ring(it["rect"], r_ctl, C["accent"], 1.0, inside=C["picked"])
            else:
                box(it["rect"], r_ctl, C["control_hover"] if lit else C["control"])
        elif k in ("dropdown", "dropdown_mini"):
            r_d = r_box if k == "dropdown" else 4.5
            if lit:
                ring(it["rect"], r_d, C["accent"], 1.0, inside=C["control_hover"])
            else:
                box(it["rect"], r_d, C["control"])
        elif k == "switch":
            _fill(shader, x * scale, y * scale, w_r * scale, 1.0 * scale, 0.0, C["rule"])
            kx, ky = (x + w_r - 29.0) * scale, (y + (h_r - 16.0) * 0.5) * scale
            _fill(shader, kx, ky, 29.0 * scale, 16.0 * scale, 8.0 * scale, C["accent"] if it["on"] else C["track"])
            _fill(shader, kx + (14.5 if it["on"] else 2.0) * scale, ky + 2.0 * scale, 12.0 * scale, 12.0 * scale, 6.0 * scale, C["on_accent"] if it["on"] else C["knob"])
        elif k == "field":
            if _typing_here(it):
                ring((x + w_r - 84.0, y, 84.0, h_r), r_box, C["accent"], 1.5, inside=C["card"])
            elif lit:
                ring((x + w_r - 84.0, y, 84.0, h_r), r_box, C["accent"], 1.0, inside=C["control_hover"])
            else:
                box((x + w_r - 84.0, y, 84.0, h_r), r_box, C["control"])
        elif k == "bar":
            ty = y + (h_r - 4.5) * 0.5
            _fill(shader, x * scale, ty * scale, w_r * scale, 4.5 * scale, 2.25 * scale, C["track"])
            frac = max(0.0, min(1.0, (it["value"] - it["lo"]) / (float(it["hi"] - it["lo"]) or 1.0)))
            _fill(shader, x * scale, ty * scale, w_r * frac * scale, 4.5 * scale, 2.25 * scale, C["accent"])
            _fill(shader, (x + w_r * frac - 6.0) * scale, (ty - 3.75) * scale, 12.0 * scale, 12.0 * scale, 6.0 * scale, C["accent_hover"] if lit else C["accent"])
        elif k == "ramp":
            ramp = it["ramp"]
            ty = y + (h_r - 8.5) * 0.5
            step = w_r / float(len(ramp))
            for ri, rc in enumerate(ramp):
                _fill(shader, (x + ri * step) * scale, ty * scale, (step + 0.8) * scale, 8.5 * scale, 0.0, rc)
            frac = max(0.0, min(1.0, (it["value"] - it["lo"]) / (float(it["hi"] - it["lo"]) or 1.0)))
            kx = x + w_r * frac
            _fill(shader, (kx - 5.0) * scale, (ty - 2.5) * scale, 10.0 * scale, 13.5 * scale, 5.0 * scale, C["knob"])
            _fill(shader, (kx - 3.0) * scale, (ty - 0.8) * scale, 6.0 * scale, 10.0 * scale, 3.0 * scale, C["accent"])
        elif k == "badge":
            lvl = it.get("level", "INFO")
            bg_b = C["ok_bg"] if lvl == "OK" else (C["err_bg"] if lvl == "ERROR" else (C["warn_bg"] if lvl == "WARN" else C["card_sub"]))
            fg_bar = C["ok_fg"] if lvl == "OK" else (C["err_fg"] if lvl == "ERROR" else (C["warn_fg"] if lvl == "WARN" else C["accent"]))
            box(it["rect"], r_box, bg_b)
            _fill(shader, (x + 2.0) * scale, (y + 3.0) * scale, 3.0 * scale, (h_r - 6.0) * scale, 1.5 * scale, fg_bar)
        elif k == "rule":
            _fill(shader, x * scale, y * scale, w_r * scale, 1.0 * scale, 0.0, C["rule"])
        elif k == "run":
            box(it["rect"], r_ctl, (C["accent_hover"] if lit else C["accent"]) if en else C["control"])
        elif k == "ghost":
            ring(it["rect"], r_ctl, C["accent"] if en else C["rule"], 1.0, inside=(C["control_hover"] if (lit and en) else C["card"]))
        elif k == "semantic_row":
            bg=C['picked'] if it['on'] else (C['control_hover'] if lit else C['control'])
            if it['on']:ring(it['rect'],r_ctl,C['accent'],1.2,inside=bg)
            else:box(it['rect'],r_ctl,bg)
            pos=x+5.+min(it['depth'],3)*8.
            _fill(shader,pos*scale,(y+5.)*scale,11.*scale,(h_r-10.)*scale,2.5*scale,it['color'])
        elif k == "btn":
            box(it["rect"], r_ctl, (C["control_hover"] if (lit and en) else C["control"]))

    for i, it in enumerate(widgets):
        k = it["kind"]
        x, y, w_r, h_r = it["rect"]
        lit = (i == hover or (k == "field" and hover == i+1 and i+1<len(widgets)
                              and widgets[i+1]["kind"] in {"bar","ramp"}))
        en = it.get("enabled", True)

        if k == "brand":
            from . import brand
            brand.draw(shader,it["rect"],scale,C["text"])
        elif k == "title":
            _draw_text(it["text"], x * scale, y * scale, 13.8, C["text"], scale, bold=True)
        elif k == "progress_bar":
            # A progress label can straddle two different fills.
            shader.bind()
            box((x+4.,y+4.,w_r-8.,h_r-8.),r_box,C["control_hover"])
            fg_p = _ink(C["control_hover"])
            _draw_text(it["text"], 0, (y + (h_r - 11.0) * 0.5) * scale, 11.0, fg_p, scale, mid=(x + w_r * 0.5) * scale, bold=True, max_w=w_r - 12.0)
        elif k == "icon_toggle":
            _draw_text(it["text"], 0, (y + 6.5) * scale, 11.5, _ink(C["picked"]) if it["on"] else (_ink(C["control_hover"]) if lit else C["text_dim"]), scale, mid=(x + w_r * 0.5) * scale, bold=True)
        elif k == "label":
            _draw_text(it["text"], x * scale, y * scale, it["size"], it["color"], scale, max_w=w_r)
        elif k == "label_right":
            _draw_text(it["text"], 0, y * scale, 9.6, it["color"], scale, right=(x + w_r) * scale, max_w=w_r)
        elif k == "hint":
            _draw_text(it["text"], x * scale, y * scale, 9.4, C["hint"], scale, max_w=w_r)
        elif k == "section":
            _draw_text(it["text"], x * scale, (y + 2.0) * scale, 9.2, C["text_dim"], scale, bold=True)
        elif k == "swatch_tile":
            _draw_text(it["tag"], 0, (y + (16. if it.get("filament") else 4.5)) * scale, 9.2, (_ink(C["control_hover"]) if lit else C["text"]) if en else C["text_dim"], scale, mid=(x + w_r * 0.5) * scale, bold=True)
            if it.get("filament"):
                _draw_text(it["filament"], 0, (y + 4.) * scale, 8.5, C["text"] if en else C["text_dim"], scale, mid=(x+w_r*.5)*scale,max_w=w_r-4.)
        elif k == "mini_toggle":
            _draw_text(it["text"], 0, (y + 4.5) * scale, 9.6, _ink(C["picked"]) if it["on"] else (_ink(C["control_hover"]) if lit else C["text_dim"]), scale, mid=(x + w_r * 0.5) * scale, bold=it["on"])
        elif k == "edit_tab":
            bg=C['picked'] if it['on'] else (C['control_hover'] if lit else C['card_sub'])
            _draw_text(it['text'],(x+10.)*scale,(y+(h_r-11.)*.5)*scale,11.2,_ink(bg) if lit or it['on'] else C['text'],scale,bold=it['on'],max_w=w_r-14.)
        elif k == "chip":
            _draw_text(it["text"], 0, (y + (h_r - 10.0) * 0.5) * scale, 10.4, C["text"] if it["on"] or lit else C["text_dim"], scale, mid=(x + w_r * 0.5) * scale, bold=it["on"], max_w=w_r - 4.0)
        elif k == "dropdown":
            _draw_text(it["label"], (x + 8.0) * scale, (y + 7.5) * scale, 10.4, C["text"] if lit else C["text_dim"], scale, max_w=w_r * 0.42)
            _draw_text(it["text"], 0, (y + 7.5) * scale, 10.4, C["text"], scale, right=(x + w_r - 18.0) * scale, max_w=w_r * 0.54)
            _draw_text("▾", (x + w_r - 14.0) * scale, (y + 7.5) * scale, 10.0, C["text"] if lit else C["text_dim"], scale)
        elif k == "dropdown_mini":
            _draw_text(it["text"], (x + 6.0) * scale, (y + 4.5) * scale, 9.5, C["text"], scale, max_w=w_r - 18.0)
            _draw_text("▾", (x + w_r - 12.0) * scale, (y + 4.5) * scale, 9.0, C["text"] if lit else C["text_dim"], scale)
        elif k == "switch":
            _draw_text(it["text"], x * scale, (y + (h_r - 10.0) * 0.5) * scale, 10.5, C["text"] if it["on"] or lit else C["text_dim"], scale, max_w=w_r - 36.0)
        elif k == "field":
            _draw_text(it["text"], x * scale, (y + 6.5) * scale, 10.6, C["text"], scale, max_w=w_r - 90.0)
            if _typing_here(it):
                caret = "|" if int(time.time() * 2) % 2 else " "
                _draw_text(_STATE["typing"]["text"] + caret, 0, (y + 6.5) * scale, 10.6, _ink(C["card"]), scale, right=(x + w_r - 8.0) * scale)
            else:
                _draw_text(it["shown"], 0, (y + 6.5) * scale, 10.6, _ink(C["control_hover"]) if lit else C["text"], scale, right=(x + w_r - 8.0) * scale)
        elif k == "badge":
            lvl = it.get("level", "INFO")
            fg_b = C["ok_fg"] if lvl == "OK" else (C["err_fg"] if lvl == "ERROR" else (C["warn_fg"] if lvl == "WARN" else C["text"]))
            ly = y + h_r - 15.0
            for ln in it["lines"]:
                _draw_text(ln, (x + 10.0) * scale, ly * scale, 9.8, fg_b, scale)
                ly -= 13.4
        elif k == "quietfold":
            tint = C["text"] if (it["on"] or lit) else C["text_dim"]
            _draw_text("▾" if it["on"] else "▸", x * scale, (y + 5.5) * scale, 10.5, tint, scale)
            _draw_text(it["text"], (x + 14.0) * scale, (y + 5.5) * scale, 10.5, tint, scale)
        elif k == "run":
            ink=_ink(C["accent_hover"] if lit else C["accent"]) if en else C["text_dim"]
            if it.get("wrap"):
                lines=_wrap_text(it["text"],w_r-12.,10.5,scale)[:2]
                for li,line in enumerate(lines):
                    _draw_text(line,0,(y+(h_r-10.)*.5+(len(lines)-1-2*li)*6.)*scale,10.5,ink,scale,mid=(x+w_r*.5)*scale,bold=True,max_w=w_r-8.)
            else:
                _draw_text(it["text"], 0, (y + (h_r - 11.0) * 0.5) * scale, 11.3, ink, scale, mid=(x + w_r * 0.5) * scale, bold=True, max_w=w_r - 8.0)
        elif k == "ghost":
            _draw_text(it["text"], 0, (y + (h_r - 10.0) * 0.5) * scale, 10.5, (_ink(C["control_hover"]) if lit else _readable(C["accent"],C["card"])) if en else C["text_dim"], scale, mid=(x + w_r * 0.5) * scale, max_w=w_r - 8.0)
        elif k == "semantic_row":
            off=20.+min(it['depth'],3)*8.
            fg=C['text'] if en else C['text_dim']
            head=it['head'];head='Mix' if '/' in head else head
            _draw_text(it['text'],(x+off)*scale,(y+7.)*scale,10.2,fg,scale,max_w=max(20.,w_r-off-35.))
            _draw_text(head,0,(y+7.)*scale,9.5,C['text_dim'],scale,right=(x+w_r-5.)*scale,max_w=32.)
        elif k == "btn":
            _draw_text(it["text"], 0, (y + (h_r - 10.0) * 0.5) * scale, 10.4, C["text"] if en else C["text_dim"], scale, mid=(x + w_r * 0.5) * scale, max_w=w_r - 6.0)

    if clipped:
        gpu.state.scissor_test_set(False)
        ac = C["accent"]
        _fill(shader, (cx + cw * 0.5 - 16.0) * scale, (cy + 3.0) * scale, 32.0 * scale, 3.0 * scale, 1.5 * scale, (ac[0], ac[1], ac[2], 0.65))

    if _STATE.get("dropdown") is not None:
        _draw_dropdown_popup(shader, region, scale)
    elif not mesh_engine.is_modal_tool_active():
        _draw_tooltip_card(shader, card, scale)

    gpu.state.blend_set("NONE")


# =====================================================================
# ВЫПОЛНЕНИЕ ДЕЙСТВИЙ И МОДАЛЬНЫЙ ОБРАБОТЧИК (С ПАУЗОЙ НА ВРЕМЯ 3D-ИНСТРУМЕНТОВ!)
# =====================================================================

def _commit_dropdown_choice(context, dd, picked):
    if dd["prop"] == "head_preset_choice":
        # A stale popup must never apply a preset to another scene.
        if dd["owner"] != context.scene.u1cs_props:
            raise RuntimeError("Scene changed; reopen head presets")
        return bpy.ops.u1cs.preset_select('EXEC_DEFAULT', key=picked)
    setattr(dd["owner"], dd["prop"], picked)
    if dd["prop"].endswith("_type"):
        i_slot = int(dd["prop"][1])
        finfo = presets.FILAMENT_DB.get(picked, presets.FILAMENT_DB["PLA"])
        dd["owner"].set_slot(i_slot, nozzle_c=finfo["nozzle_c"], bed_c=finfo["bed_c"], profile=finfo["orca_profile"])
    return None

def _fire_widget(context, it, mx):
    act = it.get("act")
    if not act:
        return None
    kind, arg = act
    if kind == "enum":
        owner, prop, val = arg
        setattr(owner, prop, val)
        if prop in {"active_tab","edit_tool_tab"}:
            if prop == "active_tab":
                owner.about_open = False
            _STATE["scroll"] = 0.0
    elif kind == "prop":
        owner, prop = arg
        setattr(owner, prop, not getattr(owner, prop))
        if it.get("save"):
            _request_save_prefs()
    elif kind == "fold":
        if arg in _STATE["open"]:
            _STATE["open"].discard(arg)
        else:
            _STATE["open"].add(arg)
    elif kind == "dropdown":
        owner, prop, items = arg
        _STATE["tip"] = None
        _STATE["dropdown"] = {
            "owner": owner, "prop": prop, "items": items, "rect": it["rect"],
            "scroll": 0, "max_scroll": 0, "popup_rect": None, "item_rects": [], "hover_ident": None,
        }
    elif kind == "slide":
        owner, prop = arg
        x, y, w_r, h_r = it["rect"]
        frac = max(0.0, min(1.0, (mx - x) / max(1.0, w_r)))
        val = it["lo"] + frac * (it["hi"] - it["lo"])
        setattr(owner, prop, int(round(val)) if not it.get("decimals") else float(val))
    elif kind == "op":
        _STATE["tip"] = None
        _STATE["hover"] = None
        op_id, op_kw = arg
        if op_id == "u1cs.preset_toggle":
            context.scene.u1cs_props.about_open = False
            _STATE["scroll"] = 0.0
        if op_id in {'u1cs.resume_edit','u1cs.seg_confirm'}:
            _STATE["scroll"] = 0.0
        if op_id in _FILESELECT_OPS:
            _STATE["fileselect_pending"] = True
            _STATE["modal"] = False
            _STATE["token"] += 1
            _schedule_deferred_operator(op_id, op_kw, is_fileselect=True)
            return "FINISH_FOR_FILESELECT"
        if op_id in _DIALOG_OPS:
            _schedule_deferred_operator(op_id, op_kw, is_fileselect=False)
            return None
        mod_name, _, fn_name = op_id.partition(".")
        op = getattr(getattr(bpy.ops, mod_name, None), fn_name, None)
        if op is None:
            return None
        try:
            op("INVOKE_DEFAULT", **op_kw)
        except Exception as exc:
            push_note(str(exc)[:68], is_error=True)
    return None


def release_for_popup(context):
    """A native menu/search must not leave the GPU card capturing input."""
    if _STATE["typing"] is not None:
        _stop_typing(context,False)
    _STATE.update(slot_press=None,drag=None,dropdown=None,hover=None,tip=None,tip_shown=None)
    _redraw_hot(context,getattr(context,"area",None))


class U1CS_OT_OverlayCard(bpy.types.Operator):
    bl_idname = "u1cs.overlay_card"
    bl_label = english("Digital Color Paint Studio Smart Card")
    bl_options = {"INTERNAL"}

    def modal(self, context, event):
        if getattr(self, "_token", None) != _STATE.get("token"):
            return {"CANCELLED"}
        _STATE["beat"] = time.time()
        if slot_editor.active(context) or head_presets.editor_active(context):
            _STATE["modal"] = False
            return {"FINISHED"}
        if _STATE["quit"]:
            _STATE["modal"] = False
            return {"CANCELLED"}
        # КРИТИЧНО: отдаём 100% мыши File Browser и активным 3D-инструментам (Покраска/Объединение/Разделение/Кисть)!
        if _has_fileselect_window_open() or mesh_engine.is_modal_tool_active():
            return {"PASS_THROUGH"}

        # Standard F3 search and the U1 wheel shortcut stay available even
        # if a card hover/typing/dropdown/press was left active.
        if (event.type=='F3' or (event.type=='Q' and event.shift and not
                                  (event.ctrl or event.alt or event.oskey))):
            if event.value=='PRESS':
                release_for_popup(context)
            return {"PASS_THROUGH"}

        hot_area, hot_region = None, None
        busy = _STATE["drag"] is not None or _STATE["typing"] is not None or _STATE["dropdown"] is not None
        for a in context.window.screen.areas:
            if a.type != "VIEW_3D":
                continue
            for r in a.regions:
                if r.type != "WINDOW":
                    continue
                if busy:
                    if r.as_pointer() == _STATE.get("hot"):
                        hot_area, hot_region = a, r
                elif r.x <= event.mouse_x < r.x + r.width and r.y <= event.mouse_y < r.y + r.height:
                    hot_area, hot_region = a, r

        if hot_region is not None:
            r_key = hot_region.as_pointer()
            laid = _STATE["regions"].get(r_key)
            if laid is not None and r_key != _STATE.get("hot"):
                _STATE["hot"] = r_key
                _STATE["widgets"], _STATE["card"] = laid
                _STATE["hover"] = None
                _STATE["tip"] = None
            _STATE["hot_area"] = hot_area.as_pointer()

        if event.type == 'Z':
            if event.value == 'RELEASE' or not getattr(event, 'is_repeat', False):
                _STATE["preview_undo_key"] = False
            elif _STATE.get("preview_undo_key") and hot_region:
                return {"RUNNING_MODAL"}
        if (hot_region and not busy and event.value == 'PRESS' and
                (event.type == 'ESC' or (event.type == 'Z' and (event.ctrl or event.oskey)
                                         and not event.shift and not event.alt)) and
                bpy.ops.u1cs.seg_preview_cancel.poll()):
            bpy.ops.u1cs.seg_preview_cancel('EXEC_DEFAULT')
            _STATE["preview_undo_key"] = event.type == 'Z'
            return {"RUNNING_MODAL"}

        if not is_visible(context, hot_area):
            _STATE["slot_press"] = None
            if _STATE["typing"] is not None:
                _stop_typing(context, False)
            if _STATE["dropdown"] is not None:
                _STATE["dropdown"] = None
            if _STATE["hover"] is not None:
                _STATE["hover"] = None
                _STATE["drag"] = None
                _STATE["tip"] = None
            if _STATE["was_up"]:
                _STATE["was_up"] = False
                _redraw_hot(context, getattr(context, "area", None))
            return {"PASS_THROUGH"}

        if not _STATE["was_up"]:
            _STATE["was_up"] = True
            _redraw_hot(context, getattr(context, "area", None))

        scale = context.preferences.system.ui_scale or 1.0
        mx = ((event.mouse_x - hot_region.x) / scale) if hot_region is not None else (event.mouse_region_x / scale)
        my = ((event.mouse_y - hot_region.y) / scale) if hot_region is not None else (event.mouse_region_y / scale)

        pending = _STATE.get("slot_press")
        if pending is not None:
            if event.type in {"ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"}:
                _STATE["slot_press"] = None
                return {"RUNNING_MODAL"}
            if event.type == "LEFTMOUSE" and event.value == "RELEASE":
                _STATE["slot_press"] = None
                reg, idx, (x, y, w, h) = pending
                if (hot_region and hot_region.as_pointer() == reg
                        and x <= mx <= x+w and y <= my <= y+h):
                    if isinstance(idx,tuple):
                        _schedule_deferred_operator(idx[0],idx[1])
                    elif slot_editor.begin(context, idx):
                        return {"FINISHED"}
                return {"RUNNING_MODAL"}
            if event.type == "LEFTMOUSE" and event.value == "PRESS":
                _STATE["slot_press"] = None
            else:
                return {"RUNNING_MODAL"}

        if _STATE["typing"] is not None:
            if event.value != "PRESS":
                return {"RUNNING_MODAL"}
            if event.type in {"RET", "NUMPAD_ENTER", "LEFTMOUSE"}:
                _stop_typing(context, True)
                return {"RUNNING_MODAL"}
            if event.type == "ESC":
                _stop_typing(context, False)
                return {"RUNNING_MODAL"}
            if event.type == "BACK_SPACE":
                t = _STATE["typing"]
                t["text"] = "" if t.get("fresh") else t["text"][:-1]
                t["fresh"] = False
                _redraw_hot(context, hot_area)
                return {"RUNNING_MODAL"}
            ch = event.ascii
            if ch and (ch.isdigit() or ch in "-.,"):
                t = _STATE["typing"]
                if t.get("fresh"):
                    t["text"] = ""
                    t["fresh"] = False
                t["text"] += "." if ch == "," else ch
                _redraw_hot(context, hot_area)
            return {"RUNNING_MODAL"}

        dd = _STATE.get("dropdown")
        if dd is not None:
            if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
                _STATE["dropdown"] = None
                _redraw_hot(context, hot_area)
                return {"RUNNING_MODAL"}
            if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"} and event.value != "RELEASE":
                ms = int(dd.get("max_scroll", 0))
                if ms > 0:
                    dd["scroll"] = max(0, min(ms, int(dd.get("scroll", 0)) + (-1 if event.type == "WHEELUPMOUSE" else 1)))
                    _redraw_hot(context, hot_area)
                return {"RUNNING_MODAL"}
            if event.type == "MOUSEMOVE":
                hov_id = next((ident for ident, _n, _d, (ix, iy, iw, ih) in dd.get("item_rects", []) if ix <= mx <= ix + iw and iy <= my <= iy + ih), None)
                if hov_id != dd.get("hover_ident"):
                    dd["hover_ident"] = hov_id
                    _redraw_hot(context, hot_area)
                return {"RUNNING_MODAL"}
            if event.type == "LEFTMOUSE" and event.value == "PRESS":
                picked = next((ident for ident, _n, _d, (ix, iy, iw, ih) in dd.get("item_rects", []) if ix <= mx <= ix + iw and iy <= my <= iy + ih), None)
                if picked is not None:
                    try:
                        _commit_dropdown_choice(context,dd,picked)
                    except Exception as exc:
                        push_note(str(exc),is_error=True)
                _STATE["dropdown"] = None
                _redraw_hot(context, hot_area)
                return {"RUNNING_MODAL"}
            return {"RUNNING_MODAL"}

        widgets = _STATE["widgets"]
        card = _STATE.get("card")
        in_card = card is not None and card[0] <= mx <= card[0] + card[2] and card[1] <= my <= card[1] + card[3]
        over = _hit_test(widgets, mx, my) if in_card else None

        if _STATE["drag"] is not None:
            if event.type == "MOUSEMOVE":
                it = widgets[_STATE["drag"]] if _STATE["drag"] < len(widgets) else None
                if it is not None:
                    _fire_widget(context, it, mx)
                    _redraw_hot(context, hot_area)
                return {"RUNNING_MODAL"}
            if event.type == "LEFTMOUSE" and event.value == "RELEASE":
                it = widgets[_STATE["drag"]] if _STATE["drag"] < len(widgets) else None
                _STATE["drag"] = None
                if it is not None and (it["kind"] == "ramp" or it.get("save")):
                    _request_save_prefs()
                return {"RUNNING_MODAL"}
            return {"RUNNING_MODAL"}

        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            if in_card:
                if over is not None and not event.alt and widgets[over]["kind"] in {"field", "bar", "ramp"}:
                    if _adjust_wheel_value(widgets, over, 1 if event.type == "WHEELUPMOUSE" else -1, shift=event.shift, ctrl=event.ctrl):
                        _redraw_hot(context, hot_area)
                    return {"RUNNING_MODAL"}
                if _STATE["over"] > 0.0:
                    step_sc = 46.0 if event.type == "WHEELDOWNMOUSE" else -46.0
                    was = _STATE["scroll"]
                    _STATE["scroll"] = min(max(0.0, was + step_sc), _STATE["over"])
                    if _STATE["scroll"] != was:
                        _STATE["tip"] = None
                        _STATE["tip_shown"] = None
                        _redraw_hot(context, hot_area)
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}

        if event.type == "MOUSEMOVE":
            if over != _STATE["hover"]:
                _STATE["hover"] = over
                tip_data = widgets[over].get("tip") if over is not None else None
                _STATE["tip"] = (over, tip_data, time.time()) if tip_data is not None else None
                _STATE["tip_shown"] = None
                if _STATE["tip"] is not None:
                    _schedule_tip_timer()
                now = time.time()
                wait = max(0.035, _STATE["cost"] * 1.4)
                if now - _STATE["painted"] > wait:
                    _STATE["painted"] = now
                    _STATE["asked"] = now
                    _STATE["dirty"] = False
                    _redraw_hot(context, hot_area)
                else:
                    _STATE["dirty"] = True
                    if not bpy.app.timers.is_registered(_settle_timer):
                        bpy.app.timers.register(_settle_timer, first_interval=wait)
            return {"PASS_THROUGH"} if not in_card else {"RUNNING_MODAL"}

        if not in_card:
            return {"PASS_THROUGH"}

        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            if over is None:
                return {"RUNNING_MODAL"}
            it = widgets[over]
            if not it.get("act"):
                return {"RUNNING_MODAL"}
            kind, arg = it["act"]
            if kind == "op" and arg[0] in {"u1cs.paint_pie","u1cs.paint_object","u1cs.preset_edit","u1cs.preset_delete","u1cs.preset_update"} and hot_region:
                _STATE["slot_press"]=(hot_region.as_pointer(),arg,it["rect"])
                _STATE["tip"]=_STATE["tip_shown"]=None
                return {"RUNNING_MODAL"}
            if kind == "slot":
                # Consume the opening release here, before Blender displays the picker.
                if hot_region and not progress_state.PROGRESS['busy']:
                    _STATE["slot_press"] = (hot_region.as_pointer(), arg, it["rect"])
                    _STATE["tip"] = _STATE["tip_shown"] = None
                return {"RUNNING_MODAL"}
            if kind == "type":
                fx, fy, fw, fh = it["rect"]
                if mx < fx + fw - 84.0:
                    return {"RUNNING_MODAL"}
                owner, prop, lo, hi, decimals = arg
                val = getattr(owner, prop)
                _STATE["typing"] = {
                    "owner": owner, "prop": prop, "lo": lo, "hi": hi, "decimals": decimals,
                    "save": bool(it.get("save")), "fresh": True,
                    "text": str(int(val)) if not decimals else f"{val:.{decimals}f}",
                }
                _redraw_hot(context, hot_area)
                return {"RUNNING_MODAL"}
            if it["kind"] in {"bar", "ramp"}:
                _STATE["drag"] = over
            res = _fire_widget(context, it, mx)
            _redraw_hot(context, hot_area)
            if res == "FINISH_FOR_FILESELECT":
                return {"FINISHED"}
            return {"RUNNING_MODAL"}

        if event.type == "LEFTMOUSE":
            return {"RUNNING_MODAL"}
        return {"PASS_THROUGH"}

    def cancel(self, context):
        if getattr(self, "_token", None) == _STATE.get("token"):
            _STATE["modal"] = False

    def invoke(self, context, event):
        if _STATE["modal"] or slot_editor.active(context) or head_presets.editor_active(context):
            return {"CANCELLED"}
        _STATE["slot_press"] = None
        _STATE["modal"] = True
        _STATE["token"] = _STATE.get("token", 0) + 1
        self._token = _STATE["token"]
        _STATE["beat"] = time.time()
        _STATE["hover"] = None
        _STATE["drag"] = None
        _STATE["dropdown"] = None
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}


def _drop_stale_handle():
    old = bpy.app.driver_namespace.pop(_CARD_HANDLE_KEY, None)
    if old is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(old, "WINDOW")
        except Exception:
            pass


def register_draw():
    if _STATE["handle"] is None:
        _drop_stale_handle()
        _STATE["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_callback, (), "WINDOW", "POST_PIXEL")
        bpy.app.driver_namespace[_CARD_HANDLE_KEY] = _STATE["handle"]
    _STATE["quit"] = False


def clear_draw():
    _STATE["slot_press"] = None
    if _STATE["handle"] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_STATE["handle"], "WINDOW")
        except Exception:
            pass
    _STATE["handle"] = None
    bpy.app.driver_namespace.pop(_CARD_HANDLE_KEY, None)
    _STATE["widgets"] = []
    _STATE["hover"] = None
    _STATE["drag"] = None
    _STATE["tip"] = None
    _STATE["dropdown"] = None


def keep_alive_timer():
    if _STATE["quit"]:
        return None
    if slot_editor.active(bpy.context) or head_presets.editor_active(bpy.context):
        return 0.15
    if _has_fileselect_window_open():
        return 0.35
    now = time.time()
    up = _is_showing_anywhere()
    if _STATE["modal"] and _STATE["handle"] is not None and (now - _STATE["beat"] > 5.0) and up:
        _STATE["modal"] = False
    if up != _STATE["was_up"]:
        _STATE["was_up"] = up
        redraw_all_view3d()
    if up and not _STATE["modal"]:
        ctx_tuple = _find_main_view3d_override()
        if ctx_tuple is not None:
            win, area, region = ctx_tuple
            try:
                with bpy.context.temp_override(window=win, area=area, region=region):
                    bpy.ops.u1cs.overlay_card("INVOKE_DEFAULT")
            except Exception:
                pass
    return 0.25


def stop_all():
    _STATE["quit"] = True
    _STATE["fileselect_pending"] = False
    for tmr in (keep_alive_timer, _tip_timer, _settle_timer, _save_prefs_timer):
        try:
            if bpy.app.timers.is_registered(tmr):
                bpy.app.timers.unregister(tmr)
        except Exception:
            pass
    clear_draw()


CLASSES = (U1CS_OT_OverlayCard,)
