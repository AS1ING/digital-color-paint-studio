# SPDX-License-Identifier: GPL-3.0-or-later
"""Protect Blender history boundaries. Drop volatile references, never edit the Main database here."""
import bpy
from bpy.app.handlers import persistent
from . import mesh_engine, progress_state, smart_ui

generation = 0
_keymaps = []


@persistent
def before_history(*_):
    global generation
    generation += 1
    from . import part_picker, volume_live
    from . import semantic_map
    semantic_map._STATS.clear()
    volume_live.reset()
    part_picker.stop_jobs()
    progress_state.request_cancel()
    mesh_engine.forget_preview()
    mesh_engine._SEAM_CACHE.update(key=None, pts=None, source=None, shader=None, lines=None)
    mesh_engine.set_active_modal_tool()
    ui = smart_ui._STATE
    ui.update(widgets=[], regions={}, card=(0.,0.,0.,0.), hot=None, hot_area=None,
              hover=None, drag=None, typing=None, slot_press=None, dropdown=None,
              tip=None, tip_shown=None, note=None, dirty=False, was_up=False)


@persistent
def after_history(*_):
    # Blender may replace every Scene / Mesh / Object. Rebuild the UI on the next draw.
    smart_ui.redraw_all_view3d()


@persistent
def before_save(*_):
    # No visibility changes are needed in the normal colour view. The optional
    # exploded / unhidden original must never serialize a temporary hide bit.
    view = mesh_engine._PREVIEW.get('view')
    if view is not None and view.overridden:
        mesh_engine.cancel_preview(bpy.context)


@persistent
def after_load(*_):
    progress_state.stop_progress()
    ui = smart_ui._STATE
    ui.update(modal=False, token=ui['token']+1, fileselect_pending=False)
    after_history()


def _hooks():
    h = bpy.app.handlers
    return ((h.undo_pre, before_history), (h.redo_pre, before_history),
            (h.undo_post, after_history), (h.redo_post, after_history),
            (h.load_pre, before_history), (h.load_post, after_load),
            (h.save_pre, before_save))


def register():
    for callbacks, fn in _hooks():
        if fn not in callbacks:
            callbacks.append(fn)
    cfg = getattr(bpy.context.window_manager.keyconfigs, 'addon', None)
    if cfg and not _keymaps:
        km = cfg.keymaps.new(name="3D View", space_type='VIEW_3D', region_type='WINDOW')
        for key, mods in (('Z', dict(ctrl=True)), ('Z', dict(oskey=True)), ('ESC', {})):
            kmi = km.keymap_items.new('u1cs.seg_preview_cancel', key, 'PRESS', head=True, **mods)
            _keymaps.append((km, kmi))


def unregister():
    for callbacks, fn in _hooks():
        if fn in callbacks:
            callbacks.remove(fn)
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (RuntimeError, ReferenceError):
            pass
    _keymaps.clear()
