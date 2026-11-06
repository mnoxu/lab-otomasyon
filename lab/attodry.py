# attoDRY2100 WebApp Socket.IO sürücüsü (notebook CELL 2 + CELL 4 mıknatıs kısmı).

import time
import threading

import socketio

AXIS_TO_ID = {"X": 2, "Y": 1, "Z": 0}
OE_PER_T = 10000.0

# Mıknatıs donanım sınırları (attoDRY2100, 9-1-1 T vektör mıknatıs; kurulum notları). Formdan değiştirilemez:
# kullanıcının Eksen sınırları / Toplam |B| sınırı ancak bunlardan küçük olabilir (bkz. sweeps.check_target).
HW_AXIS_MAX_OE = {"X": 10000, "Y": 10000, "Z": 90000}   # tek eksen: X/Y 1 T, Z 9 T
HW_VECTOR_MAX_OE = 10000        # birden fazla eksen sıfırdan farklıysa toplam |B| en fazla 1 T
RAMP_OE_PER_S = 40.0            # yaklaşık rampa hızı (9 T -> 0 ~ 2250 s); zaman aşımı ve süre tahmini için
# Programın kendi rampası (sweeps.Experiment.set_xyz) en fazla bu hızla: mıknatısın fabrika rampası ~50 Oe/s
# (RampRates 1. bölge, 3 eksen de 5 mT/s). Hoca kararı: 40 Oe/s üst sınır.
FIELD_RAMP_MAX_OE_S = 40.0
QUENCH_K = 7.9                  # mıknatıs bu sıcaklıkta quench olabilir
MAGNET_TRIP_K = 7.0             # ayar ne olursa olsun bu sıcaklığın üstünde deney durur (quench'ten önce son emniyet)

SETPOINT_PROPS = ["SampleSetPoint", "SetPoint"]
START_FUNC = "startHeaterZoneMode"
STOP_FUNC = "stopTempControl"


class AttoDRY:

    def __init__(self, url, iface="sample"):
        self.url = url
        self.iface = iface
        self.status = {}
        self.status_time = 0.0
        self.props = {}
        self.field_t = {}          # magnet_id -> (H [T], zaman)
        self.setpoint_t = {}       # magnet_id -> (HSetPoint [T], zaman)
        self._lock = threading.Lock()
        self._status_evt = threading.Event()
        self._reply = {}           # (tür, arayüz, ad) -> (geliş sırası, sonuç)
        self._reply_count = 0      # gelen cevap sayacı: "istekten sonra geldi mi" saatle sorulmaz (Windows'ta ~15 ms adım)
        self._reply_evt = threading.Event()
        self._late = {}            # zaman aşımına uğramış istekler: (tür, arayüz, ad) -> (sayı, son geçerlilik)
        self._command_lock = threading.RLock()     # get / set / execute birer birer (bkz. _request)
        self.sio = socketio.Client(reconnection=True, reconnection_attempts=0, request_timeout=10)
        self._wire()

    def _wire(self):

        @self.sio.on("getCurrentStatus_Result")
        def _status(data, *_):
            if isinstance(data, dict):
                with self._lock:
                    self.status = data
                    self.status_time = time.monotonic()     # GUI 'veri bayat' alarmı için
                self._status_evt.set()

        self.sio.on("$remote_result", lambda d, *a: self._on_reply("get", d))
        self.sio.on("$remote_get_result", lambda d, *a: self._on_reply("get", d))
        self.sio.on("$remote_set_result", lambda d, *a: self._on_reply("set", d))
        self.sio.on("$remote_execute_result", lambda d, *a: self._on_reply("exec", d))

    def _on_reply(self, kind, data):
        if not isinstance(data, dict):
            return
        # Mıknatıs $remote_init cevabı: prop/param üst seviyede gelir (eski magnet_reply).
        # Notebook'ta magnet_reply bu event'lerde _store'un yerine geçiyordu; burada ikisi birlikte.
        prop, param = data.get("prop"), data.get("param") or []
        if prop in ("H", "HSetPoint") and param:
            value = (data.get("result") or {}).get("value")
            if value is not None:
                target = self.field_t if prop == "H" else self.setpoint_t
                with self._lock:
                    target[param[0]] = (float(value), time.monotonic())

        result = data.get("result") or {}
        key = (kind, result.get("interface"), result.get("prop") or result.get("func"))
        now = time.monotonic()
        with self._lock:
            if result.get("prop") is not None:
                self.props[(result.get("interface"), result.get("prop"))] = result.get("value")
            count, until = self._late.get(key, (0, 0.0))
            if count and now < until:          # zaman aşımına uğramış eski isteğin geç gelen cevabı
                self._late[key] = (count - 1, until)
                return
            self._reply_count += 1
            self._reply[key] = (self._reply_count, result)
        self._reply_evt.set()

    @property
    def connected(self):
        return bool(self.sio.connected)

    def connect(self):
        if self.sio.connected:
            return self
        print(f"Connecting to {self.url} ...")
        try:
            try:
                self.sio.connect(self.url, transports=["websocket"], wait_timeout=10)
                print("Connected using WebSocket.")
            except Exception:
                print("WebSocket failed. Trying polling...")
                self.sio.connect(self.url, transports=["polling"], wait_timeout=10)
                print("Connected using polling.")
            if not self._refresh(15):
                raise RuntimeError("attoDRY durum mesajı (getCurrentStatus) gelmedi.")
            if "SampleTemperature" not in self.status:     # cevap veren şey attoDRY değil
                raise RuntimeError(f"Gelen durum attoDRY'ye benzemiyor (alanlar: {sorted(self.status)[:8]}).")
        except Exception as error:
            self.close()      # yarım bağlantı arka planda sonsuza kadar yeniden bağlanmaya çalışmasın
            raise RuntimeError(f"{self.url} adresinde attoDRY bulunamadı: {error}\n"
                               "Adresi (Bağlantı sekmesi) ve lab ağına bağlı olduğunu kontrol et.") from error
        self.request_fields()
        return self

    def close(self):
        try:
            self.sio.disconnect()
            print("AttoDRY connection closed.")
        except Exception:
            pass

    # ---------------- status ----------------

    def request_status(self):
        """Bloklamayan durum isteği (GUI için). Sonuç self.status'a düşer."""
        try:
            self.sio.emit("getCurrentStatus")
        except Exception:
            pass

    def _refresh(self, timeout=12):
        self._status_evt.clear()
        self.request_status()
        return self._status_evt.wait(timeout)

    def snap(self, refresh=True, timeout=12, attempts=3):
        """Güncel durum. Tek bir gecikmiş cevap (kısa ağ kopması, yeniden bağlanma) gece kuyruğunu durdurmasın."""
        for attempt in range(1, attempts + 1):
            if not refresh or self._refresh(timeout):
                with self._lock:
                    return dict(self.status)
            print(f"WARNING: cryostat status timeout ({attempt}/{attempts})"
                  f"{'; connection lost' if not self.sio.connected else ''}")
        raise TimeoutError(f"Cryostat status update timeout ({attempts} x {timeout} s).")

    def temperature(self):
        return float(self.snap()["SampleTemperature"])

    def assert_healthy(self, status=None):
        if status is None:
            status = self.snap()
        if status.get("LastErrorNumber"):
            raise RuntimeError(
                f"Cryostat error #{status.get('LastErrorNumber')} "
                f"[{status.get('LastErrorComponent')}] {status.get('LastErrorRecommendation')}")
        return status

    # ---------------- get / set / execute ----------------

    LATE_REPLY_S = 30.0        # zaman aşımına uğramış isteğin cevabı bu süre içinde gelirse yeni isteğe sayılmaz

    def _request(self, kind, event, payload, iface, name, timeout):
        """İstek gönderip cevabını bekler. Protokolde istek kimliği yok, cevap sadece tür + arayüz + ad taşıyor. Bu yüzden:
        istekler birer birer gider; gönderimden önce gelmiş cevap sayılmaz; zaman aşımına uğramış isteğin geç gelen
        cevabı sonraki aynı isteğe sayılmaz (cevap hiç gelmezse LATE_REPLY_S sonra bu kayıt düşer)."""
        keys = ((kind, iface, name), (kind, None, name))       # arayüz yazmayan cevap da kabul edilir, başka arayüzünki edilmez
        with self._command_lock:
            with self._lock:
                sent = self._reply_count
            self.sio.emit(event, payload)
            result = self._await(keys, sent, timeout)
            if result is None:
                with self._lock:
                    count, until = self._late.get(keys[0], (0, 0.0))
                    count = count if time.monotonic() < until else 0
                    self._late[keys[0]] = (count + 1, time.monotonic() + self.LATE_REPLY_S)
            return result

    def _await(self, keys, sent, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                for key in keys:
                    reply = self._reply.get(key)
                    if reply is not None and reply[0] > sent:
                        del self._reply[key]
                        return reply[1]
            self._reply_evt.wait(0.1)
            self._reply_evt.clear()
        return None

    def get(self, prop, iface=None, timeout=8):
        iface = iface or self.iface
        result = self._request("get", "$remote_get", {"interface": iface, "prop": prop, "param": []}, iface, prop, timeout)
        return None if result is None else result.get("value")

    def _verify_status(self, key, expected, timeout=20.0, tol=0.001):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            current = self.snap().get(key)
            try:
                if current is not None and abs(float(current) - float(expected)) <= tol:
                    print(f"Verified: {key} = {current}")
                    return True
            except (TypeError, ValueError):
                pass
            time.sleep(1.0)
        return False

    def set(self, prop, value, iface=None, reply_timeout=6.0, verify_key=None,
            verify_value=None, verify_timeout=20.0, verify_tol=0.001):
        iface = iface or self.iface
        result = self._request("set", "$remote_set", {"interface": iface, "prop": prop, "param": [value]}, iface, prop,
                               reply_timeout)
        if result is not None:
            if result.get("errorMsg"):
                raise RuntimeError(f"{iface}.{prop} error: {result.get('errorMsg')} | {result.get('errorRecommendation')}")
            print(f"<- SET {iface}.{prop} = {value} state={result.get('state')}")
        else:
            print(f"No SET result for {iface}.{prop}; verifying from device status.")
        if verify_key is None:
            return True
        return self._verify_status(verify_key, value if verify_value is None else verify_value,
                                   verify_timeout, verify_tol)

    def execute(self, func, param=None, iface=None, timeout=15, strict=True):
        iface = iface or self.iface
        result = self._request("exec", "$remote_execute", {"interface": iface, "func": func, "param": param or []}, iface,
                               func, timeout)
        if result is None:
            if strict:
                raise TimeoutError(f"$remote_execute {iface}.{func} timed out.")
            print(f"No EXEC result for {iface}.{func}; command was still sent.")
            return None
        if result.get("errorMsg"):
            raise RuntimeError(f"{iface}.{func} error: {result.get('errorMsg')} | {result.get('errorRecommendation')}")
        print(f"<- EXEC {iface}.{func} state={result.get('state')}")
        return result

    def write_setpoint(self, target, verify_timeout=20.0):
        """Sample setpoint'ini yazar ve SampleTemperatureSetting üzerinden doğrular (CELL 3)."""
        target = float(target)
        for prop in SETPOINT_PROPS:
            print(f"Trying setpoint property: {prop}")
            try:
                accepted = self.set(prop, target, verify_key="SampleTemperatureSetting",
                                    verify_value=target, verify_timeout=verify_timeout)
            except Exception as error:
                print(f"{prop} rejected: {error}")
                continue
            if accepted:
                print(f"SETPOINT WRITTEN: {target:.3f} K (property={prop})")
                return f"prop:{prop}"
            print(f"{prop} sent but device setpoint did not change.")
        try:
            self.execute("setTemperature", [target], strict=False)
            if self._verify_status("SampleTemperatureSetting", target, verify_timeout):
                print(f"SETPOINT WRITTEN: {target:.3f} K (setTemperature)")
                return "func:setTemperature"
        except Exception as error:
            print("setTemperature rejected:", error)
        raise RuntimeError("Temperature setpoint could not be written.")

    def request_vti(self):
        """Bloklamayan VTI isteği (GUI için); cevap self.props'a düşer, cached_vti() okur.
        Motorun read_vti()'si isteğinden önce gelen cevabı saymaz (bkz. _request)."""
        try:
            self.sio.emit("$remote_get", {"interface": "vti", "prop": "Temperature_vti", "param": []})
        except Exception:
            pass

    def cached_vti(self):
        with self._lock:
            value = self.props.get(("vti", "Temperature_vti"))
        try:
            return None if value is None else float(value)
        except (TypeError, ValueError):
            return None

    def read_vti(self):
        try:
            value = self.get("Temperature_vti", iface="vti", timeout=8)
            if value is not None:
                return float(value)
        except Exception as error:
            print("VTI direct read warning:", error)
        try:
            status = self.snap()
            for key in ("Temperature_vti", "VtiTemperature", "VTITemperature"):
                if status.get(key) is not None:
                    return float(status[key])
        except Exception as error:
            print("VTI status read warning:", error)
        print("WARNING: VTI temperature unavailable.")
        return float("nan")

    # ---------------- magnet ----------------

    def request_fields(self):
        """Bloklamayan H okuma isteği; sonuçlar self.field_t'ye düşer."""
        try:     # bağlantı tam bu anda koparsa emit hata fırlatır; GUI zamanlayıcısı bozulmasın
            for magnet_id in AXIS_TO_ID.values():
                self.sio.emit("$remote_init", {"interface": "magnet", "props": ["H", "HSetPoint"], "param": [magnet_id]})
        except Exception:
            pass

    def read_targets_oe(self, timeout=3.0):
        """Mıknatıstaki güncel alan hedefleri (Oe): sadece bu istekten SONRA gelen cevaplar. Gelmeyen eksen None."""
        start = time.monotonic()
        self.request_fields()
        while True:
            with self._lock:
                replies = {axis: self.setpoint_t.get(i, (None, 0.0)) for axis, i in AXIS_TO_ID.items()}
            if all(stamp >= start for _, stamp in replies.values()) or time.monotonic() > start + timeout:
                return {axis: value * OE_PER_T if stamp >= start else None for axis, (value, stamp) in replies.items()}
            time.sleep(0.05)

    def set_field_oe(self, axis, target_oe, log=True):
        target_t = float(target_oe) / OE_PER_T
        self.sio.emit("$remote_set", {"interface": "magnet", "prop": "HSetPoint",
                                      "param": [AXIS_TO_ID[axis], target_t]})
        if log:          # rampanın ara adımları log'u doldurmasın
            print(f">>> {axis} TARGET = {target_oe:.3f} Oe ({target_t:.6f} T)")

    def read_field_oe(self, axis, timeout=3.0):
        magnet_id = AXIS_TO_ID[axis]
        t0 = time.monotonic()
        self.sio.emit("$remote_init", {"interface": "magnet", "props": ["H"], "param": [magnet_id]})
        while time.monotonic() < t0 + timeout:
            with self._lock:
                value, stamp = self.field_t.get(magnet_id, (None, 0.0))
            if stamp >= t0:
                return value * OE_PER_T
            time.sleep(0.05)
        return None

    def start_field_control(self, axis):
        print(f">>> Starting {axis} Field Control")
        self.sio.emit("$remote_execute", {"interface": "magnet", "func": "startFieldControl",
                                          "param": [AXIS_TO_ID[axis]]})
        time.sleep(2.0)

    def targets(self):
        """Dışarıdan (WebApp, LabVIEW, notebook, başka bilgisayar) değişebilecek hedefler; son bilinen değerler.
        Bilinmeyen None. Boşta izleme bunları karşılaştırır (bkz. target_changes)."""
        with self._lock:
            out = {"Sample setpoint (K)": self.status.get("SampleTemperatureSetting")}
            for axis, i in AXIS_TO_ID.items():
                value = self.setpoint_t.get(i)
                out[f"{axis} alan hedefi (Oe)"] = None if value is None else value[0] * OE_PER_T
        return out

    def fields_oe(self):
        """GUI için son bilinen X/Y/Z alanları (Oe)."""
        with self._lock:
            return {a: self.field_t[i][0] * OE_PER_T if i in self.field_t else None
                    for a, i in AXIS_TO_ID.items()}


def target_changes(before, after):
    """İki targets() arasındaki anlamlı farklar: setpoint 1 mK'den, alan hedefi 0.5 Oe'den fazla değiştiyse.
    Henüz bilinmeyen (None) değerler fark sayılmaz."""
    changes = []
    for key, new in after.items():
        old = before.get(key)
        if old is None or new is None:
            continue
        try:
            tol = 1e-3 if key.endswith("(K)") else 0.5
            if abs(float(new) - float(old)) > tol:
                changes.append(f"{key}: {float(old):g} → {float(new):g}")
        except (TypeError, ValueError):
            if new != old:
                changes.append(f"{key}: {old} → {new}")
    return changes
