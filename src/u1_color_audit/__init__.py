# -*- coding: utf-8 -*-
# Modified for the UV Color audit build, 2026-12-16. See NOTICE.txt.
"""Snapmaker U1 Color Studio v2.1 — Подготовка (проект слайсера + сопло) → Сегментация → Редактирование → Экспорт .3MF."""

import bpy

from . import (
    about,
    mesh_engine,
    operators,
    prefs,
    progress_state,
    props,
    smart_ui,
    history,
    ui_panel,
    slot_editor,
    head_presets,
)

bl_info = {
    "name": "Digital Color Paint Studio",
    "author": "Alexander Sinyagin",
    "version": (2, 3, 11),
    "blender": (4, 3, 2),
    "location": "View3D > N-Panel > U1 Color (Smart Card UI)",
    "description": "Paint and segment meshes for multicolor 3D printing",
    "category": "Import-Export",
}

_STARTUP_RAISE_TIMER = None


def _startup_raise_cb():
    global _STARTUP_RAISE_TIMER
    _STARTUP_RAISE_TIMER = None
    try:
        p = prefs.get_addon_prefs()
        if p is None or p.panel_location == "TAB_TOP":
            ui_panel.apply_panel_placement(raise_other_tabs=True)
    except Exception:
        pass
    return None


def register():
    global _STARTUP_RAISE_TIMER
    if hasattr(bpy.types.Scene, "u1cs_props"):
        raise RuntimeError("Disable the earlier U1 Color Studio extension and restart Blender")
    from . import i18n
    i18n.register()
    for cls in prefs.CLASSES:
        bpy.utils.register_class(cls)
    bpy.utils.register_class(props.U1CS_Properties)
    bpy.types.Scene.u1cs_props = bpy.props.PointerProperty(type=props.U1CS_Properties)
    slot_editor.register()
    head_presets.register()
    for cls in operators.CLASSES:
        bpy.utils.register_class(cls)
    about.register()
    for cls in smart_ui.CLASSES:
        bpy.utils.register_class(cls)

    progress_state.stop_progress()
    mesh_engine.set_active_modal_tool("", "")
    mesh_engine.register_seam_draw()
    smart_ui._STATE["quit"] = False
    from . import quick_paint, volume_live
    quick_paint.register_access()
    volume_live.register()
    history.register()
    smart_ui.retint_from_prefs()
    ui_panel.apply_panel_placement(raise_other_tabs=True)

    if not bpy.app.timers.is_registered(smart_ui.keep_alive_timer):
        bpy.app.timers.register(smart_ui.keep_alive_timer, first_interval=0.35, persistent=True)

    p = prefs.get_addon_prefs()
    if p is None or p.panel_location == "TAB_TOP":
        try:
            _STARTUP_RAISE_TIMER = _startup_raise_cb
            bpy.app.timers.register(_STARTUP_RAISE_TIMER, first_interval=1.2)
        except Exception:
            _STARTUP_RAISE_TIMER = None


def unregister():
    global _STARTUP_RAISE_TIMER
    if _STARTUP_RAISE_TIMER is not None:
        try:
            if bpy.app.timers.is_registered(_STARTUP_RAISE_TIMER):
                bpy.app.timers.unregister(_STARTUP_RAISE_TIMER)
        except Exception:
            pass
    _STARTUP_RAISE_TIMER = None

    from . import part_picker, quick_paint, volume_live
    volume_live.unregister()
    quick_paint.unregister_access()
    part_picker.stop_jobs()
    history.unregister()
    progress_state.request_cancel()
    progress_state.stop_progress()
    if not progress_state.join_workers():
        print("DCPS: a cancelled background job is still unwinding")
    try:
        mesh_engine.cancel_preview()
    except Exception:
        pass
    mesh_engine.set_active_modal_tool("", "")
    mesh_engine.clear_seam_draw()
    smart_ui.stop_all()
    ui_panel.unregister_panels()

    for cls in reversed(smart_ui.CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
    for cls in reversed(operators.CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
    about.unregister()
    head_presets.unregister()
    slot_editor.unregister()
    if hasattr(bpy.types.Scene, "u1cs_props"):
        del bpy.types.Scene.u1cs_props
    try:
        bpy.utils.unregister_class(props.U1CS_Properties)
    except Exception:
        pass
    from . import i18n
    i18n.unregister()
    for cls in reversed(prefs.CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass


if __name__ == "__main__":
    register()
