# Dört deneyi simülasyonda uçtan uca koşturur ve TXT satır sayılarını kontrol eder.
# Çalıştır: python test_sim.py

import os
import tempfile
import threading
import time

import numpy as np

from lab.config import Config
from lab.sim import FakeAtto, FakeVisa
from lab.vna import Vna
from lab import sweeps


def make(tmp, **kw):
    cfg = Config(**{**dict(output_dir=tmp, points=51, temp_poll_s=0.1, temp_thermal_lag_s=0, temp_stable_hits=2,
                           field_poll_s=0.05, field_settle_s=0, use_state_recall=False),
                    **kw})
    atto = FakeAtto().connect()
    atto.TAU_S = 0.3
    visa = FakeVisa(atto, sweep_s=0)
    # trace'ler VNA'da hazır (ad önemsiz: program S-parametresi + formatı VNA'dan okur)
    visa.preset_traces(("Tr1", "S21", "MLOG"), ("Tr2", "S21", "PHAS"), ("Tr3", "S21", "POL"),
                       ("Tr4", "S21", "GDEL"), ("Tr5", "S21", "SWR"))
    return cfg, atto, Vna("SIM", resource=visa)


def rows(path):
    with open(path, encoding="utf-8") as f:
        return f.read().splitlines()


def test_analysis():
    import numpy as np
    from lab.analysis import find_resonance, line_slice, map_grid, uniform_axis
    # serbest grafik: 2 tarama x 3 frekans, alan aşağı taranmış
    b = np.repeat([100.0, 50.0], 3)
    f = np.tile([1.0, 2.0, 3.0], 2)
    s = np.array([-1.0, -2, -3, -4, -5, -6])
    xs, ys, Z = map_grid(b, f, s, 3)
    assert list(xs) == [50, 100] and list(ys) == [1, 2, 3] and Z.shape == (3, 2) and Z[0, 0] == -4 and Z[2, 1] == -3
    xs2, ys2, Z2 = map_grid(f, b, s, 3)                             # X ↔ Y: haritanın devriği
    assert list(xs2) == [1, 2, 3] and np.array_equal(Z2, Z.T)
    for bad in ((b, s, f, 3), (b, f, s, 6)):                        # iki eksen de değişken / tek tarama
        try:
            map_grid(*bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    assert line_slice(f, s, 3, 1) == (slice(3, 6), 2)               # frekansa karşı: ikinci tarama
    assert line_slice(b, s, 3, 1) == (slice(1, 6, 3), 3)            # alana karşı: her taramanın 2. frekansı
    g, Zu = uniform_axis(np.array([0.0, 10, 30]), np.array([[1.0], [2], [3]]), 0)   # düzensiz aralık: en yakın ölçüm
    assert list(g) == [0, 10, 20, 30] and list(Zu[:, 0]) == [1, 2, 2, 3]
    f = np.linspace(12e9, 13e9, 2001)
    f0, width = 12.4e9, 20e6
    s = 1 - 0.8 / (1 + 2j * (f - f0) / width)                 # |S|² çukuru: FWHM = width
    r = find_resonance(f, 20 * np.log10(np.abs(s)), "MLOG")
    assert r["kind"] == "dip" and abs(r["f0"] - f0) < 1e6, r
    assert abs(r["fwhm"] / width - 1) < 0.03, r                # 1-|S|² Lorentz: FWHM = width
    peak = find_resonance(f, 1 / (1 + ((f - f0) / (width / 2)) ** 2), "MLIN")
    assert peak["kind"] == "peak" and abs(peak["f0"] - f0) < 1e6 and abs(peak["fwhm"] / width - 0.64) < 0.05, peak
    assert find_resonance(f, np.ones_like(f), "MLIN") is None
    # Lorentz fit: eğimli arka plan + gürültüde merkez, genişlik ve çizilen eğri doğru; istenmedikçe eski davranış
    from lab.analysis import signal_to_display, subtract_background
    power = 1 + 0.4 * (f - f0) / 1e9 - 0.6 / (1 + ((f - f0) / (width / 2)) ** 2)
    db = 10 * np.log10(power) + np.random.default_rng(1).normal(0, 0.02, f.size)
    fitted = find_resonance(f, db, "MLOG", fit=True)
    assert fitted["fit"] and abs(fitted["f0"] - f0) < 0.5e6 and abs(fitted["fwhm"] / width - 1) < 0.05, fitted
    assert np.allclose(signal_to_display(fitted["fit_model"], "MLOG"), 10 * np.log10(power), atol=0.2)
    assert "fit" not in find_resonance(f, db, "MLOG")
    flat = find_resonance(f[:40], db[:40], "MLOG", fit=True)        # rezonans yok: fit oturmaz, program bozulmaz
    assert flat is None or "fit" not in flat or flat["fwhm"] > 0, flat
    # arka plan çıkarma: 3 tam + yarım tarama (n = 3)
    z = np.concatenate([np.array([1.0, 2, 3]) + k for k in (0, 10, 20)] + [[31.0, 32]])
    assert list(subtract_background(z, 3, "ilk tarama")) == [0, 0, 0, 10, 10, 10, 20, 20, 20, 30, 30]
    assert list(subtract_background(z, 3, "son tarama")[:3]) == [-20, -20, -20]
    assert list(subtract_background(z, 3, "ortanca (bütün taramalar)")[3:6]) == [0, 0, 0]
    assert subtract_background(z, 3, "yok") is z
    print("OK analysis")


def test_helpers():
    pv, fv = sweeps.parse_values, sweeps.format_values
    assert pv("1.65, 3, 5") == [1.65, 3, 5]
    assert np.allclose(pv("1:2:0.5, 5"), [1, 1.5, 2, 5])
    assert np.allclose(pv("1:2:0.5, 2:3:0.5"), [1, 1.5, 2, 2.5, 3])      # sınırdaki tekrar atılır
    assert pv("2:10:4", as_int=True) == [2, 6, 10]
    default = [round(1.65 + 0.3 * i, 2) for i in range(52)]          # eski varsayılan liste
    assert fv(default) == "1.65:16.95:0.3" and np.allclose(pv(fv(default)), default), fv(default)
    # Sıcaklık: başlangıç/bitiş/adım; eski kayıtlardaki eşit aralıklı liste aralığa çevrilir, düzensiz liste kalır
    tp = sweeps.temperature_points
    assert np.allclose(tp(Config()), default)                          # yeni varsayılan = eski 52 nokta
    old = Config.from_dict({"temperature_points_k": default})
    assert (old.temp_start_k, old.temp_stop_k, old.temp_step_k, old.temperature_points_k) == (1.65, 16.95, 0.3, [])
    odd = Config.from_dict({"temperature_points_k": [1.65, 5, 10]})
    assert odd.temperature_points_k == [1.65, 5, 10] and tp(odd) == [1.65, 5, 10]
    one = Config.from_dict({"temperature_points_k": [4.2]})
    assert tp(one) == [4.2] and one.temperature_points_k == []
    assert np.allclose(tp(Config(temp_start_k=10, temp_stop_k=8, temp_step_k=-0.5)), [10, 9.5, 9, 8.5, 8])
    assert sweeps.preflight(Config(temp_start_k=2, temp_stop_k=3, temp_step_k=0.5), "temperature") == 3
    raises(sweeps.preflight, Config(temp_start_k=2, temp_stop_k=3, temp_step_k=-0.5), "temperature")
    assert fv([1.65, 2, 5]) == "1.65, 2, 5"
    for bad in ("1:2", "a, b", "1:2:-1"):
        try:
            pv(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    assert sweeps.safe_name(" YIG #3 / film ") == "YIG_3_film"
    cfg = Config(sample_name="YIG #3", output_dir="out")
    assert os.path.basename(sweeps.data_path(cfg, "field")).startswith("YIG_3_field_Z_")
    three = dict(axis_order=["Z", "X"], field_segments_oe={"X": [(0, 10, 10)], "Y": [], "Z": [(0, 20, 10)]})
    parts = sweeps.split_jobs(Config(data_file="a.txt", series="s", **three), "field")
    assert [(p.axis_order, p.data_file, p.series) for p in parts] == [(["Z"], "a_Z.txt", "s_Z"), (["X"], "a_X.txt", "s_X")]
    assert [sweeps.count_points(p, "field") for p in parts] == [3, 2]
    assert "_field_X_" in sweeps.data_path(sweeps.split_jobs(Config(sample_name="YIG", **three), "field")[1], "field")
    assert len(sweeps.split_jobs(Config(resume_file="yarim.txt", **three), "field")) == 1   # eski dosyaya devam
    assert len(sweeps.split_jobs(Config(**three), "vector")) == 1
    angles = dict(theta_start_deg=0, theta_stop_deg=45, theta_step_deg=22.5, phi_start_deg=0, phi_stop_deg=20, phi_step_deg=10)
    parts = sweeps.split_jobs(Config(**angles), "theta_phi")
    assert [(p.theta_start_deg, p.theta_stop_deg) for p in parts] == [(0, 0), (22.5, 22.5), (45, 45)]
    assert [sweeps.count_points(p, "theta_phi") for p in parts] == [3, 3, 3]
    assert "theta_phi_th22.5_" in sweeps.data_path(parts[1], "theta_phi")
    assert len(sweeps.split_jobs(Config(**{**angles, "phi_stop_deg": 0}), "theta_phi")) == 1   # tek φ: zaten tek tarama
    assert sweeps.format_duration(90 * 60) == "1 sa 30 dk" and sweeps.format_duration(300) == "5 dk"
    ps = sweeps.parse_segments
    assert ps("0,50,1000,100,3000") == [(0, 1000, 50), (1000, 3000, 100)]       # başla, adım, bitir, adım, bitir
    assert ps(" 0; 0.1 ,0.5 ") == [(0, 0.5, 0.1)] and ps(sweeps.format_segments(ps("100,-20,-100"))) == [(100, -100, -20)]
    assert len(sweeps.build_points(ps("0,50,1000,100,3000"))) == 21 + 20      # 1000 iki kez sayılmaz
    assert sweeps.build_points(ps("5")) == [5.0]
    gap = [(0, 100, 10), (200, 300, 50), (300, 300, 1)]          # eski kayıt: parçalar arası boşluk + tek nokta
    assert sweeps.build_points(ps(sweeps.format_segments(gap))) == sweeps.build_points(gap)
    for bad in ("", "0,1000", "0,0,1000", "0,-50,1000", "0,a,10", "0,nan,10", "0,50,1000,100"):
        try:
            ps(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    plan = sweeps.sweep_plan(Config(axis_order=["Z", "X"], field_segments_oe={"X": [(0, 10, 10)], "Y": [],
                                                                              "Z": [(0, 20, 10)]}), "field")[1]
    assert plan == [("Bz", [1, 2, 3], [0, 10, 20]), ("Bx", [4, 5], [0, 10])], plan       # numaralar eksenler boyunca sürer
    old = Config.from_dict({"b_start_oe": 5, "b_stop_oe": 50, "b_step_oe": 5})      # eski Vector kaydı
    assert old.b_segments_oe == [(5, 50, 5)]
    print("OK helpers")


def raises(fn, *args, text=""):
    try:
        fn(*args)
    except (ValueError, RuntimeError) as error:
        assert text in str(error), (text, str(error))
        return
    raise AssertionError(f"{fn.__name__}{args} hata vermedi")


def test_telegram():
    """Ağa çıkmadan: komut ayrıştırma, yetki, eski komutları yok sayma."""
    import time
    from lab import notify
    c = notify.command_of
    assert c("/durum") == "durum" and c("/Durum@kubitlab_bot ek") == "durum" and c("/status") == "durum"
    assert c("/sıcaklık") == "sicaklik" and c("/yardım") == "yardim" and c("/start") == "yardim"
    assert c("merhaba") is None and c("") is None and c(None) is None
    assert all(name.isascii() and name.islower() for name in notify.COMMANDS)    # Telegram kuralı

    sent, got = [], []
    real_reply, real_ids = notify.reply, list(notify.CHAT_IDS)
    notify.reply = lambda chat, text: sent.append((chat, text))
    notify.CHAT_IDS[:] = [111]
    try:
        bot = notify.Bot(lambda chat, command: got.append((chat, command)))
        now = int(time.time())
        msg = lambda chat, text, date=now: {"message": {"chat": {"id": chat}, "text": text, "date": date}}
        bot.handle(msg(111, "/durum"))
        bot.handle(msg(111, "/abort", date=now - 3600))        # program açılmadan önceki komut
        bot.handle(msg(999, "/abort"))                          # yetkisiz
        bot.handle(msg(999, "/abort"))                          # id'si bir kez söylenir
        bot.handle(msg(111, "selam"))
        assert got == [(111, "durum")], got
        assert len(sent) == 1 and sent[0][0] == 999 and "999" in sent[0][1], sent
    finally:
        notify.reply = real_reply
        notify.CHAT_IDS[:] = real_ids
    print("OK telegram")


def test_human_errors(tmp):
    """Yanlış girişler deney başlamadan yakalanmalı; dışarıdan müdahale ölçümü durdurmalı."""
    raises(sweeps.build_points, [(0, 10000, 0.001)], text="Çok fazla nokta")
    pf = sweeps.preflight
    lim = {"X": 500, "Y": 500, "Z": 1000}
    seg = {"X": [], "Y": [], "Z": [(0, 1500, 500)]}
    raises(pf, Config(axis_hard_limit_oe=lim, field_segments_oe=seg), "field", text="Z = 1500")
    assert pf(Config(axis_hard_limit_oe=lim, field_segments_oe={"X": [], "Y": [], "Z": [(0, 1000, 500)]}), "field") == 3
    raises(pf, Config(total_field_limit_oe=20, b_segments_oe=[(0, 30, 10)]), "vector", text="Toplam |B|")
    raises(pf, Config(rf_power_dbm=5), "field", text="Maks. kaynak")
    raises(pf, Config(power_stop_dbm=3), "power", text="Maks. kaynak")
    raises(pf, Config(temperature_points_k=[1.65, 500]), "temperature", text="1.3–300")
    raises(pf, Config(data_file="olcum:1.txt"), "field", text="karakter")
    raises(pf, Config(axis_hard_limit_oe=500), "field", text="Eksen sınırları")
    raises(pf, Config(points=2.5), "field", text="Nokta sayısı")             # elle bozulmuş json
    raises(pf, Config(averaging_on="false"), "field", text="Averaging")      # 'false' metni True sayılmamalı
    raises(pf, Config(ifbw_hz=float("nan")), "field", text="IF bant")
    raises(pf, Config(magnet_temp_max_k="5"), "field", text="sayı ya da boş")
    raises(pf, Config(adaptive_fine_step_oe=10), "field", text="kaba adımdan")   # varsayılan kaba adım 10 Oe
    assert pf(Config(axis_hard_limit_oe=None, adaptive_fine_step_oe=5), "field") == 4

    # VNA ön panelinden müdahale: frekans değişirse / RF kapanırsa ölçüm kaydedilmemeli
    cfg, atto, vna = make(tmp)
    vna.setup(cfg)
    vna.measure()                                   # değişiklik yok: geçer
    vna.res.s["CENT"] += 1e6
    raises(vna.measure, text="start frekans")
    vna.res.s["CENT"] -= 1e6
    vna.res.s["OUTP"] = 0
    raises(vna.measure, text="RF OUTPUT kapalı")
    raises(vna.setup, Config(rf_power_dbm=5, max_source_power_dbm=0, use_state_recall=False), text="software limit")

    # trace'ler VNA'dan okunur: ad önemsiz, VNA'ya dokunulmaz; desteklenmeyen / çift / boş durum deneyi başlatmaz
    cfg, atto, vna = make(tmp)
    before = (dict(vna.res.catalog), dict(vna.res.formats))
    assert vna.discover(cfg) == ["CH1_S21_MLOG", "CH1_S21_PHAS", "CH1_S21_POL", "CH1_S21_GDEL", "CH1_S21_SWR"]
    assert vna.trace_map["CH1_S21_POL"] == "Tr3" and (dict(vna.res.catalog), dict(vna.res.formats)) == before
    vna.res.preset_traces(("A", "S21", "MLOG"), ("B", "S21", "MLOG"))
    raises(vna.discover, cfg, text="iki kez")
    vna.res.preset_traces(("A", "R1", "MLOG"))
    raises(vna.discover, cfg, text="R1")
    vna.res.preset_traces()
    raises(vna.discover, cfg, text="hiç trace yok")
    # trace seçildiyse (SELECTED_TRACES): VNA'dakiler silinir, seçilenler seçim sırasıyla kurulur ve doğrulanır
    vna.res.preset_traces(("LabVIEW_1", "S11", "MLOG"))
    picked = ["CH1_S21_PHAS", "CH1_S11_MLOG", "CH1_S22_POL"]
    cfg.selected_traces = picked
    assert vna.discover(cfg) == picked and cfg.traces == picked, cfg.traces
    assert set(vna.res.catalog) == set(picked) and vna.res.formats["CH1_S22_POL"] == "POL"
    for bad, text in ((["CH1_S21_MLOG"] * 2, "iki kez"), (["CH1_S99_MLOG"], "Unknown"),
                      (list(sweeps.TRACE_DEFINITIONS)[:9], "En fazla 8")):
        raises(sweeps.preflight, Config(selected_traces=bad), "field", text=text)
    sweeps.preflight(Config(selected_traces=list(sweeps.TRACE_DEFINITIONS)[:8]), "field")
    cfg.selected_traces = []
    # attoDRY'den alan değiştirilirse ölçüm yapılmamalı; küçük gürültü sorun olmamalı
    exp = sweeps.Experiment(cfg, atto, vna)
    exp.check_field((0.1, -0.2, 100.3), (0, 0, 100))
    raises(exp.check_field, (0, 0, 250), (0, 0, 100), text="Z alanı")
    print("OK human errors / tampering")


def test_steps_and_checks(tmp):
    """Kuyruk yardımcı adımları ve cihaz testi."""
    import shutil
    from collections import namedtuple
    from lab.check import run_checks
    usage = namedtuple("usage", "total used free")
    shutil.disk_usage = lambda path: usage(500e9, 400e9, 100e9)      # test bilgisayarın gerçek boş diskine bağlı olmasın
    cfg, atto, vna = make(tmp, axis_hard_limit_oe={"X": 500, "Y": 500, "Z": 500})
    results = run_checks(cfg, atto, vna)
    assert all(level == "ok" for level, *_ in results), [r for r in results if r[0] != "ok"]
    assert len(results) == 13, len(results)
    vna.set_rf(True)
    atto.set_field_oe("Z", 30)
    import time
    time.sleep(0.6)
    warned = {name for level, name, _ in run_checks(Config(output_dir=tmp), atto, vna) if level == "warn"}
    assert warned == {"VNA RF çıkışı", "Mıknatıs alanı"}, warned      # sınır yoksa donanım sınırı: uyarı değil

    sweeps.run_step("Alanı sıfırla", None, cfg, atto, vna)
    assert all(abs(h) < 1.5 for h in atto.H.values())
    sweeps.run_step("RF kapat", None, cfg, atto, vna)
    assert not vna.rf_state()
    sweeps.run_step("Sıcaklığa git", 1.8, cfg, atto, vna)
    assert abs(atto.T - 1.8) < 0.05, atto.T
    start = time.monotonic()
    sweeps.run_step("Bekle", 0.01, cfg, atto, vna)          # 0.6 s
    assert 0.5 < time.monotonic() - start < 3
    raises(sweeps.check_step, "Bekle", 0, text="7 gün")
    raises(sweeps.check_step, "Sıcaklığa git", 500, text="1.3–300")
    threading.Timer(0.5, sweeps.STOP.set).start()          # ABORT beklemeyi kesmeli
    try:
        sweeps.run_step("Bekle", 1, cfg, atto, vna)
        raise AssertionError("abort ignored")
    except sweeps.Aborted:
        sweeps.STOP.clear()
    print("OK queue steps + device check")


def test_series(tmp):
    """Seri: dosya adı etiketi, _config.json'dan seriyi bulma, rezonans eğrileri ve CSV."""
    from lab.analysis import find_series, series_curves, write_series_csv
    folder = os.path.join(tmp, "seri")
    for index, power in enumerate((-27.0, -17.0), start=1):
        cfg, atto, vna = make(folder, temperature_mode="CHECK_ONLY", rf_power_dbm=power, points=201,
                              field_segments_oe={"X": [], "Y": [], "Z": [(0, 20, 10)]},
                              series="seri A", series_index=index, series_params=["rf_power_dbm"])
        sweeps.preflight(cfg, "field")
        path = sweeps.data_path(cfg, "field")
        assert os.path.basename(path).startswith("seri_A-0%d_field_" % index), path
        cfg.data_file = path
        os.makedirs(folder, exist_ok=True)
        cfg.save(os.path.splitext(path)[0] + "_config.json")
        sweeps.run("field", cfg, atto, vna)
    Config(series="").save(os.path.join(folder, "tek_config.json"))       # seri olmayan: katılmamalı
    with open(os.path.join(folder, "bozuk_config.json"), "w") as f:
        f.write("{bozuk")
    raises(sweeps.preflight, Config(series_index="3"), "field", text="series_index")

    found = find_series(folder)
    assert list(found) == ["seri A"] and [e[0] for e in found["seri A"]] == [1, 2], found
    curves = series_curves(found["seri A"])
    assert all("error" not in c for c in curves), curves
    assert [c["label"] for c in curves] == ["RF güç=-27", "RF güç=-17"], [c["label"] for c in curves]
    a, b = curves
    assert a["trace"] == "CH1_S21_MLOG" and a["x_label"] == "Bz_Oe" and len(a["x"]) == 3, a
    assert np.all(np.diff(a["f0"]) > 0), a["f0"]                     # sim: f0 alanla artar
    shift = np.mean(b["f0"] - a["f0"])                                  # sim: 2 MHz/dBm
    assert 10e6 < shift < 30e6, shift
    csv = os.path.join(folder, "ozet.csv")
    write_series_csv(csv, curves)
    lines = rows(csv)
    assert lines[0] == "sira,rf_power_dbm,Bz_Oe,f0_Hz,FWHM_Hz,Q" and len(lines) == 7, lines[:2]
    print("OK series")


def test_adaptive(tmp):
    """Adaptive alan: sadece rezonansın değiştiği aralıklar sıklaşır; sim'de ince noktalar dosyaya eklenir."""
    r = lambda f0, depth=0.5: {"f0": f0, "depth": depth}
    found = [(0, r(10e9)), (100, r(10e9 + 0.5e6)), (200, r(10e9 + 5e6)), (300, None), (400, None)]
    assert sweeps.adaptive_points(found, 50) == [250, 150], sweeps.adaptive_points(found, 50)
    assert sweeps.adaptive_points([(0, r(1e10, 0.5)), (100, r(1e10, 0.1))], 25) == [75, 50, 25]   # derinlik değişti
    assert sweeps.adaptive_points(found, 0) == []
    cfg, atto, vna = make(tmp, data_file="adaptive.txt", temperature_mode="CHECK_ONLY", adaptive_fine_step_oe=5,
                          field_segments_oe={"X": [], "Y": [], "Z": [(0, 20, 10)]})
    seen = []
    path = sweeps.run("field", cfg, atto, vna, on_point=seen.append)
    xs = [p["x"] for p in seen]
    assert xs[:3] == [0, 10, 20] and sorted(xs[3:]) == [5, 15], xs     # sim: f0 8 MHz/Oe kayar -> hepsi sıklaşır
    assert len(rows(path)) == 1 + 5 * cfg.points
    assert all(abs(h) < 1.5 for h in atto.H.values()) and not vna.rf_state()
    print("OK adaptive field")


def test_resume(tmp):
    """Kaldığı yerden devam: yarım dosyanın sonuna sadece kalan noktalar eklenir; sonuç tam ölçümle aynı düzende."""
    folder = os.path.join(tmp, "devam")
    kw = dict(temperature_mode="CHECK_ONLY", axis_order=["Z", "X"],
              field_segments_oe={"X": [(0, 20, 10)], "Y": [], "Z": [(0, 20, 10)]})
    cfg, atto, vna = make(folder, data_file="tam.txt", **kw)
    full = rows(sweeps.run("field", cfg, atto, vna))
    n = cfg.points
    half = os.path.join(folder, "yarim.txt")
    with open(half, "w", encoding="utf-8", newline="") as f:          # 4/6 nokta yazılmışken koptu
        f.write("\n".join(full[:1 + 4 * n]) + "\n")
    assert sweeps.done_points(half, n) == 4
    cfg, atto, vna = make(folder, resume_file=half, **kw)
    seen = []
    sweeps.run("field", cfg, atto, vna, on_point=seen.append)
    assert [(p["index"], p["x"]) for p in seen] == [(5, 10), (6, 20)], [(p["index"], p["x"]) for p in seen]
    out = rows(half)
    assert len(out) == len(full) and out[:1 + 4 * n] == full[:1 + 4 * n]
    bx = [round(float(out[1 + k * n].split()[3])) for k in range(6)]
    bz = [round(float(out[1 + k * n].split()[5])) for k in range(6)]
    assert bz == [0, 10, 20, 0, 0, 0] and bx == [0, 0, 0, 0, 10, 20], (bz, bx)
    assert all(abs(h) < 1.5 for h in atto.H.values()) and not vna.rf_state()
    assert sweeps.done_points(half, n) == 6
    raises(sweeps.check_resume, cfg, "field", text="devam edilecek nokta yok")
    with open(half, "a", encoding="utf-8") as f:                       # yarım yazılmış son nokta
        f.write(full[1] + "\n")
    raises(sweeps.done_points, half, n, text="yarım")
    raises(sweeps.check_resume, Config(**{**kw, "resume_file": half, "adaptive_fine_step_oe": 5}), "field",
           text="Adaptive")
    cfg, atto, vna = make(folder, resume_file=os.path.join(folder, "yok.txt"), **kw)
    try:
        sweeps.run("field", cfg, atto, vna)
        raise AssertionError("olmayan dosyaya devam edildi")
    except (FileNotFoundError, OSError):
        pass
    print("OK resume")


def test_vna_sharing(tmp):
    """LabVIEW vb. ile paylaşım: salt okunur durum, ekran notu, 'kullanımda' gerekçeleri, deney ortasında el koyma."""
    from lab.vna import busy_reasons, note_text, snapshot_changes
    me, other = "mert@LABPC", "ali@PC2"
    cfg, atto, vna = make(tmp)
    before = (dict(vna.res.s), dict(vna.res.catalog))
    snap = vna.snapshot()
    assert (dict(vna.res.s), dict(vna.res.catalog)) == before, "snapshot hiçbir ayarı değiştirmemeli"
    assert busy_reasons(snap, me) == [], snap                              # boş VNA: serbest

    vna.note = note_text(me, "Field")
    vna.write_note(vna.note)
    assert vna.read_note() == vna.note and vna.error_check() and len(vna.note) <= 50
    vna.setup(cfg)                                                         # kendi işimiz: RF açık, bizim not
    assert busy_reasons(vna.snapshot(), me) == []                          # kendi notumuz -> bizimdir
    assert any("ali" in r or "KULLANIMDA" in r for r in busy_reasons(vna.snapshot(), other))   # başkası için dolu
    long = "Mert_Babacan_ve_Maksut_Hoca@DESKTOP-AB12CD3"     # not 50 karakterde kesilir: uzun ad da bizim sayılmalı
    assert busy_reasons({"note": note_text(long, "Kuyruk 12 is"), "rf": True}, long) == []
    assert busy_reasons({"note": note_text(long, "Field")}, other) != []

    base = vna.snapshot()
    vna.res.labview_takeover()                                             # LabVIEW aldı (deney ortasında)
    raises(vna.measure, text="LabVIEW")                                    # ölçüm kaydedilmez, kim olabileceği yazar
    after = vna.snapshot()
    changes = " ".join(snapshot_changes(base, after))
    assert "trace" in changes and "sürekli tarama" in changes, changes
    reasons = " ".join(busy_reasons(after, me))       # bizim not hâlâ ekranda: yine de LabVIEW fark edilmeli
    assert "sürekli tarama" in reasons, reasons
    vna.note = ""
    vna.write_note("")
    reasons = " ".join(busy_reasons(vna.snapshot(), me))
    assert "sürekli tarama" in reasons and "RF" in reasons, reasons
    assert vna.lock_exclusive() is False                                   # sahte VISA'da kilit yok: kilitsiz devam
    print("OK VNA sharing (LabVIEW)")


def test_atto_watch():
    """attoDRY boşta izleme: dışarıdan setpoint / alan hedefi değişikliği yakalanır, bilinmeyen değer fark sayılmaz."""
    from lab.attodry import target_changes
    atto = FakeAtto().connect()
    base = atto.targets()
    assert set(base) == {"Sample setpoint (K)", "X alan hedefi (Oe)", "Y alan hedefi (Oe)", "Z alan hedefi (Oe)"}
    atto.request_status()
    assert target_changes(base, atto.targets()) == []                       # hiçbir şey değişmedi
    atto.external_change(10.0, 500.0)                                       # biri WebApp'ten değiştirdi
    atto.request_status()
    changes = " ".join(target_changes(base, atto.targets()))
    assert "Sample setpoint (K): 1.65 → 10" in changes and "Z alan hedefi (Oe): 0 → 500" in changes, changes
    assert target_changes({"Sample setpoint (K)": None}, {"Sample setpoint (K)": 5.0}) == []
    assert target_changes({"Z alan hedefi (Oe)": 10.0}, {"Z alan hedefi (Oe)": 10.3}) == []      # 0.5 Oe altı
    print("OK attoDRY idle watch")


def test_version_check(tmp):
    """Sürüm kontrolü: geçici 'GitHub' (bare repo) + iki kopya; biri gönderince diğeri 'güncelleme var' demeli."""
    import shutil
    import subprocess
    from lab import surum
    if shutil.which("git") is None:
        print("SKIP version check (git yok)")
        return
    run = lambda cwd, *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd,
                                         check=True, capture_output=True)
    origin, a, b = (os.path.join(tmp, n) for n in ("origin.git", "a", "b"))
    run(tmp, "init", "-q", "--bare", "-b", "main", origin)
    run(tmp, "clone", "-q", origin, a)
    with open(os.path.join(a, "x.txt"), "w") as f:
        f.write("1")
    run(a, "add", ".")
    run(a, "commit", "-q", "-m", "ilk")
    run(a, "push", "-q", "-u", "origin", "main")
    run(tmp, "clone", "-q", origin, b)
    real_root = surum.ROOT
    try:
        surum.ROOT = b
        assert surum.check()[0] == "ok", surum.check()
        with open(os.path.join(a, "x.txt"), "w") as f:
            f.write("2")
        run(a, "commit", "-q", "-am", "yeni özellik")
        run(a, "push", "-q")
        level, text, detail = surum.check()
        assert level == "old" and "1 yeni" in text and "yeni özellik" in detail, (level, text, detail)
        surum.ROOT = tmp                                   # git deposu olmayan klasör (ZIP gibi)
        assert surum.check()[0] == "warn"
    finally:
        surum.ROOT = real_root
    print("OK version check")


def test_magnet_limits(tmp):
    """9-1-1 T donanım sınırları: tek eksen X/Y 1 T, Z 9 T; vektörde |B| 1 T. Kullanıcı sınırı ancak daha küçük."""
    import time
    from lab.attodry import MAGNET_TRIP_K
    ct, pf = sweeps.check_target, sweeps.preflight
    ct(Config(), (0, 0, 90000))                                       # Z tek başına 9 T
    ct(Config(total_field_limit_oe=500), (0, 0, 1000))                # tek eksene toplam sınır uygulanmaz
    ct(Config(), (0.3, 0, 90000))                                     # 0.5 Oe altı 'sıfır' sayılır
    raises(ct, Config(), (0, 0, 90001), text="donanım")
    raises(ct, Config(), (10001, 0, 0), text="X ekseni")
    raises(ct, Config(), (0, 6000, 9000), text="vektör alan en fazla 1 T")
    raises(ct, Config(total_field_limit_oe=400), (300, 0, 300), text="Toplam |B|")
    raises(ct, Config(axis_hard_limit_oe={"X": 500}), (600, 0, 0), text="kullanıcı")    # eksik eksen = donanım
    ct(Config(axis_hard_limit_oe={"X": 500}), (0, 0, 50000))
    raises(ct, Config(), (float("nan"), 0, 0), text="sayı olmalı")    # NaN sınırları sessizce geçmesin
    raises(pf, Config(axis_hard_limit_oe={"X": 20000, "Y": None, "Z": None}), "field", text="donanım sınırından")
    raises(pf, Config(total_field_limit_oe=20000), "field", text="vektör sınırından")
    raises(pf, Config(magnet_temp_max_k=8.0), "field", text="quench")
    raises(pf, Config(field_segments_oe={"X": [], "Y": [], "Z": [(0, 95000, 5000)]}), "field", text="Z ekseni")
    raises(pf, Config(tp_b_oe=12000), "theta_phi", text="vektör")
    # süre tahmini rampayı içerir: 0 -> 400 -> 0 Oe = 800 Oe / 40 Oe/s = 20 s
    seg = Config(field_segments_oe={"X": [], "Y": [], "Z": [(0, 400, 400)]})
    assert abs(sweeps.ramp_s(seg, "field") - 20) < 1e-9, sweeps.ramp_s(seg, "field")

    cfg, atto, vna = make(tmp, field_timeout_s=1.0)
    exp = sweeps.Experiment(cfg, atto, vna)
    exp.set_axis("Z", 9000)
    raises(exp.set_axis, "X", 5000, text="vektör alan")            # diğer eksenin hedefiyle birlikte kontrol
    exp.set_axis("Z", 0)                                            # sıfıra indirmek her zaman serbest
    # zaman aşımına rampa payı eklenir: 1 s zaman aşımı + 120 Oe / 40 Oe/s x 1.5 = 5.5 s
    atto.H_target[0] = atto.H[0] = 0.0
    exp.set_axis("Z", 120)                                          # 120 Oe / 40 Oe/s = 3 s > 1 s zaman aşımı
    start = time.monotonic()
    exp.wait_axis_stable("Z", 120)
    assert time.monotonic() - start > 2.5
    exp.set_xyz((0, 0, 0))
    exp.wait_axis_stable("Z", 0)
    raises(exp.magnet_guard, MAGNET_TRIP_K + 0.1, float("nan"), text="son emniyet")   # ayar None olsa bile
    exp.magnet_guard(MAGNET_TRIP_K - 0.1, float("nan"))
    print("OK magnet hardware limits")


def test_history(tmp):
    """Ölçüm geçmişi: _sonuc.json yazılır, not sonucu silmez, klasör taraması + arama, eski ölçüm '?' görünür,
    karşılaştırma eğrisi seçilen etiketi alır."""
    import json
    import shutil
    from lab import gecmis
    from lab.analysis import find_series, series_curves
    folder = os.path.join(tmp, "gecmis")
    os.makedirs(folder)
    cfg, atto, vna = make(folder, sample_name="YIG-3", note="yeni kablo", temperature_mode="CHECK_ONLY",
                          field_segments_oe={"X": [], "Y": [], "Z": [(0, 10, 10)]})
    path = sweeps.run("field", cfg, atto, vna)
    cfg.data_file = path
    cfg.save(os.path.splitext(path)[0] + "_config.json")
    gecmis.write_result(path, kind="field", status="bitti", finished="2099-01-01 10:00", duration_s=125, points=2)
    gecmis.set_note(path, "  kablo oynadı  ")
    gecmis.write_result(path, status="bitti")                     # sonradan yazmak notu silmemeli
    assert gecmis.read_result(path)["note"] == "kablo oynadı"
    # eski ölçüm: _sonuc.json yok, tür dosya adından
    old = os.path.join(folder, "YIG-3_power_20261001_120000.txt")
    shutil.copy(path, old)
    with open(os.path.splitext(old)[0] + "_config.json", "w", encoding="utf-8") as f:
        json.dump({"sample_name": "YIG-3", "data_file": old}, f)
    with open(os.path.join(folder, "bozuk_config.json"), "w") as f:
        f.write("{yarım")
    entries = gecmis.scan(folder)
    assert [e["status"] for e in entries] == ["bitti", "?"], [(e["status"], e["date"]) for e in entries]
    new_e, old_e = entries
    assert new_e["kind"] == "field" and new_e["note"] == "kablo oynadı" and new_e["cfg_note"] == "yeni kablo"
    assert old_e["kind"] == "power" and old_e["note"] == ""
    assert gecmis.matches(new_e, "yig-3 KABLO") and not gecmis.matches(old_e, "kablo")
    assert gecmis.diff({"a": 1, "b": 2, "data_file": "x"}, {"a": 1, "b": 3, "c": 0, "data_file": "y"}) == \
        [("b", 2, 3), ("c", None, 0)]
    curves = series_curves([(1, new_e["path"], {**new_e["cfg"], "series_params": [], "_label": "dün"})])
    assert curves[0]["label"] == "dün" and "error" not in curves[0], curves[0]
    # yeni düzen: ölçüm klasöründe sadece veri, yan dosyalar _kayitlar'da; Geçmiş ve Seri özeti yine bulur
    tidy = os.path.join(tmp, "duzenli")
    os.makedirs(os.path.join(tidy, gecmis.SIDE_DIR))
    data = os.path.join(tidy, "YIG-3_field_Z_20261105_010101.txt")
    shutil.copy(path, data)
    cfg.data_file, cfg.series, cfg.series_index = data, "s", 1
    cfg.save(gecmis.side_path(data, "_config.json"))
    gecmis.write_result(data, kind="field", status="bitti")
    assert sorted(os.listdir(tidy)) == sorted([os.path.basename(data), gecmis.SIDE_DIR])
    entry = gecmis.scan(tidy)[0]
    assert entry["path"] == data and entry["status"] == "bitti" and entry["kind"] == "field", entry
    assert find_series(tidy)["s"][0][1] == data
    assert gecmis.guess_kind("a_theta_phi_th22.5_20261105_010101.txt") == "theta_phi"
    print("OK history + notes")


def test_ramp(tmp):
    """Programın alan rampası: hız x adım süresi kadar ara hedefler, hiçbir adım hızı aşmaz, ABORT ortada durdurur."""
    cfg, atto, vna = make(tmp, field_ramp_oe_s=20.0)
    exp = sweeps.Experiment(cfg, atto, vna)
    sweeps.RAMP_STEP_S = 0.01                        # 20 Oe/s x 0.01 s = 0.2 Oe'lik adımlar
    sent, send = [], atto.set_field_oe
    atto.set_field_oe = lambda axis, v, log=True: (sent.append((axis, v)), send(axis, v, log=log))
    exp.set_xyz((0, 0, 1.0))
    z = [v for a, v in sent if a == "Z"]
    assert len(z) == 5 and z[-1] == 1.0, z                       # 1 Oe / 0.2 Oe = 5 adım
    assert all(0 < b - a <= 0.2 + 1e-9 for a, b in zip([0.0] + z, z)), z
    assert {a for a, _ in sent[:-3]} == {"Z"}                    # ara adımlarda sadece değişen eksen; sonda üçü
    sent.clear()
    exp.set_xyz((0.6, 0, 0.6))                       # iki eksen birlikte; en çok değişen (X 0.6) hızı belirler
    assert [round(v, 9) for a, v in sent if a == "X"] == [0.2, 0.4, 0.6], sent
    assert [round(v, 4) for a, v in sent if a == "Z"] == [0.8667, 0.7333, 0.6], sent    # Z 1.0 -> 0.6 aynı 3 adımda
    raises(sweeps.field_rate, Config(field_ramp_oe_s=0), text="0'dan büyük")
    assert sweeps.field_rate(Config(field_ramp_oe_s=500)) == 40.0               # 40 Oe/s üst sınır
    raises(sweeps.preflight, Config(field_ramp_oe_s=50), "field", text="en fazla 40")
    sent.clear()
    threading.Timer(0.05, sweeps.STOP.set).start()
    try:
        exp.set_xyz((0, 0, 50.0))                    # 50 Oe = 250 adım; ortada durur
        raise AssertionError("ABORT rampayı durdurmadı")
    except sweeps.Aborted:
        pass
    sweeps.STOP.clear()
    assert 0 < len(sent) < 250 and 0 < exp.current_targets()["Z"] < 50, (len(sent), exp.current_targets())
    exp.zero_all()
    assert exp.current_targets() == {"X": 0.0, "Y": 0.0, "Z": 0.0}
    atto.set_field_oe = send
    print("OK field ramp")


FIELD_KW = dict(temperature_mode="CHECK_ONLY", field_segments_oe={"X": [], "Y": [], "Z": [(0, 10, 10)]})


def events_of(atto, vna):
    """Cihaza giden yazma komutları ve alan komutları, sırayla."""
    log, write, send = [], vna.res.write, atto.set_field_oe
    vna.res.write = lambda cmd: (log.append(cmd), write(cmd))[1]
    atto.set_field_oe = lambda axis, v, log_it=True, **k: (log.append(f"FIELD {axis} {v}"), send(axis, v, log=False))[1]
    return log


def hot_when(atto, event, **values):
    """event set olunca attoDRY durumunda verilen alanlar bu değerleri alır."""
    real = atto.snap
    atto.snap = lambda *a, **k: {**real(*a, **k), **(values if event.is_set() else {})}


def test_rf_off_failure(tmp):
    """F02: RF OFF komutu ya da doğrulaması başarısızsa iş başarılı dönmez; alan yine sıfırlanır."""
    for mode in ("komut", "readback"):
        cfg, atto, vna = make(tmp, data_file=f"rf_{mode}.txt", **FIELD_KW)
        armed, write, query = [], vna.res.write, vna.res.query

        def bad_write(cmd, write=write, mode=mode, armed=armed):
            if armed and mode == "komut" and cmd.upper() == "OUTP OFF":
                raise OSError("VISA timeout")
            write(cmd)

        def bad_query(cmd, query=query, mode=mode, armed=armed):
            return "1" if armed and mode == "readback" and cmd.strip().upper() == "OUTP?" else query(cmd)

        vna.res.write, vna.res.query = bad_write, bad_query
        try:
            sweeps.run("field", cfg, atto, vna, on_point=lambda p: armed.append(1))
            raise AssertionError(f"{mode}: RF açık kaldı ama run başarılı döndü")
        except sweeps.SafeStateError as error:
            assert "RF OFF" in str(error) and "DOĞRULANAMADI" in str(error), error
        assert all(abs(h) < 1.5 for h in atto.H.values()), f"{mode}: RF hatası alan sıfırlamayı engelledi"
    # alan sıfırı doğrulanamazsa da başarılı dönmez (RF yine kapanır)
    cfg, atto, vna = make(tmp, data_file="sifir.txt", field_timeout_s=1, **FIELD_KW)
    armed, read = [], atto.read_field_oe
    atto.read_field_oe = lambda axis, timeout=3.0: 30.0 if armed and axis == "Z" else read(axis, timeout)
    try:
        sweeps.run("field", cfg, atto, vna, on_point=lambda p: armed.append(1))
        raise AssertionError("alan inmedi ama run başarılı döndü")
    except sweeps.SafeStateError as error:
        assert "Z zero verification" in str(error), error
    assert not vna.rf_state()
    print("OK F02 RF OFF / alan doğrulanamazsa iş başarısız")


def test_guard_everywhere(tmp):
    """F03: mıknatıs koruması uzun rampada, beklemede, duraklamada, Power ve Temperature'da çalışır; tepki süresi sınırlı."""
    from lab.attodry import MAGNET_TRIP_K
    hot_value = {"MagnetTemperature": MAGNET_TRIP_K + 1}
    period, step = sweeps.GUARD_PERIOD_S, sweeps.RAMP_STEP_S
    sweeps.GUARD_PERIOD_S, sweeps.RAMP_STEP_S = 0.05, 0.01
    limit = 0.05 + 0.5 + 0.3       # periyot + bekleme dilimi + zamanlama payı
    try:
        # Rampanın ortası: 40 Oe/s x 0.01 s = 0.4 Oe/adım, 2000 Oe = 5000 adım; rampa bitmeden durmalı
        cfg, atto, vna = make(tmp)
        hot = threading.Event()
        hot_when(atto, hot, **hot_value)
        sent = events_of(atto, vna)
        exp = sweeps.Experiment(cfg, atto, vna)
        threading.Timer(0.2, hot.set).start()
        try:
            exp.set_xyz((0, 0, 2000.0))
            raise AssertionError("rampa aşırı sıcaklıkta durmadı")
        except RuntimeError as error:
            assert "son emniyet" in str(error), error
        done = time.monotonic()
        assert exp.current_targets()["Z"] < 2000, "rampa tamamlanmış"
        count = len(sent)
        assert time.monotonic() - done < 0.1 and len(sent) == count     # ihlalden sonra yeni komut yok

        def reacts(name, make_call):
            """hot sonrası limit içinde hata; çağrı 60 s sürecek bir bekleme."""
            cfg, atto, vna = make(tmp, temp_poll_s=60, field_poll_s=60, temp_thermal_lag_s=60)
            hot = threading.Event()
            hot_when(atto, hot, **hot_value)
            exp = sweeps.Experiment(cfg, atto, vna)
            threading.Timer(0.2, hot.set).start()
            start = time.monotonic()
            try:
                make_call(exp)
                raise AssertionError(f"{name}: koruma çalışmadı")
            except RuntimeError as error:
                assert "son emniyet" in str(error), (name, error)
            took = time.monotonic() - start - 0.2
            assert took < limit, f"{name}: tepki {took:.2f} s, üst sınır {limit:.2f} s"

        reacts("bekleme", lambda e: e.settle(60))
        reacts("sıcaklık bekleme", lambda e: e.goto_temperature(100))
        sweeps.PAUSE.set()
        try:
            reacts("duraklama", lambda e: e.checkpoint(1, 1))
        finally:
            sweeps.PAUSE.clear()

        def stable(e):
            e.atto.H_target[0] = 5000.0            # alan hedefe hiç oturmayacak kadar uzakta
            e.wait_axis_stable("Z", 5000.0)
        reacts("alan bekleme", stable)
    finally:
        sweeps.GUARD_PERIOD_S, sweeps.RAMP_STEP_S = period, step
    assert sweeps.GUARD_PERIOD_S <= 2.0 and sweeps.RAMP_STEP_S > 0   # tasarım sınırı: KULLANIM.md 13. bölüm

    # Power ve Temperature: birinci noktadan sonra ısınınca ikinci nokta ölçülmez, RF kapanır
    for kind, kw, x in (("power", dict(power_start_dbm=-20, power_stop_dbm=-18, power_step_db=1), "power"),
                        ("temperature", dict(temp_start_k=1.65, temp_stop_k=1.8, temp_step_k=0.15), "temperature")):
        cfg, atto, vna = make(tmp, data_file=f"sicak_{x}.txt", **kw)
        hot = threading.Event()
        hot_when(atto, hot, **hot_value)
        try:
            sweeps.run(kind, cfg, atto, vna, on_point=lambda p: hot.set())
            raise AssertionError(f"{kind}: 8 K'de bitti")
        except RuntimeError as error:
            assert "son emniyet" in str(error), error
        assert len(rows(os.path.join(tmp, f"sicak_{x}.txt"))) == 1 + cfg.points and not vna.rf_state(), kind
    # kapanış özel davranışı: sıcaklık yüksekken de alan sıfıra iner
    cfg, atto, vna = make(tmp, data_file="sicak_field.txt", **FIELD_KW)
    hot = threading.Event()
    hot_when(atto, hot, **hot_value)
    try:
        sweeps.run("field", cfg, atto, vna, on_point=lambda p: hot.set())
        raise AssertionError("field: 8 K'de bitti")
    except RuntimeError as error:
        assert "son emniyet" in str(error) and not isinstance(error, sweeps.SafeStateError), error
    assert all(abs(h) < 1.5 for h in atto.H.values()) and not vna.rf_state()
    print("OK F03 ortak mıknatıs koruması")


def test_invalid_sensors(tmp):
    """F04: None, NaN, sonsuz, metin ve eksik alan güvenlik kontrolünden geçemez; bayat durum da."""
    cfg, atto, vna = make(tmp)
    exp = sweeps.Experiment(cfg, atto, vna)
    good = atto.snap()
    for bad in (None, float("nan"), float("inf"), float("-inf"), "abc", True):
        raises(exp.check_sample, {**good, "SampleTemperature": bad}, 1.65, text="Sample sıcaklığı")
        raises(exp.magnet_temp, {**good, "MagnetTemperature": bad}, text="Mıknatıs sıcaklığı")
    raises(exp.check_sample, {k: v for k, v in good.items() if k != "SampleTemperature"}, 1.65, text="geçersiz")
    raises(exp.magnet_temp, {k: v for k, v in good.items() if k != "MagnetTemperature"}, text="geçersiz")
    raises(exp.magnet_guard, float("nan"), float("nan"), text="geçersiz")
    # uçtan uca: geçersiz ölçümle deney devam etmez, hiç nokta kaydedilmez
    for key, value in (("SampleTemperature", float("nan")), ("MagnetTemperature", float("nan")),
                       ("MagnetTemperature", float("inf")), ("SampleTemperature", None), ("MagnetTemperature", None)):
        cfg, atto, vna = make(tmp, **FIELD_KW)
        always = threading.Event()
        always.set()
        hot_when(atto, always, **{key: value})
        seen = []
        try:
            sweeps.run("field", cfg, atto, vna, on_point=seen.append)
            raise AssertionError((key, value))
        except RuntimeError as error:
            assert "geçersiz" in str(error), error
        assert not seen and not vna.rf_state(), (key, value)
    # alan NaN ise check_field'dan geçmemeli
    cfg, atto, vna = make(tmp)
    exp = sweeps.Experiment(cfg, atto, vna)
    atto.read_field_oe = lambda axis, timeout=3.0: float("nan")
    raises(exp.read_xyz, text="Could not read")
    # bayat durum: cevap gelmiş gibi görünse de eski veriyle karar verilmez
    cfg, atto, vna = make(tmp)
    exp = sweeps.Experiment(cfg, atto, vna)
    frozen = atto.snap()
    atto.snap = lambda *a, **k: dict(frozen)
    atto.status_time = time.monotonic() - sweeps.STATUS_MAX_AGE_S - 1
    raises(exp.checked_status, text="eski")
    print("OK F04 geçersiz sensör değerleri")


def test_external_targets(tmp):
    """F05: dışarıdan değişen alan hedefi yakalanır; yeni komut eski birleşimle kontrol edilmez."""
    cfg, atto, vna = make(tmp)
    exp = sweeps.Experiment(cfg, atto, vna)
    assert exp.current_targets() == {"X": 0.0, "Y": 0.0, "Z": 0.0}       # önbellek sıfır
    atto.external_change(1.65, 20000.0)                                   # biri WebApp'ten Z'yi 2 T yaptı
    sent = events_of(atto, vna)
    raises(exp.send_axis, "X", 100, text="dışarıdan")
    raises(exp.set_xyz, (100, 0, 0), text="dışarıdan")
    raises(exp.set_axis, "X", 100, text="dışarıdan")
    assert not [c for c in sent if c.startswith("FIELD")], sent           # komut gitmedi
    # yeni deney güncel birleşimi görür: X 100 + Z 2 T vektör sınırını aşar
    fresh = sweeps.Experiment(cfg, atto, vna)
    raises(fresh.set_axis, "X", 100, text="vektör")
    assert not [c for c in sent if c.startswith("FIELD")], sent
    # sıfır her zaman serbest; kapanış dışarıdan gelen hedefi de indirir
    fresh.zero_all()
    assert atto.H_target[0] == 0.0
    # kendi komutumuz yanlış alarm vermez (cevap gecikse de)
    cfg, atto, vna = make(tmp)
    exp = sweeps.Experiment(cfg, atto, vna)
    exp.set_axis("Z", 10)
    exp.set_axis("Z", 20)
    # set_xyz'nin son adımı değişmeyen eksenleri de gönderir: bu, dışarıdan değişikliği gizleyip üzerine yazmamalı
    atto.H_target[2] = 400.0                                              # X (id 2) dışarıdan, hemen komuttan sonra
    raises(exp.set_axis, "Z", 30, text="dışarıdan")
    assert atto.H_target[2] == 400.0
    # rampa sürerken öteki eksene dokunulursa durur
    period, step = sweeps.GUARD_PERIOD_S, sweeps.RAMP_STEP_S
    sweeps.GUARD_PERIOD_S, sweeps.RAMP_STEP_S = 0.05, 0.01
    try:
        cfg, atto, vna = make(tmp)
        exp = sweeps.Experiment(cfg, atto, vna)
        exp.set_xyz((0, 0, 0))
        exp.sent_at.clear()
        threading.Timer(0.2, lambda: atto.H_target.__setitem__(2, 700.0)).start()     # X (id 2) dışarıdan
        raises(exp.set_xyz, (0, 0, 2000.0), text="dışarıdan")
        # yolu vektör sınırını aşan rampa hiç başlamaz: Z yerinde kalır, komut gitmez
        cfg, atto, vna = make(tmp, total_field_limit_oe=50.0)
        atto.H_target[0] = atto.H[0] = 60.0
        exp = sweeps.Experiment(cfg, atto, vna)
        sent = events_of(atto, vna)
        raises(exp.set_xyz, (10, 0, 0), text="Toplam |B|")
        assert not sent and atto.H_target[0] == 60.0, sent[:3]
        exp.zero_all()                                                    # sıfırlama aynı yoldan engellenmez
        assert atto.H_target[0] == 0.0
        # sınırın altında kalan aynı tür rampa çalışır
        cfg, atto, vna = make(tmp)
        atto.H_target[0] = atto.H[0] = 20.0
        exp = sweeps.Experiment(cfg, atto, vna)
        exp.set_xyz((10, 0, 0))
        assert atto.H_target[2] == 10.0 and atto.H_target[0] == 0.0
    finally:
        sweeps.GUARD_PERIOD_S, sweeps.RAMP_STEP_S = period, step
    # hedef cevabı hiç gelmezse: ölçülen alanla karşılaştırır, hiç okunamazsa komut gitmez
    cfg, atto, vna = make(tmp)
    exp = sweeps.Experiment(cfg, atto, vna)
    exp.current_targets()
    atto.read_targets_oe = lambda: {"X": None, "Y": None, "Z": None}
    exp.set_axis("Z", 1.0)                                                # ölçülen alan hedefe yakın: geçer
    exp.sent_at.clear()
    atto.read_field_oe = lambda axis, timeout=3.0: None
    raises(exp.set_axis, "Z", 2.0, text="okunamadı")
    print("OK F05 dışarıdan değişen alan hedefi")


def test_shutdown_order(tmp):
    """F06: hata ve ABORT'ta RF OFF, alan sıfırlamasından önce gider."""
    for mode in ("hata", "abort"):
        cfg, atto, vna = make(tmp, data_file=f"sira_{mode}.txt", **FIELD_KW)
        log = events_of(atto, vna)
        mark, measure = [], vna.measure

        def failing(measure=measure, mark=mark):
            result = measure()
            mark.append(len(log))
            raise RuntimeError("ölçüm hatası")

        def stop(point, mark=mark):
            mark.append(len(log))
            sweeps.STOP.set()

        if mode == "hata":
            vna.measure = failing
        try:
            sweeps.run("field", cfg, atto, vna, on_point=None if mode == "hata" else stop)
            raise AssertionError(mode)
        except (RuntimeError, sweeps.Aborted):
            pass
        after = log[mark[0]:]
        assert after and after[0] == "OUTP OFF", (mode, after[:5])
        assert any(c.startswith("FIELD") for c in after[1:]), (mode, after)
        assert not vna.rf_state() and all(abs(h) < 1.5 for h in atto.H.values()), mode
    print("OK F06 RF OFF önce")


def test_zero_policy(tmp):
    """F07: return_field_to_zero sadece normal bitişi belirler; hata ve ABORT her zaman sıfırlar."""
    kw = dict(temperature_mode="CHECK_ONLY", b_segments_oe=[(10, 20, 10)], theta_deg=0, phi_deg=0)
    for flag in (True, False):
        for mode in ("normal", "hata", "abort"):
            cfg, atto, vna = make(tmp, data_file=f"politika_{flag}_{mode}.txt", return_field_to_zero=flag, **kw)
            if mode == "hata":
                def failing():
                    raise RuntimeError("ölçüm hatası")
                vna.measure = failing
            try:
                sweeps.run("vector", cfg, atto, vna, on_point=(lambda p: sweeps.STOP.set()) if mode == "abort" else None)
                assert mode == "normal", mode
            except (RuntimeError, sweeps.Aborted):
                assert mode != "normal", mode
            target = abs(atto.H_target[0])
            if mode == "normal" and not flag:
                assert abs(target - 20) < 1e-6, (flag, mode, target)    # hold: son hedefte kaldı
            else:
                assert target == 0.0, (flag, mode, target)
            assert not vna.rf_state(), (flag, mode)
    # Power mıknatısa komut göndermez: hatada da alana dokunmaz (komut göndermediği alanı sıfırlamaz)
    cfg, atto, vna = make(tmp, data_file="politika_power.txt", power_start_dbm=-20, power_stop_dbm=-18)
    atto.set_field_oe("Z", 15.0)
    def failing():
        raise RuntimeError("ölçüm hatası")
    vna.measure = failing
    raises(sweeps.run, "power", cfg, atto, vna, text="ölçüm hatası")
    assert atto.H_target[0] == 15.0
    print("OK F07 sıfırlama politikası")


def test_rf_after_verify(tmp):
    """F08: RF ancak ayarlar okunup doğrulandıktan sonra açılır."""
    # güç yazılamıyor (cihaz eski değerde kalıyor) ve yanlış okunuyor
    for mode in ("yazılamıyor", "yanlış okuma", "sınır üstü okuma"):
        cfg, atto, vna = make(tmp)
        write, query = vna.res.write, vna.res.query
        log = []

        def w(cmd, write=write, log=log, mode=mode):
            log.append(cmd)
            if mode == "yazılamıyor" and cmd.upper().startswith("SOUR1:POW"):
                return
            write(cmd)

        def q(cmd, query=query, mode=mode):
            if cmd.upper().startswith("SOUR1:POW?") and mode != "yazılamıyor":
                return "-3" if mode == "yanlış okuma" else "5"
            return query(cmd)

        vna.res.write, vna.res.query = w, q
        if mode == "yazılamıyor":
            vna.res.s["POW"] = -5.0
        raises(vna.setup, cfg)
        assert "OUTP ON" not in log and not vna.rf_state(), (mode, log)
    # sıra: bütün okumalar RF ON'dan önce
    cfg, atto, vna = make(tmp)
    order, write, query = [], vna.res.write, vna.res.query
    vna.res.write = lambda cmd: (order.append(cmd), write(cmd))[1]
    vna.res.query = lambda cmd: (order.append(cmd), query(cmd))[1]
    vna.setup(cfg)
    on = order.index("OUTP ON")
    assert all(any(c.startswith(q) for c in order[:on]) for q in ("SOUR1:POW?", "SENS1:FREQ:CENT?", "SENS1:SWE:POIN?"))
    assert order.index("OUTP OFF") < order.index(next(c for c in order if c.startswith("SOUR1:POW ")))
    assert vna.rf_state()
    # RF ve sürekli taramayı açan state dosyası
    cfg, atto, vna = make(tmp, use_state_recall=True, state_file=r"D:\recall_state3.cst")
    write, log = vna.res.write, []

    def w(cmd, write=write, res=vna.res, log=log):
        log.append(cmd)
        write(cmd)
        if cmd.startswith("MMEM:LOAD"):
            res.s.update(OUTP=1, CONT=1)

    vna.res.write = w
    vna.discover(cfg)
    assert vna.res.s["OUTP"] == 0 and vna.res.s["CONT"] == 0, vna.res.s
    assert log.index("OUTP OFF") == log.index(rf"MMEM:LOAD 'D:\recall_state3.cst'") + 1, log[:5]
    print("OK F08 RF doğrulamadan sonra")


def test_resume_rejects(tmp):
    """F09: eksik ya da uyumsuz dosyaya devam edilmez, dosya değişmez; geçerli devam tam ölçümle aynı düzende."""
    folder = os.path.join(tmp, "devam_red")
    kw = dict(temperature_mode="CHECK_ONLY", axis_order=["Z", "X"],
              field_segments_oe={"X": [(0, 20, 10)], "Y": [], "Z": [(0, 20, 10)]})
    cfg, atto, vna = make(folder, data_file="tam.txt", **kw)
    full = rows(sweeps.run("field", cfg, atto, vna))
    n, header = cfg.points, full[0]
    joined = lambda lines: "\n".join(lines) + "\n"
    cases = {
        "ilk sweep yarım": (joined(full[:1 + 2]), {}, "yarım"),
        "sonraki sweep yarım": (joined(full[:1 + n + 7]), {}, "yarım"),
        "son satır kesik": (joined(full[:1 + n]) + full[1 + n][:40], {}, "yarım"),
        "son satır kolon eksik": (joined(full[:1 + n]) + " ".join(full[1 + n].split()[:3]) + "\n", {}, "yarım"),
        "farklı points": (joined(full[:1 + 2 * n]), {"points": 21}, "frekans"),
        "çok points": (joined(full[:1 + 2 * n]), {"points": 201}, "yarım"),
        "farklı frekans": (joined(full[:1 + 2 * n]), {"center_ghz": 13.5}, "frekans"),
        "farklı hedef sırası": (joined(full[:1 + 4 * n]), {"axis_order": ["X", "Z"]}, "hedef sırasına"),
        "farklı trace": (joined(full[:1 + 2 * n]), {"selected_traces": ["CH1_S21_MLOG"]}, "trace"),
    }
    for name, (content, change, text) in cases.items():
        path = os.path.join(folder, "red.txt")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        c, atto, vna = make(folder, resume_file=path, **{**kw, **change})
        log = events_of(atto, vna)
        raises(sweeps.check_resume, c, "field", text=text)
        try:
            sweeps.run("field", c, atto, vna)
            raise AssertionError(f"{name}: devam edildi")
        except (ValueError, RuntimeError) as error:
            assert text in str(error), (name, error)
        with open(path, encoding="utf-8", newline="") as f:
            assert f.read() == content, f"{name}: reddedilen dosya değişti"
        assert not log, f"{name}: cihaza komut gitti: {log[:3]}"
    # deney türü farklı
    path = os.path.join(folder, "red.txt")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(joined(full[:1 + 2 * n]))
    raises(sweeps.check_resume, Config(resume_file=path, points=n, power_start_dbm=-10, power_stop_dbm=-5), "power",
           text="kolonlar")
    # _config.json'daki ayar farklıysa (IFBW frekans ekseninden görünmez)
    from lab import gecmis
    os.makedirs(os.path.join(folder, gecmis.SIDE_DIR), exist_ok=True)
    cfg.save(gecmis.side_path(path, "_config.json"))
    c, atto, vna = make(folder, resume_file=path, ifbw_hz=500.0, **kw)
    raises(sweeps.check_resume, c, "field", text="ifbw_hz")
    c, atto, vna = make(folder, resume_file=path, **kw)
    assert sweeps.check_resume(c, "field") == 2                             # ayarlar aynıysa kabul
    os.remove(gecmis.side_path(path, "_config.json"))
    # VNA dosyadakinden farklı bir aralıkta kurulduysa ilk noktadan önce durur, dosyaya yazmaz
    c, atto, vna = make(folder, resume_file=path, **kw)
    exp = sweeps.Experiment(c, atto, vna)
    exp.resume_range = (1.0, 2.0)
    vna.discover(c)
    raises(exp.setup_vna, text="devam edilen dosyadakiyle")
    print("OK F09 devam dosyası doğrulaması")


def test_build_points_tolerance():
    """F10: yüksek alanda ayrı noktalar birleşmez; uçlar, ters tarama, tek nokta, bitişik parçalar doğru."""
    bp = sweeps.build_points
    high = bp([(89999, 90000, 0.1)])
    assert len(high) == 11 and high[0] == 89999 and high[-1] == 90000, high
    assert np.allclose(np.diff(high), 0.1), high
    down = bp([(90000, 89999, -0.1)])
    assert len(down) == 11 and down[0] == 90000 and down[-1] == 89999, down
    assert bp([(90000, 90000.5, 0.1)])[-1] == 90000.5 and len(bp([(90000, 90000.5, 0.1)])) == 6
    assert bp([(90000, 90000, 0)]) == [90000.0] and bp([(90000, 90000, 5)]) == [90000.0]
    joined = bp([(89990, 90000, 2), (90000, 89990, -5)])
    assert joined == [89990, 89992, 89994, 89996, 89998, 90000, 89995, 89990], joined      # sınırdaki 90000 bir kez
    assert bp([(0, 0.3, 0.1), (0.3, 0.3, 0)]) == bp([(0, 0.3, 0.1)]) and len(bp([(0, 0.3, 0.1)])) == 4
    assert bp([(0, 1, 0.1)])[-1] == 1.0                                   # yuvarlama hedefi aşmaz
    assert max(bp([(0, 0.3, 0.1)])) <= 0.3
    for bad in ([(1e16, 1e16 + 100, 1)], [(0, float("inf"), 1)], [(0, float("nan"), 1)], [(0, 1)], [5], [("a", 1, 1)]):
        raises(bp, bad)
    # adaptive ve form dönüşümü de aynı toleransı kullanır
    r = lambda f0: {"f0": f0, "depth": 0.5}
    fine = sweeps.adaptive_points([(89999, r(1e10)), (90000, r(1e10 + 5e6))], 0.1)
    assert len(fine) == 9, fine
    assert bp(sweeps.parse_segments(sweeps.format_segments([(90000, 90000.5, 0.1)]))) == bp([(90000, 90000.5, 0.1)])
    print("OK F10 nokta üretimi")


def test_scpi_strings(tmp):
    """F11: state dosya yolu ve cihazdan okunan trace adı SCPI komutu oluşturamaz."""
    from lab.vna import ascii_text, scpi_string
    for good in (r"D:\recall_state3.cst", r"C:\Program Files\VNA\state 1.cst", "D:/a-b_c.csa"):
        assert scpi_string(good) == good
    for bad in ("a'b", 'a"b', "a;b", "a\rb", "a\nb", "a\tb", "x';*RST;'", "", "   ", "şçğ.cst"):
        raises(scpi_string, bad, text="geçersiz")
    for bad in ("x';OUTP ON;'", 'x"y', "x\ny"):
        cfg, atto, vna = make(tmp, use_state_recall=True, state_file=bad)
        log = events_of(atto, vna)
        raises(sweeps.preflight, cfg, "field", text="state")
        raises(vna.discover, cfg, text="state")
        raises(sweeps.run, "field", cfg, atto, vna, text="state")
        assert not log, log
    sweeps.preflight(Config(use_state_recall=True, state_file=r"D:\recall_state3.cst"), "field")
    sweeps.preflight(Config(use_state_recall=False, state_file="x';y"), "field")      # kullanılmıyorsa engellemez
    # cihazdan gelen trace adı
    cfg, atto, vna = make(tmp)
    vna.res.catalog = {"a'b": "S21"}
    vna.res.formats = {"a'b": "MLOG"}
    log = events_of(atto, vna)
    raises(vna.discover, cfg, text="trace adı")
    assert not log, log
    # ekran notu
    text = ascii_text('kişi"1\'\r\n;OUTP ON')
    assert not set("\"'\r\n") & set(text) and text.isascii(), text
    print("OK F11 SCPI metinleri")


def test_config_ranges(tmp):
    """F12: aralık dışı ayar, form olmadan da (Config, JSON, plan) cihaz komutu gitmeden reddedilir."""
    import json
    pf = sweeps.preflight
    for kw, text in ((dict(target_temp_k=399), "target_temp_k"), (dict(return_temp_k=399), "return_temp_k"),
                     (dict(temp_stable_hits=0), "temp_stable_hits"), (dict(field_stable_hits=0), "field_stable_hits"),
                     (dict(temp_tol_k=0.0), "temp_tol_k"), (dict(field_tol_oe=-1.0), "field_tol_oe"),
                     (dict(temp_poll_s=0.0), "temp_poll_s"), (dict(field_poll_s=-1.0), "field_poll_s"),
                     (dict(points=0), "points"), (dict(points=100000), "points"), (dict(ifbw_hz=0.0), "ifbw_hz"),
                     (dict(center_ghz=-1.0), "center_ghz"), (dict(span_ghz=-1.0), "span_ghz"),
                     (dict(averaging_count=0), "averaging_count"), (dict(magnet_temp_max_k=-1.0), "magnet_temp_max_k"),
                     (dict(total_field_limit_oe=-5.0), "total_field_limit_oe")):
        raises(pf, Config(**kw), "field", text=text)
        raises(sweeps.check_config, Config(**kw), text=text)
    for kind in sweeps.KINDS.values():
        pf(Config(power_stop_dbm=-20) if kind == "power" else Config(), kind)      # varsayılanlar geçerli
    path = os.path.join(tmp, "elle.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"target_temp_k": 399, "return_temp_k": 399, "temp_stable_hits": 0, "field_stable_hits": 0}, f)
    loaded = Config.load(path)
    raises(pf, loaded, "field", text="target_temp_k")
    cfg, atto, vna = make(tmp, target_temp_k=399, **{k: v for k, v in FIELD_KW.items()})
    log = events_of(atto, vna)
    raises(sweeps.run, "field", cfg, atto, vna, text="target_temp_k")
    assert not log, log
    raises(sweeps.run_step, "Sıcaklığa git", 399, Config(), atto, vna, text="1.3")
    raises(sweeps.check_temperature, 0.5, text="1.3")
    raises(sweeps.check_temperature, float("nan"), text="1.3")
    exp = sweeps.Experiment(Config(), atto, vna)
    raises(exp.goto_temperature, 399, text="1.3")
    assert not log, log
    # güvenli adımlar ayar hatasından etkilenmez
    cfg, atto, vna = make(tmp, target_temp_k=399)
    sweeps.run_step("RF kapat", None, cfg, atto, vna)
    print("OK F12 merkezi ayar doğrulaması")


def test_reply_matching():
    """F13: eski ya da gecikmiş cevap yeni isteğin cevabı sayılmaz."""
    from lab.attodry import AttoDRY, START_FUNC

    class Sio:
        connected = True
        on_emit = None

        def emit(self, event, payload=None):
            if self.on_emit:
                self.on_emit()

    atto = AttoDRY("sim")
    atto.sio = Sio()
    reply = lambda state, name=START_FUNC, iface="sample": {"result": {"func": name, "interface": iface, "state": state}}
    # önceden saklanan başarı cevabı
    atto._on_reply("exec", reply("eski"))
    assert atto.execute(START_FUNC, timeout=0.2, strict=False) is None
    atto._late.clear()
    try:
        atto._on_reply("exec", reply("eski"))
        atto.execute(START_FUNC, timeout=0.2)
        raise AssertionError("eski cevap kabul edildi")
    except TimeoutError:
        pass
    # zaman aşımına uğrayan isteğin cevabı sonradan gelir: sonraki isteğe sayılmaz, kendi cevabı alınır
    # (eski cevap önce gelir ve istek onunla bitebilirdi; yeni cevap 0.3 s sonra)
    atto.sio.on_emit = lambda: (atto._on_reply("exec", reply("gecikmiş")),
                                threading.Timer(0.3, atto._on_reply, ("exec", reply("yeni"))).start())
    assert atto.execute(START_FUNC, timeout=2)["state"] == "yeni"
    # aynı komuta ardışık istekler: her istek kendi cevabını alır
    states = iter(("bir", "iki"))
    atto.sio.on_emit = lambda: atto._on_reply("exec", reply(next(states)))
    assert atto.execute(START_FUNC, timeout=1)["state"] == "bir"
    assert atto.execute(START_FUNC, timeout=1)["state"] == "iki"
    # gecikmeli gelen ama isteğe ait cevap (başka iş parçacığından)
    atto.sio.on_emit = lambda: threading.Timer(0.2, atto._on_reply, ("exec", reply("geç"))).start()
    assert atto.execute(START_FUNC, timeout=2)["state"] == "geç"
    # başka arayüzün cevabı kabul edilmez; arayüz yazmayan cevap edilir
    atto._late.clear()
    atto.sio.on_emit = lambda: atto._on_reply("exec", reply("vti", iface="vti"))
    assert atto.execute(START_FUNC, timeout=0.2, strict=False) is None
    atto._late.clear()
    atto.sio.on_emit = lambda: atto._on_reply("exec", {"result": {"func": START_FUNC, "state": "adsız"}})
    assert atto.execute(START_FUNC, timeout=1)["state"] == "adsız"
    # get: değer ve zaman aşımı
    atto.sio.on_emit = lambda: atto._on_reply("get", {"result": {"prop": "P", "interface": "sample", "value": 7}})
    assert atto.get("P", timeout=1) == 7
    atto.sio.on_emit = None
    assert atto.get("P", timeout=0.2) is None
    # geç cevap kaydı süresiz değil: cevap hiç gelmediyse sonraki isteği sonsuza kadar bozmaz
    atto.LATE_REPLY_S = 0.05
    assert atto.get("Q", timeout=0.1) is None
    time.sleep(0.1)
    atto.sio.on_emit = lambda: atto._on_reply("get", {"result": {"prop": "Q", "interface": "sample", "value": 3}})
    assert atto.get("Q", timeout=1) == 3
    # güncel alan hedefi: istekten önceki cevap sayılmaz
    atto.sio.on_emit = None
    atto.setpoint_t = {i: (0.5, 0.0) for i in (0, 1, 2)}
    assert atto.read_targets_oe(timeout=0.1) == {"X": None, "Y": None, "Z": None}
    print("OK F13 cevap eşleştirme")


def test_trace_parameter(tmp):
    """F14: ad ve format aynı kalıp S-parametresi değişirse veri yanlış etiketle kaydedilmez."""
    cfg, atto, vna = make(tmp)
    vna.setup(cfg)
    vna.measure()
    vna.res.catalog["Tr1"] = "S11"
    raises(vna.measure, text="S11")
    vna.res.catalog["Tr1"] = "S21"
    vna.measure()
    del vna.res.catalog["Tr1"]
    raises(vna.measure, text="yok")
    cfg, atto, vna = make(tmp, data_file="etiket.txt", temperature_mode="CHECK_ONLY",
                          field_segments_oe={"X": [], "Y": [], "Z": [(0, 20, 10)]})
    seen = []

    def change(point, vna=vna):
        seen.append(point)
        vna.res.catalog["Tr1"] = "S11"

    raises(sweeps.run, "field", cfg, atto, vna, change, text="S11")
    assert len(seen) == 1 and len(rows(os.path.join(tmp, "etiket.txt"))) == 1 + cfg.points
    print("OK F14 trace S-parametresi")


def test_abort_during_shutdown(tmp):
    """Normal biten işin güvenli kapanışı sırasında basılan ABORT kaybolmaz: iş biter, STOP set kalır, kuyruk durur."""
    cfg, atto, vna = make(tmp, data_file="abort_kapanis.txt", **FIELD_KW)
    rf_off = vna.rf_off

    def pressed():
        rf_off()
        sweeps.STOP.set()              # kullanıcı tam RF OFF sırasında ABORT'a bastı

    vna.rf_off = pressed
    sweeps.run("field", cfg, atto, vna)
    assert sweeps.STOP.is_set(), "kapanıştaki ABORT kayboldu: kuyruk sonraki işe geçerdi"
    assert len(rows(os.path.join(tmp, "abort_kapanis.txt"))) == 1 + 2 * cfg.points      # iş yine de tam bitti
    assert not vna.rf_state() and all(abs(h) < 1.5 for h in atto.H.values())
    cfg, atto, vna = make(tmp, data_file="abort_yok.txt", **FIELD_KW)
    sweeps.run("field", cfg, atto, vna)
    assert not sweeps.STOP.is_set()                          # ABORT basılmadıysa STOP kendiliğinden set olmaz
    cfg, atto, vna = make(tmp)                               # kuyruk adımı "Alanı sıfırla" da isteği korur
    send = atto.set_field_oe
    atto.set_field_oe = lambda *a, **k: (sweeps.STOP.set(), send(*a, **k))[1]
    sweeps.run_step("Alanı sıfırla", None, cfg, atto, vna)
    assert sweeps.STOP.is_set()
    sweeps.STOP.clear()
    print("OK kapanışta ABORT kaybolmaz")


def test_temperature_return(tmp):
    """Yarıda kalan Temperature taraması numuneyi sıcak bırakmaz: 'Bitince geri dön' açıksa setpoint dönüş sıcaklığına."""
    kw = dict(temp_start_k=5.0, temp_stop_k=9.0, temp_step_k=2.0, return_temp_k=1.65)
    for flag in (True, False):
        cfg, atto, vna = make(tmp, data_file=f"donus_{flag}.txt", return_to_start_temp=flag, **kw)
        try:
            sweeps.run("temperature", cfg, atto, vna, on_point=lambda p: sweeps.STOP.set())
            raise AssertionError("ABORT edilmedi")
        except sweeps.Aborted:
            pass
        assert atto.setpoint == (1.65 if flag else 5.0), (flag, atto.setpoint)
        assert not vna.rf_state(), flag
    sweeps.STOP.clear()
    print("OK Temperature yarıda kalınca dönüş sıcaklığı")


def test_safety(tmp):
    test_rf_off_failure(tmp)
    test_guard_everywhere(tmp)
    test_invalid_sensors(tmp)
    test_external_targets(tmp)
    test_shutdown_order(tmp)
    test_zero_policy(tmp)
    test_rf_after_verify(tmp)
    test_resume_rejects(tmp)
    test_build_points_tolerance()
    test_scpi_strings(tmp)
    test_config_ranges(tmp)
    test_reply_matching()
    test_trace_parameter(tmp)
    test_abort_during_shutdown(tmp)
    test_temperature_return(tmp)


def main():
    assert sweeps.build_points([(0, 30, 10), (30, -10, -20)]) == [0, 10, 20, 30, 10, -10]
    assert sweeps.build_points([(5, 5, 0)]) == [5]
    test_analysis()
    test_helpers()
    test_telegram()
    test_atto_watch()

    with tempfile.TemporaryDirectory() as tmp:
        test_ramp(tmp)
        sweeps.RAMP_STEP_S = 1e9       # diğer testlerde programın rampası tek adım (hedef doğrudan; eski davranış)
        test_human_errors(tmp)
        test_history(tmp)
        test_magnet_limits(tmp)
        test_steps_and_checks(tmp)
        test_series(tmp)
        test_adaptive(tmp)
        test_resume(tmp)
        test_vna_sharing(tmp)
        test_version_check(tmp)
        test_safety(tmp)
        cases = {
            "field": (dict(temperature_mode="CHECK_ONLY", axis_order=["Z", "X"],
                           field_segments_oe={"X": [(0, 10, 10)], "Y": [], "Z": [(0, 20, 10)]}), 5),
            "vector": (dict(temperature_mode="CHECK_ONLY", b_segments_oe=[(0, 20, 10)]), 3),
            "theta_phi": (dict(temperature_mode="CHECK_ONLY", tp_b_oe=20, theta_start_deg=0, theta_stop_deg=90,
                               theta_step_deg=45, phi_start_deg=0, phi_stop_deg=90, phi_step_deg=90), 6),
            "power": (dict(power_start_dbm=-10, power_stop_dbm=-8), 3),
            "temperature": (dict(temperature_points_k=[1.65, 1.8]), 2),
        }
        for kind, (kw, n_points) in cases.items():
            cfg, atto, vna = make(tmp, data_file=f"{kind}.txt", **kw)
            seen = []
            path = sweeps.run(kind, cfg, atto, vna, on_point=seen.append)
            lines = rows(path)
            header = lines[0].split()
            assert len(lines) == 1 + n_points * cfg.points, (kind, len(lines))
            assert len(lines[1].split()) == len(header), kind
            assert "CH1_S21_POL_REAL" in header and "CH1_S21_POL_IMAG" in header
            assert len(seen) == n_points and seen[-1]["index"] == n_points
            assert sweeps.count_points(cfg, kind) == n_points, (kind, sweeps.count_points(cfg, kind))
            est, real = sweeps.estimate_bytes(cfg, kind), os.path.getsize(path)
            assert 0.5 < est / real < 2, (kind, est, real)
            assert sweeps.estimate_s(cfg, kind) > 0
            assert not vna.rf_state(), f"{kind}: RF left ON"
            if kind == "theta_phi":   # θ dış, φ iç döngü; her nokta cfg.points satır
                angles = [tuple(float(v) for v in lines[1 + i * cfg.points].split()[4:6]) for i in range(n_points)]
                assert angles == [(0, 0), (0, 90), (45, 0), (45, 90), (90, 0), (90, 90)], angles
            if kind in ("field", "vector", "theta_phi"):
                assert all(abs(atto.H[i]) < 1.5 for i in atto.H), f"{kind}: magnet not zeroed"
            # Görüntüleyici aynı dosyayı geri okuyabilmeli
            from lab.analysis import read_txt, split_points
            fixed, names, pts = split_points(*read_txt(path))
            from lab.analysis import default_x
            spread = {c: float(np.ptp([p[0][c] for p in pts])) for c in fixed}
            expected = {"field": "Bz_Oe", "vector": "Bmag_Target_Oe", "theta_phi": "Theta_Target_deg",
                        "power": "RequestedPower_dBm", "temperature": "TargetTemp_K"}[kind]
            assert default_x(fixed, spread) == expected, (kind, default_x(fixed, spread))
            assert len(pts) == n_points and "CH1_S21_POL" in names and "CH1_S21_MLOG" in names, (kind, names)
            assert isinstance(pts[0][2]["CH1_S21_POL"], dict) and len(pts[0][1]) == cfg.points
            print(f"OK {kind}: {n_points} points, {len(lines) - 1} rows")
            # F09: her deney türünde geçerli devam, tam ölçümle aynı düzende
            half = os.path.join(tmp, f"{kind}_yarim.txt")
            with open(half, "w", encoding="utf-8", newline="") as f:
                f.write("\n".join(lines[:1 + cfg.points]) + "\n")
            cfg2, atto2, vna2 = make(tmp, resume_file=half, **kw)
            sweeps.run(kind, cfg2, atto2, vna2)
            again = rows(half)
            assert len(again) == len(lines) and again[:1 + cfg.points] == lines[:1 + cfg.points], kind
            assert sweeps.done_points(half, cfg.points) == n_points, kind

        # Mevcut dosyanın üzerine yazmamalı
        cfg, atto, vna = make(tmp, data_file="field.txt", temperature_mode="CHECK_ONLY")
        try:
            sweeps.run("field", cfg, atto, vna)
            raise AssertionError("overwrite allowed")
        except FileExistsError:
            print("OK no-overwrite")

        # ABORT: magnet sıfırlanmalı, RF kapanmalı
        cfg, atto, vna = make(tmp, data_file="abort.txt", temperature_mode="CHECK_ONLY",
                              field_segments_oe={"X": [], "Y": [], "Z": [(0, 200, 10)]})
        threading.Timer(1.5, sweeps.STOP.set).start()
        try:
            sweeps.run("field", cfg, atto, vna)
            raise AssertionError("abort ignored")
        except sweeps.Aborted:
            pass
        assert not vna.rf_state() and all(abs(h) < 1.5 for h in atto.H.values())
        print("OK abort -> zero + RF off")

        # PAUSE: duraklamalı, RESUME sonrası bitmeli
        cfg, atto, vna = make(tmp, data_file="pause.txt", temperature_mode="CHECK_ONLY",
                              field_segments_oe={"X": [], "Y": [], "Z": [(0, 20, 10)]})
        steps = []
        sweeps.PAUSE.set()
        threading.Timer(3.0, sweeps.PAUSE.clear).start()      # hazırlıktan (~2 s) sonra kalksın
        sweeps.run("field", cfg, atto, vna, on_step=lambda name, detail: steps.append(name))
        assert "Duraklatıldı" in steps and "VNA" in steps and steps[-1] == "Güvenli kapanış", set(steps)
        assert len(rows(os.path.join(tmp, "pause.txt"))) == 1 + 3 * cfg.points
        print("OK pause/resume + steps")


if __name__ == "__main__":
    main()
