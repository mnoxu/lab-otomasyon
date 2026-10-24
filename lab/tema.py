# Renk temaları. Kod koyu temanın renkleriyle yazılı; diğer temalar bu renkleri eşler (eşlenmeyen aynı kalır).
# Durum ışıkları, START/ABORT ve kriyostat şeması bilerek eşlenmez: renkleri anlam taşır.
import os
import re
import tempfile

NAMES = ["Sistem", "Koyu", "Açık", "OLED"]

THEMES = {
    "Koyu": {},
    "Açık": {
        "#161a1f": "#f3f4f6", "#12151a": "#e7e9ec", "#1e2329": "#ffffff", "#0e1115": "#ffffff",
        "#2c333c": "#cfd4da", "#323a44": "#c3c9d0", "#2f3740": "#e3e7eb", "#252b33": "#eef0f2",
        "#141920": "#f6f7f9", "#1c2026": "#eceef0", "#4a5563": "#9aa3ad", "#4d555e": "#a0a7af",
        "#2b4a66": "#cfe3f5", "#ffffff": "#111111", "#d6dde6": "#1f2328", "#8a96a3": "#5f6b77",
        "#4fa3e3": "#1f6fb2", "#4fe3c1": "#00796b", "#f2c12e": "#9a6f00", "#f2a33a": "#b85c00",
        "#ff6b6b": "#c62828", "#ff3b3b": "#d32f2f", "#ff6bd6": "#a0228c", "#7a4a70": "#d9a6cf",
        "#5d6670": "#8a939c", "#b8c2cc": "#3d4650", "#262d36": "#d5dae0", "#2f3742": "#c9cfd6",
        "#1f2a23": "#dfe9e2", "#4d5e52": "#9fb0a4", "#26322a": "#c9d6cd",     # pasif START
        "#2a1e1e": "#efdfdf", "#5e4d4d": "#b09f9f", "#33262a": "#dcc9c9",     # pasif ABORT
    },
    "OLED": {
        "#161a1f": "#000000", "#12151a": "#000000", "#1e2329": "#0a0a0a", "#0e1115": "#000000",
        "#2c333c": "#1f1f1f", "#323a44": "#262626", "#2f3740": "#1a1a1a", "#252b33": "#111111",
        "#141920": "#080808", "#1c2026": "#050505",
    },
}

MAP = {}
current = "Koyu"


def use(name):
    """Temayı seçer (program açılırken bir kez; GUI'ye geçmeden önce)."""
    global current
    current = name if name in THEMES else "Koyu"
    MAP.clear()
    MAP.update(THEMES[current])


def col(color):
    """Tek renk: '#4fe3c1' -> seçili temadaki karşılığı."""
    return MAP.get(color.lower(), color)


def css(text):
    """Stil ya da HTML metnindeki bütün #rrggbb renklerini eşler."""
    return re.sub(r"#[0-9a-fA-F]{6}\b", lambda m: col(m.group(0)), text)



def arrows():
    """Sayı kutusu okları: temanın rengiyle SVG dosyaları (Qt stil sayfası data: adresi almıyor)."""
    folder = os.path.join(tempfile.gettempdir(), "lab_otomasyon_oklar")
    os.makedirs(folder, exist_ok=True)
    files = {}
    for state, color in (("", col("#d6dde6")), ("_off", col("#4d555e"))):
        for name, points in (("up", "1,7 5,2 9,7"), ("down", "1,3 5,8 9,3")):
            path = os.path.join(folder, f"{name}_{color[1:]}.svg")
            with open(path, "w", encoding="utf-8") as f:
                f.write('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
                        f'<polygon points="{points}" fill="{color}"/></svg>')
            files[name + state] = path.replace("\\", "/")
    return files


if __name__ == "__main__":
    use("Açık")
    assert col("#4FE3C1") == "#00796b" and col("#2ee66b") == "#2ee66b"
    assert css("color:#8a96a3; background:#161a1f") == "color:#5f6b77; background:#f3f4f6"
    use("yok")
    assert current == "Koyu" and css("#8a96a3") == "#8a96a3"
    print("OK tema")
