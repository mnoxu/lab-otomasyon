# Cihaz testi: hiçbir ayarı değiştirmeden attoDRY, VNA ve kayıt klasörünü kontrol eder.
# Tek yan etki: VNA hata kuyruğu okunurken boşalır (okunan hatalar rapora yazılır).

import os
import shutil
import tempfile

import numpy as np

from .attodry import HW_AXIS_MAX_OE, HW_VECTOR_MAX_OE, MAGNET_TRIP_K, QUENCH_K


def run_checks(cfg, atto, vna):
    """[(seviye, ad, ayrıntı)] döndürür; seviye: 'ok' | 'warn' | 'bad'."""
    results = []
    status = {}

    def check(name, fn):
        try:
            level, detail = fn()
        except Exception as error:
            level, detail = "bad", f"{type(error).__name__}: {error}"
        results.append((level, name, detail))

    # ---- attoDRY
    def get_status():
        status.update(atto.snap())
        return "ok", "geliyor"

    def error_code():
        number = status.get("LastErrorNumber")
        return ("bad", f"#{number}: {status.get('LastErrorRecommendation')}") if number else ("ok", "yok")

    def quench():
        on = str(status.get("IsInQuenchState")).strip().lower() in {"true", "1", "yes"}
        return ("bad", "QUENCH durumunda!") if on else ("ok", "yok")

    def magnet_temp():
        value = float(status["MagnetTemperature"])
        limit = cfg.magnet_temp_max_k
        text = (f"{value:.3f} K (sınır {limit if limit is not None else '-'} K, acil durdurma {MAGNET_TRIP_K:g} K, "
                f"quench {QUENCH_K:g} K)")
        if not np.isfinite(value) or value > MAGNET_TRIP_K:
            return "bad", text
        if limit is not None and value > limit:
            return "warn", text
        return "ok", text

    def vti():
        value = atto.read_vti()
        return ("ok", f"{value:.3f} K") if np.isfinite(value) else ("warn", "okunamadı")

    def fields():
        values = {a: atto.read_field_oe(a) for a in "XYZ"}
        missing = [a for a, v in values.items() if v is None]
        if missing:
            return "bad", f"okunamadı: {', '.join(missing)}"
        text = ", ".join(f"B{a.lower()} = {v:+.1f}" for a, v in values.items()) + " Oe"
        if any(abs(v) > 5 for v in values.values()):
            return "warn", text + " (mıknatıs alan veriyor)"
        return "ok", text

    def limits():
        from .sweeps import axis_limit, check_limits, vector_limit
        check_limits(cfg)
        return "ok", (", ".join(f"{a}: {axis_limit(cfg, a):g}" for a in "XYZ") + f" Oe, vektör |B|: {vector_limit(cfg):g} Oe"
                      f" (donanım: X/Y {HW_AXIS_MAX_OE['X']:g}, Z {HW_AXIS_MAX_OE['Z']:g}, vektör {HW_VECTOR_MAX_OE:g})")

    check("attoDRY durum mesajı", get_status)
    if status:
        check("attoDRY hata kodu", error_code)
        check("Quench", quench)
        check("Sample sıcaklığı", lambda: ("ok" if np.isfinite(float(status["SampleTemperature"])) else "bad",
                                           f"{float(status['SampleTemperature']):.3f} K"))
        check("Mıknatıs sıcaklığı", magnet_temp)
    check("VTI sıcaklığı", vti)
    check("Mıknatıs alanı", fields)
    check("Eksen sınırları", limits)

    # ---- VNA
    def identity():
        idn = vna.query("*IDN?").strip()
        return ("ok" if "E836" in idn else "warn"), idn

    def error_queue():
        errors = []
        for _ in range(20):
            error = vna.query("SYST:ERR?").strip()
            if error.startswith(("0", "+0")):
                break
            errors.append(error)
        return ("warn", " | ".join(errors) + " (okundu, kuyruk boşaldı)") if errors else ("ok", "boş")

    def rf():
        return ("warn", "AÇIK") if vna.rf_state() else ("ok", "kapalı")

    def power():
        value = float(vna.query("SOUR1:POW?").strip())
        if value > cfg.max_source_power_dbm:
            return "warn", f"{value:g} dBm, Maks. kaynak gücü {cfg.max_source_power_dbm:g} dBm'den büyük"
        return "ok", f"{value:g} dBm"

    check("VNA kimliği", identity)
    check("VNA hata kuyruğu", error_queue)
    check("VNA RF çıkışı", rf)
    check("VNA kaynak gücü", power)

    # ---- kayıt klasörü
    def folder():
        os.makedirs(cfg.output_dir, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=cfg.output_dir, prefix=".yazma_testi_"):
            pass
        free = shutil.disk_usage(cfg.output_dir).free / 1e9
        return ("warn" if free < 5 else "ok"), f"{cfg.output_dir}: yazılabilir, {free:.1f} GB boş"

    check("Kayıt klasörü", folder)
    return results
