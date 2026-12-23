# SPDX-License-Identifier: GPL-3.0-or-later
"""Read the selected U1 mesh. A link to an earlier object never changes this target."""
import re
import numpy as np
from . import mesh_engine as m

_TOOL = 'u1_tool_id'
_SEG = m.SEG_ID_ATTR
_U1 = re.compile(r'^U1_(?:UVTest_)?T([1-4])(?:\.\d+)?$')


def selected(context, activate=False):
    """Use the active selected mesh. Never guess between several inactive meshes."""
    def visible(o):
        return (o and o.type == 'MESH' and o.data and not m.is_service_obj(o)
                and o.select_get(view_layer=context.view_layer)
                and not o.hide_get(view_layer=context.view_layer) and not o.hide_viewport)
    active = context.active_object
    if visible(active):
        return active
    candidates = [o for o in getattr(context, 'selected_objects', ()) if visible(o)]
    if len(candidates) != 1:
        return None
    if activate:
        context.view_layer.objects.active = candidates[0]
    return candidates[0]


def _tool(mat):
    if mat is None:
        return 0
    code = mat.get("u1cs_toolhead", 0)
    if isinstance(code, int) and 1 <= code <= 4:
        return code
    match = _U1.fullmatch(mat.name)
    return int(match.group(1)) if match else 0


def kind(obj):
    """Small, read-only UI query. Never scan polygons while painting the panel."""
    if obj is None or obj.type != 'MESH' or not obj.data or m.is_service_obj(obj):
        return ''
    a = obj.data.attributes
    if _SEG in a and _TOOL in a:
        return 'SAVED'
    if _SEG in a or _TOOL in a or any(_tool(s.material) for s in obj.material_slots):
        return 'RECOVER'
    return ''


def _attribute(me, name):
    from .lasso_paint import _get
    a = me.attributes.get(name)
    if a is None:
        return None
    if a.domain != 'FACE' or a.data_type != 'INT' or len(a.data) != len(me.polygons):
        raise ValueError(f"Повреждён атрибут {name}. Разметка оставлена без изменений")
    return _get(a.data, 'value')


def assignments(obj):
    """Stored tools remain authoritative in rainbow mode. Resolve missing values by the used slot."""
    from .lasso_paint import _materials
    me = obj.data
    t = _attribute(me, _TOOL)
    if t is None:
        t = np.zeros(len(me.polygons), np.int32)
    missing = (t < 1) | (t > 4)
    if not missing.any():
        return t, False
    pins = _attribute(me, 'u1_fixed_tool')
    if pins is not None:
        valid = missing & (pins >= 1) & (pins <= 4)
        t[valid] = pins[valid]
        missing[valid] = False
    if missing.any():
        mapping = np.array([_tool(s.material) for s in obj.material_slots], np.int32)
        mi = _materials(me)[missing]
        if (len(mapping) == 0 or mi.min() < 0 or mi.max() >= len(mapping)
                or np.any(mapping[mi] == 0)):
            raise ValueError("На части граней не удалось определить T1–T4. Проверьте материалы выбранной модели")
        t[missing] = mapping[mi]
    return t, True


def read(obj):
    """Build only a numeric snapshot. Material-only recovery respects surviving marked seams."""
    from .lasso_paint import _seams
    me = obj.data
    if obj.mode != 'OBJECT' or not len(me.polygons):
        raise ValueError("Выберите непустую сетку в режиме объекта")
    tools, fix_tools = assignments(obj)
    labels = _attribute(me, _SEG)
    new_labels = labels is None
    edges = None
    if new_labels:
        a, b, e, f, _ = m._uv_links(me, bool(me.get('u1_join_uv', False)))
        edges = _seams(me)
        skip = edges[e] | edges[f] | (tools[a] != tools[b])
        edges[e[skip]] = edges[f[skip]] = True
        labels = m._face_components(tools, a[~skip], b[~skip], len(tools))
    ids, dense = np.unique(labels, return_inverse=True)
    count = len(ids)
    msg = f"{count:,} сегм. · {len(np.unique(tools))} цв. · {len(tools):,} граней"
    return dict(tools=tools, labels=dense.reshape(-1).astype(np.int32), count=count,
                new_labels=new_labels, fix_tools=fix_tools, edges=edges, message=msg)


def repair(obj, data):
    """Write only missing channels, on explicit request. Preserve UV, locks, cuts and all materials."""
    from .lasso_paint import _seams, _set_seams
    if not (data['new_labels'] or data['fix_tools']):
        return
    me = obj.data
    if me.users > 1 or not me.is_editable or not obj.is_editable:
        raise ValueError("Для восстановления нужна отдельная редактируемая сетка")
    old_tools = _attribute(me, _TOOL) if data['fix_tools'] else None
    old_edges = _seams(me) if data['new_labels'] else None
    previous = me.get('u1_region_count')
    created = []
    try:
        for name, value, needed in ((_TOOL, data['tools'], data['fix_tools']),
                                    (_SEG, data['labels'], data['new_labels'])):
            if not needed:
                continue
            if name not in me.attributes:
                me.attributes.new(name, 'INT', 'FACE')
                created.append(name)
            me.attributes[name].data.foreach_set('value', value)
        if data['new_labels']:
            _set_seams(me, data['edges'])
            me['u1_region_count'] = data['count']
        me.update()
        m._SEAM_CACHE.update(key=None, pts=None)
    except Exception:
        for name in created:
            me.attributes.remove(me.attributes[name])
        if old_tools is not None:
            me.attributes[_TOOL].data.foreach_set('value', old_tools)
        if old_edges is not None:
            _set_seams(me, old_edges)
            if previous is not None:
                me['u1_region_count'] = previous
            elif 'u1_region_count' in me:
                del me['u1_region_count']
        me.update()
        raise
