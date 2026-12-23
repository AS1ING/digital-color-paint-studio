# -*- coding: utf-8 -*-
# Modified for the UV Color audit build, 2026-12-16. See NOTICE.txt.
"""Экспортёр .3MF для Snapmaker U1 Color Studio v2.0 (Snapmaker Orca / OrcaSlicer / Bambu Studio)."""

import datetime
import json
import os
import re
import zipfile
from .atomic_io import output_file
from xml.sax.saxutils import escape as xml_escape

import numpy as np

from . import mesh_engine as me_eng, presets

try:
    import bpy
except ImportError:
    bpy = None


def _sanitize_filename(name):
    s = re.sub(r'[<>:"/\\|?*]+', "_", (name or "model").strip())
    s = re.sub(r"\s+", "_", s).strip("._")
    return s or "model"


def resolve_export_dir(u1p):
    raw_dir = ""
    if bpy is not None:
        raw_dir = bpy.path.abspath(u1p.export_dir)
    if not raw_dir or not os.path.isdir(raw_dir):
        if bpy is not None and bpy.data.filepath:
            raw_dir = os.path.dirname(bpy.data.filepath)
        else:
            raw_dir = os.path.expanduser("~")
    return raw_dir


def resolve_export_path(folder, basename, ext="3mf", auto_version=True):
    ext = ext.lstrip(".")
    out_path = os.path.join(folder, f"{basename}.{ext}")
    if not auto_version:
        return out_path
    ver = 2
    while os.path.exists(out_path):
        out_path = os.path.join(folder, f"{basename}_v{ver}.{ext}")
        ver += 1
    return out_path


def collect_target_meshes(context):
    """Собирает выделенные (или активный) меши для экспорта, исключая _U1_PREVIEW."""
    sel = [o for o in context.selected_objects if o.type == 'MESH' and not me_eng.is_service_obj(o)]
    if not sel:
        act = context.active_object
        if act and act.type == 'MESH' and not me_eng.is_service_obj(act):
            sel = [act]
    # Selecting any one real material body selects the entire persistent
    # assembly for export, even if a body is temporarily hidden for inspection.
    groups={str(o.get("u1cs_solid_group")) for o in sel if o.get("u1cs_solid_group")}
    if groups:
        for o in context.scene.objects:
            if o.type=='MESH' and str(o.get("u1cs_solid_group")) in groups and not me_eng.is_service_obj(o) and o not in sel:
                sel.append(o)
    return sel


def _resolve_object_face_tools(obj):
    """Всегда берёт реальные головы T1..T4 (даже если во вьюпорте включён радужный вид «Сегменты»!)."""
    me = obj.data
    n_polys = len(me.polygons)
    if n_polys == 0:
        return np.zeros(0, dtype=np.int32)
    attr = me.attributes.get("u1_tool_id")
    if attr is not None and len(attr.data) == n_polys:
        t = np.empty(n_polys, dtype=np.int32)
        attr.data.foreach_get("value", t)
        return np.clip(t, 1, 4)

    n_mats = len(me.materials)
    if n_mats == 0:
        return np.ones(n_polys, dtype=np.int32)
    slot_tools = []
    for s_i, m in enumerate(me.materials):
        if m and "u1cs_toolhead" in m:
            slot_tools.append(max(1, min(4, int(m["u1cs_toolhead"]))))
        else:
            slot_tools.append((s_i % 4) + 1)
    st_arr = np.array(slot_tools, dtype=np.int32)
    mi = np.empty(n_polys, dtype=np.int32)
    me.polygons.foreach_get("material_index", mi)
    return st_arr[np.clip(mi, 0, len(st_arr) - 1)]


# In a unified badge these two FACE attributes remember each independently
# closed material volume. They survive save/reopen and exact paint refinement.
BODY_ID = "u1_solid_body_id"
BODY_HEAD = "u1_solid_body_head"

def body_arrays(me):
    a=me.attributes.get(BODY_ID); b=me.attributes.get(BODY_HEAD)
    if a is None and b is None and not me.get("u1_solid_joined", False):
        return None
    if any(v is None or v.domain!="FACE" or v.data_type!="INT" or len(v.data)!=len(me.polygons) for v in (a,b)):
        raise ValueError("Потеряны атрибуты внутренних объёмов. Восстановите рабочую копию")
    ids=np.empty(len(me.polygons),np.int32); heads=np.empty_like(ids)
    a.data.foreach_get("value",ids); b.data.foreach_get("value",heads)
    if np.any(ids<1) or np.any((heads<1)|(heads>4)):
        raise ValueError("Некорректные назначения внутренних объёмов")
    return ids,heads

def body_groups(ids,heads):
    # Sort once rather than scan the full mesh once per individual part.
    order=np.argsort(ids,kind="stable")
    values=ids[order]
    boundaries=np.r_[0,np.flatnonzero(values[1:]!=values[:-1])+1,len(order)]
    for a,b in zip(boundaries[:-1],boundaries[1:]):
        if a==b:continue
        ix=order[a:b]; h=int(heads[ix[0]])
        if np.any(heads[ix]!=h):
            raise ValueError("У одного внутреннего тела несколько основных голов")
        yield int(values[a]),h,ix


def extract_evaluated_triangles_mm(objs, context, lay_back_flat=False):
    depsgraph = context.evaluated_depsgraph_get()
    scale_mm = 1000.0 * context.scene.unit_settings.scale_length
    entries = []

    for obj in objs:
        # Читаем toolhead по полигонам с исходного объекта (если нет модификаторов, меняющих число граней)
        orig_poly_tools = _resolve_object_face_tools(obj)

        eval_obj = obj.evaluated_get(depsgraph)
        me = eval_obj.to_mesh()
        try:
            n_verts = len(me.vertices)
            n_polys = len(me.polygons)
            if n_verts == 0 or n_polys == 0:
                continue

            me.calc_loop_triangles()
            n_tris = len(me.loop_triangles)
            if n_tris == 0:
                continue

            v_flat = np.empty(n_verts * 3, dtype=np.float64)
            me.vertices.foreach_get("co", v_flat)
            verts = v_flat.reshape((n_verts, 3))

            mat_w = np.array(eval_obj.matrix_world, dtype=np.float64)
            verts = verts @ mat_w[:3, :3].T + mat_w[:3, 3]
            verts *= scale_mm

            if lay_back_flat:
                x = verts[:, 0].copy()
                y = verts[:, 1].copy()
                z = verts[:, 2].copy()
                verts[:, 0] = x
                verts[:, 1] = z
                verts[:, 2] = -y

            t_flat = np.empty(n_tris * 3, dtype=np.int32)
            me.loop_triangles.foreach_get("vertices", t_flat)
            tris = t_flat.reshape((n_tris, 3))

            if np.linalg.det(mat_w[:3, :3]) < 0.0:
                tris = tris[:, [0, 2, 1]].copy()

            poly_idx = np.empty(n_tris, dtype=np.int32)
            me.loop_triangles.foreach_get("polygon_index", poly_idx)

            at = me.attributes.get("u1_tool_id")
            if at is not None and at.domain=="FACE" and at.data_type=="INT" and len(at.data)==n_polys:
                actual = np.empty(n_polys,dtype=np.int32)
                at.data.foreach_get("value",actual)
                if np.any((actual<1)|(actual>4)):
                    raise ValueError(f"{obj.name} · есть грани без корректного номера катушки")
                tri_tools = actual[poly_idx]
            elif obj.data.attributes.get("u1_tool_id") is not None or len(orig_poly_tools)!=n_polys:
                raise ValueError(f"{obj.name} · потеряны назначения катушек. Примените модификаторы до разметки")
            else:
                tri_tools = orig_poly_tools[poly_idx]

            body_data=body_arrays(me)
            if body_data is None and obj.data.get("u1_solid_joined",False):
                raise ValueError(f"{obj.name} · модификатор удалил внутренние объёмы")
            if body_data is not None:
                ids,heads=body_data
                for bid,head,ix in body_groups(ids[poly_idx],heads[poly_idx]):
                    v,t=_compact_submesh(verts,tris[ix])
                    if not _closed_edge_pairs(t):
                        raise ValueError(f"{obj.name} · тело {bid} не замкнуто. Не объединяйте вершины на стыках пластиков")
                    entries.append(dict(name=f"{obj.name}_T{head}_{bid}",solid_head=head,
                        verts=v,tris=t,tri_tools=tri_tools[ix].astype(np.int32),cut_precision=True))
                continue

            # For split GLB seams, re-index only a closed, consistently oriented result.
            # Geometry and triangle ordering are unchanged. The Blender mesh stays intact.
            if obj.data.get("u1_join_uv",False):
                raw=np.ascontiguousarray(verts,dtype=np.float64)
                raw[raw==0]=0.
                _,idx,inv=np.unique(raw.view('V24').ravel(),return_index=True,return_inverse=True)
                if len(idx)<len(verts):
                    candidate=inv.reshape(-1)[tris].astype(np.int32)
                    ok=np.all(candidate!=np.roll(candidate,1,axis=1))
                    if ok and _closed_edge_pairs(candidate):
                        verts=verts[idx]
                        tris=candidate
            entries.append({
                "name": obj.name,
                "solid_head": int(obj.get("u1cs_solid_head",0)) if obj.get("u1cs_solid_group") else 0,
                "verts": verts,
                "cut_precision": bool(obj.data.get("u1_cut_copy",False) or obj.data.get("u1_import_precision",False)),
                "tris": tris,
                "tri_tools": tri_tools.astype(np.int32),
            })
        finally:
            eval_obj.to_mesh_clear()

    return entries


def align_entries_to_bed(entries, bed_x_mm=270.0, bed_y_mm=270.0, drop_to_bed=True, center_bed=True):
    if not entries:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    mins = np.min([e["verts"].min(axis=0) for e in entries], axis=0)
    maxs = np.max([e["verts"].max(axis=0) for e in entries], axis=0)
    dims = maxs - mins

    shift = np.zeros(3, dtype=np.float64)
    if drop_to_bed:
        shift[2] = -mins[2]
    if center_bed:
        cx = (mins[0] + maxs[0]) * 0.5
        cy = (mins[1] + maxs[1]) * 0.5
        shift[0] = (float(bed_x_mm) * 0.5) - cx
        shift[1] = (float(bed_y_mm) * 0.5) - cy

    if np.any(shift != 0.0):
        for e in entries:
            e["verts"] = e["verts"] + shift
        mins = mins + shift
        maxs = maxs + shift

    return tuple(dims.tolist()), tuple(mins.tolist()), tuple(maxs.tolist())


def _closed_edge_pairs(tris):
    # Necessary topology check, not a proof of valid non-overlapping solids.
    if len(tris)<4:
        return False
    edges = np.vstack((tris[:,[0,1]],tris[:,[1,2]],tris[:,[2,0]])).astype(np.int64)
    key = edges.min(axis=1)*(int(edges.max())+1)+edges.max(axis=1)
    order = np.argsort(key,kind="stable")
    sk = key[order]
    if len(sk)%2 or np.any(sk[::2]!=sk[1::2]) or np.any(sk[2::2]==sk[:-2:2]):
        return False
    return bool(np.all(edges[order[::2]]==edges[order[1::2],::-1]))


def _compact_submesh(verts, tris_subset):
    uniq_v, inv = np.unique(tris_subset.ravel(), return_inverse=True)
    return verts[uniq_v], inv.reshape((-1, 3)).astype(np.int32)


def _format_vertices_xml(verts, cancel_check=None, precise=False):
    lines = []
    append = lines.append
    v_list = verts.tolist()
    chk = max(40000, len(v_list) // 6)
    for idx, (x, y, z) in enumerate(v_list):
        if idx and (idx % chk == 0):
            me_eng.check_cancel(cancel_check)
        if precise:
            append(f'          <vertex x="{x:.8f}" y="{y:.8f}" z="{z:.8f}" />')
        else:
            append(f'          <vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}" />')
    return "\n".join(lines)


def _format_triangles_paint_xml(tris, tri_tools, include_paint_color=True, cancel_check=None):
    codes = presets.ORCA_PAINT_CODES
    lines = []
    append = lines.append
    t_list = tris.tolist()
    tool_list = tri_tools.tolist()
    chk = max(40000, len(t_list) // 6)
    if include_paint_color:
        for idx, ((a, b, c), t) in enumerate(zip(t_list, tool_list)):
            if idx and (idx % chk == 0):
                me_eng.check_cancel(cancel_check)
            pc = codes.get(t, "4")
            append(f'          <triangle v1="{a}" v2="{b}" v3="{c}" pid="1" p1="{t - 1}" paint_color="{pc}" />')
    else:
        for idx, ((a, b, c), t) in enumerate(zip(t_list, tool_list)):
            if idx and (idx % chk == 0):
                me_eng.check_cancel(cancel_check)
            append(f'          <triangle v1="{a}" v2="{b}" v3="{c}" pid="1" p1="{t - 1}" />')
    return "\n".join(lines)


def _format_triangles_uniform_xml(tris, tool_1based, cancel_check=None):
    p1 = max(0, min(3, int(tool_1based) - 1))
    lines = []
    append = lines.append
    t_list = tris.tolist()
    chk = max(40000, len(t_list) // 6)
    for idx, (a, b, c) in enumerate(t_list):
        if idx and (idx % chk == 0):
            me_eng.check_cancel(cancel_check)
        append(f'          <triangle v1="{a}" v2="{b}" v3="{c}" pid="1" p1="{p1}" />')
    return "\n".join(lines)


def _native_mesh_writer(verts, tris, tools, paint, precise, cancel_check):
    """Stream native Orca vertices/triangles; no duplicate generic materials."""
    def write(f):
        if not np.isfinite(verts).all() or tris.min()<0 or tris.max()>=len(verts):
            raise ValueError("Некорректная геометрия: координаты или индексы")
        f.write(b"  <vertices>\n")
        fmt = '    <vertex x="{:.8f}" y="{:.8f}" z="{:.8f}"/>\n' if precise else '    <vertex x="{:.4f}" y="{:.4f}" z="{:.4f}"/>\n'
        for i in range(0,len(verts),20000):
            me_eng.check_cancel(cancel_check)
            f.write("".join(fmt.format(*v) for v in verts[i:i+20000].tolist()).encode())
        f.write(b"  </vertices>\n  <triangles>\n")
        codes=presets.ORCA_PAINT_CODES
        for i in range(0,len(tris),20000):
            me_eng.check_cancel(cancel_check)
            ts=tris[i:i+20000].tolist()
            if paint:
                block="".join(f'    <triangle v1="{a}" v2="{b}" v3="{c}" paint_color="{codes[t]}"/>\n' for (a,b,c),t in zip(ts,tools[i:i+20000].tolist()))
            else:
                block="".join(f'    <triangle v1="{a}" v2="{b}" v3="{c}"/>\n' for a,b,c in ts)
            f.write(block.encode())
        f.write(b"  </triangles>\n")
    return write


def build_export_basename(objs, u1p):
    raw = me_eng.get_clean_root_name(objs[0]) if objs else "model"
    base = _sanitize_filename(raw)
    active = u1p.get_active_slots(include_support=True)
    used_n = len(active) if active else 4
    plastics = []
    for s in active:
        ft = presets.FILAMENT_DB.get(s["type"], presets.FILAMENT_DB["PLA"])["orca_type"]
        if ft not in plastics:
            plastics.append(ft)
    p_tag = "-".join(plastics) if plastics else "PLA"
    noz_tag = f"N{u1p.nozzle_diameter.replace('.', '')}"
    mode_tag = "PARTS" if u1p.export_mode == "MULTI_PART" else ("STD" if u1p.export_mode == "UNIVERSAL_3MF" else "PAINT")
    return f"{base}_U1_{used_n}C_{p_tag}_{noz_tag}_{mode_tag}"


def write_snapmaker_u1_3mf(
    entries,
    slots_info,
    out_path,
    printer_cfg=None,
    title="SnapmakerU1Model",
    export_mode="SNAPMAKER_PAINT",
    embed_project_settings=False,
    drop_to_bed=True,
    center_bed=True,
    save_spool_txt=True,
    progress_cb=None,
    cancel_check=None,
):
    if not entries:
        raise ValueError("Нет геометрии для экспорта в 3MF")

    # Physical bodies always use Orca assembly parts with hard extruder
    # metadata. Preserve surface-paint overrides on mixed-color bodies.
    physical=any(e.get("solid_head") for e in entries)
    if physical:export_mode="SNAPMAKER_PAINT"
    allowed = {s["idx"] for s in slots_info if s.get("enabled") and s.get("role")!="SUPPORT"}
    for e in entries:
        tt = e["tri_tools"]
        if e.get("solid_head"):
            if e["solid_head"] not in allowed or not _closed_edge_pairs(e["tris"]):
                raise ValueError(f"{e['name']} · объёмная часть не замкнута или её основная голова отключена")
        if len(tt)!=len(e["tris"]) or not set(np.unique(tt).tolist()).issubset(allowed):
            raise ValueError("Есть грани с отключёнными, резервными или неизвестными катушками. Переназначьте их")
    pcfg = printer_cfg or {}
    bed_x = float(pcfg.get("bed_x_mm", presets.U1_BED_X_MM))
    bed_y = float(pcfg.get("bed_y_mm", presets.U1_BED_Y_MM))
    bed_z = float(pcfg.get("bed_z_mm", presets.U1_BED_Z_MM))
    nozzle_mm = float(pcfg.get("nozzle_mm", 0.4))
    target = pcfg.get("export_slicer", "SNAPMAKER")
    from .filament_profiles import validate_sizes
    required_heads = set().union(*(set(np.unique(e["tri_tools"]).tolist()) for e in entries))
    required_heads.update(e["solid_head"] for e in entries if e.get("solid_head"))
    required_heads.update(s["idx"] for s in slots_info if s.get("enabled") and s.get("role")=="SUPPORT")
    validate_sizes(slots_info, required_heads, nozzle_mm)
    layer_h = float(pcfg.get("layer_height_mm", 0.2))
    line_w = float(pcfg.get("line_width_mm", 0.42))
    printer_name = str(pcfg.get("printer_name", "Snapmaker U1"))

    me_eng.report_progress(progress_cb, 0.20, "Выравнивание на столе принтера")
    me_eng.check_cancel(cancel_check)

    dims_mm, min_xyz, max_xyz = align_entries_to_bed(
        entries, bed_x_mm=bed_x, bed_y_mm=bed_y, drop_to_bed=drop_to_bed, center_bed=center_bed
    )

    today = datetime.date.today().isoformat()
    safe_title = xml_escape(_sanitize_filename(title))

    base_mat_lines = []
    filament_colours = []
    filament_types = []
    filament_profiles = []
    nozzle_temps = []
    bed_temps = []
    support_interface_slot = 0

    for idx in range(1, 5):
        s = slots_info[idx - 1]
        finfo = presets.FILAMENT_DB.get(s["type"], presets.FILAMENT_DB["PLA"])
        hex_c = presets.rgb_to_hex(s["color"], from_linear=True)
        mat_label = xml_escape(f"T{idx}_{finfo['orca_type']}_{_sanitize_filename(s['name'])}")
        base_mat_lines.append(f'        <base name="{mat_label}" displaycolor="{hex_c}" />')
        filament_colours.append(hex_c)
        filament_types.append(finfo["orca_type"])
        filament_profiles.append(s.get("profile") or finfo["orca_profile"])
        nozzle_temps.append(str(int(s.get("nozzle_c") or finfo["nozzle_c"])))
        bed_temps.append(str(int(s.get("bed_c") or finfo["bed_c"])))
        if s.get("enabled") and s.get("role") == "SUPPORT" and support_interface_slot == 0:
            support_interface_slot = idx

    basematerials_xml = (
        '      <basematerials id="1">\n'
        + "\n".join(base_mat_lines)
        + "\n      </basematerials>"
    )

    native = export_mode in ("SNAPMAKER_PAINT", "MULTI_PART")
    native_parts = []
    object_xml_blocks = []
    part_entries_for_config = []
    solid_part_ids = set()
    total_tris = 0
    used_tools = set()
    next_id = 2

    if export_mode == "MULTI_PART":
        total_steps = max(1, sum(len(np.unique(e["tri_tools"])) for e in entries))
        done_steps = 0
        for e in entries:
            verts, tris, tri_tools = e["verts"], e["tris"], e["tri_tools"]
            for t in sorted(int(x) for x in np.unique(tri_tools)):
                me_eng.check_cancel(cancel_check)
                sub_tris_raw = tris[tri_tools == t]
                if len(sub_tris_raw) == 0:
                    continue
                if not _closed_edge_pairs(sub_tris_raw):
                    raise ValueError(f"T{t} · открытая или несогласованная часть. Для цветной поверхности используйте «Покраска (1 меш)»")
                sub_v, sub_t = _compact_submesh(verts, sub_tris_raw)
                oid = next_id
                next_id += 1
                total_tris += len(sub_t)
                used_tools.add(t)

                s = slots_info[t - 1]
                finfo = presets.FILAMENT_DB.get(s["type"], presets.FILAMENT_DB["PLA"])
                pname = f"T{t}_{finfo['orca_type']}_{_sanitize_filename(s['name'])}"
                if len(entries) > 1:
                    pname = f"{_sanitize_filename(e['name'])}_{pname}"

                done_steps += 1
                me_eng.report_progress(
                    progress_cb, 0.25 + 0.45 * (done_steps / float(total_steps)),
                    f"Сборка части T{t} ({finfo['orca_type']})",
                )
                native_parts.append(dict(name=pname,head=t,solid=False,
                    write_mesh=_native_mesh_writer(sub_v,sub_t,None,False,e.get("cut_precision",False),cancel_check)))
                part_entries_for_config.append((oid, pname, t))

        assembly_id = next_id
        comp_lines = [f'          <component objectid="{oid}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />' for oid, _, _ in part_entries_for_config]
        object_xml_blocks.append(
            f'      <object id="{assembly_id}" type="model" name="{safe_title}">\n'
            f'        <components>\n' + "\n".join(comp_lines) + "\n        </components>\n"
            f'      </object>'
        )
        build_items_xml = f'    <item objectid="{assembly_id}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />'
    else:
        include_paint = (export_mode == "SNAPMAKER_PAINT")
        n_ent = max(1, len(entries))
        for e_i, e in enumerate(entries):
            me_eng.check_cancel(cancel_check)
            verts, tris, tri_tools = e["verts"], e["tris"], e["tri_tools"]
            oid = next_id
            next_id += 1
            total_tris += len(tris)
            for t in np.unique(tri_tools).tolist():
                used_tools.add(int(t))
            counts = np.bincount(np.clip(tri_tools, 1, 4), minlength=5)
            dom_tool = int(e.get("solid_head") or np.argmax(counts[1:]) + 1)
            used_tools.add(dom_tool)

            me_eng.report_progress(progress_cb, 0.28 + 0.22 * (e_i / float(n_ent)), f"Запись вершин ({len(verts):,})")
            pname = _sanitize_filename(e["name"])
            if native:
                native_parts.append(dict(name=pname,head=dom_tool,solid=bool(e.get("solid_head")),
                    write_mesh=_native_mesh_writer(verts,tris,tri_tools,
                        not (e.get("solid_head") and np.all(tri_tools==dom_tool)),
                        e.get("cut_precision",False),cancel_check)))
            else:
                v_xml = _format_vertices_xml(verts,cancel_check=cancel_check,precise=e.get("cut_precision",False))
                t_xml = _format_triangles_paint_xml(tris,tri_tools,include_paint_color=False,cancel_check=cancel_check)
                object_xml_blocks.append(
                    f'      <object id="{oid}" type="model" name="{xml_escape(pname)}" pid="1" pindex="{dom_tool - 1}">\n'
                    f'        <mesh>\n'
                    f'          <vertices>\n{v_xml}\n          </vertices>\n'
                    f'          <triangles>\n{t_xml}\n          </triangles>\n'
                    f'        </mesh>\n'
                    f'      </object>'
                )
            part_entries_for_config.append((oid, pname, dom_tool))
            if e.get("solid_head"):solid_part_ids.add(oid)

        if len(part_entries_for_config) > 1:
            assembly_id = next_id
            comp_lines = [f'          <component objectid="{oid}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />' for oid, _, _ in part_entries_for_config]
            object_xml_blocks.append(
                f'      <object id="{assembly_id}" type="model" name="{safe_title}">\n'
                f'        <components>\n' + "\n".join(comp_lines) + "\n        </components>\n"
                f'      </object>'
            )
            build_items_xml = f'    <item objectid="{assembly_id}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />'
        else:
            assembly_id = part_entries_for_config[0][0]
            build_items_xml = f'    <item objectid="{assembly_id}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />'

    is_bbs = (export_mode in ("SNAPMAKER_PAINT", "MULTI_PART"))
    bbs_meta = (
        '  <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
        '  <metadata name="slic3rpe:MmPaintingVersion">1</metadata>\n'
    ) if is_bbs else ""

    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
        'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" '
        'xmlns:slic3rpe="http://schemas.slic3r.org/3mf/2017/06">\n'
        '  <metadata name="Application">OrcaSlicer-2.3.3</metadata>\n'
        f'  <metadata name="Title">{safe_title}</metadata>\n'
        '  <metadata name="Description">Prepared by Digital Color Paint Studio 2.3.5</metadata>\n'
        f'  <metadata name="CreationDate">{today}</metadata>\n'
        f'{bbs_meta}'
        '  <resources>\n'
        f'{basematerials_xml}\n'
        + "\n".join(object_xml_blocks) + '\n'
        '  </resources>\n'
        '  <build>\n'
        f'{build_items_xml}\n'
        '  </build>\n'
        '</model>\n'
    )

    if not is_bbs:
        model_xml = model_xml.replace("OrcaSlicer-2.3.3","Digital Color Paint Studio 2.3.5")
        model_xml = model_xml.replace('xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" ', '')
        model_xml = model_xml.replace('xmlns:slic3rpe="http://schemas.slic3r.org/3mf/2017/06"', '')
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml" />\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml" />\n'
        '  <Default Extension="config" ContentType="text/plain" />\n'
        '</Types>\n'
    )

    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel" />\n'
        '</Relationships>\n'
    )

    model_settings_xml = None
    if is_bbs:
        part_blocks = []
        base_ext = part_entries_for_config[0][2] if part_entries_for_config else 1
        for oid, pname, ext_id in part_entries_for_config:
            part_blocks.append(
                f'    <part id="{oid}" subtype="normal_part">\n'
                f'      <metadata key="name" value="{xml_escape(pname)}"/>\n'
                f'      <metadata key="extruder" value="{ext_id}"/>\n'
                + ('      <metadata key="u1cs_solid_body" value="1"/>\n' if oid in solid_part_ids else '')
                + f'      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n'
                f'    </part>'
            )
        model_settings_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<config>\n'
            f'  <object id="{assembly_id}">\n'
            f'    <metadata key="name" value="{safe_title}"/>\n'
            f'    <metadata key="extruder" value="{base_ext}"/>\n'
            + "\n".join(part_blocks) + '\n'
            '  </object>\n'
            '  <plate>\n'
            '    <metadata key="plater_id" value="1"/>\n'
            f'    <metadata key="plater_name" value="{xml_escape(_sanitize_filename(printer_name))}"/>\n'
            '    <model_instance>\n'
            f'      <metadata key="object_id" value="{assembly_id}"/>\n'
            '      <metadata key="instance_id" value="0"/>\n'
            '      <metadata key="identify_id" value="1"/>\n'
            '    </model_instance>\n'
            '  </plate>\n'
            '</config>\n'
        )

    profile_keys = []
    project_settings_json = None
    extra_presets = None
    if embed_project_settings:
        raise ValueError("Embedded printer presets are not shipped in the standalone edition; choose profiles in your slicer")

    me_eng.check_cancel(cancel_check)
    me_eng.report_progress(progress_cb, 0.78, "Сжатие архива .3MF")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    palette = dict(filament_colour=filament_colours,filament_type=filament_types,
                   filament_settings_id=filament_profiles,printer_model=printer_name,
                   nozzle_diameter=[str(nozzle_mm)]*4,layer_height=str(layer_h))
    if native:
        from .orca_project import write_project
        write_project(out_path, _sanitize_filename(title), native_parts, project_settings_json,
                      cancel=lambda: me_eng.check_cancel(cancel_check),
                      target=target, extra_presets=extra_presets, palette=palette)
    else:
        with output_file(out_path,".3mf",lambda:me_eng.check_cancel(cancel_check),zip_check=True) as tmp:
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
                zf.writestr("_rels/.rels", rels_xml.encode("utf-8"))
                zf.writestr("3D/3dmodel.model", model_xml.encode("utf-8"))
                if model_settings_xml is not None:
                    zf.writestr("Metadata/model_settings.config", model_settings_xml.encode("utf-8"))
                if project_settings_json is not None:
                    zf.writestr("Metadata/project_settings.config", project_settings_json.encode("utf-8"))

    spool_txt_path = None
    if save_spool_txt:
        me_eng.report_progress(progress_cb, 0.92, "Запись карты катушек (.txt)")
        spool_txt_path = os.path.splitext(out_path)[0] + "_U1_spools.txt"
        active_for_compat = [s for s in slots_info if s.get("enabled") or s["idx"] in used_tools]
        lvl, compat_title, tips, rec_bed = presets.analyze_material_compatibility(active_for_compat)
        lines = [
            f"=== {printer_name.upper()} — КАРТА КАТУШЕК И ПЕЧАТИ ===",
            f"Файл 3MF: {os.path.basename(out_path)}",
            f"Сопло: {nozzle_mm:g} мм | Слой: {layer_h:.2f} мм | Линия: {line_w:.2f} мм",
            f"Габариты: {dims_mm[0]:.1f} x {dims_mm[1]:.1f} x {dims_mm[2]:.1f} мм (стол {bed_x:.0f}x{bed_y:.0f}x{bed_z:.0f}) | Треугольников: {total_tris:,}",
            f"Дата: {today} | Application: Digital Color Paint Studio 2.3.5",
            "",
            "Загрузка голов T1–T4:",
        ]
        for idx in range(1, 5):
            s = slots_info[idx - 1]
            finfo = presets.FILAMENT_DB.get(s["type"], presets.FILAMENT_DB["PLA"])
            hex_c = presets.rgb_to_hex(s["color"], from_linear=True)
            used_mark = "ИСПОЛЬЗУЕТСЯ" if idx in used_tools else ("ПОДДЕРЖКИ" if s.get("role") == "SUPPORT" and s.get("enabled") else "не занята")
            lines.append(
                f"  T{idx}: [{used_mark}] {finfo['label']} | {hex_c} ({s['name']}) | Сопло {s.get('nozzle_c', finfo['nozzle_c'])}°C / Стол {s.get('bed_c', finfo['bed_c'])}°C"
            )
        lines.append("")
        if any(s.get("profile_json") for s in slots_info):
            lines.append("Импортированные JSON: "+", ".join(f"T{s['idx']} – {s['profile']}" for s in slots_info if s.get("profile_json")))
            lines.append("Настройки филаментов не встроены. Выберите соответствующие профили в слайсере.")
        lines.append(f"Совместимость пластиков [{lvl}]: {compat_title}")
        for t_msg in tips:
            lines.append(f"  - {t_msg}")
        try:
            with output_file(spool_txt_path,".txt") as temp:
                with open(temp,"w",encoding="utf-8") as sf:sf.write("\n".join(lines)+"\n")
        except OSError as exc:
            print("DCPS: optional spool report not written:",exc)
            spool_txt_path=None

    me_eng.report_progress(progress_cb, 1.0, "Готово!")
    return {
        "path": out_path,
        "spool_txt": spool_txt_path,
        "dims_mm": dims_mm,
        "total_tris": total_tris,
        "used_tools": sorted(used_tools),
        "fits_bed": (min(min_xyz)>=-0.05 and max_xyz[0]<=bed_x+.05 and max_xyz[1]<=bed_y+.05 and max_xyz[2]<=bed_z+.05),
    }
