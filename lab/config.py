# Notebook'lardaki CELL 1 ayarlarının tek kopyası.
# GUI formu bu sınıftan otomatik üretilir; JSON olarak kaydedilip yüklenebilir.

import os
import json
from dataclasses import dataclass, field, asdict, fields

from .attodry import HW_AXIS_MAX_OE, HW_VECTOR_MAX_OE
from .ceviri import t


def local_home(path):
    """C:\\Users\\mrbbn\\Documents\\olcumler -> C:\\Users\\DELL\\Documents\\olcumler (mrbbn bu bilgisayarda yoksa)."""
    home = os.path.expanduser("~")
    users = os.path.dirname(home) + os.sep
    path = os.path.normpath(path) if path else path
    if not path or not os.path.normcase(path).startswith(os.path.normcase(users)):
        return path
    user, _, rest = path[len(users):].partition(os.sep)
    return path if os.path.isdir(users + user) else os.path.join(home, rest)


@dataclass
class Config:
    # --- Numune (dosya adına ve _config.json'a girer) ---
    sample_name: str = ""
    operator: str = ""
    note: str = ""

    # --- Bağlantı ---
    atto_url: str = "http://192.168.1.1"
    atto_iface: str = "sample"
    vna_address: str = "TCPIP0::10.1.13.62::hpib7,16::INSTR"
    vna_timeout_ms: int = 120000
    vna_exclusive_lock: bool = True      # deney boyunca VISA kilidi (başka programların komutları reddedilir)

    # --- Sıcaklık ---
    temperature_mode: str = "SET_AND_WAIT"   # SET_AND_WAIT | CHECK_ONLY (field/vector)
    target_temp_k: float = 1.65
    temp_tol_k: float = 0.025
    temp_stable_hits: int = 3
    temp_poll_s: float = 5.0
    temp_thermal_lag_s: float = 30.0
    temp_timeout_s: float = 7200.0

    # --- VNA ---
    use_state_recall: bool = True
    state_file: str = r"D:\recall_state3.cst"
    center_ghz: float = 12.8175
    span_ghz: float = 1.0
    points: int = 2501
    ifbw_hz: float = 200.0
    rf_power_dbm: float = -27.0
    rec_a_att_db: float = 0.0
    rec_b_att_db: float = 0.0
    averaging_on: bool = False
    averaging_count: int = 4
    traces: list = field(default_factory=list)   # formda yok: deney başında doldurulur (seçilenler ya da VNA'dakiler)
    selected_traces: list = field(default_factory=list)   # TRACE_DEFINITIONS adları; boş = VNA'daki trace'ler okunur

    # --- Mıknatıs ---
    field_tol_oe: float = 1.0
    field_stable_hits: int = 3
    field_poll_s: float = 1.0
    field_settle_s: float = 2.0
    field_timeout_s: float = 300.0
    field_ramp_oe_s: float = 40.0         # programın alan rampası (Oe/s); en fazla attodry.FIELD_RAMP_MAX_OE_S
    axis_hard_limit_oe: dict = field(default_factory=lambda: dict(HW_AXIS_MAX_OE))   # varsayılan = donanım sınırı
    total_field_limit_oe: object = HW_VECTOR_MAX_OE     # sadece vektör alanda (birden fazla eksen) uygulanır
    magnet_temp_max_k: object = None
    magnet_temp_max_rise_k: object = None

    # --- Field sweep ---
    axis_order: list = field(default_factory=lambda: ["Z"])
    field_segments_oe: dict = field(default_factory=lambda: {"X": [], "Y": [], "Z": [(0, 30, 10)]})
    adaptive_fine_step_oe: float = 0.0    # 0 = kapalı; >0: rezonansın değiştiği aralıklar bu adımla yeniden taranır

    # --- Vector (θ/φ) sweep ---
    b_segments_oe: list = field(default_factory=lambda: [(0, 30, 10)])   # [(başla, bitir, adım), ...]; formda başla, adım, bitir
    theta_deg: float = 45.0
    phi_deg: float = 30.0
    return_field_to_zero: bool = True     # vector + theta-phi

    # --- Theta-Phi sweep (sabit |B|; θ dış döngü, φ iç döngü) ---
    tp_b_oe: float = 30.0
    theta_start_deg: float = 0.0
    theta_stop_deg: float = 90.0
    theta_step_deg: float = 10.0
    phi_start_deg: float = 0.0
    phi_stop_deg: float = 90.0
    phi_step_deg: float = 10.0

    # --- Power sweep ---
    power_start_dbm: float = -27.0
    power_stop_dbm: float = 0.0
    power_step_db: float = 1.0
    power_readback_tol_db: float = 0.1
    power_settle_s: float = 1.0
    max_source_power_dbm: float = 0.0

    # --- Temperature sweep ---
    temp_start_k: float = 1.65
    temp_stop_k: float = 16.95           # dahil
    temp_step_k: float = 0.3             # soğutarak tarama için negatif
    temperature_points_k: list = field(default_factory=list)   # boş = yukarıdaki aralık; dolu = eski düzensiz liste
    return_to_start_temp: bool = True
    return_temp_k: float = 1.65
    rf_off_before_return: bool = True

    # --- Alarmlar + kriyostat kayıt defteri (GUI) ---
    alarm_sample_max_k: object = None
    alarm_magnet_max_k: object = None
    alarm_vti_max_k: object = None
    alarm_stale_s: float = 30.0          # attoDRY bu kadar süre yeni durum göndermezse alarm
    alarm_abort: bool = False            # alarm olunca çalışan deneyi ABORT et
    alarm_sound: bool = True
    housekeeping_period_s: float = 10.0  # kriyostat_log/*.csv yazma periyodu
    telegram_report_h: float = 2.0       # deney sürerken Telegram ara raporu (saat); 0 = kapalı

    # --- Çıktı ---
    output_dir: str = os.path.join(os.path.expanduser("~"), "Documents", "olcumler")
    data_file: str = ""   # boş = otomatik: <deney>_YYYYmmdd_HHMMSS.txt
    resume_file: str = ""  # formda yok; dolu = "Kaldığı yerden devam": bu dosyanın sonuna kalan noktalar eklenir

    # --- Seri (formda yok; "Seri üret" doldurur, dosya adına ve _config.json'a girer) ---
    series: str = ""                                          # boş = seri değil
    series_index: int = 0                                     # serideki sıra, 1'den
    series_params: list = field(default_factory=list)         # seride değişen ayarlar, dıştan içe

    def save(self, path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=2, ensure_ascii=False)

    @classmethod
    def load(cls, path):
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))

    @classmethod
    def from_dict(cls, data):
        known = {f.name for f in fields(cls)}
        if "b_segments_oe" not in data and "b_stop_oe" in data:    # eski kayıt: Vector |B| başla/bitir/adım
            data = {**data, "b_segments_oe": [(data.get("b_start_oe", 0.0), data["b_stop_oe"],
                                               data.get("b_step_oe", 10.0))]}
        cfg = cls(**{k: v for k, v in data.items() if k in known})
        # Eski kayıtlar (queue.json, hazır ayar, plan): eşit aralıklı sıcaklık listesi -> başlangıç/bitiş/adım.
        # Düzensiz liste olduğu gibi kalır ve aynen çalışır (formda gösterilemez).
        points = cfg.temperature_points_k
        if isinstance(points, list) and points and all(isinstance(v, (int, float)) for v in points):
            steps = [b - a for a, b in zip(points, points[1:])]
            if not steps or (steps[0] != 0 and all(abs(d - steps[0]) < 1e-6 for d in steps)):
                cfg.temp_start_k, cfg.temp_stop_k = float(points[0]), float(points[-1])
                if steps:
                    cfg.temp_step_k = round(float(steps[0]), 9)
                cfg.temperature_points_k = []
        # Başka bilgisayardan gelen kayıt klasörü (C:\Users\başkası\...): o kullanıcı burada yoksa
        # aynı alt klasörü bu bilgisayarın kullanıcısının altında kullan.
        cfg.output_dir = local_home(cfg.output_dir)
        # Eski kayıtlardaki None (= donanım sınırı) formda sayı olarak görünsün; anlamı değişmez.
        if cfg.axis_hard_limit_oe is None:
            cfg.axis_hard_limit_oe = dict(HW_AXIS_MAX_OE)
        elif isinstance(cfg.axis_hard_limit_oe, dict):
            cfg.axis_hard_limit_oe = {**cfg.axis_hard_limit_oe, **{a: v for a, v in HW_AXIS_MAX_OE.items()
                                                                 if cfg.axis_hard_limit_oe.get(a) is None}}
        if cfg.total_field_limit_oe is None:
            cfg.total_field_limit_oe = HW_VECTOR_MAX_OE
        return cfg


# Sekmelerin üstünde, her zaman görünen alanlar
SAMPLE_FIELDS = ["sample_name", "operator", "note"]

# GUI'de hangi alan hangi sekmede görünecek
GROUPS = {
    "Field": ["field_segments_oe", "adaptive_fine_step_oe", "temperature_mode", "target_temp_k"],
    "Vector |B|": ["b_segments_oe", "theta_deg", "phi_deg",
                   "return_field_to_zero", "temperature_mode", "target_temp_k"],
    "Theta-Phi": ["tp_b_oe", "theta_start_deg", "theta_stop_deg", "theta_step_deg",
                  "phi_start_deg", "phi_stop_deg", "phi_step_deg",
                  "return_field_to_zero", "temperature_mode", "target_temp_k"],
    "Power": ["power_start_dbm", "power_stop_dbm", "power_step_db", "power_readback_tol_db",
              "power_settle_s", "max_source_power_dbm", "target_temp_k"],
    "Temperature": ["temp_start_k", "temp_stop_k", "temp_step_k", "return_to_start_temp", "return_temp_k",
                    "rf_off_before_return"],
    "VNA": ["center_ghz", "span_ghz", "points", "ifbw_hz", "rf_power_dbm", "rec_a_att_db",
            "rec_b_att_db", "averaging_on", "averaging_count",
            "use_state_recall", "state_file"],
    "Sıcaklık": ["temp_tol_k", "temp_stable_hits", "temp_poll_s", "temp_thermal_lag_s",
                 "temp_timeout_s"],
    "Mıknatıs": ["field_tol_oe", "field_stable_hits", "field_poll_s", "field_settle_s",
                 "field_timeout_s", "field_ramp_oe_s", "axis_hard_limit_oe", "total_field_limit_oe",
                 "magnet_temp_max_k", "magnet_temp_max_rise_k"],
    "Alarmlar": ["alarm_sample_max_k", "alarm_magnet_max_k", "alarm_vti_max_k", "alarm_stale_s",
                 "alarm_abort", "alarm_sound", "housekeeping_period_s", "telegram_report_h"],
    "Bağlantı / Çıktı": ["atto_url", "atto_iface", "vna_address", "vna_timeout_ms", "vna_exclusive_lock",
                         "output_dir", "data_file"],
}

# Formda görünen adlar. Sayı kutularında birim kutunun içinde yazar; metin kutularında birim burada.
LABELS = {
    "sample_name": "Numune", "operator": "Operatör", "note": "Not",
    "atto_url": "attoDRY adresi", "atto_iface": "attoDRY arayüzü", "vna_address": "VNA adresi",
    "vna_timeout_ms": "VNA zaman aşımı", "vna_exclusive_lock": "VNA'yı deney boyunca kilitle", "output_dir": "Kayıt klasörü", "data_file": "Dosya adı",
    "temperature_mode": "Sıcaklık modu", "target_temp_k": "Hedef sıcaklık", "temp_tol_k": "Sıcaklık toleransı",
    "temp_stable_hits": "Kararlılık okuması", "temp_poll_s": "Okuma aralığı",
    "temp_thermal_lag_s": "Termal bekleme", "temp_timeout_s": "Zaman aşımı",
    "use_state_recall": "State dosyası yükle", "state_file": "State dosyası",
    "center_ghz": "Merkez frekans", "span_ghz": "Span", "points": "Nokta sayısı", "ifbw_hz": "IF bant genişliği",
    "rf_power_dbm": "RF güç", "rec_a_att_db": "Alıcı A zayıflatma", "rec_b_att_db": "Alıcı B zayıflatma",
    "averaging_on": "Averaging", "averaging_count": "Averaging sayısı", "selected_traces": "Trace'ler",
    "field_tol_oe": "Alan toleransı", "field_stable_hits": "Kararlılık okuması", "field_poll_s": "Okuma aralığı",
    "field_settle_s": "Oturma beklemesi", "field_timeout_s": "Zaman aşımı", "field_ramp_oe_s": "Alan rampa hızı",
    "axis_hard_limit_oe": "Eksen sınırları (Oe)", "total_field_limit_oe": "Toplam |B| sınırı (Oe)",
    "magnet_temp_max_k": "Mıknatıs maks. sıcaklık (K)", "magnet_temp_max_rise_k": "Mıknatıs maks. artış (K)",
    "axis_order": "Eksen sırası", "field_segments_oe": "Tarama parçaları (Oe)",
    "adaptive_fine_step_oe": "Adaptive ince adım",
    "b_segments_oe": "|B| tarama parçaları (Oe)",
    "theta_deg": "θ (theta)", "phi_deg": "φ (phi)", "return_field_to_zero": "Bitince alanı sıfırla",
    "tp_b_oe": "|B| (sabit)", "theta_start_deg": "θ başlangıç", "theta_stop_deg": "θ bitiş",
    "theta_step_deg": "θ adım", "phi_start_deg": "φ başlangıç", "phi_stop_deg": "φ bitiş", "phi_step_deg": "φ adım",
    "power_start_dbm": "Güç başlangıç", "power_stop_dbm": "Güç bitiş", "power_step_db": "Güç adım",
    "power_readback_tol_db": "Güç okuma toleransı", "power_settle_s": "Oturma beklemesi",
    "max_source_power_dbm": "Maks. kaynak gücü",
    "temp_start_k": "Sıcaklık başlangıç", "temp_stop_k": "Sıcaklık bitiş", "temp_step_k": "Sıcaklık adım",
    "temperature_points_k": "Sıcaklık noktaları (K)", "return_to_start_temp": "Bitince geri dön",
    "return_temp_k": "Dönüş sıcaklığı", "rf_off_before_return": "Dönmeden RF kapat",
    "alarm_sample_max_k": "Sample maks. (K)", "alarm_magnet_max_k": "Mıknatıs maks. (K)",
    "alarm_vti_max_k": "VTI maks. (K)", "alarm_stale_s": "Veri gelmezse alarm",
    "alarm_abort": "Alarmda ABORT et", "alarm_sound": "Sesli alarm", "housekeeping_period_s": "Kayıt defteri aralığı",
    "telegram_report_h": "Telegram ara raporu",
}

# Açılır liste olarak gösterilen alanlar
CHOICES = {"temperature_mode": ["SET_AND_WAIT", "CHECK_ONLY"]}


def label(name):
    return t(LABELS.get(name, name))


# Form ipuçları (ⓘ üzerine fareyle gelince). HTML olarak gösterilir: küçüktür/büyüktür/ampersand kullanma.
HELP = {
    # Numune
    "sample_name": "Numunenin adı, ör. YIG-3. Otomatik dosya adının başına eklenir (YIG-3_field_tarih.txt) "
                   "ve _config.json'a yazılır.",
    "operator": "Ölçümü kim yaptı. _config.json'a ve deney log'una yazılır.",
    "note": "Serbest not (ör. 'yeni kablo, kalibrasyon 7 Ekim'). _config.json'a ve deney log'una yazılır.",
    # Bağlantı / çıktı
    "atto_url": "attoDRY2100 kontrolcüsünün WebApp adresi. Notebook'lardaki ATTO_URL.",
    "atto_iface": "Sıcaklık komutlarının gönderildiği attoDRY arayüzü. Normalde 'sample'.",
    "vna_address": "E8364B'nin VISA adresi. Notebook'lardaki VNA_ADDRESS.",
    "vna_timeout_ms": "Tek bir VNA komutunun en uzun bekleme süresi. Uzun sweep'lerde (çok nokta, düşük IFBW, averaging) büyüt.",
    "vna_exclusive_lock": "Açıksa deney / kuyruk sürerken VNA'ya VISA kilidi konur: LabVIEW gibi başka bir programın "
                          "komutları reddedilir, ölçümün bozulmaz. Bağlantı (ağ geçidi) kilidi desteklemiyorsa "
                          "kilitsiz devam eder. Sorun çıkarsa kapat.",
    "output_dir": "Ölçüm dosyalarının yazılacağı klasör. Yoksa oluşturulur.",
    "data_file": "Veri dosyasının adı. BOŞ bırakırsan otomatik ad verilir (deney_tarih_saat.txt). "
                 "Var olan bir dosyanın üzerine asla yazılmaz.",
    # Sıcaklık
    "temperature_mode": "Field / Vector / Theta-Phi deneylerinden önce: SET_AND_WAIT = Hedef sıcaklığa git ve "
                        "stabil olmasını bekle; CHECK_ONLY = sıcaklığa dokunma, sadece hedefte olduğunu kontrol et.",
    "target_temp_k": "Deney boyunca tutulacak sample sıcaklığı. Her ölçüm noktasında bu değere göre kontrol edilir.",
    "temp_tol_k": "Sıcaklık bu kadar sapabilir. Ölçüm sırasında aşılırsa deney durur (güvenli kapanışla).",
    "temp_stable_hits": "Sıcaklığın 'oturdu' sayılması için art arda kaç okumanın tolerans içinde olması gerektiği.",
    "temp_poll_s": "Sıcaklık beklerken kaç saniyede bir okunacağı.",
    "temp_thermal_lag_s": "Sıcaklık oturduktan sonra örneğin ısınması/soğuması için ek bekleme.",
    "temp_timeout_s": "Sıcaklık bu sürede oturmazsa deney hata verip durur.",
    # VNA
    "use_state_recall": "Açıksa deney başında VNA'ya State dosyası yüklenir (kalibrasyon vb.). Trace seçilmediyse "
                        "ölçülecek trace'ler VNA'da o an ne varsa (state yüklendiyse ondan sonra) oradan okunur.",
    "state_file": "VNA'nın kendi diskindeki state dosyası (ör. D:\\recall_state3.cst).",
    "center_ghz": "Frekans taramasının merkezi.",
    "span_ghz": "Frekans taramasının genişliği. Tarama: merkez ± span/2.",
    "points": "Bir sweep'teki frekans noktası sayısı. Çok nokta = daha yavaş sweep, daha büyük dosya.",
    "ifbw_hz": "IF bant genişliği. Küçük = daha az gürültü ama daha yavaş sweep.",
    "rf_power_dbm": "VNA kaynak gücü. Power sweep bunu kendi değerleriyle değiştirir.",
    "rec_a_att_db": "A alıcısı zayıflatıcısı.",
    "rec_b_att_db": "B alıcısı zayıflatıcısı.",
    "averaging_on": "Açıksa her noktada 'Averaging sayısı' kadar sweep alınıp ortalanır.",
    "averaging_count": "Averaging açıkken nokta başına sweep sayısı.",
    "selected_traces": "Ölçülecek trace'ler (notebook'taki SELECTED_TRACES). HİÇBİRİ seçili değilse VNA'da o an ne "
                       "varsa (state yüklendiyse ondan sonra) okunur. Seçiliyse: state yüklendikten sonra VNA'daki "
                       "BÜTÜN trace'ler silinir, seçilenler Channel 1'de kurulup formatları doğrulanır. En fazla 8.",
    # Mıknatıs
    "field_tol_oe": "Alan bu kadar sapmayla 'hedefte' sayılır.",
    "field_stable_hits": "Alanın oturdu sayılması için art arda kaç okumanın tolerans içinde olması gerektiği.",
    "field_poll_s": "Alan beklerken kaç saniyede bir okunacağı.",
    "field_settle_s": "Alan oturduktan sonra ölçümden önce ek bekleme.",
    "field_timeout_s": "Alan bu sürede hedefe oturmazsa deney hata verip durur. Rampa süresi (~40 Oe/s, x1.5) "
                       "otomatik eklenir: 9 T'den sıfıra dönüş ~40 dk sürebilir.",
    "field_ramp_oe_s": "Alanın değişme hızı. Program hedefi her 0.5 s'de küçük adımlarla ilerletir (40 Oe/s'de 20 Oe, "
                       "10 Oe/s'de 5 Oe); mıknatısın kendi tablosuna dokunulmaz. En fazla 40 Oe/s (mıknatısın fabrika "
                       "hızı ~50). Deney, Manuel, kuyruk ve güvenli kapanış bu hızla gider. Güvenli kapanışta ikinci "
                       "ABORT rampayı keser, sıfır doğrudan gönderilir.",
    "axis_hard_limit_oe": "Eksen başına mutlak alan sınırı. Varsayılan = donanım sınırları {'X': 10000, 'Y': 10000, "
                          "'Z': 90000}; daha küçüğünü yazabilirsin, ör. {'X': 5000, 'Y': 5000, 'Z': 20000}. "
                          "Donanım sınırları HER ZAMAN uygulanır (X/Y 10000 Oe = 1 T, Z 90000 Oe = 9 T); burası ancak "
                          "daha küçük bir sınır koyar. None ya da yazılmayan eksen = donanım sınırı. "
                          "Bütün deneyler ve manuel kontrol sınırı aşan hedefi reddeder.",
    "total_field_limit_oe": "Birden fazla eksen sıfırdan farklıyken (vektör alan) toplam |B| için üst sınır; donanım "
                            "sınırı 10000 Oe (1 T), burası ancak daha küçük olabilir. None = donanım sınırı. "
                            "TEK EKSENLİ hedefe uygulanmaz: Z tek başına 9 T'ye çıkabilir.",
    "magnet_temp_max_k": "Mıknatıs sıcaklığı bunu aşarsa deney durur; quench sıcaklığından (7.9 K) küçük olmalı. "
                         "None olsa bile 7.0 K'nin üstünde deney her zaman durur.",
    "magnet_temp_max_rise_k": "Mıknatıs sıcaklığı deney başına göre bu kadar artarsa deney durur. None = kontrol yok.",
    # Field
    "field_segments_oe": "Tablodaki her satır bir eksen: başla, sonra adım, bitir (dahil) ikilileri; her parça bir "
                         "öncekinin bittiği yerden devam eder. Ör. 0,50,1000,100,3000 = 0'dan 1000'e 50'şer, sonra "
                         "3000'e 100'er Oe. Ondalık için nokta (0.5). Azalan parça için adımı negatif ver, ör. 100,-20,-100. "
                         "Eksenler tablodaki sırayla taranır; her eksen ayrı iştir ve kendi dosyasına kaydedilir. "
                         "Bir eksen taranırken diğer ikisi 0 Oe'de tutulur.",
    "adaptive_fine_step_oe": "0 = kapalı. Açıksa: tablodaki (kaba) tarama bitince, rezonansın hızlı değiştiği ya da "
                             "bulunamadığı iki komşu nokta arası bu adımla yeniden ölçülür (aynı dosyaya). "
                             "Kaba adımdan küçük olmalı. Ör. kaba 100 Oe, ince 20 Oe.",
    # Vector
    "b_segments_oe": "|B| değerleri: başla, sonra adım, bitir (dahil) ikilileri. Ör. 0,50,1000,100,3000 = 0'dan 1000'e "
                     "50'şer, sonra 3000'e 100'er Oe. Ondalık için nokta (0.5). Azalan parça için adımı "
                     "negatif ver. Yön theta/phi ile verilir.",
    "theta_deg": "Polar açı: +Z ekseninden ölçülür (0 = +Z, 90 = XY düzlemi).",
    "phi_deg": "Azimut açısı: XY düzleminde +X ekseninden +Y'ye doğru ölçülür.",
    "return_field_to_zero": "Açıksa deney normal bitince bütün eksenler 0 Oe'ye indirilir; kapalıysa alan son hedefte kalır. "
                            "Hata ve ABORT'ta bu ayardan bağımsız olarak alan her zaman sıfırlanır.",
    # Theta-Phi
    "tp_b_oe": "Theta-Phi taramasında sabit tutulan |B|.",
    "theta_start_deg": "Theta taramasının başlangıcı (0–180). Theta dış döngüdür.",
    "theta_stop_deg": "Theta taramasının sonu (dahil).",
    "theta_step_deg": "Theta adımı. Theta sabit kalsın istiyorsan başla = bitir yap.",
    "phi_start_deg": "Phi taramasının başlangıcı. Phi iç döngüdür (her theta için bütün phi'ler).",
    "phi_stop_deg": "Phi taramasının sonu (dahil).",
    "phi_step_deg": "Phi adımı. Phi sabit kalsın istiyorsan başla = bitir yap.",
    # Power
    "power_start_dbm": "Güç taramasının başlangıcı.",
    "power_stop_dbm": "Güç taramasının sonu (dahil).",
    "power_step_db": "Güç adımı. Azalan tarama için negatif ver.",
    "power_readback_tol_db": "VNA'dan geri okunan güç istenenden bu kadar farklıysa deney durur.",
    "power_settle_s": "Güç değiştikten sonra ölçümden önce bekleme.",
    "max_source_power_dbm": "Yazılım güvenlik sınırı: bunun üstünde bir güç istenirse deney hiç başlamaz.",
    # Temperature
    "temp_start_k": "Taramanın ilk sıcaklığı.",
    "temp_stop_k": "Taramanın son sıcaklığı (dahil).",
    "temp_step_k": "Sıcaklık adımı. Soğutarak (yüksekten alçağa) taramak için negatif ver, ör. 10 → 2 K, adım -0.5. "
                   "Tek sıcaklık için başlangıç = bitiş.",
    "return_to_start_temp": "Açıksa tarama bitince sample Dönüş sıcaklığına geri götürülür. Tarama hata ya da ABORT ile "
                            "yarıda kalırsa da setpoint Dönüş sıcaklığına yazılır (oturması beklenmez).",
    "return_temp_k": "Tarama bitince dönülecek sıcaklık.",
    "rf_off_before_return": "Açıksa geri dönüşten önce RF kapatılır.",
    # Alarmlar
    "alarm_sample_max_k": "Sample sıcaklığı bunu aşarsa alarm. None = kontrol yok.",
    "alarm_magnet_max_k": "Mıknatıs sıcaklığı bunu aşarsa alarm. None = kontrol yok.",
    "alarm_vti_max_k": "VTI sıcaklığı bunu aşarsa alarm. None = kontrol yok.",
    "alarm_stale_s": "attoDRY bu kadar saniye yeni durum göndermezse alarm (bağlantı/kontrolcü takıldı).",
    "alarm_abort": "Açıksa herhangi bir alarmda çalışan deney ABORT edilir ve kuyruk durur.",
    "alarm_sound": "Alarm sürdükçe sesli uyarı ('Alarm sesini sustur' ile susturulabilir).",
    "housekeeping_period_s": "Kriyostat kayıt defterine (kriyostat_log/GÜN.csv) kaç saniyede bir satır yazılacağı.",
    "telegram_report_h": "Deney sürerken kaç saatte bir Telegram'a durum + canlı grafik gönderileceği. 0 = kapalı. "
                         "Ayrıca her deney yarıya (%50) gelince bir kez rapor gelir.",
}

# LabVIEW tarzı sayısal kontroller: alan -> (birim, min, max, ondalık, adım).
# Listede olmayan sayısal alanlar düz metin kutusu kalır.
_OE = 90000.0      # ponytail: genel üst sınır; asıl güvenlik axis_hard_limit_oe / total_field_limit_oe
UNITS = {
    "target_temp_k": ("K", 1.3, 300, 4, 0.05), "return_temp_k": ("K", 1.3, 300, 4, 0.05),
    "temp_tol_k": ("K", 0.0005, 5, 4, 0.005), "temp_stable_hits": ("", 1, 100, 0, 1),
    "temp_poll_s": ("s", 0.1, 600, 1, 1), "temp_thermal_lag_s": ("s", 0, 36000, 0, 10),
    "temp_timeout_s": ("s", 10, 200000, 0, 60),
    "center_ghz": ("GHz", 0.01, 50, 6, 0.001), "span_ghz": ("GHz", 0, 50, 6, 0.01),
    "points": ("", 1, 16001, 0, 100), "ifbw_hz": ("Hz", 1, 40000, 0, 10),
    "rf_power_dbm": ("dBm", -90, 20, 2, 1), "rec_a_att_db": ("dB", 0, 35, 0, 5),
    "rec_b_att_db": ("dB", 0, 35, 0, 5), "averaging_count": ("", 1, 1024, 0, 1),
    "vna_timeout_ms": ("ms", 1000, 3600000, 0, 1000),
    "field_tol_oe": ("Oe", 0.001, 1000, 3, 0.1), "field_stable_hits": ("", 1, 100, 0, 1),
    "field_poll_s": ("s", 0.05, 60, 2, 0.5), "field_settle_s": ("s", 0, 3600, 1, 1),
    "field_timeout_s": ("s", 1, 36000, 0, 10),
    "field_ramp_oe_s": ("Oe/s", 0.1, 40, 1, 1),
    "adaptive_fine_step_oe": ("Oe", 0, _OE, 3, 1),
    "theta_deg": ("°", 0, 180, 3, 5), "phi_deg": ("°", -360, 360, 3, 5),
    "tp_b_oe": ("Oe", 0, _OE, 3, 10),
    "theta_start_deg": ("°", 0, 180, 3, 5), "theta_stop_deg": ("°", 0, 180, 3, 5),
    "theta_step_deg": ("°", -180, 180, 3, 1),
    "phi_start_deg": ("°", -360, 360, 3, 5), "phi_stop_deg": ("°", -360, 360, 3, 5),
    "phi_step_deg": ("°", -360, 360, 3, 1),
    "temp_start_k": ("K", 1.3, 300, 4, 0.05), "temp_stop_k": ("K", 1.3, 300, 4, 0.05),
    "temp_step_k": ("K", -300, 300, 4, 0.05),
    "power_start_dbm": ("dBm", -90, 20, 2, 1), "power_stop_dbm": ("dBm", -90, 20, 2, 1),
    "power_step_db": ("dB", -30, 30, 2, 0.5), "power_readback_tol_db": ("dB", 0, 5, 2, 0.05),
    "power_settle_s": ("s", 0, 600, 1, 1), "max_source_power_dbm": ("dBm", -90, 20, 2, 1),
    "alarm_stale_s": ("s", 5, 3600, 0, 5), "housekeeping_period_s": ("s", 1, 3600, 0, 5),
    "telegram_report_h": ("h", 0, 48, 1, 0.5),
}


def check_values(cfg):
    """Sayısal ayarların izinli aralıkları: UNITS tablosu (form da aynısını kullanır) + sınır alanları. Form dışından gelen
    ayarlar (JSON, plan, kuyruk, doğrudan Config) da buradan geçer. Tipler check_types'ta. Hata: ValueError."""
    for name, (unit, low, high, *_) in UNITS.items():
        value = getattr(cfg, name)
        if not low <= value <= high:
            raise ValueError(f"'{label(name)}' ({name}) = {value:g} {unit}: {low:g} ile {high:g} arasında olmalı.")
    for name in ("magnet_temp_max_k", "magnet_temp_max_rise_k", "total_field_limit_oe", "alarm_sample_max_k",
                 "alarm_magnet_max_k", "alarm_vti_max_k"):
        value = getattr(cfg, name)
        if value is not None and value < 0:
            raise ValueError(f"'{label(name)}' ({name}) = {value:g}: negatif olamaz (kontrol yoksa boş bırak).")


def check_types(cfg):
    """Elle düzenlenmiş / bozuk json'a karşı (queue.json, hazır ayar, _config.json): her alanın tipi
    varsayılanınkiyle uyuşmalı. bool sayı yerine geçemez ('false' metni True sayılmaz), sayılar sonlu olmalı.
    object tipli alanlar (sınırlar) None ya da sayı olabilir. Hata: ValueError."""
    import math
    defaults = Config()
    for f in fields(Config):
        value, default = getattr(cfg, f.name), getattr(defaults, f.name)
        if f.name == "axis_hard_limit_oe" and value is None:      # eski json'larda None = donanım sınırı
            ok = True
        elif f.type in (object, "object"):
            ok = value is None or (isinstance(value, (int, float)) and not isinstance(value, bool))
        elif isinstance(default, bool):
            ok = isinstance(value, bool)
        elif isinstance(default, (int, float)):
            ok = isinstance(value, (int, float)) and not isinstance(value, bool) \
                and (isinstance(value, int) or not isinstance(default, int))
        else:
            ok = isinstance(value, type(default))
        if ok and isinstance(value, float) and not math.isfinite(value):
            ok = False
        if not ok:
            expected = "sayı ya da boş" if f.type in (object, "object") else type(default).__name__
            raise ValueError(f"'{label(f.name)}' ({f.name}) değeri geçersiz: {value!r} ({expected} bekleniyordu).")
