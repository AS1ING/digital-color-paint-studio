"""Hybrid contour state, actual modal event routing with mocked viewport, and Fill rename."""
import os,sys,types
from unittest.mock import patch
sys.path.insert(0,os.path.abspath(os.environ.get('DCPS_SRC','src')))
import bpy,numpy as np
import u1_color_audit as u
from u1_color_audit import detail_lasso as dl, quick_paint as q, lasso_paint as l, i18n, history, smart_ui
N=types.SimpleNamespace
u.register()
p=bpy.context.scene.u1cs_props
assert p.detail_contour_mode=='HYBRID'
assert p.bl_rna.properties['edit_tool_tab'].enum_items['SEGMENTS'].name=='Fill'
assert p.bl_rna.properties['edit_view_mode'].enum_items['SEGMENTS'].name==i18n.english('Сегменты (Радуга)')
assert i18n.english('Заливка')=='Fill' and i18n.english('Сегменты')=='Segments'
# No added points on mere hover; jitter does not become a freehand stroke.
c=dl.DetailContour();c.move((50,50));assert not c.active
c.begin((10,10));c.move((12,11));assert not c.end((12,11))
assert c.points==[(10,10)]
c.move((80,10));assert c.points==[(10,10)]
c.begin((80,10));c.end((80,10))
c.begin((95,15));c.move((100,25));c.move((105,40));c.end((100,55))
assert c.points==[(10,10),(80,10),(95,15),(100,25),(105,40),(100,55)]
c.begin((20,65));c.end((20,65));assert c.valid()
c.undo();assert c.points[-1]==(100,55)
c.undo();assert c.points==[(10,10),(80,10)] and not c.valid()
c.begin((80,70));c.end((80,70));assert c.valid()
c.begin((11,11));assert c.end((11,11)) and len(c.points)==3
# Coalesced mouse movement and outside release are well-defined.
d=dl.DetailContour();d.begin((0,0));d.end((20,10));assert d.points==[(0,0),(20,10)]
d.begin((40,10));d.move((50,20));d.end((900,100),False);assert d.points[-1]==(50,20)
d.undo();assert d.points==[(0,0),(20,10)]

# Drive the real _event and _close_contour handlers. Mock geometry projection,
# status and material commit; original geometry is tested in check237/check238.
ids=np.array([0,1,2],np.int32)
scope=N(n=3,ids=ids,select=lambda *a:ids[:2],boundary_offset=lambda *a:N(selection=lambda mm:ids if mm>0 else ids[:1]))
view=N(candidates=lambda *a:ids,sample=lambda xy:1)
area=N(tag_redraw=lambda:None)
obj=N(data=N(as_pointer=lambda:1,polygons=[0,1,2]),matrix_world=1)
ctx=N(active_object=obj,area=area,mode='OBJECT',window=N(cursor_set=lambda *a:None),scene=N(u1cs_props=p))
def make(mode):
    op=N(_generation=history.generation,_obj=obj,_area=area,_key=1,_matrix=1,_reg=N(x=0,y=0),_graph=N(n=3,centers=np.zeros((3,3)),scope=lambda *a:scope),
         _scope=None,_base=dl.EMPTY,_selected=dl.EMPTY,_field=None,_offset=0.,_contour=dl.DetailContour(),_outline=[],_contour_mode=mode,
         _msg='',_pos=[],_neg=[],_history=[],_target=2,_sens=75.,_fill=75.,_step=.05,_auto=True,_color=False,_xray=False,_walls=True)
    for name in ('_event','_close_contour','_point','_fit','_apply_offset','_wheel','_remember_fit','_undo_step','_reset'):
        setattr(op,name,types.MethodType(getattr(dl.U1CS_OT_detail_lasso,name),op))
    op._view=lambda *a:view;op._refresh=lambda *a:None;op.report=lambda *a:None;op.cancel=lambda *a:None
    return op
def ev(op,key,xy=(25,25),value='PRESS',**kw):
    event=N(type=key,value=value,mouse_x=xy[0],mouse_y=xy[1],ctrl=False,alt=False,shift=False,oskey=False,is_repeat=False)
    vars(event).update(kw);return op._event(ctx,event)
def click(op,xy):
    ev(op,'LEFTMOUSE',xy);ev(op,'LEFTMOUSE',xy,'RELEASE')
def stroke(op,start,*points):
    ev(op,'LEFTMOUSE',start)
    for point in points:ev(op,'MOUSEMOVE',point,'NOTHING')
    ev(op,'LEFTMOUSE',points[-1],'RELEASE')
from u1_color_audit import operators
with patch.object(q,'_view_bounds',return_value=(0,500,0,500)),patch.object(dl,'view_surface',return_value=(np.ones(3,bool),np.ones(3),np.zeros(3))),patch.object(l,'_commit',return_value=3) as commit,patch.object(operators,'_notify_ui'):
    op=make('HYBRID')
    assert ev(op,'WHEELUPMOUSE')=={'PASS_THROUGH'}
    click(op,(10,10));click(op,(80,10))
    assert ev(op,'WHEELUPMOUSE')=={'RUNNING_MODAL'} and op._scope is None
    ev(op,'RET');assert op._scope is None and op._msg
    stroke(op,(90,20),(98,40),(95,60))
    click(op,(20,70))
    assert op._scope is None and not commit.called
    ev(op,'BACK_SPACE');assert op._contour.points[-1]==(95,60)
    click(op,(20,70))
    ev(op,'RET');assert op._scope is scope and not commit.called and len(op._outline)>=3
    click(op,(40,40));assert op._pos==[1] and np.array_equal(op._selected,ids[:2])
    ev(op,'WHEELUPMOUSE');assert np.array_equal(op._selected,ids)
    ev(op,'WHEELDOWNMOUSE');assert np.array_equal(op._selected,ids[:2])
    ev(op,'WHEELUPMOUSE');assert ev(op,'RET')=={'FINISHED'}
    assert commit.call_count==1 and np.array_equal(commit.call_args.args[2],ids)
    # Click-first-point closure does not also create a seed.
    op=make('HYBRID');click(op,(10,10));click(op,(80,10));click(op,(80,70));click(op,(11,11))
    assert op._scope is scope and not op._pos
    ev(op,'R');assert op._scope is None and not op._contour.active
    # Original one-stroke behavior still closes on mouse release.
    op=make('FREE');stroke(op,(10,10),(80,10),(80,70),(20,70))
    assert op._scope is scope and not op._pos and commit.call_count==1
    # Cancel an unfinished contour without a material assignment.
    op=make('HYBRID');click(op,(10,10));assert ev(op,'ESC')=={'CANCELLED'} and commit.call_count==1

p.active_tab='EDIT';p.edit_tool_tab='SEGMENTS'
region=N(width=1440,height=1000)
items,_=smart_ui._build_layout(bpy.context,region)
rail=next(i for i in items if i['kind']=='edit_tab' and i['act'][1][-1]=='SEGMENTS')
assert rail['text']=='Заливка'
assert any(i.get('text')=='ЗАЛИВКА ОБЛАСТЕЙ' for i in items)
p.edit_tool_tab='LASSO';p.edit_lasso_mode='DETAIL'
items,_=smart_ui._build_layout(bpy.context,region)
modes=[i for i in items if i.get('act',('',))[0]=='enum' and i['act'][1][1]=='detail_contour_mode']
assert {i['act'][1][-1] for i in modes}=={'HYBRID','FREE'}
u.unregister()
print('PASS mixed contour clicks/drags, jitter, hover, undo, click-close and Enter, navigation lock, seed routing, offset wheel, commit/cancel, legacy freehand and Fill UI')
