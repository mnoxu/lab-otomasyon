# Deney motorları (notebook CELL 3 + CELL 6). Her ölçüm noktasından sonra veri TXT'ye yazılır.
# STOP event'i set edilirse bekleme döngüleri Aborted fırlatır; finally blokları mıknatısı sıfırlar, RF'yi kapatır.

import copy
import os
import re
import time
import threading
from datetime import datetime

import numpy as np

from .attodry import (AXIS_TO_ID, START_FUNC, HW_AXIS_MAX_OE, HW_VECTOR_MAX_OE, RAMP_OE_PER_S, QUENCH_K,
                      MAGNET_TRIP_K, FIELD_RAMP_MAX_OE_S)
from .vna import TRACE_DEFINITIONS, TRACE_FORMAT_INFO, scpi_string, validate_traces
from .analysis import find_resonance
from .gecmis import read_result, side_path

STOP = threading.Event()
PAUSE = threading.Event()      # set: mevcut nokta bitince bekle (mıknatıs/sıcaklık yerinde kalır)

# Durum makinesi adımları (GUI'de ışıklı şerit)
STEPS = ["Hazırlık", "Sıcaklık", "Alan", "Güç", "Oturma", "VNA", "Kayıt", "Duraklatıldı", "Güvenli kapanış"]


# Ortak güvenlik denetimi (Experiment.guard): rampa, bekleme, duraklama ve ölçüm dahil bütün akışlarda çalışır.
# Tepki süresi üst sınırı: GUARD_PERIOD_S + bir bekleme dilimi (0.5 s) + bir rampa adımı (RAMP_STEP_S) + durum cevabı.
# Durum gelmezse snap() en geç 3 x 12 s sonra hata verir; o sürede yeni komut da gitmez. VNA sweep'i bölünemez:
# sweep sırasında denetim yok, sweep'ten hemen önce ve hemen sonra var.
GUARD_PERIOD_S = 2.0
STATUS_MAX_AGE_S = 15.0        # bundan eski attoDRY durumu güvenlik kararında kullanılmaz
TARGET_MATCH_OE = 0.5          # mıknatıstaki hedef bizim gönderdiğimizden bu kadar farklıysa dışarıdan değişmiştir
TARGET_GRACE_S = 2.0           # kendi komutumuzdan sonra cevabın yerine oturması için (bkz. verify_targets)
TEMP_MIN_K, TEMP_MAX_K = 1.3, 300.0


class Aborted(Exception):
    pass


class SafeStateError(RuntimeError):
    """Güvenli kapanış doğrulanamadı (RF kapatılamadı ya da alan sıfıra inmedi). İş başarılı sayılmaz, kuyruk durur."""


def sleep(seconds):
    if STOP.wait(max(0.0, seconds)):
        raise Aborted("Kullanıcı durdurdu (ABORT).")


def format_elapsed(seconds):
    minutes = int(seconds // 60)
    return f"{seconds:.1f} s ({minutes} min {seconds - 60 * minutes:.1f} s)"


# ------------------------------------------------------------------
# Grid / geometri
# ------------------------------------------------------------------

MAX_POINTS = 100000    # ponytail: tek taramada bundan fazlası neredeyse kesin yazım hatası (adım)


def same_point(a, b, step=0.0):
    """Aynı nokta mı? Tolerans adıma ve sayısal hassasiyete bağlı: np.isclose'un büyüklükle artan bağıl toleransı
    yüksek alanda ayrı noktaları birleştirirdi (90000 Oe'de 0.9 Oe)."""
    return abs(a - b) <= 1e-9 * abs(step) + 8 * np.spacing(max(1.0, abs(a), abs(b)))


def build_points(segments):
    """[(start, stop, step), ...] -> nokta listesi; segment sınırındaki tekrarlar atılır."""
    points, previous_step = [], 0.0
    for segment_spec in segments:
        try:
            start, stop, step = (float(v) for v in segment_spec)
        except (TypeError, ValueError):
            raise ValueError(f"Parça (başla, bitir, adım) üçlüsü olmalı: {segment_spec!r}")
        if not all(np.isfinite((start, stop, step))):
            raise ValueError(f"Parçada sayı olmayan değer var: {segment_spec!r}")
        if same_point(start, stop, step):
            segment = [start]
        else:
            if step == 0:
                raise ValueError("Step cannot be zero.")
            if (stop > start and step < 0) or (stop < start and step > 0):
                raise ValueError(f"Wrong step sign for segment ({start}, {stop}, {step})")
            if start + step == start:
                raise ValueError(f"Adım {step:g}, {start:g} yanında sayısal olarak temsil edilemiyor.")
            eps = abs(step) * 1e-9 + 1e-12
            n = int(np.floor((stop - start) / step + eps / abs(step))) + 1
            if n + len(points) > MAX_POINTS:
                raise ValueError(f"Çok fazla nokta ({n}): ({start:g}, {stop:g}, {step:g}): adımı kontrol et.")
            segment = [start + i * step for i in range(n)]
            if same_point(segment[-1], stop, step):
                segment[-1] = stop          # yuvarlama hedefi aşmasın, son hedef tam gitsin
        for value in segment:
            if points and same_point(points[-1], value, max(abs(step), abs(previous_step))):
                continue
            points.append(float(value))
        previous_step = step
    return points


def parse_segments(text):
    """'0,50,1000,100,3000' -> [(0, 1000, 50), (1000, 3000, 100)]: formda başla, sonra (adım, bitir) ikilileri;
    her parça bir öncekinin bittiği yerden başlar. Dönen liste build_points biçiminde (başla, bitir, adım).
    Ayraç virgül / noktalı virgül / boşluk; ondalık NOKTA ile."""
    parts = [p for p in re.split(r"[,;\s]+", str(text).strip()) if p]
    if len(parts) % 2 == 0:
        raise ValueError(f"başla, adım, bitir, adım, bitir, … yaz (ör. 0,50,1000,100,3000): sayı adedi tek olmalı, "
                         f"{len(parts)} sayı var")
    try:
        values = [float(p) for p in parts]
    except ValueError:
        raise ValueError(f"sayı olmayan değer var: {text!r} (ondalık için nokta kullan: 0.5)")
    if not all(np.isfinite(values)):
        raise ValueError(f"sayı olmayan değer var: {text!r}")
    values = [int(v) if v == int(v) else v for v in values]
    if len(values) == 1:          # tek nokta
        return [(values[0], values[0], 0)]
    segments = [(values[i - 1], values[i + 1], values[i]) for i in range(1, len(values), 2)]
    build_points(segments)        # sıfır adım, ters işaretli adım, çok fazla nokta
    return segments


def format_segments(segments):
    """[(0, 1000, 50), (1000, 3000, 100)] -> '0, 50,1000, 100,3000' (formda: başla, adım, bitir, …).
    Arada boşluk olan eski kayıtlar (0→100, sonra 200→300) tek adımlık bir atlamayla yazılır: aynı noktalar."""
    out, prev = [], None
    for a, b, step in segments:
        a, b, step = float(a), float(b), float(step)
        if prev is None:
            out.append(f"{a:g}")
        elif not same_point(a, prev, step):
            out.append(f"{a - prev:g},{a:g}")
        if not same_point(a, b, step):
            out.append(f"{step:g},{b:g}")
        prev = b
    return ", ".join(out)


def spherical_to_cartesian_oe(b, theta_deg, phi_deg):
    theta, phi = np.deg2rad(theta_deg), np.deg2rad(phi_deg)
    values = [b * np.sin(theta) * np.cos(phi), b * np.sin(theta) * np.sin(phi), b * np.cos(theta)]
    return tuple(0.0 if abs(v) < 1e-12 else float(v) for v in values)


def cartesian_to_spherical_oe(bx, by, bz):
    b = float(np.sqrt(bx ** 2 + by ** 2 + bz ** 2))
    if b <= 1e-15:
        return 0.0, float("nan"), float("nan")
    theta = float(np.rad2deg(np.arccos(np.clip(bz / b, -1.0, 1.0))))
    phi = float(np.rad2deg(np.arctan2(by, bx)) % 360.0)
    return b, theta, phi


# ------------------------------------------------------------------
# TXT
# ------------------------------------------------------------------

def trace_columns(traces):
    cols = []
    for name in traces:
        fmt = TRACE_DEFINITIONS[name][1]
        if fmt == "POL":
            labels = [("real", f"{name}_REAL"), ("imag", f"{name}_IMAG")]
        else:
            labels = [(None, f"{name}_{TRACE_FORMAT_INFO[fmt]['column_suffix']}")]
        cols += [(name, comp, label, max(22, len(label) + 2)) for comp, label in labels]
    return cols


class Table:
    """Notebook'lardaki hizalı TXT formatı. fixed: [(kolon, genişlik, format)], son kolon Freq_GHz."""

    def __init__(self, path, fixed, traces, align="<", append=False):
        """append=True: kaldığı yerden devam; dosya var olmalı, kolonları aynı olmalı, sonuna eklenir."""
        if os.path.exists(path) and not append:
            raise FileExistsError(f"Data file already exists: {path}")
        if append and not os.path.exists(path):
            raise FileNotFoundError(f"Devam edilecek veri dosyası yok: {path}")
        self.path, self.fixed, self.align, self.append_mode = path, fixed, align, append
        self.trace_cols = trace_columns(traces)

    def create(self):
        parts = [f"{name:{self.align}{w}}" for name, w, _ in self.fixed]
        parts += [f"{label:{self.align}{w}}" for _, _, label, w in self.trace_cols]
        header = " ".join(parts).rstrip() + "\n"
        if self.append_mode:
            with open(self.path, encoding="utf-8", newline="") as f:
                if f.readline() != header:
                    raise RuntimeError(f"{self.path}: kolonlar bu ayarlarla uyuşmuyor (trace'ler farklı?). "
                                       "Devam edilmedi, dosyaya dokunulmadı.")
            print("Data file continued:", self.path)
            return
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "x", encoding="utf-8", newline="") as f:
            f.write(header)
        print("Data file created:", self.path)

    def append(self, fixed_values, frequency_hz, data):
        n = len(frequency_hz)
        for name, comp, _, _ in self.trace_cols:
            if len(data[name] if comp is None else data[name][comp]) != n:
                raise RuntimeError(f"{name}: trace length mismatch.")
        with open(self.path, "a", encoding="utf-8", newline="") as f:
            for i in range(n):
                values = list(fixed_values) + [frequency_hz[i] / 1e9]
                row = [f"{float(v):>{w}{fmt}}" for v, (_, w, fmt) in zip(values, self.fixed)]
                for name, comp, _, w in self.trace_cols:
                    v = data[name][i] if comp is None else data[name][comp][i]
                    row.append(f"{float(v):>{w}.9e}")
                f.write(" ".join(row) + "\n")
            f.flush()
            os.fsync(f.fileno())
        print(f">>> SAVED NOW ✅ | {n} rows")


def scan_data(path, points):
    """Devam edilecek dosyayı baştan sona doğrular. Sweep uzunluğu dosyadan tahmin edilmez, ayardan (points) gelir:
    her blok tam points satır, her satır tam kolon, frekans ekseni bloklar arasında aynı olmalı.
    Döndürür: (kolonlar, [her noktanın ilk satırı], (ilk, son) frekans ya da None). Dosyaya yazmaz; uyumsuzsa RuntimeError."""
    with open(path, "rb") as f:
        header = f.readline().split()
        if b"Freq_GHz" not in header:
            raise RuntimeError(f"{path}: başlıkta Freq_GHz yok. Devam edilmedi.")
        col = header.index(b"Freq_GHz")
        axis, heads, rows = [], [], 0
        for number, line in enumerate(f, start=2):
            tokens = line.split()
            if not line.endswith(b"\n") or len(tokens) != len(header):
                raise RuntimeError(f"{path}: {number}. satır yarım yazılmış ({len(tokens)}/{len(header)} kolon). "
                                   "Devam edilmedi; dosyaya elle bak.")
            where = rows % points
            if rows < points:
                axis.append(tokens[col])
            elif tokens[col] != axis[where]:
                raise RuntimeError(f"{path}: {number}. satırın frekansı ilk taramayla aynı değil (nokta başına {points} "
                                   "satır bekleniyordu). Devam edilmedi.")
            if where == 0:
                heads.append([t.decode("ascii", "replace") for t in tokens])
            rows += 1
    if rows % points:
        raise RuntimeError(f"{path}: son nokta yarım yazılmış ({rows} satır, nokta başına {points}). "
                           "Devam edilmedi; dosyaya elle bak.")
    names = [t.decode("ascii", "replace") for t in header]
    return names, heads, (float(axis[0]), float(axis[-1])) if axis else None


def done_points(path, points):
    """Kaldığı yerden devam: dosyada tam yazılmış ve doğrulanmış nokta sayısı."""
    return len(scan_data(path, points)[1])


# ------------------------------------------------------------------
# Adaptive alan taraması (SENTEZ / GTU QLab'deki coarse -> fine fikri)
# ------------------------------------------------------------------

# ponytail: eşikler SENTEZ'den (1.5 MHz / 100 Oe); numuneye göre ayarlanabilir kalibrasyon düğmeleri
ADAPT_DF_MHZ_PER_100OE = 1.5     # komşu iki kaba noktada f0 bu hızdan fazla kayıyorsa ara sıklaştırılır
ADAPT_DEPTH_CHANGE = 0.3         # ya da rezonans derinliği oransal olarak bu kadar değişiyorsa


def adaptive_points(found, fine_step):
    """found: [(hedef_Oe, rezonans | None)] kaba tarama sırasıyla.
    Rezonansın hızlı kaydığı, derinliğinin değiştiği ya da ortaya çıkıp kaybolduğu komşu aralıklara
    fine_step adımla yeni hedefler döndürür (kaba noktalar hariç). İkisinde de rezonans yoksa o aralık atlanır.
    Sıra: mıknatıs son kaba noktada olduğundan, ona yakın uçtan başlar (gereksiz rampa olmasın)."""
    if fine_step <= 0 or len(found) < 2:
        return []
    coarse = [b for b, _ in found]
    new = []
    for (b0, r0), (b1, r1) in zip(found, found[1:]):
        db = abs(b1 - b0)
        if db <= fine_step + 1e-9 or (r0 is None and r1 is None):
            continue
        if r0 is None or r1 is None:
            refine = True
        else:
            shift = abs(r1["f0"] - r0["f0"]) / 1e6 * 100.0 / db
            d0, d1 = r0["depth"], r1["depth"]
            depth = np.isfinite(d0) and np.isfinite(d1) and abs(d1 - d0) > ADAPT_DEPTH_CHANGE * max(d0, d1)
            refine = shift >= ADAPT_DF_MHZ_PER_100OE or bool(depth)
        if refine:
            lo, hi = sorted((b0, b1))
            for v in build_points([(lo, hi, fine_step)]):
                if not any(same_point(v, x, fine_step) for x in coarse + new):
                    new.append(v)
    new.sort()
    if new and abs(coarse[-1] - new[-1]) < abs(coarse[-1] - new[0]):
        new.reverse()
    return new


# ------------------------------------------------------------------
# Deney
# ------------------------------------------------------------------

# ------------------------------------------------------------------
# Mıknatıs sınırları: preflight, set_axis, vector_sweep ve manuel alan HEPSİ check_target'ı kullanır.
# ------------------------------------------------------------------

MULTI_AXIS_OE = 0.5        # bundan büyük alan 'sıfırdan farklı' sayılır (vektör kuralı için)


def axis_limit(cfg, axis):
    """Etkin eksen sınırı: donanım sınırı, kullanıcı daha küçüğünü verdiyse o. None / eksik eksen = donanım."""
    user = (cfg.axis_hard_limit_oe or {}).get(axis)
    return HW_AXIS_MAX_OE[axis] if user is None else min(float(user), HW_AXIS_MAX_OE[axis])


def vector_limit(cfg):
    """Etkin toplam |B| sınırı (sadece birden fazla eksen sıfırdan farklıyken uygulanır)."""
    user = cfg.total_field_limit_oe
    return HW_VECTOR_MAX_OE if user is None else min(float(user), HW_VECTOR_MAX_OE)


def check_limits(cfg):
    """Kullanıcının sınır ayarları donanım sınırlarını aşamaz (aşarsa ayar hatalı demektir)."""
    limits = cfg.axis_hard_limit_oe if cfg.axis_hard_limit_oe is not None else {}
    if not isinstance(limits, dict) or set(limits) - set("XYZ"):
        raise ValueError("Eksen sınırları {'X': ..., 'Y': ..., 'Z': ...} biçiminde olmalı.")
    for axis, value in limits.items():
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value) or value < 0:
            raise ValueError(f"Eksen sınırı {axis}: {value!r} geçersiz (0 ya da pozitif sayı, ya da None).")
        if value > HW_AXIS_MAX_OE[axis]:
            raise ValueError(f"Eksen sınırı {axis} = {value:g} Oe, donanım sınırından ({HW_AXIS_MAX_OE[axis]:g} Oe) "
                             "büyük olamaz. Boş (None) bırakırsan donanım sınırı geçerli olur.")
    total = cfg.total_field_limit_oe
    if total is not None and total > HW_VECTOR_MAX_OE:
        raise ValueError(f"Toplam |B| sınırı {total:g} Oe, donanımın vektör sınırından ({HW_VECTOR_MAX_OE:g} Oe = 1 T) "
                         "büyük olamaz. (Z tek başına 9 T'ye çıkabilir; bu sınır sadece vektör alanda uygulanır.)")
    if cfg.magnet_temp_max_k is not None and cfg.magnet_temp_max_k >= QUENCH_K:
        raise ValueError(f"Mıknatıs maks. sıcaklık {cfg.magnet_temp_max_k:g} K, quench sıcaklığından ({QUENCH_K:g} K) "
                         "küçük olmalı.")


def check_target(cfg, xyz):
    """Bir (Bx, By, Bz) hedefi (Oe) güvenli mi? Değilse hangi kuralın aşıldığını söyleyen ValueError.
    - Her eksen: |v| <= donanım sınırı ve kullanıcının eksen sınırı.
    - Birden fazla eksen sıfırdan farklıysa: |B| <= 1 T ve kullanıcının Toplam |B| sınırı.
    - Tek eksenli hedefe Toplam |B| sınırı UYGULANMAZ (Z tek başına 9 T'ye çıkabilir)."""
    if not all(np.isfinite(v) for v in xyz):      # NaN her karşılaştırmada False döner: sınırları sessizce geçerdi
        raise ValueError(f"Alan hedefi sayı olmalı: {xyz}")
    for axis, v in zip("XYZ", xyz):
        limit = axis_limit(cfg, axis)
        if abs(v) > limit + 1e-9:
            who = "donanım" if limit == HW_AXIS_MAX_OE[axis] else "kullanıcı"
            raise ValueError(f"{axis} = {v:.3f} Oe, {axis} ekseni sınırını ({limit:g} Oe, {who}) aşıyor.")
    if sum(abs(v) > MULTI_AXIS_OE for v in xyz) > 1:
        b = float(np.sqrt(sum(v * v for v in xyz)))
        limit = vector_limit(cfg)
        if b > limit + 1e-9:
            who = "donanım: vektör alan en fazla 1 T" if limit == HW_VECTOR_MAX_OE else "kullanıcı: Toplam |B| sınırı"
            raise ValueError(f"Vektör hedef (Bx, By, Bz) = ({xyz[0]:.1f}, {xyz[1]:.1f}, {xyz[2]:.1f}) Oe: "
                             f"|B| = {b:.1f} Oe, birden fazla eksen açıkken sınır {limit:g} Oe ({who}).")


RAMP_STEP_S = 0.5      # programın rampası: ara hedef bu sıklıkla gönderilir (40 Oe/s'de 20 Oe'lik adımlar)


def field_rate(cfg):
    """Alan rampa hızı (Oe/s): ayardaki değer, donanım üst sınırını (40) asla geçmez."""
    rate = float(cfg.field_ramp_oe_s)
    if not np.isfinite(rate) or rate <= 0:
        raise ValueError(f"Alan rampa hızı {cfg.field_ramp_oe_s!r} Oe/s geçersiz: 0'dan büyük olmalı.")
    return min(rate, FIELD_RAMP_MAX_OE_S)


def ramp_timeout_s(cfg, start_oe, target_oe):
    """Alanın hedefe oturması için en uzun süre: zaman aşımı + rampa süresi x 1.5."""
    return cfg.field_timeout_s + abs(float(target_oe) - float(start_oe)) / RAMP_OE_PER_S * 1.5


class Experiment:

    def __init__(self, cfg, atto, vna, on_point=None, on_step=None):
        self.cfg, self.atto, self.vna = cfg, atto, vna
        self.on_point = on_point or (lambda info: None)
        self.on_step = on_step or (lambda name, detail: None)
        self.closing = False           # cleanup() içindeyken bütün adımlar "Güvenli kapanış" görünür
        self.field_targets = None      # mıknatısa gönderilen son hedefler (vektör kuralı için), ilk kullanımda okunur
        self.sent_at = {}              # eksen -> son komut zamanı (verify_targets)
        self.field_sent = False        # bu deney mıknatısa komut gönderdi mi (hata / ABORT'ta sıfırlama buna bağlı)
        self.temp_sent = False         # bu deney setpoint yazdı mı (yarıda kalan Temperature'da dönüş buna bağlı)
        self.abort_seen = False        # güvenli kapanış başlarken / sürerken ABORT basıldı (bkz. keep_abort)
        self.problems = []             # güvenli kapanışta başarısız olan adımlar
        self.guard_at = 0.0            # son güvenlik denetimi
        self.baseline = None           # deney başındaki mıknatıs sıcaklığı (artış sınırı için)
        self.resume_range = None       # kaldığı yerden devam: dosyadaki (ilk, son) frekans, GHz
        self.skip = 0                  # kaldığı yerden devam: ilk bu kadar nokta dosyada var, ölçülmez (komut da gitmez)
        self.append = bool(getattr(cfg, "resume_file", ""))

    def step(self, name, detail=""):
        if self.closing and name != "Güvenli kapanış":
            name, detail = "Güvenli kapanış", f"{name}: {detail}"
        self.on_step(name, detail)

    def checkpoint(self, index, total):
        """Her ölçüm noktasının başında: ABORT kontrolü + PAUSE ise bekle."""
        if STOP.is_set():
            raise Aborted("Kullanıcı durdurdu (ABORT).")
        if PAUSE.is_set():
            print(f">>> DURAKLATILDI (nokta {index}/{total} öncesi). Devam için RESUME.")
            while PAUSE.is_set():
                self.step("Duraklatıldı", f"nokta {index}/{total} öncesi")
                self.wait(0.5)
            print(">>> DEVAM")

    # ---- durum ----

    def checked_status(self):
        """Güncel durum + bütün güvenlik koşulları: bayat veri, cihaz hatası, quench, mıknatıs sıcaklığı."""
        status = self.atto.snap()
        age = time.monotonic() - self.atto.status_time
        if age > STATUS_MAX_AGE_S:
            raise RuntimeError(f"attoDRY durumu {age:.0f} s eski (sınır {STATUS_MAX_AGE_S:g} s). Deney durduruldu.")
        self.atto.assert_healthy(status)
        if str(status.get("IsInQuenchState")).strip().lower() in {"true", "1", "yes"}:
            raise RuntimeError("Atto reports magnet quench state.")
        magnet_T = self.magnet_temp(status)
        self.magnet_guard(magnet_T, float("nan") if self.baseline is None else self.baseline)
        if self.baseline is None:
            self.baseline = magnet_T
        self.guard_at = time.monotonic()
        return status

    def guard(self):
        """Uzun işlemlerin içinden çağrılır: en çok GUARD_PERIOD_S'de bir bütün güvenlik koşullarına bakar, ihlalde
        hata fırlatır (yeni komut gitmez). Güvenli kapanışta çalışmaz: mıknatısı sıfıra indirmek sıcaklık yüksekken de
        gereklidir; kapanışta sadece sıfıra doğru komut gider. True: denetim bu çağrıda yapıldı."""
        if self.closing or time.monotonic() - self.guard_at < GUARD_PERIOD_S:
            return False
        self.checked_status()
        return True

    def wait(self, seconds):
        """Kesilebilir bekleme; uzun sürerse güvenlik denetimi araya girer."""
        end = time.monotonic() + seconds
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return
            sleep(min(0.5, left))
            self.guard()

    @staticmethod
    def sample_temp(status):
        return required_temp(status, "SampleTemperature", "Sample sıcaklığı")

    def check_sample(self, status, target):
        sample_T = self.sample_temp(status)
        error = sample_T - float(target)
        print(f"Sample T = {sample_T:.4f} K | target = {float(target):.4f} K | dT = {error:+.4f} K")
        if abs(error) > self.cfg.temp_tol_k:
            raise RuntimeError(f"Sample temperature outside allowed range: {sample_T:.4f} K "
                               f"vs {float(target):.4f} ± {self.cfg.temp_tol_k:.4f} K")
        return sample_T

    @staticmethod
    def magnet_temp(status):
        return required_temp(status, "MagnetTemperature", "Mıknatıs sıcaklığı")

    def magnet_guard(self, current, baseline):
        c = self.cfg
        if not np.isfinite(current):       # NaN her karşılaştırmada False döner: korumayı sessizce atlardı
            raise RuntimeError(f"Mıknatıs sıcaklığı geçersiz ({current}). Deney durduruldu.")
        if current > MAGNET_TRIP_K:      # ayardan bağımsız son emniyet
            raise RuntimeError(f"Mıknatıs sıcaklığı {current:.3f} K > {MAGNET_TRIP_K:g} K (quench {QUENCH_K:g} K'den "
                               "önce son emniyet). Deney durduruldu.")
        if c.magnet_temp_max_k is not None and current > c.magnet_temp_max_k:
            raise RuntimeError(f"Magnet temperature {current:.3f} K exceeds limit {c.magnet_temp_max_k:.3f} K.")
        if (c.magnet_temp_max_rise_k is not None and not np.isnan(baseline)
                and current - baseline > c.magnet_temp_max_rise_k):
            raise RuntimeError(f"Magnet temperature rose {current - baseline:.3f} K above baseline.")

    def emit(self, **info):
        self.on_point(info)

    # ---- sıcaklık (CELL 3) ----

    def countdown(self, step, label, seconds):
        """Kesilebilir bekleme + GUI'de geri sayım."""
        end = time.monotonic() + seconds
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return
            self.step(step, f"{label}: {left:.0f} s")
            self.wait(min(1.0, left))

    def goto_temperature(self, target):
        c, atto = self.cfg, self.atto
        target = check_temperature(target)
        status = self.checked_status()
        self.step("Sıcaklık", f"setpoint {target:.3f} K yazılıyor")
        print(f"\n>>> SET TEMPERATURE: {target:.3f} K")
        self.temp_sent = True
        atto.write_setpoint(target)
        print(f">>> START TEMPERATURE CONTROL ({START_FUNC})")
        atto.execute(START_FUNC, strict=False)
        self.wait(3)
        heater = self.checked_status()
        if not (heater.get("SampleHeaterPower") or heater.get("SampleHeaterDutyCycle")):
            print("INFO: heater power currently 0. This can be normal if the sample is hotter than the target.")

        print(f">>> WAITING FOR {target:.3f} K ± {c.temp_tol_k:.3f} K ({c.temp_stable_hits} stable hits)")
        start, hits, history = time.monotonic(), 0, []
        command_prev = status.get("CurrentCommandName")
        while True:
            elapsed = time.monotonic() - start
            if elapsed > c.temp_timeout_s:
                raise TimeoutError(f"Temperature could not stabilize within {c.temp_timeout_s / 60:.1f} min.")
            status = self.checked_status()
            T = self.sample_temp(status)
            history.append((elapsed, T))
            rate = ""
            if len(history) >= 3 and history[-1][0] > history[-3][0]:
                rate = f" dT/dt={60 * (history[-1][1] - history[-3][1]) / (history[-1][0] - history[-3][0]):+.3f} K/min"
            hits = hits + 1 if abs(T - target) < c.temp_tol_k else 0
            self.step("Sıcaklık", f"{T:.3f} → {target:.3f} K | lock {hits}/{c.temp_stable_hits}{rate}")
            print(f"[{datetime.now():%H:%M:%S}] t={elapsed:6.0f}s | T={T:8.3f} K | err={T - target:+7.3f} K | "
                  f"lock={hits}/{c.temp_stable_hits}{rate} | P={status.get('SampleHeaterPower')} | "
                  f"cmd={status.get('CurrentCommandName')}[{status.get('CurrentCommandStatus')}]")
            if status.get("CurrentCommandName") != command_prev:
                print("!! Cryostat command changed:", command_prev, "->", status.get("CurrentCommandName"))
                command_prev = status.get("CurrentCommandName")
            if hits >= c.temp_stable_hits:
                print(f">>> TEMPERATURE LOCKED: {T:.3f} K")
                break
            self.wait(c.temp_poll_s)

        if c.temp_thermal_lag_s > 0:
            print(f">>> Thermal equilibration: {c.temp_thermal_lag_s:.0f} s")
            self.countdown("Sıcaklık", "termal denge", c.temp_thermal_lag_s)
        final = self.sample_temp(self.checked_status())
        if abs(final - target) > 5 * c.temp_tol_k:
            raise RuntimeError(f"Temperature drifted after thermal equilibration: {final:.3f} K")
        return final

    def prepare_temperature(self):
        """Field/vector öncesi: CELL 4'teki SET_AND_WAIT / CHECK_ONLY adımı."""
        c = self.cfg
        if c.temperature_mode == "SET_AND_WAIT":
            self.goto_temperature(c.target_temp_k)
        elif c.temperature_mode == "CHECK_ONLY":
            self.step("Sıcaklık", f"kontrol: {c.target_temp_k:.3f} K ± {c.temp_tol_k} K")
            self.check_sample(self.checked_status(), c.target_temp_k)
        else:
            raise ValueError("temperature_mode must be SET_AND_WAIT or CHECK_ONLY")

    # ---- mıknatıs ----

    def current_targets(self):
        """Mıknatıstaki X/Y/Z hedefleri (Oe): bu deneyin gönderdikleri, ilk seferde attoDRY'den okunur.
        Hedef cevabı gelmeyen eksende ölçülen alan kullanılır (hedef ile ölçülen alan farklı kavramlar: sadece yedek)."""
        if self.field_targets is None:
            fresh = self.atto.read_targets_oe()
            targets = {}
            for axis in "XYZ":
                value = fresh[axis] if fresh[axis] is not None else self.atto.read_field_oe(axis)
                if value is None or not np.isfinite(value):
                    raise RuntimeError(f"{axis} ekseninin şu anki alan hedefi okunamadı; vektör sınırı kontrol "
                                       "edilemediği için alan gönderilmedi.")
                targets[axis] = float(value)
            self.field_targets = targets
        return dict(self.field_targets)

    def verify_targets(self, skip=()):
        """Kritik komuttan önce: mıknatıstaki güncel hedefler bizim bildiğimizle aynı mı? Dışarıdan (WebApp, LabVIEW,
        başka bilgisayar) değiştiyse deney durur; sınır kontrolü eski bir birleşimle yapılmaz. Komut göndermez.
        Az önce komut gönderdiğimiz eksen atlanır: cevap henüz eski değeri taşıyabilir. Güvenli kapanışta çalışmaz."""
        if self.closing:
            return
        if self.field_targets is None:
            self.current_targets()
            return
        fresh, now, changed = self.atto.read_targets_oe(), time.monotonic(), []
        for axis in "XYZ":
            known = self.field_targets[axis]
            if axis in skip or now - self.sent_at.get(axis, -1e9) < TARGET_GRACE_S:
                continue
            value = fresh[axis]
            limit = TARGET_MATCH_OE
            if value is None:           # hedef cevabı yok: ölçülen alanla karşılaştır (geç yakalar, ama yakalar)
                value = self.atto.read_field_oe(axis)
                limit = max(10 * self.cfg.field_tol_oe, 5.0)
            if value is None or not np.isfinite(value):
                raise RuntimeError(f"{axis} ekseninin güncel hedefi okunamadı; alan gönderilmedi.")
            if abs(value - known) > limit:
                changed.append(f"{axis}: {known:g} → {value:g} Oe")
        if changed:
            raise RuntimeError("Alan hedefi dışarıdan değişti (" + ", ".join(changed) + "). attoDRY'yi kim kullanıyor? "
                               "Deney durduruldu; durumu kontrol edip yeniden başlat.")

    def send_axis(self, axis, target_oe, log=True, verified=False):
        """Tek eksene hedefi HEMEN gönderir (mıknatıs kendi ~50 Oe/s rampasıyla gider); diğer eksenlerin güncel
        hedefleriyle birlikte check_target'tan geçmeli. Sıfır her zaman serbest (güvenli kapanış engellenmesin).
        verified=True: çağıran (set_xyz) hedefleri az önce doğruladı."""
        target_oe = float(target_oe)
        if target_oe != 0.0:
            if not verified:
                self.verify_targets()
            xyz = self.current_targets()
            xyz[axis] = target_oe
            check_target(self.cfg, tuple(xyz[a] for a in "XYZ"))
        else:
            try:                       # sonraki hedeflerin kontrolü bu sıfırı bilsin (eski okuma kalmasın)
                self.current_targets()
            except Exception as error:
                print("Alan hedefleri okunamadı (sıfırlama yine gönderiliyor):", error)
        self.field_sent = True
        self.atto.set_field_oe(axis, target_oe, log=log)
        if self.field_targets is None or self.field_targets[axis] != target_oe:
            self.sent_at[axis] = time.monotonic()      # aynı değer tekrar gidince (set_xyz'nin son adımı) cevap bayat olamaz
        if self.field_targets is not None:
            self.field_targets[axis] = target_oe

    def set_axis(self, axis, target_oe):
        """Tek ekseni programın rampasıyla değiştirir (diğer eksenler yerinde)."""
        try:
            xyz = self.current_targets()
        except Exception:
            if float(target_oe) != 0.0:
                raise
            self.send_axis(axis, 0.0)      # hedefler okunamıyorsa bile sıfır gitsin
            return
        xyz[axis] = float(target_oe)
        self.set_xyz(tuple(xyz[a] for a in "XYZ"))

    def set_xyz(self, xyz):
        """Üç ekseni birlikte, Alan rampa hızıyla (en çok değişen eksen bu hızda) doğrusal götürür: her
        RAMP_STEP_S'de ara hedef gönderilir. Doğru boyunca |B| uçlardakinden büyük olamaz, yani hedef sınırları
        geçiyorsa ara noktalar da geçer. Her adımda küçülen eksenler önce gönderilir. ABORT her adımda çalışır;
        durunca mıknatıs son ara hedefte kalır. Her adımdan önce güvenlik denetimi çalışır (güvenli kapanış hariç)."""
        self.verify_targets()
        check_target(self.cfg, tuple(xyz))
        old = self.current_targets()
        new = dict(zip("XYZ", (float(v) for v in xyz)))
        rate = field_rate(self.cfg)
        span = max(abs(new[a] - old[a]) for a in "XYZ")
        steps = max(1, int(np.ceil(span / (rate * RAMP_STEP_S) - 1e-9)))
        moving = [a for a in "XYZ" if new[a] != old[a]]
        if steps > 1 and not self.closing:     # yol baştan denetlenir: reddedilecek bir rampa yarım başlamasın
            start, end = np.array([old[a] for a in "XYZ"]), np.array([new[a] for a in "XYZ"])
            path = start + (end - start) * (np.arange(1, steps)[:, None] / steps)
            over = ((np.abs(path) > MULTI_AXIS_OE).sum(axis=1) > 1) & (np.linalg.norm(path, axis=1) > vector_limit(self.cfg) + 1e-9)
            if over.any():
                check_target(self.cfg, tuple(float(v) for v in path[over.argmax()]))
        if steps > 1:
            print(f">>> RAMP {', '.join(f'{a} {old[a]:+.1f} -> {new[a]:+.1f}' for a in moving)} Oe "
                  f"@ {rate:g} Oe/s ({steps} adım)")
        for i in range(1, steps + 1):
            if i > 1:
                sleep(RAMP_STEP_S)      # ABORT: Aborted (güvenli kapanışta ikinci ABORT: sıfır doğrudan gider)
            if self.guard() and i > 1:  # rampa sürerken biri öteki eksenlere dokunduysa
                self.verify_targets(skip=moving)
            last = i == steps
            point = new if last else {a: old[a] + (new[a] - old[a]) * i / steps for a in "XYZ"}
            prev = self.current_targets()
            for axis in sorted("XYZ", key=lambda a: abs(point[a]) >= abs(prev[a])):
                if last or point[axis] != prev[axis]:      # son adımda üç eksen de (eski davranış) gönderilir
                    self.send_axis(axis, point[axis], log=last, verified=True)
            if steps > 1:
                self.step("Alan", f"rampa {rate:g} Oe/s | " + ", ".join(f"{a} {point[a]:+.0f} → {new[a]:+.0f}"
                                                                        for a in moving)
                          + f" Oe | ~{format_duration((steps - i) * RAMP_STEP_S)} kaldı")

    def wait_axis_stable(self, axis, target_oe):
        """Alan hedefe oturana kadar bekler. Süre sınırı = zaman aşımı + rampa süresi x 1.5 (9 T -> 0 ~ 40 dk).
        Beklerken (güvenli kapanış dışında) mıknatıs sıcaklığına da bakar: rampa uzun sürebilir."""
        c = self.cfg
        hits, start, limit = 0, time.monotonic(), c.field_timeout_s
        first, ramp_from = True, None
        while True:
            if time.monotonic() - start > limit:
                raise TimeoutError(f"{axis} alanı {limit:.0f} s içinde {target_oe:g} Oe hedefine oturmadı "
                                   f"(rampa ~{RAMP_OE_PER_S:g} Oe/s).")
            self.guard()
            actual = self.atto.read_field_oe(axis)
            if actual is None or not np.isfinite(actual):
                print(f"{axis}: field read timeout")
                self.wait(c.field_poll_s)
                continue
            if first:
                first, limit, ramp_from = False, ramp_timeout_s(c, actual, target_oe), actual
            error = actual - target_oe
            hits = hits + 1 if abs(error) <= c.field_tol_oe else 0
            if abs(error) > max(10 * c.field_tol_oe, 5.0):          # rampa sürüyor: ilerleme + kalan süre
                done = 1 - abs(error) / max(abs(ramp_from - target_oe), abs(error))
                bar = "▓" * round(10 * done) + "░" * (10 - round(10 * done))
                self.step("Alan", f"{axis} {actual:+.0f} → {target_oe:+.0f} Oe | rampa {bar} %{100 * done:.0f} "
                                  f"| ~{format_duration(abs(error) / RAMP_OE_PER_S)} kaldı")
            else:
                self.step("Alan", f"{axis} {actual:+.2f} → {target_oe:+.2f} Oe | stable {hits}/{c.field_stable_hits}")
            print(f"{axis} = {actual:+10.3f} Oe | target = {target_oe:+10.3f} Oe | err = {error:+8.3f} Oe | "
                  f"stable {hits}/{c.field_stable_hits}")
            if hits >= c.field_stable_hits:
                print(f">>> {axis} FIELD READY ✅")
                return actual
            self.wait(c.field_poll_s)

    def check_field(self, actual, target):
        """Ölçümden hemen önce: okunan alan hedefe yakın mı? Dışarıdan müdahale ya da kayma varsa durdurur."""
        limit = max(10 * self.cfg.field_tol_oe, 5.0)
        for axis, a, t in zip("XYZ", actual, target):
            if abs(a - t) > limit:
                raise RuntimeError(f"{axis} alanı {a:+.2f} Oe, hedef {t:+.2f} Oe (fark > {limit:g} Oe). "
                                   "attoDRY'den biri alanı mı değiştirdi? Ölçüm yapılmadı.")

    def read_xyz(self):
        values = [self.atto.read_field_oe(a) for a in ("X", "Y", "Z")]
        if any(v is None or not np.isfinite(v) for v in values):    # NaN alan check_field'dan geçerdi
            raise RuntimeError(f"Could not read all X/Y/Z magnetic fields: {values}")
        return tuple(float(v) for v in values)

    def cleanup(self, label, fn, required=True):
        """Güvenli kapanış adımı: STOP'u temizleyip dener; hata olursa uyarır ve sıradaki adıma geçer. required=True ise
        başarısızlık self.problems'a yazılır (iş başarılı sayılmaz). True: adım başarılı."""
        if STOP.is_set():
            self.abort_seen = True      # adım çalışsın diye temizlenir; istek kaybolmasın (keep_abort)
        STOP.clear()
        previous, self.closing = self.closing, True
        try:
            fn()
            return True
        except Exception as error:
            print(f"WARNING: {label} failed: {error}")
            print("CHECK ATTODRY / VNA MANUALLY.")
            if required:
                self.problems.append(f"{label}: {error}")
            return False
        finally:
            self.closing = previous

    def keep_abort(self):
        """Normal biten işin güvenli kapanışı sırasında basılan ABORT'u geri koyar: kapanış adımları STOP'u temizlediği
        için istek kayboluyor, kuyruk sonraki işe geçiyordu. İş bittikten sonra çağrılır; kuyruk STOP'u görüp durur."""
        if self.abort_seen:
            STOP.set()

    def return_temperature(self):
        """Temperature taraması yarıda kaldı (hata / ABORT): numune tarama sıcaklığında ısıtılmaya devam etmesin.
        Setpoint Dönüş sıcaklığına yazılır; oturması beklenmez (kapanış uzamasın)."""
        target = check_temperature(self.cfg.return_temp_k)
        self.step("Güvenli kapanış", f"setpoint {target:.3f} K (dönüş sıcaklığı)")
        print(f">>> TEMPERATURE YARIDA KALDI: setpoint {target:.3f} K (dönüş sıcaklığı) yazılıyor, oturması beklenmez.")
        self.atto.write_setpoint(target)
        self.atto.execute(START_FUNC, strict=False)

    def shutdown(self, kind, finished, force_zero=False):
        """Deney nasıl biterse bitsin çalışır. Önce RF OFF: alan sıfırlaması uzun sürebilir, RF o sürede açık kalmasın.
        Sonra alan. Her adım ayrı denenir, biri başarısız olsa da öteki yapılır. Döndürür: başarısız adımlar.
        Alan: hata / ABORT'ta bu deney mıknatısa komut gönderdiyse HER ZAMAN sıfırlanır; normal bitişte Field her
        zaman, Vector ve Theta-Phi 'Bitince alanı sıfırla' ayarına göre. Power ve Temperature alana komut göndermez.
        Sıcaklık: yarıda kalan Temperature taramasında 'Bitince geri dön' açıksa setpoint Dönüş sıcaklığına yazılır
        (yazılamazsa sadece uyarır: mıknatıs güvenliği değil)."""
        self.step("Güvenli kapanış", "RF OFF")
        self.cleanup("RF OFF", self.vna.rf_off)
        if kind == "temperature" and not finished and self.temp_sent and self.cfg.return_to_start_temp:
            self.cleanup("dönüş sıcaklığı", self.return_temperature, required=False)
        if finished:
            zero = kind == "field" or (kind in ("vector", "theta_phi") and self.cfg.return_field_to_zero)
        else:
            zero = self.field_sent or force_zero
        if zero:
            try:
                self.zero_all()
            except SafeStateError:
                pass                    # ayrıntılar self.problems'ta
        return list(self.problems)

    def setup_vna(self, power_dbm=None):
        self.step("Hazırlık", "VNA kurulumu + RF ON")
        actual = self.vna.setup(self.cfg, power_dbm=power_dbm)
        if self.resume_range is not None:      # devam: VNA'nın gerçek frekans ekseni dosyadakiyle aynı olmalı
            first, last = self.resume_range
            if abs(actual["start_hz"] / 1e9 - first) > 1e-7 or abs(actual["stop_hz"] / 1e9 - last) > 1e-7:
                raise RuntimeError(f"VNA frekans aralığı ({actual['start_hz'] / 1e9:.9f}–{actual['stop_hz'] / 1e9:.9f} "
                                   f"GHz) devam edilen dosyadakiyle ({first:.9f}–{last:.9f} GHz) aynı değil. Dosyaya "
                                   "yazılmadı.")
        return actual

    def measure(self):
        self.checked_status()
        self.step("VNA", f"{self.vna.actual['points']} nokta sweep")
        result = self.vna.measure()
        self.checked_status()          # sweep sırasında ihlal olduysa nokta kaydedilmez
        return result

    def save(self, table, values, freq, data):
        self.step("Kayıt", os.path.basename(table.path))
        table.append(values, freq, data)

    def settle(self, seconds):
        if seconds > 0:
            self.countdown("Oturma", "bekleme", seconds)

    def zero_all(self):
        self.step("Güvenli kapanış", "bütün eksenler 0 Oe")
        print(">>> BEST-EFFORT ZERO ALL AXES")
        known = len(self.problems)

        def ramp():
            self.field_targets = None      # rampa bildiğimiz hedeften değil, mıknatıstaki gerçek hedeften başlasın
            self.set_xyz((0.0, 0.0, 0.0))

        if not self.cleanup("zero ramp", ramp, required=False):
            for axis in ("X", "Y", "Z"):   # rampa yarıda kaldı (hata / ikinci ABORT): sıfırı doğrudan gönder, mıknatıs kendi rampasıyla
                self.cleanup(f"{axis} zero command", lambda: self.send_axis(axis, 0.0))
        time.sleep(1.0)
        for axis in ("X", "Y", "Z"):
            self.cleanup(f"{axis} zero verification", lambda: self.wait_axis_stable(axis, 0.0))
        if len(self.problems) > known:
            raise SafeStateError("Alan sıfırlanamadı ya da doğrulanamadı: " + "; ".join(self.problems[known:]))

    def snapshot(self, target_T):
        status = self.checked_status()
        return self.check_sample(status, target_T), self.magnet_temp(status)

    # ---- motorlar ----

    def field(self, path):
        c = self.cfg
        for axis in c.axis_order:
            if axis not in AXIS_TO_ID:
                raise ValueError(f"Unknown axis in axis_order: {axis}")
        grids = {a: build_points(c.field_segments_oe.get(a, [])) for a in c.axis_order}
        total = sum(len(g) for g in grids.values())
        table = Table(path, [("SampleTemp_K", 14, ".6f"), ("VTI_Temp_K", 14, ".6f"), ("MagnetTemp_K", 14, ".6f"),
                             ("Bx_Oe", 12, ".6f"), ("By_Oe", 12, ".6f"), ("Bz_Oe", 12, ".6f"),
                             ("Freq_GHz", 14, ".9f")], c.traces, append=self.append)
        self.prepare_temperature()
        self.setup_vna()
        self.check_sample(self.checked_status(), c.target_temp_k)
        trace = next((t for t in c.traces if t.endswith("_MLOG")), c.traces[0])   # adaptive kararı bu trace'le
        table.create()
        index = 0
        for axis in c.axis_order:
            points = grids[axis]
            if not points:
                print(f"{axis}: no field points, skipping.")
                continue
            if index + len(points) <= self.skip:            # devam: bu eksen önceki çalışmada bitmiş
                index += len(points)
                print(f"{axis}: {len(points)} nokta dosyada var, atlandı (kaldığı yerden devam).")
                continue
            print(f"\n{'#' * 78}\nSTARTING {axis} AXIS EXPERIMENT\n{'#' * 78}")
            self.atto.start_field_control(axis)
            for other in ("X", "Y", "Z"):
                if other != axis:
                    self.set_axis(other, 0)
            self.wait(1.0)

            def point(target):
                nonlocal index
                index += 1
                if index <= self.skip:                      # devam: dosyada var
                    return None
                self.checkpoint(index, total)
                print(f"\n{'=' * 78}\nPOINT {index}/{total} | {axis} TARGET = {target:.3f} Oe\n{'=' * 78}")
                self.snapshot(c.target_temp_k)
                self.set_axis(axis, target)
                self.wait_axis_stable(axis, target)
                self.settle(c.field_settle_s)
                sample_T, magnet_T = self.snapshot(c.target_temp_k)
                vti_T = self.atto.read_vti()
                bx, by, bz = self.read_xyz()
                self.check_field((bx, by, bz), tuple(target if a == axis else 0.0 for a in "XYZ"))
                freq, data = self.measure()
                self.save(table, [sample_T, vti_T, magnet_T, bx, by, bz], freq, data)
                self.emit(index=index, total=total, x=target, x_label=f"B{axis.lower()} (Oe)",
                          freq_hz=freq, data=data, sample_T=sample_T, Bx=bx, By=by, Bz=bz)
                try:
                    return find_resonance(freq, data[trace], trace.rsplit("_", 1)[-1])
                except Exception:
                    return None

            found = [(target, point(target)) for target in points]
            fine = adaptive_points(found, c.adaptive_fine_step_oe)
            if fine:
                total += len(fine)
                print(f"\n>>> ADAPTIVE: {axis} ekseninde {len(fine)} ince nokta eklendi "
                      f"(adım {c.adaptive_fine_step_oe:g} Oe, trace {trace})")
                for target in fine:
                    point(target)
            self.set_axis(axis, 0)      # hata / ABORT'ta sıfırlama run()'da, RF OFF'tan sonra
            self.wait_axis_stable(axis, 0)

    def vector(self, path):
        """Sabit θ/φ, |B| taraması (phasesweep1)."""
        c = self.cfg
        if min(build_points(c.b_segments_oe), default=0) < 0:
            raise ValueError("B magnitude cannot be negative. Use theta/phi to define direction.")
        if not 0.0 <= c.theta_deg <= 180.0:
            raise ValueError("theta_deg must be between 0 and 180 degrees.")
        points = [(b, c.theta_deg, c.phi_deg, b) for b in build_points(c.b_segments_oe)]
        self.vector_sweep(path, points, "|B| (Oe)")

    def theta_phi(self, path):
        """Sabit |B|, θ (dış) x φ (iç) taraması (theta_phi_vector_sweep)."""
        c = self.cfg
        if c.tp_b_oe < 0:
            raise ValueError("tp_b_oe cannot be negative.")
        for name in ("theta_start_deg", "theta_stop_deg"):
            if not 0.0 <= getattr(c, name) <= 180.0:
                raise ValueError(f"{name} must be between 0 and 180 degrees.")
        thetas = build_points([(c.theta_start_deg, c.theta_stop_deg, c.theta_step_deg)])
        phis = build_points([(c.phi_start_deg, c.phi_stop_deg, c.phi_step_deg)])
        # Grafik ekseni: tek açı taranıyorsa o açı, ikisi de taranıyorsa nokta numarası
        if len(thetas) == 1:
            label, x = "φ (deg)", lambda i, th, ph: ph
        elif len(phis) == 1:
            label, x = "θ (deg)", lambda i, th, ph: th
        else:
            label, x = "nokta # (θ dış, φ iç)", lambda i, th, ph: i
        points = [(c.tp_b_oe, th, ph, x(i, th, ph))
                  for i, (th, ph) in enumerate(((th, ph) for th in thetas for ph in phis), start=1)]
        self.vector_sweep(path, points, label)

    def vector_sweep(self, path, points, x_label):
        """points: [(|B|, θ, φ, grafik_x)]. Önce bütün hedefleri limitlere karşı kontrol eder."""
        c = self.cfg
        targets = []
        for b, theta, phi, _ in points:
            xyz = spherical_to_cartesian_oe(b, theta, phi)
            check_target(c, xyz)
            targets.append(xyz)
        print("All vector targets passed software limits. ✅")

        e9 = ".9e"
        table = Table(path, [("SampleTemp_K", 16, e9), ("VTI_Temp_K", 14, e9), ("MagnetTemp_K", 14, e9),
                             ("Bmag_Target_Oe", 18, e9), ("Theta_Target_deg", 18, e9), ("Phi_Target_deg", 18, e9),
                             ("Bx_Target_Oe", 16, e9), ("By_Target_Oe", 16, e9), ("Bz_Target_Oe", 16, e9),
                             ("Bmag_Actual_Oe", 18, e9), ("Theta_Actual_deg", 18, e9), ("Phi_Actual_deg", 18, e9),
                             ("Bx_Oe", 14, e9), ("By_Oe", 14, e9), ("Bz_Oe", 14, e9), ("Freq_GHz", 14, e9)],
                      c.traces, align=">", append=self.append)
        self.prepare_temperature()
        self.setup_vna()
        self.check_sample(self.checked_status(), c.target_temp_k)
        table.create()
        for axis in ("X", "Y", "Z"):
            self.atto.start_field_control(axis)
        for index, ((b, theta, phi, x), xyz) in enumerate(zip(points, targets), start=1):
            if index <= self.skip:                          # devam: dosyada var
                continue
            self.checkpoint(index, len(points))
            print(f"\n{'=' * 78}\nVECTOR POINT {index}/{len(points)} | |B| = {b:.3f} Oe | "
                  f"theta = {theta:.3f} | phi = {phi:.3f}\n{'=' * 78}")
            self.snapshot(c.target_temp_k)
            self.set_xyz(xyz)
            for axis, v in zip("XYZ", xyz):
                self.wait_axis_stable(axis, v)
            self.settle(c.field_settle_s)
            sample_T, magnet_T = self.snapshot(c.target_temp_k)
            vti_T = self.atto.read_vti()
            bx, by, bz = self.read_xyz()
            self.check_field((bx, by, bz), xyz)
            b_act, th_act, ph_act = cartesian_to_spherical_oe(bx, by, bz)
            print(f"|B| actual = {b_act:.3f} Oe | theta = {th_act:.3f} | phi = {ph_act:.3f}")
            freq, data = self.measure()
            self.save(table, [sample_T, vti_T, magnet_T, b, theta, phi, *xyz,
                              b_act, th_act, ph_act, bx, by, bz], freq, data)
            self.emit(index=index, total=len(points), x=x, x_label=x_label,
                      freq_hz=freq, data=data, sample_T=sample_T, Bx=bx, By=by, Bz=bz)

    def power(self, path):
        c = self.cfg
        points = build_points([(c.power_start_dbm, c.power_stop_dbm, c.power_step_db)])
        if max(points) > c.max_source_power_dbm + 1e-12:
            raise RuntimeError("Requested power exceeds max_source_power_dbm.")
        table = Table(path, [("RequestedPower_dBm", 20, ".6f"), ("ActualPower_dBm", 18, ".6f"),
                             ("SampleTempBefore_K", 20, ".6f"), ("SampleTempAfter_K", 19, ".6f"),
                             ("VTI_Temp_K", 14, ".6f"), ("MagnetTemp_K", 14, ".6f"), ("Freq_GHz", 14, ".9f")],
                      c.traces, append=self.append)
        self.setup_vna(power_dbm=points[min(self.skip, len(points) - 1)])
        print("Turning RF OUTPUT OFF until temperature is stable...")
        self.vna.set_rf(False)
        table.create()
        self.goto_temperature(c.target_temp_k)
        self.snapshot(c.target_temp_k)
        for index, requested in enumerate(points, start=1):
            if index <= self.skip:                              # devam: dosyada var
                continue
            self.checkpoint(index, len(points))
            print(f"\n{'=' * 78}\nPOWER POINT {index}/{len(points)} | REQUESTED = {requested:+.2f} dBm\n{'=' * 78}")
            self.snapshot(c.target_temp_k)
            self.step("Güç", f"{requested:+.2f} dBm yazılıyor")
            actual = self.vna.set_power(requested, c.max_source_power_dbm, c.power_readback_tol_db)
            if not self.vna.rf_state():
                self.vna.set_rf(True)
            self.settle(c.power_settle_s)
            T_before, magnet_T = self.snapshot(c.target_temp_k)
            vti_T = self.atto.read_vti()
            freq, data = self.measure()
            T_after = self.sample_temp(self.checked_status())
            print(f"Sample T after sweep = {T_after:.4f} K | dT = {T_after - c.target_temp_k:+.4f} K")
            self.save(table, [requested, actual, T_before, T_after, vti_T, magnet_T], freq, data)
            self.emit(index=index, total=len(points), x=requested, x_label="Power (dBm)",
                      freq_hz=freq, data=data, sample_T=T_after)
            if abs(T_after - c.target_temp_k) > c.temp_tol_k:
                raise RuntimeError(f"Sample temperature left the allowed range during the VNA sweep "
                                   f"(T_after={T_after:.4f} K). Completed point saved; next power NOT attempted.")

    def temperature(self, path):
        c = self.cfg
        points = temperature_points(c)
        if not points or not all(np.isfinite(points)):
            raise ValueError("Sıcaklık noktası yok ya da geçersiz.")
        table = Table(path, [("TargetTemp_K", 14, ".6f"), ("SampleTemp_K", 14, ".6f"), ("VTI_Temp_K", 14, ".6f"),
                             ("MagnetTemp_K", 14, ".6f"), ("Freq_GHz", 14, ".9f")], c.traces, append=self.append)
        self.setup_vna()
        table.create()
        for index, target in enumerate(points, start=1):
            if index <= self.skip:                              # devam: dosyada var
                continue
            self.checkpoint(index, len(points))
            print(f"\n{'=' * 78}\nTEMPERATURE POINT {index}/{len(points)} | TARGET = {target:.4f} K\n{'=' * 78}")
            self.goto_temperature(target)
            sample_T, magnet_T = self.snapshot(target)
            vti_T = self.atto.read_vti()
            freq, data = self.measure()
            self.save(table, [target, sample_T, vti_T, magnet_T], freq, data)
            self.emit(index=index, total=len(points), x=target, x_label="T (K)",
                      freq_hz=freq, data=data, sample_T=sample_T)
        if c.return_to_start_temp:
            print(f"\nRETURNING SAMPLE TO {c.return_temp_k:.4f} K")
            if c.rf_off_before_return:
                self.vna.set_rf(False)
            self.goto_temperature(c.return_temp_k)
            self.snapshot(c.return_temp_k)
            print(f">>> SAMPLE RETURNED TO {c.return_temp_k:.4f} K ✅")


KINDS = {"Field": "field", "Vector |B|": "vector", "Theta-Phi": "theta_phi",
         "Power": "power", "Temperature": "temperature"}


def required_temp(status, key, what):
    """Güvenlik için gerekli sıcaklık: eksik, None, NaN ya da sonsuz ise hata (normal ölçüm gibi işlenmez)."""
    value = status.get(key)
    number = float("nan")
    if not isinstance(value, bool):
        try:
            number = float(value)
        except (TypeError, ValueError):
            pass
    if not np.isfinite(number):
        raise RuntimeError(f"{what} geçersiz ({key} = {value!r}). Deney durduruldu.")
    return number


def check_temperature(target):
    """Sample hedefi: deney, kuyruk adımı ve manuel aynı aralığı kullanır."""
    target = float(target)
    if not TEMP_MIN_K <= target <= TEMP_MAX_K:     # NaN da buradan geçemez
        raise ValueError(f"Sıcaklık {target:g} K: {TEMP_MIN_K:g}–{TEMP_MAX_K:g} K aralığında olmalı.")
    return target


def check_config(cfg):
    """Deneye özgü olmayan bütün ayar kontrolleri (tip, sınırlar, aralıklar). Komut gönderen her yol geçer."""
    from .config import check_types, check_values
    check_types(cfg)
    check_limits(cfg)
    check_values(cfg)
    if cfg.use_state_recall:
        scpi_string(cfg.state_file, "VNA state dosyası")


def preflight(cfg, kind):
    """Deney başlamadan bütün hedefleri kontrol eder (form, kuyruk ve run() başında). Hata: ValueError.
    Motorlar aynı kontrolleri yine yapar; bu, saatlerce bekledikten sonra hata almamak için."""
    from .config import check_types, check_values
    c = cfg
    check_types(c)                 # bozuk / elle düzenlenmiş json: tip ve sonlu sayı kontrolü
    if c.temperature_mode not in ("SET_AND_WAIT", "CHECK_ONLY"):
        raise ValueError(f"Sıcaklık modu SET_AND_WAIT ya da CHECK_ONLY olmalı, '{c.temperature_mode}' değil.")
    if c.rf_power_dbm > c.max_source_power_dbm and kind != "power":
        raise ValueError(f"RF güç {c.rf_power_dbm:g} dBm > Maks. kaynak gücü {c.max_source_power_dbm:g} dBm.")
    if not 0 < c.field_ramp_oe_s <= FIELD_RAMP_MAX_OE_S:
        raise ValueError(f"Alan rampa hızı {c.field_ramp_oe_s:g} Oe/s: 0'dan büyük, en fazla "
                         f"{FIELD_RAMP_MAX_OE_S:g} Oe/s olmalı.")
    if c.selected_traces:          # boş = VNA'daki trace'ler okunur
        if len(set(map(str, c.selected_traces))) != len(c.selected_traces):
            raise ValueError("Aynı trace iki kez seçilmiş.")
        try:
            validate_traces(c.selected_traces)
        except ValueError as error:
            raise ValueError(f"Trace seçimi: {error} ({len(c.selected_traces)} seçili)")
    name = os.path.basename(c.data_file.strip())
    if re.search(r'[<>:"|?*]', name):
        raise ValueError(f"Dosya adında kullanılamayan karakter var: {name!r}")
    check_limits(c)                # kullanıcı sınırları donanım sınırlarından büyük olamaz
    check_values(c)                # sıcaklık, kararlılık sayısı, tolerans, süre, VNA: arayüzden bağımsız aralıklar
    if c.use_state_recall:
        scpi_string(c.state_file, "VNA state dosyası")

    n = count_points(c, kind)
    if n == 0:
        raise ValueError("Taranacak nokta yok.")
    if kind == "field":
        if c.adaptive_fine_step_oe < 0:
            raise ValueError("Adaptive ince adım negatif olamaz (0 = kapalı).")
        for axis in c.axis_order:
            if axis not in AXIS_TO_ID:
                raise ValueError(f"Bilinmeyen eksen: {axis}")
            for start, stop, step in c.field_segments_oe.get(axis, []):
                if c.adaptive_fine_step_oe > 0 and start != stop and c.adaptive_fine_step_oe >= abs(step):
                    raise ValueError(f"Adaptive ince adım ({c.adaptive_fine_step_oe:g} Oe) kaba adımdan "
                                     f"({abs(step):g} Oe, {axis} ekseni) küçük olmalı.")
            for v in build_points(c.field_segments_oe.get(axis, [])):
                check_target(c, tuple(v if a == axis else 0.0 for a in "XYZ"))
    elif kind in ("vector", "theta_phi"):
        if kind == "vector":
            if min(build_points(c.b_segments_oe), default=0) < 0:
                raise ValueError("|B| negatif olamaz; yönü θ/φ ile ver.")
            targets = [(b, c.theta_deg, c.phi_deg) for b in build_points(c.b_segments_oe)]
            thetas = [c.theta_deg]
        else:
            if c.tp_b_oe < 0:
                raise ValueError("|B| negatif olamaz.")
            thetas = build_points([(c.theta_start_deg, c.theta_stop_deg, c.theta_step_deg)])
            phis = build_points([(c.phi_start_deg, c.phi_stop_deg, c.phi_step_deg)])
            targets = [(c.tp_b_oe, th, ph) for th in thetas for ph in phis]
        if not all(0.0 <= th <= 180.0 for th in thetas):
            raise ValueError("θ 0–180° aralığında olmalı.")
        for target in targets:
            check_target(c, spherical_to_cartesian_oe(*target))
    elif kind == "power":
        top = max(build_points([(c.power_start_dbm, c.power_stop_dbm, c.power_step_db)]))
        if top > c.max_source_power_dbm + 1e-12:
            raise ValueError(f"Güç {top:g} dBm > Maks. kaynak gücü {c.max_source_power_dbm:g} dBm.")
    else:
        points = temperature_points(c)
        if not all(np.isfinite(points)) or min(points) < TEMP_MIN_K or max(points) > TEMP_MAX_K:
            raise ValueError("Sıcaklık noktaları 1.3–300 K aralığında olmalı.")
    return n


def temperature_points(cfg):
    """Temperature deneyinin noktaları: eski düzensiz liste varsa o, yoksa başlangıç/bitiş/adım aralığı."""
    if cfg.temperature_points_k:
        return [float(v) for v in cfg.temperature_points_k]
    return build_points([(cfg.temp_start_k, cfg.temp_stop_k, cfg.temp_step_k)])


def safe_name(text):
    """Dosya adına uygun hale getirir: 'YIG #3 / film' -> 'YIG_3_film'."""
    return re.sub(r"[^\w.-]+", "_", text.strip()).strip("_")


def data_path(cfg, kind):
    sample = safe_name(getattr(cfg, "sample_name", ""))
    series = safe_name(getattr(cfg, "series", ""))
    tag = f"{series}-{cfg.series_index:02d}_" if series else ""     # YIG_seri1-03_field_Z_tarih.txt
    job = job_tag(cfg, kind)
    what = f"{kind}_{job}" if job else kind
    auto = f"{sample + '_' if sample else ''}{tag}{what}_{datetime.now():%Y%m%d_%H%M%S}.txt"
    name = cfg.data_file.strip() or auto
    return name if os.path.isabs(name) else os.path.join(cfg.output_dir, name)


def used_axes(cfg):
    """Field'de gerçekten taranacak eksenler, ölçüm sırasıyla."""
    return [a for a in cfg.axis_order if build_points(cfg.field_segments_oe.get(a, []))]


def job_tag(cfg, kind):
    """Dosya adındaki ayırt edici: Field'de eksen (Z), Theta-Phi'de θ (th30). Tek taramaya inmemiş işte boş."""
    if kind == "field":
        axes = used_axes(cfg)
        return axes[0] if len(axes) == 1 else ""
    if kind == "theta_phi":
        thetas = build_points([(cfg.theta_start_deg, cfg.theta_stop_deg, cfg.theta_step_deg)])
        phis = build_points([(cfg.phi_start_deg, cfg.phi_stop_deg, cfg.phi_step_deg)])
        return f"th{thetas[0]:g}" if len(thetas) == 1 and len(phis) > 1 else ""
    return ""


def split_jobs(cfg, kind):
    """Bir dosyaya birden çok tarama yazacak işi böler: Field'de eksen başına, Theta-Phi'de θ başına ayrı iş ve
    ayrı dosya. Devam işi bölünmez (yarım dosya, tek dosyaya yazılmış eski bir ölçümdür). Seride her parça kendi
    serisi olur. Alan, işler arasında "Bitince alanı sıfırla" ayarına göre davranır (Field her zaman sıfırlar)."""
    variants = []
    if kind == "field" and not cfg.resume_file:
        variants = [{"axis_order": [axis],
                     "field_segments_oe": {a: list(cfg.field_segments_oe.get(a, [])) if a == axis else [] for a in "XYZ"}}
                    for axis in used_axes(cfg)]
    elif kind == "theta_phi" and not cfg.resume_file:
        if len(build_points([(cfg.phi_start_deg, cfg.phi_stop_deg, cfg.phi_step_deg)])) > 1:
            variants = [{"theta_start_deg": theta, "theta_stop_deg": theta}
                        for theta in build_points([(cfg.theta_start_deg, cfg.theta_stop_deg, cfg.theta_step_deg)])]
    if len(variants) < 2:
        return [cfg]
    parts = []
    for variant in variants:
        part = copy.deepcopy(cfg)
        for name, value in variant.items():
            setattr(part, name, value)
        tag = job_tag(part, kind)
        if cfg.data_file.strip():
            stem, ext = os.path.splitext(cfg.data_file)
            part.data_file = f"{stem}_{tag}{ext or '.txt'}"
        if cfg.series:
            part.series = f"{cfg.series}_{tag}"
        parts.append(part)
    return parts


# ------------------------------------------------------------------
# Ön izleme: nokta sayısı, süre ve disk tahmini (GUI'deki özet satırı, kuyruk toplamı, disk kontrolü)
# ------------------------------------------------------------------

def parse_values(text, as_int=False):
    """'1.65, 3, 5', 'başla:bitir:adım' (bitir dahil) ya da karışık: '1.65:3:0.5, 5, 10'."""
    values = []
    for token in text.replace(";", ",").split(","):
        token = token.strip()
        if not token:
            continue
        if ":" in token:
            parts = [float(t) for t in token.split(":")]
            if len(parts) != 3:
                raise ValueError(f"'{token}': aralık başla:bitir:adım olmalı")
            values += [v for v in build_points([parts]) if not (values and same_point(values[-1], v, parts[2]))]
        else:
            values.append(float(token))
    return [int(round(v)) for v in values] if as_int else values


def format_values(values):
    """Eşit aralıklı listeyi 'a:b:adım' olarak kısaltır (parse_values'un tersi); değilse virgüllü liste."""
    values = [float(v) for v in values]
    if len(values) >= 3:
        step = round(values[1] - values[0], 9)
        if step and np.allclose(np.diff(values), step, rtol=0, atol=1e-9):
            text = f"{values[0]:g}:{values[-1]:g}:{step:g}"
            if np.allclose(parse_values(text), values):
                return text
    return ", ".join(f"{v:g}" for v in values)


def count_points(cfg, kind):
    c = cfg
    if kind == "field":
        return sum(len(build_points(c.field_segments_oe.get(a, []))) for a in c.axis_order)
    if kind == "vector":
        return len(build_points(c.b_segments_oe))
    if kind == "theta_phi":
        return (len(build_points([(c.theta_start_deg, c.theta_stop_deg, c.theta_step_deg)]))
                * len(build_points([(c.phi_start_deg, c.phi_stop_deg, c.phi_step_deg)])))
    if kind == "power":
        return len(build_points([(c.power_start_dbm, c.power_stop_dbm, c.power_step_db)]))
    return len(temperature_points(c))


def sweep_plan(cfg, kind):
    """Ölçülecek hedefler, ölçüm sırasıyla: (y ekseni adı, [(eğri adı, nokta no'ları, değerler), ...]).
    Nokta numaraları 1'den başlar ve eğriler boyunca sürer (Field: eksenler sırayla). Adaptive ince noktalar hariç."""
    c = cfg
    if kind == "field":
        curves, n = [], 0
        for axis in c.axis_order:
            values = build_points(c.field_segments_oe.get(axis, []))
            curves.append((f"B{axis.lower()}", list(range(n + 1, n + len(values) + 1)), values))
            n += len(values)
        return "Manyetik alan (Oe)", curves
    if kind == "vector":
        values = build_points(c.b_segments_oe)
        return "|B| (Oe)", [("|B|", list(range(1, len(values) + 1)), values)]
    if kind == "theta_phi":
        thetas = build_points([(c.theta_start_deg, c.theta_stop_deg, c.theta_step_deg)])
        phis = build_points([(c.phi_start_deg, c.phi_stop_deg, c.phi_step_deg)])
        xs = list(range(1, len(thetas) * len(phis) + 1))
        return "Açı (°)", [("θ", xs, [th for th in thetas for _ in phis]), ("φ", xs, [ph for _ in thetas for ph in phis])]
    if kind == "power":
        values = build_points([(c.power_start_dbm, c.power_stop_dbm, c.power_step_db)])
        return "RF güç (dBm)", [("Güç", list(range(1, len(values) + 1)), values)]
    values = temperature_points(c)
    return "Sıcaklık (K)", [("T", list(range(1, len(values) + 1)), values)]


POINT_OVERHEAD_S = 3.0   # ponytail: kaba sabit (VISA aktarımı, durum okuma); gerçek ölçüm sürelerine göre ayarla


def estimate_s(cfg, kind):
    """En az süre (s), alan rampası dahil. Sıcaklığın oturma süresi bilinmediği için gerçek süre daha uzun olur."""
    c = cfg
    sweep = c.points / max(c.ifbw_hz, 1e-9) * 1.15 * (c.averaging_count if c.averaging_on else 1)
    per_point = sweep + POINT_OVERHEAD_S
    if kind in ("field", "vector", "theta_phi"):
        per_point += c.field_stable_hits * c.field_poll_s + c.field_settle_s
    elif kind == "power":
        per_point += c.power_settle_s
    else:
        per_point += c.temp_stable_hits * c.temp_poll_s + c.temp_thermal_lag_s
    return count_points(cfg, kind) * per_point + ramp_s(cfg, kind)


def ramp_s(cfg, kind):
    """Alan rampası süresi (s): 0'dan başlayıp noktaları sırayla gezip 0'a dönüş, Alan rampa hızıyla.
    Vektörde eksenler aynı anda rampalanır: her adımda en çok değişen eksen belirler. Adaptive noktalar hariç."""
    c = cfg
    if kind == "field":
        total = 0.0
        for axis in c.axis_order:
            path = [0.0, *build_points(c.field_segments_oe.get(axis, [])), 0.0]
            total += sum(abs(b - a) for a, b in zip(path, path[1:]))
        return total / field_rate(c)
    if kind in ("vector", "theta_phi"):
        if kind == "vector":
            pts = [(b, c.theta_deg, c.phi_deg) for b in build_points(c.b_segments_oe)]
        else:
            pts = [(c.tp_b_oe, th, ph) for th in build_points([(c.theta_start_deg, c.theta_stop_deg, c.theta_step_deg)])
                   for ph in build_points([(c.phi_start_deg, c.phi_stop_deg, c.phi_step_deg)])]
        path = [(0.0, 0.0, 0.0), *(spherical_to_cartesian_oe(*p) for p in pts)]
        if c.return_field_to_zero:
            path.append((0.0, 0.0, 0.0))
        return sum(max(abs(q - p) for p, q in zip(a, b)) for a, b in zip(path, path[1:])) / field_rate(c)
    return 0.0


FIXED_COLS = {"field": 7, "vector": 16, "theta_phi": 16, "power": 7, "temperature": 5}


def estimate_bytes(cfg, kind):
    traces = cfg.selected_traces or cfg.traces
    trace_width = sum(width + 1 for *_, width in trace_columns(traces)) if traces else 4 * 23   # VNA'dan okunacak: 4 varsay
    row = FIXED_COLS[kind] * 17 + trace_width
    return count_points(cfg, kind) * cfg.points * row


def format_duration(seconds):
    minutes = int(round(seconds / 60))
    if minutes < 1:
        return "<1 dk"
    return f"{minutes} dk" if minutes < 60 else f"{minutes // 60} sa {minutes % 60} dk"


_BEFORE_FIELD = ["SampleTemp_K", "VTI_Temp_K", "MagnetTemp_K"]
_VECTOR_COLS = [*_BEFORE_FIELD, "Bmag_Target_Oe", "Theta_Target_deg", "Phi_Target_deg", "Bx_Target_Oe", "By_Target_Oe",
                "Bz_Target_Oe", "Bmag_Actual_Oe", "Theta_Actual_deg", "Phi_Actual_deg", "Bx_Oe", "By_Oe", "Bz_Oe"]
KIND_COLUMNS = {     # motorların Table kolonları, Freq_GHz'den önce (devamda deney türü kontrolü)
    "field": [*_BEFORE_FIELD, "Bx_Oe", "By_Oe", "Bz_Oe"], "vector": _VECTOR_COLS, "theta_phi": _VECTOR_COLS,
    "power": ["RequestedPower_dBm", "ActualPower_dBm", "SampleTempBefore_K", "SampleTempAfter_K", "VTI_Temp_K",
              "MagnetTemp_K"],
    "temperature": ["TargetTemp_K", *_BEFORE_FIELD],
}
RESUME_KEYS = ("center_ghz", "span_ghz", "points", "ifbw_hz", "averaging_on", "averaging_count", "rec_a_att_db",
               "rec_b_att_db")       # bir dosyanın içinde değişmemesi gereken ölçüm ayarları


def resume_plan(cfg, kind):
    """Dosyada beklenen hedefler, ölçüm sırasıyla: ([{kolon: değer}, ...], tolerans)."""
    c = cfg
    if kind == "field":     # sadece ölçülen alan var: tolerans ölçümden önceki check_field ile aynı
        plan = [{f"B{a.lower()}_Oe": value if a == axis else 0.0 for a in "XYZ"}
                for axis in c.axis_order for value in build_points(c.field_segments_oe.get(axis, []))]
        return plan, max(10 * c.field_tol_oe, 5.0)
    if kind == "vector":
        targets = [(b, c.theta_deg, c.phi_deg) for b in build_points(c.b_segments_oe)]
    elif kind == "theta_phi":
        targets = [(c.tp_b_oe, th, ph) for th in build_points([(c.theta_start_deg, c.theta_stop_deg, c.theta_step_deg)])
                   for ph in build_points([(c.phi_start_deg, c.phi_stop_deg, c.phi_step_deg)])]
    elif kind == "power":
        return [{"RequestedPower_dBm": v} for v in build_points([(c.power_start_dbm, c.power_stop_dbm, c.power_step_db)])], 1e-6
    else:
        return [{"TargetTemp_K": v} for v in temperature_points(c)], 1e-6
    return [dict(zip(("Bmag_Target_Oe", "Theta_Target_deg", "Phi_Target_deg"), t)) for t in targets], 1e-6


def check_saved_config(cfg, kind):
    """Ölçümün _config.json / _sonuc.json'u varsa: deney türü, hedef sırası ve ölçüm ayarları aynı olmalı."""
    from .config import Config
    path = cfg.resume_file
    saved_kind = read_result(path).get("kind")
    if saved_kind and saved_kind != kind:
        raise RuntimeError(f"{path}: bu dosya bir {saved_kind} ölçümü, {kind} olarak devam edilemez.")
    config_path = side_path(path, "_config.json")
    if not os.path.exists(config_path):
        return
    try:
        saved = Config.load(config_path)
    except (OSError, ValueError, TypeError) as error:
        print(f"UYARI: {config_path} okunamadı, ayar karşılaştırması atlandı: {error}")
        return
    changed = [k for k in RESUME_KEYS if getattr(saved, k) != getattr(cfg, k)]
    if kind != "power" and saved.rf_power_dbm != cfg.rf_power_dbm:
        changed.append("rf_power_dbm")
    if kind in ("field", "vector", "theta_phi") and saved.target_temp_k != cfg.target_temp_k:
        changed.append("target_temp_k")
    if resume_plan(saved, kind)[0] != resume_plan(cfg, kind)[0]:
        changed.append("hedef sırası")
    if changed:
        raise RuntimeError(f"{path}: ayarlar ilk ölçümden farklı ({', '.join(changed)}). Devam edilmedi, dosyaya "
                           "dokunulmadı.")


def resume_info(cfg, kind):
    """Devam uyumluluğu, hiçbir cihaz komutu göndermeden ve dosyaya yazmadan. Uyumsuzsa hata.
    Döndürür: (dosyadaki nokta sayısı, dosyadaki (ilk, son) frekans GHz ya da None)."""
    if kind == "field" and cfg.adaptive_fine_step_oe > 0:
        raise ValueError("Adaptive ince adım açıkken kaldığı yerden devam edilemez (ince noktalar ilk çalışmadaki "
                         "rezonanslara göre seçilmişti). Kalan noktalar için yeni bir ölçüm başlat.")
    path = cfg.resume_file
    names, heads, freq = scan_data(path, cfg.points)
    fixed = names[:names.index("Freq_GHz")]
    if fixed != KIND_COLUMNS[kind]:
        raise RuntimeError(f"{path}: kolonlar {kind} ölçümüne ait değil. Devam edilmedi, dosyaya dokunulmadı.")
    if cfg.selected_traces and names[len(fixed) + 1:] != [label for _, _, label, _ in trace_columns(cfg.selected_traces)]:
        raise RuntimeError(f"{path}: trace kolonları seçimle uyuşmuyor. Devam edilmedi, dosyaya dokunulmadı.")
    done, total = len(heads), count_points(cfg, kind)
    if done >= total:
        raise ValueError(f"Dosyada zaten {done}/{total} nokta var; devam edilecek nokta yok.")
    plan, tolerance = resume_plan(cfg, kind)
    for number, (row, targets) in enumerate(zip(heads, plan), start=1):
        for column, expected in targets.items():
            value = float(row[names.index(column)])
            if abs(value - expected) > tolerance * (1.0 if kind == "field" else max(1.0, abs(expected))):
                raise RuntimeError(f"{path}: {number}. noktada {column} = {value:g}, ayardaki hedef sırasına göre "
                                   f"{expected:g} olmalı. Devam edilmedi, dosyaya dokunulmadı.")
    if freq is not None:          # kesin karşılaştırma kurulumdan sonra (setup_vna), VNA'nın okunan değerleriyle
        tol = 1e-5 * cfg.center_ghz + 1e-7     # Vna.setup'ın merkez frekans toleransı
        if (abs(freq[0] - (cfg.center_ghz - cfg.span_ghz / 2)) > tol
                or abs(freq[1] - (cfg.center_ghz + cfg.span_ghz / 2)) > tol):
            raise RuntimeError(f"{path}: dosyanın frekans aralığı ({freq[0]:.6f}–{freq[1]:.6f} GHz) ayarlarla uyuşmuyor. "
                               "Devam edilmedi, dosyaya dokunulmadı.")
    check_saved_config(cfg, kind)
    return done, freq


def check_resume(cfg, kind):
    """Kaldığı yerden devam edilebilir mi; dosyada kaç nokta var. Kuyruğa eklerken ve iş başlarken çağrılır."""
    done, _ = resume_info(cfg, kind)
    print(f">>> KALDIĞI YERDEN DEVAM: dosyada {done}/{count_points(cfg, kind)} nokta var, {done + 1}. noktadan devam "
          f"(aynı dosyanın sonuna eklenir).")
    return done


def run(kind, cfg, atto, vna, on_point=None, on_step=None):
    """kind: field | vector | theta_phi | power | temperature. Sonunda RF her durumda kapatılır, alan
    Experiment.shutdown'daki kurala göre sıfırlanır. Kapanış doğrulanamazsa SafeStateError: iş başarılı sayılmaz.
    Ayar ve devam dosyası hataları hiçbir cihaz komutu gitmeden yakalanır.
    PAUSE burada temizlenmez: kuyrukta bir sonraki işin başında da duraklayabilsin."""
    STOP.clear()
    exp = Experiment(cfg, atto, vna, on_point, on_step)
    exp.step("Hazırlık", kind)
    path = cfg.resume_file or data_path(cfg, kind)
    start = time.perf_counter()
    print(f"\n{'=' * 78}\n{kind.upper()} SWEEP START\nData file: {path}\n{'=' * 78}")
    preflight(cfg, kind)
    if cfg.resume_file:
        exp.skip, exp.resume_range = resume_info(cfg, kind)
        print(f">>> KALDIĞI YERDEN DEVAM: {exp.skip + 1}. noktadan, aynı dosyanın sonuna.")
    finished = False
    failure = None
    try:
        exp.step("Hazırlık", "VNA trace'leri kuruluyor" if cfg.selected_traces else "VNA trace'leri okunuyor")
        vna.discover(cfg)              # tablo kolonları için trace'ler motorlardan önce bilinmeli
        config_path = side_path(path, "_config.json")
        if os.path.exists(config_path) and not cfg.resume_file:   # GUI yazdı: trace'ler de girsin (devamda eskisi kalır)
            cfg.save(config_path)
        getattr(exp, kind)(path)
        finished = True
    except Exception as error:
        failure = error
        print(f"\n{'!' * 78}\nEXPERIMENT ERROR / ABORT\n{error}\n{'!' * 78}")
        raise
    finally:
        problems = exp.shutdown(kind, finished)
        if finished:
            exp.keep_abort()           # yarıda kalan iş kuyruğu zaten durdurur
        print("Elapsed:", format_elapsed(time.perf_counter() - start))
        if problems:
            before = f"Deney hatası: {failure}\n" if failure is not None else ""
            raise SafeStateError(f"{before}GÜVENLİ KAPANIŞ DOĞRULANAMADI: " + "; ".join(problems)
                                 + "\nRF ve alanı ön panelden kontrol et.") from failure
    print(f"\n{'=' * 78}\n{kind.upper()} SWEEP FINISHED ✅\nData file: {path}\n{'=' * 78}")
    return path


# ------------------------------------------------------------------
# Kuyruk yardımcı adımları (deney değil): bekle, sıcaklığa git, alanı sıfırla, RF kapat
# ------------------------------------------------------------------

QUEUE_STEPS = {"Bekle": "dk", "Sıcaklığa git": "K", "Alanı sıfırla": "", "RF kapat": ""}


def check_step(label, param):
    if label not in QUEUE_STEPS:
        raise ValueError(f"Bilinmeyen kuyruk adımı: {label}")
    if label == "Bekle" and not (param is not None and 0 < float(param) <= 7 * 24 * 60):
        raise ValueError("Bekleme 0 dk ile 7 gün arasında olmalı.")
    if label == "Sıcaklığa git":
        if param is None:
            raise ValueError("Sıcaklık 1.3–300 K aralığında olmalı.")
        check_temperature(param)


def step_text(label, param):
    if label == "Bekle":
        return f"⏱ Bekle {param:g} dk"
    if label == "Sıcaklığa git":
        return f"🌡 Sıcaklığa git: {param:g} K (oturana kadar bekler)"
    return {"Alanı sıfırla": "🧲 Alanı sıfırla: bütün eksenler 0 Oe", "RF kapat": "📡 RF kapat"}[label]


def step_estimate(label, param, cfg):
    """En az süre (s)."""
    if label == "Bekle":
        return float(param) * 60
    if label == "Sıcaklığa git":
        return cfg.temp_stable_hits * cfg.temp_poll_s + cfg.temp_thermal_lag_s
    return 10.0


def run_step(label, param, cfg, atto, vna, on_step=None):
    """Kuyruktaki yardımcı adımı çalıştırır. ABORT/PAUSE deneylerdeki gibi çalışır."""
    check_step(label, param)
    if label == "Sıcaklığa git":      # sıfırlama ve RF kapatma ayar hatası yüzünden engellenmez
        check_config(cfg)
    exp = Experiment(cfg, atto, vna, on_step=on_step)
    exp.checkpoint(1, 1)
    print(f"\n{'=' * 78}\nKUYRUK ADIMI: {step_text(label, param)}\n{'=' * 78}")
    if label == "Bekle":
        exp.countdown("Oturma", "kuyruk beklemesi", float(param) * 60)
    elif label == "Sıcaklığa git":
        exp.goto_temperature(float(param))
    elif label == "Alanı sıfırla":
        exp.zero_all()
        actual = exp.read_xyz()
        limit = max(10 * cfg.field_tol_oe, 5.0)
        if any(abs(v) > limit for v in actual):
            raise SafeStateError(f"Alan sıfıra inmedi: {actual} Oe. attoDRY'yi kontrol et.")
        exp.keep_abort()
    else:
        try:
            vna.rf_off()
        except Exception as error:
            raise SafeStateError(f"RF OFF doğrulanamadı: {error}") from error
    print(f">>> ADIM BİTTİ ✅ {step_text(label, param)}")
