# -*- coding: utf-8 -*-
"""Импорт настроек принтера, сопла, пластиков и цветов из файла проекта слайсера (.3mf)."""

import json
import os
import re
import xml.etree.ElementTree as ET
import zipfile

from . import presets, archive_guard as guard


def _as_list(val):
    if val is None:
        return []
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        # PrusaSlicer / INI часто разделяет списки точкой с запятой или запятой
        if ";" in val:
            return [x.strip().strip('"') for x in val.split(";") if x.strip()]
        if "," in val and not val.strip().startswith("#"):
            return [x.strip().strip('"') for x in val.split(",") if x.strip()]
        return [val.strip().strip('"')]
    return [val]


def _parse_float(val, default=0.0):
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, list) and val:
        return _parse_float(val[0], default)
    s = str(val).strip().replace("%", "").replace("mm", "").replace(",", ".")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else default


def _parse_int(val, default=0):
    return int(round(_parse_float(val, float(default))))


def _parse_kv_config(text):
    """Парсит JSON (Orca/Bambu project_settings.config) или INI-формат (PrusaSlicer Slic3r_PE.config)."""
    raw = text.strip()
    if not raw:
        return {}
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except Exception:
            pass

    out = {}
    for ln in raw.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#") or ln.startswith(";") or ln.startswith("["):
            continue
        if "=" in ln:
            k, _, v = ln.partition("=")
            out[k.strip()] = v.strip()
    return out


def _parse_printable_area(raw_area):
    """Извлекает (width_x_mm, depth_y_mm) из printable_area / bed_shape (список точек '0x0','270x0','270x270','0x270')."""
    pts = _as_list(raw_area)
    xs, ys = [], []
    for p in pts:
        m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*[xX,]\s*(-?\d+(?:\.\d+)?)\s*$", str(p))
        if m:
            xs.append(float(m.group(1)))
            ys.append(float(m.group(2)))
    if len(xs) >= 2 and len(ys) >= 2:
        w = max(xs) - min(xs)
        d = max(ys) - min(ys)
        if w >= 50.0 and d >= 50.0:
            return round(w, 1), round(d, 1)
    return None, None


def _parse_basematerials_colors(stream):
    """Streaming fallback: do not hold millions of triangle XML elements."""
    colors,names,stack=[],[],[]
    for event,elem in ET.iterparse(guard.XMLStream(stream),events=('start','end')):
        if event=='start':
            stack.append(elem)
            if len(stack)>64:raise ValueError("3MF XML nesting exceeds 64 levels")
            continue
        if elem.tag.rsplit('}',1)[-1].lower()=='base' and elem.get("displaycolor"):
            colors.append(elem.get("displaycolor"));names.append(elem.get("name",""))
            if len(colors)>4096:raise ValueError("3MF: too many base materials")
        stack.pop()
        if stack:stack[-1].remove(elem)
        elem.clear()
    return colors,names


def _filament_values(cfg, raw, count):
    """Collapse upstream variant-major fields by declared per-filament indices."""
    vals=_as_list(raw)
    ids=_as_list(cfg.get("filament_self_index"))
    variants=_as_list(cfg.get("filament_extruder_variant"))
    if len(vals)!=len(ids) or len(ids)<=count or len(ids)!=len(variants):
        return vals
    maps=_as_list(cfg.get("filament_volume_map"))
    out=[]
    for head in range(1,count+1):
        wanted="high flow" if len(maps)>=head and str(maps[head-1])=="1" else "standard"
        candidates=[i for i,ident in enumerate(ids) if str(ident)==str(head)]
        selected=[i for i in candidates if wanted in str(variants[i]).casefold()]
        if not candidates:return vals
        out.append(vals[(selected or candidates)[0]])
    return out


def parse_slicer_3mf(filepath):
    """
    Читает проект .3mf из Snapmaker Orca / OrcaSlicer / Bambu Studio / PrusaSlicer.
    Возвращает словарь с полными параметрами принтера, сопла, слоя, 4 голов T1–T4 и текстовой сводкой.
    """
    if not filepath or not os.path.isfile(filepath):
        raise FileNotFoundError(f"Файл не найден: {filepath}")

    cfg = {}
    bm_colors = []
    bm_names = []
    found_sources = []

    guard.validate_file(filepath)
    with zipfile.ZipFile(filepath, "r") as zf:
        guard.validate(zf)
        names_in_zip = zf.namelist()
        lower_map = {n.lower(): n for n in names_in_zip}

        # 1. Приоритет: Metadata/project_settings.config (Snapmaker Orca / OrcaSlicer / Bambu Studio)
        for cand in (
            "metadata/project_settings.config",
            "metadata/slic3r_pe.config",
            "metadata/slic3r_pe_model.config",
        ):
            real_name = lower_map.get(cand)
            if real_name:
                txt = guard.read(zf,real_name).decode("utf-8", errors="replace")
                parsed = _parse_kv_config(txt)
                if parsed:
                    cfg.update(parsed)
                    found_sources.append(os.path.basename(real_name))

        # 2. Запасной поиск любого *.config с filament_colour внутри Metadata/
        if not cfg:
            for n in names_in_zip:
                nl = n.lower()
                if nl.startswith("metadata/") and (nl.endswith(".config") or nl.endswith(".json")):
                    txt = guard.read(zf,n).decode("utf-8", errors="replace")
                    if "filament_colour" in txt or "nozzle_diameter" in txt:
                        parsed = _parse_kv_config(txt)
                        if parsed:
                            cfg.update(parsed)
                            found_sources.append(os.path.basename(n))

        # 3. Запасные цвета из 3D/3dmodel.model
        for cand in ("3d/3dmodel.model",):
            rn = lower_map.get(cand)
            if rn and not _as_list(cfg.get("filament_colour")):
                with zf.open(rn) as stream:
                    bm_colors,bm_names=_parse_basematerials_colors(stream)

    if not cfg and not bm_colors:
        raise ValueError(
            "В этом .3MF нет настроек слайсера (Metadata/project_settings.config). "
            "Сохраните в Snapmaker Orca через «Файл → Сохранить проект (.3mf)»."
        )

    # Принтер и габариты стола
    printer_model = str(
        cfg.get("printer_model")
        or cfg.get("printer_settings_id")
        or cfg.get("machine_name")
        or "Snapmaker U1"
    ).strip()
    if isinstance(cfg.get("printer_settings_id"), list) and cfg["printer_settings_id"]:
        printer_model = str(cfg["printer_settings_id"][0])

    bed_x, bed_y = _parse_printable_area(cfg.get("printable_area") or cfg.get("bed_shape"))
    if bed_x is None:
        bed_x, bed_y = presets.U1_BED_X_MM, presets.U1_BED_Y_MM
    bed_z = _parse_float(cfg.get("printable_height") or cfg.get("max_print_height"), presets.U1_BED_Z_MM)
    if bed_z < 50.0:
        bed_z = presets.U1_BED_Z_MM

    # Сопло, высота слоя и ширина линии
    nozzles = _as_list(cfg.get("nozzle_diameter"))
    nozzle_mm = _parse_float(nozzles[0], 0.4) if nozzles else 0.4
    nozzle_enum = presets.closest_nozzle_enum(nozzle_mm)
    nozzle_info = presets.NOZZLE_DB[nozzle_enum]

    layer_h = _parse_float(cfg.get("layer_height"), nozzle_info["layer_h_mm"])
    line_w = _parse_float(
        cfg.get("line_width") or cfg.get("outer_wall_line_width") or cfg.get("extrusion_width"),
        nozzle_info["line_w_mm"],
    )
    if line_w <= 0.05:
        line_w = nozzle_info["line_w_mm"]

    # Списки по головам (T1..T4)
    fil_colours = _as_list(cfg.get("filament_colour") or cfg.get("default_filament_colour")) or bm_colors
    fil_types = _as_list(cfg.get("filament_type"))
    fil_profiles = _as_list(cfg.get("filament_settings_id")) or bm_names
    fil_vendors = _as_list(cfg.get("filament_vendor"))
    count=len(fil_colours) or len(fil_profiles) or len(fil_types) or 4
    noz_temps = _filament_values(cfg,cfg.get("nozzle_temperature") or cfg.get("temperature"),count)
    bed_temps = _as_list(
        cfg.get("textured_plate_temp")
        or cfg.get("hot_plate_temp")
        or cfg.get("cool_plate_temp")
        or cfg.get("bed_temperature")
    )

    sup_en = str(cfg.get("enable_support", "0")).strip().lower() in ("1", "true", "yes")
    sup_if_slot = _parse_int(cfg.get("support_interface_filament"), 0)
    sup_base_slot = _parse_int(cfg.get("support_filament"), 0)
    sup_slots = set()
    if sup_en:
        if 1 <= sup_if_slot <= 4:
            sup_slots.add(sup_if_slot)
        if 1 <= sup_base_slot <= 4:
            sup_slots.add(sup_base_slot)

    n_found = len(fil_colours) or len(fil_profiles) or len(fil_types)
    n_found = max(1, min(4, n_found))

    # Upstream projects store actual Standard/High Flow arrays in the shared
    # project config. Preserve supported spool parameters for a later export.
    upstream=bool(cfg.get("filament_self_index") and cfg.get("filament_extruder_variant"))
    from .filament_profiles import EXTRA_KEYS
    variant_ids=_as_list(cfg.get("filament_self_index"))
    variant_names=_as_list(cfg.get("filament_extruder_variant"))
    slots = []
    for idx in range(1, 5):
        i = idx - 1
        has_data = i < n_found
        raw_hex = fil_colours[i] if i < len(fil_colours) else "#CCCCCC"
        raw_type = fil_types[i] if i < len(fil_types) else "PLA"
        raw_prof = fil_profiles[i] if i < len(fil_profiles) else ""
        raw_vend = fil_vendors[i] if i < len(fil_vendors) else ""

        ftype_key = presets.match_filament_type(raw_type, raw_prof)
        finfo = presets.FILAMENT_DB[ftype_key]

        noz_c = _parse_int(noz_temps[i], finfo["nozzle_c"]) if i < len(noz_temps) else finfo["nozzle_c"]
        if noz_c < 150 or noz_c > 350:
            noz_c = finfo["nozzle_c"]
        bed_c = _parse_int(bed_temps[i], finfo["bed_c"]) if i < len(bed_temps) else finfo["bed_c"]
        if bed_c < 20 or bed_c > 130:
            bed_c = finfo["bed_c"]

        if idx in sup_slots or ftype_key in ("PVA", "BVOH"):
            role = "SUPPORT"
        elif ftype_key == "TPU_95A":
            role = "FLEX"
        elif idx == 1:
            role = "MODEL"
        else:
            role = "ACCENT"

        # Короткое понятное имя катушки
        short_name = raw_prof.split("@")[0].strip() if raw_prof else ""
        if not short_name:
            short_name = f"{raw_vend} {finfo['label']}".strip() if raw_vend else finfo["label"]
        if len(short_name) > 22:
            short_name = short_name[:22].strip()

        profile_json=""
        if upstream and has_data and raw_prof:
            indices=[j for j,x in enumerate(variant_ids) if str(x)==str(idx)]
            if indices and len(variant_names)==len(variant_ids):
                vals={"name":raw_prof,"filament_settings_id":[raw_prof],
                      "filament_type":[raw_type],"default_filament_colour":[raw_hex],
                      "compatible_printers":[f"Snapmaker U1 ({nozzle_mm:g} nozzle)"],
                      "filament_extruder_variant":[variant_names[j] for j in indices]}
                for k in set(EXTRA_KEYS)|{"nozzle_temperature","hot_plate_temp","textured_plate_temp"}:
                    a=_as_list(cfg.get(k))
                    if len(a)==len(variant_ids) and len(variant_ids)>n_found:
                        vals[k]=[a[j] for j in indices]
                    elif len(a)==n_found:
                        vals[k]=[a[i]]
                profile_json=json.dumps(vals,ensure_ascii=False,allow_nan=False)
        slots.append({
            "idx": idx,
            "enabled": bool(has_data),
            "hex": raw_hex if str(raw_hex).startswith("#") else f"#{raw_hex}",
            "color": presets.hex_to_linear_rgb(raw_hex),
            "type": ftype_key,
            "role": role,
            "name": short_name,
            "nozzle_c": noz_c,
            "bed_c": bed_c,
            "orca_profile": raw_prof or finfo["orca_profile"],
            "profile_json": profile_json,
        })

    proj_file = os.path.basename(filepath)
    used_types = []
    for s in slots:
        if s["enabled"]:
            lbl = presets.FILAMENT_DB[s["type"]]["orca_type"]
            if lbl not in used_types:
                used_types.append(lbl)
    summary = (
        f"{printer_model[:28]} · Сопло {nozzle_mm:.2g} мм · Слой {layer_h:.2f} мм\n"
        f"Стол {bed_x:.0f}×{bed_y:.0f}×{bed_z:.0f} мм · {n_found} гол. ({', '.join(used_types) or 'PLA'})"
    )

    return {
        "project_file": proj_file,
        "export_slicer": "ORCA254" if upstream else None,
        "printer_name": printer_model,
        "bed_x_mm": bed_x,
        "bed_y_mm": bed_y,
        "bed_z_mm": bed_z,
        "nozzle_mm": nozzle_mm,
        "nozzle_enum": nozzle_enum,
        "layer_height_mm": layer_h,
        "line_width_mm": line_w,
        "slots": slots,
        "active_count": n_found,
        "sources": found_sources,
        "summary": summary,
    }
