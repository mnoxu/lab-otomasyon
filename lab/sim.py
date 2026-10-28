# Sahte cihazlar: GUI'yi ve motorları laba gitmeden çalıştırmak için.
# FakeAtto AttoDRY'nin yüksek seviye arayüzünü taklit eder; FakeVisa ise SCPI seviyesinde
# bir pyvisa resource'u taklit eder (gerçek Vna kodu aynen çalışır).

import re
import time
import threading

import numpy as np

from .attodry import AttoDRY, AXIS_TO_ID, OE_PER_T, RAMP_OE_PER_S, SETPOINT_PROPS, START_FUNC


class FakeAtto(AttoDRY):
    TAU_S = 3.0              # sıcaklık zaman sabiti
    RAMP_OE_PER_S = RAMP_OE_PER_S     # gerçek mıknatısla aynı rampa: zaman aşımı mantığı test edilsin

    def __init__(self, url="sim", iface="sample"):
        self.url, self.iface = url, iface
        self._lock = threading.Lock()
        self._connected = False
        self.T, self.setpoint, self.control = 1.65, 1.65, False
        self.H = {i: 0.0 for i in AXIS_TO_ID.values()}         # Oe
        self.H_target = dict(self.H)
        self._t = time.monotonic()
        self.status = {}
        self.status_time = 0.0
        self.field_t = {}
        self.setpoint_t = {}

    def _update(self):
        with self._lock:
            now = time.monotonic()
            dt, self._t = now - self._t, now
            goal = self.setpoint if self.control else self.T
            self.T += (goal - self.T) * (1 - np.exp(-dt / self.TAU_S))
            for i in self.H:
                step = self.RAMP_OE_PER_S * dt
                self.H[i] += float(np.clip(self.H_target[i] - self.H[i], -step, step))
            T = self.T + np.random.normal(0, 0.002)
            self.status = {
                "SampleTemperature": T,
                "SampleTemperatureSetting": self.setpoint,
                "MagnetTemperature": 3.9 + 1e-4 * sum(abs(h) for h in self.H.values()),
                "Temperature_vti": T + 0.05,
                "SampleHeaterPower": 0.01 if self.control and self.setpoint > self.T else 0.0,
                "CurrentCommandName": "HeaterZoneMode" if self.control else "Idle",
                "CurrentCommandStatus": "running" if self.control else "-",
                "LastErrorNumber": 0,
                "IsInQuenchState": False,
            }
            self.field_t = {i: (h / OE_PER_T, now) for i, h in self.H.items()}
            self.setpoint_t = {i: (h / OE_PER_T, now) for i, h in self.H_target.items()}
            self.status_time = now
            return dict(self.status)

    @property
    def connected(self):
        return self._connected

    def connect(self):
        self._connected = True
        self._update()
        print("[SIM] AttoDRY connected.")
        return self

    def close(self):
        self._connected = False

    def request_status(self):
        self._update()

    def request_fields(self):
        self._update()

    def request_vti(self):
        pass

    def cached_vti(self):
        return self._update()["Temperature_vti"]

    def snap(self, refresh=True, timeout=12):
        return self._update()

    def get(self, prop, iface=None, timeout=8):
        return self._update().get(prop)

    def set(self, prop, value, *args, **kwargs):
        if prop in SETPOINT_PROPS:
            self.setpoint = float(value)
            print(f"[SIM] SET {prop} = {value}")
            return True
        return False

    def execute(self, func, param=None, *args, **kwargs):
        if func == START_FUNC:
            self.control = True
        print(f"[SIM] EXEC {func}")
        return {"state": "ok"}

    def set_field_oe(self, axis, target_oe, log=True):
        self._update()
        self.H_target[AXIS_TO_ID[axis]] = float(target_oe)
        if log:
            print(f">>> {axis} TARGET = {target_oe:.3f} Oe")

    def read_field_oe(self, axis, timeout=3.0):
        self._update()
        return self.H[AXIS_TO_ID[axis]] + np.random.normal(0, 0.05)

    def start_field_control(self, axis):
        print(f"[SIM] Starting {axis} Field Control")

    def external_change(self, setpoint_k=10.0, z_oe=500.0):
        """Test: biri attoDRY WebApp'inden (ya da LabVIEW) setpoint ve Z alan hedefini değiştirir."""
        with self._lock:
            self.setpoint, self.control = float(setpoint_k), True
            self.H_target[AXIS_TO_ID["Z"]] = float(z_oe)


class FakeVisa:
    """E8364B'nin kullandığımız SCPI alt kümesi. Rezonans frekansı |B|, T ve güçle kayar."""

    def __init__(self, atto=None, sweep_s=0.3):
        self.atto, self.sweep_s, self.timeout = atto, sweep_s, 0
        self.s = {"CENT": 12.8175e9, "SPAN": 1e9, "POIN": 201, "BAND": 200.0, "POW": -27.0,
                  "AVER": 0, "OUTP": 0, "CONT": 0}
        self.catalog, self.formats, self.selected = {}, {}, None
        self.title = ""

    def preset_traces(self, *traces):
        """Test: VNA'da (ön panelden / state'ten gelmiş gibi) hazır trace'ler: (ad, S-parametresi, format)."""
        self.catalog = {name: parameter for name, parameter, _ in traces}
        self.formats = {name: fmt for name, _, fmt in traces}

    def labview_takeover(self):
        """Test: başka bir program (LabVIEW) VNA'yı alır: kendi trace'i, sürekli tarama, RF açık, başka frekans."""
        self.catalog = {"CH1_S11_1": "S11"}
        self.formats = {"CH1_S11_1": "MLOG"}
        self.s.update(CONT=1, OUTP=1, CENT=5e9)

    def close(self):
        pass

    def write(self, cmd):
        head, _, arg = cmd.partition(" ")
        head = head.upper()
        names = re.findall(r"'([^']*)'", arg)
        if head.endswith(":PAR:DEF"):
            self.catalog[names[0]] = arg.split(",")[-1].strip()
        elif head.endswith(":PAR:DEL"):
            self.catalog.pop(names[0], None)
        elif head.endswith(":PAR:SEL"):
            self.selected = names[0]
        elif head.endswith(":FORM") and head.startswith("CALC"):
            self.formats[self.selected] = arg.strip()
        elif head == "OUTP":
            self.s["OUTP"] = int(arg.strip() == "ON")
        elif head.startswith("INIT") and head.endswith(":CONT"):
            self.s["CONT"] = int(arg.strip() == "ON")
        elif head.endswith(":TITL:DATA"):
            self.title = arg.strip().strip('"')
        elif head.startswith("INIT") and head.endswith(":IMM"):
            time.sleep(self.sweep_s)
        else:
            for key in ("CENT", "SPAN", "POIN", "BAND", "POW"):
                if head.endswith(f":{key}") or head.endswith(f":FREQ:{key}") or head.endswith(f"SWE:{key}"):
                    self.s[key] = float(arg)
            if head.endswith(":AVER"):
                self.s["AVER"] = int(arg.strip() == "ON")

    def query(self, cmd):
        c = cmd.upper().strip()
        s = self.s
        fixed = {"*IDN?": "Agilent Technologies,E8364B,SIM,A.00", "*OPT?": "SIM", "*OPC?": "1",
                 "SYST:ERR?": '+0,"No error"', "OUTP?": str(s["OUTP"])}
        if c in fixed:
            return fixed[c]
        if c.startswith("INIT") and c.endswith(":CONT?"):
            return str(s["CONT"])
        if c.endswith(":TITL:DATA?"):
            return f'"{self.title}"'
        if c.endswith(":FORM?"):
            return self.formats.get(self.selected, "MLOG")
        if c.endswith(":PAR:CAT?"):
            items = [x for kv in self.catalog.items() for x in kv]
            return '"' + (",".join(items) or "NO CATALOG") + '"'
        if c.endswith("FREQ:STAR?"):
            return str(s["CENT"] - s["SPAN"] / 2)
        if c.endswith("FREQ:STOP?"):
            return str(s["CENT"] + s["SPAN"] / 2)
        if c.endswith(":POW:ATT? AREC") or c.endswith(":POW:ATT? BREC"):
            return "0"
        for key in ("CENT", "SPAN", "POIN", "BAND", "POW", "AVER"):
            if c.endswith(f"{key}?"):
                return str(s[key])
        raise ValueError(f"[SIM] unsupported query: {cmd}")

    def query_ascii_values(self, cmd):
        s = self.s
        f = np.linspace(s["CENT"] - s["SPAN"] / 2, s["CENT"] + s["SPAN"] / 2, int(s["POIN"]))
        b, T = 0.0, 1.65
        if self.atto is not None:
            b = float(np.sqrt(sum(h * h for h in self.atto.H.values())))
            T = self.atto.T
        f0 = s["CENT"] - 0.3e9 + 8e6 * b + 2e6 * (s["POW"] + 27)    # FMR benzeri kayma
        width = 15e6 * (1 + 0.05 * T)
        S = 1 - 0.8 / (1 + 2j * (f - f0) / width)
        S = S * np.exp(-2j * np.pi * f * 2e-9) + np.random.normal(0, 0.003, len(f))
        fmt = self.formats.get(self.selected, "MLOG")
        mag = np.abs(S)
        out = {
            "MLOG": 20 * np.log10(mag), "PHAS": np.angle(S, deg=True), "MLIN": mag,
            "GDEL": -np.gradient(np.unwrap(np.angle(S)), 2 * np.pi * f), "REAL": S.real, "IMAG": S.imag,
            "SWR": (1 + mag) / np.maximum(1 - mag, 1e-6),
        }
        if fmt == "POL":
            return list(np.column_stack([S.real, S.imag]).ravel())
        return list(out[fmt])
