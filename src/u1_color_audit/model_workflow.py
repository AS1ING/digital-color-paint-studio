# SPDX-License-Identifier: GPL-3.0-or-later
"""Model-first workflow, material mapping and non-destructive colour utilities."""

from .i18n import tr, english, items, prop_text, op_text
import bpy
import numpy as np
from bpy.props import EnumProperty, IntProperty, StringProperty, FloatVectorProperty, CollectionProperty
from . import mesh_engine as m, saved_model

HEADS=[(str(i),f"T{i}","") for i in range(1,5)]

def color_source(obj):
    if not obj or obj.type!='MESH':return "NONE"
    me=obj.data
    if me.uv_layers.active and any(m._find_diffuse_image(s.material) is not None for s in obj.material_slots):
        return "TEXTURE"
    if any(a.name!=m.SEG_COL_ATTR and a.domain in {'POINT','CORNER'} for a in me.color_attributes):
        return "VERTEX"
    if any(s.material is not None for s in obj.material_slots):return "MATERIALS"
    return "NONE"

SOURCE_LABELS={"TEXTURE":"UV-текстура","VERTEX":"Цвета вершин","MATERIALS":"Материалы Blender","NONE":"Без исходного цвета"}

def nearest(rgb,p):
    slots=p.get_active_slots(False)
    if not slots:raise ValueError("Нет включённых модельных голов")
    dst=m.linear_rgb_to_lab_np(np.asarray([s['color'] for s in slots],np.float32))
    nums=np.asarray([s['idx'] for s in slots],np.int32)
    rgb=np.asarray(rgb,np.float32).reshape(-1,3)
    out=np.empty(len(rgb),np.int32)
    for i in range(0,len(rgb),65536):
        f=m.linear_rgb_to_lab_np(rgb[i:i+65536])
        out[i:i+len(f)]=nums[np.argmin(np.sum((f[:,None]-dst[None])**2,axis=2),axis=1)]
    return out

def base_head(p,target=None):
    heads=[s['idx'] for s in p.get_active_slots(False)]
    if not heads:raise ValueError("Нет включённых модельных голов")
    if p.manual_base_head!="AUTO":
        h=int(p.manual_base_head)
        if h not in heads:raise ValueError("Голова основы отключена или используется для поддержек")
        return h
    return next((h for h in heads if h!=target),heads[0])

def material_indices(obj):
    idx=np.empty(len(obj.data.polygons),np.int32)
    obj.data.polygons.foreach_get('material_index',idx)
    return idx

def material_rows(obj,p):
    idx=material_indices(obj)
    keys,counts=np.unique(idx,return_counts=True)
    colors=[];names=[]
    for i in keys:
        mat=obj.material_slots[int(i)].material if i<len(obj.material_slots) else None
        colors.append(m._get_mat_linear_rgb(mat))
        names.append(mat.name if mat else "Без материала")
    heads=nearest(colors,p)
    return [(int(i),name,int(n),tuple(c),int(h)) for i,name,n,c,h in zip(keys,names,counts,colors,heads)]

def arrays_for(obj,p,mode="AUTO",head=None,mapping=None):
    """Independent connected region IDs based on source, independent of printing head."""
    n=len(obj.data.polygons)
    from . import quick_paint as q
    if mode=="FILL":
        tools=np.full(n,head,np.int32);region_key=tools
    elif mode=="MAP":
        material=material_indices(obj)
        if not set(np.unique(material)).issubset(mapping):
            raise ValueError("Добавились новые слоты материалов; откройте сопоставление заново")
        tools=np.zeros(n,np.int32)
        for k,t in mapping.items():tools[material==int(k)]=int(t)
        region_key=material
    else:
        source=color_source(obj)
        if p.manual_base_head!='AUTO' or source=='NONE':
            tools=np.full(n,base_head(p,head),np.int32);region_key=tools
        elif source=='MATERIALS':
            rows=material_rows(obj,p); material=material_indices(obj)
            tools=np.zeros(n,np.int32)
            for k,_,_,_,t in rows:tools[material==k]=t
            region_key=material
        else:
            rgb,_=m.extract_face_linear_colors(obj,source)
            tools=nearest(rgb,p);region_key=tools
    if not set(np.unique(tools)).issubset({s['idx'] for s in p.get_active_slots(False)}):
        raise ValueError("Назначена отключённая голова или пластик поддержки")
    return q.initial_arrays(obj.data,tools,region_key)

def protected_heads(p):
    return [i for i in range(1,5) if getattr(p,f'edit_protect_t{i}',False)]

def guard_change(p,old,new):
    heads=protected_heads(p)
    if not heads:return
    old=np.asarray(old);new=np.asarray(new)
    locked=np.isin(old,heads)&(old!=new)
    if np.any(locked):
        blocked=", ".join(f"T{i}" for i in np.unique(old[locked]))
        raise ValueError("Защищён цвет "+blocked+" — снимите защиту перед изменением")

def source_of(obj):
    if not obj:return None
    ref=obj.get("u1cs_paint_source_ref")
    if isinstance(ref,bpy.types.Object) and ref!=obj:return ref
    for key in ("u1cs_orig_name","u1cs_paint_source","u1_before_cut"):
        name=obj.get(key)
        ref=bpy.data.objects.get(name) if isinstance(name,str) else None
        if ref and ref!=obj:return ref
    return None

def root_source(obj):
    seen=set()
    cur=obj
    while cur is not None and cur.as_pointer() not in seen:
        seen.add(cur.as_pointer())
        parent=source_of(cur)
        if parent is None:return cur if cur!=obj else None
        cur=parent
    return source_of(obj)

def source_state(src,ctx):
    return (src.hide_get(),src.hide_render,src.get("u1cs_paint_backup"),
            tuple(ctx.selected_objects),ctx.view_layer.objects.active)

def discard_copy(ctx,src,work,state):
    hidden,render,backup,selected,active=state
    mesh=work.data if work else None
    if work:bpy.data.objects.remove(work,do_unlink=True)
    if mesh and mesh.users==0:bpy.data.meshes.remove(mesh)
    if src.is_editable:
        src.hide_render=render
        if backup is None:
            if "u1cs_paint_backup" in src:del src["u1cs_paint_backup"]
        else:src["u1cs_paint_backup"]=backup
    src.hide_set(hidden)
    for o in tuple(ctx.selected_objects):o.select_set(False)
    for o in selected:o.select_set(True)
    ctx.view_layer.objects.active=active

def link_origin(work,source,hidden=True):
    # ID pointer survives renaming as well as .blend serialization.
    work["u1cs_paint_source_ref"]=source
    work["u1cs_paint_source"]=source.name
    if hidden and source.is_editable:
        source["u1cs_paint_backup"]=True
        source.hide_render=True
    if hidden:source.hide_set(True)

def seg_copy(ctx,source,suffix):
    """Clone the exact topology used by analysis. Never mutate the source mesh."""
    mode=ctx.scene.u1cs_props.seg_copy_mode
    if mode=="SIDE":
        work=m.create_right_shifted_duplicate(source,ctx,suffix=suffix,preserve_source=True)
        if source.get("u1cs_solid_group"):
            # Physical assembly siblings must not be exported alongside a shifted copy.
            import uuid
            work["u1cs_solid_group"]=uuid.uuid4().hex
        link_origin(work,source,False)
        return work
    work=source.copy();work.data=source.data.copy()
    work.name=m.get_clean_root_name(source)+"_"+suffix
    for coll in source.users_collection:coll.objects.link(work)
    if not work.users_collection:ctx.collection.objects.link(work)
    work.matrix_world=source.matrix_world.copy()
    work["u1cs_root_name"]=m.get_clean_root_name(source)
    for key in ("u1cs_paint_backup","u1cs_volume_backup"):
        if key in work:del work[key]
    work["u1cs_is_orig"]=False
    work.hide_render=False;work.hide_set(False)
    for o in tuple(ctx.selected_objects):o.select_set(False)
    link_origin(work,source,True)
    work.select_set(True);ctx.view_layer.objects.active=work
    return work

class U1CS_MaterialRow(bpy.types.PropertyGroup):
    slot_index:IntProperty()
    material_name:StringProperty()
    faces:IntProperty()
    color:FloatVectorProperty(size=3,subtype='COLOR',min=0,max=1)
    head:EnumProperty(items=items(HEADS))

class U1CS_OT_material_map(bpy.types.Operator):
    bl_idname="u1cs.material_map"
    bl_label=english("Сопоставить материалы и головки")
    bl_description=english("Каждый материал Blender становится отдельной областью. Назначьте соответствующий пластик T1–T4")
    bl_options={'REGISTER','UNDO'}
    rows:CollectionProperty(type=U1CS_MaterialRow,options={'SKIP_SAVE'})
    source_name:StringProperty(options={'HIDDEN','SKIP_SAVE'})
    source_signature:StringProperty(options={'HIDDEN','SKIP_SAVE'})
    page:IntProperty(name=english("Страница"),min=1,default=1,options={'SKIP_SAVE'})
    @classmethod
    def poll(cls,ctx):
        from . import quick_paint as q
        return bool(q.ready(ctx) and q.idle(ctx) and ctx.active_object.type=='MESH'
                    and not saved_model.kind(ctx.active_object) and len(ctx.active_object.data.polygons))
    def invoke(self,ctx,event):
        obj=ctx.active_object;p=ctx.scene.u1cs_props
        if any(mod.show_viewport for mod in obj.modifiers) or obj.data.shape_keys:
            self.report({'WARNING'},tr("Для точного сопоставления сначала подготовьте видимую сетку без модификаторов"));return {'CANCELLED'}
        try:
            self.rows.clear();self.page=1;self.source_name=obj.name
            self.source_signature=self._signature(obj)
            for i,name,n,c,h in material_rows(obj,p):
                row=self.rows.add();row.slot_index=i;row.material_name=name;row.faces=n;row.color=c;row.head=str(h)
            return ctx.window_manager.invoke_props_dialog(self,width=520)
        except (ValueError,RuntimeError,MemoryError) as exc:
            self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}
    def _signature(self,obj):
        from .operators import _uv_fingerprint
        return _uv_fingerprint(obj.data).hex()+"|"+repr([s.material.name if s.material else "" for s in obj.material_slots])
    def draw(self,ctx):
        lay=self.layout;p=ctx.scene.u1cs_props
        lay.label(text=tr("Материал Blender → головка принтера"),icon='MATERIAL')
        heads=lay.row(align=True)
        for i in range(1,5):
            slot=p.get_slot(i);col=heads.column(align=True)
            col.template_node_socket(color=(*slot['color'],1.));col.label(text=tr(f"T{i} · {slot['name'][:13]}"))
        pages=max(1,(len(self.rows)+9)//10)
        page=min(self.page,pages);start=(page-1)*10
        for row in list(self.rows)[start:start+10]:
            r=lay.row(align=True);r.template_node_socket(color=(*row.color,1.))
            r.label(text=tr(f"{row.material_name[:25]} · {row.faces:,}"))
            r.prop(row,"head",expand=True, text=prop_text(row,"head"))
        if pages>1:
            lay.prop(self,"page",text=tr(f"Страница (1–{pages})"))
        lay.label(text=tr("Оригинал сохранится; сегменты разных материалов не сливаются."),icon='INFO')
        lay.label(text=tr("Выключенные головы и поддержки назначать нельзя."))
    def execute(self,ctx):
        from . import quick_paint as q,operators as op
        obj=ctx.active_object;p=ctx.scene.u1cs_props
        try:
            if not self.source_name or obj.name!=self.source_name or self._signature(obj)!=self.source_signature:
                raise ValueError("Модель изменилась. Откройте сопоставление заново")
            mapping={row.slot_index:int(row.head) for row in self.rows}
            work=q.new_paint_copy(ctx,obj,next(iter(mapping.values())),mode="MAP",mapping=mapping)
            p.active_tab='EDIT';p.edit_tool_tab='SEGMENTS';p.seg_status="Материалы · "+work.name
            self.report({'INFO'},tr(f"{len(mapping)} материалов · {work.data['u1_region_count']} сегментов"))
            op._tag_redraw(ctx);return {'FINISHED'}
        except (ValueError,RuntimeError,MemoryError) as exc:
            self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

class U1CS_OT_replace_head(bpy.types.Operator):
    bl_idname="u1cs.replace_head"
    bl_label=english("Заменить цвет во всём объекте")
    bl_description=english("Переназначить все грани и внутренние объёмы исходной головы, сохранив сегменты")
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,ctx):
        from . import quick_paint as q
        return q.is_workable(ctx.active_object) and q.idle(ctx) and ctx.mode=='OBJECT'
    def execute(self,ctx):
        from . import quick_paint as q,lasso_paint as l
        from .export_3mf_u1 import body_arrays,BODY_HEAD
        obj=ctx.active_object;p=ctx.scene.u1cs_props
        try:
            old=m.read_mesh_toolheads(obj);src=int(p.edit_replace_from);dst=q.target(p)
            if src==dst:raise ValueError("Выберите разные исходную и целевую головы")
            new=old.copy();changed=old==src;new[changed]=dst
            body=body_arrays(obj.data)
            bodychange=body is not None and np.any(body[1]==src)
            separate=obj.get("u1cs_solid_head")==src
            if (bodychange or separate) and src in protected_heads(p):
                raise ValueError(f"T{src} защищена")
            if not changed.any() and not bodychange and not separate:raise ValueError(f"На объекте нет T{src}")
            guard_change(p,old,new)
            lab,n=m.read_mesh_segments(obj)
            if changed.any():l.commit_region_plan(ctx,obj,lab,n,l._seams(obj.data),new,changed)
            if bodychange:
                h=body[1];h[h==src]=dst;obj.data.attributes[BODY_HEAD].data.foreach_set("value",h);obj.data.update()
            elif separate:obj["u1cs_solid_head"]=dst
            q.l._stats(obj,new,p)
            self.report({'INFO'},tr(f"T{src} → T{dst} · {int(changed.sum()):,} граней"));return {'FINISHED'}
        except (ValueError,RuntimeError,MemoryError) as exc:
            self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

class U1CS_OT_isolate_head(bpy.types.Operator):
    bl_idname="u1cs.isolate_head"
    bl_label=english("Показать только выбранную голову")
    bl_description=english("Временный просмотр только граней активной головки. Esc возвращает модель; разметка не меняется")
    @classmethod
    def poll(cls,ctx):
        from . import quick_paint as q
        return q.is_workable(ctx.active_object) and q.idle(ctx) and ctx.mode=='OBJECT'
    def execute(self,ctx):
        try:
            obj=ctx.active_object;p=ctx.scene.u1cs_props;head=int(p.edit_active_toolhead)
            snap=saved_model.read(obj)
            if not np.any(snap['tools']==head):raise ValueError(f"На объекте нет T{head}")
            p.active_tab='EDIT';p.seg_preview_mode='TOOLHEADS';p.seg_explode_amount=0.
            m.start_preview_session(ctx,obj,None,None,None,saved=snap,isolate_head=head)
            self.report({'INFO'},tr(f"Изоляция T{head}. Esc — вернуть всю модель"))
            return {'FINISHED'}
        except (ValueError,RuntimeError,MemoryError) as exc:
            m.cancel_preview(ctx);self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

class U1CS_OT_compare_original(bpy.types.Operator):
    bl_idname="u1cs.compare_original"
    bl_label=english("Сравнить с исходником")
    bl_description=english("Показать исходную модель или вернуться к окрашенной. Не меняет геометрию")
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,ctx):
        from . import quick_paint as q
        p=ctx.scene.u1cs_props
        return ctx.mode=='OBJECT' and q.idle(ctx) and bool(p.compare_work or source_of(ctx.active_object))
    def execute(self,ctx):
        p=ctx.scene.u1cs_props;work=p.compare_work
        if work:
            source=p.compare_source
            if source and source.name in ctx.view_layer.objects:
                source.hide_set(p.compare_source_hidden)
                if not p.compare_source_hidden:source.select_set(p.compare_source_selected)
            p.compare_work=None;p.compare_source=None
            if work.name in ctx.view_layer.objects:
                work.hide_set(False);work.select_set(True);ctx.view_layer.objects.active=work
            return {'FINISHED'}
        work=ctx.active_object;source=root_source(work)
        if not source or source.name not in ctx.view_layer.objects or source.hide_viewport:
            self.report({'WARNING'},tr("Исходный объект не виден в этом View Layer"));return {'CANCELLED'}
        if work.get("u1cs_solid_group") and not work.data.get("u1_solid_joined",False):
            self.report({'WARNING'},tr("Сравнение доступно для единого значка, а не для отдельной части сборки"));return {'CANCELLED'}
        p.compare_work=work;p.compare_source=source
        p.compare_source_hidden=source.hide_get();p.compare_source_selected=source.select_get()
        work.hide_set(True);source.hide_set(False);source.select_set(True)
        ctx.view_layer.objects.active=source
        self.report({'INFO'},tr("Исходник. Нажмите «Вернуться к покрасу»"));return {'FINISHED'}

class U1CS_OT_check_color_detail(bpy.types.Operator):
    bl_idname="u1cs.check_color_detail"
    bl_label=english("Проверить мелкие цветовые участки")
    bl_description=english("Найти связные цветовые области меньше заданного порога площади; ничего не перекрашивает")
    report_text:StringProperty(options={'HIDDEN','SKIP_SAVE'})
    @classmethod
    def poll(cls,ctx):
        from . import quick_paint as q
        return q.is_workable(ctx.active_object) and q.idle(ctx)
    def invoke(self,ctx,event):
        obj=ctx.active_object;p=ctx.scene.u1cs_props
        tools=m.read_mesh_toolheads(obj);me=obj.data
        a,b,_,_,_=m._uv_links(me,bool(me.get("u1_join_uv",False)))
        lab=m._face_components(tools,a,b,len(tools))
        _,dense=np.unique(lab,return_inverse=True)
        area=m.compute_mesh_areas_mm2(obj,ctx.scene)
        sums=np.bincount(dense,weights=area)
        grouphead=np.zeros(len(sums),np.int32);grouphead[dense]=tools
        tiny=sums<p.min_island_area_mm2
        self.report_text="\n".join(f"T{i}: {int(np.sum(tiny&(grouphead==i)))} мелких областей" for i in range(1,5))
        return ctx.window_manager.invoke_props_dialog(self,width=400)
    def draw(self,ctx):
        p=ctx.scene.u1cs_props
        self.layout.label(text=tr(f"Порог: {p.min_island_area_mm2:.2f} мм² · сопло {p.nozzle_diameter} мм"))
        for line in self.report_text.splitlines():self.layout.label(text=tr(line))
        self.layout.label(text=tr("Оценка площади, не проверка траекторий слайсера."),icon='INFO')
    def execute(self,ctx):return {'FINISHED'}

CLASSES=(U1CS_MaterialRow,U1CS_OT_material_map,U1CS_OT_replace_head,U1CS_OT_isolate_head,
         U1CS_OT_compare_original,U1CS_OT_check_color_detail)
