# -*- coding: utf-8 -*-
"""Пресеты катушек, база пластиков, диаметры сопел и проверка совместимости для Snapmaker U1 Color Studio v2.0."""

U1_BED_X_MM = 270.0
U1_BED_Y_MM = 270.0
U1_BED_Z_MM = 270.0

# Коды paint_color для Snapmaker Orca / OrcaSlicer / Bambu Studio (головы T1..T4)
ORCA_PAINT_CODES = {1: "4", 2: "8", 3: "0C", 4: "1C"}

# База диаметров сопел: автоматический расчёт минимальной печатаемой детали (пятна) и ширины линии
NOZZLE_DB = {
    "0.2": {
        "label": "0.2 мм (Ювелирная)",
        "dia_mm": 0.20,
        "line_w_mm": 0.22,
        "layer_h_mm": 0.10,
        "min_island_mm2": 0.35,
        "min_faces": 4,
        "hint": "Тончайшие детали (глаза, мелкий текст, миниатюры). Мин. пятно ~0.35 мм².",
    },
    "0.4": {
        "label": "0.4 мм (Стандарт)",
        "dia_mm": 0.40,
        "line_w_mm": 0.42,
        "layer_h_mm": 0.20,
        "min_island_mm2": 1.20,
        "min_faces": 8,
        "hint": "Универсальное сопло Snapmaker U1. Автоотсев мусора < 1.2 мм² экономит смены голов.",
    },
    "0.6": {
        "label": "0.6 мм (Быстрое)",
        "dia_mm": 0.60,
        "line_w_mm": 0.62,
        "layer_h_mm": 0.28,
        "min_island_mm2": 2.60,
        "min_faces": 12,
        "hint": "Крупные фигурки и функциональные детали. Отсеивает мелкие пятна < 2.6 мм².",
    },
    "0.8": {
        "label": "0.8 мм (Крупное)",
        "dia_mm": 0.80,
        "line_w_mm": 0.84,
        "layer_h_mm": 0.36,
        "min_island_mm2": 4.50,
        "min_faces": 16,
        "hint": "Сверхбыстрая печать крупных форм. Отсеивает пятна < 4.5 мм².",
    },
}

NOZZLE_ENUM_ITEMS = [
    ("0.2", "0.2 мм", "Ювелирное сопло 0.2 мм — сохраняет микродетали (мин. пятно 0.35 мм²)"),
    ("0.4", "0.4 мм", "Стандартное сопло 0.4 мм — оптимум детализации и скорости (мин. пятно 1.2 мм²)"),
    ("0.6", "0.6 мм", "Быстрое сопло 0.6 мм — крупные детали (мин. пятно 2.6 мм²)"),
    ("0.8", "0.8 мм", "Крупное сопло 0.8 мм — толстые стенки (мин. пятно 4.5 мм²)"),
]

FILAMENT_DB = {
    "PLA": {
        "label": "PLA",
        "orca_type": "PLA",
        "orca_profile": "Snapmaker PLA",
        "nozzle_c": 210,
        "bed_c": 55,
        "roughness": 0.42,
        "metallic": 0.0,
        "group": "PLA",
    },
    "PLA_MATTE": {
        "label": "PLA Matte",
        "orca_type": "PLA",
        "orca_profile": "Snapmaker PLA Matte",
        "nozzle_c": 210,
        "bed_c": 55,
        "roughness": 0.78,
        "metallic": 0.0,
        "group": "PLA",
    },
    "PLA_SILK": {
        "label": "PLA Silk",
        "orca_type": "PLA",
        "orca_profile": "Snapmaker PLA Silk",
        "nozzle_c": 215,
        "bed_c": 55,
        "roughness": 0.22,
        "metallic": 0.35,
        "group": "PLA",
    },
    "PETG": {
        "label": "PETG",
        "orca_type": "PETG",
        "orca_profile": "Snapmaker PETG",
        "nozzle_c": 240,
        "bed_c": 75,
        "roughness": 0.30,
        "metallic": 0.0,
        "group": "PETG",
    },
    "TPU_95A": {
        "label": "TPU 95A",
        "orca_type": "TPU",
        "orca_profile": "Generic TPU",
        "nozzle_c": 225,
        "bed_c": 45,
        "roughness": 0.55,
        "metallic": 0.0,
        "group": "TPU",
    },
    "PVA": {
        "label": "PVA (Вода)",
        "orca_type": "PVA",
        "orca_profile": "Generic PVA",
        "nozzle_c": 205,
        "bed_c": 55,
        "roughness": 0.50,
        "metallic": 0.0,
        "group": "PVA",
    },
    "BVOH": {
        "label": "BVOH (Вода)",
        "orca_type": "BVOH",
        "orca_profile": "Generic BVOH",
        "nozzle_c": 210,
        "bed_c": 60,
        "roughness": 0.50,
        "metallic": 0.0,
        "group": "PVA",
    },
    "ABS": {
        "label": "ABS",
        "orca_type": "ABS",
        "orca_profile": "Generic ABS",
        "nozzle_c": 255,
        "bed_c": 100,
        "roughness": 0.38,
        "metallic": 0.0,
        "group": "ABS",
    },
    "ASA": {
        "label": "ASA",
        "orca_type": "ASA",
        "orca_profile": "Generic ASA",
        "nozzle_c": 260,
        "bed_c": 100,
        "roughness": 0.45,
        "metallic": 0.0,
        "group": "ABS",
    },
    "PA_CF": {
        "label": "PA-CF",
        "orca_type": "PA-CF",
        "orca_profile": "Generic PA-CF",
        "nozzle_c": 280,
        "bed_c": 95,
        "roughness": 0.72,
        "metallic": 0.05,
        "group": "PA",
    },
}

FILAMENT_ENUM_ITEMS = [
    ("PLA", "PLA", "Классический PLA (~210°C / стол 55°C)"),
    ("PLA_MATTE", "PLA Matte", "Матовый PLA для фигурок без бликов (~210°C / 55°C)"),
    ("PLA_SILK", "PLA Silk", "Шёлковый / золотой PLA (~215°C / 55°C)"),
    ("PETG", "PETG", "Прочный PETG или отрывной интерфейс поддержек для PLA (~240°C / 75°C)"),
    ("TPU_95A", "TPU 95A", "Гибкий TPU 95A для резиновых вставок (~225°C / 45°C)"),
    ("PVA", "PVA (Вода)", "Водорастворимые поддержки для PLA (~205°C / 55°C)"),
    ("BVOH", "BVOH (Вода)", "Быстрорастворимые поддержки для PLA/PETG (~210°C / 60°C)"),
    ("ABS", "ABS", "Инженерный ABS (~255°C / стол 100°C)"),
    ("ASA", "ASA", "Устойчивый к УФ ASA (~260°C / стол 100°C)"),
    ("PA_CF", "PA-CF", "Угленаполненный нейлон (~280°C / стол 95°C)"),
]

ROLE_ENUM_ITEMS = [
    ("MODEL", "Модель", "Основной пластик модели — участвует в раскраске сегментов"),
    ("ACCENT", "Акцент", "Дополнительный цвет модели — участвует в раскраске сегментов"),
    ("FLEX", "Гибкая вставка", "Гибкий участок (TPU) — назначается на сегменты"),
    ("SUPPORT", "Поддержки", "Только для поддержек (PETG/PVA) — НЕ участвует в раскраске самой модели"),
]

PALETTE_PRESETS = {
    "CLASSIC_4C_PLA": {
        "label": "4 цвета PLA (Белый / Чёрный / Красный / Жёлтый)",
        "slots": [
            {"enabled": True, "hex": "#F2F2EC", "type": "PLA", "role": "MODEL", "name": "Белый"},
            {"enabled": True, "hex": "#1F1F24", "type": "PLA", "role": "ACCENT", "name": "Чёрный"},
            {"enabled": True, "hex": "#C82824", "type": "PLA", "role": "ACCENT", "name": "Красный"},
            {"enabled": True, "hex": "#E8B024", "type": "PLA", "role": "ACCENT", "name": "Жёлтый"},
        ],
    },
    "PLA_3C_PETG_SUP": {
        "label": "3 цвета PLA + T4 PETG поддержки",
        "slots": [
            {"enabled": True, "hex": "#EAE6DC", "type": "PLA_MATTE", "role": "MODEL", "name": "Слоновая кость"},
            {"enabled": True, "hex": "#2A3242", "type": "PLA_MATTE", "role": "ACCENT", "name": "Тёмно-синий"},
            {"enabled": True, "hex": "#D49B38", "type": "PLA_SILK", "role": "ACCENT", "name": "Золото"},
            {"enabled": True, "hex": "#35B8E0", "type": "PETG", "role": "SUPPORT", "name": "PETG Поддержки"},
        ],
    },
    "PLA_3C_PVA_SUP": {
        "label": "3 цвета PLA + T4 PVA (растворимые)",
        "slots": [
            {"enabled": True, "hex": "#F0EFEA", "type": "PLA", "role": "MODEL", "name": "Белый"},
            {"enabled": True, "hex": "#252528", "type": "PLA", "role": "ACCENT", "name": "Графит"},
            {"enabled": True, "hex": "#C93B2B", "type": "PLA", "role": "ACCENT", "name": "Алый"},
            {"enabled": True, "hex": "#E5D8A8", "type": "PVA", "role": "SUPPORT", "name": "PVA Поддержки"},
        ],
    },
    "BADGE_GOLD_BLACK": {
        "label": "Значок 3 цвета (Чёрный / Золото / Белый)",
        "slots": [
            {"enabled": True, "hex": "#1C1D21", "type": "PETG", "role": "MODEL", "name": "Чёрный PETG"},
            {"enabled": True, "hex": "#DFA92E", "type": "PETG", "role": "ACCENT", "name": "Золотой PETG"},
            {"enabled": True, "hex": "#F3F2EE", "type": "PETG", "role": "ACCENT", "name": "Белый PETG"},
            {"enabled": False, "hex": "#B82924", "type": "PETG", "role": "ACCENT", "name": "Красный PETG"},
        ],
    },
    "DUO_2C": {
        "label": "2 цвета PLA (Контраст · быстро)",
        "slots": [
            {"enabled": True, "hex": "#F2F1EC", "type": "PLA_MATTE", "role": "MODEL", "name": "Белый"},
            {"enabled": True, "hex": "#1B1C20", "type": "PLA_MATTE", "role": "ACCENT", "name": "Чёрный"},
            {"enabled": False, "hex": "#C82824", "type": "PLA", "role": "ACCENT", "name": "Свободен"},
            {"enabled": False, "hex": "#E8B024", "type": "PLA", "role": "ACCENT", "name": "Свободен"},
        ],
    },
    "MULTI_PETG_TPU": {
        "label": "Мультиматериал: PETG + TPU 95A",
        "slots": [
            {"enabled": True, "hex": "#2E333B", "type": "PETG", "role": "MODEL", "name": "Корпус PETG"},
            {"enabled": True, "hex": "#FF7A1A", "type": "TPU_95A", "role": "FLEX", "name": "Вставка TPU"},
            {"enabled": True, "hex": "#E6E9EE", "type": "PETG", "role": "ACCENT", "name": "Акцент PETG"},
            {"enabled": False, "hex": "#35B8E0", "type": "PLA", "role": "SUPPORT", "name": "Поддержки"},
        ],
    },
}

PALETTE_PRESET_ITEMS = [(k, v["label"], v["label"]) for k, v in PALETTE_PRESETS.items()]


def srgb_channel_to_linear(c):
    c = max(0.0, min(1.0, float(c)))
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear_channel_to_srgb(c):
    c = max(0.0, min(1.0, float(c)))
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055


def hex_to_linear_rgb(hex_str):
    s = (hex_str or "#CCCCCC").strip().lstrip("#")
    if len(s) == 8:
        s = s[:6]
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        return (0.6, 0.6, 0.6)
    try:
        r = int(s[0:2], 16) / 255.0
        g = int(s[2:4], 16) / 255.0
        b = int(s[4:6], 16) / 255.0
    except ValueError:
        return (0.6, 0.6, 0.6)
    return (srgb_channel_to_linear(r), srgb_channel_to_linear(g), srgb_channel_to_linear(b))


def linear_rgb_to_srgb(rgb):
    return (
        linear_channel_to_srgb(rgb[0]),
        linear_channel_to_srgb(rgb[1]),
        linear_channel_to_srgb(rgb[2]),
    )


def rgb_to_hex(rgb, from_linear=True):
    r, g, b = linear_rgb_to_srgb(rgb) if from_linear else (rgb[0], rgb[1], rgb[2])
    ri = max(0, min(255, int(round(r * 255.0))))
    gi = max(0, min(255, int(round(g * 255.0))))
    bi = max(0, min(255, int(round(b * 255.0))))
    return f"#{ri:02X}{gi:02X}{bi:02X}"


def match_filament_type(raw_type_str, raw_profile_str=""):
    """Сопоставляет строку типа пластика / профиля из слайсера с ключом FILAMENT_DB."""
    txt = f"{raw_type_str or ''} {raw_profile_str or ''}".upper()
    if "BVOH" in txt:
        return "BVOH"
    if "PVA" in txt:
        return "PVA"
    if "TPU" in txt or "FLEX" in txt or "TPE" in txt:
        return "TPU_95A"
    if "PA-CF" in txt or "PA6" in txt or "PA12" in txt or "NYLON" in txt:
        return "PA_CF"
    if "ASA" in txt:
        return "ASA"
    if "ABS" in txt:
        return "ABS"
    if "PETG" in txt or "PET-G" in txt:
        return "PETG"
    if "SILK" in txt:
        return "PLA_SILK"
    if "MATTE" in txt:
        return "PLA_MATTE"
    return "PLA"


def closest_nozzle_enum(dia_mm):
    """Находит ближайший пресет сопла (0.2 / 0.4 / 0.6 / 0.8) по числовому значению в мм."""
    try:
        d = float(dia_mm)
    except (TypeError, ValueError):
        return "0.4"
    best_k = "0.4"
    best_diff = 999.0
    for k, info in NOZZLE_DB.items():
        diff = abs(info["dia_mm"] - d)
        if diff < best_diff:
            best_diff = diff
            best_k = k
    return best_k


def analyze_material_compatibility(active_slots):
    """Проверяет совместимость пластиков на 4 головах. Возвращает (level, title, tips, rec_bed_c)."""
    if not active_slots:
        return ("WARN", "Нет активных голов T1–T4", ["Включите хотя бы одну голову."], 55)

    groups = set()
    support_groups = set()
    model_groups = set()
    bed_temps = []

    for s in active_slots:
        ft = FILAMENT_DB.get(s["type"], FILAMENT_DB["PLA"])
        g = ft["group"]
        groups.add(g)
        bed_temps.append(int(s.get("bed_c") or ft["bed_c"]))
        if s.get("role") == "SUPPORT":
            support_groups.add(g)
        else:
            model_groups.add(g)

    rec_bed = max(bed_temps) if bed_temps else 55
    tips = []
    level = "OK"

    if "PLA" in groups and ("ABS" in groups or "PA" in groups):
        return (
            "ERROR",
            "Конфликт температур: PLA + ABS/PA-CF!",
            ["PLA размягчится на столе 95–100°C. Используйте PETG/ASA или печатайте только PLA."],
            rec_bed,
        )

    if "PLA" in model_groups and "PETG" in support_groups:
        tips.append("Отличная связка: PETG на T-поддержках чисто отрывается от PLA (Z-зазор 0 мм).")
        rec_bed = 60
    elif "PETG" in model_groups and "PLA" in support_groups:
        tips.append("PLA на поддержках хорошо отходит от PETG (Z-зазор 0 мм).")
        rec_bed = 70
    elif "PLA" in model_groups and "PETG" in model_groups:
        level = "WARN"
        tips.append("PLA и PETG слабо склеиваются между собой — делайте механический замок или используйте один пластик.")

    if "TPU" in groups:
        if level == "OK":
            level = "WARN"
        tips.append("TPU 95A: отключите агрессивный ретракт и задайте стол ~55–65°C при печати с PETG/PLA.")

    if "PVA" in groups:
        tips.append("PVA/BVOH: держите катушку сухой, после печати растворите в тёплой воде.")

    if not tips:
        if len(groups) == 1:
            g_name = next(iter(groups))
            title = f"Совместимо ({g_name}, стол ~{rec_bed}°C)"
        else:
            title = f"Совместимо ({' + '.join(sorted(groups))}, стол ~{rec_bed}°C)"
    else:
        title = f"Внимание: {' + '.join(sorted(groups))} (стол ~{rec_bed}°C)" if level == "WARN" else f"Отлично: {' + '.join(sorted(groups))} (стол ~{rec_bed}°C)"

    return (level, title, tips, rec_bed)
