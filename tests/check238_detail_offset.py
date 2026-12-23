"""Wheel offset regressions, physical steps, undo, hard geometric limits."""
import os,sys,types
sys.path.insert(0,os.path.abspath(os.environ.get('DCPS_SRC','src')))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import detail_geometry as dg, detail_lasso as dl, i18n

u.register()
# Local dual graph in physical mm. One strip and an entirely disconnected shell.
scope=types.SimpleNamespace(
    ids=np.array([2,7,9,13,16,20,30,40,50],np.int32), n=9,
    a=np.array([0,1,2,3,4,6],np.int32), b=np.array([1,2,3,4,5,7],np.int32),
    distance=np.array([.10,.10,.10,.10,.10,.10],np.float32),
    outer_index=np.array([0,5],np.int32), outer_distance=np.array([.05,.05]))
base=np.array([7,9,13],np.int32)
neg=[16]
scope.boundary_offset=lambda selected,negative:dg.BoundaryOffset(scope,selected,negative)
scope.select=lambda *args:base.copy()
field=scope.boundary_offset(base,neg)
assert np.array_equal(field.selection(0),base)
assert np.array_equal(field.selection(.049),base)
assert np.array_equal(field.selection(.05),[2,7,9,13])
assert np.array_equal(field.selection(.5),[2,7,9,13]) # blocked 16 stops reach to 20
assert np.array_equal(field.selection(-.05),[9])
assert not len(field.selection(-.151))
assert np.array_equal(field.selection(0),base)
assert np.array_equal(field.selection(.05),[2,7,9,13]) # cache survives reversals
assert not np.any(np.isin(field.selection(20),[16,20,30,40,50]))
# Outer contour is a real shrink boundary even if the whole candidate strip
# has been selected; no growth to a different shell.
all_strip=scope.ids[:6]
field2=scope.boundary_offset(all_strip,[])
assert np.array_equal(field2.selection(-.05),scope.ids[1:5])
assert np.array_equal(field2.selection(20),all_strip)
# Empty masks remain empty and a disconnected isolated face cannot be reached.
assert not len(scope.boundary_offset([],[]).selection(1))
# Simulate wheel handlers without a GPU/window; real modal drawing is a
# separate manual test. Ensure both offset directions and sensitivity/coverage
# modifiers are independent and undo is chronological.
op=types.SimpleNamespace(_base=base.copy(),_selected=base.copy(),_field=None,_offset=0.,_scope=scope,
                         _negative=neg,_pos=[9],_neg=neg.copy(),_sens=75.,_fill=75.,_step=.05,
                         _auto=True,_color=False,_history=[],_msg='')
for name in ['_wheel','_apply_offset','_remember_fit','_undo_step','_fit','_reset']:
    setattr(op,name,types.MethodType(getattr(dl.U1CS_OT_detail_lasso,name),op))
def event(up=True,ctrl=False,alt=False):
    return types.SimpleNamespace(type='WHEELUPMOUSE' if up else 'WHEELDOWNMOUSE',ctrl=ctrl,alt=alt)
op._wheel(event())
assert op._offset==.05 and op._sens==75 and op._fill==75
assert np.array_equal(op._selected,[2,7,9,13])
op._wheel(event(False))
assert op._offset==0 and np.array_equal(op._selected,base)
op._wheel(event(False))
assert op._offset==-.05 and np.array_equal(op._selected,[9])
op._undo_step()
assert op._offset==0 and np.array_equal(op._selected,base)
op._wheel(event(ctrl=True))
assert op._fill==80 and op._sens==75 and op._offset==0
op._wheel(event(alt=True))
assert op._sens==80 and op._fill==80 and op._offset==0
op._undo_step();assert op._sens==75 and op._fill==80
op._undo_step();assert op._fill==75
op._wheel(event(False));op._wheel(event(False));op._wheel(event(False));op._wheel(event(False))
assert not len(op._selected)
op._wheel(event());op._wheel(event());op._wheel(event());op._wheel(event())
assert op._offset==0 and np.array_equal(op._selected,base)
assert bpy.context.scene.u1cs_props.detail_step_mm>.049
assert i18n.english('Шаг границы детали')=='Detail boundary step'
assert i18n.english('Изменить уже окрашенный сегмент')=='Adjust painted segment'
u.unregister()
print('PASS physical offset, monotonic signed preview, reversible zero, blocked background, hard scope, independent shell, empty/restore, wheel modifiers and undo')
