# SPDX-License-Identifier: GPL-3.0-or-later
"""Local, user-triggered documentation; no network or mesh changes."""
from pathlib import Path
import webbrowser
import bpy
from bpy.props import StringProperty
from .i18n import language

VERSION = "2.3.11"
ROOT = Path(__file__).resolve().parent
LOCAL_AI = (ROOT / 'sam3_local.py').is_file()
CHAPTERS = frozenset(('index','install','setup','segment','brush','lasso','volume','objects',
    'segments','area','cleanup','export','sam3','shortcuts','faq','changes','manifesto',
    'credits','license','source','issues'))
LINKS = (
    ('Руководство пользователя', 'User manual', 'index'),
    ('История изменений', 'Changelog', 'changes'),
    ('Манифест АСЪ', 'АСЪ manifesto', 'manifesto'),
    ('Об авторах и участниках', 'Authors and contributors', 'credits'),
    ('Лицензия', 'License', 'license'),
    ('Исходный код', 'Source code', 'source'),
    ('Сообщить об ошибке', 'Report an issue', 'issues'),
)

def text(ru, en):
    return ru if language() == 'RU' else en

def edition():
    return "Local AI · SAM 3" if LOCAL_AI else "Standalone"

def chapter_for(props):
    if props.head_presets_open:
        return 'setup'
    return {'PREP':'setup','SEG':'segment','EXPORT':'export'}.get(
        props.active_tab, {'BRUSH':'brush','LASSO':'lasso','VOLUME':'volume',
                          'OBJECTS':'objects','SEGMENTS':'segments','AREA':'area','CLEANUP':'cleanup'}.get(
                              props.edit_tool_tab,'index'))

def guide_uri(chapter='index', lang=None):
    if chapter not in CHAPTERS:
        raise ValueError('Unknown documentation chapter')
    path = ROOT / 'MANUAL.html'
    if not path.is_file():
        raise FileNotFoundError(path)
    lang = 'ru' if (lang or language()).upper() == 'RU' else 'en'
    return path.as_uri() + '#' + lang + '-' + chapter

class U1CS_OT_OpenManual(bpy.types.Operator):
    bl_idname = 'u1cs.open_manual'
    bl_label = 'DCPS · User manual'
    bl_description = 'Open the installed offline HTML documentation in a browser'
    chapter: StringProperty(default='index', options={'SKIP_SAVE'})
    def execute(self, context):
        try:
            if not webbrowser.open(guide_uri(self.chapter), new=2):
                raise RuntimeError(text('Не удалось открыть браузер','Could not open browser'))
        except Exception as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}

class U1CS_OT_ToggleAbout(bpy.types.Operator):
    bl_idname = 'u1cs.toggle_about'
    bl_label = 'DCPS · About'
    def execute(self, context):
        p = context.scene.u1cs_props
        p.about_open = not p.about_open
        from . import smart_ui
        smart_ui._STATE["scroll"] = 0.0
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}

CLASSES = (U1CS_OT_OpenManual, U1CS_OT_ToggleAbout)
_PREVIEWS = None

def register():
    global _PREVIEWS
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    try:
        from bpy.utils import previews
        _PREVIEWS = previews.new()
        for name in ('light','dark'):
            _PREVIEWS.load(name,str(ROOT / ('as_mark_' + name + '.png')),'IMAGE')
    except Exception as exc:
        print('DCPS: optional About icon unavailable:', exc)

def unregister():
    global _PREVIEWS
    if _PREVIEWS is not None:
        from bpy.utils import previews
        previews.remove(_PREVIEWS)
        _PREVIEWS = None
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

def draw_classic_brand(layout, context):
    row = layout.row(align=True)
    label = row.column(align=True)
    label.alignment = 'RIGHT'
    label.label(text=text('ЦИФРОВАЯ','DIGITAL COLOR PAINT'))
    label.label(text=text('СТУДИЯ ЦВЕТА','STUDIO'))
    icon = row.column()
    icon.alignment = 'RIGHT'
    try:
        theme = context.preferences.themes[0].user_interface.wcol_regular
        rgb = theme.text[:3]
        variant = 'light' if sum(rgb) >= 1.5 else 'dark'
        icon.template_icon(icon_value=_PREVIEWS[variant].icon_id, scale=2.2)
    except Exception:
        icon.label(text='АСЪ')

def draw_classic_info(layout):
    box = layout.box()
    box.label(text=text('Александр Синягин','Alexander Sinyagin'))
    box.label(text=f'DCPS {VERSION} · {edition()}')
    box.label(text='GPL-3.0-or-later')
    box.label(text=text('Доступные инструменты каждому.','Accessible tools for everyone.'))
    box.label(text=text('Будущее создаем вместе.','We build the future together.'))
    for ru,en,chapter in LINKS:
        box.operator('u1cs.open_manual',text=text(ru,en),icon='HELP' if chapter=='index' else 'URL').chapter=chapter
