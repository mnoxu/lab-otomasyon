# Ölçüm geçmişi: her ölçümün sonucu ve "nasıldı?" notu, veri dosyasının yanındaki <ad>_sonuc.json'da durur.
# Merkezi bir veritabanı yok: klasör taşınsa / kopyalansa da geçmiş verisiyle birlikte gider.
# Geçmiş sekmesi klasördeki *_config.json'ları tarar; _sonuc.json'u olmayan eski ölçümler "?" görünür.

import os
import re
import json
from datetime import datetime

SUFFIX = "_sonuc.json"
KIND_NAMES = {"field": "Field", "vector": "Vector |B|", "theta_phi": "Theta-Phi", "power": "Power",
              "temperature": "Temperature"}


def result_path(data_path):
    return os.path.splitext(data_path)[0] + SUFFIX


def read_result(data_path):
    try:
        with open(result_path(data_path), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_result(data_path, **fields):
    """Var olan sonuca alanları ekler / günceller (not yazmak sonucu silmesin). Geçici dosya + değiştir:
    yazarken program kapanırsa yarım json kalmaz."""
    data = {**read_result(data_path), **fields}
    path = result_path(data_path)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)
    return data


def set_note(data_path, note):
    return write_result(data_path, note=str(note).strip(), note_time=datetime.now().strftime("%Y-%m-%d %H:%M"))


def guess_kind(name):
    """Eski ölçümler için deney türü dosya adından: YIG_field_20261008_143012.txt -> field."""
    match = re.search(r"(?:^|_)(field|vector|theta_phi|power|temperature)_\d{8}_\d{6}", name)
    return match.group(1) if match else ""


def scan(folder, depth=2):
    """Klasördeki (ve alt klasörlerdeki, en fazla depth seviye) ölçümler, en yeni üstte.
    Her biri: {'path','config','sample','operator','kind','series','status','message','date','duration_s',
    'points','note','cfg_note'}. Bozuk json'lar atlanır."""
    entries = []
    if not os.path.isdir(folder):
        return entries
    base_depth = folder.rstrip("\\/").count(os.sep)
    for root, dirs, files in os.walk(folder):
        if root.count(os.sep) - base_depth >= depth:
            dirs[:] = []
        for name in files:
            if not name.endswith("_config.json"):
                continue
            config = os.path.join(root, name)
            try:
                with open(config, encoding="utf-8") as f:
                    cfg = json.load(f)
                if not isinstance(cfg, dict):
                    continue
            except (OSError, ValueError):
                continue
            stem = config[:-len("_config.json")]
            data = os.path.join(root, os.path.basename(str(cfg.get("data_file") or "")))
            if not os.path.isfile(data):          # klasör taşınmış / adı elle verilmiş
                data = stem + ".txt"
            result = read_result(data)
            if result.get("finished"):
                date = result["finished"]
            else:
                stamp = os.path.getmtime(data if os.path.exists(data) else config)
                date = datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")
            entries.append({
                "path": data, "config": config, "exists": os.path.isfile(data),
                "sample": str(cfg.get("sample_name") or ""), "operator": str(cfg.get("operator") or ""),
                "kind": result.get("kind") or guess_kind(os.path.basename(data)),
                "series": f"{cfg.get('series')} #{cfg.get('series_index')}" if cfg.get("series") else "",
                "status": result.get("status", "?"), "message": result.get("message", ""),
                "date": date, "duration_s": result.get("duration_s"), "points": result.get("points"),
                "note": result.get("note", ""), "cfg_note": str(cfg.get("note") or ""),
                "cfg": cfg,
            })
    entries.sort(key=lambda e: e["date"], reverse=True)
    return entries


def diff(a, b, ignore=("data_file",)):
    """İki ölçümün ayar farkı (_config.json sözlükleri): [(ayar, a'daki, b'deki)]. Dosya adı hep farklı: atlanır."""
    return [(k, a.get(k), b.get(k)) for k in dict.fromkeys([*a, *b])
            if k not in ignore and a.get(k) != b.get(k)]


def matches(entry, text):
    """Arama kutusu: numune, operatör, not, seri, dosya adında geçiyor mu (büyük/küçük harf fark etmez)."""
    text = text.strip().casefold()
    if not text:
        return True
    hay = " ".join(str(entry.get(k) or "") for k in ("sample", "operator", "note", "cfg_note", "series", "kind",
                                                       "date", "message"))
    return all(word in (hay + " " + os.path.basename(entry["path"])).casefold() for word in text.split())
