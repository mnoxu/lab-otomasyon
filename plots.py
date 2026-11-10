# Grafik bileşenleri: canlı ekran ve veri görüntüleyici aynı SweepPlots'u kullanır.
# Bir "nokta" = {"index", "total", "x", "x_label", "freq_hz", "data": {trace: dizi | {"real","imag"}}}

import os
import re
import json

import numpy as np
import pyqtgraph as pg
import pyqtgraph.exporters
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt

from lab.analysis import (BACKGROUNDS, default_x, find_resonance, find_series, line_slice, map_grid, read_txt,
                          series_curves, signal_to_display, split_points, subtract_background, uniform_axis,
                          write_series_csv)
from lab.vna import TRACE_DEFINITIONS, TRACE_FORMAT_INFO
from lab import gecmis
from lab.config import label as nice
from lab.tema import col
from lab.ceviri import t

RECENT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "son_dosyalar.json")

RES_Y = {"f_res (GHz)": ("f0", 1e-9), "FWHM (MHz)": ("fwhm", 1e-6), "Q": ("q", 1.0)}


def fill_combo(combo, values):
    """Ekranda çevrilmiş yazı, kodda Türkçe değer (currentData)."""
    for value in values:
        combo.addItem(t(value), value)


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
        v.setContentsMargins(*((9, 6, 9, 0) if live else (0, 0, 0, 0)))     # Veri sekmesinde kenarı Viewer verir
        self.empty_text = ("Henüz veri yok: ölçüm başlayınca grafikler burada çizilir." if live else
                           "Dosya yok: 'TXT aç…' ya da 'Son dosyalar' ile bir ölçüm aç.")
        top = QtWidgets.QHBoxLayout()
        top.addWidget(QtWidgets.QLabel("Trace:"))
        self.trace_combo = QtWidgets.QComboBox()
        self.trace_combo.setMinimumContentsLength(14)
        self.trace_combo.currentTextChanged.connect(self.redraw)
        top.addWidget(self.trace_combo)
        top.addSpacing(12)
        top.addWidget(QtWidgets.QLabel("Rezonans:"))
        self.res_mode = QtWidgets.QComboBox()
        fill_combo(self.res_mode, ["auto", "dip", "peak", "kapalı"])
        self.res_mode.currentTextChanged.connect(self.redraw)
        top.addWidget(self.res_mode)
        self.res_fit = QtWidgets.QCheckBox("Lorentz fit")
        self.res_fit.setToolTip("Yarı yükseklik yerine Lorentz eğrisi oturtur (doğrusal arka planla): eğimli arka planda ve "
                                "gürültüde f₀, FWHM ve Q daha doğru çıkar. Oturan eğri trace'in üstüne kesikli çizilir. "
                                "Oturmazsa yarı yükseklik sonucu kalır.")
        self.res_fit.toggled.connect(self.redraw)
        top.addWidget(self.res_fit)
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
        self.readout.setText(self.empty_text)
        v.addWidget(self.readout)

        self.p_trace = pg.PlotWidget(title="Trace")
        self.p_trace.setLabel("bottom", "f (GHz)")
        self.p_trace.showGrid(x=True, y=True, alpha=0.2)
        self.cursor = pg.InfiniteLine(angle=90, movable=True, pen=pg.mkPen(col("#f2c12e"), width=1),
                                      label="{value:.6f} GHz", labelOpts={"position": 0.95, "color": col("#f2c12e")})
        self.cursor.sigPositionChanged.connect(self.update_readout)
        self.res_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen(col("#ff6bd6"), style=Qt.DashLine))

        self.p_map = pg.PlotWidget(title="Harita")
        self.p_map.setLabel("left", "f (GHz)")
        self.p_map.getAxis("left").enableAutoSIPrefix(False)     # boşken "(x0.001)" yazmasın; birim zaten GHz
        self.img = pg.ImageItem()
        self.p_map.addItem(self.img)
        self.cbar = pg.ColorBarItem(colorMap=pg.colormap.get("viridis"), interactive=False)
        self.cbar.setImageItem(self.img, insert_in=self.p_map.getPlotItem())
        self.map_res = pg.PlotDataItem(pen=None, symbol="o", symbolSize=4, symbolBrush=col("#ff6bd6"))
        self.p_map.addItem(self.map_res)

        self.p_res = pg.PlotWidget(title="Rezonans takibi")
        self.p_res.showGrid(x=True, y=True, alpha=0.2)
        self.c_res = self.p_res.plot(pen=pg.mkPen(col("#ff6bd6"), width=2), symbol="o", symbolSize=6,
                                     symbolBrush=col("#ff6bd6"))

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
        self.readout.setText(self.empty_text)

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
        mode, fit = self.res_mode.currentData(), self.res_fit.isChecked()
        key = (i, name, mode, fit)
        if key not in self.res_cache:
            p = self.points[i]
            try:
                self.res_cache[key] = find_resonance(p["freq_hz"], p["data"][name], trace_format(name), mode, fit)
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
                                  pen=pg.mkPen((*pg.mkColor(col("#4fe3c1")).getRgb()[:3], 140 - 25 * age)))
        self.p_trace.plot(sel["freq_hz"] / 1e9, display_values(sel["data"][name]), pen=pg.mkPen(col("#4fe3c1"), width=2))
        f = sel["freq_hz"] / 1e9
        if not (f[0] <= self.cursor.value() <= f[-1]):
            self.cursor.setValue(float((f[0] + f[-1]) / 2))
        self.p_trace.addItem(self.cursor)
        self.p_trace.setTitle(f"{name} | {sel['x_label']} = {sel['x']:.4g}  (nokta {sel['index']}/{sel['total']})")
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
        self.p_map.setTitle(f"Harita: {name} ({unit})")

        # Rezonans
        if self.res_mode.currentData() == "kapalı":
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
            if r.get("fit"):                # oturan Lorentz: göz kontrolü için trace'in üstüne
                self.p_trace.plot(r["fit_f"] / 1e9, signal_to_display(r["fit_model"], fmt),
                                  pen=pg.mkPen(col("#ff6bd6"), width=1.5, style=Qt.DashLine))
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
        r = self.resonance(i_sel, name) if self.res_mode.currentData() != "kapalı" else None
        if r is not None:
            how = (", Lorentz fit" if r.get("fit") else
                   ", " + t("fit oturmadı: yarı yükseklik") if self.res_fit.isChecked() else "")
            text += (f"   |   Rezonans ({r['kind']}{how}): f₀ = {r['f0'] / 1e9:.6f} GHz, "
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
                   header=f"{x_label},f0_Hz,FWHM_Hz,Q,depth  # trace={name}, mode={self.res_mode.currentData()}, "
                          f"lorentz_fit={self.res_fit.isChecked()}",
                   comments="")


# ------------------------------------------------------------------
# Serbest grafik: dosyanın kolonlarından eksen seçilerek çizilir
# ------------------------------------------------------------------

COLOR_MAPS = {     # Igor'un Rainbow'u: düşük kırmızı, yüksek mor
    "Igor Rainbow": pg.ColorMap(np.linspace(0, 1, 6), [(255, 0, 0), (255, 255, 0), (0, 255, 0), (0, 255, 255),
                                                       (0, 0, 255), (128, 0, 255)]),
    "viridis": "viridis", "magma": "magma",
    "gri": pg.ColorMap([0, 1], [(0, 0, 0), (255, 255, 255)]),
}


def write_pdf(widget, path):
    """Pencerede görünen grafiği tek sayfalık PDF yapar: eksenler ve çizgiler vektör, harita görüntü olarak."""
    writer = QtGui.QPdfWriter(path)
    writer.setPageSize(QtGui.QPageSize(QtCore.QSizeF(widget.size()), QtGui.QPageSize.Point))
    writer.setPageMargins(QtCore.QMarginsF(0, 0, 0, 0))
    painter = QtGui.QPainter(writer)
    if not painter.isActive():
        raise OSError("PDF dosyası yazılamıyor (başka programda açık olabilir).")
    painter.scale(writer.logicalDpiX() / 72, writer.logicalDpiY() / 72)
    widget.render(painter)
    painter.end()


class FreePlot(QtWidgets.QWidget):
    """X, Y ve renk kolonu dosyadan seçilir; harita ya da tek kesit çizgi olarak çizilir."""

    def __init__(self):
        super().__init__()
        self.table, self.n, self.path, self.defaults, self.view = {}, 1, "", ("", "", ""), None
        self.traces = set()            # Freq_GHz'den sonraki kolonlar: arka plan sadece bunlardan çıkarılır
        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        side = QtWidgets.QWidget()
        side.setFixedWidth(250)
        form = QtWidgets.QVBoxLayout(side)
        form.setContentsMargins(0, 0, 6, 0)

        self.boxes = {}

        def add_box(layout, key, text):
            self.boxes[key] = QtWidgets.QComboBox()
            self.boxes[key].currentTextChanged.connect(self.draw)
            layout.addWidget(QtWidgets.QLabel(text))
            layout.addWidget(self.boxes[key])

        add_box(form, "x", "X ekseni")
        add_box(form, "y", "Y ekseni")
        swap = QtWidgets.QPushButton("X ↔ Y")
        swap.clicked.connect(self.swap_axes)
        form.addWidget(swap)
        self.map_radio = QtWidgets.QRadioButton("Harita", checked=True)
        self.map_radio.toggled.connect(self.draw)
        form.addWidget(self.map_radio)
        form.addWidget(QtWidgets.QRadioButton("Çizgi (tek kesit)"))
        form.addWidget(QtWidgets.QLabel("Arka plan çıkar"))
        self.background = QtWidgets.QComboBox()
        fill_combo(self.background, BACKGROUNDS)
        self.background.setToolTip("Trace kolonundan referans taramayı çıkarır: sabit arka plan gider, alanla / sıcaklıkla "
                                   "değişen kısım kalır. Ortanca: her frekans noktasında bütün taramaların ortancası "
                                   "(rezonans taramadan taramaya kayıyorsa en temiz sonuç).")
        self.background.currentIndexChanged.connect(self.draw)
        form.addWidget(self.background)

        self.map_options = QtWidgets.QWidget()
        options = QtWidgets.QVBoxLayout(self.map_options)
        options.setContentsMargins(0, 0, 0, 0)
        add_box(options, "z", "Renk")
        options.addWidget(QtWidgets.QLabel("Renk tablosu"))
        self.cmap = QtWidgets.QComboBox()
        self.cmap.addItems(list(COLOR_MAPS))
        self.cmap.currentTextChanged.connect(self.draw)
        options.addWidget(self.cmap)
        options.addWidget(QtWidgets.QLabel("Renk aralığı min / max (boş = otomatik)"))
        limits = QtWidgets.QHBoxLayout()
        self.vmin, self.vmax = QtWidgets.QLineEdit(), QtWidgets.QLineEdit()
        for edit in (self.vmin, self.vmax):
            edit.editingFinished.connect(self.draw)
            limits.addWidget(edit)
        options.addLayout(limits)
        form.addWidget(self.map_options)

        self.line_options = QtWidgets.QWidget()
        options = QtWidgets.QVBoxLayout(self.line_options)
        options.setContentsMargins(0, 0, 0, 0)
        self.section_label = QtWidgets.QLabel("Kesit")
        options.addWidget(self.section_label)
        self.slider = QtWidgets.QSlider(Qt.Horizontal)
        self.slider.valueChanged.connect(self.draw)
        options.addWidget(self.slider)
        form.addWidget(self.line_options)

        save = QtWidgets.QPushButton("Grafiği kaydet…")
        save.clicked.connect(self.save)
        form.addWidget(save)
        self.status = QtWidgets.QLabel("", objectName="caption", wordWrap=True)
        form.addWidget(self.status)
        form.addStretch(1)
        h.addWidget(side)

        self.map_plot = pg.PlotWidget()
        self.img = pg.ImageItem()
        self.map_plot.addItem(self.img)
        self.cbar = pg.ColorBarItem(colorMap=COLOR_MAPS["Igor Rainbow"], interactive=False)
        self.cbar.setImageItem(self.img, insert_in=self.map_plot.getPlotItem())
        self.line_plot = pg.PlotWidget()
        self.line_plot.showGrid(x=True, y=True, alpha=0.2)
        self.curve = self.line_plot.plot(pen=pg.mkPen(col("#4fe3c1"), width=1.5))
        self.stack = QtWidgets.QStackedWidget()
        self.stack.addWidget(self.map_plot)
        self.stack.addWidget(self.line_plot)
        h.addWidget(self.stack, 1)

    def set_table(self, header, data, x_default, path):
        """Dosyadan okunmuş kolonlar. Elle seçilen kolonlar yeni dosyada da varsa korunur; önceki dosyanın varsayılanı
        yeni dosyanınkine geçer (Z dosyasından X dosyasına: Bz → Bx, X ↔ Y yapılmışsa o da kalır)."""
        self.table = dict(zip(header, data.T))
        self.traces = set(header[header.index("Freq_GHz") + 1:])
        self.path = path
        drops = np.flatnonzero(np.diff(self.table["Freq_GHz"]) < 0)     # split_points ile aynı: frekans başa döner
        self.n = int(drops[0]) + 1 if drops.size else len(data)
        z = next((c for c in header if "MLOG" in c), header[-1])
        defaults = (x_default if x_default in self.table else header[0], "Freq_GHz", z)
        renames = dict(zip(self.defaults, defaults))
        self.defaults = defaults
        for key, default in zip("xyz", defaults):
            box = self.boxes[key]
            keep = box.currentText()
            value = renames.get(keep, keep) if keep else default
            box.blockSignals(True)
            box.clear()
            box.addItems(header)
            box.setCurrentText(value if value in self.table else default)
            box.blockSignals(False)
        self.view = None
        self.draw()

    def column(self, name):
        """Kolon; trace kolonuysa seçili arka plan çıkarılmış haliyle (eksen ve sabit kolonlara dokunulmaz)."""
        values = self.table[name]
        return subtract_background(values, self.n, self.background.currentData()) if name in self.traces else values

    def swap_axes(self):
        x, y = self.boxes["x"].currentText(), self.boxes["y"].currentText()
        for box in self.boxes.values():
            box.blockSignals(True)
        self.boxes["x"].setCurrentText(y)
        self.boxes["y"].setCurrentText(x)
        for box in self.boxes.values():
            box.blockSignals(False)
        self.draw()

    def color_range(self, Z):
        finite = Z[np.isfinite(Z)]
        lo, hi = (float(finite.min()), float(finite.max())) if finite.size else (0.0, 1.0)
        for i, edit in enumerate((self.vmin, self.vmax)):
            try:
                value = float(edit.text().replace(",", "."))
            except ValueError:
                continue
            lo, hi = (value, hi) if i == 0 else (lo, value)
        return lo, hi if hi > lo else lo + 1

    def draw(self, *_):
        if not self.table:
            return
        names = [self.boxes[k].currentText() for k in "xyz"]
        if not all(n in self.table for n in names):
            return
        mapped = self.map_radio.isChecked()
        self.map_options.setVisible(mapped)
        self.line_options.setVisible(not mapped)
        plot = self.map_plot if mapped else self.line_plot
        self.stack.setCurrentWidget(plot)
        self.status.setText("")
        try:
            (self.draw_map if mapped else self.draw_line)(*names)
        except ValueError as error:
            self.img.clear()
            self.curve.setData([], [])
            self.status.setText(t(str(error)))
        plot.setLabel("bottom", names[0])
        plot.setLabel("left", names[1])
        view = (self.path, names[0], names[1], mapped)
        if view != self.view:           # eksen değişmediyse kullanıcının yakınlaştırması kalsın
            self.view = view
            plot.autoRange()

    def draw_map(self, xn, yn, zn):
        xs, ys, Z = map_grid(self.table[xn], self.table[yn], self.column(zn), self.n)
        xs, Z = uniform_axis(xs, Z, 1)
        ys, Z = uniform_axis(ys, Z, 0)
        self.img.setImage(Z.T, autoLevels=False)
        dx = (xs[-1] - xs[0]) / (len(xs) - 1) or 1.0
        dy = (ys[-1] - ys[0]) / (len(ys) - 1) or 1.0
        self.img.setRect(QtCore.QRectF(xs[0] - dx / 2, ys[0] - dy / 2, xs[-1] - xs[0] + dx, ys[-1] - ys[0] + dy))
        self.cbar.setColorMap(COLOR_MAPS[self.cmap.currentText()])
        self.cbar.setLevels(self.color_range(Z))
        mode = self.background.currentData()
        self.map_plot.setTitle(f"Renk: {zn}" + (f" − arka plan ({t(mode)})" if mode != "yok" and zn in self.traces else ""))

    def draw_line(self, xn, yn, _zn):
        x, y = self.column(xn), self.column(yn)
        where, count = line_slice(x, y, self.n, self.slider.value())
        self.slider.blockSignals(True)
        self.slider.setRange(0, count - 1)
        self.slider.blockSignals(False)
        self.section_label.setText(f"Kesit {self.slider.value() + 1}/{count}")
        self.curve.setData(x[where], y[where])
        held = [*self.defaults[:2], *[c for c in self.table if "Temp" in c][:1]]
        self.line_plot.setTitle(" · ".join(f"{c} = {self.table[c][where][0]:.6g}" for c in held
                                           if np.ptp(self.table[c][where]) == 0))

    def save(self):
        if not self.table:
            return
        short = lambda name: re.sub(r"\W+", "", name)
        stem = os.path.splitext(self.path)[0]
        name = f"{stem}_{short(self.boxes['y'].currentText())}vs{short(self.boxes['x'].currentText())}.png"
        path, chosen = QtWidgets.QFileDialog.getSaveFileName(self, "Grafiği kaydet", name, "PNG (*.png);;PDF (*.pdf)")
        if not path:
            return
        wanted = ".pdf" if "pdf" in chosen.lower() else ".png"
        stem, ext = os.path.splitext(path)
        path = stem + wanted if ext.lower() in (".png", ".pdf") else path + wanted     # th22.5 gibi adlardaki nokta uzantı değil
        plot = self.stack.currentWidget()
        try:
            if wanted == ".pdf":        # ponytail: pyqtgraph 0.14 SVG yazamıyor (SVGExporter hata veriyor); PDF Qt'den
                write_pdf(plot, path)
            else:
                exporter = pg.exporters.ImageExporter(plot.getPlotItem())
                exporter.parameters()["width"] = 2400
                exporter.export(path)
        except Exception as error:      # ör. dosya başka programda açık
            QtWidgets.QMessageBox.warning(self, "Grafiği kaydet", f"Kaydedilemedi:\n{path}\n{error}")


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
        v.addLayout(bar)
        points_page = QtWidgets.QWidget()
        points = QtWidgets.QVBoxLayout(points_page)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Nokta:"))
        row.addWidget(self.slider, 1)
        row.addWidget(self.slider_label)
        row.addWidget(QtWidgets.QLabel("x ekseni:"))
        row.addWidget(self.x_combo)
        points.addLayout(row)
        self.plots = SweepPlots(live=False)
        points.addWidget(self.plots, 1)
        self.free = FreePlot()
        tabs = QtWidgets.QTabWidget()
        tabs.addTab(self.free, "Serbest grafik")
        tabs.addTab(points_page, "Ölçüm noktaları")
        v.addWidget(tabs, 1)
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
        sidecar = gecmis.side_path(path, "_config.json")
        self.config_text.setPlainText(open(sidecar, encoding="utf-8").read() if os.path.exists(sidecar)
                                      else "(_config.json yok)")
        spread = {c: float(np.ptp([p[0][c] for p in self.raw])) if self.raw else 0.0 for c in fixed}
        default = default_x(fixed, spread)
        self.x_combo.blockSignals(True)
        self.x_combo.clear()
        fill_combo(self.x_combo, fixed + ["nokta #"])
        self.x_combo.setCurrentIndex(max(0, self.x_combo.findData(default)))
        self.x_combo.blockSignals(False)
        self.rebuild()
        if len(data):
            self.free.set_table(header, data, default, path)

    def rebuild(self):
        x_col = self.x_combo.currentData()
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

    def __init__(self, folder, parent=None, entries=None):
        """entries verilirse (Geçmiş → Karşılaştır): klasör taranmaz, sadece bu ölçümler çizilir.
        entries: [(sıra, veri_yolu, ayarlar)]; ayarlar['_label'] eğrinin adı olur."""
        super().__init__(parent)
        self.setWindowTitle("Seri özeti" if entries is None else "Ölçümleri karşılaştır")
        self.resize(1100, 700)
        self.folder, self.series, self.curves, self.fixed = folder, {}, [], entries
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
        self.fit_box = QtWidgets.QCheckBox("Lorentz fit")
        self.fit_box.setToolTip("Rezonansları yarı yükseklik yerine Lorentz fit ile bulur.")
        self.y_combo = QtWidgets.QComboBox()
        self.y_combo.addItems(list(self.Y))
        export = QtWidgets.QPushButton("CSV kaydet…")
        export.clicked.connect(self.export)
        refresh = QtWidgets.QPushButton("↻ Yenile")
        refresh.setToolTip("Klasörü yeniden tarar (ölçüm sürerken yeni biten işler için).")
        refresh.clicked.connect(self.scan)
        series_title = QtWidgets.QLabel("Seri:")
        for widget in (pick, refresh, self.folder_label, series_title, self.series_combo,
                       QtWidgets.QLabel("Trace:"), self.trace_combo, QtWidgets.QLabel("Rezonans:"),
                       self.mode_combo, self.fit_box, self.y_combo, export):
            bar.addWidget(widget)
        bar.insertStretch(3, 1)
        if entries is not None:       # karşılaştırma: klasör ve seri seçimi yok
            for widget in (pick, refresh, self.folder_label, series_title, self.series_combo):
                widget.hide()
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
        self.fit_box.toggled.connect(lambda *_: self.compute(keep_trace=True))
        self.y_combo.currentTextChanged.connect(self.draw)
        self.scan()

    def pick_folder(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Ölçüm klasörü", self.folder)
        if folder:
            self.folder = folder
            self.scan()

    def scan(self):
        current = self.series_combo.currentText()
        self.series = find_series(self.folder) if self.fixed is None else {"Seçilen ölçümler": self.fixed}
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
        self.curves = series_curves(entries, trace, self.mode_combo.currentText(), self.fit_box.isChecked())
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
            self.plot.setLabel("bottom", " / ".join(dict.fromkeys(c["x_label"] for c in good)))
        self.plot.setLabel("left", self.y_combo.currentText())
        self.plot.setTitle(f"{self.series_combo.currentText() if self.fixed is None else 'Karşılaştırma'}: "
                           f"{len(good)} ölçüm")
        bad = [c for c in self.curves if "error" in c]
        empty = [c for c in good if not len(c["x"])]
        notes = [f"{c['index']}. {os.path.basename(c['path'])}: {c['error']}" for c in bad]
        notes += [f"{c['index']}. {c['label']}: rezonans bulunamadı" for c in empty]
        if len({c["x_label"] for c in good}) > 1:
            notes.append("ölçümlerin tarama değişkeni farklı (x ekseni aynı büyüklük değil): "
                         + ", ".join(dict.fromkeys(c["x_label"] for c in good)))
        self.info.setText(f"Her eğri {'serideki' if self.fixed is None else 'seçilen'} bir ölçüm; "
                          "x = o ölçümün kendi tarama değişkeni."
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


# ------------------------------------------------------------------
# Ölçüm geçmişi + "nasıldı?" notu
# ------------------------------------------------------------------

STATUS_ICON = {"bitti": "✅ bitti", "hata": "❌ hata", "abort": "■ abort", "?": "? (eski)"}


def entry_label(e):
    return f"{e['date']} {e['sample'] or ''} {gecmis.KIND_NAMES.get(e['kind'], e['kind'])}".strip()


class HistoryPage(QtWidgets.QWidget):
    """Klasördeki bütün ölçümler tek tabloda. Not sütunu düzenlenebilir (_sonuc.json'a yazılır).
    Çift tık: Veri sekmesinde aç. Birkaç satır seçip 'Karşılaştır': rezonansları üst üste."""
    COLUMNS = ["Tarih", "Numune", "Deney", "Seri", "Durum", "Süre", "Nokta", "Not (sonra)", "Ayar notu", "Dosya"]
    NOTE = 7

    def __init__(self, open_in_viewer, get_folder, load_settings):
        super().__init__()
        self.open_in_viewer, self.get_folder, self.load_settings = open_in_viewer, get_folder, load_settings
        self.folder, self.entries, self.shown = "", [], []
        v = QtWidgets.QVBoxLayout(self)
        bar = QtWidgets.QHBoxLayout()
        pick = QtWidgets.QPushButton("Klasör…")
        pick.setToolTip("Başka bir ölçüm klasörü göster (normalde: Kayıt klasörü ayarı).")
        pick.clicked.connect(self.pick_folder)
        refresh = QtWidgets.QPushButton("↻ Yenile")
        refresh.clicked.connect(lambda: self.load())
        self.folder_label = QtWidgets.QLabel("", objectName="caption")
        self.search = QtWidgets.QLineEdit(placeholderText="Ara: numune, not, operatör, tarih… (ör. YIG-3 kablo)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.fill)
        self.kind_combo = QtWidgets.QComboBox()
        fill_combo(self.kind_combo, ["Bütün deneyler", *gecmis.KIND_NAMES.values()])
        self.kind_combo.currentTextChanged.connect(self.fill)
        self.status_combo = QtWidgets.QComboBox()
        fill_combo(self.status_combo, ["Bütün durumlar", *STATUS_ICON.values()])
        self.status_combo.currentTextChanged.connect(self.fill)
        for widget in (pick, refresh, self.folder_label):
            bar.addWidget(widget)
        bar.addStretch(1)
        v.addLayout(bar)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.search, 1)
        row.addWidget(self.kind_combo)
        row.addWidget(self.status_combo)
        v.addLayout(row)

        self.table = QtWidgets.QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.DoubleClicked | QtWidgets.QAbstractItemView.EditKeyPressed)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(self.NOTE, QtWidgets.QHeaderView.Stretch)
        self.table.cellDoubleClicked.connect(self.double_clicked)
        self.table.itemChanged.connect(self.note_edited)
        v.addWidget(self.table, 1)

        bottom = QtWidgets.QHBoxLayout()
        self.info = QtWidgets.QLabel("", objectName="caption")
        compare = QtWidgets.QPushButton("Seçilenleri karşılaştır…")
        compare.setToolTip("Seçili ölçümlerin rezonanslarını (f_res / FWHM / Q) tek grafikte üst üste çizer. "
                           "Ctrl / Shift ile birden fazla satır seç.")
        compare.clicked.connect(self.compare)
        view = QtWidgets.QPushButton("Veri sekmesinde aç")
        view.clicked.connect(lambda: self.double_clicked(self.table.currentRow(), 0))
        folder = QtWidgets.QPushButton("Klasörü aç")
        folder.clicked.connect(self.open_folder)
        reuse = QtWidgets.QPushButton("Bu ayarlarla tekrar ölç")
        reuse.setToolTip("Seçili ölçümün deney türünü ve bütün ayarlarını Deney formuna yükler (dosya adı boşaltılır). "
                         "Başlatmadan önce formu kontrol edebilirsin.")
        reuse.clicked.connect(self.reuse)
        diff = QtWidgets.QPushButton("Ayarları karşılaştır…")
        diff.setToolTip("Seçili İKİ ölçümün hangi ayarlarının farklı olduğunu yan yana gösterir (Ctrl ile iki satır seç).")
        diff.clicked.connect(self.diff_settings)
        bottom.addWidget(self.info, 1)
        for widget in (view, compare, diff, reuse, folder):
            bottom.addWidget(widget)
        v.addLayout(bottom)

    def pick_folder(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Ölçüm klasörü", self.folder)
        if folder:
            self.load(folder)

    def load(self, folder=None):
        """folder yoksa: daha önce elle seçilen klasör, o da yoksa Kayıt klasörü ayarı."""
        self.folder = folder or self.folder or self.get_folder()
        self.folder_label.setText(self.folder)
        self.entries = gecmis.scan(self.folder)
        self.fill()

    def fill(self, *_):
        kind = self.kind_combo.currentData()
        status = self.status_combo.currentData()
        self.shown = [e for e in self.entries if gecmis.matches(e, self.search.text())
                      and (kind == "Bütün deneyler" or gecmis.KIND_NAMES.get(e["kind"]) == kind)
                      and (status == "Bütün durumlar" or STATUS_ICON.get(e["status"], e["status"]) == status)]
        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self.shown))
        for r, e in enumerate(self.shown):
            duration = e["duration_s"]
            values = [e["date"], e["sample"], gecmis.KIND_NAMES.get(e["kind"], e["kind"] or "?"), e["series"],
                      STATUS_ICON.get(e["status"], e["status"]),
                      "" if duration is None else format_minutes(duration),
                      "" if e["points"] is None else str(e["points"]), e["note"], e["cfg_note"],
                      os.path.basename(e["path"]) + ("" if e["exists"] else "  (veri dosyası yok)")]
            for c, value in enumerate(values):
                item = QtWidgets.QTableWidgetItem(value if c in (1, self.NOTE, 8) else t(value))
                item.setData(Qt.UserRole, r)          # sıralamadan sonra da doğru ölçüme gitsin
                if c != self.NOTE:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if c == 4 and e["message"]:
                    item.setToolTip(e["message"])
                if c == self.NOTE:
                    item.setToolTip("Çift tıkla, yaz, Enter: ölçümün _sonuc.json dosyasına kaydedilir.")
                self.table.setItem(r, c, item)
        self.table.setSortingEnabled(True)
        self.table.blockSignals(False)
        waiting = sum(1 for e in self.shown if e["status"] != "?" and not e["note"])
        self.info.setText(f"{len(self.shown)} / {len(self.entries)} ölçüm"
                          + (f" · {waiting} tanesinin notu yok" if waiting else ""))

    def entry_at(self, row):
        item = self.table.item(row, 0)
        return None if item is None else self.shown[item.data(Qt.UserRole)]

    def double_clicked(self, row, column):
        entry = self.entry_at(row)
        if entry is None or column == self.NOTE:
            return
        if not entry["exists"]:
            QtWidgets.QMessageBox.warning(self, "Geçmiş", f"Veri dosyası bulunamadı:\n{entry['path']}")
            return
        self.open_in_viewer(entry["path"])

    def note_edited(self, item):
        if item.column() != self.NOTE:
            return
        entry = self.shown[item.data(Qt.UserRole)]
        try:
            gecmis.set_note(entry["path"], item.text())
            entry["note"] = item.text().strip()
        except OSError as error:
            QtWidgets.QMessageBox.warning(self, "Not kaydedilemedi", str(error))

    def selected_entries(self):
        rows = sorted({i.row() for i in self.table.selectedItems()})
        return [e for e in (self.entry_at(r) for r in rows) if e is not None and e["exists"]]

    def compare(self):
        chosen = self.selected_entries()
        if not chosen:
            QtWidgets.QMessageBox.information(self, "Karşılaştır", "Tablodan en az bir ölçüm seç (Ctrl / Shift ile birden fazla).")
            return
        entries = [(n, e["path"], {**e["cfg"], "series_params": [], "_label": entry_label(e)})
                   for n, e in enumerate(chosen, start=1)]
        self.compare_window = SeriesSummary(self.folder, self, entries=entries)      # modsuz
        self.compare_window.show()

    def reuse(self):
        entry = self.entry_at(self.table.currentRow())
        if entry is None:
            QtWidgets.QMessageBox.information(self, "Geçmiş", "Tablodan bir ölçüm seç.")
            return
        self.load_settings(entry)

    def diff_settings(self):
        rows = sorted({i.row() for i in self.table.selectedItems()})
        chosen = [e for e in (self.entry_at(r) for r in rows) if e is not None]
        if len(chosen) != 2:
            QtWidgets.QMessageBox.information(self, "Ayarları karşılaştır",
                                              "Tam iki ölçüm seç (ilkine tıkla, Ctrl basılıyken ikincisine tıkla).")
            return
        a, b = chosen
        changes = gecmis.diff(a["cfg"], b["cfg"])
        if not changes:
            QtWidgets.QMessageBox.information(self, "Ayarları karşılaştır", "Ayarlar aynı (dosya adı hariç).")
            return
        show = lambda v: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle("Ayarları karşılaştır")
        dialog.resize(900, min(140 + 32 * len(changes), 700))
        table = QtWidgets.QTableWidget(len(changes), 3)
        table.setHorizontalHeaderLabels(["Ayar", entry_label(a), entry_label(b)])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        for r, (key, va, vb) in enumerate(changes):
            for c, text in enumerate((f"{nice(key)}  ({key})", show(va), show(vb))):
                table.setItem(r, c, QtWidgets.QTableWidgetItem(text))
        QtWidgets.QVBoxLayout(dialog).addWidget(table)
        dialog.show()                   # modsuz
        self.diff_window = dialog

    def open_folder(self):
        from PySide6 import QtGui
        entry = self.entry_at(self.table.currentRow())
        target = os.path.dirname(entry["path"]) if entry else self.folder
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(target))


def format_minutes(seconds):
    minutes = int(round(float(seconds) / 60))
    return f"{minutes} dk" if minutes < 60 else f"{minutes // 60} sa {minutes % 60} dk"


class NoteDialog(QtWidgets.QDialog):
    """Deney / kuyruk bitince BİR KEZ açılır: biten her ölçüm için bir not kutusu. Modsuz: hiçbir şeyi
    bekletmez, yeni kuyruk başlatmayı engellemez. Boş bırakılan not yazılmaz; sonra Geçmiş sekmesinden eklenir."""

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ölçüm nasıldı?")
        self.setModal(False)
        self.resize(720, min(160 + 60 * len(items), 640))
        v = QtWidgets.QVBoxLayout(self)
        v.addWidget(QtWidgets.QLabel("Kısa bir not yaz (ör. 'kablo oynadı, 20. noktadan sonra güvenilmez'). "
                                     "Boş bırakabilirsin; sonra Geçmiş sekmesinden de eklenir.", wordWrap=True))
        body = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(body)
        self.edits = []
        for path, title in items:
            edit = QtWidgets.QLineEdit(gecmis.read_result(path).get("note", ""), placeholderText="not (isteğe bağlı)")
            label = QtWidgets.QLabel(title, wordWrap=True)
            label.setToolTip(path)
            form.addRow(label, edit)
            self.edits.append((path, edit))
        scroll = QtWidgets.QScrollArea(widgetResizable=True)
        scroll.setWidget(body)
        v.addWidget(scroll, 1)
        buttons = QtWidgets.QDialogButtonBox()
        buttons.addButton("Kaydet", QtWidgets.QDialogButtonBox.AcceptRole)
        buttons.addButton("Sonra", QtWidgets.QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)
        if self.edits:
            self.edits[0][1].setFocus()

    def save(self):
        failed = []
        for path, edit in self.edits:
            if edit.text().strip():
                try:
                    gecmis.set_note(path, edit.text())
                except OSError as error:
                    failed.append(f"{os.path.basename(path)}: {error}")
        if failed:
            QtWidgets.QMessageBox.warning(self, "Not kaydedilemedi", "\n".join(failed))
        self.accept()
