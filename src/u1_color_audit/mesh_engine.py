# -*- coding: utf-8 -*-
# Modified for the UV Color audit build, 2026-12-16. See NOTICE.txt.
"""Единое ядро Snapmaker U1 Color Studio v2.0:
- CIE Lab + De-lighting + чтение текстуры/атрибутов/материалов
- 3 алгоритма сегментации: Гибрид (Цвет+Форма), По цвету (CIE Lab), По форме (SDF Органика / Грани Техника)
- 3D-превью в памяти без временного объекта, 3D-швами (GPU) и взрыв-схемой (0..100%)
- Подтверждение: исходник подписывается «ОРИГ» и остаётся на месте, дубликат сдвигается вправо (+X) на ширину модели
- Постоянные данные на меше: атрибут полигонов `u1_seg_id` + красные швы `edge.use_seam` + слоты `U1_T1..U1_T4`
- Разметка граней, отображение границ, выделение и покраска в 3D-виде
"""

import colorsys
import heapq
import math
import random
import re
import time
import numpy as np

from . import presets

try:
    import bpy
    import bmesh
    import gpu
    from gpu_extras.batch import batch_for_shader
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
except ImportError:
    bpy = None
    bmesh = None
    gpu = None
    batch_for_shader = None
    Vector = None
    BVHTree = None

SEG_ID_ATTR = "u1_seg_id"
SEG_COL_ATTR = "U1_SegColor"
SEG_MAT_NAME = "U1_UVTest_Seg_Mat"
_SEAM_HANDLE_KEY = "u1cs_v2_seam_3d_handle"

# Активный интерактивный инструмент вьюпорта (пока непустой — Smart Card UI ставится на паузу!)
ACTIVE_MODAL_TOOL = {"id": "", "label": ""}

# Состояние предпросмотра на вкладке «Сегментация»
_PREVIEW = dict(active=False, source_name="", preview_name="", view=None, uv_result=None, saved=False, repair=False, keep_tools=None, uncolored_head=0, isolate_head=0,
                hierarchy=None, face_rgb=None, areas_mm2=None, labels=None, n_segs=0,
                tool_per_face=None, updated_colors={}, explode_amt=0., seam_pts_world=None)

_SEAM_CACHE = {"key": None, "pts": None}
_SEAM_HANDLE = None


class CancelledError(Exception):
    pass


def check_cancel(cancel_check):
    if cancel_check is not None and cancel_check():
        raise CancelledError("Операция отменена")


def report_progress(progress_cb, frac, stage=None):
    if progress_cb is not None:
        progress_cb(max(0.0, min(1.0, float(frac))), stage)


def set_active_modal_tool(tool_id="", label=""):
    ACTIVE_MODAL_TOOL["id"] = str(tool_id or "")
    ACTIVE_MODAL_TOOL["label"] = str(label or "")


def is_modal_tool_active():
    return bool(ACTIVE_MODAL_TOOL["id"])


def is_preview_active():
    layer = _PREVIEW.get('view')
    if not _PREVIEW["active"] or layer is None:
        return False
    source = layer.source_object()
    # Discard stale overlays after an Outliner selection change. No edits to Blender IDs here.
    if source is None or (not layer.overridden and layer.was_active and layer.was_selected
                          and layer.matches_context(bpy.context) and
                          (source != bpy.context.view_layer.objects.active or
                           not source.select_get(view_layer=bpy.context.view_layer)
                           or source.hide_get(view_layer=bpy.context.view_layer) or source.hide_viewport
                           or source.mode != 'OBJECT')):
        forget_preview()
        return False
    _PREVIEW["source_name"] = source.name
    return True


def is_service_obj(o):
    if o is None:
        return True
    return (
        o.name.endswith("_U1_PREVIEW")
        or bool(o.get("u1cs_is_preview"))
        or bool(o.get("u1cs_volume_mask"))
        or bool(o.get("u1cs_volume_backup"))
        or bool(o.get("u1cs_paint_backup"))
        or bool(o.get("u1cs_semantic_extract"))
    )


def get_clean_root_name(obj):
    if obj is None:
        return "Model"
    saved = obj.get("u1cs_root_name", "")
    if saved:
        return str(saved)
    nm = obj.name
    nm = re.sub(r"(_ОРИГ|_U1_Сегм\d*|_U1_PREVIEW|\.\d{3})+$", "", nm)
    return nm or obj.name


# =====================================================================
# 1. ЦВЕТОВОЕ ПРОСТРАНСТВО CIE Lab И ЧТЕНИЕ ТЕКСТУРЫ
# =====================================================================

def srgb_to_linear_np(srgb):
    s = np.clip(srgb, 0.0, 1.0)
    return np.where(s <= 0.04045, s / 12.92, ((s + 0.055) / 1.055) ** 2.4).astype(np.float32)


def linear_to_srgb_np(lin):
    l = np.clip(lin, 0.0, 1.0)
    return np.where(l <= 0.0031308, l * 12.92, 1.055 * (l ** (1.0 / 2.4)) - 0.055).astype(np.float32)


def linear_rgb_to_lab_np(lin_rgb):
    rgb = np.clip(np.asarray(lin_rgb, dtype=np.float32), 0.0, 1.0)
    x = rgb[:, 0] * 0.4124564 + rgb[:, 1] * 0.3575761 + rgb[:, 2] * 0.1804375
    y = rgb[:, 0] * 0.2126729 + rgb[:, 1] * 0.7151522 + rgb[:, 2] * 0.0721750
    z = rgb[:, 0] * 0.0193339 + rgb[:, 1] * 0.1191920 + rgb[:, 2] * 0.9503041
    x /= 0.95047
    z /= 1.08883
    eps = 0.008856
    kappa = 903.3
    fx = np.where(x > eps, np.cbrt(np.maximum(x, 0.0)), (kappa * x + 16.0) / 116.0)
    fy = np.where(y > eps, np.cbrt(np.maximum(y, 0.0)), (kappa * y + 16.0) / 116.0)
    fz = np.where(z > eps, np.cbrt(np.maximum(z, 0.0)), (kappa * z + 16.0) / 116.0)
    L = 116.0 * fy - 16.0
    a = 500.0 * (fx - fy)
    b = 200.0 * (fy - fz)
    return np.stack([L, a, b], axis=1).astype(np.float32)


def lab_to_linear_rgb_np(lab):
    L = lab[:, 0]
    a = lab[:, 1]
    b = lab[:, 2]
    fy = (L + 16.0) / 116.0
    fx = fy + a / 500.0
    fz = fy - b / 200.0
    eps = 0.008856
    kappa = 903.3
    x = np.where(fx ** 3 > eps, fx ** 3, (116.0 * fx - 16.0) / kappa) * 0.95047
    y = np.where(L > kappa * eps, ((L + 16.0) / 116.0) ** 3, L / kappa)
    z = np.where(fz ** 3 > eps, fz ** 3, (116.0 * fz - 16.0) / kappa) * 1.08883
    r = x * 3.2404542 - y * 1.5371385 - z * 0.4985314
    g = -x * 0.9692660 + y * 1.8760108 + z * 0.0415560
    bl = x * 0.0556434 - y * 0.2040259 + z * 1.0572252
    return np.clip(np.stack([r, g, bl], axis=1), 0.0, 1.0).astype(np.float32)


def delight_lab(lab, strength=0.25):
    """Мягко осветляет запечённые тени в цветных складках, не трогая истинно чёрные детали."""
    s = max(0.0, min(0.85, float(strength)))
    if s <= 1e-4:
        return lab
    out = lab.copy()
    L = out[:, 0]
    chroma = np.sqrt(out[:, 1] ** 2 + out[:, 2] ** 2)
    # Истинно чёрный имеет низкую яркость И низкую насыщенность
    color_mask = np.clip((chroma - 6.0) / 18.0, 0.0, 1.0)
    target_L = float(np.percentile(L, 78)) if len(L) else 65.0
    shadow_boost = np.maximum(0.0, target_L - L) * (0.55 * s) * (0.35 + 0.65 * color_mask)
    out[:, 0] = np.clip(L + shadow_boost, 0.0, 100.0)
    return out


def _find_diffuse_image(mat):
    if mat is None or not getattr(mat, "use_nodes", False) or not mat.node_tree:
        return None
    nodes = mat.node_tree.nodes
    for n in nodes:
        if n.type == 'BSDF_PRINCIPLED':
            inp = n.inputs.get("Base Color")
            if inp and inp.is_linked:
                stack = [inp.links[0].from_node]
                visited = set()
                while stack:
                    cur = stack.pop()
                    if cur in visited:
                        continue
                    visited.add(cur)
                    if cur.type == 'TEX_IMAGE' and cur.image and cur.image.size[0] > 0:
                        return cur.image
                    for ci in cur.inputs:
                        if ci.is_linked:
                            stack.append(ci.links[0].from_node)
    for n in nodes:
        if n.type == 'TEX_IMAGE' and n.image and n.image.size[0] > 0:
            nm = (n.image.name or "").lower()
            if not any(k in nm for k in ("normal", "rough", "metal", "ao", "bump", "height")):
                return n.image
    return None


def _get_mat_linear_rgb(mat):
    if mat is None:
        return (0.65, 0.65, 0.65)
    if getattr(mat, "use_nodes", False) and mat.node_tree:
        for n in mat.node_tree.nodes:
            if n.type == 'BSDF_PRINCIPLED':
                col = n.inputs["Base Color"].default_value
                return (float(col[0]), float(col[1]), float(col[2]))
    dc = mat.diffuse_color
    return (float(dc[0]), float(dc[1]), float(dc[2]))


def _sample_image_bilinear(pixels_hwc, uv_xy, extension="REPEAT"):
    h, w, _ = pixels_hwc.shape
    u = uv_xy[:,0]*w - .5
    v = uv_xy[:,1]*h - .5
    x0 = np.floor(u).astype(np.int64)
    y0 = np.floor(v).astype(np.int64)
    dx = (u - x0)[:,None]
    dy = (v - y0)[:,None]
    def bound(coord,n):
        return coord % n if extension=="REPEAT" else np.clip(coord,0,n-1)
    x1, y1 = bound(x0+1,w), bound(y0+1,h)
    x0, y0 = bound(x0,w), bound(y0,h)
    c00 = pixels_hwc[y0, x0]
    c10 = pixels_hwc[y0, x1]
    c01 = pixels_hwc[y1, x0]
    c11 = pixels_hwc[y1, x1]
    return ((c00 * (1.0 - dx) + c10 * dx) * (1.0 - dy) + (c01 * (1.0 - dx) + c11 * dx) * dy).astype(np.float32)


def extract_face_linear_colors(obj, source="AUTO"):
    """Извлекает линейный RGB (float32[N, 3]) на каждый полигон из UV-текстуры, Color Attributes или материалов."""
    me = obj.data
    n_polys = len(me.polygons)
    if n_polys == 0:
        return np.zeros((0, 3), dtype=np.float32), "NONE"

    if source=="NONE":
        return np.full((n_polys,3),.65,np.float32),"NONE"
    # 1. Пробуем UV-текстуры материалов (главный путь для Meshy / Tripo AI)
    uv_layer = me.uv_layers.active
    has_uv = uv_layer is not None and len(uv_layer.data) == len(me.loops)
    mat_images = {}
    materials=[slot.material for slot in obj.material_slots]
    for mi, m in enumerate(materials):
        if source in {"AUTO","TEXTURE"} and m is not None and m.name != SEG_MAT_NAME:
            img = _find_diffuse_image(m)
            if img is not None:
                mat_images[mi] = img

    if has_uv and mat_images:
        n_loops = len(me.loops)
        uv_flat = np.empty(n_loops * 2, dtype=np.float32)
        uv_layer.data.foreach_get("uv", uv_flat)
        uv_loops = uv_flat.reshape((n_loops, 2))

        totals = np.empty(n_polys, dtype=np.int32)
        me.polygons.foreach_get("loop_total", totals)
        face_of_loop = np.repeat(np.arange(n_polys, dtype=np.int32), totals)

        # Средний UV на полигон (быстро и чисто)
        inv_t = 1.0 / np.maximum(totals, 1).astype(np.float32)
        face_uv = np.zeros((n_polys, 2), dtype=np.float32)
        face_uv[:, 0] = np.bincount(face_of_loop, weights=uv_loops[:, 0], minlength=n_polys) * inv_t
        face_uv[:, 1] = np.bincount(face_of_loop, weights=uv_loops[:, 1], minlength=n_polys) * inv_t

        mat_idx = np.empty(n_polys, dtype=np.int32)
        me.polygons.foreach_get("material_index", mat_idx)

        out_rgb = np.full((n_polys, 3), 0.65, dtype=np.float32)
        img_cache = {}
        for mi, m in enumerate(materials):
            mask = (mat_idx == mi)
            if not np.any(mask):
                continue
            img = mat_images.get(mi)
            if img is not None:
                if img.name not in img_cache:
                    w, h = img.size[0], img.size[1]
                    px = np.empty(w * h * 4, dtype=np.float32)
                    img.pixels.foreach_get(px)
                    px_rgb = px.reshape((h, w, 4))[:, :, :3]
                    cs = getattr(img.colorspace_settings, "name", "sRGB")
                    if "sRGB" in cs or "SRGB" in cs.upper():
                        px_rgb = srgb_to_linear_np(px_rgb)
                    img_cache[img.name] = px_rgb
                out_rgb[mask] = _sample_image_bilinear(img_cache[img.name], face_uv[mask])
            else:
                out_rgb[mask] = _get_mat_linear_rgb(m)
        return np.clip(out_rgb, 0.0, 1.0), "TEXTURE"

    if source=="TEXTURE":
        raise ValueError("У выбранной модели нет доступной UV-текстуры")
    # 2. Color Attributes (кроме нашего служебного U1_SegColor)
    attrs=list(me.color_attributes) if source in {"AUTO","VERTEX"} else []
    active=me.color_attributes.active_color
    if active in attrs:
        attrs.remove(active);attrs.insert(0,active)
    for attr in attrs:
        if attr.name == SEG_COL_ATTR:
            continue
        if attr.domain == 'CORNER' and len(attr.data) == len(me.loops):
            c_flat = np.empty(len(me.loops) * 4, dtype=np.float32)
            attr.data.foreach_get("color", c_flat)
            c_rgb = c_flat.reshape((-1, 4))[:, :3]
            totals = np.empty(n_polys, dtype=np.int32)
            me.polygons.foreach_get("loop_total", totals)
            fol = np.repeat(np.arange(n_polys, dtype=np.int32), totals)
            inv_t = 1.0 / np.maximum(totals, 1).astype(np.float32)
            out = np.zeros((n_polys, 3), dtype=np.float32)
            for ch in range(3):
                out[:, ch] = np.bincount(fol, weights=c_rgb[:, ch], minlength=n_polys) * inv_t
            return np.clip(out, 0.0, 1.0), "VERTEX"
        elif attr.domain == 'POINT' and len(attr.data) == len(me.vertices):
            v_flat = np.empty(len(me.vertices) * 4, dtype=np.float32)
            attr.data.foreach_get("color", v_flat)
            v_rgb = v_flat.reshape((-1, 4))[:, :3]
            lv = np.empty(len(me.loops), dtype=np.int32)
            me.loops.foreach_get("vertex_index", lv)
            totals = np.empty(n_polys, dtype=np.int32)
            me.polygons.foreach_get("loop_total", totals)
            fol = np.repeat(np.arange(n_polys, dtype=np.int32), totals)
            inv_t = 1.0 / np.maximum(totals, 1).astype(np.float32)
            out = np.zeros((n_polys, 3), dtype=np.float32)
            for ch in range(3):
                out[:, ch] = np.bincount(fol, weights=v_rgb[lv, ch], minlength=n_polys) * inv_t
            return np.clip(out, 0.0, 1.0), "VERTEX"

    if source=="VERTEX":
        raise ValueError("В выбранной сетке нет цветового атрибута")
    # 3. Текущие материалы объекта
    out = np.full((n_polys, 3), 0.65, dtype=np.float32)
    if materials:
        mat_idx = np.empty(n_polys, dtype=np.int32)
        me.polygons.foreach_get("material_index", mat_idx)
        for mi, m in enumerate(materials):
            mask = (mat_idx == mi)
            if np.any(mask):
                out[mask] = _get_mat_linear_rgb(m)
    if source=="MATERIALS" and not any(materials):
        raise ValueError("Нет назначенных материалов Blender")
    return out, "MATERIALS" if any(materials) else "NONE"


def compute_mesh_areas_mm2(obj, scene):
    me = obj.data
    n_polys = len(me.polygons)
    if n_polys == 0:
        return np.zeros(0, dtype=np.float64)
    a = _world_triangle_areas(obj)
    poly = np.empty(len(a),np.int32)
    me.loop_triangles.foreach_get("polygon_index", poly)
    return np.bincount(poly,weights=a,minlength=n_polys)*(1000.0*scene.unit_settings.scale_length)**2


# =====================================================================
# 2. КВАНТОВАНИЕ СЕГМЕНТОВ В ГОЛОВЫ T1–T4 (CIE Lab K-MEANS++)
# =====================================================================

def quantize_lab_kmeans(lab, weights, k, locked_centers_lab=None, chroma_weight=1.25, iters=18):
    n = len(lab)
    k = max(1, min(int(k), n))
    w_lab = lab.astype(np.float64).copy()
    w_lab[:, 1] *= float(chroma_weight)
    w_lab[:, 2] *= float(chroma_weight)
    wt = np.maximum(np.asarray(weights, dtype=np.float64), 1e-9)

    centers = np.zeros((k, 3), dtype=np.float64)
    locked_idx = set()
    if locked_centers_lab:
        for pos, lc in locked_centers_lab:
            if 0 <= pos < k:
                centers[pos] = (lc[0], lc[1] * chroma_weight, lc[2] * chroma_weight)
                locked_idx.add(pos)

    rng = np.random.default_rng(1337)
    chosen = list(locked_idx)
    if not chosen:
        first = int(np.argmax(wt))
        centers[0] = w_lab[first]
        chosen.append(0)

    for c_i in range(k):
        if c_i in chosen:
            continue
        cur_c = centers[chosen]
        d2 = np.min(((w_lab[:, None, :] - cur_c[None, :, :]) ** 2).sum(axis=2), axis=1)
        probs = d2 * wt
        s = float(probs.sum())
        pick = int(np.argmax(d2)) if s <= 1e-12 else int(rng.choice(n, p=probs / s))
        centers[c_i] = w_lab[pick]
        chosen.append(c_i)

    labels = np.full(n, -1, dtype=np.int32)
    for _ in range(iters):
        d2 = ((w_lab[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        new_lab = np.argmin(d2, axis=1).astype(np.int32)
        if np.array_equal(new_lab, labels):
            break
        labels = new_lab
        for c_i in range(k):
            if c_i in locked_idx:
                continue
            m = (labels == c_i)
            if np.any(m):
                w_m = wt[m]
                centers[c_i] = (w_lab[m] * w_m[:, None]).sum(axis=0) / max(float(w_m.sum()), 1e-9)

    unw_centers = centers.copy()
    unw_centers[:, 1] /= float(chroma_weight)
    unw_centers[:, 2] /= float(chroma_weight)
    return labels, unw_centers.astype(np.float32)


def auto_color_segments_np(
    seg_labels,
    face_rgb,
    areas_mm2,
    model_slots,
    palette_mode="AUTO_LAB",
    delight_strength=0.25,
    chroma_weight=1.25,
):
    """
    Красит КАЖДЫЙ сегмент целиком в одну из активных голов T1–T4 по его среднему цвету в CIE Lab.
    Возвращает (tool_per_face: int32[N] 1..4, updated_colors: dict[slot_idx -> linear_rgb]).
    """
    n_faces = len(seg_labels)
    if n_faces and not model_slots:
        raise ValueError("Нет активных модельных катушек")
    if n_faces == 0:
        return np.ones(n_faces, dtype=np.int32), {}

    n_segs = int(seg_labels.max()) + 1
    face_lab = linear_rgb_to_lab_np(face_rgb)
    if delight_strength > 0.0:
        face_lab = delight_lab(face_lab, strength=delight_strength)

    seg_areas = np.bincount(seg_labels, weights=areas_mm2, minlength=n_segs)
    safe_a = np.maximum(seg_areas, 1e-9)
    seg_lab = np.zeros((n_segs, 3), dtype=np.float32)
    for ch in range(3):
        seg_lab[:, ch] = np.bincount(seg_labels, weights=face_lab[:, ch] * areas_mm2, minlength=n_segs) / safe_a

    if palette_mode != "MATCH_SPOOLS" and n_segs < len(model_slots):
        # Even the last slot must participate if it is locked.
        locked_slots = [slot for slot in model_slots if slot["locked"]]
        free_slots = [slot for slot in model_slots if not slot["locked"]]
        if len(locked_slots) >= n_segs:
            palette_mode = "MATCH_SPOOLS"
            model_slots = locked_slots
        else:
            model_slots = locked_slots + free_slots[:n_segs-len(locked_slots)]
    k = min(len(model_slots), n_segs)
    updated_colors = {}

    if palette_mode == "MATCH_SPOOLS":
        spool_rgbs = np.array([s["color"] for s in model_slots], dtype=np.float32)
        spool_labs = linear_rgb_to_lab_np(spool_rgbs)
        w_seg = seg_lab.copy()
        w_sp = spool_labs.copy()
        w_seg[:, 1:] *= float(chroma_weight)
        w_sp[:, 1:] *= float(chroma_weight)
        d2 = ((w_seg[:, None, :] - w_sp[None, :, :]) ** 2).sum(axis=2)
        local_seg_lbl = np.argmin(d2, axis=1).astype(np.int32)
    else:
        locked = []
        for pos, s in enumerate(model_slots[:k]):
            if s["locked"]:
                lc = linear_rgb_to_lab_np(np.array([s["color"]], dtype=np.float32))[0]
                locked.append((pos, lc))
        local_seg_lbl, centers_lab = quantize_lab_kmeans(
            seg_lab, seg_areas, k=k, locked_centers_lab=locked, chroma_weight=chroma_weight
        )
        if not locked:
            area_by_c = np.bincount(local_seg_lbl, weights=seg_areas, minlength=k)
            order = np.argsort(-area_by_c)
            inv_order = np.empty(k, dtype=np.int32)
            inv_order[order] = np.arange(k, dtype=np.int32)
            local_seg_lbl = inv_order[local_seg_lbl]
            centers_lab = centers_lab[order]
        centers_rgb = lab_to_linear_rgb_np(centers_lab)
        for pos, s in enumerate(model_slots[:k]):
            if not s["locked"]:
                updated_colors[s["idx"]] = tuple(float(v) for v in centers_rgb[pos])

    seg_to_tool = np.array([int(model_slots[int(local_seg_lbl[sid])]["idx"]) for sid in range(n_segs)], dtype=np.int32)
    return seg_to_tool[seg_labels], updated_colors


# =====================================================================
# 3. 3 СПОСОБА СЕГМЕНТАЦИИ: ГИБРИД / ПО ЦВЕТУ / ПО ФОРМЕ (SDF + ГРАНИ)
# =====================================================================

class SegHierarchy:
    """Компактный кэш дендрограммы слияний: мгновенно выдаёт разбиение на любое число сегментов 2..64."""

    def __init__(self, orig_poly_count, proxy_face_count, history, costs, orig2proxy, method="HYBRID"):
        self.orig_poly_count = int(orig_poly_count)
        self.proxy_face_count = int(proxy_face_count)
        self.history = history
        self.costs = costs
        self.orig2proxy = orig2proxy.astype(np.int32)
        self.method = method
        self._cache = {}

    def labels_for_k(self, k):
        k = max(1, min(int(k), self.proxy_face_count))
        if k in self._cache:
            return self._cache[k]
        n = self.proxy_face_count
        t = max(0, n - k)
        parent = np.arange(n, dtype=np.int32)

        def find(x):
            root = x
            while parent[root] != root:
                root = parent[root]
            while parent[x] != root:
                parent[x], x = root, parent[x]
            return root

        for a, b in self.history[:t]:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        raw = np.array([find(i) for i in range(n)], dtype=np.int32)
        _, p_lab = np.unique(raw, return_inverse=True)
        o_lab = p_lab[self.orig2proxy].astype(np.int32)
        uniq, dense = np.unique(o_lab, return_inverse=True)
        res = (dense.astype(np.int32), len(uniq))
        if len(self._cache) > 12:
            self._cache.clear()
        self._cache[k] = res
        return res

    def auto_k(self, lo=3, hi=24):
        if not self.costs:
            return 8
        n = self.proxy_face_count
        hi = min(hi, max(lo + 1, n - 1))
        best_k = 8
        best_ratio = -1.0
        for k in range(max(2, lo), hi + 1):
            idx = n - k
            if 1 <= idx < len(self.costs):
                c_next = float(self.costs[idx])
                c_prev = max(float(self.costs[idx - 1]), 1e-9)
                r = c_next / c_prev
                if r > best_ratio:
                    best_ratio = r
                    best_k = k
        return int(best_k)


def build_proxy_mesh(context, obj, target_faces=4200):
    """The decimator only needs topology. Never link the user's mesh to a second object."""
    from .lasso_paint import _get
    src = obj.data if not obj.modifiers else obj.evaluated_get(context.evaluated_depsgraph_get()).data
    tri_count = len(src.loop_triangles)
    bm = bmesh.new()
    tmp = bare = None
    try:
        if tri_count <= target_faces:
            bm.from_mesh(src)
        else:
            # Coordinates and face indices only. In particular no slots, texture nodes, or custom IDs.
            coords = _get(src.vertices, "co", np.float32, 3)
            corners = np.empty(len(src.loops), dtype=np.int32)
            _read_corners(src, "vertex_index", corners)
            starts = _get(src.polygons, "loop_start")
            bare = bpy.data.meshes.new("TMP_U1_Geometry")
            bare.vertices.add(len(coords))
            bare.vertices.foreach_set('co', coords.ravel())
            bare.loops.add(len(corners))
            bare.polygons.add(len(starts))
            bare.loops.foreach_set("vertex_index", corners)
            bare.polygons.foreach_set('loop_start', starts)
            bare.update(calc_edges=True)
            del coords, corners, starts
            tmp = bpy.data.objects.new("TMP_U1_SEG_PROXY", bare)
            md = tmp.modifiers.new("U1_DEC", 'DECIMATE')
            md.decimate_type = 'COLLAPSE'
            md.ratio = max(0.002, float(target_faces) / float(tri_count))
            md.use_collapse_triangulate = True
            context.scene.collection.objects.link(tmp)
            dg = context.evaluated_depsgraph_get()
            bm.from_mesh(tmp.evaluated_get(dg).data)
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1.e-6)
        bm.verts.index_update()
        verts = np.empty((len(bm.verts), 3), dtype=np.float64)
        for i, v in enumerate(bm.verts):
            verts[i] = v.co[:]
        faces = np.empty((len(bm.faces), 3), dtype=np.int32)
        for i, f in enumerate(bm.faces):
            vs = f.verts
            faces[i] = (vs[0].index, vs[1].index, vs[2].index)
        return verts, faces
    finally:
        bm.free()
        if tmp is not None:
            bpy.data.objects.remove(tmp, do_unlink=True)
        if bare is not None and bare.users == 0:
            bpy.data.meshes.remove(bare)


def face_geometry(verts, faces):
    v0 = verts[faces[:, 0]]
    v1 = verts[faces[:, 1]]
    v2 = verts[faces[:, 2]]
    centers = (v0 + v1 + v2) / 3.0
    cross = np.cross(v1 - v0, v2 - v0)
    lengths = np.linalg.norm(cross, axis=1)
    normals = cross / np.maximum(lengths, 1e-16)[:, None]
    return centers, normals, 0.5 * lengths


def _cone_directions(count=14, cone_deg=110.0):
    half = math.radians(cone_deg) * 0.5
    cos_half = math.cos(half)
    dirs = np.empty((count, 3), dtype=np.float64)
    angles = np.empty(count, dtype=np.float64)
    ga = math.pi * (3.0 - math.sqrt(5.0))
    for i in range(count):
        ct = 1.0 - (1.0 - cos_half) * ((i + 0.5) / count)
        st = math.sqrt(max(0.0, 1.0 - ct * ct))
        phi = i * ga
        dirs[i] = (st * math.cos(phi), st * math.sin(phi), ct)
        angles[i] = math.acos(max(-1.0, min(1.0, ct)))
    return dirs, angles


def compute_sdf_bvh(verts, faces, centers, normals, scale, bvh, ray_count=14, progress_cb=None, cancel_check=None):
    inward = -normals
    helper = np.zeros_like(inward)
    flat = np.abs(inward[:, 2]) < 0.9
    helper[flat] = (0.0, 0.0, 1.0)
    helper[~flat] = (1.0, 0.0, 0.0)
    t = np.cross(helper, inward)
    t /= np.maximum(np.linalg.norm(t, axis=1), 1e-16)[:, None]
    bax = np.cross(inward, t)

    base, base_ang = _cone_directions(ray_count, 110.0)
    dirs = (
        base[None, :, 0, None] * t[:, None, :]
        + base[None, :, 1, None] * bax[:, None, :]
        + base[None, :, 2, None] * inward[:, None, :]
    )
    weights = 1.0 / (base_ang + 0.15)
    eps = max(1e-6, scale * 1e-4)
    max_dist = max(1e-3, scale * 3.0)
    nf = len(faces)
    origins = centers + inward * eps
    sdf = np.zeros(nf, dtype=np.float64)
    valid = np.zeros(nf, dtype=bool)
    rc = bvh.ray_cast
    step_p = max(120, nf // 12)

    for fi in range(nf):
        if fi and (fi % step_p == 0):
            check_cancel(cancel_check)
            report_progress(progress_cb, 0.14 + 0.28 * (fi / float(max(1, nf))), f"Анализ формы SDF ({fi}/{nf})")
        ox, oy, oz = origins[fi]
        origin = (ox, oy, oz)
        fd = dirs[fi]
        d_list, w_list = [], []
        for ri in range(ray_count):
            dx, dy, dz = fd[ri]
            loc, nor, idx, dist = rc(origin, (dx, dy, dz), max_dist)
            if idx is None or nor is None:
                continue
            if nor[0] * dx + nor[1] * dy + nor[2] * dz <= 0.0:
                continue
            d_list.append(dist)
            w_list.append(weights[ri])
        if not d_list:
            continue
        d = np.asarray(d_list)
        w = np.asarray(w_list)
        if len(d) > 3:
            med, sd = np.median(d), np.std(d)
            if sd > 1e-12:
                keep = np.abs(d - med) <= sd
                if keep.sum() >= 2:
                    d, w = d[keep], w[keep]
        sdf[fi] = float(np.sum(d * w) / np.sum(w))
        valid[fi] = True

    if not valid.any():
        return np.zeros(nf, dtype=np.float64)
    sdf[~valid] = float(np.median(sdf[valid]))
    lo, hi = float(sdf.min()), float(sdf.max())
    if hi - lo < 1e-12:
        return np.zeros(nf, dtype=np.float64)
    norm = (sdf - lo) / (hi - lo)
    return np.log(norm * 4.0 + 1.0) / math.log(5.0)


def build_proxy_pairs(verts, faces, centers, normals, convex_eta=0.12):
    edge_map = {}
    for fi in range(len(faces)):
        a, b, c = int(faces[fi, 0]), int(faces[fi, 1]), int(faces[fi, 2])
        for u, v in ((a, b), (b, c), (c, a)):
            key = (u, v) if u < v else (v, u)
            slot = edge_map.get(key)
            if slot is None:
                edge_map[key] = [fi, -1]
            elif slot[1] == -1:
                slot[1] = fi

    pairs = {}
    for (u, v), (f1, f2) in edge_map.items():
        if f2 == -1:
            continue
        elen = float(np.linalg.norm(verts[u] - verts[v]))
        if elen <= 0.0:
            continue
        n1, n2 = normals[f1], normals[f2]
        concave = float(np.dot(n1, centers[f2] - centers[f1])) > 0.0
        cosang = float(np.clip(np.dot(n1, n2), -1.0, 1.0))
        ang = (1.0 if concave else convex_eta) * (1.0 - cosang)
        key = (f1, f2) if f1 < f2 else (f2, f1)
        slot = pairs.get(key)
        if slot is None:
            pairs[key] = [elen, ang * elen]
        else:
            slot[0] += elen
            slot[1] += ang * elen
    return pairs


def smooth_sdf(sdf, pairs, iterations=4, sigma=0.18):
    if iterations <= 0 or not pairs:
        return sdf
    n = len(sdf)
    ia = np.array([k[0] for k in pairs.keys()], dtype=np.int32)
    ib = np.array([k[1] for k in pairs.keys()], dtype=np.int32)
    el = np.array([v[0] for v in pairs.values()], dtype=np.float64)
    src = np.concatenate([ia, ib])
    dst = np.concatenate([ib, ia])
    base_w = np.concatenate([el, el])
    out = sdf.copy()
    inv = 1.0 / max(sigma, 1e-6)
    for _ in range(iterations):
        rw = base_w * np.exp(-np.abs(out[src] - out[dst]) * inv)
        num = np.bincount(src, weights=rw * out[dst], minlength=n) + out
        den = np.bincount(src, weights=rw, minlength=n) + 1.0
        out = num / np.maximum(den, 1e-12)
    return out


class HybridRegionGraph:
    """Универсальный иерархический граф: поддерживает Цвет (CIE Lab), Форму (SDF+Угол) и Гибрид."""

    def __init__(self, areas, sdf, lab, centers, pairs, w_sdf=1.0, w_ang=1.15, w_col=0.0):
        n = len(areas)
        self.n = n
        self.alive = np.ones(n, dtype=bool)
        self.area = areas.astype(np.float64).copy()
        self.sdf = sdf.astype(np.float64).copy() if sdf is not None else np.zeros(n, dtype=np.float64)
        self.lab = lab.astype(np.float64).copy() if lab is not None else np.zeros((n, 3), dtype=np.float64)
        self.cen = centers.astype(np.float64).copy()
        self.version = np.zeros(n, dtype=np.int64)
        self.w_sdf = float(w_sdf)
        self.w_ang = float(w_ang)
        self.w_col = float(w_col)
        self.total_area = max(float(areas.sum()), 1e-12)
        lens = [v[0] for v in pairs.values()]
        self.mean_len = float(np.mean(lens)) if lens else 1.0
        self.nbr = [dict() for _ in range(n)]
        for (a, b), (L, S) in pairs.items():
            shared = [L, S]
            self.nbr[a][b] = shared
            self.nbr[b][a] = shared

    def cost(self, a, b):
        L, S = self.nbr[a][b]
        ang = S / max(L, 1e-12)
        dsdf = abs(self.sdf[a] - self.sdf[b]) if self.w_sdf > 0.0 else 0.0
        if self.w_col > 0.0:
            dl = self.lab[a] - self.lab[b]
            # Нормированная перцептивная дистанция CIE Lab (~0..2.5)
            dcol = math.sqrt(dl[0] * dl[0] + 1.44 * (dl[1] * dl[1] + dl[2] * dl[2])) / 35.0
        else:
            dcol = 0.0
        size = math.sqrt(min(self.area[a], self.area[b]) / self.total_area)
        bnd = math.sqrt(max(L / self.mean_len, 1e-6))
        return (self.w_sdf * dsdf + self.w_ang * ang + self.w_col * dcol + 1e-5) * size / bnd

    def merge(self, a, b):
        aa, ab = self.area[a], self.area[b]
        tot = aa + ab
        if tot > 1e-15:
            self.sdf[a] = (self.sdf[a] * aa + self.sdf[b] * ab) / tot
            self.lab[a] = (self.lab[a] * aa + self.lab[b] * ab) / tot
            self.cen[a] = (self.cen[a] * aa + self.cen[b] * ab) / tot
        self.area[a] = tot
        na, nb = self.nbr[a], self.nbr[b]
        na.pop(b, None)
        nb.pop(a, None)
        for k, val in nb.items():
            self.nbr[k].pop(b, None)
            if k in na:
                na[k][0] += val[0]
                na[k][1] += val[1]
            else:
                na[k] = [val[0], val[1]]
            self.nbr[k][a] = na[k]
        self.nbr[b] = {}
        self.alive[b] = False
        self.version[a] += 1


def cluster_hybrid_hierarchy(
    areas, sdf, lab, centers, pairs,
    w_sdf=1.0, w_ang=1.15, w_col=1.0,
    stop_at=1, progress_cb=None, cancel_check=None,
):
    g = HybridRegionGraph(areas, sdf, lab, centers, pairs, w_sdf=w_sdf, w_ang=w_ang, w_col=w_col)
    history, costs, heap = [], [], []
    counter = 0
    for (a, b) in pairs.keys():
        heapq.heappush(heap, (g.cost(a, b), counter, a, b, 0, 0))
        counter += 1

    regions = g.n
    init_n = max(1, g.n)
    last_cost = 1e-6
    step_p = max(150, init_n // 12)
    merged_n = 0

    while heap and regions > stop_at:
        c, _, a, b, va, vb = heapq.heappop(heap)
        if not g.alive[a] or not g.alive[b]:
            continue
        if g.version[a] != va or g.version[b] != vb:
            continue
        if b not in g.nbr[a]:
            continue
        g.merge(a, b)
        history.append((int(a), int(b)))
        costs.append(float(c))
        last_cost = max(last_cost, float(c))
        regions -= 1
        merged_n += 1
        if merged_n % step_p == 0:
            check_cancel(cancel_check)
            report_progress(progress_cb, 0.48 + 0.28 * (merged_n / float(init_n)), f"Иерархия сегментов ({regions} зон)")
        for k in g.nbr[a].keys():
            heapq.heappush(heap, (g.cost(a, k), counter, a, k, int(g.version[a]), int(g.version[k])))
            counter += 1

    if regions > stop_at:
        ids = np.flatnonzero(g.alive)
        r = len(ids)
        cen = g.cen[ids]
        in_tree = np.zeros(r, dtype=bool)
        best = np.full(r, np.inf)
        best_from = np.zeros(r, dtype=np.int64)
        in_tree[0] = True
        cur = 0
        mst = []
        for _ in range(r - 1):
            d = np.linalg.norm(cen - cen[cur], axis=1)
            upd = d < best
            best = np.where(upd, d, best)
            best_from = np.where(upd, cur, best_from)
            best[in_tree] = np.inf
            nxt = int(np.argmin(best))
            if not np.isfinite(best[nxt]):
                break
            mst.append((float(best[nxt]), int(best_from[nxt]), nxt))
            in_tree[nxt] = True
            cur = nxt
        mst.sort()
        parent = list(range(r))

        def find(v):
            while parent[v] != v:
                parent[v] = parent[parent[v]]
                v = parent[v]
            return v

        synth = last_cost
        for _d, u, v in mst:
            if regions <= stop_at:
                break
            ru, rv = find(u), find(v)
            if ru == rv:
                continue
            parent[rv] = ru
            history.append((int(ids[ru]), int(ids[rv])))
            synth *= 1.06
            costs.append(synth)
            regions -= 1

    return history, costs


def analyze_creases_hierarchy_np(
    npoly, fa, fb, angles_deg, elen, farea, centers,
    crease_angle=28.0, progress_cb=None, cancel_check=None,
):
    """Hard-Surface сегментация по углам складок с поглощением фасок (fillet strips)."""
    parent = np.arange(npoly, dtype=np.int32)

    def find(x):
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:
            parent[x], x = root, parent[x]
        return root

    report_progress(progress_cb, 0.25, "Сборка графа острых граней")
    left = [dict() for _ in range(npoly)]
    for i in range(len(fa)):
        a, b = int(fa[i]), int(fb[i])
        if a == b:
            continue
        left[a][b] = left[a].get(b, 0) + 1
        left[b][a] = left[b].get(a, 0) + 1

    history, costs = [], []
    limit = float(crease_angle)
    sorted_e = np.argsort(angles_deg, kind="stable").tolist()
    step_chk = max(30000, len(sorted_e) // 10)

    for idx_k, i in enumerate(sorted_e):
        if idx_k and (idx_k % step_chk == 0):
            check_cancel(cancel_check)
            report_progress(progress_cb, 0.28 + 0.35 * (idx_k / max(1, len(sorted_e))), "Выделение панелей по складкам")
        ang = float(angles_deg[i])
        if ang >= limit:
            break
        ra, rb = find(int(fa[i])), find(int(fb[i]))
        if ra == rb:
            continue
        n_left = left[ra].get(rb, 0) - 1
        if n_left > 0:
            left[ra][rb] = n_left
            left[rb][ra] = n_left
            continue
        history.append((int(fa[i]), int(fb[i])))
        costs.append(ang)
        left[ra].pop(rb, None)
        left[rb].pop(ra, None)
        if len(left[ra]) < len(left[rb]):
            ra, rb = rb, ra
        parent[rb] = ra
        for c, n in left[rb].items():
            left[ra][c] = left[ra].get(c, 0) + n
            left[c].pop(rb, None)
            left[c][ra] = left[ra][c]
        left[rb] = dict()

    check_cancel(cancel_check)
    report_progress(progress_cb, 0.68, "Поглощение мелких фасок")
    roots = np.array([find(i) for i in range(npoly)], dtype=np.int32)
    area_of = {}
    for f in range(npoly):
        r = int(roots[f])
        area_of[r] = area_of.get(r, 0.0) + float(farea[f])

    wall = [dict() for _ in range(npoly)]
    for i in range(len(fa)):
        ra, rb = int(roots[int(fa[i])]), int(roots[int(fb[i])])
        if ra == rb:
            continue
        w = float(elen[i])
        wall[ra][rb] = wall[ra].get(rb, 0.0) + w
        wall[rb][ra] = wall[rb].get(ra, 0.0) + w

    heap = [(a, r) for r, a in area_of.items()]
    heapq.heapify(heap)
    alive = len(area_of)
    while heap:
        small, r = heapq.heappop(heap)
        if find(r) != r or abs(area_of.get(r, -1.0) - small) > 1e-12:
            continue
        if not wall[r]:
            continue
        host = find(max(wall[r].items(), key=lambda kv: kv[1])[0])
        if host == r:
            continue
        history.append((r, host))
        costs.append(limit + small)
        parent[r] = host
        area_of[host] = area_of.get(host, 0.0) + small
        area_of.pop(r, None)
        wall[host].pop(r, None)
        wall[r].pop(host, None)
        for c, w in wall[r].items():
            wall[host][c] = wall[host].get(c, 0.0) + w
            wall[c].pop(r, None)
            wall[c][host] = wall[host][c]
        wall[r] = dict()
        alive -= 1
        heapq.heappush(heap, (area_of[host], host))

    if alive > 1:
        live = np.array([find(i) for i in range(npoly)], dtype=np.int32)
        ids = np.unique(live)
        r = len(ids)
        index = {int(v): i for i, v in enumerate(ids)}
        slot = np.array([index[int(v)] for v in live], dtype=np.int64)
        wsum = np.bincount(slot, weights=farea, minlength=r)
        wsum[wsum <= 0.0] = 1.0
        cen = np.stack([np.bincount(slot, weights=farea * centers[:, k], minlength=r) / wsum for k in range(3)], axis=1)
        in_tree = np.zeros(r, dtype=bool)
        best = np.full(r, np.inf)
        best_from = np.zeros(r, dtype=np.int64)
        in_tree[0] = True
        cur = 0
        mst = []
        for _ in range(r - 1):
            d = np.linalg.norm(cen - cen[cur], axis=1)
            upd = d < best
            best = np.where(upd, d, best)
            best_from = np.where(upd, cur, best_from)
            best[in_tree] = np.inf
            nxt = int(np.argmin(best))
            if not np.isfinite(best[nxt]):
                break
            mst.append((float(best[nxt]), int(best_from[nxt]), nxt))
            in_tree[nxt] = True
            cur = nxt
        mst.sort()
        synth = costs[-1] if costs else 1.0
        for _d, u, v in mst:
            ru, rv = find(int(ids[u])), find(int(ids[v]))
            if ru == rv:
                continue
            parent[rv] = ru
            history.append((ru, rv))
            synth *= 1.06
            costs.append(synth)
            alive -= 1

    return history, costs


def map_orig_to_proxy_bvh(orig_centers, bvh, progress_cb=None, cancel_check=None):
    npoly = len(orig_centers)
    mapping = np.zeros(npoly, dtype=np.int32)
    nearest = bvh.find_nearest
    step = max(2500, npoly // 12)
    for i in range(npoly):
        if i and (i % step == 0):
            check_cancel(cancel_check)
            report_progress(progress_cb, 0.78 + 0.12 * (i / float(max(1, npoly))), f"Привязка граней ({i:,}/{npoly:,})")
        p = orig_centers[i]
        hit = nearest((float(p[0]), float(p[1]), float(p[2])))
        if hit[2] is not None:
            mapping[i] = int(hit[2])
    return mapping


def project_orig_lab_to_proxy(orig_lab, orig_areas, mapping, n_proxy):
    """Переносит средний CIE Lab с оригинальной сетки на каждую грань прокси-сетки."""
    p_area = np.bincount(mapping, weights=orig_areas, minlength=n_proxy)
    safe_a = np.maximum(p_area, 1e-9)
    p_lab = np.zeros((n_proxy, 3), dtype=np.float32)
    for ch in range(3):
        p_lab[:, ch] = np.bincount(mapping, weights=orig_lab[:, ch] * orig_areas, minlength=n_proxy) / safe_a
    # Для пустых прокси-граней берём глобальную медиану
    empty = p_area <= 1e-12
    if np.any(empty) and np.any(~empty):
        p_lab[empty] = np.median(p_lab[~empty], axis=0)
    return p_lab


# =====================================================================
# 4. СВЯЗНЫЕ ОБЛАСТИ
# =====================================================================

def _face_components(lab, f1, f2, npoly):
    same = lab[f1] == lab[f2]
    a, b = f1[same], f2[same]
    comp = np.arange(npoly, dtype=np.int64)
    if a.size == 0:
        return comp
    for _ in range(1000):
        ca, cb = comp[a], comp[b]
        lo = np.minimum(ca, cb)
        old = comp.copy()
        np.minimum.at(comp, ca, lo)
        np.minimum.at(comp, cb, lo)
        for _j in range(6):
            comp = comp[comp]
        if np.array_equal(comp, old):
            break
    return comp


# =====================================================================
# 5. МАТЕРИАЛЫ U1 (T1–T4), РАДУГА СЕГМЕНТОВ, ПОСТОЯННЫЕ ШВЫ (UV SEAMS)
# =====================================================================

def palette_for_segments(labels, count):
    c = max(int(count), 1)
    first = np.zeros(c, dtype=np.int64)
    n = len(labels)
    if n:
        first[labels[::-1]] = np.arange(n - 1, -1, -1, dtype=np.int64)
    cols = np.zeros((c, 4), dtype=np.float32)
    for i in range(c):
        seed = (int(first[i]) * 2654435761) & 0xFFFFFFFF
        h = (seed & 0xFFFF) / 65535.0
        sat = 0.58 + 0.28 * (((seed >> 16) & 3) / 3.0)
        val = 0.74 + 0.26 * ((seed >> 18) & 1)
        r, g, b = colorsys.hsv_to_rgb(h, min(sat, 1.0), min(val, 1.0))
        cols[i] = (r, g, b, 1.0)
    return cols


def get_or_create_u1_material(slot_dict):
    idx = slot_dict["idx"]
    mat_name = f"U1_UVTest_T{idx}"
    mat = bpy.data.materials.get(mat_name)
    if mat is None:
        mat = bpy.data.materials.new(mat_name)
    elif (mat.get('u1cs_toolhead') == idx and mat.get('u1cs_filament') == slot_dict['type']
          and mat.use_nodes and mat.node_tree and
          all(abs(mat.diffuse_color[k] - slot_dict['color'][k]) < 1.e-7 for k in range(3))):
        bsdf = next((node for node in mat.node_tree.nodes if node.type == 'BSDF_PRINCIPLED'), None)
        if bsdf and all(abs(bsdf.inputs["Base Color"].default_value[k] - slot_dict['color'][k]) < 1.e-7
                        for k in range(3)):
            return mat
    return update_u1_material(mat, slot_dict)


def update_u1_material(mat, slot_dict):
    idx = slot_dict["idx"]
    finfo = presets.FILAMENT_DB.get(slot_dict["type"], presets.FILAMENT_DB["PLA"])
    col = slot_dict["color"]
    mat.diffuse_color = (float(col[0]), float(col[1]), float(col[2]), 1.0)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is None:
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    bsdf.inputs["Base Color"].default_value = (float(col[0]), float(col[1]), float(col[2]), 1.0)
    bsdf.inputs["Roughness"].default_value = float(finfo["roughness"])
    bsdf.inputs["Metallic"].default_value = float(finfo["metallic"])
    mat["u1cs_toolhead"] = int(idx)
    mat["u1cs_filament"] = str(slot_dict["type"])
    return mat


def get_or_create_seg_rainbow_material():
    """Материал для отображения цветных сегментов (работает в Material Preview И Rendered!)."""
    mat = bpy.data.materials.get(SEG_MAT_NAME)
    if mat and mat.node_tree and any(node.type == 'ATTRIBUTE' and node.attribute_name == SEG_COL_ATTR
                                     for node in mat.node_tree.nodes):
        return mat
    if mat is None:
        mat = bpy.data.materials.new(SEG_MAT_NAME)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = SEG_COL_ATTR
    bsdf.inputs["Roughness"].default_value = 0.55
    nt.links.new(attr.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    mat.diffuse_color = (0.5, 0.5, 0.5, 1.0)
    return mat


def ensure_u1_materials_on_object(obj, u1p, include_seg_mat=True):
    """Ставит на объект 4 материала U1_T1..U1_T4 (+ 5-й служебный слот U1_Seg_Rainbow_Mat при необходимости)."""
    me = obj.data
    # Do not tear down the slot arrays on each stroke, mode switch, or local undo.
    wanted = [get_or_create_u1_material(u1p.get_slot(i)) for i in range(1, 5)]
    if include_seg_mat:
        wanted.append(get_or_create_seg_rainbow_material())
    for i, mat in enumerate(wanted):
        if i >= len(me.materials):
            me.materials.append(mat)
        elif me.materials[i] != mat:
            me.materials[i] = mat
        if i < len(obj.material_slots) and obj.material_slots[i].link == 'OBJECT':
            obj.material_slots[i].link = 'DATA'


def set_viewport_shading(context, use_vertex_in_solid=False):
    if context is None or not getattr(context, "screen", None):
        return
    for area in context.screen.areas:
        if area.type == 'VIEW_3D':
            for space in area.spaces:
                if space.type == 'VIEW_3D':
                    try:
                        if space.shading.type == 'SOLID':
                            space.shading.color_type = 'VERTEX' if use_vertex_in_solid else 'MATERIAL'
                    except Exception:
                        pass


def write_seg_color_attr(obj, labels, count, highlight_segs=None):
    """Записывает палитру сегментов в Color Attribute (U1_SegColor) — видно и в Solid Vertex, и в Material Preview!"""
    me = obj.data
    n_polys = len(me.polygons)
    if n_polys == 0 or len(labels) != n_polys:
        return
    pal = palette_for_segments(labels, count)
    face_cols = pal[np.clip(labels, 0, len(pal) - 1)].copy()
    if highlight_segs:
        h_mask = np.isin(labels, list(highlight_segs))
        if np.any(h_mask):
            face_cols[h_mask, :3] = np.clip(face_cols[h_mask, :3] * 0.35 + 0.65, 0.0, 1.0)

    attr = me.color_attributes.get(SEG_COL_ATTR)
    if attr is None or attr.domain != 'CORNER':
        if attr is not None:
            me.color_attributes.remove(attr)
        attr = me.color_attributes.new(SEG_COL_ATTR, 'BYTE_COLOR', 'CORNER')

    totals = np.empty(n_polys, dtype=np.int32)
    me.polygons.foreach_get("loop_total", totals)
    corner_cols = np.repeat(face_cols, totals, axis=0)
    attr.data.foreach_set("color", corner_cols.ravel())
    me.color_attributes.active_color = attr
    me.update()


def has_mesh_segments(obj):
    if obj is None or obj.type != 'MESH' or not obj.data:
        return False
    return SEG_ID_ATTR in obj.data.attributes


def read_mesh_segments(obj):
    """Читает постоянный массив u1_seg_id: int32[N] прямо с меша."""
    if not has_mesh_segments(obj):
        return None, 0
    me = obj.data
    n = len(me.polygons)
    attr = me.attributes.get(SEG_ID_ATTR)
    if attr is None or len(attr.data) != n:
        return None, 0
    lab = np.empty(n, dtype=np.int32)
    attr.data.foreach_get("value", lab)
    uniq, dense = np.unique(lab, return_inverse=True)
    return dense.astype(np.int32), len(uniq)


def write_mesh_segments_and_seams(obj, labels):
    """Сохраняет u1_seg_id на меш И синхронизирует красные швы Blender (edge.use_seam) по всем границам сегментов!"""
    me = obj.data
    n = len(me.polygons)
    if n == 0 or len(labels) != n:
        return 0
    uniq, dense = np.unique(labels, return_inverse=True)
    dense = dense.astype(np.int32)

    attr = me.attributes.get(SEG_ID_ATTR)
    if attr is None or attr.domain != 'FACE' or attr.data_type != 'INT':
        if attr is not None:
            me.attributes.remove(attr)
        attr = me.attributes.new(SEG_ID_ATTR, 'INT', 'FACE')
    attr.data.foreach_set("value", dense)

    # Синхронизация красных UV Seams (edge.use_seam) векторизованно через NumPy
    nedge = len(me.edges)
    nloop = len(me.loops)
    if nedge > 0 and nloop > 0:
        le = np.empty(nloop, dtype=np.int32)
        me.loops.foreach_get("edge_index", le)
        lt = np.empty(n, dtype=np.int32)
        me.polygons.foreach_get("loop_total", lt)
        fol = np.repeat(np.arange(n, dtype=np.int32), lt)
        order = np.argsort(le, kind='stable')
        se, sf = le[order], fol[order]
        counts = np.bincount(se, minlength=nedge)
        starts = np.zeros(nedge, dtype=np.int64)
        np.cumsum(counts[:-1], out=starts[1:])
        shared = counts == 2
        seam_flags = np.zeros(nedge, dtype=bool)
        if np.any(shared):
            idx = starts[shared]
            seam_flags[shared] = (dense[sf[idx]] != dense[sf[idx + 1]])
        me.edges.foreach_set("use_seam", seam_flags)

    me["u1_region_count"]=len(uniq)
    me.update()
    _SEAM_CACHE["key"] = None
    return len(uniq)


def read_mesh_toolheads(obj):
    """Читает назначение голов T1..T4 (int32[N] 1..4) из material_index или сохранённого атрибута u1_tool_id."""
    me = obj.data
    n = len(me.polygons)
    if n == 0:
        return np.zeros(0, dtype=np.int32)
    attr = me.attributes.get("u1_tool_id")
    if attr is not None and len(attr.data) == n:
        t = np.empty(n, dtype=np.int32)
        attr.data.foreach_get("value", t)
        return np.clip(t, 1, 4)
    mi = np.empty(n, dtype=np.int32)
    me.polygons.foreach_get("material_index", mi)
    return np.clip(mi + 1, 1, 4)


def write_mesh_toolheads(obj, tool_per_face, u1p, context=None):
    """Сохраняет головы T1..T4 в постоянный атрибут u1_tool_id и обновляет материалы + статистику."""
    me = obj.data
    n = len(me.polygons)
    if n == 0 or len(tool_per_face) != n:
        return
    t = np.clip(np.asarray(tool_per_face, dtype=np.int32), 1, 4)
    from . import semantic_map
    semantic_map.guard(obj,read_mesh_toolheads(obj),t)
    semantic_map._STATS.clear()
    attr = me.attributes.get("u1_tool_id")
    if attr is None or attr.domain != 'FACE' or attr.data_type != 'INT':
        if attr is not None:
            me.attributes.remove(attr)
        attr = me.attributes.new("u1_tool_id", 'INT', 'FACE')
    attr.data.foreach_set("value", t)
    pins = me.attributes.get("u1_fixed_tool")
    if pins is not None and pins.domain=="FACE" and pins.data_type=="INT":
        values=np.empty(n,np.int32)
        pins.data.foreach_get("value",values)
        values[values>0]=t[values>0]
        pins.data.foreach_set("value",values)

    apply_mesh_view_mode(obj, u1p, context)
    update_slot_stats(obj, u1p, t)


def apply_mesh_view_mode(obj, u1p, context=None, highlight_segs=None):
    """Переключает отображение подтверждённой модели между Цветами U1 (T1–T4) и Сегментами (Радуга)."""
    if obj is None or obj.type != 'MESH' or not obj.data:
        return
    me = obj.data
    n = len(me.polygons)
    if n == 0:
        return

    ensure_u1_materials_on_object(obj, u1p, include_seg_mat=True)
    labels, count = read_mesh_segments(obj)
    t_arr = read_mesh_toolheads(obj)

    if u1p.edit_view_mode == "SEMANTIC":
        from . import semantic_map
        if semantic_map.view(obj,u1p,context):return

    if u1p.edit_view_mode == "SEGMENTS" and labels is not None:
        write_seg_color_attr(obj, labels, count, highlight_segs=highlight_segs)
        # Слот 4 (5-й материал) = U1_Seg_Rainbow_Mat -> видно в Material Preview!
        me.polygons.foreach_set("material_index", np.full(n, 4, dtype=np.int32))
        me.update()
        set_viewport_shading(context, use_vertex_in_solid=True)
    else:
        me.polygons.foreach_set("material_index", np.clip(t_arr - 1, 0, 3).astype(np.int32))
        if highlight_segs and labels is not None:
            # Мягкая подсветка через U1_SegColor в Solid если нужно
            pass
        me.update()
        set_viewport_shading(context, use_vertex_in_solid=False)


def update_slot_stats(obj, u1p, tool_per_face=None):
    if obj is None or obj.type != 'MESH' or not obj.data:
        return
    me = obj.data
    n = len(me.polygons)
    if n == 0:
        return
    if tool_per_face is None:
        tool_per_face = read_mesh_toolheads(obj)
    areas = compute_mesh_areas_mm2(obj, bpy.context.scene)
    tot = max(float(areas.sum()), 1e-12)
    for i in range(1, 5):
        m = (tool_per_face == i)
        u1p.set_slot(i, faces=int(m.sum()), pct=float(areas[m].sum() / tot * 100.0))


# =====================================================================
# 6. ДУБЛИКАТ СПРАВА ОТ «ОРИГ» (НА ШИРИНУ МОДЕЛИ + ЗАЗОР)
# =====================================================================

def mark_source_as_orig(obj):
    """Подписывает исходную модель «ОРИГ» и оставляет её видимой и нетронутой."""
    root = get_clean_root_name(obj)
    obj["u1cs_root_name"] = root
    obj["u1cs_is_orig"] = True
    if not obj.name.endswith("_ОРИГ") and "_ОРИГ" not in obj.name:
        obj.name = f"{root}_ОРИГ"
    return obj


def create_right_shifted_duplicate(src_obj, context, suffix="U1_Сегм", preserve_source=False):
    """
    Помечает исходник как «ОРИГ» (оставляет его видимым на месте),
    создаёт дубликат и сдвигает его вправо (+X) на ширину модели + 15% зазора,
    чтобы он стоял рядом и НЕ перекрывал исходник!
    """
    if not preserve_source:
        mark_source_as_orig(src_obj)
    root = get_clean_root_name(src_obj)

    # Вычисляем мировую ширину модели по оси X
    bbox_w = [src_obj.matrix_world @ Vector(c) for c in src_obj.bound_box]
    min_x = min(v.x for v in bbox_w)
    max_x = max(v.x for v in bbox_w)
    width_x = max(0.01, max_x - min_x)
    step_x = width_x * 1.15

    # Находим крайнее правое положение среди существующих дубликатов этой же модели, чтобы не наслаивать их
    rightmost_max_x = max_x
    for o in context.scene.objects:
        if o.type == 'MESH' and o != src_obj and not is_service_obj(o) and o.get("u1cs_root_name") == root:
            ob = [o.matrix_world @ Vector(c) for c in o.bound_box]
            rightmost_max_x = max(rightmost_max_x, max(v.x for v in ob))

    # Сдвиг вправо: минимум ширина + 15%, чтобы новый объект встал строго правее крайнего объекта
    shift_x = (rightmost_max_x - min_x) + width_x * 0.15
    if shift_x < step_x:
        shift_x = step_x

    dup = src_obj.copy()
    dup.data = src_obj.data.copy()
    dup.name = f"{root}_{suffix}"
    dup["u1cs_root_name"] = root
    dup["u1cs_is_orig"] = False
    if not preserve_source:
        dup["u1cs_orig_name"] = src_obj.name
    target_world = src_obj.matrix_world.copy()
    target_world.translation.x += shift_x

    for col in src_obj.users_collection:
        col.objects.link(dup)
    if not dup.users_collection:
        context.scene.collection.objects.link(dup)

    dup.matrix_world = target_world
    # Исходник оставляем видимым! Делаем активным новый рабочий дубликат
    src_obj.hide_set(False)
    bpy.ops.object.select_all(action='DESELECT')
    dup.hide_set(False)
    dup.select_set(True)
    context.view_layer.objects.active = dup
    return dup


# =====================================================================
# 7. ПРЕДВАРИТЕЛЬНЫЙ ПРОСМОТР СЕГМЕНТАЦИИ + ВЗРЫВ-СХЕМА + 3D-ШВЫ (GPU)
# =====================================================================

def compute_seam_line_points_world(obj, labels):
    """Строит список мировых координат пар вершин [(p1, p2), ...] для отрисовки 3D-линий границ сегментов."""
    me = obj.data
    npoly = len(me.polygons)
    nedge = len(me.edges)
    nloop = len(me.loops)
    if npoly == 0 or nedge == 0 or labels is None or len(labels) != npoly:
        return []

    le = np.empty(nloop, dtype=np.int32)
    me.loops.foreach_get("edge_index", le)
    lt = np.empty(npoly, dtype=np.int32)
    me.polygons.foreach_get("loop_total", lt)
    fol = np.repeat(np.arange(npoly, dtype=np.int32), lt)
    order = np.argsort(le, kind='stable')
    se, sf = le[order], fol[order]
    counts = np.bincount(se, minlength=nedge)
    starts = np.zeros(nedge, dtype=np.int64)
    np.cumsum(counts[:-1], out=starts[1:])
    shared = counts == 2
    if not np.any(shared):
        return []
    idx = starts[shared]
    diff = labels[sf[idx]] != labels[sf[idx + 1]]
    seam_eids = np.flatnonzero(shared)[diff]
    if seam_eids.size == 0:
        return []

    return _seam_points(me, obj, seam_eids)


def _seam_points(me, obj, seam_eids):
    nedge = len(me.edges)
    ev = np.empty(nedge * 2, dtype=np.int32)
    attr = me.attributes.get(".edge_verts")
    if attr is not None and attr.data_type == "INT32_2D" and attr.domain == "EDGE":
        attr.data.foreach_get("value", ev)
    else:
        me.edges.foreach_get("vertices", ev)
    ev = ev.reshape((nedge, 2))[seam_eids]
    vco = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", vco)
    vco = vco.reshape((-1, 3))

    mw = np.array(obj.matrix_world, dtype=np.float32)
    p0 = vco[ev[:, 0]] @ mw[:3, :3].T + mw[:3, 3]
    p1 = vco[ev[:, 1]] @ mw[:3, :3].T + mw[:3, 3]
    pts = np.empty((len(seam_eids) * 2, 3), dtype=np.float32)
    pts[0::2] = p0
    pts[1::2] = p1
    return pts.tolist()


def _cache_committed_seams(obj, flags):
    ids = np.flatnonzero(flags)
    _SEAM_CACHE["pts"] = _seam_points(obj.data, obj, ids) if ids.size else []
    _SEAM_CACHE["key"] = (obj.name, len(obj.data.polygons), tuple(obj.location),
                          tuple(obj.rotation_euler), tuple(obj.scale), obj.get("u1cs_seam_stamp", 0))


def _draw_3d_seams_cb():
    if bpy is None or gpu is None:
        return
    ctx = bpy.context
    scene = getattr(ctx, "scene", None)
    u1p = getattr(scene, "u1cs_props", None) if scene else None
    if u1p is None:
        return

    pts = None
    color = (0.05, 0.92, 1.0, 0.92)

    if is_preview_active():
        layer = _PREVIEW["view"]
        if not layer.matches_context(ctx):
            return
        try:
            layer.draw(ctx, _PREVIEW)
        except Exception as exc:
            layer.error = str(exc) or "Сбой показа"
            from .smart_ui import push_note
            push_note("Ошибка просмотра · " + layer.error[:100], is_error=True)
        if not _PREVIEW.get("isolate_head") and u1p.seg_show_seams and u1p.seg_preview_mode != "ORIGINAL" and layer.amount <= .001:
            if _PREVIEW["seam_pts_world"] is None:
                _PREVIEW["seam_pts_world"] = compute_seam_line_points_world(layer.source_object(), _PREVIEW["labels"])
            pts = _PREVIEW.get("seam_pts_world")
    elif u1p.active_tab == "EDIT" and u1p.edit_show_seams and ctx.mode == 'OBJECT':
        obj = ctx.active_object
        if obj and obj.type == 'MESH' and has_mesh_segments(obj):
            ckey = (obj.name, len(obj.data.polygons), tuple(obj.location), tuple(obj.rotation_euler), tuple(obj.scale), obj.get("u1cs_seam_stamp", 0))
            if _SEAM_CACHE["key"] != ckey:
                lab, _ = read_mesh_segments(obj)
                _SEAM_CACHE["pts"] = compute_seam_line_points_world(obj, lab)
                _SEAM_CACHE["key"] = ckey
            pts = _SEAM_CACHE["pts"]
            color = (1.0, 0.42, 0.08, 0.92)

    if not pts:
        return
    saved = gpu.state.line_width_get(), gpu.state.depth_test_get(), gpu.state.blend_get()
    try:
        # Do not recreate the same GPU buffers on every mouse move.
        win = ctx.window.as_pointer() if ctx.window else 0
        if _SEAM_CACHE.get('source') is not pts or _SEAM_CACHE.get('window') != win:
            sh = gpu.shader.from_builtin('UNIFORM_COLOR')
            batch = batch_for_shader(sh, 'LINES', {"pos": pts})
            _SEAM_CACHE.update(window=win, source=pts, shader=sh, lines=batch)
        sh, batch = _SEAM_CACHE["shader"], _SEAM_CACHE["lines"]
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('LESS_EQUAL')
        gpu.state.line_width_set(1.8)
        with gpu.matrix.push_pop_projection():
            mat = gpu.matrix.get_projection_matrix().copy()
            mat[2] = mat[2] - mat[3]*.0000016
            gpu.matrix.load_projection_matrix(mat)
            sh.bind()
            sh.uniform_float("color", color)
            batch.draw(sh)
    except Exception:
        pass
    finally:
        gpu.state.line_width_set(saved[0])
        gpu.state.depth_test_set(saved[1])
        gpu.state.blend_set(saved[2])


def register_seam_draw():
    global _SEAM_HANDLE
    if bpy is None:
        return
    if _SEAM_HANDLE is None:
        old = bpy.app.driver_namespace.pop(_SEAM_HANDLE_KEY, None)
        if old is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(old, 'WINDOW')
            except Exception:
                pass
        _SEAM_HANDLE = bpy.types.SpaceView3D.draw_handler_add(_draw_3d_seams_cb, (), 'WINDOW', 'POST_VIEW')
        bpy.app.driver_namespace[_SEAM_HANDLE_KEY] = _SEAM_HANDLE


def clear_seam_draw():
    global _SEAM_HANDLE
    _SEAM_CACHE.update(key=None, pts=None, source=None, shader=None, lines=None)
    if bpy is None:
        return
    if _SEAM_HANDLE is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_SEAM_HANDLE, 'WINDOW')
        except Exception:
            pass
        _SEAM_HANDLE = None
    bpy.app.driver_namespace.pop(_SEAM_HANDLE_KEY, None)


def forget_preview():
    """Only free process-local data. In particular, never unlink IDs from undo handlers."""
    _PREVIEW.clear()
    _PREVIEW.update(active=False, source_name="", preview_name="", view=None,
                    uv_result=None, saved=False, repair=False, keep_tools=None, uncolored_head=0, isolate_head=0, hierarchy=None, face_rgb=None, areas_mm2=None,
                    labels=None, n_segs=0, tool_per_face=None, updated_colors={},
                    explode_amt=0., seam_pts_world=None)


def cancel_preview(context=None):
    """Stop drawing. No material edits or changes to the active object."""
    view = _PREVIEW.get("view")
    if view is None:
        return
    try:
        view.restore(context)
    finally:
        forget_preview()
    if context is not None:
        p = getattr(context.scene, 'u1cs_props', None)
        if p and p.seg_explode_amount != 0.:
            p.seg_explode_amount = 0.
        from .smart_ui import redraw_all_view3d
        redraw_all_view3d()


def start_preview_session(context, src_obj, hierarchy, face_rgb, areas_mm2, uv_result=None, *, saved=None, keep_tools=None, uncolored_head=0, isolate_head=0):
    from .preview_view import Layer
    cancel_preview(context)
    layer = Layer(context, src_obj)
    _PREVIEW.update(active=True, source_name=src_obj.name, view=layer,
                    hierarchy=hierarchy, face_rgb=face_rgb, areas_mm2=areas_mm2, uv_result=uv_result,
                    saved=saved is not None, keep_tools=keep_tools,uncolored_head=uncolored_head,isolate_head=isolate_head,
                    repair=bool(saved and (saved['new_labels'] or saved['fix_tools'])))
    try:
        record = saved if saved is not None else uv_result
        if record is None:
            update_preview_from_hierarchy(context)
        else:
            labels, n, tools = record["labels"], record["count"], record["tools"]
            layer.assign(labels, n, tools)
            _PREVIEW.update(labels=labels, n_segs=n, tool_per_face=tools, updated_colors={})
            if context.scene.u1cs_props.seg_show_seams and not isolate_head:
                _PREVIEW["seam_pts_world"] = compute_seam_line_points_world(src_obj, labels)
            context.scene.u1cs_props.seg_status = record["message"]
            apply_preview_display_mode(context)
    except Exception:
        cancel_preview(context)
        raise


def update_preview_from_hierarchy(context):
    if not is_preview_active() or _PREVIEW["hierarchy"] is None:
        return
    layer = _PREVIEW["view"]
    if not layer.matches_context(context):
        return
    p = context.scene.u1cs_props
    labels, n_segs = _PREVIEW["hierarchy"].labels_for_k(p.seg_count)
    slots = p.get_active_slots(include_support=False)
    if _PREVIEW["keep_tools"] is not None:
        tool_per_face, upd_colors = _PREVIEW["keep_tools"], {}
    elif _PREVIEW.get('uncolored_head'):
        tool_per_face=np.full(len(labels),int(_PREVIEW['uncolored_head']),np.int32)
        upd_colors={}
    else:
        tool_per_face, upd_colors = auto_color_segments_np(
            labels, _PREVIEW["face_rgb"], _PREVIEW["areas_mm2"],
            slots, palette_mode=p.palette_mode, delight_strength=p.delight_strength)
    layer.assign(labels, n_segs, tool_per_face)
    _PREVIEW.update(labels=labels, n_segs=n_segs, tool_per_face=tool_per_face,
                    updated_colors=upd_colors, seam_pts_world=None)
    if p.seg_show_seams:
        _PREVIEW["seam_pts_world"] = compute_seam_line_points_world(layer.source_object(), labels)
    apply_preview_display_mode(context)
    n_used = len(np.unique(tool_per_face))
    p.seg_status = f"Просмотр · {n_segs} сегм. · {n_used} цв. U1"
    if _PREVIEW["keep_tools"] is None and n_used == 1 and len(slots) > 1:
        p.seg_status += " · Один цвет. Проверьте палитру и текстуру."


def apply_preview_display_mode(context):
    if is_preview_active():
        _PREVIEW["view"].display(context, _PREVIEW)


def update_preview_explode(context, amount):
    apply_preview_display_mode(context)


# =====================================================================
# 8. АНАЛИЗ ЦВЕТА ИСХОДНОЙ ТЕКСТУРЫ
# =====================================================================

def texture_regions(obj, slots, shadow=False, snapshot=None, minimum=0.0, stitch=True, scene=None, progress=None):
    """9 equal-area UV samples per loop triangle; return tool, connected region and vote fraction.
    Only a directly linked Base Color image is supported. Illumination hypotheses
    are optional. No texture atlas, shader group or nested graph is silently guessed.
    """
    me = obj.data
    if not slots:
        raise ValueError("Нет активных катушек для модели")
    if len(me.polygons) == 0:
        raise ValueError("Нет граней")
    if any(mod.show_viewport for mod in obj.modifiers):
        raise ValueError("Сначала примените модификаторы на отдельной копии модели")
    me.calc_loop_triangles()
    n = len(me.loop_triangles)
    nf = len(me.polygons)
    loops = np.empty(n*3, np.int32)
    me.loop_triangles.foreach_get("loops", loops)
    loops = loops.reshape(n,3)
    poly = np.empty(n, np.int32)
    me.loop_triangles.foreach_get("polygon_index", poly)
    mids = np.empty(nf, np.int32)
    me.polygons.foreach_get("material_index", mids)
    w = _world_triangle_areas(obj)
    uv_bary = np.asarray([[(i+t)/3,(j+t)/3,1-(i+j+2*t)/3] for i in range(3)
                    for j in range(3-i) for t in ((1/3,2/3) if i+j<2 else (1/3,))], np.float32)
    slot_nums = np.array([s["idx"] for s in slots], np.int32)
    slot_rgb = np.asarray([s["color"] for s in slots], np.float32)
    # A bounded family of darker appearance hypotheses for each loaded spool.
    # This optional heuristic can misinterpret genuine dark areas.
    scales = [1., .78, .55, .34] if shadow else [1.]
    variants = [(linear_rgb_to_lab_np(srgb_to_linear_np(linear_to_srgb_np(slot_rgb)*v)),
                 (18*(1-v))**2) for v in scales]
    votes = np.zeros((nf,len(slots)),np.float64)
    uv_lab = np.zeros((nf,3),np.float64) if snapshot is not None else None
    completed=0
    for mi in np.unique(mids):
        mat = obj.material_slots[int(mi)].material if mi < len(obj.material_slots) else None
        if not mat or not mat.use_nodes or not mat.node_tree:
            raise ValueError("Для каждой грани нужен материал с текстурой Base Color")
        nt = mat.node_tree
        out = next((v for v in nt.nodes if v.type=='OUTPUT_MATERIAL' and v.is_active_output),None)
        def linked(node, port):
            s = node.inputs.get(port) if node else None
            return s.links[0].from_node if s and s.is_linked else None
        bs = linked(out, "Surface")
        tx = linked(bs, "Base Color")
        if not bs or bs.type!='BSDF_PRINCIPLED' or not tx or tx.type!='TEX_IMAGE' or not tx.image:
            raise ValueError(f"{mat.name} · нужен прямой Image Texture → Base Color. Сложный цвет запеките в текстуру")
        if bs.inputs["Base Color"].links[0].from_socket.name!='Color':
            raise ValueError("Подключите выход Color текстуры")
        im = tx.image
        if im.source not in {'FILE','GENERATED'} or tx.projection!='FLAT' or tx.extension not in {'REPEAT','EXTEND'}:
            raise ValueError("Поддерживается обычное изображение с UV и режимом Repeat / Extend")
        if tx.interpolation not in {'Linear','Closest'}:
            raise ValueError("Поддерживаются только Linear и Closest")
        if im.colorspace_settings.name not in {'sRGB','Linear','Linear Rec.709','Non-Color'}:
            raise ValueError("Для этого режима используйте sRGB или линейный RGB Rec.709")
        uv_src = linked(tx,"Vector")
        layer = next((uv for uv in me.uv_layers if uv.active_render),me.uv_layers.active)
        if uv_src is not None:
            if uv_src.type=='UVMAP':
                if uv_src.uv_map:
                    layer = me.uv_layers.get(uv_src.uv_map)
            elif uv_src.type!='TEX_COORD' or tx.inputs["Vector"].links[0].from_socket.name!='UV':
                raise ValueError("Для преобразованных координат сначала запеките Base Color")
        if layer is None:
            raise ValueError("Нет UV-развёртки")
        uv = np.empty(len(me.loops)*2,np.float32)
        layer.data.foreach_get("uv",uv)
        uv = uv.reshape(-1,2)
        if not np.isfinite(uv).all():
            raise ValueError("Некорректные координаты UV")
        width,height = im.size[:]
        if min(width,height)<1:
            raise ValueError("Нет пикселей текстуры")
        buf = np.empty(width*height*4,np.float32)
        im.pixels.foreach_get(buf)
        px = buf.reshape(height,width,4)[:,:,:3]
        if not im.is_float and im.colorspace_settings.name=='sRGB':
            # Convert in-place on our private copy, in strips to cap memory.
            for i in range(0,height,128):
                px[i:i+128] = srgb_to_linear_np(px[i:i+128])
        indices = np.flatnonzero(mids[poly]==mi)
        for beg in range(0,len(indices),8192):
            sub = indices[beg:beg+8192]
            completed+=len(sub)
            if progress is not None: progress(.08+.70*completed/n)
            coords = (uv_bary@uv[loops[sub]]).reshape(-1,2)
            if tx.interpolation=='Closest':
                q = np.floor(coords*np.array([width,height])).astype(np.int64)
                q = (q%[width,height] if tx.extension=='REPEAT' else np.clip(q,0,[width-1,height-1]))
                colors = px[q[:,1],q[:,0]]
            else:
                colors = _sample_image_bilinear(px,coords,tx.extension)
            lab = linear_rgb_to_lab_np(colors)
            if uv_lab is not None:
                np.add.at(uv_lab,poly[sub],lab.reshape(len(sub),-1,3).sum(1)*w[sub,None])
            best = np.full((len(lab),len(slots)),np.inf,np.float32)
            for pal,penalty in variants:
                delta = lab[:,None,:]-pal[None,:,:]
                delta[:,:,1:] *= 1.25
                best = np.minimum(best, np.einsum("ijk,ijk->ij",delta,delta)+penalty)
            labels = np.argmin(best,axis=1).reshape(len(sub),-1)
            for ti in range(len(slots)):
                np.add.at(votes[:,ti],poly[sub],(labels==ti).sum(1)*w[sub])
        del buf, px
    total = votes.sum(1)
    if np.any(total<=0.) or not np.isfinite(votes).all():
        raise ValueError("Нулевая площадь или некорректные данные. Проверьте сетку")
    tools = slot_nums[np.argmax(votes,1)]
    confidence = (votes.max(1)/total).astype(np.float32)
    if progress is not None: progress(.8)
    scale_mm=1000.0*(scene or bpy.context.scene).unit_settings.scale_length
    area=total*(scale_mm*scale_mm/len(uv_bary))
    labels=_texture_components(obj,tools,area,minimum,stitch,snapshot)
    if progress is not None: progress(.94)
    if uv_lab is not None:
        snapshot["lab"]=(uv_lab/total[:,None]).astype(np.float32)
    return tools,labels,confidence


def _world_triangle_areas(obj):
    me = obj.data
    me.calc_loop_triangles()
    vi = np.empty(len(me.loop_triangles)*3,np.int32)
    co = np.empty(len(me.vertices)*3,np.float32)
    me.loop_triangles.foreach_get("vertices",vi)
    me.vertices.foreach_get("co",co)
    xyz = co.reshape(-1,3) @ np.asarray(obj.matrix_world.to_3x3(),np.float64).T
    indices = vi.reshape(-1,3)
    a = xyz[indices[:,0]]
    return .5*np.linalg.norm(np.cross(xyz[indices[:,1]]-a,xyz[indices[:,2]]-a),axis=1)


# Adjacency used for colour components. Imported GLBs often split UV seams.
# Match only coincident, opposite, one-to-one open half-edges. No vertex moves.
def _read_corners(me, prop, out):
    attr = me.attributes.get(".corner_vert" if prop == "vertex_index" else ".corner_edge")
    if attr is not None and attr.domain == 'CORNER' and attr.data_type == 'INT' and len(attr.data) == len(out):
        attr.data.foreach_get("value", out)
    else:
        me.loops.foreach_get(prop, out)


def _uv_links(me, stitch=True, subset=None):
    """Optional face mask confines lasso connectivity to the old regions it touches."""
    ne, nf, nl = len(me.edges),len(me.polygons),len(me.loops)
    le = np.empty(nl, np.int32)
    count = np.empty(nf, np.int32)
    _read_corners(me, "edge_index", le)
    if nl == 3*nf:
        count.fill(3)
    else:
        me.polygons.foreach_get("loop_total", count)
    owner = np.repeat(np.arange(nf,dtype=np.int32),count)
    used = np.bincount(le,minlength=ne)
    if subset is not None:
        # Keep true boundary loops distinct from the artificial cut of a submesh.
        corners = np.flatnonzero(subset[owner])
        edges = le[corners]
        order = corners[np.argsort(edges,kind="stable")]
        local = np.bincount(edges,minlength=ne)
        last = np.cumsum(local)
        end = last[(local==2)&(used==2)]
        boundary = (local==1)&(used==1)
    else:
        order = np.argsort(le,kind="stable")
        last = np.cumsum(used)
        end = last[used==2]
        boundary = used==1
    first,second = order[end-2],order[end-1]
    direct=len(first)
    if stitch and np.count_nonzero(boundary)>=2:
        # Iterate only over single-sided edges, ordered by direction in the loops.
        half = order[last[boundary]-1]
        lv = np.empty(nl,np.int32)
        _read_corners(me, "vertex_index", lv)
        base = np.r_[0,np.cumsum(count)]
        q = half+1
        face = owner[half]
        q = np.where(q==base[face+1],base[face],q)
        xyz=np.empty(len(me.vertices)*3,np.float32)
        me.vertices.foreach_get("co",xyz)
        xyz=xyz.reshape(-1,3)
        ends=xyz[np.r_[lv[half],lv[q]]].copy()
        ends[ends==0]=0.0
        _,codes=np.unique(ends.view('V12').ravel(),return_inverse=True)
        a,b=codes.reshape(2,-1)
        key=(np.minimum(a,b).astype(np.int64)<<32)|np.maximum(a,b)
        perm=np.argsort(key,kind="stable")
        key=key[perm]
        start=np.flatnonzero(np.r_[True,key[1:]!=key[:-1],True])
        pos=start[:-1][np.diff(start)==2]
        x,y=perm[pos],perm[pos+1]
        ok=(a[x]==b[y])&(a[y]==b[x])&(a[x]!=b[x])&(face[x]!=face[y])
        first=np.r_[first,half[x[ok]]]
        second=np.r_[second,half[y[ok]]]
    return owner[first],owner[second],le[first],le[second],len(first)-direct


def _texture_components(obj,tool,area,minimum=0.0,stitch=True,snapshot=None):
    """Filter only entire small connected patches sharing a boundary with a larger one."""
    me=obj.data
    a,b,e,_,paired=_uv_links(me,stitch)
    n=len(tool)
    def components():
        ids=_face_components(tool,a,b,n)
        return np.unique(ids,return_inverse=True)[1].reshape(-1).astype(np.int32)
    groups=components()
    original=tool.copy()
    if minimum>0.0:
        totals=np.bincount(groups,weights=area)
        tiny=totals[groups]<minimum
        boundary=tiny[a]!=tiny[b]
        if np.any(boundary):
            dst=np.where(tiny[a[boundary]],a[boundary],b[boundary])
            src=np.where(tiny[a[boundary]],b[boundary],a[boundary])
            # Vote by shared length, not by the tessellation density of the neighbour.
            ev=np.empty(len(me.edges)*2,np.int32)
            me.edges.foreach_get('vertices',ev)
            ends=ev.reshape(-1,2)[e[boundary]]
            co=np.empty(len(me.vertices)*3,np.float32)
            me.vertices.foreach_get('co',co)
            coords=co.reshape(-1,3)
            delta=coords[ends[:,0]]-coords[ends[:,1]]
            length=np.linalg.norm(delta@np.asarray(obj.matrix_world.to_3x3(),np.float64).T,axis=1)
            key=groups[dst].astype(np.int64)*5 + tool[src]
            votes=np.bincount(key,weights=length,minlength=len(totals)*5).reshape(-1,5)
            new=votes.argmax(1).astype(np.int32)[groups]
            patch=(new>0)&tiny
            tool[patch]=new[patch]
            if np.any(patch):
                groups=components()
    if snapshot is not None:
        snapshot.update(paired=int(paired),changed=int(np.count_nonzero(original!=tool)),stitch=bool(stitch))
    return groups


def has_base_texture(obj, *, linked=False):
    if obj is None or obj.type!='MESH':
        return False
    if linked and obj.get('u1cs_orig_name'):
        obj=bpy.data.objects.get(obj['u1cs_orig_name']) or obj
    if obj.type!='MESH' or not len(obj.data.uv_layers):
        return False
    return any(s.material and s.material.node_tree and any(
        n.type=='TEX_IMAGE' and n.image for n in s.material.node_tree.nodes)
        for s in obj.material_slots)


def direct_uv_available(obj):
    if not has_base_texture(obj) or any(mod.show_viewport for mod in obj.modifiers):
        return False
    for slot in obj.material_slots:
        mat=slot.material
        if not mat or not mat.use_nodes or not mat.node_tree:return False
        out=next((v for v in mat.node_tree.nodes if v.type=='OUTPUT_MATERIAL' and v.is_active_output),None)
        def linked(node, port):
            a=node.inputs.get(port) if node else None
            return a.links[0].from_node if a and a.is_linked else None
        bs=linked(out,"Surface");tx=linked(bs,"Base Color")
        if not bs or bs.type!='BSDF_PRINCIPLED' or not tx or tx.type!='TEX_IMAGE' or not tx.image:return False
        if tx.image.source not in {'FILE','GENERATED'} or tx.projection!='FLAT' or tx.extension not in {'REPEAT','EXTEND'}:return False
        if tx.interpolation not in {'Linear','Closest'}:return False
        if tx.image.colorspace_settings.name not in {'sRGB','Linear','Linear Rec.709','Non-Color'}:return False
    return bool(len(obj.material_slots))

def use_uv_path(obj,p):
    return bool((p.uv_primary or p.seg_method=="UV") and p.seg_color_source in {'AUTO','TEXTURE'}
                and p.seg_method in {'AUTO','UV'} and direct_uv_available(obj))


def uv_panel_state(context):
    p=context.scene.u1cs_props
    from . import saved_model
    active=saved_model.selected(context)
    preview=is_preview_active()
    src=bpy.data.objects.get(_PREVIEW["source_name"]) if preview else active
    available=not saved_model.kind(src) and has_base_texture(src)
    enabled=bool(_PREVIEW.get("uv_result")) if preview else (available and use_uv_path(src,p))
    repairable=not preview and has_mesh_segments(active) and bool(active.get("u1cs_orig_name")) and has_base_texture(active, linked=True)
    return available,enabled,repairable
