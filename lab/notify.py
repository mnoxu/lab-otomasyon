# Telegram: bildirimler + komutlar (/durum, /kuyruk, /grafik, …). Sadece stdlib.
#
# Token ve izinli sohbetler lab/gizli.py dosyasında, kodun içinde durur (arayüzde ayar yok).
# gizli.py git'e GİRMEZ (.gitignore); depodan indiren lab/gizli_ornek.py'yi gizli.py olarak kopyalayıp doldurur.
# gizli.py yoksa ya da TOKEN boşsa Telegram kapalıdır; program normal çalışır.
# Bu klasörü ya da exe'yi başkasına verirsen gizli.py ile birlikte token da gider.
#
# Yeni bir kişi eklemek: o kişi bota herhangi bir mesaj atar, bot ona sohbet id'sini yazar;
# o sayıyı gizli.py'deki CHAT_IDS listesine ekle. Listede olmayanların komutları ÇALIŞTIRILMAZ.

import json
import ssl
import threading
import time
import urllib.parse
import urllib.request
import uuid

try:
    from .gizli import TOKEN, CHAT_IDS
except ImportError:
    TOKEN, CHAT_IDS = "", []

try:   # Windows sertifika deposu: kurum ağı HTTPS'i kendi sertifikasıyla imzalıyorsa Python'un listesi yetmez
    import truststore
    SSL_CONTEXT = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
except ImportError:
    SSL_CONTEXT = None

API = f"https://api.telegram.org/bot{TOKEN}"
COMMANDS = {
    "durum": "Sıcaklık, alan, RF, çalışan deney ve kalan süre",
    "kuyruk": "Kuyruktaki işler",
    "grafik": "Canlı ölçüm grafiğinin resmi",
    "sicaklik": "Son 3 saatin sıcaklık grafiği",
    "log": "Log'un son satırları",
    "yardim": "Komut listesi",
}
# Sistemi değiştiren komutlar. Hoca kararı (2026-10): şimdilik Telegram sadece izleme; açmak için True.
ALLOW_WRITE = False
WRITE_COMMANDS = {
    "pause": "Deneyi duraklat (mevcut nokta bitince)",
    "devam": "Duraklatılan deneyi sürdür",
    "abort": "Deneyi durdur: alan 0, RF OFF",
    "sustur": "Alarm sesini sustur",
}
if ALLOW_WRITE:
    COMMANDS.update(WRITE_COMMANDS)


def _call(method, params=None, photo=None, timeout=20):
    """Telegram API çağrısı; photo=(png_bytes) ise multipart gönderir."""
    url = f"{API}/{method}"
    if photo is None:
        body = urllib.parse.urlencode(params or {}).encode()
        request = urllib.request.Request(url, body)
    else:
        boundary = uuid.uuid4().hex
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                 for k, v in (params or {}).items()]
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="grafik.png"\r\n'
                     f'Content-Type: image/png\r\n\r\n'.encode() + photo + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        request = urllib.request.Request(url, b"".join(parts),
                                         {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(request, timeout=timeout, context=SSL_CONTEXT) as response:
        return json.load(response).get("result")


def _background(fn):
    def job():
        try:
            fn()
        except Exception as error:   # bildirim hatası deneyi asla durdurmaz
            print("Telegram gönderilemedi:", error)
    threading.Thread(target=job, daemon=True).start()


def reply(chat_id, text):
    if not TOKEN:
        return
    _background(lambda: _call("sendMessage", {"chat_id": chat_id, "text": text[:4000]}))


def send(text):
    """Bütün izinli sohbetlere bildirim (arka planda)."""
    for chat_id in CHAT_IDS:
        reply(chat_id, text)


def send_photo(png, caption="", chat_ids=None):
    if not TOKEN:
        return
    for chat_id in (CHAT_IDS if chat_ids is None else chat_ids):
        _background(lambda c=chat_id: _call("sendPhoto", {"chat_id": c, "caption": caption[:1000]},
                                            photo=png, timeout=60))


def command_of(text):
    """'/Durum@kubitlab_bot ekstra' -> 'durum'; komut değilse None."""
    text = (text or "").strip()
    if not text.startswith("/"):
        return None
    word = text[1:].split()[0].split("@")[0].lower() if len(text) > 1 else ""
    word = word.translate(str.maketrans("ıçğöşü", "icgosu"))     # /sıcaklık, /yardım da çalışsın
    return {"start": "yardim", "help": "yardim", "status": "durum"}.get(word, word)


class Bot(threading.Thread):
    """Komut dinleyici (uzun sorgu). Komutu on_command(chat_id, komut) ile GUI'ye verir.
    Program açılmadan önce gönderilmiş eski komutlar yok sayılır (sabah açınca dünkü /abort çalışmasın)."""

    def __init__(self, on_command):
        super().__init__(daemon=True)
        self.on_command = on_command
        self.stop = threading.Event()
        self.started_at = time.time()
        self.told = set()            # izinsiz sohbetlere id'leri bir kez söylenir

    def handle(self, update):
        message = update.get("message") or {}
        chat_id = (message.get("chat") or {}).get("id")
        if chat_id is None or message.get("date", 0) < self.started_at - 5:
            return
        if chat_id not in CHAT_IDS:
            if chat_id not in self.told:
                self.told.add(chat_id)
                reply(chat_id, f"Bu sohbet yetkili değil.\nSohbet id: {chat_id}\n"
                               "Yetki için bu sayı lab/gizli.py içindeki CHAT_IDS listesine eklenmeli.")
            return
        command = command_of(message.get("text"))
        if command in WRITE_COMMANDS and not ALLOW_WRITE:
            reply(chat_id, f"/{command} kapalı: Telegram şimdilik sadece izleme için. "
                           "Değişiklik lab bilgisayarından yapılır.")
        elif command:
            self.on_command(chat_id, command)

    def run(self):
        if not TOKEN:
            print("Telegram kapalı: lab/gizli.py yok ya da TOKEN boş (bkz. lab/gizli_ornek.py).")
            return
        try:
            _call("setMyCommands", {"commands": json.dumps(
                [{"command": c, "description": d} for c, d in COMMANDS.items()], ensure_ascii=False)})
        except Exception:
            pass
        offset, failing = None, False
        while not self.stop.is_set():
            try:
                params = {"timeout": 25, "allowed_updates": json.dumps(["message"])}
                if offset is not None:
                    params["offset"] = offset
                for update in _call("getUpdates", params, timeout=35) or []:
                    offset = update["update_id"] + 1
                    self.handle(update)
                failing = False
            except Exception as error:
                if not failing:        # internet yoksa log'u doldurma: bir kez yaz
                    print(f"Telegram'a ulaşılamıyor ({error}); arka planda tekrar denenecek.")
                failing = True
                self.stop.wait(15)
