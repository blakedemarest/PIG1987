"""ControlPanel: compact PySide6 panel generated from the parameter schema."""
from __future__ import annotations

import os
from typing import TYPE_CHECKING

from PySide6 import QtCore, QtGui, QtWidgets

from .capture import camera_names
from .params import BY_KEY, GROUPS, SCHEMA, list_presets, presets_dir

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

STYLE = """
QWidget { background: #0c0c10; color: #d8d8de; font-family: 'Segoe UI'; font-size: 9pt; }
QTabWidget::pane { border: 1px solid #2a2a33; }
QTabBar::tab { background: #15151b; padding: 4px 7px; border: 1px solid #2a2a33; color: #9a9aa6; }
QTabBar::tab:selected { background: #22222b; color: #ffffff; }
QPushButton { background: #1c1c24; border: 1px solid #34343f; padding: 5px 8px; }
QPushButton:hover { border-color: #ff3b6b; }
QPushButton#kill { background: #5a0f1f; border: 1px solid #ff3b6b; color: #ffffff; font-weight: bold; }
QPushButton#start { background: #10351f; border: 1px solid #39d98a; color: #ffffff; font-weight: bold; }
QPushButton:checked { background: #ff3b6b; color: #000000; }
QSlider::groove:horizontal { height: 4px; background: #2a2a33; }
QSlider::handle:horizontal { width: 10px; margin: -5px 0; background: #ff3b6b; }
QLabel#status { font-family: Consolas; font-size: 8.5pt; color: #39d98a; }
QLabel#mode { font-family: Consolas; font-size: 11pt; font-weight: bold; color: #ff3b6b; }
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox { background: #15151b; border: 1px solid #2a2a33; padding: 2px; }
QScrollArea { border: none; }
"""

SOURCE_RESTART = {"source_type", "camera_index", "video_path", "spout_sender", "resolution", "loop_video"}


class ParamRow(QtWidgets.QWidget):
    """One parameter: label + slider + spin box, checkbox, combo or line edit."""

    def __init__(self, app: "App", key: str):
        super().__init__()
        self.app = app
        self.p = BY_KEY[key]
        self.key = key
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(6)
        p = self.p
        label = QtWidgets.QLabel(p.label)
        label.setToolTip(p.help or p.key)
        label.setFixedWidth(150)
        self.slider = None
        self.spin = None
        self.widget = None
        if p.kind == "bool":
            self.widget = QtWidgets.QCheckBox(p.label)
            self.widget.setToolTip(p.help or p.key)
            self.widget.toggled.connect(lambda v: self._set(bool(v)))
            lay.addWidget(self.widget)
        elif p.kind == "choice":
            lay.addWidget(label)
            self.widget = QtWidgets.QComboBox()
            self.widget.addItems(list(p.choices))
            self.widget.currentTextChanged.connect(self._set)
            lay.addWidget(self.widget, 1)
        elif p.kind == "str":
            lay.addWidget(label)
            self.widget = QtWidgets.QLineEdit()
            self.widget.editingFinished.connect(lambda: self._set(self.widget.text()))
            lay.addWidget(self.widget, 1)
        else:
            lay.addWidget(label)
            self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
            self.slider.setRange(0, 1000)
            if p.kind == "int":
                self.spin = QtWidgets.QSpinBox()
                self.spin.setRange(int(p.min), int(p.max))
            else:
                self.spin = QtWidgets.QDoubleSpinBox()
                self.spin.setRange(p.min, p.max)
                dec = 4 if p.step < 0.001 else (3 if p.step < 0.01 else 2)
                self.spin.setDecimals(dec)
                self.spin.setSingleStep(p.step)
            self.spin.setFixedWidth(78)
            self.spin.setKeyboardTracking(False)
            self.slider.valueChanged.connect(self._slider_moved)
            self.spin.valueChanged.connect(self._set)
            lay.addWidget(self.slider, 1)
            lay.addWidget(self.spin)
        self.refresh()

    def _to_slider(self, v) -> int:
        p = self.p
        return int(round((float(v) - p.min) / max(1e-9, p.max - p.min) * 1000))

    def _slider_moved(self, s: int) -> None:
        p = self.p
        v = p.min + (p.max - p.min) * s / 1000.0
        if p.kind == "int":
            v = int(round(v))
        self.spin.blockSignals(True)
        self.spin.setValue(v)
        self.spin.blockSignals(False)
        self._set(v)

    def _set(self, v) -> None:
        try:
            self.app.params.set(self.key, v)
        except Exception as e:
            self.app.panel.flash(str(e))

    def refresh(self) -> None:
        v = self.app.params.get(self.key)
        p = self.p
        for wdg in (self.widget, self.slider, self.spin):
            if wdg is not None:
                wdg.blockSignals(True)
        if p.kind == "bool":
            self.widget.setChecked(bool(v))
        elif p.kind == "choice":
            self.widget.setCurrentText(str(v))
        elif p.kind == "str":
            self.widget.setText(str(v))
        else:
            self.spin.setValue(v)
            self.slider.setValue(self._to_slider(v))
        for wdg in (self.widget, self.slider, self.spin):
            if wdg is not None:
                wdg.blockSignals(False)


class ControlPanel(QtWidgets.QWidget):
    def __init__(self, app: "App"):
        super().__init__()
        self.app = app
        self.rows: dict[str, ParamRow] = {}
        self.setWindowTitle("WINDOW TEAR")
        self.setStyleSheet(STYLE)
        flags = QtCore.Qt.Window
        if app.params.panel_on_top:
            flags |= QtCore.Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        self.mode_label = QtWidgets.QLabel("RECONSTRUCTION")
        self.mode_label.setObjectName("mode")
        self.chaos_bar = QtWidgets.QProgressBar()
        self.chaos_bar.setRange(0, 1000)
        self.chaos_bar.setTextVisible(False)
        self.chaos_bar.setFixedHeight(6)
        self.chaos_bar.setStyleSheet("QProgressBar{background:#1a1a20;border:none} QProgressBar::chunk{background:#ff3b6b}")
        self.status = QtWidgets.QLabel("")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        root.addWidget(self.mode_label)
        root.addWidget(self.chaos_bar)
        root.addWidget(self.status)

        btns = QtWidgets.QHBoxLayout()
        self.start_btn = QtWidgets.QPushButton("START")
        self.start_btn.setObjectName("start")
        self.start_btn.clicked.connect(self.app.resume)
        self.kill_btn = QtWidgets.QPushButton("KILL ALL  (ESC)")
        self.kill_btn.setObjectName("kill")
        self.kill_btn.clicked.connect(self.app.emergency_kill)
        clear = QtWidgets.QPushButton("Clear trails")
        clear.clicked.connect(self.app.clear_fragments)
        btns.addWidget(self.start_btn)
        btns.addWidget(self.kill_btn, 1)
        btns.addWidget(clear)
        root.addLayout(btns)

        modes = QtWidgets.QHBoxLayout()
        self.mode_btns = {}
        for m, txt in (("auto", "AUTO"), ("reconstruction", "RECON"), ("fragmentation", "FRAG"),
                       ("explosion", "EXPLODE"), ("reassembly", "REASSEMBLE")):
            b = QtWidgets.QPushButton(txt)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, m=m: self.app.params.set("mode", m))
            modes.addWidget(b)
            self.mode_btns[m] = b
        root.addLayout(modes)

        pres = QtWidgets.QHBoxLayout()
        self.preset_combo = QtWidgets.QComboBox()
        self._reload_presets()
        load = QtWidgets.QPushButton("Load")
        load.clicked.connect(lambda: self.app.load_preset(self.preset_combo.currentText()))
        save = QtWidgets.QPushButton("Save as...")
        save.clicked.connect(self._save_preset)
        pres.addWidget(QtWidgets.QLabel("Preset"))
        pres.addWidget(self.preset_combo, 1)
        pres.addWidget(load)
        pres.addWidget(save)
        root.addLayout(pres)

        tabs = QtWidgets.QTabWidget()
        tabs.setUsesScrollButtons(True)
        for g in GROUPS:
            keys = [p.key for p in SCHEMA if p.group == g and p.panel]
            if not keys:
                continue
            page = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(page)
            lay.setContentsMargins(4, 4, 4, 4)
            lay.setSpacing(1)
            if g == "SOURCE":
                self._source_extras(lay)
            if g == "AUDIO":
                self._audio_extras(lay)
            for k in keys:
                if k in ("camera_index", "audio_device"):
                    continue  # replaced by the device combos
                row = ParamRow(self.app, k)
                self.rows[k] = row
                lay.addWidget(row)
                if k == "video_path":
                    b = QtWidgets.QPushButton("Browse video...")
                    b.clicked.connect(self._browse_video)
                    lay.addWidget(b)
            lay.addStretch(1)
            sc = QtWidgets.QScrollArea()
            sc.setWidgetResizable(True)
            sc.setWidget(page)
            tabs.addTab(sc, g.title()[:7] if len(g) > 8 else g.title())
        root.addWidget(tabs, 1)

        self.msg = QtWidgets.QLabel("")
        self.msg.setStyleSheet("color:#ffb86b")
        self.msg.setWordWrap(True)
        root.addWidget(self.msg)

        QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key_Escape), self, activated=self.app.emergency_kill)
        self.app.params.on_change(self._on_param)
        self._sync_mode_buttons()

    # ---- extras --------------------------------------------------------
    def _source_extras(self, lay) -> None:
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Camera"))
        self.cam_combo = QtWidgets.QComboBox()
        names = camera_names() or ["Camera 0"]
        self.cam_combo.addItems([f"{i}: {n}" for i, n in enumerate(names)])
        idx = int(self.app.params.camera_index)
        if idx < self.cam_combo.count():
            self.cam_combo.setCurrentIndex(idx)
        self.cam_combo.currentIndexChanged.connect(lambda i: self.app.params.set("camera_index", i))
        row.addWidget(self.cam_combo, 1)
        restart = QtWidgets.QPushButton("Restart source")
        restart.clicked.connect(self.app.restart_source)
        row.addWidget(restart)
        lay.addLayout(row)

    def _audio_extras(self, lay) -> None:
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Device"))
        self.audio_combo = QtWidgets.QComboBox()
        from .audio import AudioAnalyzer

        self.audio_combo.addItems(AudioAnalyzer.device_names())
        self.audio_combo.setCurrentText(str(self.app.params.audio_device))
        self.audio_combo.currentTextChanged.connect(lambda t: self.app.params.set("audio_device", t))
        row.addWidget(self.audio_combo, 1)
        lay.addLayout(row)
        self.audio_meter = QtWidgets.QLabel("")
        self.audio_meter.setObjectName("status")
        lay.addWidget(self.audio_meter)

    def _browse_video(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Video file", "", "Video (*.mp4 *.mov *.mkv *.avi *.webm);;All (*)")
        if path:
            self.app.params.set("video_path", path)
            self.app.params.set("source_type", "file")

    def _reload_presets(self) -> None:
        cur = self.preset_combo.currentText()
        self.preset_combo.clear()
        self.preset_combo.addItems(list_presets())
        if cur:
            self.preset_combo.setCurrentText(cur)

    def _save_preset(self) -> None:
        name, ok = QtWidgets.QInputDialog.getText(self, "Save preset", "Preset name:")
        if ok and name.strip():
            safe = "".join(ch for ch in name.strip() if ch.isalnum() or ch in "-_ ").strip().replace(" ", "_")
            path = os.path.join(presets_dir(), safe + ".json")
            self.app.params.save(path, only_changed=True)
            self._reload_presets()
            self.preset_combo.setCurrentText(safe)
            self.flash(f"saved {path}")

    # ---- updates -------------------------------------------------------
    def _on_param(self, key, value) -> None:
        row = self.rows.get(key)
        if row is not None:
            row.refresh()
        if key == "mode":
            self._sync_mode_buttons()
        if key == "camera_index" and hasattr(self, "cam_combo") and int(value) < self.cam_combo.count():
            self.cam_combo.blockSignals(True)
            self.cam_combo.setCurrentIndex(int(value))
            self.cam_combo.blockSignals(False)

    def refresh_all(self) -> None:
        for row in self.rows.values():
            row.refresh()
        self._sync_mode_buttons()

    def _sync_mode_buttons(self) -> None:
        m = self.app.params.mode
        for k, b in self.mode_btns.items():
            b.setChecked(k == m)

    def flash(self, text: str) -> None:
        self.msg.setText(text)
        QtCore.QTimer.singleShot(6000, lambda: self.msg.setText("") if self.msg.text() == text else None)

    def set_status(self, mode: str, chaos: float, text: str, armed: bool, audio: str = "") -> None:
        self.mode_label.setText(mode if armed else "STOPPED  (press START)")
        self.chaos_bar.setValue(int(chaos * 1000))
        self.status.setText(text)
        self.start_btn.setEnabled(not armed)
        if hasattr(self, "audio_meter"):
            self.audio_meter.setText(audio)

    def place(self, work_area: tuple) -> None:
        x, y, w, h = work_area
        ratio = self.devicePixelRatioF() or 1.0
        width = 400
        height = min(int(h / ratio) - 40, 980)
        self.resize(width, height)
        self.move(int((x + w) / ratio) - width - 12, int(y / ratio) + 12)
