"""Regression: selecting saved head presets, nozzle mismatch, and exact IDs."""
import os,sys,json,tempfile
from pathlib import Path
sys.path.insert(0,os.path.abspath(os.environ.get("DCPS_SRC","src")))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import head_presets as hp, smart_ui as ui, mesh_engine as m, filament_profiles as fp, presets
u.register()
ctx=bpy.context;p=ctx.scene.u1cs_props
with tempfile.TemporaryDirectory() as td:
    hp.store_path=lambda:Path(td)/'head_presets.json'
    hp.refresh(force=True)
    # A preset originally saved with a 0.2 mm nozzle must be usable for paint
    # on a freshly opened scene whose nozzle defaults to 0.4 mm.
    p.nozzle_diameter='0.2'
    for i,c in enumerate(((.04,.03,.02),(.6,.22,.07),(.65,.65,.65),(.8,.02,.03)),1):
        p.set_slot(i,color=c,name=f'User filament {i}',enabled=True,type='PLA',role='ACCENT',
                   nozzle_c=214+i,bed_c=61,profile=f'User profile {i}',
                   profile_json=json.dumps({'name':f'PLA {i}','type':'filament','compatible_printers':['Snapmaker U1 0.2 nozzle'],'filament_type':['PLA']}))
    r=hp.save('Чёрный медь серебро красный',hp.snapshot(p))
    before_file=hp.store_path().read_bytes()
    # User's screenshot: raw unpainted source and stock palette active.
    p.nozzle_diameter='0.4'
    assert bpy.ops.u1cs.preset_toggle()=={'FINISHED'}
    builtin=hp.entries()[-1]
    assert bpy.ops.u1cs.preset_select(key=builtin['id'])=={'FINISHED'}
    assert p.head_preset_id==builtin['id']
    assert p.head_preset_auto_apply
    dd={'owner':p,'prop':'head_preset_choice'}
    assert ui._commit_dropdown_choice(ctx,dd,r['id'])=={'FINISHED'}
    assert hp.matches(p,r) and p.head_preset_id==r['id']
    assert p.head_preset_choice==r['id'] and p.nozzle_diameter=='0.4'
    assert hp.store_path().read_bytes()==before_file
    warn=hp.nozzle_warning(hp.snapshot(p),p.nozzle_diameter)
    assert 'T1, T2, T3, T4' in warn and '0.2' in warn
    assert ui._STATE['note'][2]=='WARN'
    # Existing print guard remains strict.
    try:fp.validate_sizes(hp.snapshot(p),{1,2,3,4},p.nozzle_diameter)
    except ValueError:pass
    else:raise AssertionError('export compatibility guard lost')
    p.nozzle_diameter='0.2'
    fp.validate_sizes(hp.snapshot(p),{1,2,3,4},p.nozzle_diameter)
    assert not hp.nozzle_warning(hp.snapshot(p),p.nozzle_diameter)
    print('PASS: dropdown applies previously saved 0.2 preset on a 0.4 scene, preserves JSON, warns, never changes nozzle')
    # Existing painted mesh must keep assignments and topology.
    p.head_presets_open=False
    assert bpy.ops.u1cs.paint_object()=={'FINISHED'}
    obj=ctx.active_object
    old_tools=m.read_mesh_toolheads(obj).copy()
    old_labels=m.read_mesh_segments(obj)[0].copy()
    faces=len(obj.data.polygons)
    p.head_presets_open=True
    p.head_preset_auto_apply=False
    assert ui._commit_dropdown_choice(ctx,dd,builtin['id'])=={'FINISHED'}
    assert p.head_preset_choice==builtin['id'] and p.head_preset_id==r['id'] and hp.matches(p,r)
    assert bpy.ops.u1cs.preset_apply(key=builtin['id'])=={'FINISHED'}
    assert hp.matches(p,builtin)
    assert bpy.ops.u1cs.preset_apply(key=r['id'])=={'FINISHED'}
    assert hp.matches(p,r) and len(obj.data.polygons)==faces
    assert np.array_equal(old_tools,m.read_mesh_toolheads(obj))
    assert np.array_equal(old_labels,m.read_mesh_segments(obj)[0])
    assert hp.store_path().read_bytes()==before_file
    assert bpy.ops.u1cs.preset_apply(key='user:missing')=={'CANCELLED'}
    assert p.head_preset_id==r['id'] and hp.matches(p,r)
    assert ui._STATE['note'][2]=='ERROR'
    class Region:width=1440;height=900
    widgets,_=ui._build_layout(ctx,Region())
    assert any(w.get('text')=='Применять при выборе' for w in widgets)
    assert any(w.get('text')=='Применить к T1–T4' for w in widgets)
    print('PASS: manual preview mode, exact-ID apply, missing-ID rejection, unchanged face assignments, library bytes, and UI')
u.unregister()
