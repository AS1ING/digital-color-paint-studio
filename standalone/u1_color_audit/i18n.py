# SPDX-License-Identifier: GPL-3.0-or-later
"""Display-only localization. Never translate identifiers, mesh attributes or saved settings."""
from pathlib import Path
import json
import re
from functools import lru_cache

EN = json.loads(Path(__file__).with_name("translations.json").read_text(encoding="utf-8"))
RU = {}
for key, value in EN.items():
    # Keep one stable reverse translation for RNA labels.
    RU.setdefault(value, key)
_CYR = re.compile(r"[А-Яа-яЁё]")
# Longest first, only boundary-matched fragments of dynamic display strings.
# Use a single replacement pass so the translation cannot cascade.
_fragments = sorted((k for k in EN if len(k.strip()) >= 3 or k.strip() in {"мм", "п.", "из"}), key=len, reverse=True)
_PATTERN = re.compile("|".join(
    (r"(?<![А-Яа-яЁё])" if _CYR.match(k) else "") + re.escape(k) +
    (r"(?![А-Яа-яЁё])" if _CYR.search(k[-1:]) else "")
    for k in _fragments
))

def language():
    try:
        import bpy
        entry = bpy.context.preferences.addons.get(__package__)
        return entry.preferences.interface_language if entry else "EN"
    except (AttributeError, RuntimeError):
        return "EN"

@lru_cache(maxsize=4096)
def english(value):
    if not isinstance(value, str) or not _CYR.search(value):
        return value
    if value in EN:
        return EN[value]
    return _PATTERN.sub(lambda m: EN[m.group(0)], value)

def tr(value):
    if not isinstance(value, str):
        return value
    if language() == "RU":
        # Reverse only exact labels (e.g. native RNA labels); keep user content.
        return RU.get(value, value)
    return english(value)

def items(value):
    """Translate static RNA enum labels/descriptions while preserving IDs and values."""
    if callable(value):
        return value
    return [(v[0], english(v[1]), english(v[2]), *v[3:]) if v else v for v in value]

def prop_text(data, name):
    """Label for a native UI property, respecting the add-on language."""
    try:
        return tr(data.bl_rna.properties[name].name)
    except (AttributeError, KeyError, TypeError):
        return name

def op_text(idname):
    try:
        import bpy
        group, name = idname.split(".", 1)
        return tr(getattr(getattr(bpy.ops, group), name).get_rna_type().name)
    except (AttributeError, RuntimeError, ValueError):
        return idname

def register():
    # Native Blender enum popups/RNA tooltips use Blender's own UI language.
    # Overlay and explicit native panel labels use the add-on language setting.
    import bpy
    translations = {("*", en): ru for en, ru in RU.items() if en and ru != en}
    try:
        bpy.app.translations.register(__package__, {"ru_RU": translations})
    except ValueError:
        pass

def unregister():
    import bpy
    try:
        bpy.app.translations.unregister(__package__)
    except (RuntimeError, ValueError):
        pass
