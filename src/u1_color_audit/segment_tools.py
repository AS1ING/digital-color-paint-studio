# SPDX-License-Identifier: GPL-3.0-or-later
"""Pick whole regions, combine them or cut one with a stroke in the viewport."""

from .i18n import tr, english, items, prop_text, op_text
import bpy
import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader
from . import mesh_engine as m, lasso_paint as l, straight_cut as cut, stroke, progress_state, presets

_RUN = {'RUNNING_MODAL'}


def _boundary(me, old, new, touched):
    """Update only edges whose region relation actually changed, including paired UV edges."""
    flags = l._seams(me)
    a,b,ea,eb,_ = m._uv_links(me, bool(me.get('u1_join_uv',False)), subset=touched)
    now = new[a] != new[b]
    changed = (old[a] != old[b]) != now
    flags[ea[changed]] = flags[eb[changed]] = now[changed]
    return flags


def _write_labels(obj, labels, count, flags, p):
    me = obj.data
    me.attributes[m.SEG_ID_ATTR].data.foreach_set("value", labels)
    me["u1_region_count"] = count
    obj["u1cs_seam_stamp"] = int(obj.get("u1cs_seam_stamp",0))+1
    l._set_seams(me, flags)
    me.update()
    m._SEAM_CACHE["key"] = None
    if p.edit_show_seams:
        m._cache_committed_seams(obj, flags)


def split_mask(ctx, obj, mask, sid):
    """Called on a new mesh with inherited face attributes. Neither pins nor colour change."""
    lab, count = m.read_mesh_segments(obj)
    touched = lab == sid
    if not mask.any() or mask[~touched].any() or mask.sum() >= touched.sum():
        raise ValueError("Линия должна разделять выбранный сегмент на две области")
    new = lab.copy()
    new[mask] = count
    flags = _boundary(obj.data, lab, new, touched)
    p = ctx.scene.u1cs_props
    _write_labels(obj, new, count+1, flags, p)
    if p.edit_view_mode == 'SEGMENTS':
        m.write_seg_color_attr(obj, new, count+1)
    l._stats(obj, m.read_mesh_toolheads(obj), p)
    return int(mask.sum())


def _apply(ctx, obj, labels, n, tools, mapping, merge=False):
    """Apply one confirmed edit, with rollback if updating the Blender data fails."""
    from . import operators as op
    me, p = obj.data, ctx.scene.u1cs_props
    old_mat = l._materials(me)
    saved = op._protected(me)
    new = tools.copy()
    lut = np.zeros(n, np.int32)
    for sid, target in mapping.items():
        lut[sid] = target
    replace = lut[labels]
    touched = replace != 0
    new[touched] = replace[touched]
    from .model_workflow import guard_change
    guard_change(p,tools,new)
    fixed = saved.copy()
    fixed[touched] = new[touched]
    if not merge and p.edit_auto_join:
        from .region_edit import join_painted
        flags=l._seams(me)
        updated,count,flags=join_painted(me,labels,new,touched,flags)
        if (np.array_equal(updated,labels) and np.array_equal(new,tools)
                and np.array_equal(fixed,saved)):
            return False
        return bool(l.commit_region_plan(ctx,obj,updated,count,flags,new,touched))
    if merge:
        old_seams = l._seams(me)
        prev = l._get(me.attributes[m.SEG_ID_ATTR].data,'value')
        updated = labels.copy()
        updated[touched] = next(iter(mapping))
        present = np.bincount(updated, minlength=n) > 0
        updated = (np.cumsum(present, dtype=np.int32)-1)[updated]
        flags = _boundary(me, labels, updated, touched)
        old_stamp, old_count = obj.get('u1cs_seam_stamp'), me.get('u1_region_count')
    elif np.array_equal(new, tools) and np.array_equal(fixed, saved):
        return False
    created = []
    prev_mode = p.edit_view_mode
    stats = [p.get_slot(i) for i in range(1,5)]
    slots = list(me.materials)
    try:
        for name, arr in [('u1_tool_id',new),('u1_fixed_tool',fixed)]:
            if me.attributes.get(name) is None:
                me.attributes.new(name,'INT','FACE')
                created.append(name)
            me.attributes[name].data.foreach_set("value",arr)
        if merge:
            _write_labels(obj,updated,int(present.sum()),flags,p)
        if merge and prev_mode=='SEGMENTS':
            m.write_seg_color_attr(obj,updated,int(present.sum()))
        else:
            if prev_mode!='TOOLHEADS':
                p.edit_view_mode='TOOLHEADS'
            if len(slots)<4 or any(mat is None or mat.get('u1cs_toolhead')!=i
                                    for i,mat in enumerate(slots[:4],1)):
                m.ensure_u1_materials_on_object(obj,p)
            l._set_materials(me,new-1)
            m.set_viewport_shading(ctx)
        me.update()
        l._stats(obj,new,p)
        return True
    except Exception:
        for name, arr in [('u1_tool_id',tools),('u1_fixed_tool',saved)]:
            if name in created:
                me.attributes.remove(me.attributes[name])
            elif me.attributes.get(name) is not None:
                me.attributes[name].data.foreach_set("value",arr)
        if merge:
            me.attributes[m.SEG_ID_ATTR].data.foreach_set("value",prev)
            l._set_seams(me,old_seams)
            for db,key,value in ((obj,'u1cs_seam_stamp',old_stamp),(me,'u1_region_count',old_count)):
                if value is not None:
                    db[key]=value
                elif key in db:
                    del db[key]
            m._SEAM_CACHE['key']=None
            if prev_mode=='SEGMENTS':
                m.write_seg_color_attr(obj,labels,n)
        if p.edit_view_mode!=prev_mode:
            p.edit_view_mode=prev_mode
        if list(me.materials)!=slots:
            me.materials.clear()
            for mat in slots:
                me.materials.append(mat)
        l._set_materials(me,old_mat)
        me.update()
        for slot in stats:
            p.set_slot(slot['idx'],faces=slot['faces'],pct=slot['pct'])
        raise


class _Segments:
    _active = l._AreaPaint._active
    @classmethod
    def poll(cls,ctx):
        return l._AreaPaint.poll(ctx)

    def invoke(self,ctx,event):
        from . import history
        obj = ctx.active_object
        p = ctx.scene.u1cs_props
        if m.is_modal_tool_active() or progress_state.PROGRESS['busy'] or m.is_preview_active():
            self.report({'WARNING'},tr("Завершите текущую операцию или предпросмотр"))
            return {'CANCELLED'}
        if (obj.data.users>1 or not obj.data.is_editable or not obj.is_editable or
                obj not in ctx.visible_objects or not len(obj.data.polygons)):
            self.report({'WARNING'},tr("Выберите видимую сегментированную копию с отдельной сеткой"))
            return {'CANCELLED'}
        if not ctx.region or ctx.region.type!='WINDOW' or not ctx.region_data:
            self.report({'WARNING'},tr("Запустите инструмент в окне 3D-вида"))
            return {'CANCELLED'}
        if ctx.region_data.use_clip_planes:
            self.report({'WARNING'},tr("Отключите рамку отсечения Alt+B перед правкой"))
            return {'CANCELLED'}
        if (any(mod.show_viewport for mod in obj.modifiers) or obj.data.shape_keys or
                (self._mode=='knife' and obj.vertex_groups)):
            self.report({'WARNING'},tr("Нужна печатная копия без модификаторов, ключей формы и групп вершин"))
            return {'CANCELLED'}
        for name in (m.SEG_ID_ATTR,'u1_tool_id','u1_fixed_tool'):
            a = obj.data.attributes.get(name)
            if a is not None and (a.domain!='FACE' or a.data_type!='INT'):
                self.report({'WARNING'},tr(f"Неожиданный формат атрибута {name}"))
                return {'CANCELLED'}
        self._allowed = {slot['idx'] for slot in p.get_active_slots(False)}
        if not self._allowed and self._mode=='paint':
            self.report({'WARNING'},tr("Включите катушку модели"))
            return {'CANCELLED'}
        self._target = int(p.edit_active_toolhead)
        if self._allowed and self._target not in self._allowed:
            self._target=min(self._allowed)
        self._generation = history.generation
        self._obj, self._reg, self._rv, self._area = obj, ctx.region, ctx.region_data, ctx.area
        self._region_key = self._reg.as_pointer()
        self._xray = bool(p.edit_brush_xray)
        self._labels, self._n = m.read_mesh_segments(obj)
        self._tools = m.read_mesh_toolheads(obj)
        self._swatches = [(i,presets.linear_rgb_to_srgb(p.get_slot(i)['color'])) for i in range(1,5)]
        self._picks, self._history, self._handles, self._path, self._layers = {}, [], [], [], []
        self._geo = self._ids = self._parts = None
        self._message = ''
        self._drag = self._straight = False
        try:
            for fn, stage in ((self._overlay,'POST_VIEW'),(self._hud,'POST_PIXEL')):
                self._handles.append(bpy.types.SpaceView3D.draw_handler_add(fn,(), 'WINDOW',stage))
            self._status(ctx)
            ctx.window_manager.modal_handler_add(self)
            self._area.tag_redraw()
            return _RUN
        except Exception as exc:
            self.cancel(ctx)
            self.report({'ERROR'},tr(str(exc)))
            return {'CANCELLED'}

    def _status(self,ctx):
        mode = self._mode
        title = {'paint':f'Покраска · T{self._target} · выбрано {len(self._picks)}','merge':f'Объединить · выбрано {len(self._picks)}',
                 'knife':'Ножницы'}[mode]
        title += ' · X-Ray' if self._xray else ' · Видимые'
        if mode=='paint':
            info = 'ЛКМ залить   •   1–4 цвет   •   Alt+ЛКМ пипетка'
        elif mode=='merge':
            if self._picks:
                title += f' · цвет T{next(iter(self._picks.values()))}'
            info = 'ЛКМ выбрать / снять   •   Цвет первого сегмента'
        elif not self._picks:
            info = 'ЛКМ выберите один сегмент'
        elif self._ids is None:
            info = 'ЛКМ проведите линию   •   Shift прямая'
        else:
            info = 'Разрез выделен   •   ЛКМ провести заново'
        self._title = title
        self._subtitle = (self._message or info)+'   •   Ctrl+Z назад   •   Enter принять   •   Esc отменить'
        m.set_active_modal_tool(mode, title)
        ctx.workspace.status_text_set(self._subtitle+'   •   Alt+Z переключить X-Ray')

    def _overlay(self):
        if not self._active():
            return
        for layer in self._layers:
            self._positions,self._tint,self._batch,self._shader=layer
            l._AreaPaint._overlay(self)
            layer[2:]=[self._batch,self._shader]
        self._positions=self._batch=self._shader=None

    def _hud(self):
        if not self._active():
            return
        from . import operators as op
        if len(self._path)>1:
            line = self._path if not self._straight else [self._path[0],self._path[-1]]
            shader = gpu.shader.from_builtin("UNIFORM_COLOR")
            batch = batch_for_shader(shader,'LINE_STRIP',{'pos':line})
            width = gpu.state.line_width_get()
            try:
                shader.bind()
                for w,c in ((4.,(0.,0.,0.,1.)),(2.,(1.,.85,.02,1.))):
                    gpu.state.line_width_set(w)
                    shader.uniform_float('color',c)
                    batch.draw(shader)
            finally:
                gpu.state.line_width_set(width)
        saved = gpu.state.blend_get(), gpu.state.line_width_get()
        try:
            op._draw_hud_banner(bpy.context,self._title,self._subtitle,
                                self._swatches if self._mode=='paint' else None,self._target)
        finally:
            gpu.state.line_width_set(saved[1])
            gpu.state.blend_set(saved[0])

    def _refresh(self):
        self._layers.clear()
        if not self._picks:
            return
        if self._geo is None:
            self._geo=l._tri_geometry(self._obj.data)
        lut = np.zeros(self._n,np.uint8)
        for sid,target in self._picks.items():
            lut[sid] = target if self._mode=='paint' else 1
        view = lut[self._labels]
        colors = self._swatches if self._mode=='paint' else [(1,(.02,.92,1.))]
        for t, rgb in colors:
            if not np.any(lut==t):
                continue
            positions = l._preview_positions(self._geo,np.flatnonzero(view==t))
            alpha = .85 if self._mode=='paint' else .51
            self._layers.append([positions,(*rgb[:3],alpha),None,None])

    def _view(self,ctx,path):
        return l._View(ctx,self._obj,self._rv.perspective_matrix,
                       (self._reg.width,self._reg.height),path,self._xray)

    def _pick(self,ctx,xy,sample=False):
        view=self._view(ctx,[xy])
        faces=view.hits(xy)
        if not faces:
            return
        if sample:
            face=faces[0]
            self._set_target(ctx,self._picks.get(int(self._labels[face]),int(self._tools[face])))
            return
        items={}
        for face in faces:
            items.setdefault(int(self._labels[face]),int(self._tools[face]))
            if self._mode=='knife':
                break
        if self._mode=='paint' and all(self._picks.get(k)==self._target for k in items):
            return
        if self._mode!='knife':
            self._history.append(self._picks.copy())
            del self._history[:-64]
        if self._mode=='merge':
            if all(k in self._picks for k in items):
                for k in items:
                    del self._picks[k]
            else:
                for k,v in items.items():
                    self._picks.setdefault(k,v)
        elif self._mode=='paint':
            self._picks.update(dict.fromkeys(items,self._target))
        else:
            self._picks=items
        self._refresh()

    def _set_target(self,ctx,number):
        if number in self._allowed:
            self._target=number
            ctx.scene.u1cs_props.edit_active_toolhead=str(number)
        else:
            self._message=f"T{number} выключена"

    def _slice(self,ctx):
        sid=next(iter(self._picks))
        xyz,tri,owner=self._geo
        view=self._view(ctx,self._path)
        # Close off-screen using the actual projected extent. This also handles a zoomed-in part.
        corners=l._transform(l._mat(self._obj.bound_box),view.clip)
        depth=corners[:,3]
        reach=None
        if (depth>0).all():
            reach=4.*(np.max(np.abs(corners[:,:2]/depth[:,None]))+1)*max(view.size)
        loop=stroke.knife_outline(self._path,view.size,self._straight,reach)
        view=self._view(ctx,loop)
        view.extend=True
        view.open_knife=not np.allclose(loop[0],self._path[0],rtol=0.,atol=.001)
        view.stroke_touched=False
        view.allowed=(self._labels==sid) if owner is None else (self._labels[owner]==sid)
        centers=l._centers(self._obj.data,(xyz,tri,None))
        ids=view.candidates(centers,loop)
        ids=view.visible(centers,ids,owner)
        full,parts=cut.region(self._geo,view,loop,np.zeros(len(tri),bool),{},'replace',ids)
        if view.open_knife and not view.stroke_touched:
            raise ValueError("Проведите линию через выбранный сегмент")
        if not parts and (not full.any() or int(full.sum())>=int(view.allowed.sum())):
            raise ValueError("Линия не разделяет сегмент. Проведите заново")
        ids,parts,positions=cut.preview(self._geo,np.ones(len(self._tools),np.int32),full,parts,2,0)
        if positions is None:
            raise ValueError("Разрез вне сегмента")
        self._ids,self._parts=ids,parts
        self._layers=[[positions,(.04,.98,.79,.69),None,None]]

    def _back(self):
        self._path=[]
        self._drag=False
        if self._mode=='knife':
            if self._ids is None:
                self._picks.clear()
            self._ids=self._parts=None
        elif self._history:
            self._picks=self._history.pop()
        self._refresh()

    def _accept(self,ctx):
        if self._mode=='knife':
            if self._ids is None:
                self._message="Сначала проведите линию"
                return _RUN
            ctx.window.cursor_set('WAIT')
            try:
                cut.commit(ctx,self._obj,self._geo,self._ids,self._parts,None,split_id=next(iter(self._picks)))
            finally:
                ctx.window.cursor_set('DEFAULT')
            msg="Разделено на два сегмента. Цвета сохранены."
        elif self._mode=='merge':
            if len(self._picks)<2:
                self._message='Выберите минимум два сегмента'
                return _RUN
            target=next(iter(self._picks.values()))
            _apply(ctx,self._obj,self._labels,self._n,self._tools,dict.fromkeys(self._picks,target),True)
            msg=f"Объединено сегментов: {len(self._picks)} · T{target}"
        else:
            if not self._picks or not _apply(ctx,self._obj,self._labels,self._n,self._tools,self._picks):
                self.cancel(ctx)
                return {'CANCELLED'}
            msg=f"Окрашено сегментов: {len(self._picks)}"
        self.cancel(ctx)
        self.report({'INFO'},tr(msg))
        return {'FINISHED'}

    def cancel(self,ctx):
        from . import operators as op
        for h in self._handles:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(h,'WINDOW')
            except (ValueError,ReferenceError):
                pass
        self._handles.clear()
        self._layers.clear()
        self._history.clear()
        self._geo=self._tools=self._labels=self._ids=self._parts=None
        m.set_active_modal_tool()
        if ctx.workspace:
            ctx.workspace.status_text_set(None)
        op._tag_redraw(ctx)

    def modal(self,ctx,event):
        try:
            return self._event(ctx,event)
        except Exception as exc:
            if not isinstance(exc,ValueError):
                import traceback
                traceback.print_exc()
            self.cancel(ctx)
            self.report({'WARNING'},tr(str(exc)))
            return {'CANCELLED'}

    def _event(self,ctx,event):
        from . import history,operators as op
        key=event.type
        press=event.value=='PRESS'
        if (self._generation!=history.generation or ctx.active_object!=self._obj or ctx.mode!='OBJECT'
                or ctx.area!=self._area or len(self._obj.data.polygons)!=len(self._tools)
                or (press and key in {'ESC','RIGHTMOUSE'})):
            self.cancel(ctx)
            return {'CANCELLED'}
        if key in op._NAV_EVENTS:
            return _RUN if self._drag else {'PASS_THROUGH'}
        move=key in {'MOUSEMOVE','INBETWEEN_MOUSEMOVE'}
        if move and not self._drag:
            return {'PASS_THROUGH'}
        if not press and not move and key!='LEFTMOUSE':
            return _RUN
        if press and getattr(event,'is_repeat',False):
            return _RUN
        self._message=''
        x,y=event.mouse_x-self._reg.x,event.mouse_y-self._reg.y
        inside=0<=x<self._reg.width and 0<=y<self._reg.height
        xy=(float(x),float(y))
        if press and key=='Z' and event.alt and not self._drag:
            self._xray=not self._xray
            ctx.scene.u1cs_props.edit_brush_xray=self._xray
            if self._mode=='knife' and self._ids is not None:
                self._ids=self._parts=None
                self._refresh()
                self._message="Режим изменён. Проведите линию ещё раз"
        elif press and ((key=='Z' and (event.ctrl or event.oskey)) or key=='BACK_SPACE'):
            if self._path:
                self._drag=False
                self._path=[]
            else:
                self._back()
        elif press and key in l._ENTER and not self._drag:
            result=self._accept(ctx)
            if result!=_RUN:
                return result
        elif press and key in l._NUMBERS and self._mode=='paint':
            self._set_target(ctx,l._NUMBERS[key])
        elif key=='LEFTMOUSE' and press and inside:
            if self._mode=='knife' and self._picks:
                self._straight=event.shift
                self._path=[xy]
                self._drag=True
            else:
                self._drag=self._mode=='paint' and not event.alt
                self._pick(ctx,xy,self._mode=='paint' and event.alt)
        elif move and self._drag:
            if self._mode=='knife':
                if self._path[-1]!=xy:
                    self._path.append(xy)
                self._area.tag_redraw()
                return _RUN
            if inside:
                self._pick(ctx,xy)
        elif key=='LEFTMOUSE' and event.value=='RELEASE' and self._drag:
            self._drag=False
            if self._mode=='knife':
                self._path.append(xy)
                self._straight=self._straight or event.shift
                try:
                    self._slice(ctx)
                except ValueError as exc:
                    self._ids=self._parts=None
                    self._refresh()
                    self._message=str(exc)
                self._path=[]
        self._status(ctx)
        self._area.tag_redraw()
        return _RUN


class U1CS_OT_edit_paint_segment(_Segments,bpy.types.Operator):
    bl_idname="u1cs.edit_paint_segment"
    bl_label=english("Покрасить сегмент кликом")
    bl_description=english("Выберите T1–T4. ЛКМ заливает сегменты, Alt+ЛКМ берёт цвет. Enter применяет, Esc отменяет")
    bl_options={'UNDO','BLOCKING'}
    _mode='paint'


class U1CS_OT_edit_merge_segments(_Segments,bpy.types.Operator):
    bl_idname="u1cs.edit_merge_segments"
    bl_label=english("Объединить сегменты")
    bl_description=english("Кликайте по сегментам. Enter объединяет выбранные и оставляет цвет первого. Повторный клик снимает выбор")
    bl_options={'UNDO','BLOCKING'}
    _mode='merge'


class U1CS_OT_edit_split_segment(_Segments,bpy.types.Operator):
    bl_idname="u1cs.edit_split_segment"
    bl_label=english("Ножницы")
    bl_description=english("Выберите сегмент. Проведите линию ЛКМ, с Shift — прямую. Enter разделяет, сохраняя цвет обеих частей")
    bl_options={'UNDO','BLOCKING'}
    _mode='knife'
