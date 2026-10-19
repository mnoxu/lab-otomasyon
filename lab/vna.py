# Agilent E8364B sürücüsü (notebook CELL 5 + trigger_and_read_vna).

import threading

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
        raise ValueError("At most 8 traces (2 windows x 4) are supported.")
    for name in traces:
        if name not in TRACE_DEFINITIONS:
            raise ValueError(f"Unknown trace: {name}")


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
        self.power_dbm = None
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

    def setup(self, cfg, power_dbm=None):
        """Trace'leri kurar, sweep ayarlarını yazar ve doğrular, RF'yi açar."""
        traces = list(cfg.traces)
        validate_traces(traces)
        power_dbm = cfg.rf_power_dbm if power_dbm is None else float(power_dbm)
        if power_dbm > cfg.max_source_power_dbm + 1e-12:
            raise RuntimeError(f"RF power {power_dbm:g} dBm exceeds software limit {cfg.max_source_power_dbm:g} dBm.")

        print("=" * 78)
        print("VNA SETUP")
        print("=" * 78)
        print("Address :", self.address)
        print("Device  :", self.query("*IDN?").strip())
        print("Options :", self.query("*OPT?").strip())

        if cfg.use_state_recall:
            print("Recalling VNA state:", cfg.state_file)
            self.write(f"MMEM:LOAD '{cfg.state_file}'")
            self.opc()

        for name in list(self.catalog()):
            self.write(f"CALC{CHANNEL}:PAR:DEL '{name}'")
            self.opc()
        if self.catalog():
            raise RuntimeError("Could not clear CH1 measurement catalog.")

        # 1-4 trace -> pencere 1, 5-8 -> pencere 2 (E8364B tek pencerede fazlasını reddedebiliyor)
        for window in (1, 2):
            if window == 2 and len(traces) <= 4:
                try:
                    self.write("DISP:WIND2:STAT OFF")
                except Exception:
                    pass
                continue
            self.write(f"DISP:WIND{window}:STAT ON")
            for trace_number in range(32, 0, -1):
                self.write(f"DISP:WIND{window}:TRAC{trace_number}:DEL")
        self.write("*CLS")

        print("Creating traces:")
        for number, name in enumerate(traces, start=1):
            parameter, fmt = TRACE_DEFINITIONS[name]
            window, slot = (1, number) if number <= 4 else (2, number - 4)
            print(f"  {name} | {parameter} | {fmt} | window {window}")
            self.write("*CLS")
            self.write(f"CALC{CHANNEL}:PAR:DEF '{name}',{parameter}")
            self.write(f"DISP:WIND{window}:TRAC{slot}:FEED '{name}'")
            self.write(f"CALC{CHANNEL}:PAR:SEL '{name}'")
            self.write(f"CALC{CHANNEL}:FORM {fmt}")
            self.opc()
            self.error_check(name)
            self.verify_format(fmt, context=name)

        if set(self.catalog()) != set(traces):
            raise RuntimeError("VNA catalog does not match selected traces.")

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

        self.set_rf(True)
        self.error_check("RF output ON")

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
            "rf_output_on": self.rf_state(),
        }
        checks = {
            "CENTER": np.isclose(actual["center_hz"], cfg.center_ghz * 1e9),
            "SPAN": np.isclose(actual["span_hz"], cfg.span_ghz * 1e9),
            "POINTS": actual["points"] == cfg.points,
            "IFBW": np.isclose(actual["ifbw_hz"], cfg.ifbw_hz),
            "POWER": np.isclose(actual["power_dbm"], power_dbm),
            "AVERAGING": actual["averaging"] == bool(cfg.averaging_on),
            "RF_OUTPUT": actual["rf_output_on"] is True,
        }
        for key, ok in checks.items():
            print(f"{key:10s}: {'OK' if ok else 'MISMATCH'}")
        if not all(checks.values()):
            raise RuntimeError("One or more VNA settings do not match.")

        self.write("TRIG:SOUR MAN")
        self.write(f"INIT{CHANNEL}:CONT OFF")
        if cfg.averaging_on:
            self.write(f"SENS{CHANNEL}:AVER:CLE")
        self.write("FORM:DATA ASC")
        self.opc()
        if not self.rf_state():
            raise RuntimeError("RF output turned OFF during VNA setup.")
        self.error_check("final setup")

        self.actual = actual
        self.traces = traces
        self.power_dbm = actual["power_dbm"]
        self.averaging = (bool(cfg.averaging_on), int(cfg.averaging_count))
        print("VNA SETUP COMPLETE ✅ RF OUTPUT VERIFIED ON ✅")
        return actual

    # ---------------- measure ----------------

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
            raise RuntimeError("VNA ayarı deney sırasında değişmiş — ön panelden ya da başka programdan müdahale? "
                               + "; ".join(changed) + ". Ölçüm kaydedilmedi.")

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
            self.write(f"CALC{CHANNEL}:PAR:SEL '{name}'")
            self.write(f"CALC{CHANNEL}:FORM {fmt}")
            self.opc()
            self.error_check(f"{name} select/format")
            self.verify_format(fmt, context=f"{name} before FDATA")
            values = np.array(self.res.query_ascii_values(f"CALC{CHANNEL}:DATA? FDATA"), dtype=float)
            expected = points * TRACE_FORMAT_INFO[fmt]["values_per_point"]
            if len(values) != expected:
                raise RuntimeError(f"{name}: expected {expected} FDATA values, got {len(values)}.")
            data[name] = {"real": values[0::2], "imag": values[1::2]} if fmt == "POL" else values
        print(">>> VNA MEASUREMENT COMPLETE ✅")
        return frequency_hz, data
