# Agilent E8364B sürücüsü (notebook CELL 5 + trigger_and_read_vna).

import threading
import time

import numpy as np

CHANNEL = 1

TRACE_FORMAT_INFO = {
    "MLOG": {"description": "Log Magnitude", "unit": "dB", "column_suffix": "dB", "values_per_point": 1},
    "PHAS": {"description": "Phase", "unit": "deg", "column_suffix": "deg", "values_per_point": 1},
    "MLIN": {"description": "Linear Magnitude", "unit": "linear_ratio", "column_suffix": "lin", "values_per_point": 1},
    "GDEL": {"description": "Group Delay", "unit": "s", "column_suffix": "s", "values_per_point": 1},
    "REAL": {"description": "Real Part", "unit": "dimensionless", "column_suffix": "real", "values_per_point": 1},
    "IMAG": {"description": "Imaginary Part", "unit": "dimensionless", "column_suffix": "imag", "values_per_point": 1},
    "SWR": {"description": "Standing Wave Ratio", "unit": "dimensionless", "column_suffix": "swr", "values_per_point": 1},
    "POL": {"description": "Polar (FDATA Real/Imag pair)", "unit": "complex_pair", "column_suffix": "pol", "values_per_point": 2},
}

TRACE_DEFINITIONS = {f"CH1_{s}_{fmt}": (s, fmt)
                     for s in ("S11", "S21", "S12", "S22") for fmt in TRACE_FORMAT_INFO}

FORMAT_ALIASES = {
    "MLOGARITHMIC": "MLOG", "PHASE": "PHAS", "MLINEAR": "MLIN", "GDELAY": "GDEL",
    "IMAGINARY": "IMAG", "VSWR": "SWR", "POLAR": "POL",
}


def normalize_format(raw):
    token = str(raw).strip().strip('"').upper()
    return FORMAT_ALIASES.get(token, token)


def validate_traces(traces):
    if not traces:
        raise ValueError("At least one VNA trace must be selected.")
    if len(traces) > 8:
        raise ValueError("En fazla 8 trace seçilebilir.")
    for name in traces:
        if name not in TRACE_DEFINITIONS:
            raise ValueError(f"Unknown trace: {name}")


# ------------------------------------------------------------------
# Paylaşım: VNA'yı başka biri (LabVIEW, notebook, başka bir bilgisayardaki bu program) kullanıyor mu?
# Kullanan, VNA ekranının başlık satırına not yazar: "KULLANIMDA mert@LABPC Field 20.10 14:05".
# Not VNA'nın ön panelinde de görünür; bu program bağlanmadan / deney başlatmadan önce okur.
# ------------------------------------------------------------------

NOTE_PREFIX = "KULLANIMDA"
NOTE_MAX = 50               # ponytail: başlık satırı uzunluğu; ekranda kesilirse kısalt


def ascii_text(text):
    """VNA ekranı Türkçe harf göstermeyebilir: ş->s, ı->i ... ; tırnaklar ve kontrol karakterleri SCPI dizesini bozmasın."""
    table = str.maketrans("çğıöşüÇĞİÖŞÜ\"'", "cgiosuCGIOSU  ")
    text = "".join(ch if ch.isprintable() else " " for ch in text.translate(table))
    return text.encode("ascii", "replace").decode()


def scpi_string(text, what="SCPI metni"):
    """Tırnak içinde SCPI komutuna girecek metin (state dosyası, cihazdan okunan trace adı). Tırnak, noktalı virgül,
    satır sonu ve ASCII dışı karakter ek komut oluşturabilir ya da komutu bozabilir: komut gönderilmeden reddedilir."""
    text = str(text)
    bad = sorted({ch for ch in text if ch in "'\";" or not " " <= ch <= "~"})
    if bad or not text.strip():
        raise ValueError(f"{what} geçersiz: {text!r}" + (f" (kullanılamayan karakter: {bad})" if bad else " (boş)"))
    return text


def note_text(owner, what):
    return ascii_text(f"{NOTE_PREFIX} {owner} {what} {time.strftime('%d.%m %H:%M')}")[:NOTE_MAX]


def busy_reasons(snap, owner):
    """Salt okunur VNA durumundan 'başkası kullanıyor olabilir' gerekçeleri. Boş liste = serbest görünüyor.
    Ekrandaki not bizimse sadece 'RF açık' sayılmaz (bizim işimiz açmış olabilir); sürekli tarama yine
    sayılır: LabVIEW not yazmaz, bizim not dururken de cihazı alabilir. Trace'ler artık ölçüm ayarının
    kendisi (VNA'dakini olduğu gibi okuruz), bu yüzden 'yabancı trace' diye bir gerekçe yok."""
    note = snap.get("note", "")
    # Not NOTE_MAX'ta kesilir: uzun operatör adında sahibin sonu ekranda yoktur, baştan kesilmiş haliyle karşılaştır
    ours = f"{note} ".startswith(f"{NOTE_PREFIX} {ascii_text(owner)} "[:NOTE_MAX])
    reasons = []
    if note.startswith(NOTE_PREFIX) and not ours:
        reasons.append(f"VNA ekranındaki not: \"{note}\"")
    if snap.get("cont"):
        reasons.append("sürekli tarama açık (biri şu an ölçüm alıyor olabilir)")
    if snap.get("rf") and not ours:
        reasons.append("RF çıkışı açık")
    return reasons


def snapshot_changes(before, after):
    """İki salt okunur durum arasındaki farklar (boşta izlerken 'biri VNA'yı aldı' bildirimi için)."""
    names = {"catalog": "trace'ler", "cont": "sürekli tarama", "rf": "RF", "note": "ekran notu",
             "center_hz": "merkez frekans", "span_hz": "span", "points": "nokta sayısı", "power_dbm": "güç"}
    return [f"{label}: {before.get(key)} → {after.get(key)}" for key, label in names.items()
            if before.get(key) != after.get(key)]


class Vna:

    def __init__(self, address, timeout_ms=120000, resource=None):
        self.rm = None
        if resource is None:
            import pyvisa
            self.rm = pyvisa.ResourceManager("@py")
            resource = self.rm.open_resource(address)
        self.res = resource
        self.res.timeout = timeout_ms
        self.address = address
        self.actual = None
        self.traces = []
        self.trace_map = {}     # dosya/grafik adı (CH1_S21_MLOG) -> VNA'daki gerçek trace adı
        self._discovered = None     # trace'leri okunan cfg: setup() aynı cfg için tekrar okumaz
        self.power_dbm = None
        self.note = ""          # bu programın ekrana yazdığı son not (setup sonunda yeniden yazılır)
        # GUI (RF durumu okuma) ve deney iş parçacığı aynı VISA oturumunu kullanır; komutlar karışmasın
        self.lock = threading.RLock()

    def write(self, cmd):
        with self.lock:
            self.res.write(cmd)

    def query(self, cmd):
        with self.lock:
            return self.res.query(cmd)

    def opc(self):
        self.query("*OPC?")

    def close(self):
        """RF OFF doğrulanmadan bağlantıyı kapatmaz (CELL 8)."""
        if self.rf_state():
            raise RuntimeError("VNA RF output is still ON; connection left open.")
        self.res.close()
        if self.rm is not None:
            self.rm.close()
        print("VNA connection closed. ✅")

    # ---------------- paylaşım ----------------

    def snapshot(self, timeout_ms=5000):
        """VNA'nın o anki durumu, HİÇBİR ayarı değiştirmeden (trace seçimi bile yapılmaz).
        Kısa zaman aşımı: VNA ağdan düştüyse GUI dakikalarca beklemesin; ilk hatada vazgeçer."""
        with self.lock:
            old = self.res.timeout
            self.res.timeout = min(old, timeout_ms) if old else timeout_ms
            try:
                q = lambda cmd: self.query(cmd).strip()
                return {
                    "rf": self.rf_state(),
                    "cont": bool(int(float(q(f"INIT{CHANNEL}:CONT?")))),
                    "catalog": sorted(self.catalog()),
                    "center_hz": float(q(f"SENS{CHANNEL}:FREQ:CENT?")),
                    "span_hz": float(q(f"SENS{CHANNEL}:FREQ:SPAN?")),
                    "points": int(float(q(f"SENS{CHANNEL}:SWE:POIN?"))),
                    "power_dbm": float(q(f"SOUR{CHANNEL}:POW?")),
                    "note": self.read_note(),
                }
            finally:
                self.res.timeout = old

    def read_note(self):
        try:
            text = self.query(f"DISP:WIND{CHANNEL}:TITL:DATA?").strip().strip('"').strip()
        except Exception:
            text = ""
        self.drain_errors()
        return text

    def write_note(self, text):
        """Ekran başlığına not (boş = notu kaldır). Hiçbir zaman deneyi durdurmaz: desteklenmezse sessiz geçer."""
        try:
            self.write(f'DISP:WIND{CHANNEL}:TITL:DATA "{ascii_text(text)[:NOTE_MAX]}"')
            self.write(f"DISP:WIND{CHANNEL}:TITL {'ON' if text else 'OFF'}")
        except Exception as error:
            print("VNA ekran notu yazılamadı:", error)
        self.drain_errors()

    def drain_errors(self):
        """Not komutları desteklenmezse hata kuyruğunda kalan kayıt sonraki error_check'i bozmasın."""
        for _ in range(10):
            try:
                if self.query("SYST:ERR?").strip().startswith(("0", "+0")):
                    return
            except Exception:
                return

    def lock_exclusive(self, timeout_ms=2000):
        """Deney boyunca VISA kilidi: LabVIEW vb. başka bir VISA istemcisinin komutları reddedilir.
        Döndürür: True kilitlendi, False bu bağlantıda desteklenmiyor. Kilit başkasındaysa RuntimeError."""
        try:
            self.res.lock_excl(timeout=timeout_ms)
            return True
        except (AttributeError, NotImplementedError):
            return False
        except Exception as error:
            if "TMO" in str(error) or "timeout" in str(error).lower() or "locked" in str(error).lower():
                raise RuntimeError("VNA başka bir program tarafından kilitli (LabVIEW?). Deney başlatılmadı.") from error
            print("VNA VISA kilidi alınamadı (desteklenmiyor olabilir), kilitsiz devam:", error)
            return False

    def unlock(self):
        try:
            self.res.unlock()
        except Exception:
            pass

    def go_to_local(self):
        """Ön paneli serbest bırak (Remote kilidi kalksın; VNA başındaki kişi düğmeleri kullanabilsin)."""
        try:
            import pyvisa
            self.res.control_ren(pyvisa.constants.RENLineOperation.address_gtl)
        except Exception:
            pass

    # ---------------- helpers ----------------

    def error_check(self, context=""):
        error = self.query("SYST:ERR?").strip()
        if not error.startswith(("0", "+0")):
            raise RuntimeError(f"VNA SCPI error{' at ' + context if context else ''}: {error}")
        return error

    def rf_state(self):
        return bool(int(float(self.query("OUTP?").strip())))

    def set_rf(self, enabled, verify=True):
        enabled = bool(enabled)
        print(f">>> RF OUTPUT COMMAND: {'ON' if enabled else 'OFF'}")
        self.write(f"OUTP {'ON' if enabled else 'OFF'}")
        self.opc()
        if verify:
            actual = self.rf_state()
            print(">>> RF OUTPUT READBACK:", "ON" if actual else "OFF")
            if actual != enabled:
                raise RuntimeError(f"VNA RF output state verification failed. Requested={enabled}, Actual={actual}")
            return actual
        return None

    def rf_off(self, timeout_ms=10000):
        """Güvenli kapanış için RF OFF + doğrulama, kısa zaman aşımıyla: VNA ağdan düştüyse sonraki kapanış adımları
        (alan sıfırlama) dakikalarca beklemesin. Doğrulanamazsa hata."""
        with self.lock:
            old = self.res.timeout
            self.res.timeout = min(old, timeout_ms) if old else timeout_ms
            try:
                return self.set_rf(False)
            finally:
                self.res.timeout = old

    def verify_format(self, expected, context=""):
        raw = self.query(f"CALC{CHANNEL}:FORM?")
        actual, expected = normalize_format(raw), normalize_format(expected)
        if actual != expected:
            raise RuntimeError(f"VNA trace-format verification failed{' at ' + context if context else ''}: "
                               f"requested={expected}, actual={actual}, raw={raw!r}")
        return actual

    def catalog(self):
        clean = self.query(f"CALC{CHANNEL}:PAR:CAT?").strip().replace('"', "").strip()
        if not clean or clean.upper() in {"EMPTY", "NO CATALOG"}:
            return {}
        items = [item.strip() for item in clean.split(",") if item.strip()]
        return {name: p.upper() for name, p in zip(items[0::2], items[1::2])}

    # ---------------- setup ----------------

    def build_traces(self, selected):
        """Notebook setup_vna: Channel 1'deki BÜTÜN trace'leri siler, seçilenleri kurar
        (PAR:DEF -> TRAC:FEED -> PAR:SEL -> FORM), her formatı ve sonda kataloğu doğrular.
        1-4. trace pencere 1'e, 5-8. pencere 2'ye (E8364B tek pencerede fazlasını reddedebiliyor)."""
        validate_traces(selected)
        for name in self.catalog():
            self.write(f"CALC{CHANNEL}:PAR:DEL '{scpi_string(name, 'VNA trace adı')}'")
            self.opc()
        if self.catalog():
            raise RuntimeError("VNA'daki eski trace'ler silinemedi (CH1 kataloğu boşalmadı).")
        for window in (1, 2):
            if window == 2 and len(selected) <= 4:
                self.write("DISP:WIND2:STAT OFF")
                continue
            self.write(f"DISP:WIND{window}:STAT ON")
            for number in range(32, 0, -1):
                self.write(f"DISP:WIND{window}:TRAC{number}:DEL")
        self.write("*CLS")             # boş trace / olmayan pencere silmek hata kuyruğunu doldurabilir
        for number, name in enumerate(selected, start=1):
            parameter, fmt = TRACE_DEFINITIONS[name]
            window, slot = (1, number) if number <= 4 else (2, number - 4)
            self.write(f"CALC{CHANNEL}:PAR:DEF '{name}',{parameter}")
            self.write(f"DISP:WIND{window}:TRAC{slot}:FEED '{name}'")
            self.write(f"CALC{CHANNEL}:PAR:SEL '{name}'")
            self.write(f"CALC{CHANNEL}:FORM {fmt}")
            self.opc()
            self.error_check(name)
            self.verify_format(fmt, context=name)
        found = self.catalog()
        if found != {name: TRACE_DEFINITIONS[name][0] for name in selected}:
            raise RuntimeError(f"VNA trace kataloğu seçimle uyuşmuyor: {found}")

    def discover(self, cfg):
        """State dosyasını (açıksa) yükler. Trace seçildiyse (cfg.selected_traces) onları kurar; seçilmediyse
        VNA'daki mevcut trace'leri OLDUĞU GİBİ okur (silmez, kurmaz, pencerelere dokunmaz). Her trace'in
        S-parametresi ve formatı VNA'dan alınır; dosya/grafik adı CH1_<S>_<FORMAT>. cfg.traces bununla
        doldurulur ve döndürülür."""
        if cfg.use_state_recall:
            state_file = scpi_string(cfg.state_file, "VNA state dosyası")
            print("Recalling VNA state:", state_file)
            self.write(f"MMEM:LOAD '{state_file}'")
            self.opc()
            # State dosyası RF'yi ve sürekli taramayı açmış olabilir: ayarlar doğrulanana kadar kapalı kalsınlar
            self.set_rf(False)
            self.write(f"INIT{CHANNEL}:CONT OFF")
            self.opc()
        if cfg.selected_traces:
            print("Seçilen trace'ler kuruluyor:", ", ".join(cfg.selected_traces))
            self.build_traces(list(cfg.selected_traces))
        found = self.catalog()
        if not found:
            raise RuntimeError("VNA'da hiç trace yok. VNA'da ölçmek istediğin trace'leri aç, sonra deneyi başlat.")
        names = {}
        for actual, parameter in found.items():
            if parameter not in ("S11", "S21", "S12", "S22"):
                raise RuntimeError(f"VNA'daki '{actual}' trace'i {parameter} ölçüyor; sadece S11/S21/S12/S22 "
                                   "destekleniyor. VNA'dan kaldır ya da S-parametresine çevir.")
            self.write(f"CALC{CHANNEL}:PAR:SEL '{scpi_string(actual, 'VNA trace adı')}'")
            self.opc()
            fmt = normalize_format(self.query(f"CALC{CHANNEL}:FORM?"))
            if fmt not in TRACE_FORMAT_INFO:
                raise RuntimeError(f"VNA'daki '{actual}' trace'inin formatı ({fmt}) desteklenmiyor.")
            name = f"CH1_{parameter}_{fmt}"
            if name in names:
                raise RuntimeError(f"VNA'da {parameter} / {fmt} iki kez var ('{names[name]}' ve '{actual}'); "
                                   "aynı trace iki kez ölçülemez, birini kaldır.")
            names[name] = actual
        if cfg.selected_traces:        # dosya kolonları seçim sırasıyla (katalog sırası farklı olabilir)
            names = {name: names[name] for name in cfg.selected_traces}
        validate_traces(list(names))
        self.error_check("trace discovery")
        self.trace_map = names
        self._discovered = cfg
        cfg.traces = list(names)
        print(f"VNA trace'leri ({'kuruldu, doğrulandı' if cfg.selected_traces else 'VNA dan okundu'}):", ", ".join(f"{n} ('{a}')" for n, a in names.items()))
        return cfg.traces

    def setup(self, cfg, power_dbm=None):
        """Sweep ayarlarını RF KAPALIYKEN yazar, okuyup doğrular; RF ancak hepsi doğruysa açılır. Trace'lere dokunmaz
        (discover okur)."""
        power_dbm = cfg.rf_power_dbm if power_dbm is None else float(power_dbm)
        if power_dbm > cfg.max_source_power_dbm + 1e-12:
            raise RuntimeError(f"RF power {power_dbm:g} dBm exceeds software limit {cfg.max_source_power_dbm:g} dBm.")

        print("=" * 78)
        print("VNA SETUP")
        print("=" * 78)
        print("Address :", self.address)
        print("Device  :", self.query("*IDN?").strip())
        print("Options :", self.query("*OPT?").strip())

        if self._discovered is not cfg:
            self.discover(cfg)
        traces = list(cfg.traces)

        self.set_rf(False)
        self.write(f"INIT{CHANNEL}:CONT OFF")
        self.write(f"SENS{CHANNEL}:SWE:TYPE LIN")
        self.write(f"SENS{CHANNEL}:FREQ:CENT {cfg.center_ghz * 1e9}")
        self.write(f"SENS{CHANNEL}:FREQ:SPAN {cfg.span_ghz * 1e9}")
        self.write(f"SENS{CHANNEL}:SWE:POIN {cfg.points}")
        self.write(f"SENS{CHANNEL}:BAND {cfg.ifbw_hz}")
        self.write(f"SOUR{CHANNEL}:POW {power_dbm}")
        if cfg.averaging_on:
            self.write(f"SENS{CHANNEL}:AVER ON")
            self.write(f"SENS{CHANNEL}:AVER:COUN {cfg.averaging_count}")
        else:
            self.write(f"SENS{CHANNEL}:AVER OFF")
        self.opc()

        try:
            self.write(f"SENS{CHANNEL}:POW:ATT AREC,{cfg.rec_a_att_db}")
            self.write(f"SENS{CHANNEL}:POW:ATT BREC,{cfg.rec_b_att_db}")
            self.opc()
            print("Receiver A:", float(self.query(f"SENS{CHANNEL}:POW:ATT? AREC")), "dB")
            print("Receiver B:", float(self.query(f"SENS{CHANNEL}:POW:ATT? BREC")), "dB")
        except Exception as error:
            print("Receiver attenuation unavailable:", error)
            self.write("*CLS")

        self.error_check("settings")
        q = lambda cmd: float(self.query(f"{cmd}?"))
        actual = {
            "center_hz": q(f"SENS{CHANNEL}:FREQ:CENT"),
            "span_hz": q(f"SENS{CHANNEL}:FREQ:SPAN"),
            "start_hz": q(f"SENS{CHANNEL}:FREQ:STAR"),
            "stop_hz": q(f"SENS{CHANNEL}:FREQ:STOP"),
            "points": int(q(f"SENS{CHANNEL}:SWE:POIN")),
            "ifbw_hz": q(f"SENS{CHANNEL}:BAND"),
            "power_dbm": q(f"SOUR{CHANNEL}:POW"),
            "averaging": bool(int(q(f"SENS{CHANNEL}:AVER"))),
        }
        checks = {
            "CENTER": np.isclose(actual["center_hz"], cfg.center_ghz * 1e9),
            "SPAN": np.isclose(actual["span_hz"], cfg.span_ghz * 1e9),
            "POINTS": actual["points"] == cfg.points,
            "IFBW": np.isclose(actual["ifbw_hz"], cfg.ifbw_hz),
            "POWER": np.isclose(actual["power_dbm"], power_dbm),
            "POWER_LIMIT": actual["power_dbm"] <= cfg.max_source_power_dbm + 1e-12,
            "AVERAGING": actual["averaging"] == bool(cfg.averaging_on),
        }
        for key, ok in checks.items():
            print(f"{key:10s}: {'OK' if ok else 'MISMATCH'}")
        if not all(checks.values()):
            raise RuntimeError("One or more VNA settings do not match; RF was not turned on.")

        self.write("TRIG:SOUR MAN")
        self.write(f"INIT{CHANNEL}:CONT OFF")
        if cfg.averaging_on:
            self.write(f"SENS{CHANNEL}:AVER:CLE")
        self.write("FORM:DATA ASC")
        self.opc()
        self.error_check("final setup")

        self.set_rf(True)
        self.error_check("RF output ON")
        actual["rf_output_on"] = self.rf_state()
        if not actual["rf_output_on"]:
            raise RuntimeError("RF output turned OFF during VNA setup.")

        if self.note:
            self.write_note(self.note)     # kurulum pencereleri yeniden açtı: not görünür kalsın
        self.actual = actual
        self.traces = traces
        self.power_dbm = actual["power_dbm"]
        self.averaging = (bool(cfg.averaging_on), int(cfg.averaging_count))
        print("VNA SETUP COMPLETE ✅ RF OUTPUT VERIFIED ON ✅")
        return actual

    # ---------------- measure ----------------

    def get_power(self):
        return float(self.query(f"SOUR{CHANNEL}:POW?").strip())

    def set_power(self, requested_dbm, max_dbm, tol_db):
        requested_dbm = float(requested_dbm)
        if requested_dbm > max_dbm + 1e-12:
            raise RuntimeError(f"Requested {requested_dbm:.3f} dBm exceeds software limit {max_dbm:.3f} dBm.")
        self.write(f"SOUR{CHANNEL}:POW {requested_dbm}")
        self.opc()
        self.error_check(f"set power {requested_dbm:.3f} dBm")
        actual = float(self.query(f"SOUR{CHANNEL}:POW?").strip())
        print(f"VNA power requested = {requested_dbm:+.3f} dBm | actual = {actual:+.3f} dBm")
        if abs(actual - requested_dbm) > tol_db:
            raise RuntimeError(f"VNA source power readback mismatch: requested {requested_dbm:.3f}, actual {actual:.3f} dBm.")
        self.power_dbm = actual
        return actual

    def check_unchanged(self):
        """Her sweep'te: ön panelden ya da başka bir programdan ayar değiştirildi mi? Değiştiyse veri yanlış olur."""
        a = self.actual
        q = lambda cmd: float(self.query(f"{cmd}?").strip())
        if not self.rf_state():
            raise RuntimeError("VNA RF OUTPUT kapalı! (Ön panelden mi kapatıldı?) Ölçüm kaydedilmedi.")
        checks = {
            "start frekans": (q(f"SENS{CHANNEL}:FREQ:STAR"), a["start_hz"], 1.0),
            "stop frekans": (q(f"SENS{CHANNEL}:FREQ:STOP"), a["stop_hz"], 1.0),
            "nokta sayısı": (q(f"SENS{CHANNEL}:SWE:POIN"), a["points"], 0.5),
            "IFBW": (q(f"SENS{CHANNEL}:BAND"), a["ifbw_hz"], 1e-6 * a["ifbw_hz"]),
            "güç": (q(f"SOUR{CHANNEL}:POW"), self.power_dbm, 0.01),
        }
        changed = [f"{k}: {now:g} (beklenen {ref:g})" for k, (now, ref, tol) in checks.items() if abs(now - ref) > tol]
        if changed:
            note = self.read_note()
            who = (f"Ekrandaki not: \"{note}\"." if note.startswith(NOTE_PREFIX) and note != self.note
                   else "Ön panelden ya da başka bir programdan (LabVIEW, notebook) müdahale olabilir.")
            raise RuntimeError("VNA ayarı deney sırasında değişmiş! " + "; ".join(changed)
                               + f". {who} Ölçüm kaydedilmedi.")
        catalog = self.catalog()       # trace adı ve format aynı kalıp S-parametresi değişirse veri yanlış etiketlenirdi
        wrong = [f"{name}: VNA'daki '{self.trace_map[name]}' {catalog.get(self.trace_map[name], 'yok')} ölçüyor"
                 for name in self.traces if catalog.get(self.trace_map[name]) != TRACE_DEFINITIONS[name][0]]
        if wrong:
            raise RuntimeError("VNA trace'leri deney sırasında değişmiş! " + "; ".join(wrong) + ". Ölçüm kaydedilmedi.")

    def measure(self):
        """Tek sweep tetikler; (frekans_hz, {trace: dizi | {'real','imag'}}) döndürür."""
        print(">>> VNA MEASUREMENT START")
        with self.lock:      # tek sweep + okuma bölünmeden
            return self._measure()

    def _measure(self):
        averaging_on, averaging_count = self.averaging
        if averaging_on:
            self.write(f"SENS{CHANNEL}:AVER:CLE")
            for n in range(averaging_count):
                self.write(f"INIT{CHANNEL}:IMM")
                self.opc()
                print(f"    VNA sweep {n + 1}/{averaging_count}")
        else:
            self.write(f"INIT{CHANNEL}:IMM")
            self.opc()
        self.error_check("trigger")
        self.check_unchanged()

        points = int(self.actual["points"])
        frequency_hz = np.linspace(self.actual["start_hz"], self.actual["stop_hz"], points)
        data = {}
        for name in self.traces:
            _, fmt = TRACE_DEFINITIONS[name]
            self.write(f"CALC{CHANNEL}:PAR:SEL '{self.trace_map[name]}'")
            self.opc()
            self.error_check(f"{name} select")
            self.verify_format(fmt, context=f"{name} before FDATA")   # biri ön panelden formatı değiştirdiyse veri yanlış olur
            values = np.array(self.res.query_ascii_values(f"CALC{CHANNEL}:DATA? FDATA"), dtype=float)
            expected = points * TRACE_FORMAT_INFO[fmt]["values_per_point"]
            if len(values) != expected:
                raise RuntimeError(f"{name}: expected {expected} FDATA values, got {len(values)}.")
            data[name] = {"real": values[0::2], "imag": values[1::2]} if fmt == "POL" else values
        print(">>> VNA MEASUREMENT COMPLETE ✅")
        return frequency_hz, data
