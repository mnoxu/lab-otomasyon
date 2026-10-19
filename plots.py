# Grafik bileşenleri: canlı ekran ve veri görüntüleyici aynı SweepPlots'u kullanır.
# Bir "nokta" = {"index", "total", "x", "x_label", "freq_hz", "data": {trace: dizi | {"real","imag"}}}

import os
import json

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets
from PySide6.QtCore import Qt

from lab.analysis import (default_x, find_resonance, find_series, read_txt, series_curves,
                          split_points, write_series_csv)
from lab.vna import TRACE_DEFINITIONS, TRACE_FORMAT_INFO

RECENT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "son_dosyalar.json")

RES_Y = {"f_res (GHz)": ("f0", 1e-9), "FWHM (MHz)": ("fwhm", 1e-6), "Q": ("q", 1.0)}


def trace_format(name):
    return TRACE_DEFINITIONS[name][1] if name in TRACE_DEFINITIONS else ""


def display_values(values):
    return np.hypot(values["real"], values["imag"]) if isinstance(values, dict) else values


class SweepPlots(QtWidgets.QWidget):
    """Trace (+ imleç, rezonans işareti), harita ve rezonans takibi."""

    def __init__(self, live=True):
        super().__init__()
        self.points = []
        self.selected = None           # None = son nokta; görüntüleyicide kaydırıcı seçer
        self.res_cache = {}

        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(QtWidgets.QLabel("Trace:"))
        self.trace_combo = QtWidgets.QComboBox()
        self.trace_combo.setMinimumContentsLength(14)
        self.trace_combo.currentTextChanged.connect(self.redraw)
        top.addWidget(self.trace_combo)
        top.addSpacing(12)
        top.addWidget(QtWidgets.QLabel("Rezonans:"))
        self.res_mode = QtWidgets.QComboBox()
        self.res_mode.addItems(["auto", "dip", "peak", "kapalı"])
        self.res_mode.currentTextChanged.connect(self.redraw)
        top.addWidget(self.res_mode)
        self.res_y = QtWidgets.QComboBox()
        self.res_y.addItems(list(RES_Y))
        self.res_y.currentTextChanged.connect(self.redraw)
        top.addWidget(self.res_y)
        export = QtWidgets.QPushButton("Rezonans → CSV")
        export.clicked.connect(self.export_resonances)
        top.addWidget(export)
        top.addStretch(1)
        if live:
            clear = QtWidgets.QPushButton("Grafikleri temizle")
            clear.clicked.connect(self.clear)
            top.addWidget(clear)
        v.addLayout(top)
        self.readout = QtWidgets.QLabel("", objectName="caption")
        v.addWidget(self.readout)

        self.p_trace = pg.PlotWidget(title="Trace")
        self.p_trace.setLabel("bottom", "f (GHz)")
        self.p_trace.showGrid(x=True, y=True, alpha=0.2)
        self.cursor = pg.InfiniteLine(angle=90, movable=True, pen=pg.mkPen("#f2c12e", width=1),
                                      label="{value:.6f} GHz", labelOpts={"position": 0.95, "color": "#f2c12e"})
        self.cursor.sigPositionChanged.connect(self.update_readout)
        self.res_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#ff6bd6", style=Qt.DashLine))

        self.p_map = pg.PlotWidget(title="Harita")
        self.p_map.setLabel("left", "f (GHz)")
        self.img = pg.ImageItem()
        self.p_map.addItem(self.img)
        self.cbar = pg.ColorBarItem(colorMap=pg.colormap.get("viridis"), interactive=False)
        self.cbar.setImageItem(self.img, insert_in=self.p_map.getPlotItem())
        self.map_res = pg.PlotDataItem(pen=None, symbol="o", symbolSize=4, symbolBrush="#ff6bd6")
        self.p_map.addItem(self.map_res)

        self.p_res = pg.PlotWidget(title="Rezonans takibi")
        self.p_res.showGrid(x=True, y=True, alpha=0.2)
        self.c_res = self.p_res.plot(pen=pg.mkPen("#ff6bd6", width=2), symbol="o", symbolSize=6,
                                     symbolBrush="#ff6bd6")

        bottom = QtWidgets.QSplitter(Qt.Horizontal)
        bottom.addWidget(self.p_map)
        bottom.addWidget(self.p_res)
        bottom.setSizes([600, 400])
        self.split = QtWidgets.QSplitter(Qt.Vertical)
        self.split.addWidget(self.p_trace)
        self.split.addWidget(bottom)
        self.split.setSizes([400, 400])
        v.addWidget(self.split, 1)

    # ---------------- veri ----------------

    def set_traces(self, names):
        current = self.trace_combo.currentText()
        self.trace_combo.blockSignals(True)
        self.trace_combo.clear()
        self.trace_combo.addItems(names)
        if current in names:
            self.trace_combo.setCurrentText(current)
        self.trace_combo.blockSignals(False)

    def clear(self):
        self.points, self.res_cache, self.selected = [], {}, None
        self.p_trace.clear()
        self.img.clear()
        self.map_res.setData([], [])
        self.c_res.setData([], [])
        self.readout.setText("")

    def set_points(self, points):
        self.clear()
        self.points = list(points)
        if self.points:
            self.set_traces(list(self.points[0]["data"]))
        self.redraw()

    def add_point(self, info):
        if not self.points or list(info["data"]) != [self.trace_combo.itemText(i)
                                                     for i in range(self.trace_combo.count())]:
            self.set_traces(list(info["data"]))
        self.points.append(info)
        self.redraw()

    def resonance(self, i, name):
        mode = self.res_mode.currentText()
        key = (i, name, mode)
        if key not in self.res_cache:
            p = self.points[i]
            try:
                self.res_cache[key] = find_resonance(p["freq_hz"], p["data"][name], trace_format(name), mode)
            except Exception:
                self.res_cache[key] = None
        return self.res_cache[key]

    def resonance_table(self, name):
        rows = []
        for i, p in enumerate(self.points):
            r = self.resonance(i, name)
            if r is not None:
                rows.append((p["x"], r["f0"], r["fwhm"], r["q"], r["depth"]))
        return np.array(rows).reshape(-1, 5)

    # ---------------- çizim ----------------

    def current_point(self):
        if not self.points:
            return None
        i = len(self.points) - 1 if self.selected is None else min(self.selected, len(self.points) - 1)
        return i, self.points[i]

    def redraw(self):
        name = self.trace_combo.currentText()
        if not self.points or not name:
            return
        fmt = trace_format(name)
        unit = TRACE_FORMAT_INFO.get(fmt, {}).get("unit", "") if fmt != "POL" else "|S|"
        i_sel, sel = self.current_point()

        # Trace: seçili nokta parlak, önceki 5 nokta soluk iz
        self.p_trace.clear()
        for age in range(5, 0, -1):
            if i_sel - age >= 0:
                p = self.points[i_sel - age]
                self.p_trace.plot(p["freq_hz"] / 1e9, display_values(p["data"][name]),
                                  pen=pg.mkPen((79, 227, 193, 140 - 25 * age)))
        self.p_trace.plot(sel["freq_hz"] / 1e9, display_values(sel["data"][name]), pen=pg.mkPen("#4fe3c1", width=2))
        f = sel["freq_hz"] / 1e9
        if not (f[0] <= self.cursor.value() <= f[-1]):
            self.cursor.setValue(float((f[0] + f[-1]) / 2))
        self.p_trace.addItem(self.cursor)
        self.p_trace.setTitle(f"{name} — {sel['x_label']} = {sel['x']:.4g}  (nokta {sel['index']}/{sel['total']})")
        self.p_trace.setLabel("left", unit)

        # Harita
        img = np.array([display_values(p["data"][name]) for p in self.points])
        xs = np.array([p["x"] for p in self.points], dtype=float)
        order = np.argsort(xs, kind="stable")
        sx = xs[order]
        monotonic = len(xs) > 1 and np.all(np.diff(sx) > 0)     # sırasız da olabilir (adaptive ince noktalar)
        if monotonic:
            img = img[order]
            steps = np.diff(sx)
            dx = steps.min()
            if not np.allclose(steps, dx, rtol=1e-3):         # düzensiz aralık: en yakın ölçümle düzgün ızgara
                n = min(int(round((sx[-1] - sx[0]) / dx)) + 1, 2000)
                grid = np.linspace(sx[0], sx[-1], n)
                img = img[np.abs(sx[None, :] - grid[:, None]).argmin(axis=1)]
                dx = (sx[-1] - sx[0]) / (n - 1)
            rect = QtCore.QRectF(sx[0] - dx / 2, f[0], sx[-1] - sx[0] + dx, f[-1] - f[0])
            map_x = xs
            self.p_map.setLabel("bottom", sel["x_label"])
        else:
            rect = QtCore.QRectF(0.5, f[0], len(xs), f[-1] - f[0])
            map_x = np.arange(1, len(xs) + 1, dtype=float)
            self.p_map.setLabel("bottom", f"nokta # ({sel['x_label']} monoton değil)")
        self.img.setImage(img, autoLevels=False)
        self.img.setRect(rect)
        finite = img[np.isfinite(img)]
        if finite.size:
            self.cbar.setLevels((float(finite.min()), float(finite.max())))
        self.p_map.setTitle(f"Harita — {name} ({unit})")

        # Rezonans
        if self.res_mode.currentText() == "kapalı":
            self.map_res.setData([], [])
            self.c_res.setData([], [])
            self.update_readout()
            return
        found = [(k, self.resonance(k, name)) for k in range(len(self.points))]
        found = sorted(((k, r) for k, r in found if r is not None), key=lambda kr: map_x[kr[0]])
        key, scale = RES_Y[self.res_y.currentText()]
        self.map_res.setData([map_x[k] for k, _ in found], [r["f0"] / 1e9 for _, r in found])
        self.c_res.setData([map_x[k] for k, _ in found], [r[key] * scale for _, r in found])
        self.p_res.setLabel("bottom", self.p_map.getPlotItem().getAxis("bottom").labelText)
        self.p_res.setLabel("left", self.res_y.currentText())
        r = self.resonance(i_sel, name)
        if r is not None:
            self.res_line.setValue(r["f0"] / 1e9)
            self.p_trace.addItem(self.res_line)
        self.update_readout()

    def update_readout(self):
        name = self.trace_combo.currentText()
        if not self.points or not name:
            return
        i_sel, sel = self.current_point()
        f = sel["freq_hz"] / 1e9
        y = display_values(sel["data"][name])
        fc = self.cursor.value()
        text = f"İmleç: {fc:.6f} GHz → {np.interp(fc, f, y):.6g}"
        r = self.resonance(i_sel, name) if self.res_mode.currentText() != "kapalı" else None
        if r is not None:
            text += (f"   |   Rezonans ({r['kind']}): f₀ = {r['f0'] / 1e9:.6f} GHz, "
                     f"FWHM = {r['fwhm'] / 1e6:.3f} MHz, Q = {r['q']:.0f}")
        self.readout.setText(text)

    def export_resonances(self):
        name = self.trace_combo.currentText()
        if not self.points or not name:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Rezonansları kaydet", "", "CSV (*.csv)")
        if not path:
            return
        table = self.resonance_table(name)
        x_label = self.points[-1]["x_label"]
        np.savetxt(path, table, delimiter=",", fmt="%.10g",
                   header=f"{x_label},f0_Hz,FWHM_Hz,Q,depth  # trace={name}, mode={self.res_mode.currentText()}",
                   comments="")


# ------------------------------------------------------------------
# Veri görüntüleyici
# ------------------------------------------------------------------

class Viewer(QtWidgets.QMainWindow):

    def __init__(self, start_dir=""):
        super().__init__()
        self.setWindowTitle("Veri görüntüleyici")
        self.resize(1300, 850)
        self.start_dir = start_dir
        self.raw = []          # [(sabit_değerler, freq, traces)]

        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        bar = QtWidgets.QHBoxLayout()
        open_btn = QtWidgets.QPushButton("TXT aç…")
        open_btn.clicked.connect(self.open_dialog)
        recent_btn = QtWidgets.QToolButton(text="Son dosyalar ▾", popupMode=QtWidgets.QToolButton.InstantPopup)
        self.recent_menu = QtWidgets.QMenu(recent_btn)
        self.recent_menu.aboutToShow.connect(self.fill_recent)
        recent_btn.setMenu(self.recent_menu)
        self.file_label = QtWidgets.QLabel("Dosya yok", objectName="caption")
        self.x_combo = QtWidgets.QComboBox()
        self.x_combo.currentTextChanged.connect(self.rebuild)
        self.slider = QtWidgets.QSlider(Qt.Horizontal)
        self.slider.valueChanged.connect(self.select_point)
        self.slider_label = QtWidgets.QLabel("", objectName="caption")
        bar.addWidget(open_btn)
        bar.addWidget(recent_btn)
        bar.addWidget(self.file_label, 1)
        bar.addWidget(QtWidgets.QLabel("x ekseni:"))
        bar.addWidget(self.x_combo)
        v.addLayout(bar)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Nokta:"))
        row.addWidget(self.slider, 1)
        row.addWidget(self.slider_label)
        v.addLayout(row)
        self.plots = SweepPlots(live=False)
        v.addWidget(self.plots, 1)
        self.config_text = QtWidgets.QPlainTextEdit(readOnly=True)
        self.config_text.setMaximumHeight(110)
        v.addWidget(self.config_text)
        self.setCentralWidget(w)

    def open_dialog(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Ölçüm dosyası aç", self.start_dir, "TXT (*.txt)")
        if path:
            self.open(path)

    def fill_recent(self):
        self.recent_menu.clear()
        paths = [p for p in recent() if os.path.exists(p)]
        for path in paths:
            self.recent_menu.addAction(path, lambda p=path: self.open(p))
        if not paths:
            self.recent_menu.addAction("(henüz yok)").setEnabled(False)

    def open(self, path):
        try:
            header, data = read_txt(path)
            fixed, _, self.raw = split_points(header, data)
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Açılamadı", f"{path}\n{error}")
            return
        self.start_dir = os.path.dirname(path)
        remember(path)
        self.file_label.setText(f"{path}   ({len(self.raw)} nokta, {len(data)} satır)")
        sidecar = os.path.splitext(path)[0] + "_config.json"
        self.config_text.setPlainText(open(sidecar, encoding="utf-8").read() if os.path.exists(sidecar)
                                      else "(_config.json yok)")
        spread = {c: float(np.ptp([p[0][c] for p in self.raw])) if self.raw else 0.0 for c in fixed}
        default = default_x(fixed, spread)
        self.x_combo.blockSignals(True)
        self.x_combo.clear()
        self.x_combo.addItems(fixed + ["nokta #"])
        self.x_combo.setCurrentText(default)
        self.x_combo.blockSignals(False)
        self.rebuild()

    def rebuild(self):
        x_col = self.x_combo.currentText()
        points = [{"index": i, "total": len(self.raw),
                   "x": float(i) if x_col == "nokta #" else values[x_col], "x_label": x_col,
                   "freq_hz": freq, "data": traces}
                  for i, (values, freq, traces) in enumerate(self.raw, start=1)]
        self.plots.set_points(points)
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, len(points) - 1))
        self.slider.setValue(max(0, len(points) - 1))
        self.slider.blockSignals(False)
        self.select_point(self.slider.value())

    def select_point(self, i):
        if not self.plots.points:
            return
        self.plots.selected = i
        p = self.plots.points[i]
        self.slider_label.setText(f"{i + 1}/{len(self.plots.points)} | {p['x_label']} = {p['x']:.6g}")
        self.plots.redraw()


def recent():
    try:
        with open(RECENT_FILE, encoding="utf-8") as f:
            return [p for p in json.load(f) if isinstance(p, str)]
    except Exception:
        return []


def remember(path, keep=15):
    """Görüntüleyicide açılan dosyayı listenin başına koyar (son 15)."""
    path = os.path.abspath(path)
    paths = [path] + [p for p in recent() if p != path]
    try:
        with open(RECENT_FILE, "w", encoding="utf-8") as f:
            json.dump(paths[:keep], f, indent=1, ensure_ascii=False)
    except Exception as error:
        print("son_dosyalar.json yazılamadı:", error)


# ------------------------------------------------------------------
# Seri özeti
# ------------------------------------------------------------------

class SeriesSummary(QtWidgets.QDialog):
    """'Seri üret' ile ölçülmüş dosyaların rezonanslarını tek grafikte üst üste çizer (her iş bir eğri)."""
    Y = {"f_res (GHz)": ("f0", 1e-9), "FWHM (MHz)": ("fwhm", 1e-6), "Q": ("q", 1.0)}

    def __init__(self, folder, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Seri özeti")
        self.resize(1100, 700)
        self.folder, self.series, self.curves = folder, {}, []
        v = QtWidgets.QVBoxLayout(self)
        bar = QtWidgets.QHBoxLayout()
        pick = QtWidgets.QPushButton("Klasör…")
        pick.clicked.connect(self.pick_folder)
        self.folder_label = QtWidgets.QLabel("", objectName="caption")
        self.series_combo = QtWidgets.QComboBox()
        self.series_combo.setMinimumContentsLength(18)
        self.trace_combo = QtWidgets.QComboBox()
        self.mode_combo = QtWidgets.QComboBox()
        self.mode_combo.addItems(["auto", "dip", "peak"])
        self.y_combo = QtWidgets.QComboBox()
        self.y_combo.addItems(list(self.Y))
        export = QtWidgets.QPushButton("CSV kaydet…")
        export.clicked.connect(self.export)
        refresh = QtWidgets.QPushButton("↻ Yenile")
        refresh.setToolTip("Klasörü yeniden tarar (ölçüm sürerken yeni biten işler için).")
        refresh.clicked.connect(self.scan)
        for widget in (pick, refresh, self.folder_label, QtWidgets.QLabel("Seri:"), self.series_combo,
                       QtWidgets.QLabel("Trace:"), self.trace_combo, QtWidgets.QLabel("Rezonans:"),
                       self.mode_combo, self.y_combo, export):
            bar.addWidget(widget)
        bar.insertStretch(3, 1)
        v.addLayout(bar)
        self.plot = pg.PlotWidget()
        self.plot.showGrid(x=True, y=True, alpha=0.2)
        self.plot.addLegend(offset=(10, 10))
        v.addWidget(self.plot, 1)
        self.info = QtWidgets.QLabel("", objectName="caption")
        self.info.setWordWrap(True)
        v.addWidget(self.info)
        self.series_combo.currentTextChanged.connect(lambda *_: self.compute(keep_trace=False))
        self.trace_combo.currentTextChanged.connect(lambda *_: self.compute(keep_trace=True))
        self.mode_combo.currentTextChanged.connect(lambda *_: self.compute(keep_trace=True))
        self.y_combo.currentTextChanged.connect(self.draw)
        self.scan()

    def pick_folder(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Ölçüm klasörü", self.folder)
        if folder:
            self.folder = folder
            self.scan()

    def scan(self):
        current = self.series_combo.currentText()
        self.series = find_series(self.folder)
        self.folder_label.setText(self.folder)
        self.series_combo.blockSignals(True)
        self.series_combo.clear()
        # En yeni seri üstte (dosyaların değişme zamanına göre)
        names = sorted(self.series, key=lambda s: max(os.path.getmtime(p) for _, p, _ in self.series[s]), reverse=True)
        self.series_combo.addItems(names)
        if current in names:
            self.series_combo.setCurrentText(current)
        self.series_combo.blockSignals(False)
        if not names:
            self.curves = []
            self.plot.clear()
            self.info.setText("Bu klasörde seri ölçümü yok. Seriler Deney sekmesindeki 'Seri üret…' ile oluşturulur.")
            return
        self.compute(keep_trace=bool(current) and current == self.series_combo.currentText())

    def compute(self, keep_trace):
        entries = self.series.get(self.series_combo.currentText(), [])
        trace = self.trace_combo.currentText() if keep_trace else None
        self.curves = series_curves(entries, trace, self.mode_combo.currentText())
        good = [c for c in self.curves if "error" not in c]
        if not keep_trace and good:
            names = sorted({c["trace"] for c in good})
            self.trace_combo.blockSignals(True)
            self.trace_combo.clear()
            self.trace_combo.addItems(names)
            self.trace_combo.setCurrentText(good[0]["trace"])
            self.trace_combo.blockSignals(False)
        self.draw()

    def draw(self):
        self.plot.clear()
        key, scale = self.Y[self.y_combo.currentText()]
        good = [c for c in self.curves if "error" not in c]
        for k, c in enumerate(good):
            color = pg.intColor(k, hues=max(len(good), 1), sat=200)
            self.plot.plot(c["x"], c[key] * scale, pen=pg.mkPen(color, width=2), symbol="o", symbolSize=5,
                           symbolBrush=color, name=f"{c['index']}. {c['label']}")
        if good:
            self.plot.setLabel("bottom", good[0]["x_label"])
        self.plot.setLabel("left", self.y_combo.currentText())
        self.plot.setTitle(f"{self.series_combo.currentText()} — {len(good)} ölçüm")
        bad = [c for c in self.curves if "error" in c]
        empty = [c for c in good if not len(c["x"])]
        notes = [f"{c['index']}. {os.path.basename(c['path'])}: {c['error']}" for c in bad]
        notes += [f"{c['index']}. {c['label']}: rezonans bulunamadı" for c in empty]
        self.info.setText("Her eğri serideki bir ölçüm; x = o ölçümün kendi tarama değişkeni."
                          + ("\n⚠ " + "\n⚠ ".join(notes) if notes else ""))

    def export(self):
        if not any("error" not in c for c in self.curves):
            return
        default = os.path.join(self.folder, f"{self.series_combo.currentText()}_ozet.csv")
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Seri özeti kaydet", default, "CSV (*.csv)")
        if path:
            try:
                write_series_csv(path, self.curves)
            except OSError as error:
                QtWidgets.QMessageBox.warning(self, "Kaydedilemedi", str(error))
