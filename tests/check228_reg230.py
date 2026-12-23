import os,sys,json,types,tempfile,copy
from pathlib import Path
sys.path.insert(0,os.path.abspath(os.environ.get("DCPS_SRC","src")))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import head_presets as hp, smart_ui as ui, mesh_engine as m
# Isolated test preset library, never touch the user's config.
folder=tempfile.TemporaryDirectory();hp.store_path=lambda:Path(folder.name)/'head_presets.json'
u.register();ctx=bpy.context;p=ctx.scene.u1cs_props
assert bpy.ops.u1cs.paint_object()=={'FINISHED'}
obj=ctx.active_object
old_tools=m.read_mesh_toolheads(obj).copy();old_labels=m.read_mesh_segments(obj)[0].copy()
p.t1_profile_json=json.dumps({'name':'AKG PLA','type':'filament','filament_type':['PLA'],'filament_flow_ratio':['0.97']})
p.t1_name='AKG PLA';p.t1_color=(.25,.1,.7);p.t1_locked=True;p.t1_nozzle_c=220;p.t1_bed_c=60
p.t4_enabled=False;p.t4_role='SUPPORT';p.t4_profile_json=json.dumps({'name':'Support','type':'filament','filament_type':['PETG']})
original=hp.snapshot(p)
assert bpy.ops.u1cs.preset_toggle()=={'FINISHED'}
assert bpy.ops.u1cs.preset_edit(new=True)=={'FINISHED'}
assert hp.editor_active(ctx)
d=ctx.window_manager.u1cs_preset_editor;assert len(d.slots)==4;d.title='AKG · мастер'
assert bpy.ops.u1cs.preset_editor_save()=={'FINISHED'}
key=p.head_preset_choice;assert key.startswith('user:');assert hp.get(key)['slots']==original
assert hp.store_path().is_file();hp._cache=None;assert hp.refresh(force=True)[0]['slots']==original
# Applying restores the JSON bytes plus disabled heads, roles, locks and temps.
p.t1_color=(.9,.9,.9);p.t1_name='modified';p.t1_profile_json='';p.t4_enabled=True
assert '*' in hp.current_label(p)
assert bpy.ops.u1cs.preset_apply()=={'FINISHED'}
assert hp.snapshot(p)==original
assert np.array_equal(old_tools,m.read_mesh_toolheads(obj));assert np.array_equal(old_labels,m.read_mesh_segments(obj)[0]);assert len(obj.data.polygons)==len(old_tools)
# Edit saved draft without changing actual scene and apply explicitly afterwards.
assert bpy.ops.u1cs.preset_edit(new=False)=={'FINISHED'}
d=ctx.window_manager.u1cs_preset_editor;d.title='AKG · новая';d.slots[0].color=(.7,.3,.2);d.slots[0].nozzle_c=224
assert bpy.ops.u1cs.preset_editor_save()=={'FINISHED'}
assert hp.get(key)['name']=='AKG · новая' and hp.get(key)['slots'][0]['profile_json']==original[0]['profile_json']
assert hp.snapshot(p)==original
assert bpy.ops.u1cs.preset_apply()=={'FINISHED'};assert p.t1_nozzle_c==224
# Update from current state, preserve exact pasted JSON.
p.t2_name='My T2';assert bpy.ops.u1cs.preset_update(key=key)=={'FINISHED'};assert hp.get(key)['slots'][1]['name']=='My T2'
assert bpy.ops.u1cs.preset_delete(key=key)=={'FINISHED'};assert not hp.get(key);assert p.t2_name=='My T2'
# Corrupt library must never be overwritten by add-on.
hp.store_path().write_text('broken',encoding='utf-8');hp.refresh(force=True)
try:hp.save('New',hp.snapshot(p));raise AssertionError('overwrote corrupt file')
except ValueError:pass
assert hp.store_path().read_text()=='broken'
hp.store_path().unlink();hp.refresh(force=True)
# Verify all tool pages with actual scene and mock viewport region dimensions.
p.head_presets_open=False;p.active_tab='EDIT'
class Region: width=1440;height=900
r=Region()
expected={'BRUSH':'u1cs.brush_select','LASSO':'u1cs.lasso_paint','VOLUME':'u1cs.mark_volume_mask','SEGMENTS':'u1cs.edit_paint_segment','AREA':'u1cs.edit_area'}
for page,op in expected.items():
 p.edit_tool_tab=page;p.edit_segment_mode='REGION';ui._STATE['scroll']=0;widgets,card=ui._build_layout(ctx,r)
 actions=[]
 for w in widgets:
  if not w.get('act') or w['act'][0]!='op':continue
  name=w['act'][1][0]
  if name=='u1cs.choose_paint_tool':
   kwargs=w['act'][1][1]
   name={'BRUSH':'u1cs.brush_select','LASSO':'u1cs.lasso_paint','REGION':'u1cs.edit_paint_segment','AREA':'u1cs.edit_area'}.get(kwargs.get('tool'),name)
  actions.append(name)
 texts=[w.get('text','') for w in widgets]
 assert len([w for w in widgets if w['kind']=='edit_tab'])==7,(page,texts)
 # Volume mark disabled on ready painted object, inspect its text.
 if page!='VOLUME':assert op in actions,(page,actions)
 else:assert any('Назначить фигуру' in t for t in texts)
 for other in set(expected.values())-{op}:assert other not in actions,(page,other)
 assert all(w['rect'][2]>=0 for w in widgets)
 print('PAGE',page,'HEIGHT',card[3],'SCROLL',ui._STATE['over'])
p.edit_tool_tab='SEGMENTS';p.edit_segment_detail=True;p.edit_segment_mode='DETAIL'
widgets,_=ui._build_layout(ctx,r);assert any(w.get('text','').startswith('Выбрать деталь') for w in widgets)
p.head_presets_open=True;widgets,_=ui._build_layout(ctx,r);assert any(w.get('text')=='Применить к T1–T4' for w in widgets);assert not any(w['kind']=='edit_tab' for w in widgets)
print('PRESET CRUD, FULL JSON, MATERIALS, IMMUTABLE FACE IDS, CORRUPTION GUARD, NOTEBOOK PAGES PASS')
u.unregister();folder.cleanup()
