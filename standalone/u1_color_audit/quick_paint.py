# SPDX-License-Identifier: GPL-3.0-or-later
"""Global print palette / native paint-tool pie / first assignment to ordinary geometry."""

from .i18n import tr, english, items, prop_text, op_text
import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty
from . import mesh_engine as m, saved_model, lasso_paint as l, progress_state, slot_editor

GEOMETRY_TYPES={'MESH','CURVE','SURFACE','FONT','META'}

def ready(ctx):
    obj=ctx.active_object
    return bool(ctx.mode=='OBJECT' and obj and obj.type in GEOMETRY_TYPES
                and not m.is_service_obj(obj) and obj.select_get()
                and not obj.hide_get() and not obj.hide_viewport)

def idle(ctx):
    from . import head_presets
    return not (m.is_preview_active() or m.is_modal_tool_active() or
                progress_state.PROGRESS['busy'] or slot_editor.active(ctx) or head_presets.editor_active(ctx))

def target(p):
    t=int(p.edit_active_toolhead)
    if t not in {s['idx'] for s in p.get_active_slots(False)}:
        raise ValueError("Выберите включённую голову с ролью не «Поддержки»")
    return t

def is_workable(obj):
    return bool(obj and obj.type=='MESH' and not m.is_service_obj(obj) and obj.data and m.has_mesh_segments(obj)
                and obj.data.attributes.get('u1_tool_id') and obj.is_editable
                and obj.data.is_editable and obj.data.users==1 and not obj.data.shape_keys
                and not any(mod.show_viewport for mod in obj.modifiers) and len(obj.data.polygons))

def initial_arrays(mesh,t,region_key=None):
    n=len(mesh.polygons)
    tools=np.full(n,t,np.int32) if np.isscalar(t) else np.asarray(t,np.int32)
    a,b,ea,eb,_=m._uv_links(mesh,False)
    labels=m._face_components(tools if region_key is None else region_key,a,b,n)
    _,dense=np.unique(labels,return_inverse=True)
    flags=np.zeros(len(mesh.edges),bool)
    different=dense[a]!=dense[b]
    flags[ea[different]]=flags[eb[different]]=True
    return dense.astype(np.int32),len(np.unique(dense)),flags,tools

def new_paint_copy(ctx,source,t,mode="FILL",mapping=None):
    """Prepare an evaluated print copy. Original geometry, nodes and materials are untouched."""
    p=ctx.scene.u1cs_props
    mesh=None; obj=None
    former=ctx.view_layer.objects.active
    selected=list(ctx.selected_objects)
    hidden=source.hide_get()
    old_render=source.hide_render
    old_backup=source.get("u1cs_paint_backup")
    stats=[p.get_slot(i) for i in range(1,5)]
    old_mode=p.edit_view_mode
    try:
        # Keep exact mesh topology when there is nothing to evaluate.
        if source.type=='MESH' and not source.data.shape_keys and not any(mod.show_viewport for mod in source.modifiers):
            mesh=source.data.copy()
            for i,slot in enumerate(source.material_slots):
                if i<len(mesh.materials):mesh.materials[i]=slot.material
        else:
            dg=ctx.evaluated_depsgraph_get()
            evaluated=source.evaluated_get(dg)
            if any(mod.show_viewport and mod.type=="NODES" for mod in source.modifiers):
                if any(inst.is_instance and inst.parent and inst.parent.original==source for inst in dg.object_instances):
                    raise ValueError("Geometry Nodes содержит инстансы. Сначала добавьте Realize Instances, чтобы не потерять геометрию")
            mesh=bpy.data.meshes.new_from_object(evaluated,preserve_all_data_layers=True,depsgraph=dg)
        if mesh is None or not len(mesh.polygons):
            raise ValueError("Нет полигонов. Для Geometry Nodes сначала реализуйте инстансы")
        # No editable shape keys or groups in the print copy; keep UV and vertex data.
        obj=bpy.data.objects.new(source.name+"_U1_Paint",mesh)
        ctx.collection.objects.link(obj)
        obj.matrix_world=source.matrix_world.copy()
        for name in (m.SEG_ID_ATTR,'u1_tool_id','u1_fixed_tool'):
            attr=mesh.attributes.get(name)
            if attr is not None:mesh.attributes.remove(attr)
        # Previous cut / UV metadata from a copied U1 source must not identify an old mesh.
        for key in list(mesh.keys()):
            if str(key).startswith('u1_'):del mesh[key]
        from .model_workflow import arrays_for,link_origin
        labels,n,flags,tools=arrays_for(obj,p,mode,t,mapping)
        for name,arr in ((m.SEG_ID_ATTR,labels),('u1_tool_id',tools),('u1_fixed_tool',tools if mode!='AUTO' else np.zeros(len(tools),np.int32))):
            mesh.attributes.new(name,'INT','FACE').data.foreach_set('value',arr)
        mesh['u1_region_count']=n
        mesh['u1_join_uv']=False
        l._set_seams(mesh,flags)
        mesh.materials.clear()
        m.ensure_u1_materials_on_object(obj,p)
        mesh.polygons.foreach_set('material_index',tools-1)
        mesh.update()
        obj['u1cs_direct_paint']=True
        obj['u1cs_paint_source']=source.name
        obj['u1cs_root_name']=m.get_clean_root_name(source)
        # The source isn't an ORIG UV reference: evaluated topology may differ.
        for other in selected: other.select_set(False)
        link_origin(obj,source,True)
        obj.select_set(True);ctx.view_layer.objects.active=obj
        p.edit_view_mode='TOOLHEADS'
        l._stats(obj,tools,p)
        m._SEAM_CACHE['key']=None
        m.set_viewport_shading(ctx)
        return obj
    except Exception:
        if obj is not None:bpy.data.objects.remove(obj,do_unlink=True)
        if mesh is not None and mesh.users==0:bpy.data.meshes.remove(mesh)
        source.hide_set(hidden)
        if source.is_editable:
            source.hide_render=old_render
            if old_backup is None:
                if "u1cs_paint_backup" in source:del source["u1cs_paint_backup"]
            else:source["u1cs_paint_backup"]=old_backup
        for other in selected:other.select_set(True)
        ctx.view_layer.objects.active=former
        p.edit_view_mode=old_mode
        for s in stats:p.set_slot(s['idx'],pct=s['pct'],faces=s['faces'])
        raise

def paint_entire(ctx,obj,t):
    if not is_workable(obj):
        if obj.type=='MESH' and obj.data.get("u1_solid_joined",False):
            raise ValueError("Для заливки целого значка уберите модификаторы или сделайте сетку однопользовательской")
        if saved_model.kind(obj):raise ValueError("Сохранённая разметка требует отдельной редактируемой сетки; сначала восстановите её")
        return new_paint_copy(ctx,obj,t),True
    # Deliberate whole-object fill. The common transactional commit updates
    # pins and segment IDs, keeping manual divisions with auto-join off.
    from .export_3mf_u1 import BODY_HEAD, body_arrays
    physical=body_arrays(obj.data)
    old=m.read_mesh_toolheads(obj)
    from .model_workflow import guard_change,protected_heads
    guard_change(ctx.scene.u1cs_props,old,np.full(len(old),t,np.int32))
    if physical is not None:guard_change(ctx.scene.u1cs_props,physical[1],t)
    elif obj.get("u1cs_solid_head") in protected_heads(ctx.scene.u1cs_props) and obj.get("u1cs_solid_head")!=t:
        raise ValueError("Основная голова тела защищена")
    labels,n=m.read_mesh_segments(obj)
    tools=np.full(len(old),t,np.int32)
    flags=l._seams(obj.data)
    if ctx.scene.u1cs_props.edit_auto_join:
        # Whole-object fill is an explicit request; all same-colour neighbours join.
        from .region_edit import join_painted
        labels,n,flags=join_painted(obj.data,labels,tools,np.ones(len(old),bool),flags)
    l.commit_region_plan(ctx,obj,labels,n,flags,tools,np.ones(len(old),bool),semantic_update=False)
    if physical is not None:
        obj.data.attributes[BODY_HEAD].data.foreach_set("value",tools)
        obj.data.update()
    elif obj.get("u1cs_solid_group"):obj["u1cs_solid_head"]=t
    return obj,False

class U1CS_OT_paint_object(bpy.types.Operator):
    bl_idname="u1cs.paint_object"
    bl_label=english("Залить объект выбранной головой")
    bl_description=english("Залить активный объект целиком. Для обычной модели создаётся печатная копия без авто-сегментации")
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,ctx):return ready(ctx)
    def invoke(self,ctx,event):
        if not idle(ctx):
            self.report({'WARNING'},tr("Завершите прежнюю операцию"));return {'CANCELLED'}
        obj=ctx.active_object
        # A new one-colour copy is non-destructive; replacing an existing
        # multi-colour assignment needs explicit confirmation.
        if is_workable(obj) and len(np.unique(m.read_mesh_toolheads(obj)))>1:
            return ctx.window_manager.invoke_confirm(self,event)
        return self.execute(ctx)
    def execute(self,ctx):
        from . import operators as op
        if not ready(ctx) or not idle(ctx):
            self.report({'WARNING'},tr("Выберите видимую модель в режиме объекта и завершите прежнюю операцию"))
            return {'CANCELLED'}
        try:
            p=ctx.scene.u1cs_props;t=target(p)
            obj,created=paint_entire(ctx,ctx.active_object,t)
            p.active_tab='EDIT'
            p.seg_status="Покрас · "+obj.name
            msg=f"T{t} · "+("создана печатная копия" if created else "объект окрашен")
            self.report({'INFO'},tr(msg));op._notify_ui(msg);op._tag_redraw(ctx)
            return {'FINISHED'}
        except (ValueError,RuntimeError,MemoryError) as exc:
            self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

def can_prepare(ctx):
    return ready(ctx) and idle(ctx) and any(s['idx']==int(ctx.scene.u1cs_props.edit_active_toolhead) for s in ctx.scene.u1cs_props.get_active_slots(False))

def prepare(ctx):
    obj=ctx.active_object;p=ctx.scene.u1cs_props
    t=target(p)
    if is_workable(obj):return obj
    if saved_model.kind(obj):
        if (obj.type!='MESH' or obj.data.users!=1 or not obj.is_editable or not obj.data.is_editable
                or obj.data.shape_keys or any(mod.show_viewport for mod in obj.modifiers)):
            raise ValueError("Сохранённая покраска требует отдельной редактируемой сетки без модификаторов")
        saved_model.repair(obj,saved_model.read(obj))
        if not is_workable(obj):raise ValueError("Не удалось восстановить разметку")
        return obj
    return new_paint_copy(ctx,obj,t,mode="AUTO")

class U1CS_OT_prepare_for_paint(bpy.types.Operator):
    bl_idname="u1cs.prepare_for_paint"
    bl_label=english("Начать ручной покрас")
    bl_description=english("Подготовить копию выделенной модели, сохранив исходник. Сегментация и 3MF не обязательны")
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,ctx):return can_prepare(ctx)
    def execute(self,ctx):
        try:
            obj=prepare(ctx);p=ctx.scene.u1cs_props
            p.active_tab='EDIT';p.seg_status="Покрас · "+obj.name
            self.report({'INFO'},tr(p.seg_status));return {'FINISHED'}
        except (ValueError,RuntimeError,MemoryError) as exc:
            self.report({'WARNING'},tr(str(exc)));return {'CANCELLED'}

class U1CS_OT_paint_selected(bpy.types.Operator):
    bl_idname="u1cs.paint_selected"
    bl_label=english("Залить выделенные объекты")
    bl_description=english("Назначить выбранную голову всем выделенным объектам. Оригиналы новых объектов сохраняются")
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,ctx):return can_prepare(ctx) and len(ctx.selected_objects)>1
    def invoke(self,ctx,event):return ctx.window_manager.invoke_confirm(self,event)
    def execute(self,ctx):
        p=ctx.scene.u1cs_props;t=target(p);selected=list(ctx.selected_objects)
        former=ctx.active_object;done=[];errors=[]
        for ob in selected:
            if ob.type not in GEOMETRY_TYPES or m.is_service_obj(ob):continue
            try:
                work,_=paint_entire(ctx,ob,t);done.append(work)
            except (ValueError,RuntimeError,MemoryError) as exc:errors.append(f"{ob.name}: {exc}")
        if done:
            for ob in tuple(ctx.selected_objects):ob.select_set(False)
            for ob in done:ob.select_set(True)
            ctx.view_layer.objects.active=former if former in done else done[0]
            p.active_tab='EDIT'
            self.report({'WARNING'} if errors else {'INFO'},tr(f"Окрашено {len(done)} объектов"+(f"; пропущено {len(errors)}: "+errors[0] if errors else "")))
            return {'FINISHED'}
        self.report({'WARNING'},tr(errors[0] if errors else "Нет доступных объектов"));return {'CANCELLED'}

# The menu uses the already-tested tool operators, not a second paint engine.
ITEMS=[
    ('BRUSH','Кисть','brush_select','BRUSH_DATA',None),
    ('LASSO','Лассо','lasso_paint','SELECT_SET','FREE'),
    ('CURVE','Кривые Безье','lasso_paint','CURVE_BEZCURVE','POLY'),
    ('REGION','Залить сегмент','edit_paint_segment','MATERIAL',None),
    ('AREA','Площадь / сгладить','edit_area','MOD_SMOOTH',None),
    ('KNIFE','Ножницы','edit_split_segment','MOD_EDGESPLIT',None),
    ('MERGE','Объединить','edit_merge_segments','AUTOMERGE_ON',None),
]
class U1CS_OT_choose_paint_tool(bpy.types.Operator):
    bl_idname="u1cs.choose_paint_tool"
    bl_label=english("Выбрать инструмент окраски")
    tool:EnumProperty(items=items([(key,label,"") for key,label,_,_,_ in ITEMS]+[("PART","Деталь",""),("VOLUME","Объём",""),("SMART_FILL","Умная заливка",""),("FLOOR_FILL","Заполнить все углубления",""),("RELIEF_LASSO","Лассо по рельефу",""),("DETAIL_LASSO","Лассо по детали","")]))
    keep_lasso_shape:BoolProperty(default=False,options={'HIDDEN'})
    def invoke(self,ctx,event):
        if not idle(ctx):return {'CANCELLED'}
        from . import volume_paint,smart_ui
        p=ctx.scene.u1cs_props;key=self.tool
        if key=="LASSO" and p.edit_lasso_mode in ("RELIEF","DETAIL"):
            key={"RELIEF":"RELIEF_LASSO","DETAIL":"DETAIL_LASSO"}[p.edit_lasso_mode]
        if key=="VOLUME" and volume_paint.marked(ctx.active_object):
            p.active_tab='EDIT';p.edit_tool_tab='VOLUME'
            if volume_paint.can_preview(ctx):
                return {'FINISHED'} if 'CANCELLED' not in bpy.ops.u1cs.volume_paint('INVOKE_DEFAULT') else {'CANCELLED'}
            return {'FINISHED'}
        if not can_prepare(ctx):
            self.report({'WARNING'},tr("Выберите видимую модель и активную голову"));return {'CANCELLED'}
        if not ctx.region or ctx.region.type!='WINDOW' or not ctx.region_data:
            self.report({'WARNING'},tr("Запустите инструмент в окне 3D-вида"));return {'CANCELLED'}
        if not is_workable(ctx.active_object):
            result=bpy.ops.u1cs.prepare_for_paint('EXEC_DEFAULT')
            if 'FINISHED' not in result:return {'CANCELLED'}
        p.active_tab='EDIT'
        p.edit_tool_tab={'BRUSH':'BRUSH','LASSO':'LASSO','CURVE':'LASSO','REGION':'SEGMENTS',
                         'AREA':'AREA','KNIFE':'SEGMENTS','MERGE':'SEGMENTS','PART':'SEGMENTS','VOLUME':'VOLUME','SMART_FILL':'SEGMENTS','FLOOR_FILL':'SEGMENTS','RELIEF_LASSO':'LASSO','DETAIL_LASSO':'LASSO'}[key]
        smart_ui._STATE['scroll']=0.
        if key=="VOLUME":
            p.volume_target_object=ctx.active_object
            if not volume_paint.can_preview(ctx):
                self.report({'INFO'},tr("Назначьте фигуру покраски и переместите её на модель"));return {'FINISHED'}
            op="volume_paint"
        elif key=="PART":op="part_pick";p.edit_segment_detail=True;p.edit_segment_mode="DETAIL"
        elif key=="DETAIL_LASSO":
            p.edit_lasso_mode="DETAIL";op="detail_lasso"
        elif key=="RELIEF_LASSO":
            p.edit_lasso_mode="RELIEF";op="relief_lasso"
        elif key in ("SMART_FILL","FLOOR_FILL"):
            p.edit_segment_mode="SMART";op="smart_fill"
        else:
            _,_,op,_,shape=next(x for x in ITEMS if x[0]==key)
            if shape and not self.keep_lasso_shape:p.edit_lasso_shape=shape
            if key=="REGION":p.edit_segment_mode="REGION"
            if key in ("LASSO","CURVE"):p.edit_lasso_mode="SURFACE"
        fn=getattr(bpy.ops.u1cs,op)
        if not fn.poll():
            self.report({'WARNING'},tr("Инструмент недоступен в текущем виде"));return {'CANCELLED'}
        result=fn('INVOKE_DEFAULT',batch_floor=(key=='FLOOR_FILL')) if key in ('SMART_FILL','FLOOR_FILL') else fn('INVOKE_DEFAULT')
        return {'FINISHED'} if 'CANCELLED' not in result else {'CANCELLED'}

class U1CS_MT_paint_pie(bpy.types.Menu):
    bl_idname="U1CS_MT_paint_pie"
    bl_label=english("U1 · Инструменты окраски")
    def draw(self,ctx):
        p=ctx.scene.u1cs_props
        pie=self.layout.menu_pie()
        pie.operator_context='INVOKE_REGION_WIN'
        usable=can_prepare(ctx)
        for key,label,_,icon,_ in ITEMS:
            row=pie.row()
            row.enabled=usable
            row.operator('u1cs.choose_paint_tool',text=tr(label),icon=icon).tool=key
        from . import volume_paint
        row=pie.row()
        row.enabled=usable or (volume_paint.marked(ctx.active_object) and idle(ctx))
        row.operator("u1cs.choose_paint_tool",text=tr("Покраска объёмом"),icon="MOD_BOOLEAN").tool="VOLUME"

# Native pie hotkey is scoped to Object Mode. Do not bind F3 (Blender search).
PIE_SHORTCUT="Shift+Q"
_keymaps=[]
_menu_registered=False
_center_timer=None

def _view_bounds(ctx, region):
    """Free drawing rectangle in WINDOW coordinates, excluding sidebar overlays."""
    left, right = region.x, region.x + region.width
    bottom, top = region.y, region.y + region.height
    area=ctx.area
    for r in area.regions:
        if r.type not in {'UI','TOOLS'} or r.width<=1:
            continue
        if r.type=='UI' and left < r.x < right:
            right=min(right,r.x)
        elif r.type=='TOOLS' and left < r.x+r.width < right:
            left=max(left,r.x+r.width)
    from . import smart_ui
    if smart_ui.is_visible(ctx,area):
        scale=ctx.preferences.system.ui_scale or 1.0
        # The card is drawn over WINDOW rather than a native sidebar region.
        card_left=region.x+region.width-int((smart_ui._CARD_W+smart_ui._TAB_STRIP)*scale)
        if left+40 < card_left < right:
            right=card_left
    # If the viewport is unusually narrow, use the actual WINDOW region.
    if right-left<80:
        left,right=region.x,region.x+region.width
    return left,right,bottom,top

def _center_position(ctx,region):
    left,right,bottom,top=_view_bounds(ctx,region)
    return int((left+right)*.5),int((bottom+top)*.5)

def _cancel_center_timer():
    global _center_timer
    timer=_center_timer
    _center_timer=None
    if timer is not None and bpy.app.timers.is_registered(timer):
        bpy.app.timers.unregister(timer)

def _open_centered(ctx,region):
    """Move the pie away from the card; use fresh event state after the warp."""
    global _center_timer
    from . import history,smart_ui
    _cancel_center_timer()
    window=ctx.window
    win_key,area_key,reg_key=window.as_pointer(),ctx.area.as_pointer(),region.as_pointer()
    obj_key=ctx.active_object.as_pointer()
    generation=history.generation
    x,y=_center_position(ctx,region)
    smart_ui.release_for_popup(ctx)
    window.cursor_warp(x,y)

    def launch():
        global _center_timer
        _center_timer=None
        if history.generation!=generation or smart_ui._STATE["quit"]:
            return None
        try:
            # Never retain RNA pointers across a timer / undo / workspace change.
            for win in bpy.context.window_manager.windows:
                if win.as_pointer()!=win_key:continue
                for area in win.screen.areas:
                    if area.type!='VIEW_3D' or area.as_pointer()!=area_key:continue
                    reg=next((r for r in area.regions if r.type=='WINDOW' and r.as_pointer()==reg_key),None)
                    if reg is None:return None
                    with bpy.context.temp_override(window=win,area=area,region=reg):
                        c=bpy.context
                        if (ready(c) and idle(c) and c.active_object.as_pointer()==obj_key):
                            bpy.ops.wm.call_menu_pie('INVOKE_DEFAULT',name='U1CS_MT_paint_pie')
                    return None
        except (RuntimeError,ReferenceError) as exc:
            smart_ui.push_note(str(exc)[:68],is_error=True)
        return None
    _center_timer=launch
    bpy.app.timers.register(launch,first_interval=.06)
    return {'FINISHED'}

class U1CS_OT_paint_pie(bpy.types.Operator):
    bl_idname="u1cs.paint_pie"
    bl_label=english("U1 · Круговое меню инструментов окраски")
    bl_description=english("Shift+Q: открыть инструменты U1 прямо у курсора в 3D-виде. Кнопка панели открывает меню в свободной части вида")
    from_panel:BoolProperty(default=False,options={'HIDDEN','SKIP_SAVE'})
    @classmethod
    def poll(cls,ctx):
        return bool(ctx.area and ctx.area.type=='VIEW_3D' and (ready(ctx) or bool(ctx.active_object and ctx.active_object.get("u1cs_volume_mask"))))
    def invoke(self,ctx,event):
        if not idle(ctx):
            self.report({'WARNING'},tr("Завершите прежнюю операцию"));return {'CANCELLED'}
        region=ctx.region if ctx.region is not None and ctx.region.type=='WINDOW' else next((r for r in ctx.area.regions if r.type=='WINDOW' and r.width>0),None)
        if region is None or ctx.window is None:
            return {'CANCELLED'}
        from . import smart_ui
        left,right,bottom,top=_view_bounds(ctx,region)
        outside=event is not None and not (left<=event.mouse_x<right and bottom<=event.mouse_y<top)
        panel=self.from_panel or (ctx.region is not None and ctx.region.type!='WINDOW')
        if panel or outside:
            try:return _open_centered(ctx,region)
            except (RuntimeError,ReferenceError) as exc:
                self.report({'WARNING'},tr(f"Наведите курсор на модель и нажмите {PIE_SHORTCUT}: {exc}"))
                return {'CANCELLED'}
        _cancel_center_timer()
        smart_ui.release_for_popup(ctx)
        with ctx.temp_override(window=ctx.window,area=ctx.area,region=region):
            return bpy.ops.wm.call_menu_pie('INVOKE_DEFAULT',name='U1CS_MT_paint_pie')
    def execute(self,ctx):
        return self.invoke(ctx,None)

def _draw_object_menu(self,ctx):
    # F3 searches native menu entries, not only registered Python operators.
    self.layout.separator()
    row=self.layout.row()
    row.operator_context='INVOKE_REGION_WIN'
    row.operator("u1cs.paint_pie",text=tr("U1 · Круговое меню инструментов окраски"),icon='BRUSH_DATA')

def register_access():
    global _menu_registered
    if not _menu_registered:
        bpy.types.VIEW3D_MT_object.append(_draw_object_menu)
        _menu_registered=True
    wm=bpy.context.window_manager
    cfg=getattr(wm.keyconfigs,'addon',None) if wm else None
    if cfg and not _keymaps:
        km=cfg.keymaps.new(name="Object Mode",space_type='EMPTY',region_type='WINDOW')
        kmi=km.keymap_items.new("u1cs.paint_pie",'Q','PRESS',shift=True)
        _keymaps.append((km,kmi))

def unregister_access():
    global _menu_registered
    _cancel_center_timer()
    for km,kmi in _keymaps:
        try:km.keymap_items.remove(kmi)
        except (RuntimeError,ReferenceError):pass
    _keymaps.clear()
    if _menu_registered:
        try:bpy.types.VIEW3D_MT_object.remove(_draw_object_menu)
        except (RuntimeError,ValueError):pass
        _menu_registered=False

CLASSES=(U1CS_OT_prepare_for_paint,U1CS_OT_paint_selected,U1CS_OT_paint_object,U1CS_OT_choose_paint_tool,U1CS_MT_paint_pie,U1CS_OT_paint_pie)
