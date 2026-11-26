# BFDR (Bluefors) tarafı: ana sayfa + Bluefors değerleri (SADECE OKUMA).
# Bluefors Control Software'in API'sinden (aynı bilgisayar, localhost:49099) 5 s'de bir GET ile okur.
# POST (yazma) bilerek yok: aynı API vana açıp script başlatabiliyor.
# Kullanım:
#   python bfdr.py          -> gerçek: Bluefors'tan okur
#   python bfdr.py --sim    -> simülasyon: Bluefors'a hiç bağlanmaz, sahte oda sıcaklığı değerleri
#   (ya da BASLAT.bat -> bfdr)
import os
import sys
import json
import random

from PySide6 import QtCore, QtNetwork, QtWidgets
from PySide6.QtCore import Qt

from lab import tema

HERE = os.path.dirname(os.path.abspath(__file__))
SIM = "--sim" in sys.argv

BF_URL = "http://localhost:49099/values/mapper/bf/?recursion=2"   # sadece okuma; anahtarsız localhost erişimi açık
TEMPS = [("temperatures.t50k", "50K flanşı"), ("temperatures.t4k", "4K flanşı"),
         ("temperatures.tmagnet", "Mıknatıs"), ("temperatures.tstill", "Still"),
         ("temperatures.tmixing", "MXC"), ("temperatures.tfse", "FSE")]
PRESSURES = [("pressures.p1", "P1 vakum kabı"), ("pressures.p2", "P2 still hattı"),
             ("pressures.p3", "P3 yoğuşma hattı"), ("pressures.p4", "P4 scroll 1 arkası"),
             ("pressures.p5", "P5 tank"), ("pressures.p6", "P6 servis manifoldu")]


def read_value(data, path):
    """API cevabındaki bir değer -> (sayı ya da None, not). Not: '' güncel, 'eski', ya da geçersizse durum kodu."""
    content = data.get("mapper.bf." + path, {}).get("content", {})
    valid = content.get("latest_valid_value") or {}
    try:
        x = float(valid["value"])
    except (KeyError, ValueError):
        return None, (content.get("latest_value") or {}).get("status", "yok")
    return x, "eski" if valid.get("outdated") else ""


def rows(data):
    """Ekrandaki satırlar: [(ad, yazı, not)]. Sıra: TEMPS, PRESSURES, akış."""
    out = []
    for path, name in TEMPS:
        x, note = read_value(data, path)
        text = "-" if x is None else f"{x * 1000:.1f} mK" if x < 1 else f"{x:.3f} K"     # Bluefors ekranı gibi
        out.append((name, text, note))
    for path, name in PRESSURES:
        if read_value(data, path + "_on")[0] == 0:
            out.append((name, "-", "kapalı"))
            continue
        x, note = read_value(data, path)
        out.append((name, "-" if x is None else f"{x * 1000:.2e} mbar", note))    # API bar verir, ekran mbar
    x, note = read_value(data, "flow")
    out.append(("Akış", "-" if x is None else f"{x:.2f} mmol/s", note))     # Bluefors ekranı 2 basamak
    return out


def fake_data():
    """Simülasyon: 2026-11-26'da okunan ılık sistemin değerleri, biraz gürültüyle (basınçlar bar).
    Adlar TEMPS / PRESSURES listesinden gelir: gerçek okumayla aynı yolları kullansın (ayrı yazınca hata gizleniyordu)."""
    def node(value, status="SYNCHRONIZED"):
        sample = {"value": str(value), "status": status, "outdated": False}
        return {"content": {"latest_valid_value": sample, "latest_value": sample}}
    invalid = {"content": {"latest_valid_value": None, "latest_value": {"value": "", "status": "INVALID"}}}
    warm = [293.664, 293.670, 293.833, 293.672, None, None]
    bar = [None, 3.14e-4, -3.69e-3, 0.153, 0.745, 8.26e-4]
    data = {}
    for (path, _), x in zip(TEMPS, warm):
        data["mapper.bf." + path] = invalid if x is None else node(x + random.uniform(-0.005, 0.005))
    for (path, _), x in zip(PRESSURES, bar):
        data["mapper.bf." + path] = invalid if x is None else node(x * random.uniform(0.99, 1.01))
        data["mapper.bf." + path + "_on"] = node(0 if x is None else 1)
    data["mapper.bf.flow"] = node(0.003)
    return data


class BlueforsBox(QtWidgets.QFrame):
    """Bluefors değerleri. Okuma Qt'nin kendi ağ katmanıyla (beklemeden) yapılır: Bluefors kapalıysa pencere donmaz."""

    def __init__(self):
        super().__init__(objectName="card")
        self.reply = None
        self.net = QtNetwork.QNetworkAccessManager(self)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(24, 18, 24, 18)
        head = QtWidgets.QHBoxLayout()
        head.addWidget(QtWidgets.QLabel("<b>Bluefors</b>"))
        head.addStretch(1)
        self.status = QtWidgets.QLabel("bekleniyor")
        head.addWidget(self.status)
        v.addLayout(head)
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(16)
        self.cells = []
        for i, (name, _, _) in enumerate(rows({})):
            group, row = (0, i) if i < len(TEMPS) else (1, i - len(TEMPS)) if i < len(TEMPS) + len(PRESSURES) \
                else (0, len(TEMPS))
            label, value, note = QtWidgets.QLabel(name), QtWidgets.QLabel("-"), QtWidgets.QLabel()
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            for col, w in enumerate((label, value, note)):
                grid.addWidget(w, row, group * 3 + col)
            self.cells.append((value, note))
        grid.setColumnStretch(2, 1)
        v.addLayout(grid)
        self.timer = QtCore.QTimer(self, interval=5000, timeout=self.refresh)
        self.timer.start()
        QtCore.QTimer.singleShot(0, self.refresh)

    def refresh(self):
        if SIM:
            self.show_data(fake_data(), "simülasyon")
            return
        if self.reply is not None:          # önceki istek hâlâ sürüyor: üst üste binmesin
            return
        request = QtNetwork.QNetworkRequest(QtCore.QUrl(BF_URL))
        request.setTransferTimeout(3000)
        self.reply = self.net.get(request)
        self.reply.finished.connect(self.on_reply)

    def on_reply(self):
        reply, self.reply = self.reply, None
        reply.deleteLater()
        if reply.error() != QtNetwork.QNetworkReply.NoError:
            self.show_error(f"bağlanamadı ({reply.errorString()})")
            return
        try:
            data = json.loads(bytes(reply.readAll()))["data"]
        except (ValueError, KeyError, TypeError):
            self.show_error("cevap anlaşılamadı")
            return
        self.show_data(data, "bağlı")

    def show_data(self, data, text):
        self.status.setText(f"{text} · {QtCore.QTime.currentTime().toString('HH:mm:ss')}")
        self.status.setStyleSheet(tema.css("color:#4fe3c1;"))
        for (value, note), (_, shown, why) in zip(self.cells, rows(data)):
            value.setText(shown)
            note.setText(why)
            value.setStyleSheet(tema.css("color:#8a96a3;" if why else ""))
            note.setStyleSheet(tema.css("color:#8a96a3;"))

    def show_error(self, text):
        self.status.setText(f"{text} · {QtCore.QTime.currentTime().toString('HH:mm:ss')}")
        self.status.setStyleSheet(tema.css("color:#ff6b6b;"))
        for value, note in self.cells:        # eski değer güncelmiş gibi durmasın
            value.setText("-")
            note.setText("")

STYLE = """
QWidget { background:#161a1f; color:#d6dde6; font-size:14px; }
QLabel#title { font-size:32px; font-weight:bold; }
QLabel#muted { color:#8a96a3; }
QFrame#card { background:#1e2329; border:1px solid #2c333c; border-radius:8px; }
QFrame#card QLabel { background:transparent; }
QPushButton { background:#1e2329; border:1px solid #2c333c; border-radius:8px; padding:18px 36px;
              font-size:20px; font-weight:bold; }
QPushButton:hover { border-color:#4fa3e3; }
"""


def app_kur():
    """QApplication + gui.py ile aynı tema seçimi (pencere.ini'deki 'tema'; Sistem -> Windows'un rengi)."""
    QtCore.QLocale.setDefault(QtCore.QLocale.c())
    app = QtWidgets.QApplication(sys.argv)
    theme = QtCore.QSettings(os.path.join(HERE, "pencere.ini"), QtCore.QSettings.IniFormat).value("tema", "Sistem")
    if theme == "Sistem":
        theme = "Açık" if app.styleHints().colorScheme() == Qt.ColorScheme.Light else "Koyu"
    tema.use(theme)
    app.setStyleSheet(tema.css(STYLE))
    return app


def mode_strip(sim):
    """gui.py'deki ile aynı GERÇEK CİHAZ / SİMÜLASYON şeridi (renkleri anlam taşır, temayla değişmez)."""
    label = QtWidgets.QLabel("SİMÜLASYON" if sim else "GERÇEK CİHAZ")
    label.setStyleSheet(f"background:{'#7a5a00' if sim else '#1f4f7a'}; color:white; font-weight:bold;"
                        " padding:4px 10px; border-radius:4px;")
    return label


class BfdrWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"GTU Lab Otomasyon | BFDR {'[SİMÜLASYON]' if SIM else ''}")
        self.resize(900, 600)
        page = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(page)
        v.setContentsMargins(32, 20, 32, 32)

        top = QtWidgets.QHBoxLayout()
        top.addStretch(1)
        top.addWidget(mode_strip(SIM))
        v.addLayout(top)

        v.addStretch(1)
        v.addWidget(QtWidgets.QLabel("BFDR", objectName="title"), 0, Qt.AlignHCenter)
        v.addWidget(QtWidgets.QLabel("Bluefors seyreltmeli soğutucu", objectName="muted"), 0, Qt.AlignHCenter)
        v.addSpacing(24)
        bluefors = BlueforsBox()
        bluefors.setMaximumWidth(760)
        v.addWidget(bluefors, 0, Qt.AlignHCenter)
        v.addSpacing(16)

        card = QtWidgets.QFrame(objectName="card")
        c = QtWidgets.QVBoxLayout(card)
        c.setContentsMargins(24, 18, 24, 18)
        c.addWidget(QtWidgets.QLabel("<b>Bu bölüm hazırlanıyor.</b>"))
        text = QtWidgets.QLabel(
            "Planlanan:<br>"
            "• Bluefors değerlerinin kaydı ve grafikleri<br>"
            "• Vektör mıknatısın kontrolü<br>"
            "• Ölçümlerin atto tarafıyla aynı düzende kaydedilmesi ve görüntülenmesi<br><br>"
            "Cihazlar, önce sadece okuma yapacak şekilde, sorumlu hocayla birlikte eklenecek.")
        text.setObjectName("muted")
        c.addWidget(text)
        card.setMaximumWidth(620)
        v.addWidget(card, 0, Qt.AlignHCenter)
        v.addStretch(2)
        self.setCentralWidget(page)


def main():
    app = app_kur()
    window = BfdrWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
