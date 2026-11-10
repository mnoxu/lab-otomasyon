# GTU Lab Otomasyon arayüzü.
#   python gui.py          -> gerçek cihazlar (attoDRY2100 + E8364B)
#   python gui.py --sim    -> simülasyon
#   (ya da GUI.bat / GUI_SIMULASYON.bat'a çift tıkla)

import os
import re
import sys
import ast
import html
import shutil
import json
import time
import threading
import traceback

import faulthandler

if sys.stderr is None:
    # pythonw (çift tıklama): konsol yok; açılış dahil bütün hatalar bu dosyaya düşsün
    sys.stderr = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "gui_error.log"),
                      "a", encoding="utf-8", buffering=1)
    sys.stderr.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} GUI start\n")
STARTUP_LOG = sys.stderr      # açılış adımları buraya (pythonw: gui_error.log, konsol: ekran)


def startup(text):
    try:
        STARTUP_LOG.write(f"[açılış {time.strftime('%H:%M:%S')}] {text}\n")
        STARTUP_LOG.flush()
    except Exception:
        pass

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError as error:
    # Çift tıklamada konsol yok: sessizce kapanmasın, ne yapılacağını söylesin
    hint = (f"PySide6 (Qt) yüklenemedi:\n{error}\n\n"
            "Çözüm (sırayla dene):\n"
            "1. Microsoft Visual C++ Redistributable (x64) en son sürümünü kur, bilgisayarı yeniden başlat:\n"
            "   https://aka.ms/vs/17/release/vc_redist.x64.exe\n"
            "2. Komut satırında:  python -m pip install --force-reinstall --no-cache-dir PySide6\n"
            "3. Anaconda kullanıyorsan: python.org'dan kurulan normal Python ile dene (conda'nın eski DLL'leri karışabilir).")
    sys.stderr.write(hint + "\n")
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, hint, "GTU Lab Otomasyon", 0x10)
    raise SystemExit(1)
from PySide6.QtCore import Qt

import numpy as np
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")    # PyQt5 de kuruluysa pyqtgraph onu seçmesin
import pyqtgraph as pg

from lab.config import Config, GROUPS, UNITS, HELP, CHOICES, SAMPLE_FIELDS, label as nice
from lab.vna import Vna, TRACE_FORMAT_INFO, busy_reasons, note_text, snapshot_changes
from lab.attodry import START_FUNC, HW_AXIS_MAX_OE, HW_VECTOR_MAX_OE, target_changes
from lab import sweeps, notify, surum, gecmis, tema, ceviri
from lab.ceviri import t
from lab.tema import col, css
from lab.analysis import find_series
from plots import HistoryPage, NoteDialog, SeriesSummary, SweepPlots, Viewer

SIM = "--sim" in sys.argv
HERE = os.path.dirname(os.path.abspath(__file__))
LAST_CONFIG = os.path.join(HERE, "last_config.json")
QUEUE_FILE = os.path.join(HERE, "queue.json")
HK_DIR = os.path.join(HERE, "kriyostat_log")     # günlük CSV: Bluefors log'ları gibi
PRESET_DIR = os.path.join(HERE, "hazir_ayarlar")
PLAN_DIR = os.path.join(HERE, "planlar")            # kaydedilmiş kuyruk planları (SENTEZ'deki sequence planı)
RUN_MARKER = os.path.join(HERE, "calisan_deney.json")   # deney sürerken var; program çökerse kalır
BASIC_VNA = ["center_ghz", "span_ghz", "points", "ifbw_hz", "rf_power_dbm"]   # Deney sekmesinde de görünür
HISTORY_S = 3 * 3600
MAX_SERIES = 200            # Seri üret'in tek seferde üretebileceği en fazla iş
STATUS_ICON = {"bekliyor": "⏳", "çalışıyor": "▶", "bitti": "✅", "hata": "❌", "abort": "■"}
# Boş bırakılabilen sayı alanları (None = kontrol yok)
OPTIONAL_NUMBERS = {"total_field_limit_oe", "magnet_temp_max_k", "magnet_temp_max_rise_k",
                    "alarm_sample_max_k", "alarm_magnet_max_k", "alarm_vti_max_k"}


def keep_awake(on):
    """Deney sürerken Windows uyku moduna geçmesin (gece kuyruğu yarıda kalır, bağlantılar kopar).
    Ekran kapanabilir; sadece sistem uykusu engellenir. GUI iş parçacığından çağrılmalı."""
    if os.name != "nt":
        return
    try:
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
    except Exception as error:
        print("Uyku engeli ayarlanamadı:", error)


def read_hk(folder, since, max_points=4000):
    """Kriyostat kayıt defterinden (kriyostat_log/GÜN.csv) since (unix s) sonrası: [(t, sample, vti, magnet)].
    Çok satır varsa eşit aralıkla seyreltir (grafik için)."""
    rows, now = [], time.time()
    for days_ago in range(int((now - since) // 86400) + 1, -1, -1):
        path = os.path.join(folder, time.strftime("%Y-%m-%d", time.localtime(now - days_ago * 86400)) + ".csv")
        try:
            with open(path, encoding="utf-8") as f:
                header = f.readline().strip().split(",")
                cols = [header.index(c) for c in ("unix", "sample_K", "vti_K", "magnet_K")]
                for line in f:
                    v = line.split(",")
                    try:
                        row = tuple(float(v[k]) if v[k] else float("nan") for k in cols)
                    except (ValueError, IndexError):
                        continue                   # yarım / bozuk satır
                    if row[0] >= since:
                        rows.append(row)
        except (OSError, ValueError):
            continue                               # o gün kayıt yok
    return rows[::max(1, len(rows) // max_points)]


def item_text(item):
    """Kuyruk satırı: deney özeti ya da yardımcı adım."""
    if item["label"] in sweeps.QUEUE_STEPS:
        return sweeps.step_text(item["label"], item.get("param"))
    text = summary(item["label"], item["cfg"])
    resume = getattr(item["cfg"], "resume_file", "")
    return f"↻ Devam ({os.path.basename(resume)}): {text}" if resume else text


def item_estimate(item):
    if item["label"] in sweeps.QUEUE_STEPS:
        return sweeps.step_estimate(item["label"], item.get("param"), item["cfg"])
    return sweeps.estimate_s(item["cfg"], sweeps.KINDS[item["label"]])


HW_LIMITS_TEXT = (f"Kullanıcı sınırı yok: donanım sınırları uygulanıyor (X/Y {HW_AXIS_MAX_OE['X'] / 1e4:g} T, "
                  f"Z {HW_AXIS_MAX_OE['Z'] / 1e4:g} T, vektör {HW_VECTOR_MAX_OE / 1e4:g} T).")


def no_limits(cfg):
    """Kullanıcı donanımdan küçük bir sınır vermemiş: etkin sınırlar = donanım sınırları."""
    try:
        return (all(sweeps.axis_limit(cfg, a) == HW_AXIS_MAX_OE[a] for a in "XYZ")
                and sweeps.vector_limit(cfg) == HW_VECTOR_MAX_OE)
    except (TypeError, ValueError, AttributeError):
        return False


def summary(label, cfg):
    """Kuyruk listesinde bir satırlık özet."""
    kind = sweeps.KINDS[label]
    if getattr(cfg, "sample_name", ""):
        label = f"{label} [{cfg.sample_name}]"
    if getattr(cfg, "series", ""):
        label = f"⟨{cfg.series} #{cfg.series_index}⟩ {label}"
    if kind == "field":
        detail = "; ".join(f"{a}: {sweeps.format_segments(cfg.field_segments_oe.get(a, []))}"
                           for a in cfg.axis_order) + " Oe"
    elif kind == "vector":
        detail = f"|B| {sweeps.format_segments(cfg.b_segments_oe)} Oe, θ={cfg.theta_deg:g}° φ={cfg.phi_deg:g}°"
    elif kind == "theta_phi":
        detail = (f"|B|={cfg.tp_b_oe:g} Oe, θ {cfg.theta_start_deg:g}→{cfg.theta_stop_deg:g}/{cfg.theta_step_deg:g}°, "
                  f"φ {cfg.phi_start_deg:g}→{cfg.phi_stop_deg:g}/{cfg.phi_step_deg:g}°")
    elif kind == "power":
        detail = f"{cfg.power_start_dbm:g}→{cfg.power_stop_dbm:g}/{cfg.power_step_db:g} dBm @ {cfg.target_temp_k:g} K"
    else:
        if cfg.temperature_points_k:          # eski kayıttan gelen düzensiz liste
            pts = cfg.temperature_points_k
            detail = f"{len(pts)} nokta (liste) {pts[0]:g}→{pts[-1]:g} K"
        else:
            detail = f"{cfg.temp_start_k:g}→{cfg.temp_stop_k:g}/{cfg.temp_step_k:g} K"
    if kind in ("field", "vector", "theta_phi"):
        detail += f" @ {cfg.target_temp_k:g} K ({cfg.temperature_mode})"
    return (f"{label}: {detail} | VNA {cfg.center_ghz:g} GHz, {cfg.points} pt, {cfg.rf_power_dbm:g} dBm"
            f" | {cfg.data_file or 'otomatik ad'}")

STYLE = """
QWidget { background: #161a1f; color: #d6dde6; font-family: Segoe UI; font-size: 10pt; }
QMainWindow::separator { background: #161a1f; width: 6px; height: 6px; }
QMenuBar { background: #12151a; font-size: 11pt; }
QMenuBar::item { padding: 6px 14px; }
QMenu { font-size: 10.5pt; }
QMenu::item { padding: 6px 28px 6px 18px; }
QLabel#pagetitle { color: #ffffff; font-size: 13pt; font-weight: bold; padding: 8px 14px;
                   border-bottom: 1px solid #323a44; }
QMenuBar::item:selected, QMenu::item:selected { background: #2b4a66; }
QMenu { background: #1e2329; border: 1px solid #323a44; }
QToolBar { background: #12151a; border: none; spacing: 6px; padding: 4px; }
QLineEdit, QComboBox, QPlainTextEdit, QAbstractSpinBox, QListWidget {
    background: #0e1115; border: 1px solid #2c333c; border-radius: 4px; padding: 3px 5px; }
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus { border-color: #4fa3e3; }
QAbstractSpinBox { color: #4fe3c1; font-family: Consolas; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { subcontrol-origin: border; width: 16px;
    background: #252b33; border-left: 1px solid #323a44; }
QAbstractSpinBox::up-button { subcontrol-position: top right; border-top-right-radius: 4px;
    border-bottom: 1px solid #323a44; }
QAbstractSpinBox::down-button { subcontrol-position: bottom right; border-bottom-right-radius: 4px; }
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover { background: #2f3740; }
QAbstractSpinBox::up-button:pressed, QAbstractSpinBox::down-button:pressed { background: #2b4a66; }
QAbstractSpinBox::up-arrow { image: url("@up"); width: 9px; height: 9px; }
QAbstractSpinBox::down-arrow { image: url("@down"); width: 9px; height: 9px; }
QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::up-arrow:off { image: url("@up_off"); }
QAbstractSpinBox::down-arrow:disabled, QAbstractSpinBox::down-arrow:off { image: url("@down_off"); }
QGroupBox { border: 1px solid #2c333c; border-radius: 6px; margin-top: 12px; padding: 8px 6px 6px 6px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #8a96a3; }
QToolTip { background: #1e2329; color: #d6dde6; border: 1px solid #4fa3e3; padding: 6px; }
QPlainTextEdit { font-family: Consolas; font-size: 9pt; }
QTabWidget::pane { border: none; border-top: 1px solid #2c333c; }
QTabBar::tab { background: transparent; color: #8a96a3; padding: 6px 12px; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #ffffff; border-bottom: 2px solid #4fa3e3; }
QTabBar::tab:hover { color: #d6dde6; }
QPushButton, QToolButton { background: #252b33; border: 1px solid #323a44; border-radius: 5px; padding: 6px 12px; }
QPushButton:hover, QToolButton:hover { background: #2f3740; border-color: #4a5563; }
QPushButton:checked { background: #7a5a00; color: white; }
QPushButton:disabled, QToolButton:disabled { color: #4d555e; background: #1c2026; }
QPushButton#start { background: #1f7a43; border-color: #2a9a57; font-weight: bold; color: white; }
QPushButton#start:disabled { background: #1f2a23; color: #4d5e52; border-color: #26322a; }
QPushButton#abort { background: #b02222; border-color: #d03030; font-weight: bold; font-size: 12pt; color: white; }
QPushButton#abort:disabled { background: #2a1e1e; color: #5e4d4d; border-color: #33262a; }
QLabel#value { font-family: Consolas; font-size: 13pt; color: #4fe3c1; background: #0e1115;
               border-radius: 4px; padding: 2px 8px; }
QLabel#caption { color: #8a96a3; }
QProgressBar { border: none; border-radius: 4px; text-align: center; background: #0e1115; max-height: 14px; }
QProgressBar::chunk { background: #4fa3e3; border-radius: 4px; }
QScrollArea { border: none; }
QSplitter::handle { background: #161a1f; }
QFrame#header { background: #12151a; border-bottom: 1px solid #2c333c; }
QTabWidget#main > QTabBar::tab { padding: 10px 22px; font-size: 11pt; }
QFrame#card { background: #1e2329; border-radius: 8px; }
QFrame#card QLabel, QFrame#card QCheckBox, QFrame#header QLabel, QFrame#header QCheckBox { background: transparent; }
QLabel#cardtitle { color: #8a96a3; font-size: 8pt; font-weight: bold; }
QLabel#big { font-family: Consolas; font-size: 24pt; color: #4fe3c1; }
QLabel#small { font-family: Consolas; font-size: 11pt; color: #4fe3c1; }
QPushButton#seg { border-radius: 0; padding: 8px 14px; }
QTableWidget { background: #0e1115; alternate-background-color: #141920; color: #d6dde6;
    gridline-color: #2c333c; border: 1px solid #2c333c; border-radius: 4px;
    selection-background-color: #2b4a66; selection-color: #ffffff; }
QTableWidget QLineEdit { background: #1e2329; border: 1px solid #4fa3e3; border-radius: 0; padding: 0 4px; }
QHeaderView::section { background: #1e2329; color: #8a96a3; border: none; border-bottom: 1px solid #2c333c;
    padding: 6px; font-weight: bold; }
QTableCornerButton::section { background: #1e2329; border: none; }
QListWidget::item { padding: 4px; }
QListWidget::item:selected { background: #2b4a66; color: #ffffff; }
QComboBox QAbstractItemView { background: #1e2329; color: #d6dde6; selection-background-color: #2b4a66; }
QPushButton#seg:checked { background: #2b6cb0; border-color: #2b6cb0; color: white; font-weight: bold; }
"""


class Bus(QtCore.QObject):
    """İş parçacıklarından GUI'ye sinyaller (Qt kuyruklu bağlantı ile thread-safe)."""
    log = QtCore.Signal(str)
    point = QtCore.Signal(object)
    done = QtCore.Signal(bool, str)
    connected = QtCore.Signal(object, object, str)
    rf = QtCore.Signal(object)         # True / False / None (okunamadı)
    item_started = QtCore.Signal(object, str)      # iş, veri dosyası
    item_done = QtCore.Signal(object, str, str)    # iş, durum, mesaj
    step = QtCore.Signal(str, str)                 # durum makinesi adımı, detay
    checks = QtCore.Signal(object)                 # cihaz testi sonuçları
    telegram = QtCore.Signal(object, str)          # Telegram komutu: sohbet id, komut
    vna_taken = QtCore.Signal(str)                 # boştayken VNA'yı başka biri aldı (LabVIEW vb.)
    vna_snapshot = QtCore.Signal(object)           # boşta izlemenin son VNA okuması (Ana Sayfa VNA paneli)
    version = QtCore.Signal(str, str, str)         # sürüm kontrolü: seviye, kısa metin, ayrıntı


class Stream:
    """print() çıktısını log paneline (ve terminale) yönlendirir."""

    def __init__(self, bus, original):
        self.bus, self.original = bus, original

    def write(self, text):
        if self.original:
            self.original.write(text)
        self.bus.log.emit(t(text))

    def flush(self):
        if self.original:
            self.original.flush()


class Led(QtWidgets.QLabel):
    COLORS = {"off": "#3a3f45", "ok": "#2ee66b", "warn": "#f2c12e", "bad": "#ff3b3b"}

    def __init__(self, text):
        super().__init__()
        self.caption = t(text)
        self.set("off")

    def set(self, state):
        self.setText(f"<span style='color:{self.COLORS[state]}; font-size:13pt'>●</span> {self.caption}&nbsp;&nbsp;")


class DoubleBox(QtWidgets.QDoubleSpinBox):
    """Birimli, sınırlı sayısal kontrol. Fare tekerleği sadece odaktayken çalışır (kaydırırken kazara değişmesin)."""

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class IntBox(QtWidgets.QSpinBox):

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


def number_box(name, default):
    unit, lo, hi, decimals, step = UNITS[name]
    box = IntBox() if isinstance(default, int) else DoubleBox()
    if isinstance(box, DoubleBox):
        box.setDecimals(decimals)
    box.setRange(lo, hi)
    box.setSingleStep(step)
    if unit:
        box.setSuffix(f" {unit}")
    box.setFocusPolicy(Qt.StrongFocus)
    box.setLocale(QtCore.QLocale.c())    # Türkçe Windows'ta '.' binlik ayırıcı sayılıp 12.8 -> 128 olmasın
    box.setKeyboardTracking(False)       # yazarken değil, Enter/odak çıkınca değer değişsin
    return box


def tip(name):
    """Ayar ipucu (HTML; <p> içinde olunca Qt satırları kendisi kırar)."""
    text = HELP.get(name, "")
    if name in UNITS:
        unit, lo, hi = UNITS[name][:3]
        text += f"<br><i>Aralık: {lo:g} … {hi:g} {unit}</i>"
    return css(f"<p><b>{nice(name)}</b><br>{text}<br><span style='color:#8a96a3'>ayar adı: {name}</span></p>") if text else ""


class HelpIcon(QtWidgets.QLabel):
    """Mavi yuvarlak '?': fare üzerine gelince (ya da tıklayınca) açıklamayı hemen gösterir."""

    def __init__(self, text):
        super().__init__("?")
        self.help = text
        self.setFixedSize(16, 16)
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(Qt.WhatsThisCursor)
        self.setStyleSheet("background:#2b6cb0; color:white; border-radius:8px; font-weight:bold; font-size:8pt;")

    def enterEvent(self, event):
        QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), self.help, self)   # pencere aktif olmasa da
        super().enterEvent(event)

    def mousePressEvent(self, event):
        QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), self.help, self)


def help_label(name):
    """Ayar adı + mavi '?' + varsayılandan farklıysa '↺' (w.name_label, w.reset)."""
    w = QtWidgets.QWidget()
    h = QtWidgets.QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(5)
    w.name_label = QtWidgets.QLabel(nice(name))
    w.name_label.setToolTip(tip(name))
    h.addWidget(w.name_label)
    if name in HELP:
        h.addWidget(HelpIcon(tip(name)))
    w.reset = QtWidgets.QToolButton(text="↺")
    w.reset.setToolTip("Varsayılan değere döndür")
    w.reset.setStyleSheet(css("padding:0 4px; color:#f2c12e;"))
    w.reset.hide()
    h.addWidget(w.reset)
    h.addStretch(1)
    return w


def norm(x):
    """Varsayılanla karşılaştırma için: tuple -> list, 10 == 10.0, kayan nokta gürültüsü yok."""
    if isinstance(x, bool) or x is None or isinstance(x, str):
        return x
    if isinstance(x, (int, float)):
        return round(float(x), 9)
    if isinstance(x, dict):
        return {k: norm(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [norm(v) for v in x]
    return x


class SegmentTable(QtWidgets.QWidget):
    """Field taraması: her satır bir eksen ve parçaları (başla, adım, bitir, adım, bitir, …):
    '0,50,1000,100,3000' = 0→1000 50'şer, 1000→3000 100'er. Eksenler tablodaki sırayla taranır."""
    changed = QtCore.Signal()

    def __init__(self):
        super().__init__()
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.table = QtWidgets.QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Eksen", "Parçalar: başla, adım, bitir, adım, bitir, … (Oe)"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setMinimumHeight(160)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(32)     # hücredeki X/Y/Z kutusu sığsın
        self.table.itemChanged.connect(lambda _: self.changed.emit())
        v.addWidget(self.table)
        h = QtWidgets.QHBoxLayout()
        for text, slot, help_text in (
                ("+ Eksen", lambda: self.add_row(), "Tabloda olmayan bir ekseni sona ekler."),
                ("Sil", self.remove_row, "Seçili ekseni siler."),
                ("▲", lambda: self.move(-1), "Seçili ekseni bir öne alır (önce o taranır)."),
                ("▼", lambda: self.move(1), "Seçili ekseni bir arkaya alır.")):
            button = QtWidgets.QPushButton(text)
            button.setToolTip(help_text)
            button.clicked.connect(slot)
            h.addWidget(button)
        v.addLayout(h)

    def raw(self, row):
        item = self.table.item(row, 1)
        return self.table.cellWidget(row, 0).currentText(), item.text() if item else ""

    def add_row(self, axis=None, text=None, row=None):
        n = self.table.rowCount()
        if axis is None:
            used = self.axes()
            axis = next((a for a in "ZXY" if a not in used), "Z")
            text = "0,10,30"
        row = n if row is None else row
        self.table.blockSignals(True)
        self.table.insertRow(row)
        combo = QtWidgets.QComboBox()
        combo.addItems(["X", "Y", "Z"])
        combo.setCurrentText(axis)
        combo.currentTextChanged.connect(lambda _: self.changed.emit())
        self.table.setCellWidget(row, 0, combo)
        self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(text))
        self.table.blockSignals(False)
        self.changed.emit()

    def remove_row(self):
        row = self.table.currentRow()
        self.table.removeRow(row if row >= 0 else self.table.rowCount() - 1)
        self.changed.emit()

    def move(self, step):
        row = self.table.currentRow()
        if 0 <= row < self.table.rowCount() and 0 <= row + step < self.table.rowCount():
            axis, text = self.raw(row)
            self.blockSignals(True)
            self.table.removeRow(row)
            self.add_row(axis, text, row + step)
            self.blockSignals(False)
            self.table.selectRow(row + step)
            self.changed.emit()

    def axes(self):
        order = []
        for row in range(self.table.rowCount()):
            axis = self.raw(row)[0]
            if axis not in order:
                order.append(axis)
        return order

    def value(self):
        segments = {"X": [], "Y": [], "Z": []}
        for row in range(self.table.rowCount()):
            axis, text = self.raw(row)
            try:
                segments[axis] += sweeps.parse_segments(text)
            except ValueError as error:
                raise ValueError(f"{axis} satırı: {error}")
        if not any(segments.values()):
            raise ValueError("en az bir eksen gir")
        return segments

    def set_value(self, segments, order=None):
        self.blockSignals(True)
        self.table.setRowCount(0)
        for axis in order or ["X", "Y", "Z"]:
            if (segments or {}).get(axis):
                self.add_row(axis, sweeps.format_segments(segments[axis]))
        self.blockSignals(False)
        self.changed.emit()


class NoWheel(QtCore.QObject):
    """Fare tekerleği açılır listeyi (SET_AND_WAIT / CHECK_ONLY) ya da sayı kutusunu değiştirmesin: sayfayı
    kaydırırken üstünden geçince ayar fark edilmeden değişiyordu. Teker sayfayı kaydırmaya devam eder
    (olay yok sayılır, üstteki kaydırma alanına geçer). Değer yazarak / oklarla / tıklayıp seçerek değişir."""

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Wheel and isinstance(obj, (QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox)):
            event.ignore()
            return True
        return False


class Translator(QtCore.QObject):
    """İngilizce seçiliyse: her pencere parçası ilk kez gösterilirken (Polish) üstündeki yazıları çevirir.
    Sonradan değişen yazılar install_translation'daki setText / setToolTip ... sarmalarıyla çevrilir."""

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Polish and isinstance(obj, QtWidgets.QWidget):
            w = obj
            if w.toolTip():
                w.setToolTip(w.toolTip())
            if w.isWindow() and w.windowTitle():
                w.setWindowTitle(w.windowTitle())
            if isinstance(w, (QtWidgets.QLabel, QtWidgets.QAbstractButton)) and w.text():
                w.setText(w.text())
            elif isinstance(w, QtWidgets.QGroupBox) and w.title():
                w.setTitle(w.title())
            elif isinstance(w, QtWidgets.QLineEdit) and w.placeholderText():
                w.setPlaceholderText(w.placeholderText())
            elif isinstance(w, QtWidgets.QTabBar):
                for i in range(w.count()):
                    w.setTabText(i, t(w.tabText(i)))
                    w.setTabToolTip(i, t(w.tabToolTip(i)))
            elif isinstance(w, QtWidgets.QTableWidget):
                for i in range(w.columnCount()):
                    if w.horizontalHeaderItem(i):
                        w.horizontalHeaderItem(i).setText(t(w.horizontalHeaderItem(i).text()))
            elif isinstance(w, (QtWidgets.QMenu, QtWidgets.QMenuBar)):
                for action in w.actions():
                    action.setText(action.text())
                    action.setToolTip(t(action.toolTip()))
        return False


def install_translation(app):
    """Ekrana yazı koyan Qt çağrılarını t() ile sarar (sadece İngilizce seçiliyse, pencere kurulmadan önce).
    Açılır listelerin (QComboBox) öğeleri bilerek sarılmaz: kod seçili öğenin yazısını geri okuyor."""
    def translated(method, only=None):
        def wrapper(*args, **kwargs):
            args = [t(a) if isinstance(a, str) and (only is None or i in only)
                    else [t(x) for x in a] if only is None and isinstance(a, list) and all(isinstance(x, str) for x in a)
                    else a for i, a in enumerate(args)]
            return method(*args, **kwargs)
        return wrapper

    W = QtWidgets
    for cls, names in ((W.QLabel, ["setText"]), (W.QAbstractButton, ["setText"]), (QtGui.QAction, ["setText"]),
                       (W.QWidget, ["setToolTip", "setWindowTitle"]), (W.QGroupBox, ["setTitle"]),
                       (W.QLineEdit, ["setPlaceholderText"]), (W.QTabWidget, ["addTab", "insertTab", "setTabText"]),
                       (W.QTableWidget, ["setHorizontalHeaderLabels"]), (W.QListWidget, ["addItem"]),
                       (W.QMessageBox, ["setText", "setInformativeText", "addButton"]),
                       (W.QDialogButtonBox, ["addButton"]), (W.QMenu, ["addAction", "addMenu"]),
                       (W.QMenuBar, ["addMenu"]), (W.QFormLayout, ["addRow"]),
                       (pg.PlotItem, ["setTitle", "setLabel"])):
        for name in names:
            setattr(cls, name, translated(getattr(cls, name)))
    for name in ("getOpenFileName", "getSaveFileName", "getExistingDirectory"):     # sadece başlık; yol ve filtre değil
        setattr(W.QFileDialog, name, staticmethod(translated(getattr(W.QFileDialog, name), only={1})))
    app.translator = Translator(app)
    app.installEventFilter(app.translator)


class Popup(QtWidgets.QDialog):
    """QMessageBox yerine: kenarından büyütülüp küçültülür, uzun metin kaydırılır (QMessageBox sabit boyutlu).
    kind: question / warning / information / critical. buttons: QMessageBox.Yes | No | Ok | Cancel."""
    KINDS = {"question": "Question", "warning": "Warning", "information": "Information", "critical": "Critical"}

    def __init__(self, parent, kind, title, text, buttons=None, default=None):
        super().__init__(parent)
        W = QtWidgets
        self.setWindowTitle(title)
        self.setSizeGripEnabled(True)
        self.choice = W.QMessageBox.NoButton             # Esc / pencereyi kapatma
        icon = W.QLabel()
        icon.setPixmap(self.style().standardIcon(getattr(W.QStyle, "SP_MessageBox" + self.KINDS[kind])).pixmap(40))
        text = t(text)               # bütün metin bir çeviri kalıbı; bölmeden önce çevir (QTextBrowser sarılı değil)
        body, _, question = text.rpartition("\n\n")     # soru (son paragraf) kaydırılan metnin dışında: hep görünür
        if kind != "question" or not body or len(question) > 200:
            body, question = text, ""
        view = W.QTextBrowser(frameShape=W.QFrame.NoFrame)     # QLabel + QScrollArea sağdan kesiyordu
        view.setStyleSheet("QTextBrowser { background: transparent; }")
        view.setFocusPolicy(Qt.NoFocus)                  # Enter yine butona gitsin (QMessageBox gibi)
        (view.setHtml if QtGui.Qt.mightBeRichText(body) else view.setPlainText)(body)
        top = W.QHBoxLayout()
        top.addWidget(icon, 0, Qt.AlignTop)
        top.addWidget(view, 1)
        self.buttons = W.QDialogButtonBox()
        if buttons is None:
            buttons = W.QMessageBox.Yes | W.QMessageBox.No if kind == "question" else W.QMessageBox.Ok
        for name in ("Yes", "No", "Ok", "Cancel"):
            if buttons & getattr(W.QMessageBox, name):
                button = self.buttons.addButton(getattr(W.QDialogButtonBox, name))
                button.clicked.connect(lambda _=False, name=name: self.pick(name))
                if default == getattr(W.QMessageBox, name):
                    button.setDefault(True)
                    button.setFocus()
        layout = W.QVBoxLayout(self)
        layout.addLayout(top, 1)
        if question:
            ask = W.QLabel()
            ask.setText(question)
            ask.setWordWrap(True)
            ask.setStyleSheet("font-weight: bold;")
            ask.setContentsMargins(icon.sizeHint().width() + top.spacing(), 0, 0, 0)   # metinle aynı hizada
            layout.addWidget(ask)
        layout.addWidget(self.buttons)
        area = self.screen().availableGeometry()
        doc = view.document()
        doc.setTextWidth(-1)                             # satırları kırmadan doğal genişliği ölç
        width = int(min(max(doc.idealWidth() + 110, 380), 680, area.width() - 40))
        doc.setTextWidth(width - 110)
        self.resize(width, int(min(doc.size().height() + (150 if question else 110), area.height() * 0.8)))

    def pick(self, name):
        self.choice = getattr(QtWidgets.QMessageBox, name)
        self.accept()

    def ask(self):
        self.exec()
        return self.choice


class TimeAxis(pg.DateAxisItem):
    """Saat ekseni; gün değişiminde 'Sat 31' yerine 'Cmt 31' (Python gün/ay adlarını İngilizce yazar)."""
    TR = dict(zip("Mon Tue Wed Thu Fri Sat Sun Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
                  "Pzt Sal Çar Per Cum Cmt Paz Oca Şub Mar Nis May Haz Tem Ağu Eyl Eki Kas Ara".split()))

    def tickStrings(self, values, scale, spacing):
        strings = super().tickStrings(values, scale, spacing)
        if ceviri.LANG == "en":
            return strings
        return [re.sub(r"[A-Z][a-z]{2}", lambda m: self.TR.get(m.group(), m.group()), s) for s in strings]


def install_popups():
    """QMessageBox.question/warning/information/critical çağrılarını Popup'a yönlendirir (plots.py dahil)."""
    for kind in Popup.KINDS:
        setattr(QtWidgets.QMessageBox, kind, staticmethod(
            lambda parent, title, text, buttons=None, default=None, kind=kind:
            Popup(parent, kind, title, text, buttons, default).ask()))


class TraceGrid(QtWidgets.QWidget):
    """Notebook'taki SELECTED_TRACES: 4 S-parametresi x 8 format onay kutusu. Hiçbiri = VNA'daki trace'ler."""
    changed = QtCore.Signal()
    PARAMS = ("S11", "S21", "S12", "S22")

    def __init__(self):
        super().__init__()
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        self.boxes = {}
        for column, fmt in enumerate(TRACE_FORMAT_INFO, start=1):
            head = QtWidgets.QLabel(fmt, alignment=Qt.AlignCenter)
            head.setToolTip(TRACE_FORMAT_INFO[fmt]["description"])
            grid.addWidget(head, 0, column)
        for row, parameter in enumerate(self.PARAMS, start=1):
            grid.addWidget(QtWidgets.QLabel(parameter), row, 0)
            for column, fmt in enumerate(TRACE_FORMAT_INFO, start=1):
                name = f"CH1_{parameter}_{fmt}"
                box = QtWidgets.QCheckBox()
                box.setToolTip(f"{name}: {parameter} {TRACE_FORMAT_INFO[fmt]['description']}")
                box.toggled.connect(self.on_toggle)
                grid.addWidget(box, row, column, alignment=Qt.AlignCenter)
                self.boxes[name] = box
        self.status = QtWidgets.QLabel("", objectName="caption", wordWrap=True)
        grid.addWidget(self.status, len(self.PARAMS) + 1, 0, 1, len(TRACE_FORMAT_INFO) + 1)
        self.on_toggle()

    def on_toggle(self, *_):
        n = len(self.value())
        self.status.setText("Hiçbiri seçili değil → VNA'daki mevcut trace'ler okunur." if not n else
                            css(f"<span style='color:#ff6b6b'>{n} seçili, en fazla 8!</span>") if n > 8 else
                            f"{n}/8 seçili → deney başında VNA'daki trace'ler silinip bunlar kurulur.")
        self.changed.emit()

    def value(self):
        return [name for name, box in self.boxes.items() if box.isChecked()]     # TRACE_DEFINITIONS sırası

    def set_value(self, names):
        names = names if isinstance(names, list) else []
        unknown = [n for n in names if n not in self.boxes]
        if unknown:
            print(f"UYARI: bilinmeyen trace(ler) atlandı: {unknown}")
        for name, box in self.boxes.items():
            box.blockSignals(True)
            box.setChecked(name in names)
            box.blockSignals(False)
        self.on_toggle()


def trace_text(cfg):
    """Onay penceresi için: ölçülecek trace'ler."""
    return ", ".join(cfg.selected_traces) if cfg.selected_traces else "VNA'daki mevcut trace'ler (deney başında okunur)"


class HoverMenus(QtCore.QObject):
    """Menü çubuğu: fare bir başlığın üstüne gelince menüsü tıklamadan açılır."""

    def eventFilter(self, bar, event):
        if event.type() == QtCore.QEvent.MouseMove and not any(m.isVisible() for m in bar.findChildren(QtWidgets.QMenu)):
            action = bar.actionAt(event.position().toPoint())
            if action is not None and action.menu() is not None:
                bar.setActiveAction(action)
        return False


class SphereDiagram(QtWidgets.QWidget):
    """Küresel koordinatlar (r, θ, φ) çizimi: eğik izdüşüm, x sol-aşağı, y sağa, z yukarı.
    Kodla çizilir: her boyda keskin, renkler temadan. Tanım sweeps.spherical_to_cartesian_oe ile aynı."""
    THETA, PHI, R, K = np.radians(38), np.radians(55), 0.85, 0.55    # K: x ekseninin kısalma oranı

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(140)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)

    def paintEvent(self, event):
        k, c45 = self.K, np.sqrt(0.5)
        u_min, u_max, v_min, v_max = -k * c45 * 1.12 - 0.1, 1.35, -1.25, k * c45 * 1.12 + 0.1
        s = min(self.width() / (u_max - u_min), self.height() / (v_max - v_min))
        ox = (self.width() - s * (u_max + u_min)) / 2
        oy = (self.height() - s * (v_max + v_min)) / 2

        def at(x, y, z):
            return QtCore.QPointF(ox + s * (y - k * x * c45), oy + s * (-z + k * x * c45))

        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)

        def pen(color, width=1.0, dashed=False):
            q = QtGui.QPen(QtGui.QColor(col(color)), width)
            if dashed:
                q.setStyle(Qt.DashLine)
            p.setPen(q)

        def text(point, label, size=0.11, dx=0.0, dy=0.0):
            font = QtGui.QFont("Times New Roman")
            font.setItalic(True)
            font.setPixelSize(max(10, int(s * size)))
            p.setFont(font)
            box = QtCore.QRectF(point.x() + dx * s - 60, point.y() + dy * s - 20, 120, 40)
            p.drawText(box, Qt.AlignCenter, label)

        pen("#323a44")                       # ızgara: arka duvar (yz), sol duvar (xz), zemin (xy)
        n = 8
        for i in range(n + 1):
            f = i / n
            for a, b in (((0, f, 0), (0, f, 1)), ((0, 0, f), (0, 1, f)), ((f, 0, 0), (f, 0, 1)),
                         ((0, 0, f), (1, 0, f)), ((f, 0, 0), (f, 1, 0)), ((0, f, 0), (1, f, 0))):
                p.drawLine(at(*a), at(*b))

        pen("#d6dde6", 1.6)                  # eksenler
        for end, label, d in (((1.12, 0, 0), "x", (-0.07, 0.06)), ((0, 1.12, 0), "y", (0.07, 0)),
                              ((0, 0, 1.12), "z", (0, -0.08))):
            p.drawLine(at(0, 0, 0), at(*end))
            text(at(*end), label, 0.13, *d)

        th, ph, r = self.THETA, self.PHI, self.R
        tip = (r * np.sin(th) * np.cos(ph), r * np.sin(th) * np.sin(ph), r * np.cos(th))
        foot = (tip[0], tip[1], 0)
        pen("#4fa3e3", 1.4, dashed=True)     # vektör, izdüşümü ve düşey
        for a, b in (((0, 0, 0), tip), (tip, foot), ((0, 0, 0), foot)):
            p.drawLine(at(*a), at(*b))
        pen("#4fa3e3", 1.6)
        arc = lambda pts: p.drawPolyline(QtGui.QPolygonF([at(*q) for q in pts]))
        arc([(0.3 * np.sin(a) * np.cos(ph), 0.3 * np.sin(a) * np.sin(ph), 0.3 * np.cos(a))
             for a in np.linspace(0, th, 24)])                                     # θ: z ekseninden
        arc([(0.22 * np.cos(b), 0.22 * np.sin(b), 0) for b in np.linspace(0, ph, 24)])   # φ: x ekseninden
        cross = at(*tip)
        p.drawLine(cross + QtCore.QPointF(-4, -4), cross + QtCore.QPointF(4, 4))
        p.drawLine(cross + QtCore.QPointF(-4, 4), cross + QtCore.QPointF(4, -4))

        pen("#d6dde6")
        text(at(*tip), "(r, θ, φ)", 0.11, 0.2, -0.06)
        text(at(*(v / 2 for v in tip)), "r", 0.12, -0.06, -0.04)
        text(at(0.42 * np.sin(th / 2) * np.cos(ph), 0.42 * np.sin(th / 2) * np.sin(ph), 0.42 * np.cos(th / 2)), "θ")
        text(at(0.36 * np.cos(ph / 2), 0.36 * np.sin(ph / 2), 0), "φ", 0.11, 0, 0.03)
        p.end()


class KindPicker(QtWidgets.QWidget):
    """Deney türü seçici: yan yana butonlar (QComboBox gibi currentText / setCurrentText / currentTextChanged)."""
    currentTextChanged = QtCore.Signal(str)

    def __init__(self, kinds):
        super().__init__()
        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.group = QtWidgets.QButtonGroup(self)
        for kind in kinds:
            button = QtWidgets.QPushButton(kind, objectName="seg", checkable=True)
            self.group.addButton(button)
            h.addWidget(button)
        self.group.buttons()[0].setChecked(True)
        self.group.buttonToggled.connect(lambda button, on: on and self.currentTextChanged.emit(button.text()))

    def currentText(self):
        return self.group.checkedButton().text()

    def setCurrentText(self, text):
        for button in self.group.buttons():
            if button.text() == text:
                button.setChecked(True)


class StepStrip(QtWidgets.QFrame):
    """LabVIEW durum makinesi göstergesi: aktif adım yanar, yanında adım detayı."""

    def __init__(self):
        super().__init__()
        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(3)
        self.job = QtWidgets.QLabel("Boşta", objectName="caption")
        self.job.setMinimumWidth(170)
        h.addWidget(self.job)
        self.labels = {}
        for name in sweeps.STEPS:
            label = QtWidgets.QLabel(name)
            label.setAlignment(Qt.AlignCenter)
            label.setMinimumWidth(70)
            self.labels[name] = label
            h.addWidget(label)
        self.detail = QtWidgets.QLabel("", objectName="caption")
        h.addWidget(self.detail, 1)
        self.set_step("", "")

    def set_step(self, name, detail):
        for step, label in self.labels.items():
            active = step == name
            color = "#7a5a00" if active and step == "Duraklatıldı" else \
                "#8a1d1d" if active and step == "Güvenli kapanış" else "#1f7a43" if active else col("#1e2329")
            label.setStyleSheet(f"background:{color}; color:{'white' if active else col('#5d6670')};"
                                f"padding:3px; border-radius:3px; font-weight:{'bold' if active else 'normal'};")
        self.detail.setText(detail)

    def set_job(self, text):
        self.job.setText(text)


def temp_color(T):
    """1 K mavi -> 300 K kırmızı (log ölçek)."""
    if T is None or not np.isfinite(T):
        return QtGui.QColor("#3a3f45")
    x = float(np.clip(np.log10(max(T, 1.0)) / np.log10(300.0), 0, 1))
    return QtGui.QColor.fromHsvF(0.62 * (1 - x), 0.75, 0.95)


def fmt_k(T):
    return "-" if T is None or not np.isfinite(T) else f"{T:.3f} K"


def scaled_painter(widget, width, height):
    """Sabit boyutlu (width x height) mantıksal tuvale çizen, pencereye ortalanıp ölçeklenen painter."""
    p = QtGui.QPainter(widget)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    scale = min(widget.width() / width, widget.height() / height)
    p.translate((widget.width() - width * scale) / 2, (widget.height() - height * scale) / 2)
    p.scale(scale, scale)
    return p


class Cryostat(QtWidgets.QWidget):
    """Kriyostat şeması: VTI, split-pair mıknatıs, numune, RF hattı. Her parça kendi sıcaklığıyla etiketli;
    renkler sıcaklığı gösterir (mavi soğuk -> kırmızı sıcak). Pencereyle birlikte ölçeklenir."""
    W, H = 300, 380

    def __init__(self):
        super().__init__()
        self.setMinimumSize(220, 280)
        self.s = {}

    def update_state(self, **state):
        self.s = state
        self.update()

    def paintEvent(self, _):
        s, p = self.s, scaled_painter(self, self.W, self.H)
        pen = lambda color, w=1.5: QtGui.QPen(QtGui.QColor(color), w)

        def text(x, y, value, color="#8a96a3", size=9, bold=False, center=False):
            font = QtGui.QFont("Segoe UI", size)
            font.setBold(bold)
            p.setFont(font)
            p.setPen(QtGui.QColor(color))
            rect = QtCore.QRectF(x - 100, y, 200, 18) if center else QtCore.QRectF(x, y, 200, 18)
            p.drawText(rect, (Qt.AlignHCenter if center else Qt.AlignLeft) | Qt.AlignVCenter, value)

        # Vakum gövdesi + üst flanş
        p.setPen(pen("#4a5563", 2))
        p.setBrush(QtGui.QColor("#12161b"))
        p.drawRoundedRect(QtCore.QRectF(30, 26, 240, 330), 16, 16)
        p.setBrush(QtGui.QColor("#3a4350"))
        p.drawRoundedRect(QtCore.QRectF(18, 10, 264, 18), 4, 4)

        # VTI
        vti = temp_color(s.get("vti"))
        fill = QtGui.QColor(vti)
        fill.setAlpha(55)
        p.setPen(pen(vti.name(), 1.5))
        p.setBrush(fill)
        p.drawRect(QtCore.QRectF(108, 28, 84, 282))
        text(116, 34, "VTI", "#d6dde6", 9, True)
        text(116, 50, fmt_k(s.get("vti")), vti.name(), 9)

        # Split-pair mıknatıs
        magnet = temp_color(s.get("magnet"))
        fields = s.get("fields") or {}
        energized = any(v is not None and abs(v) > 1 for v in fields.values())
        p.setPen(pen("#f2a33a" if energized else "#4a5563", 2))
        for x0 in (44, 206):
            p.setBrush(magnet.darker(250))
            p.drawRoundedRect(QtCore.QRectF(x0, 180, 50, 100), 6, 6)
            for k in range(1, 7):
                p.drawLine(QtCore.QPointF(x0 + 6, 180 + 14.3 * k), QtCore.QPointF(x0 + 44, 180 + 14.3 * k))
        text(150, 318, "Mıknatıs", "#d6dde6", 9, True, center=True)
        text(150, 334, fmt_k(s.get("magnet")) + ("   alan var" if energized else ""),
             "#f2a33a" if energized else magnet.name(), 9, False, center=True)

        # RF hattı (flanştan numuneye)
        rf = s.get("rf")
        p.setPen(pen("#f2c12e" if rf else "#4a5563", 2.5 if rf else 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawPolyline([QtCore.QPointF(180, 28), QtCore.QPointF(180, 230), QtCore.QPointF(163, 230)])
        text(150, 66, "RF açık" if rf else "RF", "#f2c12e" if rf else "#5d6670", 8, bool(rf), center=True)

        # Numune + ısıtıcı
        sample = temp_color(s.get("sample"))
        if s.get("heater"):
            glow = QtGui.QRadialGradient(QtCore.QPointF(150, 230), 26)
            glow.setColorAt(0, QtGui.QColor(255, 90, 40, 150))
            glow.setColorAt(1, QtGui.QColor(255, 90, 40, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(glow)
            p.drawEllipse(QtCore.QPointF(150, 230), 26, 26)
        p.setPen(pen("#d6dde6", 1.2))
        p.setBrush(sample)
        p.drawRect(QtCore.QRectF(138, 218, 24, 24))
        text(150, 252, "Numune", "#d6dde6", 9, True, center=True)
        text(150, 268, fmt_k(s.get("sample")), sample.name(), 10, True, center=True)
        heater = "  🔥" if s.get("heater") else ""
        text(150, 286, f"set {fmt_k(s.get('setpoint'))}{heater}", "#8a96a3", 8, False, center=True)

        if s.get("quench"):
            p.setPen(QtGui.QColor("#ff3b3b"))
            p.setFont(QtGui.QFont("Segoe UI", 26, QtGui.QFont.Bold))
            p.drawText(QtCore.QRectF(0, 0, self.W, self.H), Qt.AlignCenter, "QUENCH")
        p.end()


class FieldView(QtWidgets.QWidget):
    """Manyetik alanın 3B yönü (izometrik X-Y-Z), |B|, θ, φ ve son yönlerin izi.
    θ +Z'den, φ +X'ten +Y'ye (deney ayarlarıyla aynı tanım)."""
    W, H = 300, 320
    C, L = QtCore.QPointF(150, 150), 110.0
    EX, EY, EZ = (-0.866, 0.5), (0.866, 0.5), (0.0, -1.0)    # ekranda X sol-aşağı, Y sağ-aşağı, Z yukarı

    def __init__(self):
        super().__init__()
        self.setMinimumSize(220, 240)
        self.b = (0.0, 0.0, 0.0)
        self.trail = []              # son yönler (birim vektör)

    def set_field(self, fields):
        b = tuple(float(fields.get(a) or 0.0) for a in "XYZ")
        mag = float(np.sqrt(sum(v * v for v in b)))
        if mag > 1:
            u = tuple(v / mag for v in b)
            if not self.trail or np.dot(u, self.trail[-1]) < np.cos(np.radians(0.5)):
                self.trail = (self.trail + [u])[-40:]
        self.b = b
        self.update()

    def P(self, v, scale=1.0):
        x, y, z = v
        k = self.L * scale
        return QtCore.QPointF(self.C.x() + k * (x * self.EX[0] + y * self.EY[0] + z * self.EZ[0]),
                              self.C.y() + k * (x * self.EX[1] + y * self.EY[1] + z * self.EZ[1]))

    def paintEvent(self, _):
        p = scaled_painter(self, self.W, self.H)
        dashed = lambda color, w=1.0: QtGui.QPen(QtGui.QColor(col(color)), w, Qt.DashLine)
        p.setFont(QtGui.QFont("Segoe UI", 9))

        # Ekvator (XY düzlemi) ve dikey çember: derinlik hissi
        for circle in ([(np.cos(t), np.sin(t), 0) for t in np.linspace(0, 2 * np.pi, 73)],
                       [(np.cos(t), -np.cos(t), np.sin(t) * 1.414) for t in np.linspace(0, 2 * np.pi, 73)]):
            p.setPen(QtGui.QPen(QtGui.QColor(col("#262d36")), 1))
            p.drawPolyline([self.P(np.array(v) / np.linalg.norm(v)) for v in circle])

        # Eksenler: pozitif yön parlak + etiket, negatif yön soluk
        for name, unit in (("X", (1, 0, 0)), ("Y", (0, 1, 0)), ("Z", (0, 0, 1))):
            neg = tuple(-u for u in unit)
            p.setPen(dashed("#2f3742"))
            p.drawLine(self.C, self.P(neg))
            p.setPen(QtGui.QPen(QtGui.QColor(col("#5d6670")), 1.5))
            p.drawLine(self.C, self.P(unit, 1.08))
            label = self.P(unit, 1.2)
            p.setPen(QtGui.QColor(col("#b8c2cc")))
            p.drawText(QtCore.QRectF(label.x() - 10, label.y() - 9, 20, 18), Qt.AlignCenter, name)

        bx, by, bz = self.b
        mag, theta, phi = sweeps.cartesian_to_spherical_oe(bx, by, bz)
        # İz: son yönler
        for k, u in enumerate(self.trail[:-1]):
            color = QtGui.QColor(col("#ff6bd6"))
            color.setAlpha(40 + int(150 * k / max(1, len(self.trail) - 1)))
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawEllipse(self.P(u), 2.5, 2.5)

        if mag > 1:
            u = (bx / mag, by / mag, bz / mag)
            tip, foot = self.P(u), self.P((u[0], u[1], 0))
            p.setPen(dashed("#7a4a70"))             # XY düzlemine iz düşümü: derinlik ipucu
            p.drawLine(self.C, foot)
            p.drawLine(foot, tip)
            p.setPen(QtGui.QPen(QtGui.QColor(col("#ff6bd6")), 3.5, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(self.C, tip)
            angle = np.arctan2(tip.y() - self.C.y(), tip.x() - self.C.x())
            head = [tip] + [QtCore.QPointF(tip.x() - 13 * np.cos(angle + d), tip.y() - 13 * np.sin(angle + d))
                            for d in (0.42, -0.42)]
            p.setBrush(QtGui.QColor(col("#ff6bd6")))
            p.drawPolygon(head)
            info = f"|B| = {mag:.1f} Oe     θ = {theta:.1f}°     φ = {phi:.1f}°"
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QtGui.QColor(col("#5d6670")))
            p.drawEllipse(self.C, 4, 4)
            info = "|B| ≈ 0 Oe (alan yok)"
        p.setPen(QtGui.QColor(col("#d6dde6")))
        p.setFont(QtGui.QFont("Consolas", 10))
        p.drawText(QtCore.QRectF(0, self.H - 28, self.W, 22), Qt.AlignCenter, info)
        p.end()


class MainWindow(QtWidgets.QMainWindow):

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"GTU Lab Otomasyon | attoDRY2100 + E8364B {'[SİMÜLASYON]' if SIM else ''}")
        self.resize(1600, 950)
        self.setAttribute(Qt.WA_AlwaysShowToolTips)   # ipuçları pencere odakta değilken de çıksın
        self.bus = Bus()
        self.atto = self.vna = None
        self.worker = None
        self.history = []          # (t, sample, vti, magnet)
        self.hk_rows, self.hk_loaded = [], 0.0     # uzun dönem grafik: kayıt defterinden okunan
        self.point_times = []      # bu işteki noktaların zamanı (kalan süre tahmini)
        self.report_half, self.report_at = False, 0.0       # Telegram ara raporu
        self.run_start = None
        self.log_file = None       # deney sırasında <veri>_log.txt
        self.rf_on = None          # son bilinen RF durumu; GUI thread'i VISA'yı periyodik sorgulamaz
        self.manual_job = False
        self.queue = []            # [{"label", "cfg", "status", "path"}]
        self.current = None        # çalışan iş
        self.active_items = []
        self.unsafe = False        # güvenli kapanış doğrulanamadı: kurtarma işareti silinmez
        self.alarms = set()        # aktif alarm metinleri
        self.alarm_muted = False
        self.alarm_cfg = Config()  # alarm limitleri: formdaki son geçerli ayar
        self.hk_last = 0.0         # kriyostat kayıt defterine son yazma
        self.last_step = ("", "")  # Telegram /durum için
        self.defaults = Config()
        self.inputs = {}           # alan -> [widget, ...] (aynı alan birden fazla sekmede olabilir)
        self.marks = {}            # alan -> [help_label, ...] (sarı ad + ↺)
        self.last_path = None      # son ölçüm dosyası (Klasörü aç / Görüntüleyicide aç)
        self.recover_after_connect = False   # önceki oturum çöktüyse: bağlanınca güvenli kapanış
        self.recovering = False
        self.base_title = self.windowTitle()
        self.preview_timer = QtCore.QTimer(self, singleShot=True, interval=200, timeout=self.update_preview)

        self.bus.log.connect(self.append_log)
        self.bus.point.connect(self.on_point)
        self.bus.done.connect(self.on_done)
        self.bus.connected.connect(self.on_connected)
        self.bus.rf.connect(self.on_rf)
        self.bus.item_started.connect(self.on_item_started)
        self.bus.item_done.connect(self.on_item_done)
        self.bus.step.connect(self.on_step)
        self.bus.checks.connect(self.show_checks)
        self.build_ui()                              # önce log paneli olsun, sonra print'ler oraya gitsin
        sys.stdout = Stream(self.bus, sys.__stdout__)
        sys.stderr = Stream(self.bus, sys.stderr)    # traceback'ler de log paneline + _log.txt'ye
        self.settings = QtCore.QSettings(os.path.join(HERE, "pencere.ini"), QtCore.QSettings.IniFormat)
        self.restoreGeometry(self.settings.value("geometry", b""))

        cfg = Config()
        if os.path.exists(LAST_CONFIG):
            try:
                cfg = Config.load(LAST_CONFIG)
            except Exception as error:
                print("last_config.json okunamadı:", error)
        self.set_config(cfg)
        self.load_queue()
        if os.path.isdir(cfg.output_dir):
            self.viewer.start_dir = cfg.output_dir     # Veri sekmesi 'TXT aç' ölçüm klasöründe açılsın
            try:      # 'Klasörü aç' / 'Veri sekmesinde aç' açılışta da çalışsın: klasördeki en yeni ölçüm
                newest = next((e["path"] for e in gecmis.scan(cfg.output_dir) if e["exists"]), None)
            except Exception as error:
                newest = None
                print("Son ölçüm bulunamadı:", error)
            if newest:
                self.set_last_path(newest)

        self.timer = QtCore.QTimer(self, interval=2000, timeout=self.poll)
        self.timer.start()
        self.clock = QtCore.QTimer(self, interval=1000, timeout=self.update_eta)
        self.clock.start()
        abort_key = QtGui.QShortcut(QtGui.QKeySequence("F12"), self)
        abort_key.setContext(Qt.ApplicationShortcut)      # görüntüleyici penceresinden de çalışır
        abort_key.activated.connect(self.abort_key)
        self.update_buttons()
        self.bus.telegram.connect(self.on_telegram)
        self.bus.vna_taken.connect(lambda detail: self.notify_external("VNA", detail))
        self.bus.vna_snapshot.connect(self.on_vna_snapshot)
        self.bus.version.connect(self.on_version)
        self.version_info = ("warn", "", "")
        self.version_show = False          # sonuç gelince ayrıntı penceresi açılsın mı (kullanıcı tıkladıysa)
        self.version_told = False          # 'güncelleme var' bildirimi bu oturumda bir kez
        self.check_version()
        self.version_timer = QtCore.QTimer(self, interval=3 * 3600 * 1000, timeout=self.check_version)
        self.version_timer.start()         # açık kalan program da 3 saatte bir bakar
        self.vna_baseline = None       # boşta izleme: VNA'nın bizim bildiğimiz son hali (None = yeniden al)
        self.vna_last = None           # (son VNA okuması, saat): Ana Sayfa VNA paneli
        self.atto_baseline = None      # boşta izleme: attoDRY hedefleri (setpoint, alan hedefleri)
        self.atto_grace = 0.0          # kendi komutumuzdan sonra bu ana kadar dışarıdan değişiklik aranmaz
        self.notices = {}              # açık 'dışarıdan değişti' bildirimleri (cihaz -> pencere)
        self.bot = notify.Bot(lambda chat, command: self.bus.telegram.emit(chat, command))
        self.bot.start()                                      # komutlar (/durum, /abort, …) arka planda dinlenir
        QtCore.QTimer.singleShot(500, self.check_recovery)    # pencere göründükten sonra sor

    # ------------------------------------------------------------------ UI
    # Yerleşim: üstte sabit başlık (bağlantı, ışıklar, ilerleme, PAUSE, ABORT) + 7 sekme.

    def build_ui(self):
        self.queue_buttons = []    # çalışırken kilitlenen kuyruk düğmeleri (Deney ve Kuyruk sekmelerinde)
        central = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self.build_header())
        self.page_title = QtWidgets.QLabel(objectName="pagetitle")     # sekme çubuğu yok: hangi sayfadayız
        # Geçen / kalan süre: üst şeritte yer kalmıyordu (1536 px'de "Geçen: 1.5 s (" diye kesiliyordu)
        self.eta = QtWidgets.QLabel("", alignment=Qt.AlignRight | Qt.AlignVCenter)
        self.eta.setTextFormat(Qt.PlainText)
        self.eta.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)   # uzunsa kırpılır
        self.eta.setStyleSheet(css("color:#8a96a3; padding:8px 14px; border-bottom:1px solid #323a44;"))
        title_row = QtWidgets.QHBoxLayout()
        title_row.setSpacing(0)
        title_row.addWidget(self.page_title, 1)
        title_row.addWidget(self.eta, 3)
        v.addLayout(title_row)
        self.main_tabs = QtWidgets.QTabWidget(objectName="main")
        self.main_tabs.setDocumentMode(True)
        self.main_tabs.tabBar().hide()          # sayfalar üstteki menülerden seçilir
        v.addWidget(self.main_tabs, 1)
        self.setCentralWidget(central)

        self.page_home = self.build_home()
        self.page_experiment = self.build_experiment()
        self.plots = SweepPlots(live=True)
        self.page_queue = self.build_queue()
        self.page_manual = self.build_manual()
        self.viewer = Viewer(HERE)
        self.viewer.setWindowFlags(Qt.Widget)       # ayrı pencere değil, sekmenin içinde
        self.history_page = HistoryPage(self.view_file, self.history_folder, self.reuse_settings)
        self.page_settings = self.build_settings()
        for page, title in ((self.page_home, "Ana Sayfa"), (self.page_experiment, "Deney"),
                            (self.plots, "Grafikler"), (self.page_queue, "Kuyruk"), (self.page_manual, "Manuel"),
                            (self.viewer, "Veri"), (self.history_page, "Geçmiş"), (self.page_settings, "Ayarlar")):
            self.main_tabs.addTab(page, title)
        # Geçmiş sekmesine her geçişte klasör yeniden taranır (yeni biten ölçümler, başka yerden eklenen notlar)
        self.main_tabs.currentChanged.connect(
            lambda i: self.history_page.load() if self.main_tabs.widget(i) is self.history_page else None)

        self.main_tabs.currentChanged.connect(lambda _: self.update_page_title())
        self.kind.hide()                        # deney türü: Deney menüsünden
        self.kind.currentTextChanged.connect(lambda _: self.update_page_title())
        self.update_page_title()

        bar = self.menuBar()
        bar.setMouseTracking(True)
        bar.hover_menus = HoverMenus(bar)
        bar.installEventFilter(bar.hover_menus)
        bar.addAction(t("Ana Sayfa")).triggered.connect(lambda: self.main_tabs.setCurrentWidget(self.page_home))
        menu = bar.addMenu("Dosya")
        menu.addAction("Ayar yükle…", self.load_config).setShortcut(QtGui.QKeySequence.Open)    # Ctrl+O
        menu.addAction("Ayar kaydet…", self.save_config).setShortcut(QtGui.QKeySequence.Save)   # Ctrl+S
        menu.addSeparator()
        menu.addAction("Çık", self.close)
        menu = bar.addMenu("Deney")
        for kind in sweeps.KINDS:
            menu.addAction(kind, lambda k=kind: self.show_experiment(k))
        menu = bar.addMenu("Pencere")
        for page, title in ((self.plots, "Grafikler"), (self.page_queue, "Kuyruk"),
                            (self.viewer, "Veri"), (self.history_page, "Geçmiş")):
            menu.addAction(title, lambda p=page: self.main_tabs.setCurrentWidget(p))
        menu = bar.addMenu("Cihaz")
        menu.addAction("Bağlan", self.connect_devices)
        menu.addAction("Bağlantıyı kes", self.disconnect_devices)
        menu.addSeparator()
        menu.addAction("Manuel", lambda: self.main_tabs.setCurrentWidget(self.page_manual))
        bar.addAction(t("Ayarlar")).triggered.connect(lambda: self.main_tabs.setCurrentWidget(self.page_settings))

    def show_experiment(self, kind):
        """Deney menüsü: o deneyin ayar sayfası. Deney sürerken tür değişmez (Deney sayfası yine açılır)."""
        if self.kind.isEnabled():
            self.kind.setCurrentText(kind)
        self.main_tabs.setCurrentWidget(self.page_experiment)

    def update_page_title(self):
        page = self.main_tabs.currentWidget()
        title = t(self.main_tabs.tabText(self.main_tabs.currentIndex()))
        if page is self.page_experiment:
            title += f"  ›  {self.kind.currentText()}"
        self.page_title.setText(title)

    def build_header(self):
        """Her sekmede görünen şerit: acil durumda ABORT aranmaz."""
        bar = QtWidgets.QFrame(objectName="header")
        h = QtWidgets.QHBoxLayout(bar)
        h.setContentsMargins(10, 6, 10, 6)
        self.btn_connect = QtWidgets.QPushButton("Bağlan", objectName="start")
        self.btn_disconnect = QtWidgets.QPushButton("Bağlantıyı kes")
        self.btn_connect.setToolTip("<p>attoDRY ve VNA'ya bağlanır. Hiçbir ayar değiştirilmez; "
                                    "VNA'ya sadece kimlik ve RF durumu sorulur. Adresler: Ayarlar → Bağlantı.</p>")
        self.btn_disconnect.setToolTip("<p>Önce RF'yi kapatıp doğrular, sonra bağlantıları kapatır.</p>")
        self.btn_connect.clicked.connect(self.connect_devices)
        self.btn_disconnect.clicked.connect(self.disconnect_devices)
        h.addWidget(self.btn_connect)
        h.addWidget(self.btn_disconnect)
        h.addSpacing(12)
        self.led_atto, self.led_vna, self.led_rf, self.led_run, self.led_alarm = (
            Led("attoDRY"), Led("VNA"), Led("RF"), Led("Deney"), Led("Alarm"))
        for led in (self.led_atto, self.led_vna, self.led_rf, self.led_run, self.led_alarm):
            h.addWidget(led)
        h.addSpacing(12)
        self.job_label = QtWidgets.QLabel("Boşta", objectName="caption")
        self.progress = QtWidgets.QProgressBar()
        self.progress.setFixedWidth(200)
        # uzun yazı pencereyi genişletmesin (küçük ekran): kırpılır. Süre yazısı (self.eta) sayfa adının yanında.
        self.job_label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        h.addWidget(self.job_label, 1)          # boş yer iş yazısına (yoksa genişliği 0 kalıyordu)
        h.addWidget(self.progress)
        mode = QtWidgets.QLabel("SİMÜLASYON" if SIM else "GERÇEK CİHAZ")
        mode.setStyleSheet(f"background:{'#7a5a00' if SIM else '#1f4f7a'}; color:white; font-weight:bold;"
                           " padding:4px 10px; border-radius:4px;")
        h.addWidget(mode)
        self.btn_version = QtWidgets.QPushButton("Sürüm: kontrol ediliyor…")
        self.btn_version.setFlat(True)
        self.btn_version.setToolTip("GitHub'daki en son halle karşılaştırır. Tıkla: ayrıntı + yeniden kontrol.")
        self.btn_version.clicked.connect(lambda: self.check_version(show=True))
        h.addWidget(self.btn_version)
        self.btn_pause = QtWidgets.QPushButton("⏸ PAUSE")
        self.btn_pause.setCheckable(True)
        self.btn_pause.setToolTip("Mevcut nokta bitince bekler; alan/sıcaklık/RF yerinde kalır. Tekrar bas: devam.")
        self.btn_pause.toggled.connect(self.toggle_pause)
        self.btn_abort = QtWidgets.QPushButton("■  ABORT  (F12)", objectName="abort")
        self.btn_abort.setToolTip("<p>Deneyi durdurur: mevcut bekleme biter bitmez güvenli kapanış: mıknatıs 0 Oe, "
                                  "RF OFF. Kuyruk varsa o da durur. O ana kadarki veri dosyada kalır.<br>"
                                  "Kısayol: F12 (onay sormaz).</p>")
        self.btn_abort.clicked.connect(self.abort)
        h.addWidget(self.btn_pause)
        h.addWidget(self.btn_abort)
        return bar

    def set_eta(self, text):
        self.eta.setText(text)
        self.eta.setToolTip(text)       # dar pencerede kırpılırsa fareyle okunur

    def set_job(self, text):
        self.job_label.setText(text)
        self.job_label.setToolTip(text)
        self.steps.set_job(text)

    @staticmethod
    def card(grid, row, col, title, unit):
        """Ana sayfadaki büyük gösterge kartı; değer etiketini döndürür."""
        frame = QtWidgets.QFrame(objectName="card")
        v = QtWidgets.QVBoxLayout(frame)
        v.addWidget(QtWidgets.QLabel(title, objectName="cardtitle"))
        row_ = QtWidgets.QHBoxLayout()
        value = QtWidgets.QLabel("-", objectName="big")
        row_.addWidget(value)
        row_.addWidget(QtWidgets.QLabel(unit, objectName="caption"), 0, Qt.AlignBottom)
        row_.addStretch(1)
        v.addLayout(row_)
        grid.addWidget(frame, row, col)
        return value

    @staticmethod
    def small(grid, row, col, caption, unit):
        grid.addWidget(QtWidgets.QLabel(caption, objectName="caption"), row, col)
        value = QtWidgets.QLabel("-", objectName="small")
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        grid.addWidget(value, row, col + 1)
        grid.addWidget(QtWidgets.QLabel(unit, objectName="caption"), row, col + 2)
        return value

    def build_home(self):
        """Bluefors tarzı pano: şema + büyük göstergeler + şu an ne oluyor + sıcaklık geçmişi. Ayar yok."""
        page = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(page)
        top = QtWidgets.QHBoxLayout()
        self.cryo = Cryostat()
        self.field_view = FieldView()
        top.addWidget(self.cryo, 2)
        top.addWidget(self.field_view, 2)

        right_w = QtWidgets.QWidget()
        right = QtWidgets.QVBoxLayout(right_w)
        right.setContentsMargins(0, 0, 4, 0)
        right.setSpacing(4)                     # 1536x823'te kaydırma çubuğu çıkmadan sığsın
        cards = QtWidgets.QGridLayout()
        self.v_sample = self.card(cards, 0, 0, "SAMPLE SICAKLIĞI", "K")
        self.v_magnet = self.card(cards, 0, 1, "MIKNATIS SICAKLIĞI", "K")
        self.v_bmag = self.card(cards, 1, 0, "|B|", "Oe")
        self.v_rf = self.card(cards, 1, 1, "RF ÇIKIŞI", "")
        right.addLayout(cards)
        details = QtWidgets.QGridLayout()
        self.v_setpoint = self.small(details, 0, 0, "Setpoint", "K")
        self.v_vti = self.small(details, 1, 0, "VTI", "K")
        self.v_heater = self.small(details, 2, 0, "Isıtıcı", "W")
        self.v_bx = self.small(details, 0, 3, "Bx", "Oe")
        self.v_by = self.small(details, 1, 3, "By", "Oe")
        self.v_bz = self.small(details, 2, 3, "Bz", "Oe")
        details.setColumnMinimumWidth(2, 30)
        right.addLayout(details)
        vna_box = QtWidgets.QGroupBox("VNA")
        vb = QtWidgets.QVBoxLayout(vna_box)
        self.vna_state = QtWidgets.QLabel("Bağlı değil")
        self.vna_state.setStyleSheet(css("font-weight:bold; font-size:11pt; color:#8a96a3;"))
        self.vna_info = QtWidgets.QLabel("", objectName="caption", wordWrap=True)
        self.vna_info.setTextFormat(Qt.PlainText)
        vb.addWidget(self.vna_state)
        vb.addWidget(self.vna_info)
        right.addWidget(vna_box)
        self.alarm_text = QtWidgets.QLabel("", wordWrap=True)
        self.alarm_text.setStyleSheet(css("color:#ff3b3b; font-weight:bold; font-size:12pt;"))
        self.btn_mute = QtWidgets.QPushButton("Alarm sesini sustur")
        self.btn_mute.clicked.connect(lambda: setattr(self, "alarm_muted", True))
        self.btn_mute.hide()
        self.v_command = QtWidgets.QLabel("Komut: -", objectName="caption")
        self.v_error = QtWidgets.QLabel("", objectName="caption", wordWrap=True)
        right.addWidget(self.v_command)
        right.addStretch(1)
        # Küçük ekranda sağ sütun kendi içinde kayar; sıcaklık grafiği ve "Şu an" hep görünür kalır.
        right_scroll = QtWidgets.QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right_scroll.setWidget(right_w)
        right_w.ensurePolished()                # stil (büyük yazı tipi) uygulanmış genişlik ölçülsün
        right_scroll.setMinimumWidth(right_w.minimumSizeHint().width() + 16)
        top.addWidget(right_scroll, 3)
        v.addLayout(top, 2)
        for widget in (self.alarm_text, self.btn_mute, self.v_error):   # alarm / quench kaydırmada kaybolmasın
            widget.hide()                       # boşken yer kaplamasın; yazı gelince görünür
            v.addWidget(widget)

        box = QtWidgets.QGroupBox("Şu an")
        b = QtWidgets.QVBoxLayout(box)
        self.steps = StepStrip()
        b.addWidget(self.steps)
        v.addWidget(box)

        self.hist_range = QtWidgets.QComboBox()
        for text, seconds in (("Son 3 saat", HISTORY_S), ("Son 24 saat", 86400), ("Son 7 gün", 7 * 86400)):
            self.hist_range.addItem(t(text), seconds)
        self.hist_range.setToolTip(t("3 saatten uzun aralıklar kriyostat kayıt defterinden (kriyostat_log) okunur, "
                                     "5 dakikada bir yenilenir."))
        self.hist_range.currentIndexChanged.connect(lambda _: self.draw_history(reload=True))
        v.addWidget(self.hist_range, 0, Qt.AlignRight)
        self.p_hist = pg.PlotWidget(axisItems={"bottom": TimeAxis()}, title="Sıcaklık geçmişi")
        self.p_hist.setLabel("left", "T (K)")
        self.p_hist.showGrid(x=True, y=True, alpha=0.2)
        self.p_hist.addLegend(offset=(10, 10))
        self.c_sample = self.p_hist.plot(name="Sample", pen=pg.mkPen(col("#4fe3c1"), width=2), connect="finite")
        self.c_vti = self.p_hist.plot(name="VTI", pen=pg.mkPen(col("#f2c12e"), width=1), connect="finite")
        self.c_magnet = self.p_hist.plot(name="Magnet", pen=pg.mkPen(col("#ff6b6b"), width=1), connect="finite")
        self.p_hist.setMinimumHeight(150)       # 1280x720'de de sığar: üst kısım en az 280 (kriyostat çizimi)
        v.addWidget(self.p_hist, 1)
        self.draw_history()                     # boşken de saat ekseni görünsün
        return page

    def build_experiment(self):
        """Solda: deney türü + numune + o deneyin ayarları + temel VNA. Sağda: başlat / kuyruğa ekle."""
        page = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(page)

        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        self.kind = KindPicker(list(sweeps.KINDS))
        lv.addWidget(self.kind)
        box = QtWidgets.QGroupBox("Numune")
        form = QtWidgets.QFormLayout(box)
        for name in SAMPLE_FIELDS:
            self.add_field(form, name)
        lv.addWidget(box)
        self.kind_box = QtWidgets.QGroupBox()
        self.kind_stack = QtWidgets.QStackedWidget()
        QtWidgets.QVBoxLayout(self.kind_box).addWidget(self.kind_stack)
        self.kind_pages = {}
        for kind in sweeps.KINDS:
            sub = QtWidgets.QWidget()
            form = QtWidgets.QFormLayout(sub)
            form.setContentsMargins(0, 0, 0, 0)
            for name in GROUPS[kind]:
                self.add_field(form, name)
            self.kind_stack.addWidget(sub)
            self.kind_pages[kind] = sub
        lv.addWidget(self.kind_box)
        box = QtWidgets.QGroupBox("VNA (temel; diğerleri: Ayarlar → VNA)")
        form = QtWidgets.QFormLayout(box)
        for name in BASIC_VNA + ["selected_traces"]:
            self.add_field(form, name)
        lv.addWidget(box)
        lv.addStretch(1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(left)
        h.addWidget(scroll, 3)

        right = QtWidgets.QFrame(objectName="card")
        rv = QtWidgets.QVBoxLayout(right)
        rv.addWidget(QtWidgets.QLabel("HAZIR AYAR", objectName="cardtitle"))
        row = QtWidgets.QHBoxLayout()
        self.presets = QtWidgets.QComboBox()
        self.presets.setToolTip("<p>Kaydettiğin hazır ayarlar. Seçince form o ayarlarla dolar "
                                "(deney türü dahil; numune / operatör / not değişmez).</p>")
        self.presets.activated.connect(self.load_preset)
        save_preset = QtWidgets.QPushButton("Kaydet…")
        save_preset.setToolTip("<p>Deney türünü ve bütün ayarları isim vererek saklar (hazir_ayarlar klasörü).</p>")
        save_preset.clicked.connect(self.save_preset)
        delete_preset = QtWidgets.QPushButton("Sil")
        delete_preset.setToolTip("Seçili hazır ayarı siler.")
        delete_preset.clicked.connect(self.delete_preset)
        row.addWidget(self.presets, 1)
        row.addWidget(save_preset)
        row.addWidget(delete_preset)
        rv.addLayout(row)
        self.refresh_presets()

        rv.addSpacing(10)
        rv.addWidget(QtWidgets.QLabel("ÖN İZLEME", objectName="cardtitle"))
        self.preview = QtWidgets.QLabel("", objectName="caption", wordWrap=True)
        self.preview.setToolTip("<p>Formdaki ayarlarla: nokta sayısı, EN AZ süre (alan rampası ve sıcaklığın "
                                "oturması dahil değil), dosya boyutu ve dosya adı. Kırmızı ⚠: başlamayı engelleyen hata.</p>")
        rv.addWidget(self.preview)

        rv.addSpacing(10)
        row = QtWidgets.QHBoxLayout()
        self.arm = QtWidgets.QCheckBox("ARM")
        self.arm.setToolTip("<p>Emniyet: START ancak ARM işaretliyken açılır. Her başlatmadan sonra kendiliğinden kalkar.</p>")
        self.arm.toggled.connect(self.update_buttons)
        self.btn_start = QtWidgets.QPushButton("▶  START", objectName="start")
        self.btn_start.setMinimumHeight(44)
        self.btn_start.setToolTip("<p>Bu deneyi hemen başlatır (kuyruğa eklemeden). Önce özet gösterilip onay sorulur.</p>")
        self.btn_start.clicked.connect(self.start)
        row.addWidget(self.arm)
        row.addWidget(self.btn_start, 1)
        rv.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        for text, slot, help_text in (
                ("+ Kuyruğa ekle", self.queue_add, "Bu deneyi ve şu anki bütün ayarları kuyruğun sonuna ekler."),
                ("Seri üret…", self.queue_generate,
                 "Bu deneyden 1–3 ayarı değiştirerek çok sayıda iş üretir (iç içe tarama). "
                 "Ör. Hedef sıcaklık = 1.65, 3, 5 → üç ayrı deney. Sonuçları 'Seri özeti' tek grafikte gösterir.")):
            button = QtWidgets.QPushButton(text)
            button.setToolTip(f"<p>{help_text}</p>")
            button.clicked.connect(slot)
            row.addWidget(button)
            self.queue_buttons.append(button)
        rv.addLayout(row)
        plan_btn = QtWidgets.QPushButton("📈 Dizini görüntüle")
        plan_btn.setToolTip("<p>Formdaki tarama parçalarıyla ölçülecek noktaları grafikte gösterir: "
                            "x = nokta numarası, y = alan (Oe) / açı / güç / sıcaklık. Hiçbir cihaza dokunmaz.</p>")
        plan_btn.clicked.connect(self.show_plan)
        rv.addWidget(plan_btn)

        rv.addSpacing(10)
        rv.addWidget(QtWidgets.QLabel("SON ÖLÇÜM", objectName="cardtitle"))
        row = QtWidgets.QHBoxLayout()
        self.btn_open_dir = QtWidgets.QPushButton("📂 Klasörü aç")
        self.btn_open_last = QtWidgets.QPushButton("📈 Veri sekmesinde aç")
        self.btn_open_dir.setToolTip("Son ölçüm dosyasının klasörünü açar.")
        self.btn_open_last.setToolTip("Son ölçüm dosyasını Veri sekmesinde açar.")
        self.btn_open_dir.clicked.connect(self.open_last_folder)
        self.btn_open_last.clicked.connect(self.open_last_in_viewer)
        self.btn_open_dir.setEnabled(False)
        self.btn_open_last.setEnabled(False)
        row.addWidget(self.btn_open_dir)
        row.addWidget(self.btn_open_last)
        rv.addLayout(row)
        series_btn = QtWidgets.QPushButton("📊 Seri özeti…")
        series_btn.setToolTip("<p>'Seri üret' ile ölçülmüş işlerin rezonans frekansı / FWHM / Q eğrilerini "
                              "tek grafikte üst üste gösterir; CSV olarak kaydedilebilir.</p>")
        series_btn.clicked.connect(self.open_series_summary)
        rv.addWidget(series_btn)

        rv.addSpacing(10)
        rv.addWidget(QtWidgets.QLabel("KOORDİNATLAR", objectName="cardtitle"))
        sphere = SphereDiagram()
        sphere.setToolTip("<p>Theta-Phi ve Vector |B| deneylerinde: r = |B|, θ z ekseninden, "
                          "φ x ekseninden (xy düzleminde) ölçülür.</p>")
        rv.addWidget(sphere, 1)
        right.setMinimumWidth(340)
        h.addWidget(right, 2)

        self.kind.currentTextChanged.connect(self.show_kind_tab)
        self.kind.currentTextChanged.connect(lambda _: self.preview_timer.start())
        self.show_kind_tab(self.kind.currentText())
        return page

    def add_field(self, form, name):
        """Bir ayar satırı: ad + ? + ↺ ve uygun giriş kutusu. Değişince: kopyalar eşitlenir, kontrol, ön izleme."""
        mark = help_label(name)
        mark.reset.clicked.connect(lambda: self.reset_field(name))
        if name in ("field_segments_oe", "selected_traces"):
            widget = SegmentTable() if name == "field_segments_oe" else TraceGrid()
            widget.changed.connect(lambda n=name: self.field_changed(n))
            form.addRow(mark)
            form.addRow(widget)
        else:
            default = getattr(self.defaults, name)
            if isinstance(default, bool):
                widget = QtWidgets.QCheckBox()
                signal = widget.toggled
            elif name in CHOICES:
                widget = QtWidgets.QComboBox()
                widget.addItems(CHOICES[name])
                signal = widget.currentTextChanged
            elif name in UNITS:
                widget = number_box(name, default)
                signal = widget.valueChanged
            else:
                widget = QtWidgets.QLineEdit()
                signal = widget.textChanged
            signal.connect(lambda _, n=name, src=widget: self.on_edit(n, src))
            widget.setToolTip(tip(name))
            form.addRow(mark, widget)
        self.inputs.setdefault(name, []).append(widget)
        self.marks.setdefault(name, []).append(mark)

    def on_edit(self, name, source):
        self.sync(name, source)
        self.field_changed(name)

    def field_changed(self, name):
        """Hatalı giriş kırmızı çerçeve; varsayılandan farklıysa ad sarı + ↺; ön izleme yenilenir."""
        try:
            error, value = None, self.read_field(name)
        except ValueError as e:
            error, value = str(e), None
        changed = error is None and norm(value) != norm(getattr(self.defaults, name))
        for widget in self.inputs[name]:
            target = widget.table if isinstance(widget, SegmentTable) else widget
            if isinstance(target, (QtWidgets.QLineEdit, QtWidgets.QTableWidget)):
                target.setStyleSheet(f"{type(target).__name__} {{ border: 1px solid #ff3b3b; }}" if error else "")
                target.setToolTip(tip(name) + (css(f"<p style='color:#ff6b6b'>{error}</p>") if error else ""))
        for mark in self.marks.get(name, []):
            mark.name_label.setStyleSheet(css("color:#f2c12e;") if changed else "")
            mark.reset.setVisible(changed)
        self.preview_timer.start()

    def reset_field(self, name):
        self.set_field(name, getattr(self.defaults, name), self.defaults.axis_order)

    def update_preview(self):
        try:
            cfg = self.get_config()
            kind = sweeps.KINDS[self.kind.currentText()]
            n = sweeps.preflight(cfg, kind)        # sınır / güç / nokta hataları burada görünür
            sample = sweeps.safe_name(cfg.sample_name)
            name = (os.path.basename(cfg.data_file) if cfg.data_file.strip()
                    else f"{sample + '_' if sample else ''}{kind}_(tarih_saat).txt")
            parts = sweeps.split_jobs(cfg, kind)
            if len(parts) > 1:
                name = f"{len(parts)} ayrı dosya ({', '.join(sweeps.job_tag(p, kind) for p in parts)})"
            adaptive = " (+ adaptive ince noktalar)" if kind == "field" and cfg.adaptive_fine_step_oe > 0 else ""
            # html.escape: "<1 dk" etiket sanılıp satırın gerisini (boyut, dosya adı) yutuyordu
            least = html.escape(sweeps.format_duration(sweeps.estimate_s(cfg, kind)))
            self.preview.setText(f"<b>{n} nokta</b>{adaptive} · en az ≈ {least}"
                                 f" · ~{sweeps.estimate_bytes(cfg, kind) / 1e6:.0f} MB · {html.escape(name)}")
        except Exception as error:
            self.preview.setText(css(f"<span style='color:#ff6b6b'>⚠ {html.escape(str(error))}</span>"))

    def show_kind_tab(self, kind):
        """Deney sekmesinde sadece seçili deneyin ayarları görünür."""
        for name, page in self.kind_pages.items():     # kutu seçili deneyin boyunda olsun
            policy = QtWidgets.QSizePolicy.Preferred if name == kind else QtWidgets.QSizePolicy.Ignored
            page.setSizePolicy(policy, policy)
        self.kind_stack.setCurrentWidget(self.kind_pages[kind])
        self.kind_stack.adjustSize()
        self.kind_box.setTitle(f"{kind} ayarları")

    def build_settings(self):
        """Seyrek değişenler: VNA ayrıntıları, sıcaklık/mıknatıs bekleme ve sınırları, alarmlar, bağlantı, bildirim, log."""
        tabs = QtWidgets.QTabWidget()
        for group, names in GROUPS.items():
            if group in sweeps.KINDS:
                continue
            page = QtWidgets.QWidget()
            page.setMaximumWidth(800)           # kutular ekran boyu uzamasın: değer, birim ve oklar yan yana
            form = QtWidgets.QFormLayout(page)
            for name in names:
                self.add_field(form, name)
            scroll = QtWidgets.QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            tabs.addTab(scroll, group)
        self.log = QtWidgets.QPlainTextEdit(readOnly=True)
        self.log.setMaximumBlockCount(20000)
        page = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(page)
        ini = QtCore.QSettings(os.path.join(HERE, "pencere.ini"), QtCore.QSettings.IniFormat)   # self.settings henüz yok
        theme = QtWidgets.QComboBox()
        for name in tema.NAMES:
            theme.addItem(t(name), name)          # ekranda çevrilmiş, pencere.ini'de Türkçe ad
        theme.setCurrentIndex(max(0, theme.findData(ini.value("tema", "Sistem"))))
        theme.currentIndexChanged.connect(lambda i: (ini.setValue("tema", theme.itemData(i)),
                                                     print(f"Tema: {theme.itemText(i)} (programı yeniden açınca uygulanır)")))
        form.addRow("Tema", theme)
        language = QtWidgets.QComboBox()
        language.addItems(list(ceviri.NAMES))
        language.setCurrentText(ini.value("dil", "English"))
        language.currentTextChanged.connect(lambda name: (ini.setValue("dil", name),
                                                          print(f"Dil / Language: {name} (programı yeniden açınca uygulanır)")))
        form.addRow("Dil / Language", language)
        form.addRow(QtWidgets.QLabel("Programı kapatıp açınca uygulanır. Sistem: Windows'un koyu/açık ayarına uyar. "
                                     "OLED: tam siyah zemin.", objectName="caption", wordWrap=True))
        tabs.addTab(page, "Görünüm")
        tabs.addTab(self.log, "Log")
        return tabs

    def build_manual(self):
        """Deney yokken elle kontrol. Mıknatıs limitleri Ayarlar → Mıknatıs'tan gelir."""
        page = QtWidgets.QWidget()
        outer = QtWidgets.QHBoxLayout(page)
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        test_box = QtWidgets.QGroupBox("Cihaz testi")         # sağ sütun; kontroller solda

        box = test_box
        b = QtWidgets.QVBoxLayout(box)
        btn_check = QtWidgets.QPushButton("Cihaz testini çalıştır")
        btn_check.setToolTip("<p>Hiçbir ayarı değiştirmeden kontrol eder: attoDRY durumu, hata kodu, quench, "
                             "sıcaklıklar, alan okuması, eksen sınırları; VNA kimliği, hata kuyruğu, RF, güç; "
                             "kayıt klasörüne yazılabiliyor mu. (Tek yan etki: VNA hata kuyruğu okunurken boşalır.)</p>")
        btn_check.clicked.connect(self.device_check)
        self.check_summary = QtWidgets.QLabel("Bağlandıktan sonra çalıştır.", objectName="caption", wordWrap=True)
        self.check_list = QtWidgets.QListWidget()
        self.check_list.setMinimumHeight(240)
        b.addWidget(btn_check)
        b.addWidget(self.check_summary)
        b.addWidget(self.check_list, 1)

        now = lambda: QtWidgets.QLabel("-", objectName="small")     # poll() doldurur: yazarken gerçek değer görünsün
        box = QtWidgets.QGroupBox("Sample sıcaklığı")
        g = QtWidgets.QGridLayout(box)
        self.m_temp = QtWidgets.QLineEdit("1.65")
        btn_temp = QtWidgets.QPushButton("Setpoint yaz + kontrolü başlat")
        btn_temp.setToolTip("<p>Sample setpoint'ini yazar, doğrular ve ısıtıcı kontrolünü başlatır. "
                            "Stabil olmasını BEKLEMEZ; Ana Sayfa'dan izle.</p>")
        btn_temp.clicked.connect(self.manual_temperature)
        self.m_now_temp, self.m_now_setpoint = now(), now()
        g.addWidget(QtWidgets.QLabel("Şu an", objectName="caption"), 0, 2)
        g.addWidget(QtWidgets.QLabel("Hedef (K)"), 1, 0)
        g.addWidget(self.m_temp, 1, 1)
        g.addWidget(self.m_now_temp, 1, 2)
        g.addWidget(QtWidgets.QLabel("Setpoint", objectName="caption"), 2, 0)
        g.addWidget(self.m_now_setpoint, 2, 2)
        g.addWidget(btn_temp, 3, 0, 1, 3)
        v.addWidget(box)

        box = QtWidgets.QGroupBox("Vektör mıknatıs")
        g = QtWidgets.QGridLayout(box)
        g.addWidget(QtWidgets.QLabel("Şu an", objectName="caption"), 0, 2)
        self.m_field, self.m_now_field = {}, {}
        for row, axis in enumerate("XYZ", start=1):
            self.m_field[axis] = QtWidgets.QLineEdit("0")
            self.m_now_field[axis] = now()
            g.addWidget(QtWidgets.QLabel(f"B{axis.lower()} (Oe)"), row, 0)
            g.addWidget(self.m_field[axis], row, 1)
            g.addWidget(self.m_now_field[axis], row, 2)
        btn_field = QtWidgets.QPushButton("Alanı uygula")
        btn_zero = QtWidgets.QPushButton("Bütün eksenleri sıfırla")
        btn_field.setToolTip("<p>Üç eksene hedefi gönderir (önce onay sorar). Önce hepsi Ayarlar → Mıknatıs'taki "
                             "eksen ve |B| sınırlarına göre kontrol edilir; biri aşarsa hiçbir eksene komut gitmez. "
                             "Oturmasını beklemez.</p>")
        btn_zero.setToolTip("<p>X, Y, Z'yi 0 Oe'ye indirir ve oturana kadar bekler (deney sonundaki güvenli "
                            "sıfırlamanın aynısı). Oturmayan eksen olursa log'a WARNING yazılır.</p>")
        btn_field.clicked.connect(self.manual_field)
        btn_zero.clicked.connect(self.manual_zero)
        g.addWidget(btn_field, 4, 0, 1, 3)
        g.addWidget(btn_zero, 5, 0, 1, 3)
        v.addWidget(box)

        box = QtWidgets.QGroupBox("VNA RF çıkışı")
        hb = QtWidgets.QHBoxLayout(box)
        hb.addWidget(QtWidgets.QLabel("Şu an", objectName="caption"))
        self.m_now_rf = now()
        hb.addWidget(self.m_now_rf)
        hb.addSpacing(12)
        btn_rf_on, btn_rf_off = QtWidgets.QPushButton("RF ON"), QtWidgets.QPushButton("RF OFF")
        btn_rf_on.setToolTip("<p>VNA RF çıkışını açar ve geri okuyarak doğrular.</p>")
        btn_rf_off.setToolTip("<p>VNA RF çıkışını kapatır ve geri okuyarak doğrular.</p>")
        btn_rf_on.clicked.connect(lambda: self.manual_rf(True))
        btn_rf_off.clicked.connect(lambda: self.manual_rf(False))
        hb.addWidget(btn_rf_on)
        hb.addWidget(btn_rf_off)
        v.addWidget(box)
        v.addStretch(1)
        self.manual_buttons = [btn_check, btn_temp, btn_field, btn_zero, btn_rf_on, btn_rf_off]
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(w)
        scroll.setMaximumWidth(600)
        outer.addWidget(scroll, 1)
        outer.addWidget(test_box, 1)
        return page

    def build_queue(self):
        """Deney kuyruğu: Deney sekmesinde '+ Kuyruğa ekle' ile dolar, sırayla koşturulur."""
        page = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(page)
        left = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(left)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(QtWidgets.QLabel("KUYRUK", objectName="cardtitle"))
        v.addWidget(QtWidgets.QLabel(
            "Deney sekmesinde ayarla → '+ Kuyruğa ekle'. Bir iş hata verir ya da ABORT edilirse kuyruk durur. "
            "Çift tık: işin ayarlarını Deney sekmesine getirir.", objectName="caption", wordWrap=True))
        self.queue_list = QtWidgets.QListWidget()
        self.queue_list.setWordWrap(True)
        self.queue_list.itemDoubleClicked.connect(lambda _: self.queue_to_form())
        v.addWidget(self.queue_list, 1)
        self.queue_info = QtWidgets.QLabel("", objectName="caption")
        self.queue_info.setToolTip("<p>EN AZ süre: alan rampası ve sıcaklığın oturması dahil değil.</p>")
        v.addWidget(self.queue_info)

        # Sağda: deney olmayan yardımcı adımlar
        right = QtWidgets.QFrame(objectName="card")
        rv = QtWidgets.QVBoxLayout(right)
        rv.addWidget(QtWidgets.QLabel("ADIM EKLE", objectName="cardtitle"))
        rv.addWidget(QtWidgets.QLabel("Seçili işin arkasına (seçim yoksa sona) eklenir. Ör. gece kuyruğu: "
                                      "Field → 10 K'ye git → Power → 1.65 K'ye git.", objectName="caption",
                                      wordWrap=True))
        for icon, label, help_text in (
                ("⏱", "Bekle", "Belirtilen dakika kadar bekler (ABORT/PAUSE çalışır)."),
                ("🌡", "Sıcaklığa git", "Sample setpoint'ini yazar ve sıcaklık oturana kadar bekler "
                                       "(tolerans ve süreler: Ayarlar → Sıcaklık)."),
                ("🧲", "Alanı sıfırla", "Bütün eksenleri 0 Oe'ye indirir ve oturduğunu doğrular."),
                ("📡", "RF kapat", "VNA RF çıkışını kapatır ve doğrular.")):
            rv.addSpacing(6)
            button = QtWidgets.QPushButton(f"{icon}  {t(label)}" + ("…" if sweeps.QUEUE_STEPS[label] else ""))
            button.setMinimumHeight(36)
            button.clicked.connect(lambda _=False, l=label: self.queue_add_step(l))
            rv.addWidget(button)
            rv.addWidget(QtWidgets.QLabel(help_text, objectName="caption", wordWrap=True))
            self.queue_buttons.append(button)
        rv.addStretch(1)

        row = QtWidgets.QHBoxLayout()
        for text, slot, help_text in (
                ("▲", lambda: self.queue_move(-1), "Seçili işi bir öne alır."),
                ("▼", lambda: self.queue_move(1), "Seçili işi bir arkaya alır."),
                ("Sil", self.queue_remove, "Seçili işi kuyruktan çıkarır."),
                ("Bitenleri temizle", self.queue_clear_done, "✅ bitmiş işleri listeden kaldırır.")):
            button = QtWidgets.QPushButton(text)
            button.setToolTip(f"<p>{help_text}</p>")
            button.clicked.connect(slot)
            row.addWidget(button)
            self.queue_buttons.append(button)
        more = QtWidgets.QToolButton(text="Diğer ▾", popupMode=QtWidgets.QToolButton.InstantPopup)
        menu = QtWidgets.QMenu(more, toolTipsVisible=True)
        for text, slot, help_text in [
            ("Seçiliyi Deney sekmesine getir  (çift tık)", self.queue_to_form,
             "Seçili işin ayarlarını Deney sekmesine geri getirir (bakmak ya da kopyalamak için)."),
            ("Seçiliyi formla güncelle", self.queue_update,
             "Bekleyen seçili işin ayarlarını Deney sekmesindekilerle değiştirir."),
            ("Kaldığı yerden devam", self.queue_resume,
             "Seçili ❌ / ■ ölçümün kalan noktaları için bir iş ekler: aynı ayarlar, aynı veri dosyasının sonuna "
             "yazar. Dosyada kaç nokta olduğuna bakar, sonrakinden başlar (önceki noktalara cihaz komutu gitmez)."),
            ("Hatalıları tekrar beklemeye al", self.queue_reset_failed,
             "❌ hata / ■ abort olmuş işleri tekrar ⏳ bekliyor yapar (yeni dosya adıyla tekrar çalışırlar)."),
            ("Kuyruğu plan olarak kaydet…", self.plan_save,
             "Kuyruktaki bütün işleri ve adımları (durumları hariç) bir plan dosyasına yazar. "
             "Aynı ölçüm dizisini sonra tekrar kurmak ya da arkadaşınla paylaşmak için."),
            ("Plan yükle (sona ekle)…", self.plan_load,
             "Kaydedilmiş bir planın işlerini kuyruğun sonuna ⏳ bekliyor olarak ekler. "
             "Her iş eklenmeden önce kontrol edilir; biri hatalıysa hiçbiri eklenmez."),
        ]:
            menu.addAction(text, slot).setToolTip(help_text)
        more.setMenu(menu)
        row.addWidget(more)
        self.queue_buttons.append(more)
        row.addStretch(1)
        self.queue_arm = QtWidgets.QCheckBox("ARM")
        self.queue_arm.setToolTip("<p>Emniyet: kuyruk ancak ARM işaretliyken başlatılabilir.</p>")
        self.queue_arm.toggled.connect(self.update_buttons)
        self.btn_queue_start = QtWidgets.QPushButton("▶  KUYRUĞU BAŞLAT", objectName="start")
        self.btn_queue_start.setMinimumHeight(40)
        self.btn_queue_start.setToolTip("<p>⏳ bekleyen işleri yukarıdan aşağı sırayla çalıştırır. "
                                        "Bir iş hata verir ya da ABORT edilirse kuyruk orada durur.</p>")
        self.btn_queue_start.clicked.connect(self.queue_start)
        row.addWidget(self.queue_arm)
        row.addWidget(self.btn_queue_start)
        v.addLayout(row)
        h.addWidget(left, 3)
        h.addWidget(right, 2)
        return page

    # ------------------------------------------------------------------ config <-> form

    def sync(self, name, source):
        for widget in self.inputs[name]:
            if widget is source:
                continue
            widget.blockSignals(True)
            if isinstance(widget, QtWidgets.QCheckBox):
                widget.setChecked(source.isChecked())
            elif isinstance(widget, QtWidgets.QComboBox):
                widget.setCurrentText(source.currentText())
            elif isinstance(widget, QtWidgets.QAbstractSpinBox):
                widget.setValue(source.value())
            else:
                widget.setText(source.text())
            widget.blockSignals(False)

    def set_field(self, name, value, axis_order=None):
        for widget in self.inputs[name]:
            if isinstance(widget, SegmentTable):
                widget.set_value(value, axis_order)
            elif isinstance(widget, TraceGrid):
                widget.set_value(value)
            elif isinstance(widget, QtWidgets.QCheckBox):
                widget.setChecked(bool(value))
            elif isinstance(widget, QtWidgets.QComboBox):
                if widget.findText(str(value)) < 0:
                    print(f"UYARI: {name}={value!r} geçersiz, {widget.currentText()} bırakıldı.")
                widget.setCurrentText(str(value))
            elif isinstance(widget, QtWidgets.QAbstractSpinBox):
                widget.blockSignals(True)
                try:
                    widget.setValue(int(value) if isinstance(widget, QtWidgets.QSpinBox) else float(value))
                except (TypeError, ValueError):
                    print(f"UYARI: {name}={value!r} sayı değil, varsayılan bırakıldı.")
                widget.blockSignals(False)
                if isinstance(value, (int, float)) and abs(widget.value() - value) > 1e-9:
                    print(f"UYARI: {name}={value} izin verilen aralık/hassasiyet dışında, {widget.value()} yapıldı.")
            else:
                widget.blockSignals(True)
                widget.setText(sweeps.format_segments(value) if name == "b_segments_oe" else
                               value if isinstance(value, str) else
                               str(value) if isinstance(value, (int, float)) else repr(value))
                widget.blockSignals(False)
        self.field_changed(name)

    def set_config(self, cfg):
        for name in self.inputs:
            self.set_field(name, getattr(cfg, name), cfg.axis_order)
        if cfg.temperature_points_k:
            print("UYARI: bu ayarda eski, eşit aralıklı olmayan bir sıcaklık listesi var "
                  f"({sweeps.format_values(cfg.temperature_points_k)}). Form sadece başlangıç/bitiş/adım "
                  "gösterebilir; buradan başlatırsan formdaki aralık kullanılır.")

    def read_field(self, name):
        """Formdaki değer (ilk kopya); hatalıysa ValueError."""
        widget = self.inputs[name][0]
        default = getattr(self.defaults, name)
        shown = widget.text() if isinstance(widget, QtWidgets.QLineEdit) else ""
        try:
            if isinstance(widget, (SegmentTable, TraceGrid)):
                return widget.value()
            if isinstance(widget, QtWidgets.QCheckBox):
                return widget.isChecked()
            if isinstance(widget, QtWidgets.QComboBox):
                return widget.currentText()
            if isinstance(widget, QtWidgets.QAbstractSpinBox):
                return type(default)(widget.value())
            text = shown.strip()
            if name == "b_segments_oe":
                return sweeps.parse_segments(text)
            if isinstance(default, str):
                return text
            if isinstance(default, int):
                return int(text)
            if isinstance(default, float):
                return float(text)
            value = ast.literal_eval(text or "None")
            number = lambda v: v is None or (isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0)
            if name in OPTIONAL_NUMBERS and not number(value):
                raise ValueError("0 ya da pozitif bir sayı olmalı, ya da None (kullanıcı sınırı yok)")
            if name == "axis_hard_limit_oe":
                value = {} if value is None else value
                if not isinstance(value, dict) or set(value) - set("XYZ") or not all(map(number, value.values())):
                    raise ValueError("{'X': 500, 'Y': 500, 'Z': 1000} biçiminde olmalı (None = donanım sınırı)")
                value = {a: value.get(a) for a in "XYZ"}
            return value
        except Exception as error:
            raise ValueError(f"'{nice(name)}' ({name}) geçersiz{': ' + repr(shown) if shown else ''} ({error})")

    def get_config(self):
        cfg = Config()
        for name in self.inputs:
            setattr(cfg, name, self.read_field(name))
        if "field_segments_oe" in self.inputs:      # eksen sırası = tablodaki sıra
            cfg.axis_order = self.inputs["field_segments_oe"][0].axes()
        return cfg

    def load_config(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Ayar yükle", HERE, "JSON (*.json)")
        if not path:
            return
        try:
            cfg = Config.load(path)
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Ayar yükle", f"Okunamadı:\n{path}\n{error}")
            return
        if cfg.data_file.strip() and os.path.exists(sweeps.data_path(cfg, "x")):
            print(f">>> '{cfg.data_file}' zaten var (eski ölçümün dosyası); Dosya adı boşaltıldı → otomatik ad.")
            cfg.data_file = ""
        self.set_config(cfg)

    def save_config(self):
        try:
            cfg = self.get_config()
        except ValueError as error:
            QtWidgets.QMessageBox.warning(self, "Ayar hatası", str(error))
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Ayar kaydet", HERE, "JSON (*.json)")
        if path:
            try:
                cfg.save(path)
            except OSError as error:
                QtWidgets.QMessageBox.warning(self, "Ayar kaydet", f"Yazılamadı:\n{error}")

    # ------------------------------------------------------------------ cihazlar

    @property
    def running(self):
        return self.worker is not None and self.worker.is_alive()

    def update_buttons(self):
        connected = self.atto is not None and self.vna is not None
        self.btn_connect.setEnabled(not connected and not self.running)
        self.btn_disconnect.setEnabled(connected and not self.running)
        self.btn_start.setEnabled(connected and not self.running and self.arm.isChecked())
        self.btn_abort.setEnabled(self.running)
        self.btn_pause.setEnabled(self.running and not self.manual_job)
        self.kind.setEnabled(not self.running)
        for button in self.manual_buttons:
            button.setEnabled(connected and not self.running)
        for button in self.queue_buttons:          # çalışırken kuyruk düzenlenmez
            button.setEnabled(not self.running)
        pending = any(i["status"] == "bekliyor" for i in self.queue)
        self.btn_queue_start.setEnabled(connected and not self.running and pending and self.queue_arm.isChecked())
        self.led_run.set("warn" if self.running and not self.manual_job else "off")

    def connect_devices(self):
        try:
            cfg = self.get_config()
        except ValueError as error:
            QtWidgets.QMessageBox.warning(self, "Ayar hatası", str(error))
            return
        self.btn_connect.setEnabled(False)

        def job():
            atto = vna = None
            try:
                if SIM:
                    from lab.sim import FakeAtto, FakeVisa
                    atto = FakeAtto().connect()
                    vna = Vna("SIM", resource=FakeVisa(atto))
                else:
                    from lab.attodry import AttoDRY
                    atto = AttoDRY(cfg.atto_url, cfg.atto_iface).connect()
                    vna = Vna(cfg.vna_address, cfg.vna_timeout_ms)
                print("VNA:", vna.query("*IDN?").strip())
                self.bus.rf.emit(vna.rf_state())
                self.bus.connected.emit(atto, vna, "")
            except Exception as error:
                traceback.print_exc()
                self.bus.connected.emit(atto, vna, str(error))

        threading.Thread(target=job, daemon=True).start()

    def on_connected(self, atto, vna, error):
        if error:
            QtWidgets.QMessageBox.critical(self, "Bağlantı hatası", error)
            if atto is not None:
                atto.close()
            atto = vna = None
        self.atto, self.vna = atto, vna
        self.update_buttons()
        self.poll()
        self.vna_last = None
        self.atto_baseline, self.atto_grace = None, time.monotonic() + 10
        if vna is not None:
            self.vna_baseline = None
            threading.Thread(target=self.watch_vna, args=(vna,), daemon=True).start()
            note = vna.read_note()
            if busy_reasons({"note": note}, self.vna_owner()):
                print(f"ℹ VNA ekranında not var: \"{note}\", başkası kullanıyor olabilir.")
        if self.recover_after_connect:
            self.recover_after_connect = False
            if not error:
                self.recover()

    def disconnect_devices(self):
        """RF OFF doğrulanıp bağlantılar kapanırsa True. VNA'ya ulaşılamıyorsa kullanıcıya sorar."""
        if self.vna is not None:
            timeout = self.vna.res.timeout
            self.vna.res.timeout = 5000        # ağ koptuysa GUI dakikalarca donmasın
            try:
                self.vna.set_rf(False)
                if busy_reasons({"note": self.vna.read_note()}, self.vna_owner()) == []:
                    self.vna.write_note("")            # bizim notumuzsa kaldır
                self.vna.go_to_local()                 # ön panel düğmeleri tekrar kullanılabilsin
                self.vna.close()
            except Exception as error:
                self.vna.res.timeout = timeout
                answer = QtWidgets.QMessageBox.question(
                    self, "VNA", f"RF OFF doğrulanamadı:\n{error}\n\nVNA'ya ulaşılamıyor olabilir (kablo, ağ, cihaz "
                    "kapalı). VNA ön panelinden RF'nin KAPALI olduğunu kendin kontrol et.\n\n"
                    "Bağlantı yine de bırakılsın mı?",
                    QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
                if answer != QtWidgets.QMessageBox.Yes:
                    return False
                print("!!! VNA bağlantısı RF OFF doğrulanmadan bırakıldı.")
                try:
                    self.vna.res.close()
                except Exception:
                    pass
        if self.atto is not None:
            self.atto.close()
        self.atto = self.vna = None
        self.rf_on = None
        self.update_buttons()
        self.poll()
        return True

    # ------------------------------------------------------------------ VNA paylaşımı (LabVIEW vb.)

    def vna_owner(self):
        """VNA ekran notundaki kullanıcı: Operatör (yoksa Windows kullanıcısı) @ bilgisayar adı."""
        try:
            name = self.read_field("operator").strip()
        except Exception:
            name = ""
        name = name or os.environ.get("USERNAME", "kullanici")
        return f"{name}@{os.environ.get('COMPUTERNAME', 'PC')}".replace(" ", "_")

    def vna_free_for(self, action):
        """VNA'yı değiştirecek bir işten önce: başkası kullanıyor gibi görünüyorsa sor. True = devam."""
        if self.vna is None:
            return True
        try:
            reasons = busy_reasons(self.vna.snapshot(), self.vna_owner())
        except Exception as error:
            return QtWidgets.QMessageBox.question(
                self, action, f"VNA'nın durumu okunamadı:\n{error}\n\nYine de devam edilsin mi?",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No) == QtWidgets.QMessageBox.Yes
        if not reasons:
            return True
        print("VNA kullanımda görünüyor: " + "; ".join(reasons))
        return QtWidgets.QMessageBox.warning(
            self, "VNA kullanımda olabilir",
            "VNA şu an başka biri tarafından kullanılıyor gibi görünüyor:\n\n• " + "\n• ".join(reasons) +
            "\n\nDevam edersen onun trace'leri silinir ve ayarları değişir; LabVIEW'den biri ölçüm alıyorsa "
            "işi bozulur. Önce sor!\n\nYine de devam edilsin mi?",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No) == QtWidgets.QMessageBox.Yes

    def trace_delete_warning(self, items):
        """Trace seçilmiş bir iş varsa VNA'daki mevcut trace'ler silinecek: onay penceresine ne silineceği yazılır."""
        wanted = next((i["cfg"].selected_traces for i in items
                       if i["label"] in sweeps.KINDS and i["cfg"].selected_traces), None)
        if not wanted:
            return ""
        try:
            existing = sorted(self.vna.catalog()) if self.vna is not None else None
        except Exception as error:
            print("VNA trace listesi okunamadı:", error)
            existing = None
        if existing is None:
            return ("\n\n⚠ Deney başında VNA'daki BÜTÜN trace'ler silinip seçilenler kurulacak "
                    "(VNA'da şu an ne olduğu okunamadı).")
        if not existing or existing == sorted(wanted):
            return ""
        return (f"\n\n⚠ VNA'daki şu trace'ler SİLİNECEK: {', '.join(existing)}\n"
                "(LabVIEW / ön panelde biri kullanıyorsa önce ona sor.)")

    def watch_vna(self, vna):
        """Bağlıyken ve deney yokken 20 s'de bir VNA'yı (ayar değiştirmeden) okur; bizim bildiğimiz halden
        farklıysa başka biri (LabVIEW, ön panel, notebook) kullanmaya başlamıştır -> bildirim."""
        failed, first = False, True
        while self.vna is vna:
            if not first:
                time.sleep(15)
            first = False
            if self.vna is not vna or self.running:
                continue
            try:
                snap = vna.snapshot()
                failed = False
            except Exception as error:
                if not failed:
                    print("VNA durumu okunamadı (izleme):", error)
                failed = True
                self.bus.vna_snapshot.emit({"error": str(error)})
                continue
            self.bus.vna_snapshot.emit(snap)
            if self.vna_baseline is None or self.running:
                self.vna_baseline = snap                   # bağlantı / kendi işimiz sonrası yeni referans
                continue
            changes = snapshot_changes(self.vna_baseline, snap)
            if changes:
                self.vna_baseline = snap                   # aynı değişiklik için bir kez bildir
                reasons = busy_reasons(snap, self.vna_owner())
                self.bus.vna_taken.emit("\n".join(f"• {c}" for c in changes + reasons))

    def notify_external(self, device, detail):
        """Boştayken cihaz dışarıdan değişti: ekranda bekletmeyen bildirim + log + Telegram."""
        if device == "VNA":
            text = ("VNA'yı başka biri kullanmaya başladı (LabVIEW, ön panel ya da başka bir program). "
                    "Bir deney başlatırsan onun ayarları silinir; önce sor.")
        else:
            text = ("attoDRY'de hedef dışarıdan değişti (WebApp, LabVIEW, notebook ya da başka bir bilgisayar). "
                    "Bu program bir şey göndermedi.")
        text += "\n\n" + detail
        print("⚠ " + text.replace("\n", " "))
        self.tg("⚠️ " + text)
        if device in self.notices:
            self.notices[device].close()
        box = Popup(self, "warning", f"{device}: dışarıdan değişiklik", text)
        box.setModal(False)                                # programı bekletmez
        box.show()
        self.notices[device] = box

    def watch_atto(self):
        """poll() içinde (2 s): deney yokken attoDRY setpoint / alan hedefi dışarıdan değiştiyse bildir.
        Kendi komutlarımızdan (deney, manuel) sonra 10 s beklenir: cevapları gecikmeli gelir."""
        if self.running or self.atto is None or time.monotonic() < self.atto_grace:
            return
        now = self.atto.targets()
        if self.atto_baseline is None:
            self.atto_baseline = now
            return
        changes = target_changes(self.atto_baseline, now)
        for key, value in now.items():                    # yeni öğrenilen (önceden None) değerleri tamamla
            if self.atto_baseline.get(key) is None or changes:
                self.atto_baseline[key] = value
        if changes:
            self.notify_external("attoDRY", "\n".join(f"• {c}" for c in changes))

    def check_version(self, show=False):
        """GitHub'a arka planda bakar (git fetch; kodu değiştirmez). show=True: sonucu pencerede göster."""
        self.version_show = self.version_show or show
        self.btn_version.setText("Sürüm: kontrol ediliyor…")

        def job():
            try:
                self.bus.version.emit(*surum.check())
            except Exception as error:
                self.bus.version.emit("warn", "Sürüm: bilinmiyor", f"Kontrol edilemedi: {error}")

        threading.Thread(target=job, daemon=True).start()

    def on_version(self, level, text, detail):
        self.version_info = (level, text, detail)
        color = col({"ok": "#4fe3c1", "old": "#f2a33a"}.get(level, "#8a96a3"))
        self.btn_version.setText(text)
        self.btn_version.setStyleSheet(f"color:{color}; font-weight:{'bold' if level == 'old' else 'normal'};")
        self.btn_version.setToolTip(detail + "\n\nTıkla: ayrıntı + yeniden kontrol.")
        print(f"Sürüm kontrolü: {text}")
        if self.version_show or (level == "old" and not self.version_told):
            self.version_told = self.version_told or level == "old"
            self.version_show = False
            box = Popup(self, "information" if level == "ok" else "warning", "Sürüm", f"{text}\n\n{detail}")
            box.setModal(False)            # programı (ve çalışan deneyi) bekletmez
            box.show()
            self.notices["sürüm"] = box

    def on_vna_snapshot(self, snap):
        self.vna_last = (snap, time.strftime("%H:%M:%S"))
        self.update_vna_panel()

    def update_vna_panel(self):
        """Ana Sayfa VNA paneli: bağlantı, kim kullanıyor, RF / sürekli tarama, frekans, trace'ler, ekran notu."""
        def show(state, color, info):
            self.vna_state.setText(state)
            self.vna_state.setStyleSheet(f"font-weight:bold; font-size:11pt; color:{col(color)};")
            self.vna_info.setText(info)

        if self.vna is None:
            show("Bağlı değil", "#8a96a3", "")
            return
        if self.running and not self.manual_job:
            a = self.vna.actual or {}
            info = (f"Merkez {a['center_hz'] / 1e9:.6g} GHz · span {a['span_hz'] / 1e9:.6g} GHz · {a['points']} nokta"
                    f" · {self.vna.power_dbm:g} dBm\nTrace'ler: {', '.join(self.vna.traces)}" if a else "kuruluyor…")
            show("🟢 Bizde: deney sürüyor", "#4fe3c1",
                 info + (f"\nEkran notu: {self.vna.note}" if self.vna.note else ""))
            return
        if self.vna_last is None:
            show("Okunuyor…", "#8a96a3", "")
            return
        snap, when = self.vna_last
        if "error" in snap:
            show("⚠ Okunamadı", "#ff6b6b", f"{snap['error']}\nSon deneme {when}")
            return
        reasons = busy_reasons(snap, self.vna_owner())
        info = (f"Merkez {snap['center_hz'] / 1e9:.6g} GHz · span {snap['span_hz'] / 1e9:.6g} GHz · "
                f"{snap['points']} nokta · {snap['power_dbm']:g} dBm\n"
                f"RF {'AÇIK' if snap['rf'] else 'kapalı'} · sürekli tarama {'AÇIK' if snap['cont'] else 'kapalı'} · "
                f"Trace'ler: {', '.join(snap['catalog']) or 'yok'}")
        if snap.get("note"):
            info += f"\nEkran notu: {snap['note']}"
        info += f"\nSon kontrol {when} (15 s'de bir)"
        if reasons:
            show("🟠 Başkası kullanıyor olabilir", "#f2a33a", "• " + "\n• ".join(reasons) + "\n\n" + info)
        else:
            show("🟢 Serbest", "#4fe3c1", info)

    def on_rf(self, state):
        self.rf_on = state
        self.poll()

    def refresh_rf(self):
        """RF durumunu arka planda bir kez okur (GUI donmasın diye)."""
        vna = self.vna
        if vna is None:
            return

        def job():
            try:
                self.bus.rf.emit(vna.rf_state())
            except Exception as error:
                print("RF state read failed:", error)
                self.bus.rf.emit(None)

        threading.Thread(target=job, daemon=True).start()

    # ------------------------------------------------------------------ manuel kontrol

    def manual(self, label, fn):
        """fn'i arka planda çalıştırır; deney gibi 'running' sayılır (START ve diğer manuel butonlar kilitli)."""
        if self.running or self.atto is None or self.vna is None:
            return
        try:
            cfg = self.get_config()
        except ValueError as error:
            QtWidgets.QMessageBox.warning(self, "Ayar hatası", str(error))
            return
        print(f"\n>>> MANUEL: {label}")

        def job():
            try:
                fn(cfg)
                self.bus.done.emit(True, f"{label} ✅")
            except Exception as error:
                traceback.print_exc()
                self.bus.done.emit(False, f"{label} başarısız: {error}")

        self.manual_job = True
        sweeps.STOP.clear()
        self.worker = threading.Thread(target=job, daemon=True)
        self.worker.start()
        self.update_buttons()

    def manual_temperature(self):
        try:
            target = sweeps.check_temperature(self.m_temp.text().replace(",", "."))
        except ValueError as error:
            QtWidgets.QMessageBox.warning(self, "Sıcaklık", f"Geçersiz hedef: {error}")
            return

        try:
            now = f"{float(self.atto.status['SampleTemperature']):.3f} K"
        except (AttributeError, KeyError, TypeError, ValueError):
            now = "bilinmiyor"
        if QtWidgets.QMessageBox.question(
                self, "Sıcaklık", f"Sample setpoint: şu an {now} → {target:.3f} K\nIsıtıcı kontrolü başlatılsın mı?",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No) != QtWidgets.QMessageBox.Yes:
            return

        def fn(cfg):
            exp = sweeps.Experiment(cfg, self.atto, self.vna)
            exp.checked_status()       # cihaz hatası, quench, mıknatıs sıcaklığı: deneylerle aynı denetim
            self.atto.write_setpoint(target)
            self.atto.execute(START_FUNC, strict=False)

        self.manual(f"Setpoint {target:.3f} K", fn)

    def manual_field(self):
        try:
            target = {a: float(self.m_field[a].text().replace(",", ".")) for a in "XYZ"}
        except ValueError as error:
            QtWidgets.QMessageBox.warning(self, "Alan", f"Geçersiz alan: {error}")
            return

        total = float(np.sqrt(sum(v * v for v in target.values())))
        try:
            cfg = self.get_config()
            sweeps.check_config(cfg)
            sweeps.check_target(cfg, tuple(target[a] for a in "XYZ"))     # deneylerle aynı kurallar
        except ValueError as error:
            QtWidgets.QMessageBox.warning(self, "Alan", f"Bu alan gönderilemez:\n{error}")
            return
        warn = f"\n\nℹ {HW_LIMITS_TEXT}" if no_limits(cfg) else ""
        if QtWidgets.QMessageBox.question(
                self, "Alan", f"Bx = {target['X']:g} Oe\nBy = {target['Y']:g} Oe\nBz = {target['Z']:g} Oe\n"
                f"|B| = {total:.1f} Oe{warn}\n\nMıknatısa gönderilsin mi?",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No) != QtWidgets.QMessageBox.Yes:
            return

        def fn(cfg):
            exp = sweeps.Experiment(cfg, self.atto, self.vna)
            sweeps.check_config(cfg)
            sweeps.check_target(cfg, tuple(target[a] for a in "XYZ"))     # göndermeden önce hedefin tamamı
            for axis in "XYZ":
                self.atto.start_field_control(axis)
            exp.set_xyz(tuple(target[a] for a in "XYZ"))     # diğer eksenlerin hedefleriyle birlikte, küçülen önce

        self.manual("Alan " + ", ".join(f"B{a.lower()}={v:g}" for a, v in target.items()) + " Oe", fn)

    def manual_zero(self):
        self.manual("Bütün eksenler 0 Oe", lambda cfg: sweeps.Experiment(cfg, self.atto, self.vna).zero_all())

    def manual_rf(self, on):
        if on and not self.vna_free_for("RF aç"):
            return

        def fn(cfg):
            if on:      # VNA ön panelden yüksek güçte bırakılmış olabilir: deneylerdeki sınır burada da geçerli
                power = self.vna.get_power()
                if power > cfg.max_source_power_dbm + 1e-12:
                    raise RuntimeError(f"VNA gücü {power:g} dBm, Maks. kaynak gücü ({cfg.max_source_power_dbm:g} dBm) "
                                       "üstünde. RF açılmadı; önce gücü düşür.")
            self.vna.set_rf(on)
            self.bus.rf.emit(on)

        self.manual(f"RF {'ON' if on else 'OFF'}", fn)

    def poll(self):
        atto = self.atto
        self.led_atto.set("ok" if atto is not None and atto.connected else "off")
        self.led_vna.set("ok" if self.vna is not None else "off")
        # RF: GUI VISA'yı periyodik sorgulamaz (VNA ağdan düşerse GUI timeout kadar donardı).
        # Durum bağlanınca, manuel komutta ve her iş bitince arka planda okunur.
        rf = True if self.running and not self.manual_job else self.rf_on
        self.led_rf.set("bad" if rf is None and self.vna is not None else "warn" if rf else "off")
        self.v_rf.setText("?" if rf is None and self.vna is not None else "AÇIK" if rf else "KAPALI")
        self.v_rf.setStyleSheet(css("color:#f2c12e;" if rf else "color:#8a96a3;"))
        self.m_now_rf.setText(self.v_rf.text())
        self.m_now_rf.setStyleSheet(self.v_rf.styleSheet())     # Ana Sayfa'daki renkler: açık sarı, kapalı gri
        self.update_vna_panel()
        if atto is None or not atto.connected:
            for label in (self.m_now_temp, self.m_now_setpoint, *self.m_now_field.values()):
                label.setText("-")
            self.cryo.update_state(rf=rf)
            self.field_view.set_field({})
            self.set_alarms({"attoDRY bağlantısı koptu"} if atto is not None else set())
            return

        atto.request_status()      # bloklamaz; sonuç bir sonraki turda görünür
        atto.request_fields()
        atto.request_vti()
        s = dict(atto.status)

        def num(key):
            try:
                return float(s[key])
            except (KeyError, TypeError, ValueError):
                return np.nan

        sample, magnet = num("SampleTemperature"), num("MagnetTemperature")
        vti = atto.cached_vti()      # VTI status'ta yok; ayrı $remote_get ile gelir
        vti = num("Temperature_vti") if vti is None else vti
        fmt = lambda x, p=4: "-" if x is None or np.isnan(x) else f"{x:.{p}f}"
        self.v_sample.setText(fmt(sample))
        self.v_setpoint.setText(fmt(num("SampleTemperatureSetting"), 3))
        self.v_vti.setText(fmt(vti))
        self.v_magnet.setText(fmt(magnet))
        self.v_heater.setText(fmt(num("SampleHeaterPower"), 5))
        fields_oe = atto.fields_oe()
        known = [b for b in fields_oe.values() if b is not None]
        self.v_bmag.setText(f"{float(np.sqrt(sum(b * b for b in known))):.1f}" if known else "-")
        for label, axis in ((self.v_bx, "X"), (self.v_by, "Y"), (self.v_bz, "Z")):
            label.setText(fmt(fields_oe.get(axis), 2))
            self.m_now_field[axis].setText(f"{fmt(fields_oe.get(axis), 2)} Oe")
        self.m_now_temp.setText(f"{fmt(sample)} K")
        self.m_now_setpoint.setText(f"{fmt(num('SampleTemperatureSetting'), 3)} K")
        self.v_command.setText(f"Komut: {s.get('CurrentCommandName')} [{s.get('CurrentCommandStatus')}]")
        error = s.get("LastErrorNumber")
        self.v_error.setText(f"<span style='color:#ff3b3b'>Hata #{error}: {s.get('LastErrorRecommendation')}</span>"
                             if error else "")
        quench = str(s.get("IsInQuenchState")).strip().lower() in {"true", "1", "yes"}
        if quench:
            self.v_error.setText("<span style='color:#ff3b3b; font-size:14pt'>QUENCH!</span>")
        self.v_error.setVisible(bool(error or quench))
        self.cryo.update_state(sample=sample, setpoint=num("SampleTemperatureSetting"), vti=vti, magnet=magnet,
                               heater=bool(s.get("SampleHeaterPower") or s.get("SampleHeaterDutyCycle")),
                               fields=fields_oe, rf=rf, quench=quench)
        self.field_view.set_field(fields_oe)
        self.watch_atto()

        try:
            self.alarm_cfg = self.get_config()     # form geçici olarak hatalıysa son geçerli limitler kalır
        except ValueError:
            pass
        a = self.alarm_cfg
        alarms = set()
        if quench:
            alarms.add("QUENCH")
        if error:
            alarms.add(f"attoDRY hata #{error}")
        for value, limit, name in ((sample, a.alarm_sample_max_k, "Sample T"), (vti, a.alarm_vti_max_k, "VTI T"),
                                   (magnet, a.alarm_magnet_max_k, "Magnet T")):
            if limit is not None and np.isfinite(value) and value > limit:
                alarms.add(f"{name} {value:.3f} K > {limit} K")
        age = time.monotonic() - getattr(atto, "status_time", 0.0)
        if atto.status_time and age > a.alarm_stale_s:
            alarms.add(f"attoDRY {age:.0f} s'dir durum göndermiyor")
        self.set_alarms(alarms)
        self.housekeeping(sample, num("SampleTemperatureSetting"), vti, magnet, num("SampleHeaterPower"),
                          fields_oe, rf, s.get("CurrentCommandName"), error)

        if not np.isnan(sample):
            now = time.time()
            self.history.append((now, sample, vti, magnet))
            while self.history and self.history[0][0] < now - HISTORY_S:
                self.history.pop(0)
            self.draw_history()

    def draw_history(self, reload=False):
        """Ana Sayfa sıcaklık grafiği: 3 saat bellekten, daha uzunu kayıt defterinden (5 dk'da bir yeniden okunur)."""
        span, now = self.hist_range.currentData(), time.time()
        if span <= HISTORY_S:
            rows = [r for r in self.history if r[0] >= now - span]
        else:
            if reload or now - self.hk_loaded > 300:
                self.hk_loaded, self.hk_rows = now, read_hk(HK_DIR, now - span)
            rows = self.hk_rows
        h = np.array(rows, dtype=float).reshape(-1, 4)
        self.c_sample.setData(h[:, 0], h[:, 1])
        self.c_vti.setData(h[:, 0], h[:, 2])
        self.c_magnet.setData(h[:, 0], h[:, 3])
        self.p_hist.setXRange(now - span, now, padding=0)     # eksen hep seçili aralık: saat:dakika okunur

    # ------------------------------------------------------------------ araçlar

    # ------------------------------------------------------------------ alarm / kayıt defteri

    def set_alarms(self, alarms):
        new = alarms - self.alarms
        if self.alarms and not alarms:
            self.tg("✅ Alarm bitti.")
        self.alarms = alarms
        self.led_alarm.set("bad" if alarms else "off")
        self.alarm_text.setText("\n".join(sorted(alarms)))
        self.alarm_text.setVisible(bool(alarms))
        self.btn_mute.setVisible(bool(alarms))
        if new:
            self.alarm_muted = False            # yeni alarm susturmayı kaldırır
            text = "; ".join(sorted(new))
            print(f"\n!!! ALARM: {text}")
            self.tg(f"⚠️ ALARM: {text}")
            if self.alarm_cfg.alarm_abort and self.running and not self.manual_job:
                print("!!! alarm_abort=True -> deney ABORT ediliyor.")
                self.abort()
        if alarms and self.alarm_cfg.alarm_sound and not self.alarm_muted:
            QtWidgets.QApplication.beep()

    def housekeeping(self, sample, setpoint, vti, magnet, heater, fields_oe, rf, command, error):
        """Deney olsun olmasın, kriyostat durumunu günlük CSV'ye yazar (kriyostat_log/YYYY-MM-DD.csv)."""
        now = time.time()
        if now - self.hk_last < self.alarm_cfg.housekeeping_period_s:
            return
        self.hk_last = now
        path = os.path.join(HK_DIR, time.strftime("%Y-%m-%d") + ".csv")
        job = f"{self.current['label']}" if self.current else ""
        values = [time.strftime("%Y-%m-%d %H:%M:%S"), f"{now:.1f}", sample, setpoint, vti, magnet, heater,
                  fields_oe.get("X"), fields_oe.get("Y"), fields_oe.get("Z"),
                  "" if rf is None else int(bool(rf)), command or "", error or 0, job]
        try:
            os.makedirs(HK_DIR, exist_ok=True)
            new_file = not os.path.exists(path)
            with open(path, "a", encoding="utf-8") as f:
                if new_file:
                    f.write("time,unix,sample_K,setpoint_K,vti_K,magnet_K,heater_W,Bx_Oe,By_Oe,Bz_Oe,"
                            "rf,command,error,job\n")
                f.write(",".join("" if v is None else f"{v:.6g}" if isinstance(v, float)
                                 else str(v).replace(",", ";") for v in values) + "\n")
        except Exception as error:
            print("Kriyostat kayıt defteri yazılamadı:", error)

    # ------------------------------------------------------------------ deney

    def form_item(self, ignore=None):
        """Formdaki deney + ayarlardan kuyruk işi üretir; hatalıysa ValueError."""
        cfg = self.get_config()
        label = self.kind.currentText()
        summary(label, cfg)            # tip hatalarını burada yakala
        sweeps.preflight(cfg, sweeps.KINDS[label])     # sınırlar, nokta sayısı, trace'ler, güç
        if cfg.data_file.strip():      # elle verilmiş dosya adı: diskte ve bekleyen işlerde tekil olmalı
            for part in sweeps.split_jobs(cfg, sweeps.KINDS[label]):
                path = sweeps.data_path(part, sweeps.KINDS[label])
                if os.path.exists(path):
                    raise ValueError(f"Veri dosyası zaten var:\n{path}")
                for other in self.queue:
                    if other is not ignore and other["status"] == "bekliyor" and other["cfg"].data_file.strip() \
                            and sweeps.data_path(other["cfg"], sweeps.KINDS[other["label"]]) == path:
                        raise ValueError(f"Bu dosya adı kuyrukta başka bir işte de var:\n{path}")
        return {"label": label, "param": None, "cfg": cfg, "status": "bekliyor", "path": ""}

    def start(self):
        """Formdaki tek deneyi hemen başlatır (kuyruğa eklemeden)."""
        try:
            item = self.form_item()
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Ayar hatası", str(error))
            return
        cfg = item["cfg"]
        problem = self.disk_problem([item])
        if problem:
            QtWidgets.QMessageBox.warning(self, "Disk", problem)
            return
        kind = sweeps.KINDS[item["label"]]
        if not self.vna_free_for("Deneyi başlat"):
            return
        pending = sum(i["status"] == "bekliyor" for i in self.queue)
        queue_note = (f"\n\nℹ Kuyrukta bekleyen {pending} iş var. START sadece bu formdaki deneyi çalıştırır; "
                      "kuyruk için: Kuyruk sekmesi → ARM → ▶ KUYRUĞU BAŞLAT." if pending else "")
        parts = sweeps.split_jobs(cfg, kind)
        if len(parts) > 1:
            tags = ", ".join(sweeps.job_tag(p, kind) for p in parts)
            queue_note = f"\n\nℹ {len(parts)} ayrı ölçüm yapılacak, her biri kendi dosyasına: {tags}.{queue_note}"
        answer = QtWidgets.QMessageBox.question(
            self, "Deneyi başlat",
            f"{summary(item['label'], cfg)}\n\n{sweeps.count_points(cfg, kind)} nokta, en az ≈ "
            f"{sweeps.format_duration(sweeps.estimate_s(cfg, kind))}\nTrace'ler: {trace_text(cfg)}\n"
            f"VNA: {cfg.center_ghz} GHz ± {cfg.span_ghz / 2} GHz, {cfg.points} nokta, {cfg.ifbw_hz} Hz IFBW"
            f"{self.trace_delete_warning([item])}{self.limit_warning([item])}{queue_note}\n\nBaşlatılsın mı?")
        if answer != QtWidgets.QMessageBox.Yes:
            return
        cfg.save(LAST_CONFIG)
        self.arm.setChecked(False)
        self.run_items([dict(item, cfg=part) for part in parts])

    def run_items(self, items):
        """İşleri sırayla koşturur; biri hata verir ya da ABORT edilirse durur."""

        sweeps.STOP.clear()
        self.btn_pause.setChecked(False)
        self.active_items = items
        self.unsafe = False

        owner = self.vna_owner()
        what = items[0]["label"] if len(items) == 1 else f"Kuyruk {len(items)} is"
        use_lock = items[0]["cfg"].vna_exclusive_lock

        def job():
            vna = self.vna
            vna.note = note_text(owner, what)       # VNA ekranında: kim, ne, ne zamandan beri
            vna.write_note(vna.note)
            locked = False
            try:
                if use_lock:
                    locked = vna.lock_exclusive()
                    print("VNA VISA kilidi: " + ("alındı (başka programların komutları reddedilir)" if locked
                                                 else "bu bağlantıda desteklenmiyor, kilitsiz devam"))
                result = run_jobs()
            except Exception as error:               # kilit başkasındaysa: hiçbir iş başlamadan dur
                traceback.print_exc()
                result = (False, str(error))
            finally:
                if locked:
                    vna.unlock()
                vna.note = ""
                vna.write_note("")
                vna.go_to_local()
            self.bus.done.emit(*result)              # temizlikten SONRA: GUI ancak şimdi 'boşta' olur

        def run_jobs():
            done, paths = 0, []
            for n, item in enumerate(items):
                try:
                    if sweeps.STOP.is_set():                  # ABORT iki iş arasında basıldıysa
                        raise sweeps.Aborted("Kullanıcı durdurdu (ABORT).")
                    if n > 0 and item["label"] in sweeps.KINDS:
                        # Kuyrukta işler arası: o arada başkası (LabVIEW) VNA'yı aldıysa onun işini silme
                        reasons = busy_reasons(self.vna.snapshot(), owner)
                        if reasons:
                            raise RuntimeError("VNA'yı başka biri kullanmaya başlamış; onun ayarları silinmesin diye "
                                               "kuyruk durdu:\n• " + "\n• ".join(reasons))
                    cfg = Config.from_dict(vars(item["cfg"]))     # kopya: kuyruktaki ayar değişmesin
                    if item["label"] in sweeps.QUEUE_STEPS:
                        self.bus.item_started.emit(item, "")
                        sweeps.run_step(item["label"], item.get("param"), cfg, self.atto, self.vna,
                                        on_step=self.bus.step.emit)
                        self.bus.item_done.emit(item, "bitti", "")
                        done += 1
                        continue
                    kind = sweeps.KINDS[item["label"]]
                    # otomatik ad iş başlarken verilir; devam işi yarıda kalan dosyanın sonuna ekler
                    path = cfg.resume_file or sweeps.data_path(cfg, kind)
                    config_path = gecmis.side_path(path, "_config.json")
                    for existing in (() if cfg.resume_file else (path, config_path)):   # eski ölçüme dokunma
                        if os.path.exists(existing):
                            raise FileExistsError(f"Dosya zaten var, üzerine yazılmadı: {existing}")
                    cfg.data_file = path
                    os.makedirs(cfg.output_dir, exist_ok=True)
                    os.makedirs(os.path.dirname(config_path) or ".", exist_ok=True)     # log da buraya yazılır
                    self.bus.item_started.emit(item, path)
                    if not cfg.resume_file:
                        cfg.save(config_path)
                    print(f"Numune: {cfg.sample_name or '-'} | Operatör: {cfg.operator or '-'} | Not: {cfg.note or '-'}")
                    sweeps.run(kind, cfg, self.atto, self.vna, on_point=self.bus.point.emit,
                               on_step=self.bus.step.emit)
                    self.bus.item_done.emit(item, "bitti", path)
                    done += 1
                    paths.append(path)
                except sweeps.Aborted:
                    self.bus.item_done.emit(item, "abort", "ABORT edildi")
                    return False, (f"ABORT edildi ({done}/{len(items)} iş bitti). "
                                   "Güvenli kapanış çalıştı (RF OFF; gerekiyorsa alan sıfırlama / dönüş sıcaklığı); "
                                   "log'u kontrol et.")
                except Exception as error:
                    traceback.print_exc()
                    self.unsafe = isinstance(error, sweeps.SafeStateError)
                    self.bus.item_done.emit(item, "hata", str(error))
                    return False, f"{item['label']} hata verdi ({done}/{len(items)} iş bitti), kuyruk durdu:\n{error}"
            return True, f"Bitti ✅ ({done} iş)\n" + "\n".join(paths)

        def guarded():
            try:
                job()
            except BaseException as error:      # ne olursa olsun GUI 'çalışıyor' durumunda kalmasın
                traceback.print_exc()
                self.unsafe = True              # kapanışın çalıştığını bilmiyoruz
                self.bus.done.emit(False, f"Beklenmeyen hata: {error}")

        keep_awake(True)
        try:     # program deney sırasında çökerse bir sonraki açılışta güvenli kapanış önerilsin
            with open(RUN_MARKER, "w", encoding="utf-8") as f:
                json.dump({"started": time.strftime("%Y-%m-%d %H:%M:%S"), "sim": SIM,
                           "items": [item_text(i) for i in items]}, f, ensure_ascii=False, indent=1)
        except OSError as error:
            print("Çalışma işareti yazılamadı:", error)
        try:
            least = sweeps.format_duration(sum(item_estimate(i) for i in items))
        except Exception:
            least = "?"
        self.tg(f"▶ Başladı: {len(items)} iş (en az ≈ {least})\n" +
                "\n".join(f"{n}. {item_text(i)}" for n, i in enumerate(items, start=1)))
        self.worker = threading.Thread(target=guarded, daemon=True)
        self.worker.start()
        self.update_buttons()

    # ------------------------------------------------------------------ kuyruk

    def split_pending_axes(self):
        """Bekleyen çok taramalı iş (Field eksenleri, Theta-Phi θ'ları): her tarama ayrı iş, ayrı dosya. Kuyruğa giren
        her iş buradan geçer (ekleme, güncelleme, seri, plan, açılışta queue.json). Bölünmeyen iş aynı nesne kalır:
        koşan iş onu tutuyor."""
        queue = []
        for item in self.queue:
            parts = []
            if item["status"] == "bekliyor" and item["label"] in sweeps.KINDS:
                try:
                    parts = sweeps.split_jobs(item["cfg"], sweeps.KINDS[item["label"]])
                except Exception as error:      # bozuk ayar: satırda ve başlatınca zaten görünür
                    print(f"İş bölünemedi ({item['label']}): {error}")
            queue += [dict(item, cfg=part) for part in parts] if len(parts) > 1 else [item]
        self.queue[:] = queue

    def refresh_queue(self):
        self.split_pending_axes()
        row = self.queue_list.currentRow()
        self.queue_list.clear()
        for n, item in enumerate(self.queue, start=1):
            try:
                text = item_text(item)
            except Exception as error:
                text = f"{item['label']}: (özet okunamadı: {error})"
            text = f"{n}. {STATUS_ICON.get(item['status'], '?')} {text}"
            if item["path"]:
                text += f"\n    → {item['path']}"
            self.queue_list.addItem(text)
            if item["status"] == "bitti":       # bitenler soluk: göz bekleyenlere gitsin
                self.queue_list.item(n - 1).setForeground(QtGui.QColor(col("#8a96a3")))
        self.queue_list.setCurrentRow(min(row, len(self.queue) - 1))
        pending = [i for i in self.queue if i["status"] == "bekliyor"]
        try:
            total = sum(item_estimate(i) for i in pending)
            end = time.localtime(time.time() + total)
            day = "" if end.tm_yday == time.localtime().tm_yday else " (yarın ya da sonra)"
            self.queue_info.setText(f"Bekleyen {len(pending)} iş · en az ≈ {sweeps.format_duration(total)} · "
                                    f"bitiş ≈ {time.strftime('%H:%M', end)}{day}" if pending else "")
        except Exception as error:
            self.queue_info.setText(f"Süre hesaplanamadı: {error}")
        self.save_queue()
        self.update_buttons()

    def save_queue(self):
        data = [{"label": i["label"], "param": i.get("param"), "status": i["status"],
                 "path": i["path"], "cfg": vars(i["cfg"])} for i in self.queue]
        try:
            with open(QUEUE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1, ensure_ascii=False)
        except Exception as error:
            print("queue.json yazılamadı:", error)

    def load_queue(self):
        if not os.path.exists(QUEUE_FILE):
            return
        try:
            with open(QUEUE_FILE, encoding="utf-8") as f:
                # 'çalışıyor' diskte ancak program deney sırasında çöktüyse kalır -> yarım kalmış iş
                self.queue = [{"label": d["label"], "param": d.get("param"),
                               "status": "hata" if d["status"] == "çalışıyor" else d["status"],
                               "path": d["path"], "cfg": Config.from_dict(d["cfg"])} for d in json.load(f)
                              if d["label"] in sweeps.KINDS or d["label"] in sweeps.QUEUE_STEPS]
        except Exception as error:
            backup = QUEUE_FILE + time.strftime(".bozuk_%Y%m%d_%H%M%S")
            try:
                os.replace(QUEUE_FILE, backup)       # boş kuyruk eskisinin üzerine yazılmasın
            except OSError:
                backup = "(yedeklenemedi)"
            print(f"!!! queue.json okunamadı ({error}). Kuyruk boş başlatıldı; eski dosya: {backup}")
        self.refresh_queue()

    def plan_save(self):
        if not self.queue:
            return
        os.makedirs(PLAN_DIR, exist_ok=True)
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Planı kaydet", os.path.join(PLAN_DIR, time.strftime("plan_%Y%m%d_%H%M.json")), "Plan (*.json)")
        if not path:
            return
        items = []
        for i in self.queue:
            cfg = dict(vars(i["cfg"]), data_file="")          # elle dosya adı tekrar çalıştırınca çakışırdı
            items.append({"label": i["label"], "param": i.get("param"), "cfg": cfg})
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"plan": 1, "saved": time.strftime("%Y-%m-%d %H:%M:%S"), "items": items},
                          f, indent=1, ensure_ascii=False)
        except OSError as error:
            QtWidgets.QMessageBox.warning(self, "Plan", f"Yazılamadı:\n{error}")
            return
        print(f">>> Plan kaydedildi: {path} ({len(items)} iş)")

    def plan_load(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Plan yükle", PLAN_DIR if os.path.isdir(PLAN_DIR) else HERE, "Plan (*.json)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            new_items = []
            for n, d in enumerate(data["items"], start=1):
                label, param, cfg = d["label"], d.get("param"), Config.from_dict(d["cfg"])
                try:
                    if label in sweeps.QUEUE_STEPS:
                        sweeps.check_step(label, param)
                    elif label in sweeps.KINDS:
                        sweeps.preflight(cfg, sweeps.KINDS[label])
                    else:
                        raise ValueError(f"bilinmeyen iş türü '{label}'")
                except Exception as error:
                    raise ValueError(f"{n}. iş ({label}): {error}") from error
                new_items.append({"label": label, "param": param, "cfg": cfg, "status": "bekliyor", "path": ""})
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Plan yüklenemedi", f"{path}\n\n{error}\n\nHiçbir iş eklenmedi.")
            return
        # Aynı plan iki kez yüklenirse seriler karışmasın: kullanılmış seri adına saat eki
        stamp = time.strftime("%H%M%S")
        for name in {i["cfg"].series for i in new_items if i["cfg"].series}:
            folder = next(i["cfg"].output_dir for i in new_items if i["cfg"].series == name)
            if any(i["cfg"].series == name for i in self.queue) or name in find_series(folder):
                for i in new_items:
                    if i["cfg"].series == name:
                        i["cfg"].series = f"{name}_{stamp}"
        before = len(self.queue)
        self.queue.extend(new_items)
        self.refresh_queue()
        print(f">>> Plan yüklendi: {os.path.basename(path)} → kuyruğa {len(self.queue) - before} iş eklendi.")

    def selected(self):
        row = self.queue_list.currentRow()
        return self.queue[row] if 0 <= row < len(self.queue) else None

    def queue_add(self):
        before = len(self.queue)
        try:
            self.queue.append(self.form_item())
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Kuyruğa eklenemedi", str(error))
            return
        self.refresh_queue()
        self.queue_list.setCurrentRow(len(self.queue) - 1)
        lines = [item_text(i) for i in self.queue[before:]]
        added = "\n".join(lines if len(lines) <= 5 else [*lines[:3], f"… ve {len(lines) - 3} iş daha"])
        QtWidgets.QMessageBox.information(self, "Kuyruğa eklendi", f"{added}\n\nKuyrukta {len(self.queue)} iş var.")

    def queue_to_form(self):
        item = self.selected()
        if item is not None and item["label"] in sweeps.KINDS:
            self.kind.setCurrentText(item["label"])
            self.set_config(item["cfg"])
            self.main_tabs.setCurrentWidget(self.page_experiment)

    def queue_update(self):
        item = self.selected()
        if item is None or item["status"] != "bekliyor" or item["label"] not in sweeps.KINDS:
            return
        try:
            new = self.form_item(ignore=item)
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Güncellenemedi", str(error))
            return
        for name in ("series", "series_index", "series_params", "resume_file"):   # formda yok: korunur
            setattr(new["cfg"], name, getattr(item["cfg"], name))
        item["label"], item["cfg"] = new["label"], new["cfg"]
        self.refresh_queue()

    def queue_add_step(self, label):
        """Yardımcı adımı seçili işin arkasına (seçim yoksa sona) ekler. Toleranslar formdaki ayarlardan."""
        try:
            cfg = self.get_config()
        except ValueError as error:
            QtWidgets.QMessageBox.warning(self, "Ayar hatası", str(error))
            return
        param = None
        if label == "Bekle":
            param, ok = QtWidgets.QInputDialog.getDouble(self, "Bekle", "Kaç dakika?", 30, 0.1, 7 * 24 * 60, 1)
        elif label == "Sıcaklığa git":
            param, ok = QtWidgets.QInputDialog.getDouble(self, "Sıcaklığa git", "Hedef sıcaklık (K):",
                                                         cfg.target_temp_k, 1.3, 300, 3)
        else:
            ok = True
        if not ok:
            return
        sweeps.check_step(label, param)
        row = self.queue_list.currentRow()
        row = row + 1 if 0 <= row < len(self.queue) else len(self.queue)
        self.queue.insert(row, {"label": label, "param": param, "cfg": cfg, "status": "bekliyor", "path": ""})
        self.refresh_queue()
        self.queue_list.setCurrentRow(row)

    def queue_remove(self):
        item = self.selected()
        if item is not None:
            self.queue.remove(item)
            self.refresh_queue()

    def queue_move(self, step):
        row = self.queue_list.currentRow()
        if 0 <= row < len(self.queue) and 0 <= row + step < len(self.queue):
            self.queue[row], self.queue[row + step] = self.queue[row + step], self.queue[row]
            self.queue_list.setCurrentRow(row + step)
            self.refresh_queue()
            self.queue_list.setCurrentRow(row + step)

    def queue_clear_done(self):
        self.queue = [i for i in self.queue if i["status"] != "bitti"]
        self.refresh_queue()

    def queue_resume(self):
        """Yarıda kalan ölçüm için devam işi: seçilinin hemen arkasına, ⏳ bekliyor olarak eklenir."""
        item = self.selected()
        title = "Kaldığı yerden devam"
        if (item is None or item["label"] not in sweeps.KINDS or item["status"] not in ("hata", "abort")
                or not item["path"] or not os.path.exists(item["path"])):
            QtWidgets.QMessageBox.information(self, title, "Yarıda kalmış (❌ ya da ■) ve veri dosyası duran bir "
                                                           "ölçüm seç.")
            return
        cfg = Config.from_dict(vars(item["cfg"]))
        cfg.resume_file = item["path"]
        QtWidgets.QApplication.setOverrideCursor(Qt.WaitCursor)     # büyük dosyada saymak birkaç saniye sürer
        try:
            done = sweeps.check_resume(cfg, sweeps.KINDS[item["label"]])
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, title, str(error))
            return
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        row = self.queue_list.currentRow() + 1
        self.queue.insert(row, {"label": item["label"], "param": None, "status": "bekliyor", "path": "", "cfg": cfg})
        self.refresh_queue()
        self.queue_list.setCurrentRow(row)
        total = sweeps.count_points(cfg, sweeps.KINDS[item["label"]])
        QtWidgets.QMessageBox.information(
            self, title, f"Dosyada {done}/{total} nokta var. {done + 1}. noktadan devam edecek iş kuyruğa eklendi; "
                         f"aynı dosyanın sonuna yazacak:\n{item['path']}\n\nKuyruğu başlatınca çalışır.")

    def queue_reset_failed(self):
        for item in self.queue:
            if item["status"] in ("hata", "abort"):
                item["status"], item["path"] = "bekliyor", ""
        self.refresh_queue()

    def queue_generate(self):
        """Formdaki deneyden, 1–3 parametreyi değiştirerek N iş üretir (sonraki parametre içteki döngü).
        İşler ortak bir seri adı ve sıra numarası alır: dosya adında ve _config.json'da durur (Seri özeti)."""
        try:
            base = self.form_item()
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Ayar hatası", str(error))
            return
        defaults = Config()
        numeric = [n for n in UNITS if not n.startswith(("alarm_", "housekeeping_"))]
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle("Seri üret")
        form = QtWidgets.QFormLayout(dialog)
        form.addRow(QtWidgets.QLabel(f"Temel: {summary(base['label'], base['cfg'])}"))
        series_name = QtWidgets.QLineEdit(f"seri_{time.strftime('%m%d_%H%M')}")
        series_name.setToolTip("<p>Dosya adlarına eklenir (ör. YIG_seri_1015_1430-03_field_….txt). "
                               "Seri özeti seriyi bu adla bulur.</p>")
        form.addRow("Seri adı", series_name)
        rows = []
        for title in ("Parametre 1 (en dış döngü)", "Parametre 2 (boş bırakılabilir)",
                      "Parametre 3 (en iç döngü, boş bırakılabilir)"):
            combo = QtWidgets.QComboBox()
            combo.addItem("-", None)
            for n in numeric:
                group = next((g for g, names in GROUPS.items() if n in names), "")   # aynı ad iki sekmede olabilir
                combo.addItem(f"{nice(n)} ({UNITS[n][0] or t('adet')}) [{t(group)}]", n)
            values = QtWidgets.QLineEdit()
            values.setPlaceholderText("ör. 1.65, 3, 5, 10   ya da   2:10:2")
            form.addRow(title, combo)
            form.addRow("  değerler", values)
            rows.append((combo, values))
        preview = QtWidgets.QLabel("", objectName="caption")
        preview.setWordWrap(True)
        form.addRow(preview)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

        def build():
            """[(parametre, [değerler])] ; hatalıysa ValueError."""
            params = []
            for combo, values in rows:
                name = combo.currentData()
                if name is None:
                    continue
                vals = sweeps.parse_values(values.text(), isinstance(getattr(defaults, name), int))
                if not vals:
                    raise ValueError(f"{nice(name)}: değer yok")
                lo, hi = UNITS[name][1:3]
                bad = [v for v in vals if not lo <= v <= hi]
                if bad:
                    raise ValueError(f"{nice(name)}: {bad} izin verilen {lo:g} … {hi:g} aralığının dışında")
                params.append((name, vals))
            if not params:
                raise ValueError("En az bir parametre seç")
            names = [p for p, _ in params]
            if len(set(names)) != len(names):
                raise ValueError("Aynı parametre iki kez seçilmiş")
            if not sweeps.safe_name(series_name.text()):
                raise ValueError("Seri adı boş")
            n = int(np.prod([len(v) for _, v in params]))
            if n > MAX_SERIES:
                raise ValueError(f"{n} iş çok fazla (en fazla {MAX_SERIES}); değer sayısını azalt")
            return params

        def update_preview():
            try:
                params = build()
                n = int(np.prod([len(v) for _, v in params])) * len(sweeps.split_jobs(base["cfg"], sweeps.KINDS[base["label"]]))
                preview.setText(f"{n} iş üretilecek: " + " × ".join(f"{nice(p)}={v}" for p, v in params))
            except Exception as error:
                preview.setText(f"⚠ {error}")

        series_name.textChanged.connect(update_preview)
        for combo, values in rows:
            combo.currentTextChanged.connect(update_preview)
            values.textChanged.connect(update_preview)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        try:
            params = build()
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Seri üret", str(error))
            return

        combos = [[]]
        for name, vals in params:
            combos = [c + [(name, v)] for c in combos for v in vals]
        new_items = []
        series = sweeps.safe_name(series_name.text())
        taken = [i for i in self.queue if i["cfg"].series == series and i["status"] == "bekliyor"] + \
            find_series(base["cfg"].output_dir).get(series, [])
        if taken:
            QtWidgets.QMessageBox.warning(self, "Seri üret", f"'{series}' adında bir seri zaten var "
                                          "(kuyrukta ya da kayıt klasöründe). Başka bir ad ver.")
            return
        for index, combo in enumerate(combos, start=1):
            cfg = Config.from_dict(vars(base["cfg"]))
            for name, value in combo:
                setattr(cfg, name, value)
            cfg.series, cfg.series_index, cfg.series_params = series, index, [n for n, _ in params]
            if any(n == "target_temp_k" for n, _ in combo) and cfg.temperature_mode == "CHECK_ONLY" \
                    and sweeps.KINDS[base["label"]] in ("field", "vector", "theta_phi"):
                cfg.temperature_mode = "SET_AND_WAIT"   # yoksa ilk noktada "sıcaklık aralık dışı" hatası
            if cfg.data_file.strip():                   # elle ad varsa her işe ayırt edici ek
                stem, ext = os.path.splitext(cfg.data_file)
                cfg.data_file = stem + "".join(f"_{n}={v:g}" for n, v in combo) + (ext or ".txt")
                path = sweeps.data_path(cfg, sweeps.KINDS[base["label"]])
                if os.path.exists(path):
                    QtWidgets.QMessageBox.warning(self, "Seri üret", f"Veri dosyası zaten var, hiçbir iş eklenmedi:\n{path}")
                    return
            try:
                sweeps.preflight(cfg, sweeps.KINDS[base["label"]])
            except ValueError as error:
                where = ", ".join(f"{nice(n)}={v:g}" for n, v in combo)
                QtWidgets.QMessageBox.warning(self, "Seri üret", f"{where} için:\n{error}\n\nHiçbir iş eklenmedi.")
                return
            new_items.append({"label": base["label"], "cfg": cfg, "status": "bekliyor", "path": ""})
        before = len(self.queue)
        self.queue.extend(new_items)
        self.refresh_queue()
        print(f">>> Kuyruğa {len(self.queue) - before} iş eklendi ({base['label']}, seri '{series}').")

    def view_file(self, path):
        """Geçmiş sekmesinden: ölçümü Veri sekmesinde aç."""
        self.main_tabs.setCurrentWidget(self.viewer)
        self.viewer.open(path)

    def reuse_settings(self, entry):
        """Geçmiş → 'Bu ayarlarla tekrar ölç': ölçümün türü ve ayarları forma (yeni dosya adı, seri değil)."""
        cfg = Config.from_dict(entry["cfg"])
        cfg.data_file, cfg.series, cfg.series_index, cfg.series_params = "", "", 0, []
        label = gecmis.KIND_NAMES.get(entry["kind"])
        if label in sweeps.KINDS:
            self.kind.setCurrentText(label)
        self.set_config(cfg)
        self.main_tabs.setCurrentWidget(self.page_experiment)
        print(f">>> Ayarlar geçmişten forma yüklendi: {os.path.basename(entry['path'])}"
              + ("" if label in sweeps.KINDS else " (deney türü bilinmiyor; formdaki tür kaldı)"))

    def history_folder(self):
        try:
            folder = self.read_field("output_dir")
        except ValueError:
            folder = ""
        return folder if os.path.isdir(folder) or not self.last_path else os.path.dirname(self.last_path)

    def save_result(self, item, status, message):
        """Biten / duran her ölçümün sonucu _kayitlar klasörüne (_sonuc.json): Geçmiş sekmesi bunu okur."""
        path = item.get("path")
        if not path or item["label"] not in sweeps.KINDS:
            return
        last = self.plots.points[-1] if self.plots.points else None
        try:
            gecmis.write_result(
                path, kind=sweeps.KINDS[item["label"]], status=status,
                message="" if status == "bitti" else str(message)[:2000],
                started=item.get("started_at", ""), finished=time.strftime("%Y-%m-%d %H:%M"),
                duration_s=round(time.monotonic() - self.run_start, 1) if self.run_start else None,
                points=len(self.plots.points), planned=last["total"] if last else None)
        except OSError as error:
            print("Sonuç dosyası (_sonuc.json) yazılamadı:", error)

    def ask_notes(self):
        """Deney / kuyruk bittikten sonra TEK pencere: biten bütün ölçümler için not. Kuyruk sırasında hiç
        sorulmaz (gece kuyruğu kimseyi beklemez); modsuz, yeni kuyruğu da engellemez."""
        icon = {"bitti": "✅", "hata": "❌", "abort": "■"}
        items = [(i["path"], f"{icon.get(i['status'], '')} {n}. {item_text(i)}")
                 for n, i in enumerate(self.active_items, start=1)
                 if i.get("path") and i["label"] in sweeps.KINDS and i["status"] in icon and os.path.exists(i["path"])]
        if items:
            dialog = NoteDialog(items, self)
            dialog.show()
            self.notices["not"] = dialog

    def show_plan(self):
        """Dizini görüntüle: formdaki ayarlarla ölçülecek hedefler, ölçüm sırasıyla (modsuz pencere)."""
        label = self.kind.currentText()
        try:
            cfg = self.get_config()
            ylabel, curves = sweeps.sweep_plan(cfg, sweeps.KINDS[label])
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Dizin", str(error))
            return
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(f"Dizin: {label}")
        dialog.resize(900, 520)
        v = QtWidgets.QVBoxLayout(dialog)
        total = max((xs[-1] for _, xs, _ in curves if xs), default=0)
        note = (" · adaptive ince noktalar hariç" if sweeps.KINDS[label] == "field" and cfg.adaptive_fine_step_oe > 0
                else "")
        v.addWidget(QtWidgets.QLabel(f"{total} nokta{note}", objectName="caption"))
        plot = pg.PlotWidget()
        plot.setLabel("bottom", "Nokta #")
        plot.setLabel("left", ylabel)
        plot.showGrid(x=True, y=True, alpha=0.3)
        plot.addLegend()
        colors = [col(c) for c in ("#4fa3e3", "#4fe3c1", "#f2c12e")]
        for i, (name, xs, ys) in enumerate(curves):
            color = colors[i % len(colors)]
            plot.plot(xs, ys, pen=pg.mkPen(color, width=1.5), symbol="o", symbolSize=5,
                      symbolBrush=color, symbolPen=None, name=name)
        v.addWidget(plot, 1)
        self.plan_window = dialog          # modsuz: formu değiştirip tekrar açılabilir
        dialog.show()

    def open_series_summary(self):
        try:
            folder = self.read_field("output_dir")
        except ValueError:
            folder = ""
        if not os.path.isdir(folder) and self.last_path:
            folder = os.path.dirname(self.last_path)
        self.series_window = SeriesSummary(folder, self)      # modsuz: ölçüm sürerken de açık kalabilir
        self.series_window.show()

    def queue_start(self):
        pending = [i for i in self.queue if i["status"] == "bekliyor"]
        if not pending:
            return
        problem = self.disk_problem(pending)
        if problem:
            QtWidgets.QMessageBox.warning(self, "Disk", problem)
            return
        if any(i["label"] in sweeps.KINDS for i in pending) and not self.vna_free_for("Kuyruğu başlat"):
            return
        lines = "\n".join(f"{n}. {item_text(i)}" + (f"\n     Trace'ler: {trace_text(i['cfg'])}"
                                                     if i["label"] in sweeps.KINDS else "")
                           for n, i in enumerate(pending, start=1))
        answer = QtWidgets.QMessageBox.question(
            self, "Kuyruğu başlat",
            f"{len(pending)} iş sırayla çalışacak. Bir iş hata verir ya da ABORT edilirse kuyruk durur.\n\n"
            f"{lines}{self.trace_delete_warning(pending)}{self.limit_warning(pending)}\n\nBaşlatılsın mı?")
        if answer != QtWidgets.QMessageBox.Yes:
            return
        self.queue_arm.setChecked(False)
        self.run_items(pending)

    def on_item_started(self, item, path):
        item["status"], item["path"] = "çalışıyor", path
        item["started_at"] = time.strftime("%Y-%m-%d %H:%M")
        self.current = item
        n = next(k for k, x in enumerate(self.active_items, start=1) if x is item)
        self.set_job(f"İş {n}/{len(self.active_items)}: {item['label']}")
        self.refresh_queue()
        self.run_start = time.monotonic()
        self.point_times, self.report_half, self.report_at = [], False, time.monotonic()
        if not path:                 # yardımcı adım: veri dosyası ve grafik yok
            self.progress.setRange(0, 0)       # belirsiz ilerleme (kayan çubuk)
            return
        self.progress.setRange(0, 1)
        self.plots.clear()
        self.plots.set_traces(item["cfg"].traces)
        self.progress.setValue(0)
        self.log_file = open(gecmis.side_path(path, "_log.txt"), "a", encoding="utf-8", buffering=1)

    def on_item_done(self, item, status, message):
        item["status"] = status
        self.save_result(item, status, message)
        self.current = None
        took = sweeps.format_duration(time.monotonic() - self.run_start) if self.run_start else "?"
        n = next((k for k, x in enumerate(self.active_items, start=1) if x is item), 0)
        icon = {"bitti": "✅", "hata": "❌", "abort": "■"}.get(status, "•")
        text = f"{icon} İş {n}/{len(self.active_items)} {status} ({took}): {item_text(item)}"
        if status != "bitti" and message:
            text += f"\n{message}"
        if len(self.active_items) > 1:          # tek deneyde 'hepsi bitti' mesajı yeter
            self.tg(text)
        if item["label"] in sweeps.KINDS and self.plots.points:
            self.send_plot(self.plots, [], text)
        if item["path"] and os.path.exists(item["path"]):
            self.set_last_path(item["path"])
        self.refresh_queue()
        if self.log_file is not None:
            self.log_file.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} | {status}: {message}\n")
            self.log_file.close()
            self.log_file = None

    def toggle_pause(self, on):
        if on:
            sweeps.PAUSE.set()
            self.btn_pause.setText("▶ RESUME")
            print("\n>>> PAUSE İSTENDİ: mevcut nokta bitince beklenecek.")
        else:
            sweeps.PAUSE.clear()
            self.btn_pause.setText("⏸ PAUSE")

    def abort(self):
        sweeps.STOP.set()
        print("\n>>> ABORT İSTENDİ: mevcut adım bitince güvenli kapanış başlayacak; kuyruk durur.")

    def abort_key(self):
        if self.running:
            self.abort()
        else:
            print("F12: çalışan deney yok.")

    def on_done(self, ok, message):
        keep_awake(False)
        self.worker = None
        self.vna_baseline = None       # kendi değişikliklerimiz 'biri VNA'yı aldı' sanılmasın
        self.atto_baseline, self.atto_grace = None, time.monotonic() + 10
        self.setWindowTitle(self.base_title)
        self.run_start = None
        self.btn_pause.setChecked(False)
        self.steps.set_step("", "")
        self.set_job("Boşta")
        manual, self.manual_job = self.manual_job, False
        self.progress.setRange(0, max(1, self.progress.maximum()))
        if not manual and not self.unsafe:     # deney bitti ve güvenli kapanış doğrulandı; yoksa işaret kalır:
            try:                               # sonraki açılışta güvenli kapanış önerilir
                os.remove(RUN_MARKER)
            except OSError:
                pass
        if manual and self.recovering:
            self.recovering = False
            if ok:
                try:
                    os.remove(RUN_MARKER)
                except OSError:
                    pass
                self.tg("✅ Güvenli kapanış tamam: RF OFF, bütün eksenler 0 Oe.")
                QtWidgets.QMessageBox.information(self, "Güvenli kapanış", "RF kapatıldı ve bütün eksenler 0 Oe. ✅")
                return
        if not manual:
            self.tg(("✅ " if ok else "❌ ") + message)
        self.update_buttons()
        self.refresh_rf()
        self.set_eta(message.splitlines()[0])
        if not manual:
            QtWidgets.QApplication.alert(self)      # görev çubuğunda yanıp söner
            QtWidgets.QApplication.beep()
        if manual and ok:
            print(f">>> {message}")    # başarılı manuel komut için pencere açma
            return
        if not manual:
            self.ask_notes()
        pending = sum(i["status"] == "bekliyor" for i in self.queue)
        if pending and not manual:
            message += (f"\n\nℹ Kuyrukta hâlâ bekleyen {pending} iş var (kendiliğinden başlamaz). "
                        "Başlatmak için: Kuyruk sekmesi → ARM → ▶ KUYRUĞU BAŞLAT.")
        # Bilgi penceresi: işler zaten bitti, Tamam'a basmak hiçbir şeyi bekletmez
        (QtWidgets.QMessageBox.information if ok else QtWidgets.QMessageBox.warning)(
            self, "Manuel" if manual else "Deney", message)

    def on_point(self, info):
        self.point_times.append(time.monotonic())
        self.plots.add_point(info)
        self.progress.setMaximum(info["total"])
        self.progress.setValue(info["index"])
        job = self.current["label"] if self.current else ""
        self.setWindowTitle(f"[{100 * info['index'] // info['total']}%] {job} | {self.base_title}")

    def update_eta(self):
        if not self.running or self.run_start is None:
            return
        elapsed = time.monotonic() - self.run_start
        text = f"Geçen: {sweeps.format_elapsed(elapsed)}"
        if self.plots.points:
            last = self.plots.points[-1]
            # Nokta başı süre: son 10 noktanın ortancası (başlangıçtaki sıcaklık / rampa beklemesi şişirmesin);
            # az nokta varken baştan beri ortalama. ponytail: ortanca, eksen değişimindeki uzun rampayı yok sayar.
            times = self.point_times[-11:]
            per = float(np.median(np.diff(times))) if len(times) >= 3 else elapsed / max(1, last["index"])
            remaining = per * max(0, last["total"] - last["index"])
            text = (f"Kalan ≈ {sweeps.format_duration(remaining)} (bitiş {self.clock_at(remaining)})"
                    f" | Nokta {last['index']}/{last['total']} | {text}")       # kalan önce: kırpılırsa o görünsün
            rest = [i for i in self.active_items if i["status"] == "bekliyor"]
            if rest:
                try:
                    text += f" | kuyruk bitişi ≈ {self.clock_at(remaining + sum(item_estimate(i) for i in rest))}"
                except Exception:
                    pass
            self.telegram_report(last)
        self.set_eta(text)

    @staticmethod
    def clock_at(seconds):
        """Şu andan seconds sonrası: '14:35', başka güne düşerse '25.10 02:10'."""
        at = time.localtime(time.time() + seconds)
        return time.strftime("%H:%M" if at.tm_yday == time.localtime().tm_yday else "%d.%m %H:%M", at)

    def telegram_report(self, last):
        """Deney sürerken: yarıda bir kez + her telegram_report_h saatte bir durum ve canlı grafik."""
        if not notify.TOKEN or self.manual_job or not self.current or not self.current.get("path"):
            return
        why = None
        if not self.report_half and 2 * last["index"] >= last["total"]:
            self.report_half, why = True, "%50"
        hours = self.alarm_cfg.telegram_report_h or 0
        if hours > 0 and time.monotonic() - self.report_at >= hours * 3600:
            why = why or f"{hours:g} saatlik"
        if why:
            self.report_at = time.monotonic()
            self.send_plot(self.plots, [], f"📊 Ara rapor ({why})\n{self.status_text()}"[:1000])

    def disk_problem(self, items):
        """Yer yetmeyecekse açıklama döner (tahmin x1.5 + 200 MB pay); yetiyorsa None."""
        need = {}
        for item in items:
            folder = os.path.abspath(item["cfg"].output_dir)
            try:
                size = sweeps.estimate_bytes(item["cfg"], sweeps.KINDS[item["label"]])
            except Exception:
                continue          # bozuk iş: preflight zaten durduracak
            need[folder] = need.get(folder, 0) + size
        for folder, size in need.items():
            probe = folder
            while not os.path.exists(probe) and os.path.dirname(probe) != probe:
                probe = os.path.dirname(probe)
            try:
                free = shutil.disk_usage(probe).free
            except OSError as error:
                return f"{folder}: disk okunamadı ({error})"
            if free < 1.5 * size + 200e6:
                return (f"Diskte yer yetmeyebilir:\n{folder}\n"
                        f"gereken ≈ {size / 1e9:.2f} GB, boş {free / 1e9:.2f} GB.\nYer aç ya da kayıt klasörünü değiştir.")
        return None

    def check_recovery(self):
        """Önceki oturum deney sırasında kapandıysa (çökme, elektrik, görev yöneticisi) güvenli kapanış öner."""
        if not os.path.exists(RUN_MARKER):
            return
        try:
            with open(RUN_MARKER, encoding="utf-8") as f:
                info = json.load(f)
            detail = f"Başlangıç: {info.get('started')}\nİşler:\n  " + "\n  ".join(info.get("items", []))
        except Exception:
            info, detail = {}, ""
        if bool(info.get("sim", False)) != SIM:     # simülasyon kurtarması gerçek mıknatısı sıfırlamaz
            other = "SİMÜLASYON" if info.get("sim") else "GERÇEK CİHAZ"
            QtWidgets.QMessageBox.warning(
                self, "Önceki oturum yarıda kaldı",
                f"{other} modunda bir deney yarıda kalmış.\n\nProgramı o modda açınca güvenli kapanış "
                f"önerilecek.\n\n{detail}")
            return
        box = Popup(self, "warning", "Önceki oturum yarıda kaldı",
                    "Program bir önceki sefer deney sürerken kapanmış (çökme, elektrik kesintisi, "
                    "zorla kapatma).\n\nMıknatıs hâlâ alan veriyor ve VNA RF çıkışı açık "
                    f"olabilir.\n\n{detail}", QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
        self.tg(f"⚠️ Program yeniden açıldı: önceki deney yarıda kalmıştı (çökme / elektrik?). "
                f"Mıknatıs ve RF açık olabilir; bilgisayardan güvenli kapanış onayı bekleniyor.\n{detail}")
        box.buttons.button(QtWidgets.QDialogButtonBox.Yes).setText("Bağlan + güvenli kapanış yap")
        box.buttons.button(QtWidgets.QDialogButtonBox.No).setText("Hayır, kendim kontrol edeceğim")
        if box.ask() == QtWidgets.QMessageBox.Yes:
            print(">>> Önceki oturum yarıda kalmış: bağlanılıyor, sonra RF OFF + alan 0.")
            self.recover_after_connect = True
            if self.atto is not None and self.vna is not None:
                self.recover_after_connect = False
                self.recover()
            else:
                self.connect_devices()
        else:
            print("!!! Önceki oturum yarıda kalmış; güvenli kapanış kullanıcı tarafından yapılmadı. "
                  "attoDRY ve VNA'yı kontrol et.")
            try:
                os.remove(RUN_MARKER)
            except OSError:
                pass

    def recover(self):
        def fn(cfg):
            exp = sweeps.Experiment(cfg, self.atto, self.vna)
            problems = exp.shutdown("kurtarma", finished=False, force_zero=True)     # önce RF OFF, biri diğerini engellemez
            if problems:
                raise sweeps.SafeStateError("; ".join(problems))
            self.bus.rf.emit(False)
            actual = exp.read_xyz()
            if any(abs(b) > max(10 * cfg.field_tol_oe, 5.0) for b in actual):
                raise sweeps.SafeStateError(f"Alan sıfıra inmedi: {actual} Oe")

        self.recovering = True
        self.manual("Güvenli kapanış (önceki oturum)", fn)
        if not self.running:        # manual başlatamadıysa (ör. ayar hatası)
            self.recovering = False

    def device_check(self):
        from lab.check import run_checks
        self.check_list.clear()
        self.check_summary.setText("Test sürüyor…")
        self.manual("Cihaz testi", lambda cfg: self.bus.checks.emit(run_checks(cfg, self.atto, self.vna)))

    def show_checks(self, results):
        icon = {"ok": "✅", "warn": "⚠️", "bad": "❌"}
        color = {"ok": "#d6dde6", "warn": "#f2c12e", "bad": "#ff6b6b"}
        self.check_list.clear()
        for level, name, detail in results:
            row = QtWidgets.QListWidgetItem(t(f"{icon[level]}  {name}: {detail}"))
            row.setForeground(QtGui.QColor(col(color[level])))
            self.check_list.addItem(row)
            print(f"[cihaz testi] {icon[level]} {name}: {detail}")
        bad = sum(level == "bad" for level, *_ in results)
        warn = sum(level == "warn" for level, *_ in results)
        self.check_summary.setText("Her şey yolunda ✅" if not bad and not warn else
                                   f"{bad} hata, {warn} uyarı; ayrıntılar aşağıda ({time.strftime('%H:%M:%S')})")

    # ------------------------------------------------------------------ Telegram

    def tg(self, text):
        """Bildirim (izinli bütün sohbetlere). Simülasyon mesajları ayırt edilsin."""
        notify.send(("[SİM] " if SIM else "") + text)

    def on_step(self, name, detail):
        self.last_step = (name, detail)
        self.steps.set_step(name, detail)

    @staticmethod
    def grab_png(widget):
        if widget.width() < 400:          # hiç gösterilmemiş sekme: makul bir boyutta çiz
            widget.resize(1200, 800)
        data = QtCore.QByteArray()
        buffer = QtCore.QBuffer(data)
        buffer.open(QtCore.QIODevice.WriteOnly)
        widget.grab().save(buffer, "PNG")
        buffer.close()
        return bytes(data)

    def send_plot(self, widget, chat_ids, caption):
        """chat_ids boşsa bütün izinli sohbetlere."""
        try:
            notify.send_photo(self.grab_png(widget), ("[SİM] " if SIM else "") + caption, chat_ids or None)
        except Exception as error:
            print("Grafik resmi hazırlanamadı:", error)

    def status_text(self):
        atto_ok = self.atto is not None and self.atto.connected
        lines = [f"{'🟡 SİMÜLASYON' if SIM else '🔵 GERÇEK CİHAZ'} · {time.strftime('%d.%m %H:%M:%S')}",
                 f"Bağlantı: attoDRY {'✅' if atto_ok else '❌'} · VNA {'✅' if self.vna is not None else '❌'}"
                 f" · RF {self.v_rf.text()}"]
        if atto_ok:
            lines += [f"Sample {self.v_sample.text()} K (setpoint {self.v_setpoint.text()} K)",
                      f"VTI {self.v_vti.text()} K · Mıknatıs {self.v_magnet.text()} K",
                      f"B: Bx {self.v_bx.text()} · By {self.v_by.text()} · Bz {self.v_bz.text()} Oe "
                      f"(|B| {self.v_bmag.text()})"]
        if self.running and not self.manual_job:
            name, detail = self.last_step
            lines += ["", f"▶ {self.job_label.text()}{'  ⏸ DURAKLATILDI' if self.btn_pause.isChecked() else ''}",
                      f"{name}: {detail}" if name else "", self.eta.text()]
        else:
            lines += ["", "Deney: yok (boşta)"]
        pending = sum(i["status"] == "bekliyor" for i in self.queue)
        if pending:
            lines.append(f"Kuyrukta bekleyen: {pending} iş")
        lines.append("Alarm: " + ("; ".join(sorted(self.alarms)) if self.alarms else "yok"))
        return "\n".join(line for line in lines if line is not None)

    def on_telegram(self, chat_id, command):
        print(f">>> Telegram komutu: /{command}")
        running = self.running and not self.manual_job
        if command == "durum":
            notify.reply(chat_id, self.status_text())
        elif command == "kuyruk":
            lines = [f"{n}. {STATUS_ICON.get(i['status'], '?')} {item_text(i)}" for n, i in enumerate(self.queue, 1)]
            notify.reply(chat_id, "\n".join(lines) or "Kuyruk boş.")
        elif command == "grafik":
            if self.plots.points:
                self.send_plot(self.plots, [chat_id], self.job_label.text())
            else:
                notify.reply(chat_id, "Henüz ölçüm grafiği yok.")
        elif command == "sicaklik":
            self.send_plot(self.p_hist, [chat_id], f"Sıcaklık geçmişi ({self.hist_range.currentText()})")
        elif command == "log":
            notify.reply(chat_id, "\n".join(self.log.toPlainText().splitlines()[-30:]) or "Log boş.")
        elif command == "pause":
            if running:
                self.btn_pause.setChecked(True)
                notify.reply(chat_id, "⏸ PAUSE: mevcut nokta bitince duracak. Sürdürmek için /devam")
            else:
                notify.reply(chat_id, "Çalışan deney yok.")
        elif command == "devam":
            if running and self.btn_pause.isChecked():
                self.btn_pause.setChecked(False)
                notify.reply(chat_id, "▶ Devam ediyor.")
            else:
                notify.reply(chat_id, "Duraklatılmış deney yok.")
        elif command == "abort":
            if self.running:
                self.abort()
                notify.reply(chat_id, "■ ABORT gönderildi: güvenli kapanış (alan 0, RF OFF) başlıyor. "
                                      "Bitince mesaj gelecek.")
            else:
                notify.reply(chat_id, "Çalışan deney yok.")
        elif command == "sustur":
            self.alarm_muted = True
            notify.reply(chat_id, "🔇 Alarm sesi susturuldu (yeni alarm gelene kadar).")
        else:
            notify.reply(chat_id, ("" if command == "yardim" else f"Bilinmeyen komut: /{command}\n\n") +
                         "Komutlar:\n" + "\n".join(f"/{c}: {d}" for c, d in notify.COMMANDS.items()))

    def limit_warning(self, items):
        """Mıknatıslı deneyde kullanıcı sınırı yoksa onay penceresine bilgi: donanım sınırları yine de uygulanır."""
        magnet = [i for i in items if sweeps.KINDS.get(i["label"]) in ("field", "vector", "theta_phi")]
        if SIM or not any(no_limits(i["cfg"]) for i in magnet):
            return ""
        return f"\n\nℹ {HW_LIMITS_TEXT}"

    def set_last_path(self, path):
        self.last_path = path
        for button in (self.btn_open_dir, self.btn_open_last):
            button.setEnabled(True)
        self.btn_open_dir.setToolTip(f"Son ölçümün klasörünü açar:\n{os.path.dirname(path)}")
        self.btn_open_last.setToolTip(f"Son ölçümü Veri sekmesinde açar:\n{os.path.basename(path)}")

    def open_last_folder(self):
        if self.last_path:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(os.path.dirname(self.last_path)))

    def open_last_in_viewer(self):
        if self.last_path:
            self.main_tabs.setCurrentWidget(self.viewer)
            self.viewer.open(self.last_path)

    def refresh_presets(self, select=""):
        names = sorted(f[:-5] for f in os.listdir(PRESET_DIR) if f.endswith(".json")) if os.path.isdir(PRESET_DIR) else []
        self.presets.clear()
        self.presets.addItem(t("(seç)" if names else "(henüz yok)"))
        self.presets.addItems(names)
        if select in names:
            self.presets.setCurrentText(select)

    def load_preset(self, index):
        if index <= 0:
            return
        path = os.path.join(PRESET_DIR, self.presets.currentText() + ".json")
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Hazır ayar", f"Okunamadı:\n{path}\n{error}")
            return
        kind = data.pop("_kind", None)
        if kind in sweeps.KINDS:
            self.kind.setCurrentText(kind)
        keep = {name: self.read_field(name) for name in SAMPLE_FIELDS}    # numune bilgisi korunur
        self.set_config(Config.from_dict({**data, **keep}))
        print(f">>> Hazır ayar yüklendi: {self.presets.currentText()}")

    def save_preset(self):
        try:
            cfg = self.get_config()
        except ValueError as error:
            QtWidgets.QMessageBox.warning(self, "Ayar hatası", str(error))
            return
        name, ok = QtWidgets.QInputDialog.getText(self, "Hazır ayar kaydet", "Ad (ör. 12 GHz standart):")
        name = sweeps.safe_name(name) if ok else ""
        if not name:
            return
        path = os.path.join(PRESET_DIR, name + ".json")
        if os.path.exists(path) and QtWidgets.QMessageBox.question(
                self, "Hazır ayar", f"'{name}' zaten var. Üzerine yazılsın mı?") != QtWidgets.QMessageBox.Yes:
            return
        data = {k: v for k, v in vars(cfg).items() if k not in SAMPLE_FIELDS}
        data["data_file"] = ""                 # elle dosya adı her seferinde çakışırdı
        data["_kind"] = self.kind.currentText()
        try:
            os.makedirs(PRESET_DIR, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except OSError as error:
            QtWidgets.QMessageBox.warning(self, "Hazır ayar", f"Yazılamadı:\n{path}\n{error}")
            return
        self.refresh_presets(select=name)

    def delete_preset(self):
        if self.presets.currentIndex() <= 0:
            return
        name = self.presets.currentText()
        if QtWidgets.QMessageBox.question(self, "Hazır ayar", f"'{name}' silinsin mi?") == QtWidgets.QMessageBox.Yes:
            try:
                os.remove(os.path.join(PRESET_DIR, name + ".json"))
            except OSError as error:
                QtWidgets.QMessageBox.warning(self, "Hazır ayar", f"Silinemedi:\n{error}")
            self.refresh_presets()

    # ------------------------------------------------------------------ log / kapanış

    def append_log(self, text):
        if self.log_file is not None:
            self.log_file.write(text)
        cursor = self.log.textCursor()
        cursor.movePosition(QtGui.QTextCursor.End)
        cursor.insertText(text)
        self.log.setTextCursor(cursor)
        self.log.ensureCursorVisible()

    def closeEvent(self, event):
        if self.running:
            QtWidgets.QMessageBox.warning(self, "Deney çalışıyor", "Önce ABORT et ve güvenli kapanışın bitmesini bekle.")
            event.ignore()
            return
        if (self.vna is not None or self.atto is not None) and not self.disconnect_devices():
            event.ignore()               # RF OFF doğrulanamadı ve kullanıcı "bırakma" dedi
            return
        self.settings.setValue("geometry", self.saveGeometry())   # pencere boyutu ve konumu
        self.bot.stop.set()
        sys.stdout = sys.__stdout__
        sys.stderr = sys.stderr.original
        event.accept()


def main():
    if sys.__stdout__ is not None:
        sys.__stdout__.reconfigure(errors="replace")   # Windows konsolu ✅ basamıyor
        sys.__stderr__.reconfigure(errors="replace")
    QtCore.QLocale.setDefault(QtCore.QLocale.c())     # Türkçe Windows'ta da '.' ondalık (giriş pencereleri dahil)
    # Açılış takılırsa (pencere hiç gelmezse) 40 s sonra bütün thread'lerin nerede beklediği log'a dökülür
    try:
        faulthandler.dump_traceback_later(40, exit=False, file=STARTUP_LOG)
    except Exception:          # gerçek dosyası olmayan stderr (bazı IDE'ler)
        pass
    startup(f"python {sys.version.split()[0]} | {sys.executable} | Qt {QtCore.qVersion()}")
    app = QtWidgets.QApplication(sys.argv)
    install_popups()
    theme =QtCore.QSettings(os.path.join(HERE, "pencere.ini"), QtCore.QSettings.IniFormat).value("tema", "Sistem")
    if theme == "Sistem":
        theme = "Açık" if app.styleHints().colorScheme() == Qt.ColorScheme.Light else "Koyu"
    tema.use(theme)
    ceviri.use(ceviri.NAMES.get(QtCore.QSettings(os.path.join(HERE, "pencere.ini"), QtCore.QSettings.IniFormat)
                                .value("dil", "English"), "en"))
    if ceviri.LANG == "en":
        install_translation(app)
    else:          # Qt'nin kendi yazıları (Yes/No/Cancel → Evet/Hayır/İptal); dosya yoksa İngilizce kalır
        app.qt_tr = QtCore.QTranslator()
        if app.qt_tr.load("qtbase_tr", QtCore.QLibraryInfo.path(QtCore.QLibraryInfo.LibraryPath.TranslationsPath)):
            app.installTranslator(app.qt_tr)
    if tema.current == "Açık":
        pg.setConfigOptions(background="w", foreground="#333333")     # grafikler pencere açılmadan ayarlanmalı
    arrows = tema.arrows()
    app.setStyleSheet(re.sub(r"@(\w+)", lambda m: arrows[m.group(1)], css(STYLE)))
    app.no_wheel = NoWheel(app)
    app.installEventFilter(app.no_wheel)
    # İki kez çift tıklanırsa iki GUI aynı mıknatısa/VNA'ya komut göndermesin.
    lock = QtCore.QLockFile(os.path.join(HERE, "gui.lock"))
    lock.setStaleLockTime(0)       # sadece PID'e bak (çökmüş kopyanın kilidi otomatik kalkar), yaşa bakma
    if not lock.tryLock(200):
        try:
            pid = lock.getLockInfo()[0]          # (pid, bilgisayar, program)
            owner = f"\n\nAçık kopya: süreç no {pid} (Görev Yöneticisi → Ayrıntılar → pythonw.exe / python.exe)."
        except Exception:
            owner = ""
        QtWidgets.QMessageBox.warning(None, "Zaten açık",
                                      "Lab Otomasyon programı zaten açık (görev çubuğuna bak).\n"
                                      "Aynı cihazları iki program birden kontrol edemez.\n\n"
                                      "Az önce çift tıkladıysan ilk kopya hâlâ açılıyordur: birkaç saniye bekle, "
                                      "tekrar tıklama. İlk açılış (özellikle yeni kurulumdan sonra) 10–20 saniye "
                                      "sürebilir." + owner)
        startup(f"zaten açık (kilit sahibi süreç {lock.getLockInfo()[0]}), çıkılıyor")
        faulthandler.cancel_dump_traceback_later()
        return
    startup(f"kilit alındı (süreç {os.getpid()}), ana pencere kuruluyor")
    window = MainWindow()
    startup("ana pencere kuruldu, gösteriliyor")
    window.show()
    show_on_screen(app, window)
    QtCore.QTimer.singleShot(0, faulthandler.cancel_dump_traceback_later)    # olay döngüsü başladı: açılış bitti
    sys.exit(app.exec())


def show_on_screen(app, window):
    """Pencere hiçbir ekranda değilse (ör. eskiden ikinci monitördeydi) ana ekranın ortasına al;
    ekrandan büyükse tam ekran aç; öne getir. Sonucu açılış log'una yaz."""
    screens = [screen.availableGeometry() for screen in app.screens()]
    primary = app.primaryScreen().availableGeometry()
    frame = window.frameGeometry()
    if window.width() > primary.width() or window.height() > primary.height():
        window.showMaximized()
    elif not any(area.intersects(frame) for area in screens):
        frame.moveCenter(primary.center())
        window.move(frame.topLeft())
    window.raise_()
    window.activateWindow()
    g = window.frameGeometry()
    startup(f"pencere gösterildi: {g.x()},{g.y()} {g.width()}x{g.height()} görünür={window.isVisible()} "
            f"büyütülmüş={window.isMaximized()} | ekranlar: "
            + ", ".join(f"{a.x()},{a.y()} {a.width()}x{a.height()}" for a in screens))


if __name__ == "__main__":
    main()
