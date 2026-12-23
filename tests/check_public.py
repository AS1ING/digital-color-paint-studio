"""Public-build regression tests. Run only on a factory-startup headless instance."""
import os,sys,zipfile,tempfile,threading,xml.etree.ElementTree as ET
sys.path.insert(0,os.path.abspath(os.environ.get("DCPS_SRC","src")))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import (mesh_engine as m,operators as op,quick_paint as q,
 export_3mf_u1 as ex,paint_import as pi,slicer_import as si,progress_state as ps,
 archive_guard as guard,atomic_io as ai,smart_ui as ui)
u.register()
ctx=bpy.context;p=ctx.scene.u1cs_props
ctx.scene.unit_settings.scale_length=.001
raw=ctx.active_object;p.edit_active_toolhead="1"
assert bpy.ops.u1cs.paint_object()=={'FINISHED'}
obj=ctx.active_object;assert obj!=raw and raw.hide_get()
tools=m.read_mesh_toolheads(obj);tools[:3]=2
m.write_mesh_toolheads(obj,tools,p,ctx)
slots=op._collect_slots_info(p)
assert hasattr(p,'part_prompt') == (os.environ.get('DCPS_EDITION','local-ai') == 'local-ai')
heads=[s['idx'] for s in slots if s['enabled']]
def assert_rejected(fn,exceptions=(ValueError,OSError)):
    try:fn()
    except exceptions:return
    raise AssertionError('unsafe operation accepted')
with tempfile.TemporaryDirectory() as td:
    for mode,target in (
       ("UNIVERSAL_3MF","SNAPMAKER"),
       ("SNAPMAKER_PAINT","SNAPMAKER"),("SNAPMAKER_PAINT","ORCA254")):
        path=os.path.join(td,mode+target+".3mf")
        p.export_slicer=target
        e=ex.extract_evaluated_triangles_mm([obj],ctx)
        ex.write_snapmaker_u1_3mf(e,slots,path,printer_cfg=op._collect_printer_cfg(p),export_mode=mode,save_spool_txt=False)
        old=open(path,'rb').read()
        with zipfile.ZipFile(path) as z:
            assert z.testzip() is None
            xml=z.read('3D/3dmodel.model')
            assert b'name="Designer"' not in xml
            assert b'Digital Color Paint Studio' in xml
            assert 'Metadata/project_settings.config' not in z.namelist()
        data=si.parse_slicer_3mf(path)
        # Import using the saved palette and original face/part assignments.
        rec=pi.read_geometry(path,data['slots'])
        assert sum(len(r['faces']) for r in rec)==12
        assert set(np.concatenate([r['tools'] for r in rec]))=={1,2}
        assert_rejected(lambda:ex.write_snapmaker_u1_3mf(ex.extract_evaluated_triangles_mm([obj],ctx),slots,path,printer_cfg=op._collect_printer_cfg(p),export_mode=mode,save_spool_txt=False))
        assert old==open(path,'rb').read()
        print('PASS export/roundtrip/metadata/nonoverwrite',mode,target,flush=True)
    for name,entries in [
       ('unsafe-path',[('../bad','evil')]),
       ('duplicate',[('3D/a.model','x'),('3d/A.MODEL','y')]),
       ('dtd',[('_rels/.rels','<!DOCTYPE r [<!ENTITY x "x">]><r>&x;</r>')]),
    ]:
        path=os.path.join(td,name+'.3mf')
        with zipfile.ZipFile(path,'w') as z:
            for n,v in entries:z.writestr(n,v)
        assert_rejected(lambda:pi.read_geometry(path,data['slots']))
    print('PASS unsafe archive path, duplicate entries and DTD rejected',flush=True)
    path=os.path.join(td,'limit.3mf')
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:z.writestr('metadata/project_settings.config',b'x'*(guard.MAX_CONFIG+1))
    assert_rejected(lambda:si.parse_slicer_3mf(path))
    print('PASS oversized config rejected',flush=True)
    path=os.path.join(td,'failed.3mf')
    try:
        with ai.output_file(path) as tmp:
            with open(tmp,'wb') as f:f.write(b'partial')
            raise RuntimeError('simulated failure')
    except RuntimeError:pass
    assert not os.path.exists(path) and not any(x.startswith('.dcps-') for x in os.listdir(td))
    print('PASS failed write cleanup',flush=True)
    # Cancel old token, detach it, then start replacement. Worker must see
    # its own cancellation and not touch the new job's progress state.
    a=ps.start_progress('old'); launched=threading.Event();resume=threading.Event();results=[]
    def worker():
        ps.bind(a);launched.set();resume.wait(2)
        results.append(ps.is_cancelled());ps.update_progress(.99,'old worker');ps.unbind()
    t=threading.Thread(target=worker);t.start();assert launched.wait(2)
    ps.request_cancel(a);ps.stop_progress(a);b=ps.start_progress('new')
    resume.set();t.join(2)
    assert results==[True] and ps.current(b) and ps.PROGRESS['stage']!='old worker'
    assert ps.stop_progress(a)==False and ps.current(b)
    ps.stop_progress(b)
    print('PASS cancellation token isolation',flush=True)
u.unregister();u.register();u.unregister()
print('PASS register/disable/register',flush=True)
