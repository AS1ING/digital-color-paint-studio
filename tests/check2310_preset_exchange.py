"""Portable preset JSON, merge policies, no scene mutation, and compact Setup."""
import os,sys,json,tempfile,copy
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,os.path.abspath(os.environ.get('DCPS_SRC','src')))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import head_presets as hp, smart_ui as ui, mesh_engine as m, i18n
u.register()
ctx=bpy.context;p=ctx.scene.u1cs_props
with tempfile.TemporaryDirectory() as td:
    root=Path(td);hp.store_path=lambda:root/'storage'/'head_presets.json'
    hp.refresh(force=True)
    for i in range(1,5):
        p.set_slot(i,color=(.1*i,.05,.2),name=f'Пластик {i}',type='PLA',enabled=i!=4,
            locked=i==2,role='SUPPORT' if i==4 else 'ACCENT',nozzle_c=210+i,bed_c=60+i,
            profile=f'Custom {i}',profile_json=json.dumps({'name':f'Пластик {i}','type':'filament','temperature':[210+i]},ensure_ascii=False))
    one=hp.save('Чёрный медь серебро красный',hp.snapshot(p))
    different=copy.deepcopy(one['slots']);different[0]['color']=[.9,.05,.1]
    two=hp.save('Other',different)
    library=hp.store_path().read_bytes()
    single=root/'one.json';whole=root/'all.json'
    assert hp.export_exchange(single,one['id'])==1
    assert hp.export_exchange(whole,whole_library=True)==2
    assert hp._read_exchange(single,single=True)[0]['slots']==one['slots']
    assert [r['slots'] for r in hp._read_exchange(whole)]==[one['slots'],two['slots']]
    assert hp.store_path().read_bytes()==library
    try:hp.export_exchange(single,two['id'])
    except FileExistsError:pass
    else:raise AssertionError('export overwrote file')
    assert hp._read_exchange(single)[0]['id']==one['id']
    # Existing painted model and active scene settings cannot change on import;
    # even with automatic apply-on-selection enabled.
    obj=ctx.active_object;assert bpy.ops.u1cs.paint_object()=={'FINISHED'}
    obj=ctx.active_object;before=hp.snapshot(p);heads=m.read_mesh_toolheads(obj).copy();nf=len(obj.data.polygons)
    active=p.head_preset_id;p.head_preset_auto_apply=True
    assert bpy.ops.u1cs.preset_import(filepath=str(single),whole_library=False,conflict='SKIP')=={'FINISHED'}
    assert hp.store_path().read_bytes()==library
    r=hp.import_exchange(single,True,'COPY')
    assert r['added']==r['renamed']==1 and r['backup'].read_bytes()==library
    copied=hp.get(r['keys'][0]);assert copied['id']!=one['id'] and copied['name'].endswith('(2)') and copied['slots']==one['slots']
    old=hp.store_path().read_bytes()
    raw=json.loads(single.read_text());raw['presets'][0]['slots']=different
    updated=root/'update.json';updated.write_text(json.dumps(raw))
    r=hp.import_exchange(updated,True,'REPLACE')
    assert r['replaced']==1 and r['backup'].read_bytes()==old and hp.get(one['id'])['slots']==different
    assert hp.get(two['id'])['slots']==different
    assert hp.get(copied['id'])['slots']==one['slots']
    assert hp.snapshot(p)==before and p.head_preset_id==active and len(obj.data.polygons)==nf and np.array_equal(m.read_mesh_toolheads(obj),heads)
    # Foreign ID collision must not overwrite an unrelated local name.
    raw['presets'][0]['name']='Foreign name'
    foreign=root/'foreign.json';foreign.write_text(json.dumps(raw))
    r=hp.import_exchange(foreign,True,'REPLACE')
    assert r['added']==1 and r['keys'][0]!=one['id'] and hp.get(one['id'])['name']==one['name']
    # Factory export creates a user ID; replacing factory same-name creates a copy.
    builtin=hp.entries()[-1];factory=root/'factory.json'
    hp.export_exchange(factory,builtin['id'])
    r=hp.import_exchange(factory,True,'REPLACE')
    assert r['added']==1 and r['renamed']==1 and hp.get(builtin['id'])['builtin']
    # Merge a legacy-style library; unchanged existing rows preserved,
    # unrelated rows added, one backup for the entire transaction.
    old=hp.store_path().read_bytes();r=hp.import_exchange(whole,False,'SKIP')
    assert r['skipped']==2 and r['added']==0 and r['backup'] is None and hp.store_path().read_bytes()==old
    try:hp.import_exchange(whole,True,'SKIP')
    except ValueError:pass
    else:raise AssertionError('single import accepted multiple')
    raw=json.loads(whole.read_text());raw['presets'][0]['name']='New from library';raw['presets'][0]['id']='user:new'
    raw['presets'][1]['slots'][0]['role']='INVALID'
    invalid=root/'invalid.json';invalid.write_text(json.dumps(raw))
    try:hp.import_exchange(invalid,False,'REPLACE')
    except ValueError:pass
    else:raise AssertionError('malformed import accepted')
    assert hp.store_path().read_bytes()==old
    raw['presets'][1]['slots'][0]['role']=two['slots'][0]['role'];invalid.write_text(json.dumps(raw))
    r=hp.import_exchange(invalid,False,'SKIP')
    assert r['added']==1 and r['skipped']==1 and r['backup'].read_bytes()==old
    # Export/import operator routes, including no scene application.
    opfile=root/'operator.json'
    assert bpy.ops.u1cs.preset_export(filepath=str(opfile),whole_library=False,key=one['id'])=={'FINISHED'}
    assert bpy.ops.u1cs.preset_import(filepath=str(opfile),whole_library=False,conflict='COPY')=={'FINISHED'}
    assert hp.snapshot(p)==before and p.head_preset_id==active
    print('PASS single/full roundtrip, roles/colors/embedded JSON, skip/copy/replace, backup, legacy library, foreign IDs, factory safety, invalid rejection, no overwrite/no scene changes')
    # Both UI routes expose file transfer, and deferred native file selection
    # avoids the old overlay intercepting file browser clicks.
    assert {'u1cs.preset_export','u1cs.preset_import'}<=ui._FILESELECT_OPS
    class Region:width=1440;height=1000
    p.active_tab='PREP';p.head_presets_open=True
    widgets,_=ui._build_layout(ctx,Region())
    for name in ('Экспорт выбранного пресета','Импорт пресета','Экспорт всех пресетов','Импорт библиотеки','Открыть папку пресетов'):
        assert any(w.get('text')==name and w.get('act') for w in widgets),name
    p.head_presets_open=False;p.prep_print_open=False
    def layout():return ui._build_layout(ctx,Region())[0]
    widgets=layout()
    assert any(w.get('text')=='Импорт настроек принтера из проекта 3MF' and w['act'][1][1]['load_geometry'] is False for w in widgets)
    def prop_present(ws,prop):return any(w.get('act',('',))[0] in ('enum','prop','dropdown','slide','type') and w['act'][1][1]==prop for w in ws)
    assert not prop_present(widgets,'nozzle_diameter')
    p.prep_print_open=True;widgets=layout();assert prop_present(widgets,'nozzle_diameter') and prop_present(widgets,'line_width_mm')
    for tab in ('PREP','SEG','EDIT','EXPORT'):
        p.active_tab=tab;widgets=layout();assert sum(w['kind']=='swatch_tile' for w in widgets)>=4
        ids=[w['act'][1][0] for w in widgets if w.get('act',('',))[0]=='op']
        assert ('u1cs.import_filament' in ids)==(tab=='PREP')
        assert ('u1cs.paint_pie' in ids)==(tab=='PREP')
    assert i18n.english('Экспорт выбранного пресета')=='Export selected preset'
    assert i18n.english('Импорт настроек принтера из проекта 3MF')=='Import printer settings from 3MF project'
    print('PASS compact Setup, shared palette, preset transfer routes, localized labels')
u.unregister()
