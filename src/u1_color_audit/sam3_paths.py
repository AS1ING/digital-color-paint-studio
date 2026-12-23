# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolve existing local SAM 3 files without using a model registry or network."""
import os
import json
from pathlib import Path

REPO = "models--facebook--sam3"
ROOT = Path.home() / "U1-SAM3"

def absolute(value):
    p = Path(os.path.expandvars(str(value).strip().strip('"'))).expanduser()
    if not p.is_absolute():
        raise ValueError("Укажите полный путь к локальному файлу или папке SAM 3")
    return p

# The original facebook/sam3 release includes image and video weights in
# one Transformers checkpoint. Sam3Model uses the image detector subset.
# Transformers 5.3 documents both model types as compatible.
HF_TYPES = ("sam3", "sam3_video")

def hf_problem(p):
    cfg_path = p / "config.json"
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return f"Не удалось прочитать config.json: {exc}"
    if not isinstance(cfg, dict):
        return "config.json не является объектом JSON"
    model_type = cfg.get("model_type")
    if model_type not in HF_TYPES:
        return f"В config.json указан model_type={model_type!r}; ожидается sam3 или sam3_video"
    if not (p / "processor_config.json").is_file():
        return "Нет processor_config.json"
    if not ((p / "tokenizer.json").is_file() or
            ((p / "merges.txt").is_file() and (p / "vocab.json").is_file())):
        return "Нет tokenizer.json или пары vocab.json + merges.txt"
    if (p / "model.safetensors").is_file():
        return None
    index_path = p / "model.safetensors.index.json"
    if not index_path.is_file():
        return "Нет model.safetensors или model.safetensors.index.json"
    try:
        index = json.loads(index_path.read_text(encoding="utf-8-sig"))
        names = set(index["weight_map"].values())
        if not names or not all(isinstance(name, str) and Path(name).name == name
                               and name.endswith(".safetensors") for name in names):
            return "Некорректный индекс частей safetensors"
        missing = [name for name in sorted(names) if not (p / name).is_file()]
        if missing:
            return f"Не найдены части весов: {', '.join(missing)}"
        return None
    except (OSError, ValueError, AttributeError, KeyError, TypeError) as exc:
        return f"Не удалось прочитать индекс частей весов: {exc}"

def hf_ready(p):
    return hf_problem(p) is None

def has_hf_weights(p):
    return (p / "model.safetensors").is_file() or (p / "model.safetensors.index.json").is_file()

def ready(p):
    if hf_ready(p):
        return p, "Transformers"
    # If both formats are present and the Transformers configuration is
    # invalid, expose that error instead of silently choosing sam3.pt.
    if not has_hf_weights(p) and (p / "sam3.pt").is_file():
        return p / "sam3.pt", "Native"
    return None

def resolve(value):
    p = absolute(value)
    if p.is_file():
        if p.name.lower() == "sam3.pt":
            return p, "Native"
        if p.suffix.lower() == ".safetensors":
            problem = hf_problem(p.parent)
            if problem:
                raise ValueError(f"SAM 3 Transformers: {problem}")
            # The Transformers loader reads the official model.safetensors
            # or its index; do not silently substitute an unrelated file.
            if p.name == "model.safetensors":
                return p.parent, "Transformers"
            index = p.parent / "model.safetensors.index.json"
            if index.is_file():
                names = json.loads(index.read_text(encoding="utf-8-sig"))["weight_map"].values()
                if p.name in names:
                    return p.parent, "Transformers"
        raise ValueError("Нужны полный комплект Transformers либо официальный sam3.pt. "
                         "Отдельный safetensors без конфигурации не поддерживается.")
    if not p.is_dir():
        raise ValueError("Путь к SAM 3 не существует: " + str(p))
    result = ready(p)
    if result:
        return result
    if has_hf_weights(p):
        raise ValueError(f"SAM 3 Transformers: {hf_problem(p)}. "
                         "Для нативной установки выберите sam3.pt явно.")
    # Accept a Hugging Face hub directory, cache root, repository directory,
    # or snapshots directory. Follow the main ref first, without copying blobs.
    for repo in (p, p / REPO, p / "hub" / REPO):
        snaps = repo if repo.name == "snapshots" else repo / "snapshots"
        if not snaps.is_dir():
            continue
        try:
            revision = (snaps.parent / "refs" / "main").read_text(encoding="utf-8").strip()
        except OSError:
            revision = ""
        if revision and Path(revision).name == revision and revision not in (".", ".."):
            result = ready(snaps / revision)
            if result:
                return result
        candidates = [result for child in snaps.iterdir() if child.is_dir()
                      if (result := ready(child))]
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            raise ValueError("Найдено несколько локальных версий SAM 3. Укажите нужную папку snapshots.")
    raise ValueError("В папке нет полного комплекта facebook/sam3 (config.json, "
                     "processor_config.json, токенизатор и веса) или файла sam3.pt.")

def default_model():
    saved = ROOT / "model_path.txt"
    if saved.is_file():
        return resolve(saved.read_text(encoding="utf-8").strip())
    try:
        return resolve(ROOT / "model")
    except ValueError:
        pass
    locations = [os.getenv("HF_HUB_CACHE"), os.getenv("HUGGINGFACE_HUB_CACHE"),
                 os.getenv("HF_HOME"), Path.home() / ".cache" / "huggingface"]
    for path in locations:
        if path:
            try:
                return resolve(path)
            except ValueError:
                pass
    raise ValueError("Укажите расположение скачанной SAM 3 в настройках дополнения.")

def selected_model(folder="", checkpoint=""):
    # An explicit setting must never silently fall back to another model.
    value = checkpoint.strip() or folder.strip()
    return resolve(value) if value else default_model()
