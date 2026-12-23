# SPDX-License-Identifier: GPL-3.0-or-later
"""U1 Color Studio. Screen lasso, visibility checks and a single undoable assignment."""

from .i18n import tr, english, items, prop_text, op_text
import time
import numpy as np
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from . import mesh_engine as m, progress_state, presets, lasso_shapes as shapes, straight_cut, stroke

_NUMBERS = {'ONE': 1, 'TWO': 2, 'THREE': 3, 'FOUR': 4}
_ENTER = {'RET', 'NUMPAD_ENTER'}
_RUN = {'RUNNING_MODAL'}


def _get(data, prop, dtype=np.int32, width=1):
    values = np.empty(len(data)*width, dtype=dtype)
    data.foreach_get(prop, values)
    return values if width == 1 else values.reshape(-1, width)


def _tri_geometry(me):
    xyz = _get(me.vertices, "co", np.float32, 3)
    if len(me.loops) == len(me.polygons)*3:
        ids = np.empty(len(me.loops), dtype=np.int32)
        m._read_corners(me, "vertex_index", ids)
        return xyz, ids.reshape(-1, 3), None
    ids = _get(me.loop_triangles, "vertices", np.int32, 3)
    return xyz, ids, _get(me.loop_triangles, "polygon_index")


def _centers(me, geometry):
    xyz, tri, owner = geometry
    if owner is not None:
        return _get(me.polygons, "center", np.float32, 3)
    # Triangle centres can be evaluated from Blender's contiguous geometry buffers.
    centers = np.empty((len(tri), 3), dtype=np.float32)
    for start in range(0, len(tri), 131072):
        t = tri[start:start+131072]
        centers[start:start+len(t)] = (xyz[t[:, 0]] + xyz[t[:, 1]] + xyz[t[:, 2]]) / 3.
    return centers


def _seams(me):
    a = me.attributes.get("uv_seam")
    if a is not None and a.domain == 'EDGE' and a.data_type == 'BOOLEAN':
        return _get(a.data, 'value', bool)
    return _get(me.edges, "use_seam", bool)


def _set_seams(me, flags):
    a = me.attributes.get("uv_seam")
    if a is not None and a.domain == 'EDGE' and a.data_type == 'BOOLEAN':
        a.data.foreach_set("value", flags)
    else:
        me.edges.foreach_set("use_seam", flags)


def _materials(me):
    a = me.attributes.get('material_index')
    if a is not None and a.domain == 'FACE' and a.data_type == 'INT':
        return _get(a.data, 'value')
    return _get(me.polygons, 'material_index')


def _set_materials(me, ids):
    a = me.attributes.get('material_index')
    if a is not None and a.domain == 'FACE' and a.data_type == 'INT':
        a.data.foreach_set('value', ids)
    else:
        me.polygons.foreach_set('material_index', ids)


def _inside(x, y, loop):
    """Even/odd rule. Visit only samples inside each edge's half-open Y interval."""
    order = np.argsort(y)
    sx, sy = x[order], y[order]
    mask = np.zeros(len(x), bool)
    path = np.asarray(loop)
    if path.ndim == 3:
        starts, ends = path[:,0], path[:,1]
    else:
        starts, ends = np.roll(path, 1, axis=0), path
    cut0, cut1 = np.searchsorted(sy, starts[:,1]), np.searchsorted(sy, ends[:,1])
    for (x0, y0), (x1, y1), lo, hi in zip(starts, ends, cut0, cut1):
        if lo == hi:
            continue
        if lo > hi:
            lo,hi = hi,lo
        mask[lo:hi] ^= sx[lo:hi] < x0 + (sy[lo:hi]-y0)*((x1-x0)/(y1-y0))
    return order[mask]


def _mat(a):
    return np.asarray(a, dtype=np.float64)


def _transform(points, mat):
    return points @ mat[:, :3].T + mat[:, 3]


def _unproject(inv, ndc, z):
    out = ndc @ inv[:, :2].T + (inv[:, 3] + z*inv[:, 2])
    return out[:, :3]/out[:, 3:4]


def _bounds_overlap(obj, clip, lo, hi):
    corners = _transform(_mat(obj.bound_box), clip)
    w = corners[:, 3:4]
    # Homogeneous testing also handles boxes intersecting the camera plane.
    return not (np.all(w <= 0) or (corners[:, :2] < w*lo).all(0).any()
                or (corners[:, :2] > w*hi).all(0).any())


class _View:
    """A snapshot of the view at mouse-up. Blender caches the evaluated mesh BVH."""
    def __init__(self, ctx, obj, vp, size, loop, xray=False):
        self.xray = bool(xray)
        self.allowed = None
        self.cache = None
        self.extend = False
        self.size = np.array(size, dtype=np.float64)
        self.world = _mat(obj.matrix_world)
        self.clip = _mat(vp) @ self.world
        self.inv = np.linalg.inv(self.clip)
        dg = ctx.evaluated_depsgraph_get()
        self.mesh = obj.evaluated_get(dg)
        self.blockers = []
        bounds = 2*np.asarray(loop).reshape(-1,2)/self.size - 1
        lo, hi = bounds.min(0), bounds.max(0)
        for other in (() if self.xray else ctx.visible_objects):
            if other == obj or other.type != 'MESH' or other.display_type in {'BOUNDS', 'WIRE'}:
                continue
            ob = other.evaluated_get(dg)
            world = _mat(ob.matrix_world)
            if not len(ob.data.polygons) or not _bounds_overlap(ob, _mat(vp) @ world, lo, hi):
                continue
            if abs(np.linalg.det(world[:3, :3])) > 1e-25:
                self.blockers.append((ob, (np.linalg.inv(world) @ self.world)[:3, :]))
        self.span = max(1e-6, np.linalg.norm(np.ptp(_mat(self.mesh.bound_box), axis=0))*1.05)

    def candidates(self, centers, loop):
        # Subdivide projection to bound peak allocations even with multi-million-face meshes.
        path = np.asarray(loop, dtype=np.float64)
        low, high = path.reshape(-1,2).min(0), path.reshape(-1,2).max(0)
        if not self.extend:
            low,high = np.maximum(low,0.),np.minimum(high,self.size)
        lo, hi = 2*low/self.size-1, 2*high/self.size-1
        if np.any(hi <= lo):
            return np.empty(0, np.int32)
        if self.cache is not None:
            if "centers" not in self.cache:
                vals = np.empty((len(centers),2),np.float64)
                for off in range(0,len(vals),131072):
                    c = _transform(centers[off:off+131072].astype(np.float64), self.clip)
                    valid = (c[:,3]>0) & (np.abs(c[:,2])<=c[:,3])
                    vals[off:off+len(c)] = np.where(valid[:,None],
                        (c[:,:2]/np.maximum(c[:,3:4],1.e-15)+1.)*(.5*self.size),np.inf)
                self.cache["centers"] = vals
            x,y = self.cache["centers"].T
            ix = np.flatnonzero((x>=low[0]) & (x<=high[0]) & (y>=low[1]) & (y<=high[1]))
            if self.allowed is not None:
                ix = ix[self.allowed[ix]]
            return ix[_inside(x[ix],y[ix],path)].astype(np.int32)
        ids = []
        for off in range(0, len(centers), 131072):
            c = centers[off:off+131072]
            # Elementwise operations avoid a large BLAS thread pool in embedded Python.
            def coord(row):
                return (c[:, 0]*float(row[0]) + c[:, 1]*float(row[1])
                        + c[:, 2]*float(row[2]) + float(row[3]))
            w = coord(self.clip[3])
            x = coord(self.clip[0])
            ok = (w > 0) & (x >= w*lo[0]) & (x <= w*hi[0])
            if self.allowed is not None:
                ok &= self.allowed[off:off+len(c)]
            if not ok.any():
                continue
            y = coord(self.clip[1])
            ok &= (y >= w*lo[1]) & (y <= w*hi[1])
            if ok.any():
                ok &= np.abs(coord(self.clip[2])) <= w
                ids.append(np.flatnonzero(ok).astype(np.int32)+off)
        if not ids:
            return np.empty(0, np.int32)
        ix = np.concatenate(ids)
        pts = _transform(centers[ix].astype(np.float64), self.clip)
        screen = (pts[:, :2]/pts[:, 3:4]+1)*(self.size*.5)
        return ix[_inside(screen[:, 0], screen[:, 1], path)]

    def _unblocked(self, origins, pts):
        ok = np.ones(len(pts), bool)
        for blocker, trafo in self.blockers:
            start = _transform(origins, trafo)
            delta = _transform(pts, trafo) - start
            cast = blocker.ray_cast
            for i in np.flatnonzero(ok):
                dr = Vector(delta[i])
                if cast(Vector(start[i]), dr, distance=dr.length*(1-1e-7))[0]:
                    ok[i] = False
        return ok

    def visible(self, centers, idx, owner=None):
        if self.xray or not len(idx):
            return idx
        faces = idx if owner is None else owner[idx]
        return idx[self.sample_visible(centers[idx].astype(np.float64), faces)]

    def sample_visible(self, pts, idx):
        if self.xray:
            return np.ones(len(pts),bool)
        clip = _transform(pts, self.clip)
        near = _unproject(self.inv, clip[:, :2]/clip[:, 3:4], -1.)
        # Keep the origin close for far orthographic clip planes. Use original
        # near-plane origins for the intervening objects outside this bounding box.
        delta = pts-near
        length = np.maximum(1e-15, np.linalg.norm(delta, axis=1))
        direction = delta/length[:, None]
        start = pts-direction*np.minimum(self.span, length)[:, None]
        cast = self.mesh.ray_cast
        good = np.fromiter((cast(Vector(s), Vector(d))[3] == int(i)
                            for s, d, i in zip(start, direction, idx)), bool, count=len(idx))
        if self.blockers and good.any():
            good[good] = self._unblocked(near[good], pts[good])
        return good

    def hits(self, xy):
        """Ordered face hits through this mesh only. The local object box bounds the ray."""
        if not self.xray:
            first = self.sample(xy)
            return [first] if first >= 0 else []
        ndc = 2*np.asarray([xy])/self.size-1
        origin = _unproject(self.inv, ndc, -1.)[0]
        v = _unproject(self.inv, ndc, 0.)[0]-origin
        norm = np.linalg.norm(v)
        if norm <= 1.e-14:
            return []
        v = v/norm
        box = _mat(self.mesh.bound_box)
        margin = self.span*.0001
        lo, hi = box.min(0)-margin, box.max(0)+margin
        start, stop = 0., np.inf
        for axis in range(3):
            if abs(v[axis])<1.e-15:
                if not lo[axis]<=origin[axis]<=hi[axis]:
                    return []
                continue
            p, q = (lo[axis]-origin[axis])/v[axis], (hi[axis]-origin[axis])/v[axis]
            start, stop = max(start,min(p,q)), min(stop,max(p,q))
        ray = Vector(v)
        eps = max(self.span*3.e-7, 2.e-12)
        ret = []
        prev = -1
        while start < stop:
            found, hit, _, face = self.mesh.ray_cast(Vector(origin+start*v),ray,distance=float(stop-start+eps))
            if not found or face < 0:
                break
            point = np.asarray(hit, np.float64)
            clip = self.clip[:,:3]@point + self.clip[:,3]
            if clip[3]>0. and abs(clip[2])<=clip[3] and face != prev:
                ret.append(int(face))
            step = eps if face!=prev else step*2.
            start = max(start, float((point-origin)@v))+step
            prev = face
        return ret

    def sample(self, xy):
        ndc = 2*np.asarray([xy])/self.size-1
        orig = _unproject(self.inv, ndc, -1.)
        dest = _unproject(self.inv, ndc, 0.)
        ok, hit, _, face = self.mesh.ray_cast(Vector(orig[0]), Vector(dest[0]-orig[0]))
        if not ok or face < 0:
            return -1
        q = _transform(np.array([hit]), self.clip)[0]
        if q[3] <= 0 or abs(q[2]) > q[3]:
            return -1
        if self.blockers and not self._unblocked(orig, np.array([hit]))[0]:
            return -1
        return int(face)


def _split(me, labels, change, seams):
    """Only split regions touched by the edit. Preserve all unrelated seam flags."""
    if labels.min() < 0 or labels.max() >= len(labels):
        dense = np.unique(labels, return_inverse=True)[1]
        labels = dense.reshape(-1).astype(np.int32, copy=False)
    touched_ids = np.zeros(int(labels.max())+1, bool)
    touched_ids[labels[change]] = True
    touched = touched_ids[labels]
    total = int(touched.sum())
    a, b, ea, eb, _ = m._uv_links(me, bool(me.get('u1_join_uv', False)), subset=touched)
    same = labels[a] == labels[b]
    cut = same & (change[a] != change[b])
    flags = seams.copy()
    flags[ea[cut]] = True
    flags[eb[cut]] = True
    keep = same & ~cut
    remap = np.cumsum(touched, dtype=np.int32)-1
    comp = m._face_components(np.zeros(total, dtype=np.uint8),
                              remap[a[keep]], remap[b[keep]], total)
    # Preserve the old ID for the largest surviving piece of each source region.
    reg = labels[touched]
    sizes = np.bincount(comp, minlength=total)
    big = np.zeros(len(touched_ids), np.int64)
    parents = np.flatnonzero(sizes)
    np.maximum.at(big, reg[parents], sizes[parents])
    first = parents[sizes[parents] == big[reg[parents]]]
    remain = np.full(len(touched_ids), total, np.int64)
    np.minimum.at(remain, reg[first], first)
    extra = parents[parents != remain[reg[parents]]]
    reg[extra] = len(touched_ids)+np.arange(len(extra), dtype=np.int32)
    new = labels.copy()
    new[touched] = reg[comp]
    used = np.bincount(new) > 0
    if not used.all():
        new = (np.cumsum(used, dtype=np.int32)-1)[new]
    return new, int(used.sum()), flags


def _stats(obj, tools, p):
    basis = _mat(obj.matrix_world)[:3, :3]
    gram = basis.T @ basis
    if not np.allclose(gram, np.eye(3)*gram[0, 0], rtol=1e-5, atol=1e-12):
        m.update_slot_stats(obj, p, tools)
        return
    area = _get(obj.data.polygons, 'area', np.float32)
    counts = np.bincount(tools, minlength=5)
    sums = np.bincount(tools, weights=area, minlength=5)
    total = max(float(sums.sum()), 1e-30)
    for i in range(1, 5):
        p.set_slot(i, faces=int(counts[i]), pct=float(100*sums[i]/total))


def _commit(ctx, obj, picked, target):
    """All validation and expensive topology work precede changes to Blender data."""
    from . import operators as op
    me = obj.data
    p = ctx.scene.u1cs_props
    if target not in {slot["idx"] for slot in p.get_active_slots(False)}:
        raise ValueError("Выберите включённую катушку модели")
    if not m.has_mesh_segments(obj) or me.users > 1:
        raise ValueError("Нужна отдельная сегментированная копия")
    for name in (m.SEG_ID_ATTR, 'u1_tool_id', 'u1_fixed_tool'):
        a = me.attributes.get(name)
        if a is not None and (a.domain != 'FACE' or a.data_type != 'INT'):
            raise ValueError(f"Неожиданный формат атрибута {name}")
    old = m.read_mesh_toolheads(obj)
    change = np.zeros(len(old), bool)
    change[picked] = True
    change &= old != target
    count = int(change.sum())
    if not count:
        return 0
    prev_lab = _get(me.attributes[m.SEG_ID_ATTR].data, 'value')
    prev_seams = _seams(me)
    labels, n, seams = _split(me, prev_lab, change, prev_seams)
    tools = old.copy()
    tools[change] = target
    if p.edit_auto_join:
        from .region_edit import join_painted
        labels,n,seams=join_painted(me,labels,tools,change,seams,old=prev_lab)
    return commit_region_plan(ctx,obj,labels,n,seams,tools,change)


def commit_region_plan(ctx,obj,labels,n,seams,tools,touched,*,semantic_update=True):
    """One undoable, rollback-safe commit shared by paint and boundary editing."""
    from . import operators as op
    me,p=obj.data,ctx.scene.u1cs_props
    if me.users>1 or not me.is_editable or not obj.is_editable:
        raise ValueError("Нужна отдельная редактируемая сетка")
    old=m.read_mesh_toolheads(obj)
    from .model_workflow import guard_change
    guard_change(p,old,tools)
    from . import semantic_map
    semantic_map.guard(obj,old,tools)
    sem_plan=semantic_map.plan_paint(obj,touched,p) if semantic_update else None
    prev_lab=_get(me.attributes[m.SEG_ID_ATTR].data,'value')
    prev_seams=_seams(me)
    prev_fixed=op._protected(me)
    prev_mat=_materials(me)
    fixed=prev_fixed.copy()
    fixed[touched]=tools[touched]
    count=int(touched.sum())
    created = []
    prev_count, prev_stamp = me.get("u1_region_count"), obj.get("u1cs_seam_stamp")
    prev_mode = p.edit_view_mode
    stats = [p.get_slot(i) for i in range(1, 5)]
    slots = list(me.materials)
    try:
        for name in ('u1_tool_id', 'u1_fixed_tool'):
            if me.attributes.get(name) is None:
                me.attributes.new(name, 'INT', 'FACE')
                created.append(name)
        me.attributes[m.SEG_ID_ATTR].data.foreach_set('value', labels)
        me.attributes['u1_tool_id'].data.foreach_set('value', tools)
        me.attributes['u1_fixed_tool'].data.foreach_set('value', fixed)
        _set_seams(me, seams)
        me["u1_region_count"] = n
        obj["u1cs_seam_stamp"] = int(prev_stamp or 0)+1
        m._SEAM_CACHE["key"] = None
        if p.edit_view_mode != 'TOOLHEADS':
            p.edit_view_mode = 'TOOLHEADS'
        if len(me.materials) < 4 or any(mat is None or mat.get("u1cs_toolhead") != i
                                      for i, mat in enumerate(me.materials[:4], 1)):
            m.ensure_u1_materials_on_object(obj, p)
        _set_materials(me, tools-1)
        me.update()
        _stats(obj, tools, p)
        m.set_viewport_shading(ctx)
        if p.edit_show_seams:
            m._cache_committed_seams(obj, seams)
        if sem_plan is not None:
            semantic_map.attr(obj).data.foreach_set('value',sem_plan[1])
            me['dcps_semantic_revision']=int(sem_plan[2] or 0)+1
            me.update()
        semantic_map._STATS.clear()
    except Exception:
        if sem_plan is not None:
            semantic_map.attr(obj).data.foreach_set('value',sem_plan[0])
            if sem_plan[2] is not None:me['dcps_semantic_revision']=sem_plan[2]
            elif 'dcps_semantic_revision' in me:del me['dcps_semantic_revision']
        semantic_map._STATS.clear()
        for name in created:
            me.attributes.remove(me.attributes[name])
        for name, arr in ((m.SEG_ID_ATTR, prev_lab), ('u1_tool_id', old), ('u1_fixed_tool', prev_fixed)):
            if name not in created:
                me.attributes[name].data.foreach_set('value', arr)
        _set_seams(me, prev_seams)
        for datablock, name, value in ((me, "u1_region_count", prev_count), (obj, "u1cs_seam_stamp", prev_stamp)):
            if value is not None:
                datablock[name] = value
            elif name in datablock:
                del datablock[name]
        if p.edit_view_mode != prev_mode:
            p.edit_view_mode = prev_mode
        if list(me.materials) != slots:
            me.materials.clear()
            for mat in slots:
                me.materials.append(mat)
        _set_materials(me, prev_mat)
        for slot in stats:
            p.set_slot(slot['idx'], faces=slot['faces'], pct=slot['pct'])
        m._SEAM_CACHE["key"] = None
        me.update()
        raise
    return count


def _preview_positions(geometry, ids):
    xyz, tri, owner = geometry
    if owner is None:
        faces = tri[ids]
    else:
        faces = tri[np.isin(owner, ids)]
    return np.ascontiguousarray(xyz[faces.reshape(-1)], dtype=np.float32)


class _AreaPaint:
    _brush = False

    @classmethod
    def poll(cls, ctx):
        return (ctx.area is not None and ctx.area.type == 'VIEW_3D' and ctx.mode == 'OBJECT'
                and ctx.active_object is not None and ctx.active_object.type == 'MESH'
                and not m.is_service_obj(ctx.active_object)
                and m.has_mesh_segments(ctx.active_object))

    def invoke(self, ctx, event):
        if m.is_modal_tool_active() or progress_state.PROGRESS['busy'] or m.is_preview_active():
            self.report({'WARNING'}, tr("Завершите текущую операцию или предпросмотр"))
            return {'CANCELLED'}
        obj = ctx.active_object
        if obj.data.users > 1 or not obj.data.is_editable or not obj.is_editable:
            self.report({'WARNING'}, tr("Для правки нужна отдельная редактируемая копия"))
            return {'CANCELLED'}
        if any(mod.show_viewport for mod in obj.modifiers) or obj.data.shape_keys:
            self.report({'WARNING'}, tr("Для покраски нужна обычная сетка без активных модификаторов и ключей формы"))
            return {'CANCELLED'}
        if not len(obj.data.polygons) or obj.hide_get() or obj not in ctx.visible_objects:
            self.report({'WARNING'}, tr("Выберите видимую цветную копию"))
            return {'CANCELLED'}
        if ctx.region is None or ctx.region.type != 'WINDOW' or ctx.region_data is None:
            self.report({'WARNING'}, tr("Запустите инструмент в окне 3D-вида"))
            return {'CANCELLED'}
        p = ctx.scene.u1cs_props
        self._allowed = {slot['idx'] for slot in p.get_active_slots(False)}
        if not self._allowed:
            self.report({'WARNING'}, tr("Включите катушку модели"))
            return {'CANCELLED'}
        self._exact = p.edit_exact_edge
        self._xray = bool(p.edit_brush_xray)
        self._radius = int(p.edit_brush_radius)
        self._line_stroke = False
        self._cache = {}
        self._cache_key = self._trail_batch = self._trail_shader = None
        if self._exact and obj.vertex_groups:
            self.report({'WARNING'}, tr("Для модели с группами вершин отключите «Ровный край» или выберите печатную копию без групп."))
            return {'CANCELLED'}
        self._partial = {}
        self._paint_parts = {}
        self._shape = p.edit_lasso_shape
        self._scale = ctx.preferences.system.ui_scale or 1.
        self._close_radius = 6.*self._scale
        self._axis = ''
        self._snap = self._adding_shift = self._box_drag = False
        self._target = int(p.edit_active_toolhead)
        if self._target not in self._allowed:
            self._target = min(self._allowed)
        self._filter = 0
        self._swatches = [(i, presets.linear_rgb_to_srgb(p.get_slot(i)['color'])) for i in range(1, 5)]
        from . import history
        self._generation = history.generation
        self._obj = obj
        self._reg = ctx.region
        self._rv = ctx.region_data
        self._area = ctx.area
        self._region_key = self._reg.as_pointer()
        self._tools = m.read_mesh_toolheads(obj)
        self._geo = self._centers = None
        faces = len(obj.data.loop_triangles) if self._exact else len(self._tools)
        self._selection = np.zeros(faces, bool)
        self._ids = np.empty(0, np.int32)
        self._history = []
        self._loop = []
        self._xy = (float(getattr(event,'mouse_x',0)-ctx.region.x),
                    float(getattr(event,'mouse_y',0)-ctx.region.y))
        self._pen = ''
        self._bezier_handles=[]
        self._bezier_drag=False
        self._mode = 'replace'
        self._message = ''
        self._job = self._timer = None
        self._batch = self._shader = self._positions = None
        self._handles = []
        try:
            self._handles.append(bpy.types.SpaceView3D.draw_handler_add(self._overlay, (), 'WINDOW', 'POST_VIEW'))
            self._handles.append(bpy.types.SpaceView3D.draw_handler_add(self._hud, (), 'WINDOW', 'POST_PIXEL'))
            self._mode_banner(ctx)
            ctx.window_manager.modal_handler_add(self)
            self._area.tag_redraw()
            return _RUN
        except Exception as exc:
            self.cancel(ctx)
            self.report({'ERROR'}, tr(str(exc)))
            return {'CANCELLED'}

    def _active(self):
        from . import history
        if getattr(self, '_generation', history.generation) != history.generation:
            return False
        r = bpy.context.region
        return r and r.as_pointer() == self._region_key

    def _overlay(self):
        if self._positions is None or not self._active():
            return
        if self._batch is None:
            self._shader = gpu.shader.from_builtin("UNIFORM_COLOR")
            self._batch = batch_for_shader(self._shader, 'TRIS', {"pos": self._positions})
        saved = gpu.state.blend_get(), gpu.state.depth_test_get(), gpu.state.depth_mask_get()
        try:
            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('NONE' if self._xray else 'LESS_EQUAL')
            gpu.state.depth_mask_set(False)
            with gpu.matrix.push_pop(), gpu.matrix.push_pop_projection():
                gpu.matrix.multiply_matrix(self._obj.matrix_world)
                projection = gpu.matrix.get_projection_matrix().copy()
                projection[2] = projection[2] - projection[3]*0.0000008
                gpu.matrix.load_projection_matrix(projection)
                self._shader.bind()
                self._shader.uniform_float("color", getattr(self,'_tint',(0.,.94,1.,.45 if self._xray else .79)))
                self._batch.draw(self._shader)
        finally:
            gpu.state.depth_mask_set(saved[2])
            gpu.state.depth_test_set(saved[1])
            gpu.state.blend_set(saved[0])

    def _mode_banner(self, ctx):
        name = "Кисть" if self._brush else shapes.NAMES[self._shape]
        mode = "Кисть" if self._brush else "Лассо · " + name
        m.set_active_modal_tool("brush" if self._brush else "lasso", mode+(" · ровный край" if self._exact else "")
                                +(" · X-Ray" if self._xray else ""))
        if self._brush:
            ctx.workspace.status_text_set("ЛКМ рисовать   •   Shift прямая   •   Ctrl вычесть   •   Shift+колесо радиус   •   Alt+Z насквозь   •   Enter покрасить   •   Esc отменить")
            return
        ctx.workspace.status_text_set(
            f"{name}   •   Tab форма   •   Shift добавить   •   Ctrl вычесть   •   "
            "1–4 цвет   •   Shift+1–4 или F фильтр   •   A все   •   Alt+ЛКМ пипетка   •   Enter принять   •   Esc отменить")

    def _can_lock(self):
        return self._pen == 'polygon' or (self._pen == 'strip' and len(self._loop) == 1)

    def _cursor(self):
        if self._can_lock():
            return shapes.constrain(self._loop[-1], self._xy, self._axis, self._snap)
        return self._xy

    def _outline(self):
        """Use the exact same endpoints for preview and for the final selection."""
        pts = list(self._loop)
        guide = []
        if not pts:
            return pts, guide
        if self._pen == 'bezier':
            line=shapes.bezier_path(pts,self._bezier_handles,closed=False,tolerance=.30)
            if len(pts)>1:
                closed=shapes.bezier_path(pts,self._bezier_handles,tolerance=.30)
                if len(closed)>len(line):
                    tail=[line[-1]]+closed[len(line):]+[line[0]]
                    for a,b in zip(tail[:-1],tail[1:]):
                        guide.extend(shapes.dashes(a,b,self._scale))
                else:
                    guide=shapes.dashes(line[-1],line[0],self._scale)
            return line,guide
        if self._pen == 'polygon':
            cursor = self._cursor()
            if len(pts) >= 3 and shapes.distance(self._xy, pts[0]) <= self._close_radius:
                cursor = pts[0]
            if len(pts) >= 2 and cursor != pts[0]:
                guide = shapes.dashes(cursor, pts[0], self._scale)
            return pts+[cursor], guide
        if self._pen == 'strip':
            if len(pts) == 1:
                return pts+[self._cursor()], guide
            pts = shapes.strip(pts[0], pts[1], self._xy)
        elif self._pen == 'box':
            pts = shapes.rectangle(pts[0], self._xy)
        if len(pts) > 1:
            pts.append(pts[0])
        return pts, guide

    def _draw_path(self):
        from . import operators as op
        pts, guide = self._outline()
        if not pts:
            return
        scale = self._scale
        col = (1., .32, .12, 1.) if self._mode == 'sub' else (.04, 1., 1., 1.)
        sh = gpu.shader.from_builtin('UNIFORM_COLOR')

        def lines(points, primitive, width, color):
            if len(points) < 2:
                return
            batch = batch_for_shader(sh, primitive, {"pos": points})
            sh.bind()
            gpu.state.line_width_set(width * scale)
            sh.uniform_float("color", color)
            batch.draw(sh)

        if guide:
            lines(guide, 'LINES', 2.5, (0., .02, .04, .62))
            lines(guide, 'LINES', 1.15, (.94, .98, 1., .9))
        lines(pts, 'LINE_STRIP', 3.8, (0., .02, .04, .98))
        lines(pts, 'LINE_STRIP', 1.8, col)
        if self._pen == 'bezier':
            handles=[]
            for (x,y),(dx,dy) in zip(self._loop,self._bezier_handles):
                if dx or dy:
                    handles.extend([(x-dx,y-dy),(x+dx,y+dy)])
                    op._hud_circle(x-dx,y-dy,3.*scale,(1.,.75,.15,1.),lw=1.5)
                    op._hud_circle(x+dx,y+dy,3.*scale,(1.,.75,.15,1.),lw=1.5)
            lines(handles,'LINES',1.25,(1.,.75,.15,.95))
        if self._pen in {'polygon', 'strip', 'box','bezier'}:
            # One batched outline for all fixed corners, even on a long path.
            coords = []
            d = 2.65*scale
            for x, y in self._loop:
                coords.extend([(x-d,y-d), (x+d,y-d), (x+d,y-d), (x+d,y+d),
                               (x+d,y+d), (x-d,y+d), (x-d,y+d), (x-d,y-d)])
            lines(coords, 'LINES', 3.6, (0., .02, .04, .95))
            lines(coords, 'LINES', 1.9, (1., 1., 1., 1.))
            if self._pen in {'polygon','bezier'}:
                hot = len(self._loop) >= 3 and shapes.distance(self._xy, self._loop[0]) <= self._close_radius
                op._hud_circle(*self._loop[0], self._close_radius, (1., .82, .09, 1.), lw=3.0 if hot else 1.5)

    def _status(self):
        if self._job is not None:
            return (("КИСТЬ" if self._brush else "ЛАССО")+f"   Проверка видимости   {100*self._done//max(1,len(self._candidates))} %",
                    "Esc отменяет выделение. Исходная сетка сохранена.")
        title = 'Прямые' if self._pen == 'polygon' else shapes.NAMES[self._shape]
        source = f"только T{self._filter}" if self._filter else "все цвета"
        top = f"{title.upper()}   {source} → T{self._target}   ·   граней {len(self._ids):,}".replace(',', ' ')
        if self._exact:
            top = f"{title.upper()}   {source} → T{self._target}   ·   разрезов {len(self._paint_parts)}"
        if self._can_lock():
            lock = {'X': 'горизонталь', 'Y': 'вертикаль'}.get(self._axis, 'шаг 45°' if self._snap else '')
            top = f"{title.upper()}   {source} → T{self._target}   ·   {lock or ('точек ' + str(len(self._loop)))}"
        if self._message:
            tip = self._message
        elif self._pen == 'bezier':
            tip = 'ЛКМ узел · протянуть касательную · Backspace назад · Enter замкнуть'
        elif self._pen == 'polygon':
            tip = "ЛКМ точка   ·   X/Y ось   ·   Shift шаг 45°   ·   Backspace назад   ·   Enter замкнуть"
        elif self._pen == 'strip' and len(self._loop) == 2:
            tip = "Третий клик задаёт ширину и сторону полосы   ·   Backspace назад   ·   Esc отменить"
        elif self._pen == 'strip':
            tip = "Укажите конец края   ·   X/Y ось   ·   Shift шаг 45°   ·   Backspace назад"
        elif self._pen == 'box':
            tip = "Укажите противоположный угол   ·   Backspace убрать рамку   ·   Esc отменить"
        elif (len(self._ids) or self._paint_parts) and not self._pen:
            tip = "Enter покрасить   ·   Shift добавить   ·   Ctrl вычесть   ·   Tab форма   ·   Ctrl+Z назад   ·   Esc отменить"
        else:
            intro = {'FREE': 'ЛКМ обвести', 'POLY': 'ЛКМ узлы, протяжка — касательные',
                     'BOX': 'Протяните рамку ЛКМ', 'STRIP': 'Два клика по краю, третий по ширине'}
            tip = intro[self._shape] + "   ·   Tab форма   ·   1–4 цвет   ·   Shift+1–4 фильтр   ·   Esc выход"
        if self._brush:
            top = f"КИСТЬ {self._radius} px · {source} → T{self._target}" + (" · точно" if self._exact else "")
            tip = self._message or "ЛКМ рисовать · Shift прямая · Ctrl вычесть · Shift+колесо размер · 1–4 цвет · Enter применить"
        return top+(" · X-RAY" if self._xray else " · Видимое"), tip

    def _brush_hud(self):
        from . import operators as op
        if self._job is not None:
            return
        color = (1.,.26,.06,1.) if self._mode=='sub' and self._pen else (.0,1.,.94,1.)
        if self._pen and self._loop:
            # Stroke preview is independent of the vertex count.
            if self._trail_batch is None:
                self._trail_shader = gpu.shader.from_builtin("UNIFORM_COLOR")
                path = stroke.trail(self._loop, self._radius)
                self._trail_batch = batch_for_shader(self._trail_shader, 'TRIS', {"pos": path})
            self._trail_shader.bind()
            self._trail_shader.uniform_float("color", (*color[:3],.22))
            self._trail_batch.draw(self._trail_shader)
        op._hud_circle(*self._xy, self._radius, (0.,0.,0.,.94), lw=3.6, segs=80)
        op._hud_circle(*self._xy, self._radius, color, lw=1.6, segs=80)
        op._hud_circle(*self._xy, 1.6, color, lw=1.5, segs=12)

    def _brush_event(self, ctx, event, xy, inside):
        key = event.type
        if key == 'LEFTMOUSE' and event.value=='PRESS' and inside and not event.alt:
            self._mode = 'sub' if event.ctrl else 'add'
            self._message = ''
            self._pen = 'brush'
            self._line_stroke = bool(event.shift)
            self._loop = [xy]
            self._trail_batch = None
            return True
        if self._pen == 'brush':
            if key in {'MOUSEMOVE','INBETWEEN_MOUSEMOVE'}:
                if self._line_stroke:
                    self._loop = [self._loop[0], xy]
                    self._trail_batch = None
                elif shapes.distance(self._loop[-1], xy) >= 1.5:
                    self._loop.append(xy)
                    self._trail_batch = None
            elif key=='LEFTMOUSE' and event.value=='RELEASE':
                if self._line_stroke:
                    self._loop = [self._loop[0],xy]
                else:
                    self._loop.append(xy)
                self._trail_batch = None
                try:
                    path = stroke.boundary(self._loop, self._radius)
                except ValueError as ex:
                    self._pen=''
                    self._loop=[]
                    self._message=str(ex)
                    return True
                self._close_loop(ctx, path)
            elif key=='BACK_SPACE' or (key=='Z' and (event.ctrl or event.oskey)):
                self._step_back()
            return True
        return False

    def _hud(self):
        if not self._active():
            return
        from . import operators as op
        ctx = bpy.context
        saved = gpu.state.blend_get(), gpu.state.line_width_get()
        try:
            gpu.state.blend_set('ALPHA')
            if self._brush:
                self._brush_hud()
            elif self._job is None and self._loop:
                self._draw_path()
            title, tip = self._status()
            op._draw_hud_banner(ctx, title, tip, swatches=self._swatches if self._reg.width > 570*self._scale else None,
                                active_slot=self._target)
        finally:
            gpu.state.line_width_set(saved[1])
            gpu.state.blend_set(saved[0])

    def _view(self, ctx, loop):
        if self._rv.use_clip_planes:
            raise ValueError("Отключите рамку отсечения Alt+B перед обводкой")
        view = _View(ctx, self._obj, self._rv.perspective_matrix,
                     (self._reg.width, self._reg.height), loop, self._xray)
        if self._brush:
            key = (view.clip.tobytes(),tuple(view.size))
            if self._cache_key != key:
                self._cache.clear()
                self._cache_key = key
            view.cache = self._cache
        return view

    def _refresh(self):
        self._batch = self._positions = None
        if self._exact and self._geo is not None:
            self._ids, self._paint_parts, self._positions = straight_cut.preview(
                self._geo,self._tools,self._selection,self._partial,self._target,self._filter)
            self._message = ''
            if self._positions is None:
                self._message = ("Нет граней для замены. Проверьте фильтр и цвет." if self._partial or self._selection.any()
                                 else "Нет видимой поверхности внутри контура.")
            return
        ix = np.flatnonzero(self._selection)
        wanted = self._tools[ix] != self._target
        if self._filter:
            wanted &= self._tools[ix] == self._filter
        self._ids = ix[wanted].astype(np.int32)
        self._message = ''
        if len(self._ids):
            self._positions = _preview_positions(self._geo, self._ids)
        elif len(ix):
            self._message = "Нет граней для замены. Проверьте цвет и фильтр. A снимает фильтр."
        elif self._history:
            self._message = "Нет видимых центров граней. Приблизьте деталь или измените контур."

    def _color(self, key, source):
        if source:
            self._filter = 0 if self._filter == key else key
        elif key in self._allowed:
            self._target = key
        else:
            self._message = f"T{key} отключена или используется для поддержек. Выберите другую катушку."
            return
        self._refresh()

    def _combine(self, ids):
        self._history.append((np.packbits(self._selection), self._partial))
        if len(self._history) > 24:
            del self._history[0]
        if self._exact:
            self._selection, self._partial = straight_cut.region(
                self._geo, self._job, self._loop, self._selection, self._partial, self._mode, ids)
            self._refresh()
            return
        if self._mode == 'replace':
            self._selection.fill(False)
        self._selection[ids] = self._mode != 'sub'
        self._refresh()

    def _begin(self, event, xy):
        self._mode = 'sub' if event.ctrl else ('add' if event.shift else 'replace')
        self._loop = [xy]
        self._pen = shapes.PENS[self._shape]
        self._bezier_handles=[(0.,0.)] if self._pen=='bezier' else []
        self._bezier_drag=self._pen=='bezier'
        self._axis, self._snap = '', False
        # The Shift used for adding a contour must not skew its first edge.
        self._adding_shift = bool(event.shift)
        self._box_drag = self._pen == 'box'

    def _step_back(self):
        if self._pen:
            if self._pen in {'polygon', 'strip','bezier'}:
                self._loop.pop()
                if self._pen=='bezier':
                    self._bezier_handles.pop()
                    self._bezier_drag=False
            else:
                self._loop.clear()
            if not self._loop:
                self._pen = ''
            self._axis, self._box_drag = '', False
            self._message = ''
        elif self._history:
            packed,self._partial = self._history.pop()
            self._selection = np.unpackbits(packed, count=len(self._selection)).astype(bool)
            self._refresh()

    def _click(self, ctx, event, xy):
        self._message = ''
        if not self._pen:
            self._begin(event, xy)
            return
        if self._pen == 'bezier':
            if len(self._loop)>=3 and shapes.distance(self._loop[0],xy)<=self._close_radius:
                self._close_loop(ctx)
            elif shapes.distance(self._loop[-1],xy)>=.5:
                self._loop.append(xy)
                self._bezier_handles.append((0.,0.))
                self._bezier_drag=True
            return
        if self._pen == 'box':
            self._close_loop(ctx, shapes.rectangle(self._loop[0], xy))
            return
        if self._pen == 'strip' and len(self._loop) == 2:
            self._close_loop(ctx, shapes.strip(*self._loop, xy))
            return
        if self._pen == 'polygon' and len(self._loop) >= 3:
            if shapes.distance(self._loop[0], xy) <= self._close_radius:
                self._close_loop(ctx)
                return
        if self._pen in {'polygon', 'strip'}:
            point = self._cursor()
            if shapes.distance(self._loop[-1], point) >= .5:
                self._loop.append(point)
                self._axis = ''

    def _set_bezier_handle(self,xy):
        a=self._loop[-1]
        q=shapes.constrain(a,xy,snap=self._snap)
        self._bezier_handles[-1]=(q[0]-a[0],q[1]-a[1]) if shapes.distance(a,q)>2.*self._scale else (0.,0.)

    def _release(self, ctx, xy):
        if self._pen=='bezier' and self._bezier_drag:
            self._set_bezier_handle(xy)
            self._bezier_drag=False
        elif self._pen == 'box' and self._box_drag:
            self._box_drag = False
            if shapes.distance(self._loop[0], xy) >= 4*self._scale:
                self._close_loop(ctx, shapes.rectangle(self._loop[0], xy))
        elif self._pen == 'free':
            a = self._loop[0]
            if len(self._loop) <= 2 and shapes.distance(a, xy) < 4:
                self._pen = 'polygon'
                self._loop = [a]
            else:
                self._loop.append(xy)
                if len(self._loop) < 3 or not shapes.has_area(self._loop):
                    self._pen = 'polygon'
                    self._loop = [a, xy] if shapes.distance(a, xy) >= 1. else [a]
                else:
                    self._close_loop(ctx)

    def _close_loop(self, ctx, path=None):
        if self._pen=='bezier' and path is None:
            if len(self._loop)<3:
                self._message="Нужны минимум три узла Безье"
                return
            path=shapes.bezier_path(self._loop,self._bezier_handles,tolerance=.30)
        path = self._loop if path is None else path
        if len(path) < 3:
            self._message = "Задайте хотя бы три угла. Backspace убирает точку."
            return
        if not self._brush and not shapes.has_area(path):
            self._message = ("Укажите ширину полосы в стороне от края." if self._pen == 'strip'
                             else "Нужна область с ненулевой площадью. Уточните следующую точку.")
            return
        self._loop = path
        self._pen, self._axis = '', ''
        self._bezier_handles=[]
        self._bezier_drag=False
        self._snap = self._box_drag = self._adding_shift = False
        self._message = ''
        if self._geo is None:
            self._geo = _tri_geometry(self._obj.data)
            center_geo = (self._geo[0],self._geo[1],None) if self._exact else self._geo
            self._centers = _centers(self._obj.data, center_geo)
        self._job = self._view(ctx, self._loop)
        self._candidates = self._job.candidates(self._centers, self._loop)
        self._done = 0
        self._parts = []
        self._advance(ctx)

    def _advance(self, ctx):
        # Slice the visibility pass on large contours so Esc and redraws stay responsive.
        start = time.perf_counter()
        while self._done < len(self._candidates):
            ix = self._candidates[self._done:self._done+2048]
            self._parts.append(self._job.visible(self._centers, ix, self._geo[2] if self._exact else None))
            self._done += len(ix)
            if self._done < len(self._candidates) and time.perf_counter()-start > .024:
                if self._timer is None:
                    self._timer = ctx.window_manager.event_timer_add(.012, window=ctx.window)
                return
        self._combine(np.concatenate(self._parts) if self._parts else np.empty(0, np.int32))
        self._stop_timer(ctx)
        self._loop = []
        self._parts = self._candidates = None

    def _stop_timer(self, ctx):
        if self._timer is not None:
            ctx.window_manager.event_timer_remove(self._timer)
            self._timer = None
        self._job = None

    def cancel(self, ctx):
        self._stop_timer(ctx)
        for h in self._handles:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
            except (ValueError, ReferenceError):
                pass
        self._handles.clear()
        self._positions = self._batch = self._shader = self._centers = self._geo = None
        self._parts = self._candidates = self._selection = self._tools = self._ids = None
        self._history.clear()
        self._cache.clear()
        self._trail_batch = self._trail_shader = None
        self._partial = self._paint_parts = None
        m.set_active_modal_tool()
        if ctx.workspace:
            ctx.workspace.status_text_set(None)
        from . import operators as op
        op._tag_redraw(ctx)

    def modal(self, ctx, event):
        try:
            return self._event(ctx, event)
        except ValueError as exc:
            self.cancel(ctx)
            self.report({'WARNING'}, tr(("Кисть" if self._brush else "Лассо")+f" · {exc}"))
            return {'CANCELLED'}
        except Exception as exc:
            import traceback
            traceback.print_exc()
            self.cancel(ctx)
            self.report({'ERROR'}, tr(("Кисть" if self._brush else "Лассо")+f" · {exc}"))
            return {'CANCELLED'}

    def _event(self, ctx, event):
        from . import operators as op
        key = event.type
        press = event.value == 'PRESS'
        from . import history
        if (getattr(self, '_generation', history.generation) != history.generation
                or (press and key in {'ESC', 'RIGHTMOUSE'}) or ctx.active_object != self._obj
                or ctx.mode != 'OBJECT' or ctx.area != self._area
                or len(self._obj.data.polygons) != len(self._tools)):
            self.cancel(ctx)
            return {'CANCELLED'}
        if press and getattr(event, 'is_repeat', False) and key in _NUMBERS.keys() | _ENTER | {'F', 'TAB', 'X', 'Y'}:
            return _RUN
        if self._job is not None:
            if key == 'TIMER' and self._timer is not None:
                self._advance(ctx)
                self._area.tag_redraw()
            return _RUN
        if press and key=='Z' and event.alt and not event.ctrl:
            if not self._pen:
                self._xray = not self._xray
                ctx.scene.u1cs_props.edit_brush_xray=self._xray
                self._mode_banner(ctx)
                self._area.tag_redraw()
                self._message="X-Ray включён для следующих штрихов" if self._xray else "Только видимые грани для следующих штрихов"
            return _RUN
        if self._brush and event.shift and key in {'WHEELUPMOUSE','WHEELDOWNMOUSE'}:
            if not self._pen:
                step = 1 if event.ctrl else max(1, round(self._radius*.1))
                self._radius = max(1,min(320,self._radius+(step if key=='WHEELUPMOUSE' else -step)))
                ctx.scene.u1cs_props.edit_brush_radius=self._radius
                self._area.tag_redraw()
            return _RUN
        if key in op._NAV_EVENTS:
            if not self._pen:
                return {'PASS_THROUGH'}
            return _RUN
        moving = key in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}
        if moving and not self._pen and not self._brush:
            return {'PASS_THROUGH'}
        if not press and not moving and key not in {'LEFTMOUSE', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            return _RUN
        self._area.tag_redraw()
        x, y = float(event.mouse_x-self._reg.x), float(event.mouse_y-self._reg.y)
        inside = 0 <= x < self._reg.width and 0 <= y < self._reg.height
        self._xy = xy = (x, y)
        if not event.shift:
            self._adding_shift = False
        self._snap = bool(event.shift and not self._adding_shift)
        if self._brush and self._brush_event(ctx,event,xy,inside):
            return _RUN
        if self._brush and (moving or key=='TAB'):
            return {'PASS_THROUGH'} if moving else _RUN
        if moving:
            if self._pen=='bezier' and self._bezier_drag:
                self._set_bezier_handle(xy)
            elif self._pen == 'free':
                a, b = self._loop[-1]
                if (a-x)**2+(b-y)**2 >= 4:
                    self._loop.append(xy)
            return _RUN
        if press and key == 'TAB':
            if self._pen:
                self._message = "Сначала замкните контур или уберите его точки клавишей Backspace."
            else:
                order = tuple(shapes.NAMES)
                step = -1 if event.shift else 1
                self._shape = order[(order.index(self._shape)+step) % len(order)]
                self._message = ''
                self._mode_banner(ctx)
        elif press and key in {'X', 'Y'} and self._can_lock():
            self._axis = '' if self._axis == key else key
            self._message = ''
        elif press and key in _NUMBERS:
            self._color(_NUMBERS[key], event.shift)
        elif press and key == 'A':
            self._filter = 0
            self._refresh()
        elif press and (key == 'F' or (key == 'LEFTMOUSE' and event.alt)):
            if inside:
                face = self._view(ctx, [xy]).sample(xy)
                if 0 <= face < len(self._tools):
                    self._color(int(self._tools[face]), key == 'F')
                else:
                    self._message = "Наведите курсор на видимую поверхность выбранной модели."
        elif press and (key == 'BACK_SPACE' or (key == 'Z' and (event.ctrl or event.oskey))):
            self._step_back()
        elif press and key in _ENTER:
            if self._pen == 'box':
                self._message = "ЛКМ задайте противоположный угол рамки."
            elif self._pen == 'strip':
                self._message = "ЛКМ задайте конец края." if len(self._loop) == 1 else "ЛКМ задайте ширину полосы."
            elif self._pen:
                self._close_loop(ctx)
            elif len(self._ids) or self._paint_parts:
                if self._exact:
                    ctx.window.cursor_set('WAIT')
                    try:
                        count = straight_cut.commit(ctx,self._obj,self._geo,self._ids,self._paint_parts,self._target)
                    finally:
                        ctx.window.cursor_set('DEFAULT')
                else:
                    count = _commit(ctx, self._obj, self._ids, self._target)
                ctx.scene.u1cs_props.edit_active_toolhead = str(self._target)
                ctx.scene.u1cs_props.edit_lasso_shape = self._shape
                self.cancel(ctx)
                text = ("Кисть" if self._brush else "Лассо")+f" · T{self._target} · закреплено граней {count:,}".replace(',', ' ')
                op._notify_ui(text)
                self.report({'INFO'}, tr(text))
                return {'FINISHED'}
            else:
                self._message = "Нет выделения для покраски. Обведите область или проверьте фильтр."
        elif key == 'LEFTMOUSE' and press and inside:
            self._click(ctx, event, xy)
        elif key == 'LEFTMOUSE' and event.value == 'RELEASE':
            self._release(ctx, xy)
        return _RUN


class U1CS_OT_lasso_paint(_AreaPaint, bpy.types.Operator):
    bl_idname = "u1cs.lasso_paint"
    bl_label = english("Лассо · покрасить область")
    bl_description = (
        english("Выберите форму в панели или через Tab. Кривые Безье: клики задают узлы, протяжка ЛКМ задаёт касательные. Прямые — короткими кликами в режиме От руки. "
        "Подсветятся грани, которые поменяют цвет. Enter применяет, Esc отменяет.\n"
        "1–4 выбирают новый цвет. Shift+1–4 или F под курсором ограничивают исходный цвет. "
        "A снимает фильтр. Shift добавляет контур, Ctrl вычитает")
    )
    bl_options = {'UNDO', 'BLOCKING'}


class U1CS_OT_brush_select(_AreaPaint, bpy.types.Operator):
    bl_idname = "u1cs.brush_select"
    bl_label = english("Выделение кистью")
    bl_description = english("ЛКМ рисовать, Shift+ЛКМ провести прямую, Ctrl вычитать, Shift+колесо менять радиус. Enter красит, Esc отменяет. Alt+Z переключает X-Ray")
    bl_options = {'UNDO','BLOCKING'}
    _brush = True
