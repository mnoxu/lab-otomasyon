# Dört deneyi simülasyonda uçtan uca koşturur ve TXT satır sayılarını kontrol eder.
# Çalıştır: python test_sim.py

import os
import tempfile
import threading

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
    assert sweeps.done_points(half) == 4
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
    assert sweeps.done_points(half) == 6
    raises(sweeps.check_resume, cfg, "field", text="devam edilecek nokta yok")
    with open(half, "a", encoding="utf-8") as f:                       # yarım yazılmış son nokta
        f.write(full[1] + "\n")
    raises(sweeps.done_points, half, text="yarım")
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
