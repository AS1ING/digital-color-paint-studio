# SPDX-License-Identifier: GPL-3.0-or-later
"""Persistent four-head presets. The library is independent of .blend/undo.
Only explicit save/update/delete mutate the library, atomically. Drafts never
modify the scene until the user applies a preset or selects it with auto-apply enabled.
"""

from .i18n import tr, english, items, prop_text, op_text
import copy
import json
import math
import os
import tempfile
import uuid
import re
import time
from pathlib import Path
import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty,
                       FloatVectorProperty, IntProperty, StringProperty)
from bpy.app.handlers import persistent
from . import presets, mesh_engine as m, progress_state, slot_editor, filament_profiles, atomic_io

FIELDS=('enabled','color','type','role','name','locked','nozzle_c','bed_c','profile','profile_json')
_cache=None
_error=''
_stamp=None
_MAX_BYTES=64_000_000

def store_path():
    base=bpy.utils.user_resource('CONFIG')
    if not base:raise OSError('Не найдена папка настроек Blender')
    return Path(base)/'u1_color_studio'/'head_presets.json'

def _slots_valid(slots):
    if not isinstance(slots,list) or len(slots)!=4:raise ValueError('Нужно ровно четыре головки')
    result=[]
    for value in slots:
        if not isinstance(value,dict) or not all(k in value for k in FIELDS):raise ValueError('Неполная головка')
        s={k:copy.deepcopy(value[k]) for k in FIELDS}
        if type(s['enabled']) is not bool or type(s['locked']) is not bool:raise ValueError('Некорректный флаг')
        if s['type'] not in presets.FILAMENT_DB or s['role'] not in {x[0] for x in presets.ROLE_ENUM_ITEMS}:raise ValueError('Неизвестный материал/роль')
        c=s['color']
        if not isinstance(c,(list,tuple)) or len(c)!=3 or not all(type(v) in (float,int) and math.isfinite(v) and 0<=v<=1 for v in c):raise ValueError('Некорректный RGB')
        s['color']=[float(v) for v in c]
        for k,lo,hi in [('nozzle_c',150,350),('bed_c',20,130)]:
            if type(s[k]) is not int or not lo<=s[k]<=hi:raise ValueError('Некорректная температура')
        for k,limit in [('name',4096),('profile',4096),('profile_json',4_000_000)]:
            if not isinstance(s[k],str) or len(s[k])>limit:raise ValueError('Некорректная строка профиля')
        if s['profile_json']:
            if not isinstance(json.loads(s['profile_json']),dict):raise ValueError('Некорректный JSON филамента')
        result.append(s)
    return result

def snapshot(p):
    return [{k:list(s[k]) if k=='color' else s[k] for k in FIELDS} for s in (p.get_slot(i) for i in range(1,5))]

def _builtin(key):
    pr=presets.PALETTE_PRESETS.get(key)
    if pr is None:return None
    slots=[]
    for s in pr['slots']:
        finfo=presets.FILAMENT_DB[s['type']]
        slots.append(dict(enabled=s['enabled'],color=list(presets.hex_to_linear_rgb(s['hex'])),type=s['type'],role=s['role'],name=s['name'],locked=False,nozzle_c=finfo['nozzle_c'],bed_c=finfo['bed_c'],profile=finfo['orca_profile'],profile_json=''))
    return dict(id='builtin:'+key,name=pr['label'],slots=slots,builtin=True)

def _stat(path):
    try:
        info=path.stat();return (info.st_mtime_ns,info.st_size)
    except FileNotFoundError:return None

def refresh(force=False):
    global _cache,_error,_stamp
    try:
        path=store_path();stamp=_stat(path)
        if _cache is not None and not force and _stamp==stamp:return _cache
        _stamp=stamp
        if stamp is None:data={'schema':1,'presets':[]}
        else:
            if stamp[1]>_MAX_BYTES:raise ValueError('Библиотека слишком большая')
            data=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data,dict) or data.get('schema')!=1 or not isinstance(data.get('presets'),list):raise ValueError('Неизвестный формат библиотеки')
        seen=set();names=set();rows=[]
        for item in data['presets']:
            i=item['id'];name=item['name']
            if not isinstance(i,str) or not i.startswith('user:') or i in seen:raise ValueError('Повторяющийся ID')
            if not isinstance(name,str) or not name.strip() or len(name)>160 or name.casefold() in names:raise ValueError('Некорректное имя пресета')
            seen.add(i);names.add(name.casefold());rows.append(dict(id=i,name=name,slots=_slots_valid(item['slots']),builtin=False))
        _cache=rows;_error=''
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        _cache=[];_error='Библиотека не прочитана: '+str(exc)
    return _cache

def cached():
    return refresh() if _cache is None else _cache

def error():
    cached();return _error

def entries():
    return list(cached())+[_builtin(k) for k in presets.PALETTE_PRESETS]

def get(key):
    return next((r for r in entries() if r['id']==key),None)

def selected(p):
    return get(p.head_preset_choice) or get(p.head_preset_id) or entries()[0]

def matches(p,r):
    if r is None:return False
    now=snapshot(p);same=True
    for a,b in zip(now,r['slots']):
        for k in FIELDS:
            if k=='color':same &= all(abs(x-y)<1e-6 for x,y in zip(a[k],b[k]))
            else:same &= a[k]==b[k]
    return same

def current_label(p):
    r=get(p.head_preset_id)
    if r is None:return 'Текущий комплект'
    return r['name']+('' if matches(p,r) else ' *')

def nozzle_warning(slots,nozzle):
    """Report compatibility for every enabled head; don't block palette editing.
    Export still uses validate_sizes for actual printing heads.
    """
    restricted=[]
    for i,slot in enumerate(slots,1):
        if not slot['enabled']:continue
        sizes=filament_profiles.nozzle_sizes(filament_profiles.decode(slot))
        if sizes:restricted.append((i,sizes))
    bad=[i for i,sizes in restricted if float(nozzle) not in sizes]
    if not bad:return ''
    heads=', '.join(f'T{i}' for i in bad)
    common=set.intersection(*(sizes for _,sizes in restricted)) if restricted else set()
    msg=f'{heads}: профили для другого сопла (выбрано {float(nozzle):g} мм).'
    if common:
        msg+=' '+ 'Совместимые сопла: '+', '.join(f'{v:g}' for v in sorted(common))+' мм.'
    else:
        msg+=' Нет общего диаметра сопла.'
    return msg+' Проверьте в «Подготовка» перед экспортом.'

def exact_record(key):
    """Never silently substitute a different preset after a library refresh."""
    refresh(force=True)
    r=get(key)
    if r is None:
        raise ValueError(error() or 'Выбранный пресет не найден. Откройте список заново.')
    return r

def _notify(ctx,message,warning=False,failed=False):
    from . import smart_ui
    smart_ui.push_note(message,level="ERROR" if failed else ("WARN" if warning else "OK"))
    smart_ui.redraw_all_view3d()


def _write(rows,expected_stamp):
    global _cache,_stamp,_error
    if _error:raise ValueError(_error+' · исходный файл не изменён')
    path=store_path();path.parent.mkdir(parents=True,exist_ok=True)
    data={'schema':1,'presets':[{k:r[k] for k in ('id','name','slots')} for r in rows]}
    raw=json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2).encode('utf-8')
    if len(raw)>_MAX_BYTES:raise ValueError('Библиотека превышает 64 МБ')
    if _stat(path)!=expected_stamp:raise ValueError('Библиотека изменена в другом Blender. Откройте пресеты заново')
    fd,tmp=tempfile.mkstemp(prefix='head_presets_',suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
        if _stat(path)!=expected_stamp:raise ValueError('Библиотека изменилась во время сохранения')
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    _cache=rows;_stamp=_stat(path);_error=''

def save(name,slots,key=None):
    refresh(force=True);expected=_stamp
    if _error:raise ValueError(_error)
    name=name.strip()
    if not name or len(name)>160:raise ValueError('Укажите название до 160 символов')
    if key is not None and not any(r['id']==key for r in cached()):raise ValueError('Можно изменять только существующий пользовательский пресет')
    if any(r['id']!=key and r['name'].casefold()==name.casefold() for r in entries()):raise ValueError('Такое название уже существует')
    slots=_slots_valid(slots); key=key or 'user:'+uuid.uuid4().hex
    row=dict(id=key,name=name,slots=slots,builtin=False)
    rows=copy.deepcopy(cached())
    idx=next((i for i,r in enumerate(rows) if r['id']==key),None)
    if idx is None:rows.append(row)
    else:rows[idx]=row
    _write(rows,expected);return row

def delete(key):
    refresh(force=True);expected=_stamp
    if _error:raise ValueError(_error)
    rows=[r for r in cached() if r['id']!=key]
    if len(rows)==len(cached()):raise ValueError('Заводской пресет нельзя удалить')
    _write(rows,expected)

# Exchange uses exactly the persistent schema, so an old head_presets.json
# can be imported directly. File import never applies a palette to a scene.
def _exchange_bytes(rows):
    data={'schema':1,'presets':[{k:r[k] for k in ('id','name','slots')} for r in rows]}
    raw=json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2).encode('utf-8')
    if len(raw)>_MAX_BYTES:raise ValueError('Библиотека превышает 64 МБ')
    return raw

def _read_exchange(path,single=False):
    with open(path,'rb') as f:raw=f.read(_MAX_BYTES+1)
    if len(raw)>_MAX_BYTES:raise ValueError('Библиотека слишком большая')
    data=json.loads(raw.decode('utf-8-sig'))
    if not isinstance(data,dict) or data.get('schema')!=1 or not isinstance(data.get('presets'),list):
        raise ValueError('Неизвестный формат библиотеки')
    if single and len(data['presets'])!=1:
        raise ValueError('В файле должен быть один комплект. Для нескольких используйте импорт библиотеки.')
    rows=[];names=set();ids=set()
    for r in data['presets']:
        if not isinstance(r,dict):raise ValueError('Некорректный комплект')
        key=r.get('id');name=r.get('name')
        if not isinstance(key,str) or not key.startswith('user:') or len(key)>4096 or key in ids:
            raise ValueError('Некорректный или повторяющийся ID')
        if not isinstance(name,str) or not name.strip() or len(name.strip())>160 or name.strip().casefold() in names:
            raise ValueError('Некорректное или повторяющееся имя пресета')
        name=name.strip();names.add(name.casefold());ids.add(key)
        rows.append(dict(id=key,name=name,slots=_slots_valid(r.get('slots')),builtin=False))
    return rows

def export_exchange(path,key=None,whole_library=False):
    refresh(force=True)
    if _error:raise ValueError(_error)
    if whole_library:
        rows=copy.deepcopy(cached())
    else:
        row=exact_record(key)
        row=copy.deepcopy(row)
        # Factory records can be shared as user presets, but not edited in-place.
        if row['builtin']:row['id']='user:'+uuid.uuid4().hex
        rows=[row]
    raw=_exchange_bytes(rows)
    with atomic_io.output_file(path,suffix='.json') as tmp:
        with open(tmp,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    return len(rows)

def _unique_name(name,used):
    n=2
    while True:
        tail=f' ({n})';candidate=name[:160-len(tail)].rstrip()+tail
        if candidate.casefold() not in used:return candidate
        n+=1

def _backup_before_import(path,expected):
    # Never overwrite an existing backup or copy a newer concurrent version.
    if expected is None:return None
    if _stat(path)!=expected:raise ValueError('Библиотека изменена в другом Blender. Откройте пресеты заново')
    raw=path.read_bytes()
    if _stat(path)!=expected or len(raw)>_MAX_BYTES:raise ValueError('Библиотека изменилась во время сохранения')
    folder=path.parent/'backups';folder.mkdir(parents=True,exist_ok=True)
    dest=folder/('head_presets_'+time.strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:8]+'.json')
    with atomic_io.output_file(dest,suffix='.json') as tmp:
        with open(tmp,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    return dest

def import_exchange(path,single=False,conflict='SKIP'):
    if conflict not in {'SKIP','COPY','REPLACE'}:raise ValueError('Неизвестное действие при совпадении')
    incoming=_read_exchange(path,single=single)
    refresh(force=True);expected=_stamp
    if _error:raise ValueError(_error)
    rows=copy.deepcopy(cached())
    builtins={r['name'].casefold() for r in (_builtin(k) for k in presets.PALETTE_PRESETS)}
    by_name={r['name'].casefold():i for i,r in enumerate(rows)}
    used=set(by_name)|builtins;used_ids={r['id'] for r in rows}
    # Reserve incoming names too, so a suffix cannot collide with a later
    # record in the same file. Resolve only by name, never a foreign ID.
    reserved={r['name'].casefold() for r in incoming}
    result=dict(added=0,replaced=0,skipped=0,renamed=0,keys=[],backup=None)
    for row in incoming:
        name=row['name'];fold=name.casefold()
        if fold in used:
            if conflict=='SKIP':
                result['skipped']+=1;continue
            if conflict=='REPLACE' and fold in by_name:
                i=by_name[fold];previous=rows[i]
                if previous['slots']==row['slots'] and previous['name']==name:
                    result['skipped']+=1;continue
                row['id']=previous['id'];rows[i]=row
                result['replaced']+=1;result['keys'].append(row['id']);continue
            # Factory presets are never overwritten, even in REPLACE mode.
            name=_unique_name(name,used|reserved)
            row['name']=name;fold=name.casefold();result['renamed']+=1
        if row['id'] in used_ids:row['id']='user:'+uuid.uuid4().hex
        used_ids.add(row['id']);by_name[fold]=len(rows);used.add(fold);rows.append(row)
        result['added']+=1;result['keys'].append(row['id'])
    if result['added'] or result['replaced']:
        # Validate maximum output before making a backup or writing anything.
        _exchange_bytes(rows)
        result['backup']=_backup_before_import(store_path(),expected)
        _write(rows,expected)
    return result

def _export_name(name):
    safe=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',name).strip(' .')[:100]
    return 'DCPS_'+(safe or 'preset')+'.json'


def idle(ctx):
    return not (progress_state.PROGRESS['busy'] or m.is_modal_tool_active() or m.is_preview_active() or slot_editor.active(ctx) or editor_active(ctx))

def _refresh_materials(p):
    # Never reassign per-face tool IDs, seam data, or model geometry.
    for i in range(1,5):
        s=p.get_slot(i);m.get_or_create_u1_material(s)
        for mat in bpy.data.materials:
            if mat.get('u1cs_toolhead')==i and mat.is_editable:m.update_u1_material(mat,s)

def apply(ctx,row):
    if not idle(ctx):raise ValueError('Завершите текущий инструмент или предпросмотр')
    p=ctx.scene.u1cs_props;slots=_slots_valid(row['slots'])
    warning=nozzle_warning(slots,p.nozzle_diameter)
    old=snapshot(p);old_id=p.head_preset_id;old_mode=p.palette_mode;old_active=p.edit_active_toolhead;old_choice=p.head_preset_choice
    try:
        for i,s in enumerate(slots,1):p.set_slot(i,**s)
        _refresh_materials(p)
        p.palette_mode='MATCH_SPOOLS'
        p.head_preset_id=row['id'];p.head_preset_choice=row['id']
        enabled=[str(i+1) for i,s in enumerate(slots) if s['enabled'] and s['role']!='SUPPORT']
        if enabled and p.edit_active_toolhead not in enabled:p.edit_active_toolhead=enabled[0]
    except Exception:
        for i,s in enumerate(old,1):p.set_slot(i,**s)
        p.head_preset_id=old_id;p.head_preset_choice=old_choice;p.palette_mode=old_mode;p.edit_active_toolhead=old_active
        _refresh_materials(p);raise
    return warning

# A real native sidebar editor, using a distinct draft, avoids closing a popup
# accidentally when selecting a colour. Only explicit Apply/Save touches data.
def _draft_type_changed(d,ctx):
    if d.original_type and d.type!=d.original_type:
        info=presets.FILAMENT_DB[d.type]
        d.profile=info['orca_profile'];d.nozzle_c=info['nozzle_c'];d.bed_c=info['bed_c']
        d.profile_json='';d.original_type=d.type

class U1CS_PG_preset_draft_head(bpy.types.PropertyGroup):
    enabled:BoolProperty(name=english('Активна'),default=True)
    locked:BoolProperty(name=english('Фиксировать цвет'))
    color:FloatVectorProperty(name=english('Цвет'),subtype='COLOR',size=3,min=0,max=1)
    name:StringProperty(name=english('Название'))
    type:EnumProperty(name=english('Пластик'),items=items(presets.FILAMENT_ENUM_ITEMS),update=_draft_type_changed)
    role:EnumProperty(name=english('Роль'),items=items(presets.ROLE_ENUM_ITEMS))
    nozzle_c:IntProperty(name=english('Сопло °C'),min=150,max=350,default=210)
    bed_c:IntProperty(name=english('Стол °C'),min=20,max=130,default=55)
    profile:StringProperty(name=english('Профиль'))
    profile_json:StringProperty(options={'HIDDEN'})
    original_type:StringProperty(options={'HIDDEN'})
    original_profile:StringProperty(options={'HIDDEN'})

class U1CS_PG_preset_editor(bpy.types.PropertyGroup):
    opened:BoolProperty(default=False)
    scene_key:StringProperty()
    key:StringProperty()
    title:StringProperty(name=english('Название пресета'),maxlen=160)
    head:EnumProperty(name=english('Редактировать'),items=items([(str(i),f'T{i}','') for i in range(1,5)]),default='1')
    slots:CollectionProperty(type=U1CS_PG_preset_draft_head)


def editor_active(ctx):
    d=getattr(getattr(ctx,'window_manager',None),'u1cs_preset_editor',None)
    scene=getattr(ctx,'scene',None)
    return bool(d and d.opened and scene and d.scene_key==slot_editor._scene_key(scene))

def open_editor(ctx,row=None):
    from . import smart_ui
    d=ctx.window_manager.u1cs_preset_editor;p=ctx.scene.u1cs_props
    d.opened=False;d.key=row['id'] if row and not row['builtin'] else ''
    d.title=row['name']+(' · копия' if row['builtin'] else '') if row else 'Мой комплект'
    d.slots.clear()
    for s in row['slots'] if row else snapshot(p):
        dest=d.slots.add()
        for k in FIELDS:setattr(dest,k,s[k])
        dest.original_type=s['type'];dest.original_profile=s['profile']
    d.head=p.edit_active_toolhead;d.scene_key=slot_editor._scene_key(ctx.scene);d.opened=True
    smart_ui.pause_for_slot_editor();smart_ui.redraw_all_view3d()

def close_editor(ctx):
    from . import smart_ui
    ctx.window_manager.u1cs_preset_editor.opened=False;smart_ui.redraw_all_view3d()

def draw_editor(layout,ctx):
    d=ctx.window_manager.u1cs_preset_editor
    layout.label(text=tr('Редактирование пресета' if d.key else 'Новый пресет'),icon='PRESET')
    layout.prop(d,'title',text=tr('Название'))
    row=layout.row(align=True)
    for i in range(4):
        col=row.column(align=True);s=d.slots[i]
        col.template_node_socket(color=(*s.color,1.));col.prop_enum(d,'head',str(i+1),text=tr(f'T{i+1}'))
    s=d.slots[int(d.head)-1]
    box=layout.box();box.template_color_picker(s,'color',value_slider=True);box.prop(s,'color', text=prop_text(s,'color'));box.prop(s,'name', text=prop_text(s,'name'));box.prop(s,'type', text=prop_text(s,'type'));box.prop(s,'role', text=prop_text(s,'role'));box.prop(s,'enabled', text=prop_text(s,'enabled'));box.prop(s,'locked', text=prop_text(s,'locked'));box.prop(s,'nozzle_c', text=prop_text(s,'nozzle_c'));box.prop(s,'bed_c', text=prop_text(s,'bed_c'));box.prop(s,'profile', text=prop_text(s,'profile'))
    if s.profile_json:box.label(text=tr('JSON филамента сохранён'),icon='CHECKMARK')
    row=layout.row(align=True);row.operator('u1cs.preset_editor_save',text=tr('Сохранить'),icon='CHECKMARK');row.operator('u1cs.preset_editor_cancel',text=tr('Отмена'),icon='X')
    layout.label(text=tr('Модель не изменяется до применения.'))

class U1CS_OT_preset_toggle(bpy.types.Operator):
    bl_idname='u1cs.preset_toggle';bl_label=english('Управление пресетами головок')
    def execute(self,ctx):
        if not idle(ctx):return {'CANCELLED'}
        p=ctx.scene.u1cs_props;p.head_presets_open=not p.head_presets_open
        if p.head_presets_open:
            refresh(force=True);p.head_preset_choice=selected(p)['id']
        from . import smart_ui
        smart_ui._STATE['scroll']=0.;smart_ui.redraw_all_view3d();return {'FINISHED'}

class U1CS_OT_preset_select(bpy.types.Operator):
    bl_idname='u1cs.preset_select';bl_label=english('Выбрать пресет')
    bl_options={'REGISTER','UNDO'}
    key:StringProperty()
    def execute(self,ctx):
        p=ctx.scene.u1cs_props
        try:
            if not idle(ctx):raise ValueError('Завершите текущий инструмент или предпросмотр')
            r=exact_record(self.key)
            p.head_preset_choice=r['id']
            if p.head_preset_auto_apply:
                warning=apply(ctx,r)
                message='Пресет применён: '+r['name']
                if warning:message+=' · '+warning
                _notify(ctx,message,warning=bool(warning))
                self.report({'WARNING'} if warning else {'INFO'},tr(message))
            else:
                _notify(ctx,'Комплект выбран — нажмите «Применить к T1–T4».')
            return {'FINISHED'}
        except (ValueError,OSError,RuntimeError,TypeError) as e:
            message='Не удалось применить пресет: '+str(e)
            _notify(ctx,message,failed=True);self.report({'WARNING'},tr(message))
            return {'CANCELLED'}

class U1CS_MT_head_presets(bpy.types.Menu):
    bl_idname='U1CS_MT_head_presets';bl_label=english('Пресеты головок')
    def draw(self,ctx):
        for r in entries():self.layout.operator('u1cs.preset_select',text=tr(r['name']),icon='PRESET' if r['builtin'] else 'FILE_TICK').key=r['id']

class U1CS_OT_preset_apply(bpy.types.Operator):
    bl_idname='u1cs.preset_apply';bl_label=english('Применить комплект головок');bl_options={'REGISTER','UNDO'}
    key:StringProperty(options={'HIDDEN'})
    def execute(self,ctx):
        try:
            p=ctx.scene.u1cs_props
            key=self.key or p.head_preset_choice or p.head_preset_id
            if not key:raise ValueError('Выберите комплект головок.')
            r=exact_record(key)
            warning=apply(ctx,r)
        except (ValueError,OSError,RuntimeError,TypeError) as e:
            message='Не удалось применить пресет: '+str(e)
            _notify(ctx,message,failed=True);self.report({'WARNING'},tr(message));return {'CANCELLED'}
        message='Пресет применён: '+r['name']
        if warning:message+=' · '+warning
        _notify(ctx,message,warning=bool(warning));self.report({'WARNING'} if warning else {'INFO'},tr(message))
        return {'FINISHED'}

class U1CS_OT_preset_edit(bpy.types.Operator):
    bl_idname='u1cs.preset_edit';bl_label=english('Редактировать пресет головок')
    new:BoolProperty(default=False)
    def execute(self,ctx):
        if not idle(ctx) or error():return {'CANCELLED'}
        open_editor(ctx,None if self.new else selected(ctx.scene.u1cs_props));return {'FINISHED'}

class U1CS_OT_preset_editor_save(bpy.types.Operator):
    bl_idname='u1cs.preset_editor_save';bl_label=english('Сохранить пресет')
    @classmethod
    def poll(cls,ctx):return editor_active(ctx)
    def execute(self,ctx):
        d=ctx.window_manager.u1cs_preset_editor;p=ctx.scene.u1cs_props
        try:
            values=[]
            for s in d.slots:
                value={k:list(s.color) if k=='color' else getattr(s,k) for k in FIELDS}
                if s.profile!=s.original_profile:value['profile_json']=''
                values.append(value)
            row=save(d.title,values,d.key or None)
        except (ValueError,OSError,RuntimeError,TypeError) as e:self.report({'WARNING'},tr(str(e)));return {'CANCELLED'}
        p.head_preset_choice=row['id'];p.head_presets_open=True
        # When saving an unchanged current set, associate it with the scene.
        if snapshot(p)==row['slots']:p.head_preset_id=row['id']
        close_editor(ctx)
        self.report({'INFO'},tr('Пресет сохранён: '+row['name']));return {'FINISHED'}

class U1CS_OT_preset_editor_cancel(bpy.types.Operator):
    bl_idname='u1cs.preset_editor_cancel';bl_label=english('Отменить редактирование пресета')
    def execute(self,ctx):close_editor(ctx);return {'FINISHED'}

class U1CS_OT_preset_update(bpy.types.Operator):
    bl_idname='u1cs.preset_update';bl_label=english('Заменить пресет текущими головками');key:StringProperty(options={'HIDDEN'})
    def invoke(self,ctx,event):
        self.key=selected(ctx.scene.u1cs_props)['id'];return ctx.window_manager.invoke_confirm(self,event)
    def execute(self,ctx):
        if not idle(ctx):return {'CANCELLED'}
        p=ctx.scene.u1cs_props
        try:
            refresh(force=True);r=get(self.key or selected(p)['id'])
            if not r or r['builtin']:raise ValueError('Выберите пользовательский пресет')
            row=save(r['name'],snapshot(p),r['id']);p.head_preset_choice=p.head_preset_id=row['id']
        except (ValueError,OSError,RuntimeError,TypeError) as e:self.report({'WARNING'},tr(str(e)));return {'CANCELLED'}
        self.report({'INFO'},tr('Пресет обновлён'));return {'FINISHED'}

class U1CS_OT_preset_delete(bpy.types.Operator):
    bl_idname='u1cs.preset_delete';bl_label=english('Удалить сохранённый пресет');key:StringProperty(options={'HIDDEN'})
    def invoke(self,ctx,event):
        self.key=selected(ctx.scene.u1cs_props)['id'];return ctx.window_manager.invoke_confirm(self,event)
    def execute(self,ctx):
        if not idle(ctx):return {'CANCELLED'}
        p=ctx.scene.u1cs_props;key=self.key or selected(p)['id']
        try:delete(key)
        except (ValueError,OSError,RuntimeError,TypeError) as e:self.report({'WARNING'},tr(str(e)));return {'CANCELLED'}
        if p.head_preset_id==key:p.head_preset_id=''
        p.head_preset_choice=selected(p)['id'];self.report({'INFO'},tr('Пресет удалён, цвета модели сохранены'));return {'FINISHED'}

class U1CS_OT_preset_export(bpy.types.Operator):
    bl_idname='u1cs.preset_export';bl_label=english('Экспорт пресетов')
    bl_description=english('Сохранить выбранный комплект или всю пользовательскую библиотеку в JSON')
    filepath:StringProperty(subtype='FILE_PATH')
    filter_glob:StringProperty(default='*.json',options={'HIDDEN'})
    whole_library:BoolProperty(default=False,options={'HIDDEN'})
    key:StringProperty(options={'HIDDEN'})
    def invoke(self,ctx,event):
        if not idle(ctx):return {'CANCELLED'}
        try:
            if self.whole_library:name='head_presets_backup'
            else:
                r=exact_record(self.key or selected(ctx.scene.u1cs_props)['id'])
                self.key=r['id'];name=r['name']
            if not self.filepath:
                folder=store_path().parent
                self.filepath=str((folder if folder.is_dir() else folder.parent)/_export_name(name))
            ctx.window_manager.fileselect_add(self);return {'RUNNING_MODAL'}
        except (ValueError,OSError,RuntimeError) as exc:self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
    def execute(self,ctx):
        if not idle(ctx):return {'CANCELLED'}
        try:
            path=bpy.path.ensure_ext(bpy.path.abspath(self.filepath),'.json')
            if not self.filepath:raise ValueError('Укажите файл JSON')
            key=self.key or selected(ctx.scene.u1cs_props)['id']
            count=export_exchange(path,key,self.whole_library)
            msg=f"Экспортировано комплектов: {count}"
            _notify(ctx,msg);self.report({'INFO'},tr(msg));return {'FINISHED'}
        except (ValueError,OSError,RuntimeError,TypeError) as exc:self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

class U1CS_OT_preset_import(bpy.types.Operator):
    bl_idname='u1cs.preset_import';bl_label=english('Импорт пресетов')
    bl_description=english('Добавить комплекты из JSON без применения к модели')
    filepath:StringProperty(subtype='FILE_PATH')
    filter_glob:StringProperty(default='*.json',options={'HIDDEN'})
    whole_library:BoolProperty(default=False,options={'HIDDEN'})
    conflict:EnumProperty(name=english('При совпадении названия'),items=items([
        ('SKIP','Пропустить','Оставить существующий комплект без изменений'),
        ('COPY','Создать копию','Импортировать с новым именем'),
        ('REPLACE','Заменить','Заменить пользовательский комплект; заводские только копируются')]),default='SKIP',options={'SKIP_SAVE'})
    def draw(self,ctx):
        self.layout.prop(self,'conflict',text=tr('При совпадении названия'))
        self.layout.label(text=tr('Импорт не применяет комплект к модели.'))
    def invoke(self,ctx,event):
        if not idle(ctx):return {'CANCELLED'}
        # Never carry a destructive Replace choice across browser sessions.
        self.conflict='SKIP'
        ctx.window_manager.fileselect_add(self);return {'RUNNING_MODAL'}
    def execute(self,ctx):
        if not idle(ctx):return {'CANCELLED'}
        try:
            if not self.filepath:raise ValueError('Укажите файл JSON')
            r=import_exchange(bpy.path.abspath(self.filepath),single=not self.whole_library,conflict=self.conflict)
            p=ctx.scene.u1cs_props
            if r['keys']:p.head_preset_choice=r['keys'][-1]
            p.head_presets_open=True
            msg=f"Добавлено: {r['added']} · Заменено: {r['replaced']} · Пропущено: {r['skipped']}"
            if r['backup']:msg+=' · Резервная копия сохранена'
            _notify(ctx,msg);self.report({'INFO'},tr(msg));return {'FINISHED'}
        except (ValueError,OSError,RuntimeError,TypeError,KeyError,AttributeError) as exc:self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

class U1CS_OT_preset_folder(bpy.types.Operator):
    bl_idname='u1cs.preset_folder';bl_label=english('Открыть папку пресетов')
    def execute(self,ctx):
        try:
            path=store_path().parent;path.mkdir(parents=True,exist_ok=True)
            return bpy.ops.wm.path_open(filepath=str(path))
        except (OSError,ValueError,RuntimeError) as exc:self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}


@persistent
def reset(*_):
    wm=getattr(bpy.context,'window_manager',None)
    if wm and hasattr(wm,'u1cs_preset_editor'):wm.u1cs_preset_editor.opened=False

CLASSES=(U1CS_PG_preset_draft_head,U1CS_PG_preset_editor,U1CS_OT_preset_toggle,U1CS_OT_preset_select,U1CS_MT_head_presets,U1CS_OT_preset_apply,U1CS_OT_preset_edit,U1CS_OT_preset_editor_save,U1CS_OT_preset_editor_cancel,U1CS_OT_preset_update,U1CS_OT_preset_delete,U1CS_OT_preset_export,U1CS_OT_preset_import,U1CS_OT_preset_folder)
def register():
    for c in CLASSES:bpy.utils.register_class(c)
    bpy.types.WindowManager.u1cs_preset_editor=bpy.props.PointerProperty(type=U1CS_PG_preset_editor,options={'SKIP_SAVE'})
    refresh(force=True);reset()
    for hook in (bpy.app.handlers.load_post,bpy.app.handlers.undo_post,bpy.app.handlers.redo_post):
        if reset not in hook:hook.append(reset)
def unregister():
    global _cache
    for hook in (bpy.app.handlers.load_post,bpy.app.handlers.undo_post,bpy.app.handlers.redo_post):
        if reset in hook:hook.remove(reset)
    if hasattr(bpy.types.WindowManager,'u1cs_preset_editor'):del bpy.types.WindowManager.u1cs_preset_editor
    for c in reversed(CLASSES):bpy.utils.unregister_class(c)
    _cache=None
