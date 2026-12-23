# -*- coding: utf-8 -*-
# Modified for the UV Color audit build, 2026-12-16. See NOTICE.txt.
"""Настройки аддона Snapmaker U1 Color Studio (Smart Card UI, подсказки, тема и положение в N-панели)."""

from .i18n import tr, english, items, prop_text, op_text

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy.types import AddonPreferences

ACCENT_HUE_DEF = 0.0901
ACCENT_SAT_DEF = 0.922
CORNER_DEF = 8.0


def get_addon_prefs(context=None):
    try:
        ctx = context or bpy.context
        addon = ctx.preferences.addons.get(__package__)
        if addon is not None:
            return addon.preferences
    except Exception:
        pass
    return None


def _on_ui_style_update(self, context):
    from . import smart_ui
    smart_ui.retint_from_prefs(context)
    smart_ui.redraw_all_view3d()


def _on_language_update(self, context):
    from . import smart_ui
    smart_ui.redraw_all_view3d()
    smart_ui._request_save_prefs()


def _on_placement_update(self, context):
    from . import smart_ui, ui_panel
    smart_ui.retint_from_prefs(context)
    ui_panel.apply_panel_placement(context, raise_other_tabs=True)


class U1CS_Preferences(AddonPreferences):
    bl_idname = __package__

    interface_language: EnumProperty(
        name=english("Язык интерфейса"),
        items=items([("EN", "English", "English interface"), ("RU", "Русский", "Russian interface")]),
        default="EN", update=_on_language_update,
    )

    classic_panel: BoolProperty(
        name=english("Классическая панель Blender"),
        default=False,
        description=(
            english("ВЫКЛ: современная тёмная карточка Smart Card UI со всплывающими 3-частными подсказками.\n"
            "ВКЛ: стандартная классическая панель Blender (удобно, если нужно встроить в Item/Tool)")
        ),
        update=_on_placement_update,
    )

    show_inline_hints: BoolProperty(
        name=english("Пояснения прямо в карточке"),
        default=True,
        description=(
            english("ВКЛ: под ключевыми параметрами прямо в карточке выводятся короткие пояснения (что ставить и какой будет результат).\n"
            "ВЫКЛ: компактный вид — остаются только всплывающие подсказки при наведении курсора")
        ),
        update=_on_ui_style_update,
    )

    accent_hue: FloatProperty(
        name=english("Оттенок акцента"),
        default=ACCENT_HUE_DEF,
        min=0.0,
        max=1.0,
        description=english("Основной цвет кнопок, активных вкладок и ползунков Smart Card UI"),
        update=_on_ui_style_update,
    )

    accent_sat: FloatProperty(
        name=english("Насыщенность акцента"),
        default=ACCENT_SAT_DEF,
        min=0.0,
        max=1.0,
        description=english("Насыщенность акцентного цвета Smart Card UI"),
        update=_on_ui_style_update,
    )

    corner: FloatProperty(
        name=english("Скругление углов"),
        default=CORNER_DEF,
        min=0.0,
        max=16.0,
        description=english("Радиус скругления карточки и кнопок (0 — строгие прямые углы, 8 — стандарт)"),
        update=_on_ui_style_update,
    )

    panel_location: EnumProperty(
        name=english("Положение в N-панели"),
        description=(
            english("Где отображать Digital Color Paint Studio (клавиша N):\n"
            "• Отдельная вкладка — не переставляет вкладки других дополнений.\n"
            "• Внутри Item / Tool — встраивает классическую панель в самый верх выбранной вкладки")
        ),
        items=items([
            ("TAB_TOP", "Отдельная вкладка (совместимость)", "Сохранённое положение из прежней версии"),
            ("TAB_DEFAULT", "Отдельная вкладка (стандартно)", "Отдельная вкладка без перестановки других аддонов"),
            ("ITEM_TOP", "Внутри вкладки Item (классика)", "Встраивает классическую панель в самый верх вкладки Item"),
            ("TOOL_TOP", "Внутри вкладки Tool (классика)", "Встраивает классическую панель в самый верх вкладки Tool"),
        ]),
        default="TAB_DEFAULT",
        update=_on_placement_update,
    )

    custom_tab_name: StringProperty(
        name=english("Имя вкладки"),
        default="DCPS",
        description=english("Название отдельной вкладки в боковой N-панели"),
        update=_on_placement_update,
    )

    panel_order: IntProperty(
        name=english("Порядок вверху вкладки"),
        default=0,
        min=0,
        max=100,
        description=english("Позиция блока внутри вкладки Item / Tool (0 = самый верх)"),
        update=_on_placement_update,
    )

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text=tr("Digital Color Paint Studio 2.3.5 · Автор: Александр Синягин"), icon='WINDOW')
        box.prop(self, "interface_language", expand=True, text=prop_text(self,"interface_language"))
        keys=box.box()
        keys.label(text=tr("Круговое меню: Shift+Q в 3D-виде"),icon='EVENT_Q')
        keys.label(text=tr("F3 → U1 · Круговое меню инструментов окраски"))
        keys.label(text=tr("Изменить сочетание: Preferences → Keymap → U1"))
        box.prop(self, "classic_panel", text=prop_text(self,"classic_panel"))
        box.prop(self, "show_inline_hints", text=prop_text(self,"show_inline_hints"))
        if not self.classic_panel:
            row_c = box.row(align=True)
            row_c.prop(self, "accent_hue", slider=True, text=prop_text(self,"accent_hue"))
            row_c.prop(self, "accent_sat", slider=True, text=prop_text(self,"accent_sat"))
            box.prop(self, "corner", slider=True, text=prop_text(self,"corner"))
        box.separator()
        box.prop(self, "panel_location", text=prop_text(self,"panel_location"))
        if self.panel_location in ("TAB_TOP", "TAB_DEFAULT"):
            box.prop(self, "custom_tab_name", text=prop_text(self,"custom_tab_name"))
        else:
            box.prop(self, "panel_order", text=prop_text(self,"panel_order"))
        box.operator("u1cs.apply_panel_placement", text=tr("Применить / Поднять вкладку сейчас"), icon='TRIA_UP')


CLASSES = (U1CS_Preferences,)
