# SPDX-License-Identifier: GPL-3.0-or-later
"""Native U1 sidebar colour editor. Only Apply writes to the project."""

from .i18n import tr, english, items, prop_text, op_text
import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, FloatVectorProperty, IntProperty, IntVectorProperty, StringProperty

from . import presets


def _color_changed(d, context):
    # The wheel, eyedropper and numeric fields share one linear RGB value.
    d.hex_error = False


def _get_hex(d):
    return d.bad_text if d.hex_error else presets.rgb_to_hex(d.color)


def _set_hex(d, value):
    digits = value.strip().upper()
    if digits.startswith("#"):
        digits = digits[1:]
    if len(digits) != 6 or any(c not in "0123456789ABCDEF" for c in digits):
        d.bad_text = value
        d.hex_error = True
        return
    d.color = presets.hex_to_linear_rgb(digits)
    d.hex_error = False


def _get_rgb(d):
    return tuple(round(255*x) for x in presets.linear_rgb_to_srgb(d.color))


def _set_rgb(d, values):
    # Keep untouched channels at their original precision.
    old = _get_rgb(d)
    d.color = tuple(presets.srgb_channel_to_linear(c/255.) if c != old[i] else d.color[i]
                    for i,c in enumerate(values))


def _type_changed(d, context):
    if d.slot_idx:
        db = presets.FILAMENT_DB[d.filament]
        d.nozzle_c, d.bed_c = db["nozzle_c"], db["bed_c"]
        d.profile = db["orca_profile"]


class U1CS_PG_slot_editor(bpy.types.PropertyGroup):
    """Temporary working values, explicitly excluded from the saved scene."""
    slot_idx: IntProperty(default=0, min=0, max=4, options={'SKIP_SAVE'})
    scene_key: StringProperty(options={'SKIP_SAVE'})
    color: FloatVectorProperty(name=english("Цвет"), subtype='COLOR', size=3, min=0., max=1.,
                               update=_color_changed, options={'SKIP_SAVE'})
    hex_error: BoolProperty(default=False, options={'SKIP_SAVE'})
    bad_text: StringProperty(options={'SKIP_SAVE'})
    hex_code: StringProperty(name=english("HEX"), get=_get_hex, set=_set_hex, options={'SKIP_SAVE'},
                             description=english("Цвет sRGB, например #F1F1EC. Можно без решётки"))
    rgb8: IntVectorProperty(name=english("RGB"), size=3, min=0, max=255, get=_get_rgb, set=_set_rgb,
                            description=english("Каналы sRGB от 0 до 255"), options={'SKIP_SAVE'})
    spool_name: StringProperty(name=english("Название"), options={'SKIP_SAVE'})
    enabled: BoolProperty(name=english("Активна"), options={'SKIP_SAVE'})
    locked: BoolProperty(name=english("Фиксировать"), description=english("Сохранить цвет при автоподборе"),
                         options={'SKIP_SAVE'})
    filament: EnumProperty(name=english("Пластик"), items=items(presets.FILAMENT_ENUM_ITEMS), default="PLA",
                           update=_type_changed, options={'SKIP_SAVE'})
    role: EnumProperty(name=english("Роль"), items=items(presets.ROLE_ENUM_ITEMS), default="MODEL", options={'SKIP_SAVE'})
    profile: StringProperty(options={'SKIP_SAVE'})
    nozzle_c: IntProperty(name=english("Сопло °C"), min=150, max=350, default=210, options={'SKIP_SAVE'})
    bed_c: IntProperty(name=english("Стол °C"), min=20, max=130, default=55, options={'SKIP_SAVE'})


def _scene_key(scene):
    return str(getattr(scene, "session_uid", None) or scene.as_pointer())


def active(context):
    wm = getattr(context, 'window_manager', None)
    d = getattr(wm, 'u1cs_slot_editor', None)
    scene = getattr(context, 'scene', None)
    return bool(d and d.slot_idx and scene and d.scene_key == _scene_key(scene))


@persistent
def _reset_after_load(*_):
    wm = getattr(bpy.context, "window_manager", None)
    if wm and hasattr(wm, 'u1cs_slot_editor'):
        wm.u1cs_slot_editor.slot_idx = 0


def register():
    bpy.utils.register_class(U1CS_PG_slot_editor)
    bpy.types.WindowManager.u1cs_slot_editor = bpy.props.PointerProperty(
        type=U1CS_PG_slot_editor, options={'SKIP_SAVE'})
    _reset_after_load()
    if _reset_after_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_reset_after_load)


def unregister():
    if _reset_after_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_reset_after_load)
    if hasattr(bpy.types.WindowManager, 'u1cs_slot_editor'):
        del bpy.types.WindowManager.u1cs_slot_editor
    bpy.utils.unregister_class(U1CS_PG_slot_editor)


def begin(context, idx):
    from . import smart_ui
    if active(context):
        return False
    p = context.scene.u1cs_props
    d = context.window_manager.u1cs_slot_editor
    d.slot_idx = 0
    d.scene_key = _scene_key(context.scene)
    for name in ('color', 'enabled', 'locked', 'role', 'nozzle_c', 'bed_c', 'profile'):
        setattr(d, name, getattr(p, f't{idx}_{name}'))
    d.spool_name = getattr(p, f't{idx}_name')
    d.filament = getattr(p, f't{idx}_type')
    d.hex_error = False
    d.slot_idx = idx
    smart_ui.pause_for_slot_editor()
    smart_ui.redraw_all_view3d()
    return True


def close(context):
    from . import smart_ui
    context.window_manager.u1cs_slot_editor.slot_idx = 0
    smart_ui.redraw_all_view3d()


def values(d):
    return dict(color=tuple(d.color), name=d.spool_name, type=d.filament,
                enabled=d.enabled, locked=d.locked, role=d.role,
                nozzle_c=d.nozzle_c, bed_c=d.bed_c, profile=d.profile)


def draw(layout, context):
    """Draw in the real sidebar. No floating window or modal operator owns this UI."""
    d = context.window_manager.u1cs_slot_editor
    i = d.slot_idx
    p = context.scene.u1cs_props
    layout.use_property_split = False
    layout.use_property_decorate = False
    layout.label(text=tr(f"Цвет катушки T{i}"), icon='MATERIAL')
    col = layout.column(align=True)
    col.template_color_picker(d, 'color', value_slider=True)
    line = col.row(align=True)
    line.scale_y = 1.25
    line.prop(d, "color", text=tr(""))
    eye = line.operator("ui.eyedropper_color", text=tr(""), icon='EYEDROPPER')
    eye.prop_data_path = "window_manager.u1cs_slot_editor.color"
    row = layout.row()
    row.alert = d.hex_error
    row.prop(d, 'hex_code', text=tr("HEX"))
    if d.hex_error:
        row = layout.row()
        row.alert = True
        row.label(text=tr("Пример HEX   #F1F1EC"), icon='ERROR')
    row = layout.row(align=True)
    for j,c in enumerate("RGB"):
        row.prop(d, "rgb8", index=j, text=tr(c))
    before = presets.rgb_to_hex(getattr(p, f"t{i}_color"))
    layout.label(text=tr(f"Сейчас в T{i}   {before}"))
    row = layout.row(align=True)
    row.scale_y = 1.35
    apply = row.row(align=True)
    apply.enabled = not d.hex_error
    apply.operator("u1cs.apply_slot_color", text=tr("Применить"), icon='CHECKMARK')
    row.operator("u1cs.cancel_slot_color", text=tr("Отмена"), icon='X')
    layout.separator()
    box = layout.box()
    box.prop(d, "spool_name", text=tr("Имя"))
    row = box.row(align=True)
    row.prop(d, "enabled", text=tr("Активна"))
    row.prop(d, "locked", text=tr("Фиксировать"), icon='LOCKED' if d.locked else 'UNLOCKED')
    box.prop(d, "filament", text=prop_text(d,"filament"))
    box.prop(d, "role", text=prop_text(d,"role"))
    box.prop(d, "nozzle_c", text=prop_text(d,"nozzle_c"))
    box.prop(d, "bed_c", text=prop_text(d,"bed_c"))
    if p.edit_view_mode == 'SEGMENTS':
        layout.label(text=tr("Для просмотра цвета"), icon='INFO')
        layout.label(text=tr("Правка → Цвета U1"))
