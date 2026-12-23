"""Language, unchanged paint state, SAM3 local paths and geometry projection."""
import os,sys,re,tempfile,types,json
from pathlib import Path
sys.path.insert(0,os.path.abspath(os.environ.get("DCPS_SRC","src")))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import smart_ui as ui,i18n,mesh_engine as m,prefs
u.register()
ctx=bpy.context;p=ctx.scene.u1cs_props
assert bpy.ops.u1cs.paint_object()=={'FINISHED'}
mesh=ctx.active_object
labels=m.read_mesh_segments(mesh)[0].copy()
heads=m.read_mesh_toolheads(mesh).copy()
class Region: width=1440;height=900
r=Region()
all_text=set()
def scan():
    w,_=ui._build_layout(ctx,r)
    for it in w:
        for key in ('text','label','shown'):
            if isinstance(it.get(key),str):all_text.add(i18n.english(it[key]))
        for line in it.get('lines',[]):all_text.add(i18n.english(line))
for tab in ('PREP','SEG','EDIT','EXPORT'):
    p.active_tab=tab;scan()
p.active_tab='EDIT'
for page in ('BRUSH','LASSO','VOLUME','SEGMENTS','AREA','CLEANUP'):
    p.edit_tool_tab=page;scan()
p.edit_tool_tab='LASSO';p.edit_lasso_mode='RELIEF';scan();p.edit_lasso_mode='SURFACE'
p.edit_segment_detail=True;p.edit_tool_tab='SEGMENTS';p.edit_segment_mode='DETAIL';scan()
p.edit_segment_mode='SMART'
for m0 in ('AUTO','ANGLE','RELIEF','COLOR'):
    p.fill_mode=m0;scan()
p.head_presets_open=True;scan()
# Test alternate language explicitly without changing settings on disk.
old=i18n.language
for lang in ('EN','RU','EN'):
    i18n.language=lambda:lang
    assert i18n.tr('Кисть')==('Brush' if lang=='EN' else 'Кисть')
    assert i18n.tr('Brush')==('Brush' if lang=='EN' else 'Кисть')
    assert np.array_equal(m.read_mesh_segments(mesh)[0],labels)
    assert np.array_equal(m.read_mesh_toolheads(mesh),heads)
i18n.language=old
assert 'Brush' in all_text and 'Lasso' in all_text and 'Paint' in all_text
for v in sorted(all_text):
    if re.search('[А-Яа-яЁё]',v):print('UNTRANSLATED_VISIBLE',repr(v))
print("PASS EN/RU display and unchanged face assignments; all paint pages")
assert hasattr(p,'part_prompt')==(os.environ.get('DCPS_EDITION','local-ai')=='local-ai')
if hasattr(p,'part_prompt'):
    from u1_color_audit import sam3_paths as paths,sam3_local as runner
    from u1_color_audit import part_picker
    with tempfile.TemporaryDirectory() as td:
        folder=Path(td)
        for f in ('model.safetensors','sam3.pt','processor_config.json','tokenizer.json'):
            (folder/f).touch()
        (folder/'config.json').write_text(json.dumps({'model_type':'sam3_video'}))
        # Prefer transformers in mixed checkpoint folder; explicit native path honored.
        assert paths.resolve(folder)==(folder,'Transformers')
        assert paths.resolve(folder/'model.safetensors')==(folder,'Transformers')
        assert paths.resolve(folder/'sam3.pt')==(folder/'sam3.pt','Native')
        fake_exe=folder/'python.exe';fake_exe.touch()
        real=prefs.get_addon_prefs
        prefs.get_addon_prefs=lambda *_:types.SimpleNamespace(part_python=str(fake_exe),part_model=str(folder),part_checkpoint='')
        assert part_picker.paths(ctx)==(fake_exe,folder)
        prefs.get_addon_prefs=real
        try:paths.resolve(folder/'missing');raise AssertionError("invalid path accepted")
        except ValueError:pass
        # Simulated detector exercises the actual multi-view projection and votes.
        xyz=np.array([[-1,-1,0],[1,-1,0],[1,1,0],[-1,1,0]],dtype=float)
        tri=np.array([[0,1,2],[0,2,3]])
        owner=np.array([0,1])
        def detector(rgb):return np.ones(rgb.shape[:2],dtype=bool)
        score,seen=runner.aggregate(xyz,tri,owner,2,6,detector,lambda i:None)
        assert np.all(seen>0) and np.allclose(score,1)
        p.head_presets_open=False;p.edit_segment_mode='DETAIL';p.part_mode='AI';p.part_prompt='CUSTOM';p.edit_tool_tab='SEGMENTS'
        w,_=ui._build_layout(ctx,r)
        assert any(it.get('act',('',))[0]=='op' and it['act'][1][0]=='u1cs.part_query' for it in w)
        print("PASS local mixed SAM3 folder, safetensors preference, native selection, simulated mask projection and AI UI")
else:
    assert not (Path(u.__file__).parent/'sam3_local.py').exists()
    print("PASS standalone without SAM3 runtime")
u.unregister()
