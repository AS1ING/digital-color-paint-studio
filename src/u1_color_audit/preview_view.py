# SPDX-License-Identifier: GPL-3.0-or-later
"""Transient segmentation view. No new Blender objects, material slots or node trees."""
import numpy as np
from . import presets


def uid(data):
    return int(getattr(data, 'session_uid', 0) or data.as_pointer())


def signature(obj):
    me = obj.data
    return uid(obj), uid(me), len(me.vertices), len(me.loops), len(me.polygons)


def surface(obj):
    from .lasso_paint import _tri_geometry, _get
    me = obj.data
    xyz, tri, owner = _tri_geometry(me)
    if not len(tri):
        raise ValueError("Нет треугольников для просмотра")
    normals = _get(me.vertices, "normal", np.float32, 3)
    # A fixed soft light in world space keeps the underlying detail visible.
    world = np.asarray(obj.matrix_world.to_3x3().inverted_safe(), np.float32)
    light = world @ np.array((-.40, -.63, .67), np.float32)
    light /= max(1.e-12, float(np.linalg.norm(light)))
    shade = np.clip(.80 + .24 * (normals @ light), .56, 1.).astype(np.float32)
    return xyz, tri, owner, shade


class Layer:
    """Only numeric data and display buffers. Resolve the source afresh after every event."""
    def __init__(self, context, obj):
        self.scene = uid(context.scene)
        self.layer_name = context.view_layer.name
        self.source = signature(obj)
        self.name = obj.name
        self.hidden = obj.hide_get(view_layer=context.view_layer)
        self.was_selected = obj.select_get(view_layer=context.view_layer)
        self.was_active = context.view_layer.objects.active == obj
        self.overridden = False
        self.xyz, self.tri, self.owner, self.shade = surface(obj)
        self.mode = 'ORIGINAL'
        self.amount = 0.
        self.offset = None
        self.labels = self.tools = self.palette = None
        self.palette_key = self.cache_key = None
        self.batches = self.shader = None
        self.error = ''

    def matches_context(self, ctx):
        scene = getattr(ctx, 'scene', None)
        layer = getattr(ctx, 'view_layer', None)
        return bool(scene and layer and uid(scene) == self.scene and layer.name == self.layer_name)

    def source_object(self):
        import bpy
        obj = bpy.data.objects.get(self.name)
        if obj is None or uid(obj) != self.source[0]:
            obj = next((o for o in bpy.data.objects if uid(o) == self.source[0]), None)
            if obj:
                self.name = obj.name
        if obj and obj.type == 'MESH' and obj.data and signature(obj) == self.source:
            return obj
        return None

    def _set_hidden(self, context, hidden):
        if not self.overridden and hidden == self.hidden:
            return
        obj = self.source_object()
        if obj is None:
            return
        import bpy
        scene = getattr(context, 'scene', None)
        if not scene or uid(scene) != self.scene:
            scene = next((s for s in bpy.data.scenes if uid(s) == self.scene), None)
        vl = scene.view_layers.get(self.layer_name) if scene else None
        if vl is None or vl.objects.get(obj.name) != obj:
            return
        if obj.hide_get(view_layer=vl) != hidden:
            obj.hide_set(hidden, view_layer=vl)
        self.overridden = hidden != self.hidden
        if not self.overridden and not hidden:
            if self.was_selected and vl.objects.active in (None, obj):
                obj.select_set(True, view_layer=vl)
            if self.was_active and vl.objects.active is None:
                vl.objects.active = obj

    def restore(self, context):
        if self.overridden:
            self._set_hidden(context, self.hidden)

    def assign(self, labels, count, tools):
        self.labels = np.asarray(labels, np.int32).reshape(-1)
        self.tools = np.asarray(tools, np.int32).reshape(-1)
        self.count = int(count)
        if (len(self.labels) != self.source[-1] or len(self.tools) != len(self.labels)
                or self.labels.min() < 0 or self.labels.max() >= self.count
                or self.tools.min() < 1 or self.tools.max() > 4):
            raise ValueError("Сетка изменилась. Запустите просмотр заново")
        self.offset = self.palette_key = self.batches = self.cache_key = None
        self.error = ''

    def _directions(self):
        groups = self.labels if self.owner is None else self.labels[self.owner]
        centers = np.zeros((self.count, 3), np.float64)
        for start in range(0, len(groups), 65536):
            ids = groups[start:start+65536]
            p = self.xyz[self.tri[start:start+65536]].mean(axis=1)
            for k in range(3):
                centers[:, k] += np.bincount(ids, p[:, k], minlength=self.count)
        centers /= np.maximum(1, np.bincount(groups, minlength=self.count))[:, None]
        dirs = centers - self.xyz.mean(axis=0)
        dirs /= np.maximum(1.e-8, np.linalg.norm(dirs, axis=1))[:, None]
        self.offset = (dirs * (.42*np.linalg.norm(np.ptp(self.xyz, axis=0)))).astype(np.float32)

    def display(self, context, state):
        if not self.matches_context(context):
            return
        p = context.scene.u1cs_props
        self.isolate=int(state.get('isolate_head') or 0)
        self.mode = 'TOOLHEADS' if self.isolate else p.seg_preview_mode
        self.amount = 0. if state.get('saved') or state['uv_result'] is not None or self.count < 2 else p.seg_explode_amount
        # Flat preview draws at the exact location of the source and never toggles visibility.
        # Only the explicit Original/Explode views may need a temporary visibility override.
        if self.isolate:
            self._set_hidden(context,True)
        elif self.mode == 'ORIGINAL':
            self._set_hidden(context, False)
        else:
            if self.amount > .001 and self.offset is None:
                self._directions()
            self._set_hidden(context, self.hidden or self.amount > .001)
        state['explode_amt'] = self.amount
        self.error = ''
        from .smart_ui import redraw_all_view3d
        redraw_all_view3d()

    def colors(self, p, state):
        from .mesh_engine import palette_for_segments
        if self.mode == 'SEGMENTS':
            key = ('SEGMENTS', self.count)
        else:
            active = state['updated_colors'] or {}
            key = ('TOOLHEADS',) + tuple(tuple(active.get(i, getattr(p, f't{i}_color'))) for i in range(1, 5))
        if self.palette_key != key:
            if self.mode == 'SEGMENTS':
                self.palette = palette_for_segments(self.labels, self.count)
            else:
                self.palette = np.ones((5, 4), np.float32)
                for i, color in enumerate(key[1:], 1):
                    self.palette[i, :3] = presets.linear_rgb_to_srgb(color)
            self.palette_key = key
        return self.palette

    def chunks(self, p, state):
        """One color per face even where vertices are shared. Cap upload scratch space."""
        palette = self.colors(p, state)
        which = self.labels if self.mode == 'SEGMENTS' else self.tools
        for start in range(0, len(self.tri), 65536):
            end = min(start+65536, len(self.tri))
            f = slice(start, end) if self.owner is None else self.owner[start:end]
            ids = self.tri[start:end]
            group=which[f]
            if self.isolate:
                valid=group==self.isolate
                if not valid.any():continue
                ids=ids[valid];group=group[valid]
            xyz = self.xyz[ids]
            if self.amount > .001:
                xyz += (self.offset[self.labels[f]] * self.amount)[:, None, :]
            rgba = np.repeat(palette[group], 3, axis=0)
            rgba[:, :3] *= self.shade[ids.ravel(), None]
            yield xyz.reshape(-1, 3), rgba

    def draw(self, context, state):
        if self.mode == 'ORIGINAL' or self.error or not self.matches_context(context):
            return
        import gpu
        from gpu_extras.batch import batch_for_shader
        src = self.source_object()
        if src is None or src.mode != 'OBJECT':
            return
        p = context.scene.u1cs_props
        self.colors(p, state)
        key = (self.palette_key, self.amount, self.isolate, context.window.as_pointer())
        if key != self.cache_key or self.batches is None:
            self.batches = None
            self.shader = gpu.shader.from_builtin('SMOOTH_COLOR')
            self.batches = [batch_for_shader(self.shader, 'TRIS', {"pos": xyz, "color": rgba})
                            for xyz, rgba in self.chunks(p, state)]
            self.cache_key = key
        prev = gpu.state.blend_get(), gpu.state.depth_test_get(), gpu.state.depth_mask_get()
        try:
            gpu.state.blend_set('NONE')
            gpu.state.depth_test_set('LESS_EQUAL')
            gpu.state.depth_mask_set(True)
            with gpu.matrix.push_pop(), gpu.matrix.push_pop_projection():
                gpu.matrix.multiply_matrix(src.matrix_world)
                mat = gpu.matrix.get_projection_matrix().copy()
                mat[2] = mat[2] - mat[3]*.0000008
                gpu.matrix.load_projection_matrix(mat)
                self.shader.bind()
                for batch in self.batches:
                    batch.draw(self.shader)
        finally:
            gpu.state.depth_mask_set(prev[2])
            gpu.state.depth_test_set(prev[1])
            gpu.state.blend_set(prev[0])
