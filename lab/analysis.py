# Rezonans bulma, kayıtlı TXT dosyalarını okuma ve seri özeti (GUI'den bağımsız, saf numpy).

import json
import os

import numpy as np

from lab.config import label
from lab.gecmis import SIDE_DIR


def resonance_signal(values, fmt):
    """Trace'i, rezonansın tepe ya da çukur olarak göründüğü lineer bir büyüklüğe çevirir."""
    if isinstance(values, dict):                       # POL: real/imag
        return np.hypot(values["real"], values["imag"]) ** 2
    values = np.asarray(values, dtype=float)
    if fmt == "MLOG":
        return 10 ** (values / 10)                     # dB -> lineer güç
    if fmt == "MLIN":
        return values ** 2
    return values


def find_resonance(freq_hz, values, fmt="MLOG", mode="auto"):
    """Tek bir rezonansın merkezini ve yarı-yükseklik genişliğini bulur.

    mode: 'dip' | 'peak' | 'auto' (baz çizgiden (medyan) en çok sapan uç seçilir).
    Döndürür: {'f0', 'fwhm', 'q', 'depth', 'kind'} ya da bulunamazsa None.
    ponytail: tek rezonans + medyan baz çizgisi varsayımı; çoklu mod/eğimli arka plan için fit gerekir.
    """
    f = np.asarray(freq_hz, dtype=float)
    y = resonance_signal(values, fmt)
    ok = np.isfinite(y)
    if ok.sum() < 5:
        return None
    f, y = f[ok], y[ok]
    base = float(np.median(y))
    if mode == "auto":
        mode = "dip" if base - y.min() >= y.max() - base else "peak"
    s = (base - y) if mode == "dip" else (y - base)    # rezonans pozitif tepe olsun
    i0 = int(np.argmax(s))
    height = s[i0]
    if height <= 0:
        return None
    half = height / 2

    def crossing(direction):
        i = i0
        while 0 < i < len(s) - 1 and s[i] > half:
            i += direction
        if s[i] > half:
            return None                                 # kenara kadar yarı yüksekliğin üstünde
        j = i - direction                               # s[j] > half >= s[i]: lineer interpolasyon
        return f[i] + (f[j] - f[i]) * (half - s[i]) / (s[j] - s[i])

    left, right = crossing(-1), crossing(+1)
    # Tepe noktasını parabolle iyileştir (nokta aralığından daha hassas f0)
    f0 = f[i0]
    if 0 < i0 < len(s) - 1:
        a, b, c = s[i0 - 1], s[i0], s[i0 + 1]
        denom = a - 2 * b + c
        if denom != 0:
            f0 = f[i0] + 0.5 * (a - c) / denom * (f[i0 + 1] - f[i0])
    fwhm = (right - left) if left is not None and right is not None else np.nan
    return {"f0": float(f0), "fwhm": float(fwhm), "q": float(f0 / fwhm) if fwhm > 0 else np.nan,
            "depth": float(height / abs(base)) if base else np.nan, "kind": mode}


# ------------------------------------------------------------------
# Kayıtlı TXT
# ------------------------------------------------------------------

def read_txt(path):
    """Ölçüm TXT'sini okur. Döndürür: (kolon_adları, veri[n_satır, n_kolon])."""
    with open(path, encoding="utf-8") as f:
        header = f.readline().split()
    data = np.loadtxt(path, skiprows=1, ndmin=2)
    if data.shape[1] != len(header):
        raise ValueError(f"Kolon sayısı başlıkla uyuşmuyor: {data.shape[1]} vs {len(header)}")
    return header, data


def split_points(header, data):
    """Satırları ölçüm noktalarına böler (Freq_GHz her yeni sweep'te başa döner).

    Döndürür: (sabit_kolonlar, trace_kolonları, [ {kolon: değer (nokta ortalaması)}, freq_hz, {trace: dizi|POL} ])
    """
    fi = header.index("Freq_GHz")
    fixed = header[:fi]
    trace_cols = header[fi + 1:]
    if len(data) == 0:
        return fixed, [], []
    starts = [0] + [i + 1 for i in np.flatnonzero(np.diff(data[:, fi]) < 0)] + [len(data)]
    points, traces = [], {}
    for a, b in zip(starts[:-1], starts[1:]):
        block = data[a:b]
        traces = {}
        for k, col in enumerate(trace_cols):
            values = block[:, fi + 1 + k]
            if col.endswith("_REAL") or col.endswith("_IMAG"):
                name = col[:-5]
                traces.setdefault(name, {})["real" if col.endswith("_REAL") else "imag"] = values
            else:
                traces[col.rsplit("_", 1)[0]] = values
        points.append(({c: float(block[:, j].mean()) for j, c in enumerate(fixed)},
                       block[:, fi] * 1e9, traces))
    return fixed, list(traces), points


def default_x(fixed, spread):
    """Sweep değişkenini tahmin eder. Önce komut edilen hedef kolonlar (gürültüsüz), yoksa ölçülen
    alanlardan en çok değişen (Bx/By/Bz'deki ~0.1 Oe gürültü taranan eksenin yanında küçük kalır)."""
    groups = [
        [c for c in fixed if "Target" in c or "Requested" in c],
        [c for c in ("Bx_Oe", "By_Oe", "Bz_Oe") if c in fixed],
        list(fixed),
    ]
    for cols in groups:
        varying = [c for c in cols if spread.get(c, 0) > 1e-9]
        if varying:
            return max(varying, key=lambda c: spread[c])
    return fixed[0] if fixed else "nokta #"


# ------------------------------------------------------------------
# Serbest grafik (Veri sekmesi): dosyanın kolonlarından harita ve tek kesit çizgi
# ------------------------------------------------------------------

def map_grid(x, y, z, n):
    """Kolonları haritaya dizer; n = bir taramadaki satır sayısı. Döndürür: sıralı x, sıralı y, Z[y sırası, x sırası]."""
    m = z.size // n
    if n < 2 or m < 2:
        raise ValueError("Harita için dosyada birden fazla tarama olmalı.")
    if np.ptp(x[:n]) == 0 and np.ptp(y[:n]) > 0:
        slow, fast, swap = x, y, False
    elif np.ptp(y[:n]) == 0 and np.ptp(x[:n]) > 0:
        slow, fast, swap = y, x, True
    else:
        raise ValueError("Harita için eksenlerden biri tarama içinde sabit, diğeri değişken olmalı.")
    if not np.allclose(fast[:n], fast[n:2 * n]):
        raise ValueError("Bu eksen taramalar arasında tekrar etmiyor; harita olmaz, 'Çizgi' modunu dene.")
    slow_v, fast_v = slow[:m * n:n], fast[:n]
    a, b = np.argsort(slow_v, kind="stable"), np.argsort(fast_v, kind="stable")     # alan aşağı da taranmış olabilir
    Z = z[:m * n].reshape(m, n)[a][:, b]
    return (fast_v[b], slow_v[a], Z) if swap else (slow_v[a], fast_v[b], Z.T)


def line_slice(x, y, n, i):
    """Tek çizgi: bütün bir tarama ya da (eksen tarama içinde sabitse) her taramanın aynı frekans noktası.
    Döndürür: (dilim, kesit sayısı)."""
    if n < 2:
        return slice(None), 1
    if np.ptp(x[:n]) == 0 or np.ptp(y[:n]) == 0:
        return slice(min(i, n - 1), x.size - x.size % n, n), n
    count = x.size // n
    i = min(i, count - 1)
    return slice(i * n, (i + 1) * n), count


def uniform_axis(values, Z, axis, limit=2000):
    """Görüntü düzgün ızgara ister: düzensiz aralıklı eksende her hücre en yakın ölçümü gösterir.
    ponytail: üst üste binen değerlerde (gidiş-dönüş) ilki görünür; ayrı görmek için 'Çizgi' modu."""
    steps = np.diff(values)
    steps = steps[steps > 0]
    if steps.size == 0 or (steps.size == len(values) - 1 and np.allclose(steps, steps.min(), rtol=1e-3)):
        return values, Z
    n = min(int(round((values[-1] - values[0]) / steps.min())) + 1, limit)
    grid = np.linspace(values[0], values[-1], n)
    return grid, np.take(Z, np.abs(values[None, :] - grid[:, None]).argmin(axis=1), axis=axis)


# ------------------------------------------------------------------
# Seri özeti: "Seri üret" ile üretilen ölçümlerin rezonanslarını tek grafikte toplar
# ------------------------------------------------------------------

def find_series(folder):
    """Klasördeki seriler (_config.json'lardan): {seri_adı: [(sıra, veri_yolu, ayarlar)]}, sıraya göre."""
    found = {}
    configs = [(folder, n) for n in os.listdir(folder)] if os.path.isdir(folder) else []
    side = os.path.join(folder, SIDE_DIR)
    configs += [(side, n) for n in os.listdir(side)] if os.path.isdir(side) else []
    for where, name in sorted(configs, key=lambda c: c[1]):
        if not name.endswith("_config.json"):
            continue
        try:
            with open(os.path.join(where, name), encoding="utf-8") as f:
                cfg = json.load(f)
            series = cfg.get("series")
            data = os.path.join(folder, os.path.basename(str(cfg.get("data_file") or "")))
            if isinstance(series, str) and series and os.path.isfile(data):    # klasör taşınsa da bulunur
                found.setdefault(series, []).append((int(cfg.get("series_index") or 0), data, cfg))
        except Exception:
            continue                       # bozuk/eski json: seriye katma
    for entries in found.values():
        entries.sort(key=lambda e: e[0])
    return found


def format_value(value):
    return f"{value:g}" if isinstance(value, (int, float)) else str(value)


def series_label(cfg):
    """'Hedef sıcaklık=3, RF güç=-20': seride değişen ayarlar."""
    return ", ".join(f"{label(p)}={format_value(cfg.get(p))}" for p in cfg.get("series_params") or []) \
        or cfg.get("_label") or f"#{cfg.get('series_index')}"      # _label: Geçmiş → Karşılaştır


def series_curves(entries, trace=None, mode="auto"):
    """Her ölçüm dosyası için rezonans eğrisi (dosyanın kendi sweep değişkenine karşı).

    Döndürür: [{'index','label','params','path','trace','x_label','x','f0','fwhm','q'} ya da {..., 'error'}]
    trace yoksa ya da dosyada yoksa ilk MLOG trace (yoksa ilk trace) kullanılır.
    """
    curves = []
    for index, path, cfg in entries:
        curve = {"index": index, "label": series_label(cfg), "path": path,
                 "params": {p: cfg.get(p) for p in cfg.get("series_params") or []}}
        try:
            fixed, names, points = split_points(*read_txt(path))
            if not points:
                raise ValueError("dosyada ölçüm noktası yok")
            name = trace if trace in names else next((n for n in names if n.endswith("_MLOG")), names[0])
            spread = {c: float(np.ptp([p[0][c] for p in points])) for c in fixed}
            x_col = default_x(fixed, spread)
            rows = []
            for i, (values, freq, traces) in enumerate(points, start=1):
                r = find_resonance(freq, traces[name], name.rsplit("_", 1)[-1], mode)
                if r is not None:
                    rows.append((float(i) if x_col == "nokta #" else values[x_col], r["f0"], r["fwhm"], r["q"]))
            table = np.array(rows, dtype=float).reshape(-1, 4)
            table = table[np.argsort(table[:, 0], kind="stable")]     # adaptive ince noktalar sırasız gelir
            curve.update(trace=name, x_label=x_col, x=table[:, 0], f0=table[:, 1], fwhm=table[:, 2], q=table[:, 3])
        except Exception as error:
            curve["error"] = str(error)
        curves.append(curve)
    return curves


def write_series_csv(path, curves):
    """Uzun biçim: sıra, değişen ayarlar, x, f0, FWHM, Q (her rezonans bir satır)."""
    good = [c for c in curves if "error" not in c]
    params = list(good[0]["params"]) if good else []
    x_label = good[0]["x_label"] if good else "x"
    with open(path, "w", encoding="utf-8") as f:
        f.write(",".join(["sira", *params, x_label, "f0_Hz", "FWHM_Hz", "Q"]) + "\n")
        for c in good:
            fixed = [str(c["index"])] + [format_value(c["params"].get(p)) for p in params]
            for row in zip(c["x"], c["f0"], c["fwhm"], c["q"]):
                f.write(",".join(fixed + [f"{v:.10g}" for v in row]) + "\n")
