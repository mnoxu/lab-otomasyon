# Mıknatıs rampa tablosunu attoDRY'den OKUR ve ekrana yazar (RampRates / DefaultRampRates, Z / Y / X).
# Hiçbir şey YAZMAZ. Rampa hızı ayarını programa eklerken değerin biçimini görmek için; iş bitince silinebilir.
# Lab PC'de, conda ortamında:  python rampa_oku.py
import json
import time

import socketio

URL = "http://192.168.1.1"
sio = socketio.Client()


@sio.on("*")
def any_event(event, *args):
    data = args[0] if args else None
    if isinstance(data, dict) and "RampRate" in json.dumps(data):
        print(event, json.dumps(data, ensure_ascii=False))


sio.connect(URL, transports=["websocket"], wait_timeout=10)
for prop in ("RampRates", "DefaultRampRates"):
    for channel, axis in enumerate("ZYX"):
        print(f"--- {prop} {axis} (kanal {channel})")
        sio.emit("$remote_get", {"interface": "magnet", "prop": prop, "param": [channel]})
        time.sleep(1.5)
sio.disconnect()
