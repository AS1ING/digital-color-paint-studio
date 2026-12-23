"""About, local manual and contextual link regression, no browser launch."""
import os,sys
from html.parser import HTMLParser
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,os.path.abspath(os.environ.get('DCPS_SRC','src')))
import bpy
import u1_color_audit as u
from u1_color_audit import about, smart_ui
class Parser(HTMLParser):
    def __init__(self):super().__init__();self.ids=set()
    def handle_starttag(self,tag,attrs):
        value=dict(attrs).get('id')
        if value:
            assert value not in self.ids
            self.ids.add(value)
u.register()
p=bpy.context.scene.u1cs_props
assert u.bl_info['version']==(2,3,11)
assert about.LOCAL_AI == (os.environ.get('DCPS_EDITION','local-ai')=='local-ai')
assert all((about.ROOT/f'as_mark_{v}.png').is_file() for v in ('light','dark'))
parser=Parser();parser.feed((about.ROOT/'MANUAL.html').read_text(encoding='utf-8'))
for lang in ('RU','EN'):
    for chapter in about.CHAPTERS:
        uri=about.guide_uri(chapter,lang)
        assert uri.startswith('file:') and uri.split('#')[-1] in parser.ids
for tab,chapter in [('PREP','setup'),('SEG','segment'),('EXPORT','export')]:
    p.active_tab=tab;assert about.chapter_for(p)==chapter
p.active_tab='EDIT'
for tab,chapter in [('OBJECTS','objects'),('BRUSH','brush'),('LASSO','lasso'),('VOLUME','volume'),('SEGMENTS','segments'),('AREA','area'),('CLEANUP','cleanup')]:
    p.edit_tool_tab=tab;assert about.chapter_for(p)==chapter
with patch.object(about.webbrowser,'open',return_value=True) as mock:
    assert bpy.ops.u1cs.open_manual(chapter='lasso')=={'FINISHED'}
    assert mock.call_args.args[0].endswith('#en-lasso')
    assert bpy.ops.u1cs.open_manual(chapter='bad')=={'CANCELLED'}
    assert mock.call_count==1
assert not p.about_open
assert bpy.ops.u1cs.toggle_about()=={'FINISHED'} and p.about_open
items,card=smart_ui._build_layout(bpy.context,SimpleNamespace(width=1280,height=1000))
assert any(i['kind']=='brand' for i in items)
assert any(i.get('act')==('op',('u1cs.open_manual',{'chapter':'manifesto'})) for i in items)
assert bpy.ops.u1cs.toggle_about()=={'FINISHED'} and not p.about_open
u.unregister()
print('PASS About, both-language chapter IDs, contextual help, local browser URI and Smart Card layout')
