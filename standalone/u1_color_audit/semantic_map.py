# SPDX-License-Identifier: GPL-3.0-or-later
"""Persistent semantic regions independent of printing partitions and heads."""
import bpy, json, numpy as np
from pathlib import Path
from bpy_extras.io_utils import ExportHelper
from bpy_extras import view3d_utils
from bpy.props import IntProperty,StringProperty,BoolProperty,EnumProperty
from .i18n import tr,english,items
from . import mesh_engine as m, quick_paint as q, lasso_paint as l, region_edit, semantic_core as core
from .part_geometry import PartMesh
ATTR='dcps_semantic_id'; META='dcps_semantic_regions'
MAX_OBJECTS=500
_STATS={}
def attr(obj):
 if not obj or obj.type!='MESH':return None
 a=obj.data.attributes.get(ATTR)
 return a if a and a.domain=='FACE' and a.data_type=='INT' and len(a.data)==len(obj.data.polygons) else None
def labels(obj):
 a=attr(obj)
 if not a:raise ValueError('Нет семантической карты')
 return l._get(a.data,'value')
def records(obj):
 if not attr(obj):return {}
 try:
  raw=json.loads(obj.data.get(META,'{}'))
  if not isinstance(raw,dict):return {}
  out={}
  for k,v in raw.items():
   sid=int(k)
   if isinstance(v,list): # version used by prior painted models: [name, tool-index]
    out[sid]=dict(name=str(v[0]),parent=None,group=False,locked=False)
   elif isinstance(v,dict):
    out[sid]=dict(name=str(v.get('name',sid)),parent=v.get('parent'),group=bool(v.get('group')),locked=bool(v.get('locked')),en=str(v.get('en','')))
  return out
 except (ValueError,TypeError,IndexError):return {}
def has(obj):return bool(attr(obj) and records(obj))
def next_id(rec):return max([0]+list(rec))+1
def descendants(rec,sid):
 ids={sid}
 for _ in range(len(rec)):
  new={k for k,r in rec.items() if r.get('parent') in ids}
  if new<=ids:break
  ids|=new
 return ids
def tree(rec):
 # stable hierarchies; malformed parents are displayed at root, cycles do not recurse forever.
 seen=set();out=[]
 def walk(s,level):
  if s in seen:return
  seen.add(s);out.append((s,rec[s],level))
  for k in sorted(rec):
   if rec[k].get('parent')==s:walk(k,min(level+1,4))
 for s in sorted(rec):
  if rec[s].get('parent') not in rec:walk(s,0)
 for s in sorted(rec):walk(s,0)
 return out
def visible_rows(obj):
 rec=records(obj);selected=int(obj.get('dcps_semantic_active',-2))
 hidden=set()
 collapsed=set(_json_list(obj,'dcps_semantic_collapsed'))
 for sid in collapsed:hidden|=descendants(rec,sid)-{sid}
 return [(sid,r,d) for sid,r,d in tree(rec) if sid not in hidden],selected
def _json_list(obj,key):
 try:return [int(i) for i in json.loads(obj.get(key,'[]'))]
 except (TypeError,ValueError):return []
def set_list(obj,key,value):obj[key]=json.dumps(sorted(set(value)))
def active(obj):
 rec=records(obj);sid=int(obj.get('dcps_semantic_active',-2))
 return sid if sid in rec else next((k for k,r in rec.items() if k>=0 and not r.get('group')),next(iter(rec),-2))
def selection(obj,rec=None):
 rec=records(obj) if rec is None else rec
 return np.isin(labels(obj),list(descendants(rec,active(obj))))
def display_name(r):
 from .i18n import language
 return (r.get('en') or r['name']) if language()=='EN' else r['name']
def store(obj,lab,rec):
 lab=np.asarray(lab,np.int32)
 if len(lab)!=len(obj.data.polygons) or not set(np.unique(lab)).issubset(rec):raise ValueError('Invalid semantic map')
 a=attr(obj)
 if a is None:
  old=obj.data.attributes.get(ATTR)
  if old is not None:obj.data.attributes.remove(old)
  a=obj.data.attributes.new(ATTR,'INT','FACE')
 a.data.foreach_set('value',lab)
 obj.data[META]=json.dumps(rec,ensure_ascii=False,separators=(',',':'))
 obj.data['dcps_semantic_revision']=int(obj.data.get('dcps_semantic_revision',0))+1
 obj.data.update();_STATS.clear()
def metadata(obj,rec):
 obj.data[META]=json.dumps(rec,ensure_ascii=False,separators=(',',':'))
 obj.data['dcps_semantic_revision']=int(obj.data.get('dcps_semantic_revision',0))+1
 _STATS.clear()
def guard(obj,old,new):
 rec=records(obj)
 locked=set()
 for k,r in rec.items():
  if r.get('locked'):locked|=descendants(rec,k)
 if locked and np.any((np.asarray(old)!=np.asarray(new))&np.isin(labels(obj),list(locked))):
  raise ValueError('Смысловой объект заблокирован')
def plan_paint(obj,touched,p):
 if not p.semantic_edit_with_paint or not has(obj):return None
 rec=records(obj);sid=int(obj.get('dcps_semantic_active',-2))
 if sid not in rec or rec[sid].get('group') or sid<0:raise ValueError('Выберите отдельный смысловой объект для уточнения карты')
 old=labels(obj);changed=np.asarray(touched,bool)&(old!=sid)
 if not changed.any():return None
 locked=set()
 for k,r in rec.items():
  if r.get('locked'):locked|=descendants(rec,k)
 if sid in locked or np.any(changed&np.isin(old,list(locked))):raise ValueError('Смысловой объект заблокирован')
 new=old.copy();new[changed]=sid
 return old,new,obj.data.get('dcps_semantic_revision')

def stats(obj):
 if not has(obj):return {}
 # Only recompute after committed paint or semantic metadata changes; no per-frame mesh scan.
 key=(obj.data.as_pointer(),len(obj.data.polygons),int(obj.data.get('dcps_semantic_revision',0)),int(obj.get('u1cs_seam_stamp',0)))
 if key in _STATS:return _STATS[key]
 lab=labels(obj);t=m.read_mesh_toolheads(obj);u,ix=np.unique(lab,return_inverse=True)
 counts=np.bincount(ix*4+t-1,minlength=len(u)*4).reshape(-1,4)
 rec=records(obj);result={}
 for sid,r in rec.items():
  ids=descendants(rec,sid)
  c=counts[np.isin(u,list(ids))].sum(0)
  hs=np.flatnonzero(c)+1
  result[sid]=(int(c.sum()),'T'+str(hs[0]) if len(hs)==1 else (' / '.join('T'+str(i) for i in hs) if len(hs) else '—'))
 if len(_STATS)>8:_STATS.clear()
 _STATS[key]=result;return result
def face_colors(obj,dim=False,highlight=True):
 lab=labels(obj);u,ix=np.unique(lab,return_inverse=True)
 pal=np.asarray([core.color(int(s)) for s in u],np.float32)
 if highlight:
  sel=descendants(records(obj),active(obj));chosen=np.isin(u,list(sel))
  if chosen.any():
   if dim:pal[~chosen,:3]*=.12
   else:pal[chosen,:3]=pal[chosen,:3]*.45+.55
 return pal[ix]
def view(obj,p,ctx=None):
 if not has(obj):return False
 me=obj.data
 rgba=face_colors(obj,bool(p.semantic_dim),True)
 a=me.color_attributes.get(m.SEG_COL_ATTR)
 if a is None or a.domain!='CORNER':
  if a is not None:me.color_attributes.remove(a)
  a=me.color_attributes.new(m.SEG_COL_ATTR,'BYTE_COLOR','CORNER')
 totals=l._get(me.polygons,'loop_total')
 a.data.foreach_set('color',np.repeat(rgba,totals,axis=0).ravel())
 me.color_attributes.active_color=a
 me.polygons.foreach_set('material_index',np.full(len(me.polygons),4,np.int32))
 me.update();m.set_viewport_shading(ctx,True);return True
def show(ctx,obj):
 p=ctx.scene.u1cs_props;p.active_tab='EDIT';p.edit_tool_tab='OBJECTS'
 if p.edit_view_mode!='SEMANTIC':p.edit_view_mode='SEMANTIC'
 else:m.apply_mesh_view_mode(obj,p,ctx)
def make_record(name,parent=None,group=False,en=''):
 return dict(name=name,parent=parent,group=group,locked=False,en=en)
def build_regions(part,classes,catalog,minimum):
 """Components inside each class are independent instances; small uncertain
 components remain unclassified, not guessed as another object."""
 a,b=part.a,part.b;n=part.n
 conn=m._face_components(classes,a,b,n)
 _,dense=np.unique(conn,return_inverse=True)
 area=np.bincount(dense,weights=part.area)
 # choose first face per component
 first=np.full(len(area),n,np.int32);np.minimum.at(first,dense,np.arange(n,dtype=np.int32))
 cat=classes[first]
 valid=np.flatnonzero((cat>=0)&(area>=minimum))
 valid=valid[np.argsort(-area[valid],kind='stable')[:MAX_OBJECTS]]
 remap=np.full(len(area),-1,np.int32);rec={-1:make_record('Не определено',en='Unclassified')}
 root={};bycat={}
 for cls in sorted(set(cat[valid])):
  group,name,prompt=catalog[cls]
  if group not in root:
   gid=next_id(rec);root[group]=gid;rec[gid]=make_record(group,group=True,en=core.GROUP_EN.get(group,group))
  subset=valid[cat[valid]==cls]
  parent=root[group]
  if len(subset)>1:
   gid=next_id(rec);rec[gid]=make_record(name,parent,True,prompt);parent=gid
  for i,comp in enumerate(subset,1):
   sid=next_id(rec);suffix=f' {i}' if len(subset)>1 else ''
   rec[sid]=make_record(name+suffix,parent,False,prompt+suffix);remap[comp]=sid
 lab=remap[dense]
 return lab,rec
def from_partition(obj,part,partition,minimum):
 # Existing painting subdivisions are not semantic claims; users name them.
 u,ix=np.unique(partition,return_inverse=True);areas=np.bincount(ix,weights=part.area)
 order=np.argsort(-areas,kind='stable');valid=order[areas[order]>=minimum][:MAX_OBJECTS]
 remap=np.full(len(areas),-1,np.int32);rec={-1:make_record('Не определено',en='Unclassified')}
 for i,c in enumerate(valid,1):
  remap[c]=i;rec[i]=make_record(f'Деталь {i}',en=f'Part {i}')
 return remap[ix],rec
def prepare(ctx,source):
 if q.is_workable(source):return source
 if source.data.shape_keys or any(mod.show_viewport for mod in source.modifiers):raise ValueError('Сначала примените модификаторы или создайте рабочую копию')
 from .model_workflow import base_head
 return q.new_paint_copy(ctx,source,base_head(ctx.scene.u1cs_props),mode='AUTO')
def valid_context(ctx):
 obj=ctx.active_object
 return bool(q.ready(ctx) and q.idle(ctx) and obj.type=='MESH' and len(obj.data.polygons) and not obj.data.shape_keys and not any(mod.show_viewport for mod in obj.modifiers) and not obj.get('u1cs_solid_group') and not obj.data.get('u1_solid_joined'))
def current(ctx):
 obj=ctx.active_object
 if not valid_context(ctx) or not q.is_workable(obj) or not has(obj):raise ValueError('Выберите редактируемую модель с семантической картой')
 return obj
def assign(ctx,obj,mask,targets):
 old=m.read_mesh_toolheads(obj);tools=old.copy();tools[mask]=targets
 ids=labels(obj);prev,_=m.read_mesh_segments(obj);desired=prev.copy()
 _,sub=np.unique(ids[mask],return_inverse=True)
 desired[mask]=int(prev.max())+1+sub
 new,n,flags=region_edit.changed_partition(obj.data,prev,desired,tools,mask,l._seams(obj.data))
 l.commit_region_plan(ctx,obj,new,n,flags,tools,mask,semantic_update=False)
 _STATS.clear()
def auto_paint(ctx,obj):
 ids=labels(obj);t=m.read_mesh_toolheads(obj);a=m.compute_mesh_areas_mm2(obj,ctx.scene)
 known=ids>=0
 if not known.any():return
 rec=records(obj)
 locked=set()
 for k,r in rec.items():
  if r.get('locked'):locked|=descendants(rec,k)
 known&=~np.isin(ids,list(locked))
 if not known.any():return
 u,ix=np.unique(ids[known],return_inverse=True)
 totals=np.bincount(ix*4+t[known]-1,weights=a[known],minlength=len(u)*4)
 dominant=totals.reshape(-1,4).argmax(1)+1
 assign(ctx,obj,known,dominant[ix])
def apply_build(ctx,source,lab,rec,paint):
 obj=prepare(ctx,source)
 if len(lab)!=len(obj.data.polygons):raise ValueError('Изменилась топология')
 store(obj,lab,rec)
 obj['dcps_semantic_active']=-2
 set_list(obj,'dcps_semantic_marked',[]);set_list(obj,'dcps_semantic_collapsed',[])
 if paint:
  try:auto_paint(ctx,obj)
  except ValueError as exc:print('DCPS semantic paint:',exc)
 show(ctx,obj)
 return obj

def mirror_outliner(ctx,obj):
 """Optional read-only empty collection tree, not duplicate geometry.
 Never delete user contents or non-mirror collections."""
 rec=records(obj);st=stats(obj)
 old=[c for c in ctx.scene.collection.children if c.get('dcps_semantic_owner')==obj]
 # Replacing a user-modified mirror is unsafe; leave it and create a fresh tree.
 def safe(c):
  return not len(c.objects) and all(ch.get('dcps_semantic_mirror') and safe(ch) for ch in c.children)
 def remove(c):
  for ch in list(c.children):remove(ch)
  bpy.data.collections.remove(c)
 for c in old:
  if safe(c):remove(c)
 root=bpy.data.collections.new('АСЪ · '+obj.name+' · Objects')
 root['dcps_semantic_owner']=obj;root['dcps_semantic_mirror']=True
 ctx.scene.collection.children.link(root);root.hide_render=True
 made={}
 for sid,r,d in tree(rec):
  c=bpy.data.collections.new(display_name(r)+' · '+st.get(sid,(0,'—'))[1])
  c['dcps_semantic_mirror']=True;c['dcps_semantic_id']=sid
  made.get(r.get('parent'),root).children.link(c);made[sid]=c
 return root

def refine_existing(ctx,obj,newlab,newrec,paint):
 old=labels(obj);rec=records(obj);sid=active(obj)
 inside=np.isin(old,list(descendants(rec,sid)))
 if not inside.any():raise ValueError('Нет граней объекта')
 for k,r in rec.items():
  if r.get('locked') and np.any(inside&np.isin(old,list(descendants(rec,k)))):raise ValueError('Смысловой объект заблокирован')
 used=set(np.unique(newlab[inside]))-{-1}
 if not used:raise ValueError('Нет распознанных деталей внутри объекта')
 needed=set(used)
 for k in list(used):
  parent=newrec[k].get('parent')
  while parent in newrec and parent not in needed:
   needed.add(parent);parent=newrec[parent].get('parent')
 remap={k:next_id(rec)+i for i,k in enumerate(sorted(needed))}
 for k,new in remap.items():
  r=dict(newrec[k]);r['parent']=remap.get(r.get('parent'),sid);rec[new]=r
 # Keep existing children and fallback faces; replace only confident selected faces.
 for k in used:old[inside&(newlab==k)]=remap[k]
 rec[sid]['group']=True
 store(obj,old,rec)
 if paint:
  # Auto paint only new recognized leaf faces, never unrelated regions.
  mask=inside&np.isin(old,[remap[k] for k in used]);heads=m.read_mesh_toolheads(obj);area=m.compute_mesh_areas_mm2(obj,ctx.scene)
  ids,ix=np.unique(old[mask],return_inverse=True)
  totals=np.bincount(ix*4+heads[mask]-1,weights=area[mask],minlength=len(ids)*4)
  try:assign(ctx,obj,mask,totals.reshape(-1,4).argmax(1)[ix]+1)
  except ValueError as exc:print('DCPS semantic paint:',exc)
 show(ctx,obj)
 return obj

class U1CS_OT_semantic_build(bpy.types.Operator):
 bl_idname='u1cs.semantic_build';bl_label=english('Создать семантическую карту');bl_options={'REGISTER','UNDO','BLOCKING'}
 selected_only:BoolProperty(default=False)
 mode:EnumProperty(items=items([('SEGMENTS','По сегментам','Ручная карта из существующей разбивки'),('SHAPE','По форме','Геометрические детали без распознавания названий'),('AI','SAM 3','Многовидовое распознавание объектов')]),default='SEGMENTS')
 @classmethod
 def poll(cls,ctx):return valid_context(ctx)
 def invoke(self,ctx,event):
  if self.mode=='AI':
   self._view=np.asarray(ctx.region_data.view_matrix).copy() if ctx.region_data else np.eye(4)
   return ctx.window_manager.invoke_props_dialog(self,width=380)
  if has(ctx.active_object) and not self.selected_only:return ctx.window_manager.invoke_confirm(self,event)
  return self.execute(ctx)
 def draw(self,ctx):
  p=ctx.scene.u1cs_props
  for key in ('semantic_detail','semantic_prompts','part_views','part_confidence','part_vote','semantic_min_area','semantic_auto_paint'):
   self.layout.prop(p,key)
  if self.selected_only:self.layout.label(text=tr('Уточнить только выбранный объект'))
  elif has(ctx.active_object):self.layout.label(text=tr('Заменить существующую карту'),icon='ERROR')
 def execute(self,ctx):
  p=ctx.scene.u1cs_props;source=ctx.active_object
  try:
   if not valid_context(ctx):raise ValueError('Нужна редактируемая сетка')
   if self.mode=='AI':
    from . import part_picker as pp
    if not hasattr(pp,'Job'):raise ValueError('SAM 3 доступна только в редакции SAM3')
    exe,mdl=pp.paths(ctx)
    view=ctx.region_data.view_matrix if ctx.region_data else getattr(self,'_view',np.eye(4))
    self._obj=source;self._mesh=source.data.as_pointer()
    self._part=PartMesh(source,ctx.scene)
    self._catalog=core.catalog(p.semantic_detail,p.semantic_prompts)
    from .model_workflow import root_source
    original=root_source(source)
    if original and original.type=='MESH' and len(original.data.polygons)==len(source.data.polygons) and len(original.data.vertices)==len(source.data.vertices) and len(original.data.loops)==len(source.data.loops):
     if np.array_equal(l._get(original.data.loops,'vertex_index'),l._get(source.data.loops,'vertex_index')) and np.array_equal(l._get(original.data.vertices,'co',np.float32,3),l._get(source.data.vertices,'co',np.float32,3)):
      source_rgb=original
     else:source_rgb=source
    else:source_rgb=source
    rgb,_=m.extract_face_linear_colors(source_rgb,'AUTO')
    srgb=np.uint8(np.clip(m.linear_to_srgb_np(rgb)*255,0,255))
    self._job=pp.Job(exe,mdl,self._part,view,self._catalog[0][2],p.part_views,p.part_confidence,queries=[r[2] for r in self._catalog],rgb=srgb)
    self._timer=ctx.window_manager.event_timer_add(.3,window=ctx.window)
    from . import history
    self._generation=history.generation
    m.set_active_modal_tool('semantic','SAM 3')
    p.semantic_status='SAM 3'
    ctx.window_manager.modal_handler_add(self);return {'RUNNING_MODAL'}
   part=PartMesh(source,ctx.scene)
   if self.mode=='SHAPE':partition=part.shapes(p.part_concavity_deg)
   else:
    partition,_=m.read_mesh_segments(source)
    if partition is None:partition=part.islands()
   lab,rec=from_partition(source,part,partition,p.semantic_min_area)
   if self.selected_only:refine_existing(ctx,source,lab,rec,p.semantic_auto_paint)
   else:apply_build(ctx,source,lab,rec,p.semantic_auto_paint)
   return {'FINISHED'}
  except Exception as exc:
   self.close(ctx);self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
 def close(self,ctx):
  job=getattr(self,'_job',None)
  if job:job.close();self._job=None
  t=getattr(self,'_timer',None)
  if t:
   try:ctx.window_manager.event_timer_remove(t)
   except (RuntimeError,ReferenceError):pass
   self._timer=None
  m.set_active_modal_tool()
 def cancel(self,ctx):self.close(ctx)
 def modal(self,ctx,event):
  from . import history
  try:
   if event.type=='ESC' or self._generation!=history.generation or ctx.active_object!=self._obj or self._obj.data.as_pointer()!=self._mesh:
    self.close(ctx);return {'CANCELLED'}
   if event.type!='TIMER':return {'PASS_THROUGH'}
   ctx.scene.u1cs_props.semantic_status=self._job.status()
   if ctx.area:ctx.area.tag_redraw()
   result=self._job.result()
   if result is None:return {'RUNNING_MODAL'}
   scores,seen=result;p=ctx.scene.u1cs_props
   classes=core.fuse(scores,seen,self._part.a,self._part.b,self._part.norm,self._part.area,p.part_vote)
   classes=core.complete_shapes(classes,self._part.shapes(p.part_concavity_deg),self._part.area)
   lab,rec=build_regions(self._part,classes,self._catalog,p.semantic_min_area)
   self.close(ctx)
   if not np.any(lab>=0):raise ValueError('SAM 3 не нашла уверенных объектов. Уточните запрос или порог.')
   if self.selected_only:refine_existing(ctx,self._obj,lab,rec,p.semantic_auto_paint)
   else:apply_build(ctx,self._obj,lab,rec,p.semantic_auto_paint)
   p.semantic_status='Готово';return {'FINISHED'}
  except Exception as exc:
   self.close(ctx);self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

class U1CS_OT_semantic_action(bpy.types.Operator):
 bl_idname='u1cs.semantic_action';bl_label=english('Смысловой объект');bl_options={'REGISTER','UNDO'}
 action:StringProperty(default='SELECT');sid:IntProperty(default=-2)
 @classmethod
 def poll(cls,ctx):return valid_context(ctx) and has(ctx.active_object) and q.is_workable(ctx.active_object)
 def execute(self,ctx):
  try:
   o=current(ctx);p=ctx.scene.u1cs_props;r=records(o);sid=self.sid if self.sid in r else active(o)
   if self.action=='SELECT':
    o['dcps_semantic_active']=sid;show(ctx,o)
   elif self.action=='TOGGLE':
    c=set(_json_list(o,'dcps_semantic_collapsed'));c.symmetric_difference_update({sid});set_list(o,'dcps_semantic_collapsed',c)
   elif self.action=='MARK':
    c=set(_json_list(o,'dcps_semantic_marked'));c.symmetric_difference_update({sid});set_list(o,'dcps_semantic_marked',c)
   elif self.action=='LOCK':
    r[sid]['locked']=not r[sid].get('locked');metadata(o,r)
   elif self.action=='DIM':
    p.semantic_dim=not p.semantic_dim;show(ctx,o)
   elif self.action=='PAINT':
    mask=np.isin(labels(o),list(descendants(r,sid)))
    if not mask.any():raise ValueError('Нет граней объекта')
    assign(ctx,o,mask,q.target(p))
   elif self.action=='AUTO':
    auto_paint(ctx,o)
   elif self.action=='MERGE':
    chosen=set(_json_list(o,'dcps_semantic_marked'))|{sid}
    if len(chosen)<2:raise ValueError('Отметьте минимум два объекта')
    if sid<0 or r[sid].get('group'):raise ValueError('Выберите объект назначения, не папку')
    all_ids=set()
    for k in chosen:all_ids|=descendants(r,k)
    if any(r[k].get('locked') for k in all_ids if k in r):raise ValueError('Снимите блокировку объектов')
    lab=labels(o);lab[np.isin(lab,list(all_ids))]=sid
    for k in all_ids-{sid}:r.pop(k,None)
    if r[sid].get('parent') not in r:r[sid]['parent']=None
    store(o,lab,r);set_list(o,'dcps_semantic_marked',[]);show(ctx,o)
   elif self.action=='EDIT':
    mask=selection(o);me=o.data
    if not mask.any():raise ValueError('Нет граней объекта')
    bpy.ops.object.mode_set(mode='EDIT');bpy.ops.mesh.select_all(action='DESELECT');bpy.ops.object.mode_set(mode='OBJECT')
    me.polygons.foreach_set('select',mask);ctx.tool_settings.mesh_select_mode=(False,False,True)
    bpy.ops.object.mode_set(mode='EDIT')
   elif self.action=='GROUP':
    marked=set(_json_list(o,'dcps_semantic_marked'))|{sid}
    marked={k for k in marked if k in r and k>=0}
    root=[k for k in marked if not any(k in descendants(r,j) for j in marked-{k})]
    if not root:raise ValueError('Отметьте объекты')
    gid=next_id(r);r[gid]=make_record('Группа',group=True,en='Group')
    for k in root:r[k]['parent']=gid
    metadata(o,r);o['dcps_semantic_active']=gid;set_list(o,'dcps_semantic_marked',[]);show(ctx,o)
   elif self.action=='OUTLINER':
    mirror_outliner(ctx,o)
   elif self.action=='EXTRACT':
    import bmesh
    mask=selection(o)
    if not mask.any():raise ValueError('Нет граней объекта')
    me=o.data.copy();bm=bmesh.new()
    try:
     bm.from_mesh(me);bm.faces.ensure_lookup_table()
     bmesh.ops.delete(bm,geom=[f for f in bm.faces if not mask[f.index]],context='FACES')
     bm.to_mesh(me);me.update()
    finally:bm.free()
    ex=bpy.data.objects.new(o.name+'_Detail',me);ctx.collection.objects.link(ex);ex.matrix_world=o.matrix_world.copy();ex.hide_render=True;ex['u1cs_semantic_extract']=True;ex.hide_set(True)
   elif self.action=='REFRESH':
    _STATS.clear()
   else:return {'CANCELLED'}
   return {'FINISHED'}
  except Exception as exc:self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

class U1CS_OT_semantic_name(bpy.types.Operator):
 bl_idname='u1cs.semantic_name';bl_label=english('Название объекта');bl_options={'REGISTER','UNDO'}
 name:StringProperty(maxlen=100);create:BoolProperty(default=False)
 @classmethod
 def poll(cls,ctx):return bool(has(ctx.active_object) and ctx.mode in {'OBJECT','EDIT_MESH'} and ctx.active_object.data.users==1 and ctx.active_object.data.is_editable)
 def invoke(self,ctx,event):
  o=ctx.active_object
  self.name='Новая деталь' if self.create else records(o)[active(o)]['name']
  return ctx.window_manager.invoke_props_dialog(self,width=320)
 def execute(self,ctx):
  o=ctx.active_object
  try:
   name=self.name.strip()
   if not name:raise ValueError('Введите название')
   r=records(o);sid=active(o)
   if self.create:
    if ctx.mode=='EDIT_MESH':bpy.ops.object.mode_set(mode='OBJECT')
    lab=labels(o);mask=l._get(o.data.polygons,'select',np.bool_)
    if not mask.any():raise ValueError('Выделите грани в Edit Mode')
    if any(rr.get('locked') and np.any(mask&np.isin(lab,list(descendants(r,k)))) for k,rr in r.items()):raise ValueError('Смысловой объект заблокирован')
    new=next_id(r);r[new]=make_record(name,sid if r[sid].get('group') else r[sid].get('parent'))
    lab[mask]=new;store(o,lab,r);o['dcps_semantic_active']=new;show(ctx,o)
   else:
    r[sid]['name']=name;r[sid]['en']='';metadata(o,r)
   return {'FINISHED'}
  except Exception as exc:self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

class U1CS_OT_semantic_pick(bpy.types.Operator):
 bl_idname='u1cs.semantic_pick';bl_label=english('Выбрать объект кликом');bl_options={'REGISTER','UNDO','BLOCKING'}
 @classmethod
 def poll(cls,ctx):return U1CS_OT_semantic_action.poll(ctx)
 def invoke(self,ctx,event):
  if not ctx.region_data or ctx.region.type!='WINDOW':return {'CANCELLED'}
  self._obj=ctx.active_object;self._region=ctx.region;self._rv=ctx.region_data
  ctx.window_manager.modal_handler_add(self);return {'RUNNING_MODAL'}
 def modal(self,ctx,event):
  if event.type in {'ESC','RIGHTMOUSE'}:return {'CANCELLED'}
  if event.type=='LEFTMOUSE' and event.value=='PRESS':
   try:
    if ctx.active_object!=self._obj:return {'CANCELLED'}
    xy=(event.mouse_x-self._region.x,event.mouse_y-self._region.y)
    origin=view3d_utils.region_2d_to_origin_3d(self._region,self._rv,xy);direction=view3d_utils.region_2d_to_vector_3d(self._region,self._rv,xy)
    inv=self._obj.matrix_world.inverted()
    hit,_,_,index=self._obj.ray_cast(inv@origin,inv.to_3x3()@direction)
    if hit and 0<=index<len(self._obj.data.polygons):
     self._obj['dcps_semantic_active']=int(attr(self._obj).data[index].value);show(ctx,self._obj);return {'FINISHED'}
   except (RuntimeError,ReferenceError,ValueError):return {'CANCELLED'}
   return {'RUNNING_MODAL'}
  return {'PASS_THROUGH'}

class U1CS_OT_semantic_export(bpy.types.Operator,ExportHelper):
 bl_idname='u1cs.semantic_export';bl_label=english('Экспорт семантической карты')
 filename_ext='.png';filter_glob:StringProperty(default='*.png',options={'HIDDEN'})
 @classmethod
 def poll(cls,ctx):return U1CS_OT_semantic_action.poll(ctx)
 def execute(self,ctx):
  img=None
  try:
   from .semantic_raster import render
   o=current(ctx);part=PartMesh(o,ctx.scene);lab=labels(o)
   # Use saved viewport orientation if file browser changed the current area.
   rot=np.eye(3)
   if ctx.region_data:rot=np.asarray(ctx.region_data.view_matrix)[:3,:3]
   elif getattr(self,'_view',None) is not None:rot=self._view
   owner=np.arange(part.n,dtype=np.int32) if part.owner is None else part.owner
   _,hit=render(part.xyz,part.tri,owner,rot,1024)
   rgba=np.ones((1024,1024,4),np.float32);rgba[:,:,:3]=.035
   valid=hit>=0;cols=face_colors(o,False,False);rgba[valid]=cols[hit[valid]]
   img=bpy.data.images.new('DCPS Semantic Export',width=1024,height=1024,alpha=True)
   img.pixels.foreach_set(np.flipud(rgba).ravel());img.filepath_raw=self.filepath;img.file_format='PNG';img.save()
   rec=records(o);summary=stats(o)
   legend={str(k):{**r,'rgba':list(core.color(k)),'head':summary[k][1],'faces':summary[k][0]} for k,r in rec.items()}
   Path(self.filepath).with_suffix('.json').write_text(json.dumps(legend,ensure_ascii=False,indent=2),encoding='utf-8')
   return {'FINISHED'}
  except Exception as exc:self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
  finally:
   if img:bpy.data.images.remove(img)
 def invoke(self,ctx,event):
  self._view=np.asarray(ctx.region_data.view_matrix)[:3,:3].copy() if ctx.region_data else np.eye(3)
  return ExportHelper.invoke(self,ctx,event)

CLASSES=(U1CS_OT_semantic_build,U1CS_OT_semantic_action,U1CS_OT_semantic_name,U1CS_OT_semantic_pick,U1CS_OT_semantic_export)


def draw_build(layout,ctx):
 p=ctx.scene.u1cs_props;o=ctx.active_object
 layout.label(text=tr('Семантическая карта'),icon='OUTLINER_OB_GROUP_INSTANCE')
 if has(o):
  b=layout.operator('u1cs.semantic_action',text=tr('Открыть объекты'));b.action='SELECT'
 col=layout.column();col.enabled=valid_context(ctx)
 col.prop(p,'semantic_min_area');col.prop(p,'semantic_auto_paint')
 for mode,name in [('SEGMENTS','Карта по сегментам'),('SHAPE','Карта по форме')]:
  col.operator('u1cs.semantic_build',text=tr(name)).mode=mode
 from . import part_picker
 if hasattr(part_picker,'Job'):
  col.operator_context='INVOKE_REGION_WIN'
  col.operator('u1cs.semantic_build',text=tr('SAM 3 · Создать карту')).mode='AI'
 if p.semantic_status and m.is_modal_tool_active():layout.label(text=p.semantic_status)

def draw_objects(layout,ctx):
 p=ctx.scene.u1cs_props;o=ctx.active_object
 if not has(o):
  layout.label(text=tr('Создайте карту во вкладке Сегментация.'))
  b=layout.row();b.enabled=valid_context(ctx);b.operator('u1cs.semantic_build',text=tr('Карта по сегментам')).mode='SEGMENTS';return
 col=layout.column();ready=valid_context(ctx) and q.is_workable(o);col.enabled=ready
 col.prop(p,'semantic_edit_with_paint')
 row=col.row(align=True);row.prop_enum(p,'edit_view_mode','SEMANTIC',text=tr('Объекты'));row.prop_enum(p,'edit_view_mode','TOOLHEADS',text=tr('Пластики'))
 row=col.row();row.operator_context='INVOKE_REGION_WIN';row.operator('u1cs.semantic_pick',text=tr('Выбрать объект кликом'))
 rows,sel=visible_rows(o);st=stats(o);marks=set(_json_list(o,'dcps_semantic_marked'))
 pg=max(1,(len(rows)+11)//12)
 if pg>1:col.prop(p,'semantic_page',text=tr('Страница')+f' / {pg}')
 start=(min(p.semantic_page,pg)-1)*12
 for sid,r,depth in rows[start:start+12]:
  row=col.row(align=True)
  for _ in range(depth):row.label(text='',icon='BLANK1')
  if r['group']:
   b=row.operator('u1cs.semantic_action',text='',icon='TRIA_RIGHT' if sid in _json_list(o,'dcps_semantic_collapsed') else 'TRIA_DOWN');b.sid=sid;b.action='TOGGLE'
  b=row.operator('u1cs.semantic_action',text=display_name(r)+' · '+st.get(sid,(0,'—'))[1],depress=sid==sel);b.sid=sid;b.action='SELECT'
  b=row.operator('u1cs.semantic_action',text='',icon='CHECKBOX_HLT' if sid in marks else 'CHECKBOX_DEHLT');b.sid=sid;b.action='MARK'
  b=row.operator('u1cs.semantic_action',text='',icon='LOCKED' if r.get('locked') else 'UNLOCKED');b.sid=sid;b.action='LOCK'
 for act,name in [('PAINT','Покрасить объект'),('MERGE','Объединить отмеченные'),('DIM','Изолировать / показать'),('EDIT','Выделить грани в Edit Mode'),('AUTO','Окрасить объекты целиком'),('EXTRACT','Извлечь поверхность'),('GROUP','Создать группу'),('OUTLINER','Обновить дерево Outliner')]:
  col.operator('u1cs.semantic_action',text=tr(name)).action=act
 col.operator('u1cs.semantic_name',text=tr('Название объекта'))
 layout.operator('u1cs.semantic_name',text=tr('Новая деталь из выделения')).create=True
 col.operator('u1cs.semantic_export',text=tr('Экспорт карты PNG + JSON'))
 b=col.operator('u1cs.semantic_build',text=tr('Уточнить по форме'));b.selected_only=True;b.mode='SHAPE'
 from . import part_picker
 if hasattr(part_picker,'Job'):
  b=col.operator('u1cs.semantic_build',text=tr('Уточнить SAM 3'));b.mode='AI';b.selected_only=True
