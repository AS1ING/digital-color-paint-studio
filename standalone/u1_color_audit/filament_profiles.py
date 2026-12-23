# SPDX-License-Identifier: GPL-3.0-or-later
"""Read single-filament Orca JSON without interpreting machine/process settings."""

from .i18n import tr, english, items, prop_text, op_text
import json
import math
import os
import re
import bpy
from bpy.props import IntProperty, StringProperty
from . import presets, mesh_engine as m, progress_state, slot_editor

# Known per-filament project arrays; never copy arbitrary keys or machine/G-code.
EXTRA_KEYS = (
    "filament_flow_ratio", "filament_max_volumetric_speed", "filament_density",
    "filament_cost", "filament_diameter", "filament_vendor", "filament_shrink",
    "filament_shrinkage_compensation_z", "filament_soluble", "filament_is_support",
    "nozzle_temperature_initial_layer", "nozzle_temperature_range_low",
    "nozzle_temperature_range_high", "hot_plate_temp_initial_layer",
    "textured_plate_temp_initial_layer", "cool_plate_temp", "cool_plate_temp_initial_layer",
    "eng_plate_temp", "eng_plate_temp_initial_layer", "enable_pressure_advance",
    "pressure_advance", "fan_min_speed", "fan_max_speed", "fan_cooling_layer_time",
    "slow_down_for_layer_cooling", "slow_down_layer_time", "slow_down_min_speed",
    "close_fan_the_first_x_layers", "full_fan_speed_layer", "overhang_fan_speed",
    "overhang_fan_threshold", "enable_overhang_bridge_fan", "internal_bridge_fan_speed",
    "additional_cooling_fan_speed", "filament_retraction_length",
    "filament_retraction_speed", "filament_deretraction_speed",
    "filament_retraction_minimum_travel", "filament_retract_before_wipe",
    "filament_wipe", "filament_wipe_distance", "filament_z_hop", "filament_z_hop_types",
    "filament_retract_when_changing_layer", "filament_retract_length_toolchange",
    "filament_minimal_purge_on_wipe_tower", "filament_toolchange_delay",
    "filament_adhesiveness_category", "complete_print_exhaust_fan_speed",
    "during_print_exhaust_fan_speed", "filament_multitool_ramming",
    "filament_multitool_ramming_flow", "filament_multitool_ramming_volume",
    "supertack_plate_temp", "supertack_plate_temp_initial_layer",
)
# These are per-extruder settings in recent Orca profiles, not multiple spools.
# Never apply this selection to identity fields (type, name, colour).
VARIANT_KEYS = frozenset(EXTRA_KEYS) | {
    "nozzle_temperature", "hot_plate_temp", "textured_plate_temp", "bed_temperature",
}

def choose_variant(data):
    raw = data.get("filament_extruder_variant")
    if raw is None or raw == [] or raw == "":
        return None, 0, 0
    variants = raw if isinstance(raw, list) else [raw]
    if not all(isinstance(v, str) and v.strip() for v in variants):
        raise ValueError("Некорректный список вариантов экструдера")
    labels = [v.strip().casefold() for v in variants]
    if len(set(labels)) != len(labels):
        raise ValueError("Повторяющиеся варианты экструдера")
    if len(variants) == 1:
        return variants[0], 0, 1
    standard = [i for i,v in enumerate(labels) if v in ("direct drive standard", "standard")]
    if len(standard) != 1:
        raise ValueError("Несколько вариантов экструдера, но нет однозначного Direct Drive Standard")
    idx = standard[0]
    return variants[idx], idx, len(variants)

def scalar(data, key, default=None):
    v=data.get(key,default)
    if isinstance(v,list):
        if len(v)==1:
            v=v[0]
        elif key in VARIANT_KEYS:
            _,idx,count=choose_variant(data)
            if not count or len(v)!=count:return default
            v=v[idx]
        else:
            return default
    if v is None or isinstance(v,(dict,list)):return default
    if isinstance(v,bool):return "1" if v else "0"
    if isinstance(v,float) and not math.isfinite(v):return default
    return str(v)

def nozzle_sizes(data):
    names=data.get('compatible_printers',[])
    if not isinstance(names,list):names=[names]
    names=[str(x) for x in names]+[str(data.get('inherits','')),str(data.get('name',''))]
    return {float(x) for n in names for x in re.findall(r'(?<![\d.])(?:0[.,][2468])(?![\d.])',n.replace(',','.'))}

def parse(filepath, current, nozzle):
    if os.path.getsize(filepath)>2_000_000:raise ValueError("JSON превышает 2 МБ")
    with open(filepath,encoding='utf-8-sig') as file:
        data=json.load(file)
    if not isinstance(data,dict):raise ValueError("Нужен JSON одного профиля филамента")
    # Orca exports user profiles as inheritance deltas: filament_type may
    # be provided only by the named parent. Require filament-specific markers
    # before interpreting the parent or profile name as a material.
    kind=str(data.get("type","")).strip().casefold()
    if kind in {"machine","printer","process","print","print_settings"}:
        raise ValueError("Это профиль принтера или процесса, а не филамент")
    name=scalar(data,'name') or scalar(data,'filament_settings_id')
    markers=('filament_settings_id','filament_vendor','filament_flow_ratio',
             'filament_diameter','filament_id','filament_type','filament_extruder_variant')
    if not name or not (kind=="filament" or any(k in data for k in markers)):
        raise ValueError("Это не JSON профиля одного филамента (не принтер и не процесс)")
    if any(isinstance(data.get(k),list) and len(data[k])>1 for k in
           ('filament_type','filament_settings_id','filament_colour','default_filament_colour')):
        raise ValueError("Файл содержит несколько филаментов или цветов; выберите отдельный JSON")
    variant,idx,count=choose_variant(data)
    for k in VARIANT_KEYS:
        value=data.get(k)
        if isinstance(value,list) and len(value)>1 and (not count or len(value)!=count):
            raise ValueError(f"{k}: {len(value)} значений без соответствующих вариантов экструдера")
    raw=scalar(data,'filament_type')
    parent=scalar(data,'inherits') or ""
    # Match complete material tokens, not incidental substrings in a profile name.
    supported=re.compile(r'(?<![A-Z0-9])(?:PLA|PETG|PET-G|TPU|TPE|FLEX|PVA|BVOH|ABS|ASA|PA-CF|PA6|PA12|NYLON)(?![A-Z0-9])',re.I)
    notes=[]
    if not raw:
        # Prefer the base profile, then the filename/name for a standalone delta.
        match=supported.search(parent) or supported.search(name)
        if not match:
            raise ValueError("Не удалось определить тип филамента: нет filament_type и известного материала в inherits/name")
        raw=match.group(0)
        notes.append(f"тип из базового профиля: {raw.upper()}")
    elif not supported.search(raw):
        raise ValueError("Тип филамента не поддерживается: "+raw)
    typ=presets.match_filament_type(raw, f"{parent} {name}")
    sizes=nozzle_sizes(data)
    if sizes and float(nozzle) not in sizes:
        raise ValueError("Профиль для сопла "+'/'.join(f'{v:g}' for v in sorted(sizes))+" мм, выбрано "+f"{float(nozzle):g} мм. Переключите сопло во вкладке «Подгот.» и повторите импорт")
    db=presets.FILAMENT_DB[typ]
    if variant and count>1:
        notes.append(f"экструдер: {variant}")
    color=scalar(data,'filament_colour') or scalar(data,'default_filament_colour')
    if color and re.fullmatch(r'#[\da-fA-F]{6}(?:[\da-fA-F]{2})?',color):
        col=presets.hex_to_linear_rgb(color[:7])
    else:
        col=current['color'];notes.append("цвет оставлен прежним: в JSON нет RGB")
    def temp(keys,lo,hi,default):
        val=next((v for k in keys if (v:=scalar(data,k)) not in (None,'','nil','0')),None)
        if val is None:
            notes.append(f"{keys[0]} унаследовано/не задано: {default}°C по базе аддона");return default
        f=float(val)
        if not math.isfinite(f) or not lo<=f<=hi:raise ValueError("Некорректная температура "+keys[0])
        return round(f)
    nc=temp(('nozzle_temperature',),150,350,db['nozzle_c'])
    bc=temp(('textured_plate_temp','hot_plate_temp','bed_temperature'),20,130,db['bed_c'])
    name=str(name).strip()
    if not name or len(name)>1024:raise ValueError("Некорректное имя профиля")
    role=current['role']
    if scalar(data,'filament_is_support')=='1':role='SUPPORT'
    # Explicit selection of a normal filament releases a support-only role.
    elif role=='SUPPORT':role='ACCENT'
    return dict(name=name,profile=scalar(data,'filament_settings_id') or name,
                color=col,type=typ,nozzle_c=nc,bed_c=bc,role=role,enabled=True,
                profile_json=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':'))),notes

def decode(slot):
    try:
        d=json.loads(slot.get('profile_json') or '{}')
        return d if isinstance(d,dict) else {}
    except (ValueError,TypeError):
        return {}

def validate_sizes(slots, required, nozzle):
    for i in required:
        sizes=nozzle_sizes(decode(slots[i-1]))
        if sizes and float(nozzle) not in sizes:
            raise ValueError(f"T{i}: импортированный профиль несовместим с соплом {float(nozzle):g} мм")

def project_arrays(config, slots, required, nozzle):
    """Emit extra arrays only when all printing heads provide an explicit value.
    Empty/inactive entries are filled using one of the known values; no guessed
    settings for a head actually used to print. Core slot values remain authoritative.
    """
    required=set(required)
    if not required: return []
    profiles=[decode(s) for s in slots]
    validate_sizes(slots,required,nozzle)
    emitted=[]
    for k in EXTRA_KEYS:
        values=[scalar(d,k) for d in profiles]
        if k=='filament_is_support':
            values=['1' if s['role']=='SUPPORT' else '0' for s in slots]
        # Missing initial temperatures can be inferred from explicit per-head core values.
        if k=='nozzle_temperature_initial_layer':
            values=[v if v not in (None,'nil','') else str(s['nozzle_c']) for v,s in zip(values,slots)]
        if k in ('hot_plate_temp_initial_layer','textured_plate_temp_initial_layer'):
            values=[v if v not in (None,'nil','') else str(s['bed_c']) for v,s in zip(values,slots)]
        if any(values[i-1] in (None,'','nil') for i in required):continue
        if not any(profiles[i-1] for i in required):continue
        default=values[min(required)-1]
        config[k]=[v if v not in (None,'','nil') else default for v in values]
        emitted.append(k)
    # Preserve separate plate temperatures from profiles unless the user manually
    # changed the displayed bed value after import.
    for i,(s,d) in enumerate(zip(slots,profiles)):
        orig=scalar(d,'textured_plate_temp') or scalar(d,'hot_plate_temp')
        try: same=round(float(orig))==int(s['bed_c'])
        except (ValueError,TypeError):same=False
        if same:
            for k in ('hot_plate_temp','textured_plate_temp'):
                val=scalar(d,k)
                if val not in (None,'','nil'):config[k][i]=val
    return emitted

class U1CS_OT_import_filament(bpy.types.Operator):
    bl_idname="u1cs.import_filament"
    bl_label=english("Загрузить пластик из JSON")
    bl_description=english("Загрузить отдельный JSON профиля филамента в выбранную голову T1–T4")
    bl_options={'REGISTER','UNDO'}
    slot_idx:IntProperty(min=1,max=4,default=1)
    filepath:StringProperty(subtype='FILE_PATH')
    filter_glob:StringProperty(default="*.json",options={'HIDDEN'})
    def invoke(self,context,event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}
    def execute(self,context):
        from . import operators as op
        if (progress_state.PROGRESS['busy'] or m.is_modal_tool_active() or
                m.is_preview_active() or slot_editor.active(context)):
            self.report({'WARNING'},tr("Завершите текущую операцию или редактор цвета"))
            return {'CANCELLED'}
        p=context.scene.u1cs_props;i=self.slot_idx;old=p.get_slot(i)
        old_active=p.edit_active_toolhead
        try:
            new,notes=parse(bpy.path.abspath(self.filepath),old,p.nozzle_diameter)
        except (OSError,ValueError,TypeError,RuntimeError) as exc:
            self.report({'WARNING'},tr(str(exc)))
            return {'CANCELLED'}
        try:
            p.set_slot(i,**new)
            m.get_or_create_u1_material(p.get_slot(i))
            # Also update tagged variants that already exist in the scene.
            for mat in bpy.data.materials:
                if mat.get('u1cs_toolhead')==i and mat.is_editable:m.update_u1_material(mat,p.get_slot(i))
            p.edit_active_toolhead=str(i)
            p.palette_mode='MATCH_SPOOLS'
        except (ValueError,TypeError,RuntimeError) as exc:
            p.set_slot(i,**{k:v for k,v in old.items() if k!="idx"});p.edit_active_toolhead=old_active
            try:
                m.get_or_create_u1_material(old)
                for mat in bpy.data.materials:
                    if mat.get('u1cs_toolhead')==i and mat.is_editable:m.update_u1_material(mat,old)
            except Exception:pass
            self.report({'WARNING'},tr(str(exc)))
            return {'CANCELLED'}
        msg=f"T{i} · {new['name']}"
        if notes:msg+=" · "+"; ".join(notes)
        self.report({'INFO'},tr(msg));op._notify_ui(msg)
        op._tag_redraw(context)
        return {'FINISHED'}
