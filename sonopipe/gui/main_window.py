"""
Sonopipe v1.4.0 — Minimalist Studio Desktop GUI.
Designed with anti-slop design principles: clean, focused, purposeful, zero clutter.
"""

from __future__ import annotations
import math
import os
import sys
from typing import Optional

# Suppress noisy Qt Wayland client warnings on Hyprland/Wayland compositors
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.wayland*=false")

from PySide6.QtCore import (
    Qt,
    QTimer,
    Signal,
    QObject,
    QThread,
    QSettings,
    QRectF,
    QSize,
    QPoint,
    QPropertyAnimation,
    QEasingCurve,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QBrush,
    QPen,
    QLinearGradient,
    QIcon,
    QPixmap,
    QGuiApplication,
)
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QComboBox,
    QSpinBox,
    QLineEdit,
    QSlider,
    QFrame,
    QMessageBox,
    QButtonGroup,
    QSizePolicy,
    QDialog,
    QSystemTrayIcon,
    QMenu,
    QTabWidget,
    QScrollArea,
)

from sonopipe.adb.manager import AdbManager
from sonopipe.adb.installer import install_and_launch
from sonopipe.adb.qr_dialog import WirelessQrDialog, WirelessPairDialog
from sonopipe.adb.wifi_store import WifiDeviceStore
from sonopipe.capture.factory import list_audio_devices, get_default_backend_name
from sonopipe.stream.sender import AudioStreamer
from sonopipe.stream.protocol import DEFAULT_PORT
from sonopipe.mic.receiver import MicReceiver, DEFAULT_MIC_PORT
from sonopipe.mic.tester import LocalMicTester
from sonopipe.gui.settings_dialog import SettingsDialog
from sonopipe.gui.theme import STUDIO, MD3, studio_base_stylesheet
from sonopipe.gui.icons import svg_icon, svg_pixmap
from sonopipe.gui.wifi_dialog import (
    WifiConnectDialog,
    WifiConnectWorker,
    WifiScanWorker,
    WirelessGuideDialog,
)


MODE_SPEAKER = "speaker"
MODE_MIC = "mic"
MODE_DUPLEX = "duplex"


class StreamerSignals(QObject):
    stats_updated = Signal(dict)
    mic_stats_updated = Signal(dict)
    error_occurred = Signal(str)


class ApkInstallWorker(QThread):
    progress = Signal(str)
    finished = Signal(bool, str)

    def __init__(self, serial: Optional[str] = None):
        super().__init__()
        self.serial = serial

    def run(self):
        success, msg = install_and_launch(
            serial=self.serial,
            progress_cb=lambda text: self.progress.emit(text),
        )
        self.finished.emit(success, msg)


class AutoReconnectWorker(QThread):
    """Background worker that reconnects to remembered Wi-Fi devices on launch."""

    finished = Signal(str)

    def __init__(self, adb: AdbManager, candidates: list[dict]):
        super().__init__()
        self.adb = adb
        self.candidates = candidates

    def run(self):
        for dev in self.candidates:
            host = dev.get("host", "")
            port = int(dev.get("port", 5555))
            if not host:
                continue
            ok, _ = self.adb.connect_wireless(host, port)
            if ok:
                self.finished.emit(f"{host}:{port}")
                return
        self.finished.emit("")


class MinimalLedMeter(QWidget):
    """
    Sleek, low-profile LED level bar widget with peak hold decay.
    Clean 6px height with smooth gradient (emerald -> amber -> rose).
    """

    def __init__(self, parent=None, is_stereo: bool = False):
        super().__init__(parent)
        self.is_stereo = is_stereo
        self.setFixedHeight(14 if is_stereo else 8)

        self._l_rms = 0.0
        self._r_rms = 0.0
        self._l_peak = 0.0
        self._r_peak = 0.0

        self._l_hold = 0.0
        self._r_hold = 0.0

        self._decay_timer = QTimer(self)
        self._decay_timer.setInterval(30)
        self._decay_timer.timeout.connect(self._decay)
        self._decay_timer.start()

    def set_levels(self, l_rms: float, r_rms: float = 0.0, l_peak: float = 0.0, r_peak: float = 0.0):
        self._l_rms = max(0.0, min(1.0, l_rms))
        self._r_rms = max(0.0, min(1.0, r_rms))
        self._l_peak = max(0.0, min(1.0, l_peak))
        self._r_peak = max(0.0, min(1.0, r_peak))

        if self._l_peak > self._l_hold:
            self._l_hold = self._l_peak
        if self._r_peak > self._r_hold:
            self._r_hold = self._r_peak

        self.update()

    def _decay(self):
        decay = 0.03
        changed = False
        if self._l_hold > 0.0:
            self._l_hold = max(0.0, self._l_hold - decay)
            changed = True
        if self._r_hold > 0.0:
            self._r_hold = max(0.0, self._r_hold - decay)
            changed = True

        if changed:
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        w = float(self.width())
        track_bg = QColor("#191C24")

        def draw_bar(y_pos: float, h_bar: float, rms_val: float, hold_val: float):
            # Background track
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(track_bg))
            p.drawRoundedRect(QRectF(0, y_pos, w, h_bar), h_bar / 2, h_bar / 2)

            fill_w = max(0.0, min(w, w * rms_val))
            if fill_w > 1.0:
                grad = QLinearGradient(0, 0, w, 0)
                grad.setColorAt(0.0, QColor("#10B981"))
                grad.setColorAt(0.7, QColor("#F59E0B"))
                grad.setColorAt(0.95, QColor("#EF4444"))
                p.setBrush(QBrush(grad))
                p.drawRoundedRect(QRectF(0, y_pos, fill_w, h_bar), h_bar / 2, h_bar / 2)

            # Peak hold dot
            if hold_val > 0.02:
                dot_x = max(2.0, min(w - 3.0, w * hold_val))
                p.setBrush(QBrush(QColor("#FFFFFF")))
                p.drawEllipse(QRectF(dot_x - 1.5, y_pos, 3.0, h_bar))

        if self.is_stereo:
            draw_bar(0, 5, self._l_rms, self._l_hold)
            draw_bar(7, 5, self._r_rms, self._r_hold)
        else:
            draw_bar(1, 6, self._l_rms, self._l_hold)


class MainWindow(QMainWindow):
    """Refined minimalist studio interface for Sonopipe."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Sonopipe — Audio & Mic over ADB")
        self.setMinimumSize(540, 600)
        self.resize(600, 680)

        self.adb = AdbManager()
        self.streamer: Optional[AudioStreamer] = None
        self.mic_receiver: Optional[MicReceiver] = None
        self._wifi_scan_worker: Optional[WifiScanWorker] = None
        self._wifi_conn_worker: Optional[WifiConnectWorker] = None
        self._auto_reconn_worker: Optional[AutoReconnectWorker] = None

        self.signals = StreamerSignals()
        self.signals.stats_updated.connect(self._on_stats_updated)
        self.signals.mic_stats_updated.connect(self._on_mic_stats_updated)
        self.signals.error_occurred.connect(self._on_error_occurred)

        self.settings = QSettings("Sonopipe", "Sonopipe")
        self.wifi_store = WifiDeviceStore(self.settings)

        self.current_mode = MODE_SPEAKER
        self.chunk_frames = 960
        self.is_muted = False
        self.is_mic_muted = False
        self.saved_volume = 100
        self.saved_mic_gain = 100

        self.mic_tester = LocalMicTester()
        self.mic_test_timer = QTimer(self)
        self.mic_test_timer.setInterval(1000)
        self.mic_test_countdown = 5
        self.mic_test_timer.timeout.connect(self._on_mic_test_tick)

        self.tray_icon: Optional[QSystemTrayIcon] = None

        # Hidden background widgets for settings persistence & dialog synchronization
        self.wifi_ip_input = QLineEdit()
        self.wifi_port_spin = QSpinBox()
        self.wifi_port_spin.setRange(1024, 65535)
        self.wifi_port_spin.setValue(5555)

        self.port_spin = QSpinBox()
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setValue(DEFAULT_PORT)

        self.mic_port_spin = QSpinBox()
        self.mic_port_spin.setRange(1024, 65535)
        self.mic_port_spin.setValue(DEFAULT_MIC_PORT)

        self.backend_combo = QComboBox()
        self.backend_combo.addItems(["Auto", "Pulse", "WASAPI", "Soundcard"])
        self.source_combo = QComboBox()

        self._init_ui()
        self._apply_theme()
        self._load_saved_settings()
        self._init_tray_icon()
        self.refresh_devices()
        QTimer.singleShot(250, self._auto_reconnect_saved_wifi)

    def _init_ui(self):
        c = STUDIO
        container = QWidget(self)
        self.setCentralWidget(container)

        root_layout = QVBoxLayout(container)
        root_layout.setContentsMargins(22, 18, 22, 18)
        root_layout.setSpacing(14)

        # 1. TOP HEADER BAR: Animated Status Dot + Title + Refresh
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(0, 0, 0, 0)
        top_bar.setSpacing(10)

        self.status_dot = QLabel("●")
        self.status_dot.setFont(QFont("sans-serif", 12))
        self.status_dot.setStyleSheet(f"color: {c['muted']};")
        self._pulse_anim = QVariantAnimation(self)
        self._pulse_anim.setDuration(1200)
        self._pulse_anim.setStartValue(QColor(c["success"]))
        self._pulse_anim.setKeyValueAt(0.5, QColor("#065F46"))
        self._pulse_anim.setEndValue(QColor(c["success"]))
        self._pulse_anim.setLoopCount(-1)
        self._pulse_anim.setEasingCurve(QEasingCurve.InOutSine)
        self._pulse_anim.valueChanged.connect(
            lambda col: self.status_dot.setStyleSheet(f"color: {col.name()};")
        )
        top_bar.addWidget(self.status_dot)

        app_title = QLabel("Sonopipe")
        app_title.setFont(QFont("sans-serif", 17, QFont.Bold))
        app_title.setStyleSheet(f"color: {c['on_surface']}; letter-spacing: -0.4px;")
        top_bar.addWidget(app_title)

        ver_badge = QLabel("v1.5")
        ver_badge.setFont(QFont("monospace", 10, QFont.Bold))
        ver_badge.setStyleSheet(
            f"color: {c['primary']}; background-color: {c['surface_container_high']}; "
            f"border: 1px solid {c['outline_variant']}; padding: 3px 9px; border-radius: 10px;"
        )
        top_bar.addWidget(ver_badge)

        top_bar.addStretch()

        self.btn_refresh = QPushButton(" Refresh")
        self.btn_refresh.setIcon(svg_icon("refresh", c["on_surface_variant"], 15))
        self.btn_refresh.setIconSize(QSize(15, 15))
        self.btn_refresh.setFixedHeight(34)
        self.btn_refresh.setCursor(Qt.PointingHandCursor)
        self.btn_refresh.setToolTip("Refresh connected ADB devices")
        self.btn_refresh.setStyleSheet(
            f"QPushButton {{ background-color: {c['surface_container']}; color: {c['on_surface_variant']}; "
            f"border: 1px solid {c['outline_variant']}; border-radius: 17px; padding: 0 14px; font-size: 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {c['surface_container_high']}; color: {c['on_surface']}; border-color: {c['outline']}; }}"
        )
        self.btn_refresh.clicked.connect(lambda: self.refresh_devices())
        top_bar.addWidget(self.btn_refresh)

        root_layout.addLayout(top_bar)

        # 2. MAIN NAVIGATION TABS (Audio | Connection | Settings) with fade transition
        self.main_tabs = QTabWidget()
        self.main_tabs.setIconSize(QSize(16, 16))
        self.main_tabs.currentChanged.connect(self._animate_tab_change)

        # ================= TAB 1: AUDIO =================
        audio_tab = QWidget()
        audio_tab.setStyleSheet(f"background-color: {c['surface']};")
        audio_l = QVBoxLayout(audio_tab)
        audio_l.setContentsMargins(0, 6, 0, 0)
        audio_l.setSpacing(14)

        # Device Quick-Switch Card
        dev_card = QFrame()
        dev_card.setStyleSheet(
            f"background-color: {c['surface_container']}; "
            f"border: 1px solid {c['outline_variant']}; border-radius: 18px;"
        )
        dev_card_layout = QVBoxLayout(dev_card)
        dev_card_layout.setContentsMargins(16, 14, 16, 14)
        dev_card_layout.setSpacing(10)

        dev_row = QHBoxLayout()
        dev_row.setSpacing(8)

        phone_ico = QLabel()
        phone_ico.setFixedSize(36, 36)
        phone_ico.setAlignment(Qt.AlignCenter)
        phone_ico.setPixmap(svg_pixmap("phone", c["primary"], 18))
        phone_ico.setStyleSheet(
            f"background-color: {c['surface_container_high']}; border-radius: 18px; border: none;"
        )
        dev_row.addWidget(phone_ico)

        self.device_combo = QComboBox()
        self.device_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.device_combo.setCursor(Qt.PointingHandCursor)
        self.device_combo.currentIndexChanged.connect(self._on_device_selection_changed)
        dev_row.addWidget(self.device_combo, 1)

        self.btn_use_usb = QPushButton(" USB")
        self.btn_use_usb.setIcon(svg_icon("usb", c["on_surface"], 15))
        self.btn_use_usb.setIconSize(QSize(15, 15))
        self.btn_use_usb.setFixedHeight(36)
        self.btn_use_usb.setCursor(Qt.PointingHandCursor)
        self.btn_use_usb.setToolTip("Switch to wired USB connection")
        self.btn_use_usb.setStyleSheet(
            f"QPushButton {{ background-color: {c['surface_container_high']}; color: {c['on_surface']}; "
            f"border: 1px solid {c['outline_variant']}; border-radius: 18px; padding: 0 14px; font-size: 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ border-color: {c['primary']}; color: {c['primary']}; }}"
        )
        self.btn_use_usb.clicked.connect(self._switch_to_usb_mode)
        dev_row.addWidget(self.btn_use_usb)

        self.btn_quick_find = QPushButton(" Wi-Fi")
        self.btn_quick_find.setIcon(svg_icon("wifi", c["on_primary_container"], 15))
        self.btn_quick_find.setIconSize(QSize(15, 15))
        self.btn_quick_find.setFixedHeight(36)
        self.btn_quick_find.setCursor(Qt.PointingHandCursor)
        self.btn_quick_find.setToolTip("Auto-discover & connect over Wi-Fi (mDNS)")
        self.btn_quick_find.setStyleSheet(
            f"QPushButton {{ background-color: {c['primary_container']}; color: {c['on_primary_container']}; "
            f"border: 1px solid {c['primary']}; border-radius: 18px; padding: 0 14px; font-size: 12px; font-weight: 700; }}"
            f"QPushButton:hover {{ background-color: {c['primary']}; color: {c['on_primary']}; }}"
        )
        self.btn_quick_find.clicked.connect(self._auto_find_and_connect)
        dev_row.addWidget(self.btn_quick_find)

        dev_card_layout.addLayout(dev_row)

        self.lbl_device_status = QLabel("Scanning ADB devices...")
        self.lbl_device_status.setStyleSheet(f"color: {c['on_surface_variant']}; font-size: 12px; border: none;")
        dev_card_layout.addWidget(self.lbl_device_status)

        # Quick-connect chips row for remembered Wi-Fi devices
        self.quick_wifi_bar = QWidget()
        self.quick_wifi_bar.setStyleSheet("border: none; background: transparent;")
        self.quick_wifi_layout = QHBoxLayout(self.quick_wifi_bar)
        self.quick_wifi_layout.setContentsMargins(0, 2, 0, 0)
        self.quick_wifi_layout.setSpacing(8)
        self.quick_wifi_bar.setVisible(False)
        dev_card_layout.addWidget(self.quick_wifi_bar)

        audio_l.addWidget(dev_card)

        # Segmented Mode Selector
        mode_frame = QFrame()
        mode_frame.setStyleSheet(
            f"background-color: {c['surface_container_low']}; "
            f"border: 1px solid {c['outline_variant']}; border-radius: 16px;"
        )
        mode_layout = QHBoxLayout(mode_frame)
        mode_layout.setContentsMargins(5, 5, 5, 5)
        mode_layout.setSpacing(6)

        self.btn_mode_spk = QPushButton("  Speaker")
        self.btn_mode_spk.setIcon(svg_icon("speaker", c["on_surface"], 16))
        self.btn_mode_mic = QPushButton("  Microphone")
        self.btn_mode_mic.setIcon(svg_icon("mic", c["on_surface"], 16))
        self.btn_mode_dup = QPushButton("  Headset")
        self.btn_mode_dup.setIcon(svg_icon("headset", c["on_surface"], 16))

        mode_group = QButtonGroup(self)
        for idx, btn in enumerate((self.btn_mode_spk, self.btn_mode_mic, self.btn_mode_dup)):
            btn.setCheckable(True)
            btn.setFixedHeight(36)
            btn.setIconSize(QSize(16, 16))
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFont(QFont("sans-serif", 12, QFont.Bold))
            mode_group.addButton(btn, idx)
            mode_layout.addWidget(btn)

        self.btn_mode_spk.setChecked(True)
        self.btn_mode_spk.clicked.connect(lambda: self._set_mode(MODE_SPEAKER, animate=True))
        self.btn_mode_mic.clicked.connect(lambda: self._set_mode(MODE_MIC, animate=True))
        self.btn_mode_dup.clicked.connect(lambda: self._set_mode(MODE_DUPLEX, animate=True))

        audio_l.addWidget(mode_frame)

        # Audio Deck Card
        self.deck_card = QFrame()
        self.deck_card.setStyleSheet(
            f"background-color: {c['surface_container']}; "
            f"border: 1px solid {c['outline_variant']}; border-radius: 18px;"
        )

        self.deck_layout = QVBoxLayout(self.deck_card)
        self.deck_layout.setContentsMargins(18, 16, 18, 16)
        self.deck_layout.setSpacing(14)

        # Speaker Block
        self.spk_widget = QWidget()
        spk_l = QVBoxLayout(self.spk_widget)
        spk_l.setContentsMargins(0, 0, 0, 0)
        spk_l.setSpacing(8)

        spk_header = QHBoxLayout()
        lbl_spk = QLabel("OUTPUT (PC → PHONE)")
        lbl_spk.setStyleSheet(f"color: {c['muted']}; font-size: 11px; font-weight: bold; letter-spacing: 0.6px; border: none;")
        spk_header.addWidget(lbl_spk)
        spk_header.addStretch()

        self.btn_mute_spk = QPushButton()
        self.btn_mute_spk.setIcon(svg_icon("speaker", c["on_surface_variant"], 16))
        self.btn_mute_spk.setIconSize(QSize(16, 16))
        self.btn_mute_spk.setFixedSize(28, 24)
        self.btn_mute_spk.setCursor(Qt.PointingHandCursor)
        self.btn_mute_spk.setStyleSheet("background: transparent; border: none;")
        self.btn_mute_spk.clicked.connect(self._toggle_mute)
        spk_header.addWidget(self.btn_mute_spk)

        self.lbl_vol_val = QLabel("100%")
        self.lbl_vol_val.setFont(QFont("monospace", 11, QFont.Bold))
        self.lbl_vol_val.setStyleSheet(f"color: {c['on_surface']}; border: none;")
        spk_header.addWidget(self.lbl_vol_val)
        spk_l.addLayout(spk_header)

        self.vol_slider = QSlider(Qt.Horizontal)
        self.vol_slider.setRange(0, 150)
        self.vol_slider.setValue(100)
        self.vol_slider.setCursor(Qt.PointingHandCursor)
        self.vol_slider.valueChanged.connect(self._on_volume_changed)
        spk_l.addWidget(self.vol_slider)

        self.spk_meter = MinimalLedMeter(is_stereo=True)
        spk_l.addWidget(self.spk_meter)

        self.deck_layout.addWidget(self.spk_widget)

        self.deck_divider = QFrame()
        self.deck_divider.setFrameShape(QFrame.HLine)
        self.deck_divider.setStyleSheet(f"color: {c['outline_variant']}; margin: 2px 0;")
        self.deck_layout.addWidget(self.deck_divider)

        # Microphone Block
        self.mic_widget = QWidget()
        mic_l = QVBoxLayout(self.mic_widget)
        mic_l.setContentsMargins(0, 0, 0, 0)
        mic_l.setSpacing(8)

        mic_header = QHBoxLayout()
        lbl_mic = QLabel("INPUT (PHONE MIC → PC)")
        lbl_mic.setStyleSheet(f"color: {c['muted']}; font-size: 11px; font-weight: bold; letter-spacing: 0.6px; border: none;")
        mic_header.addWidget(lbl_mic)
        mic_header.addStretch()

        self.btn_mic_mute = QPushButton()
        self.btn_mic_mute.setIcon(svg_icon("mic", c["on_surface_variant"], 16))
        self.btn_mic_mute.setIconSize(QSize(16, 16))
        self.btn_mic_mute.setFixedSize(28, 24)
        self.btn_mic_mute.setCursor(Qt.PointingHandCursor)
        self.btn_mic_mute.setStyleSheet("background: transparent; border: none;")
        self.btn_mic_mute.clicked.connect(self._toggle_mic_mute)
        mic_header.addWidget(self.btn_mic_mute)

        self.lbl_mic_gain = QLabel("100%")
        self.lbl_mic_gain.setFont(QFont("monospace", 11, QFont.Bold))
        self.lbl_mic_gain.setStyleSheet(f"color: {c['on_surface']}; border: none;")
        mic_header.addWidget(self.lbl_mic_gain)
        mic_l.addLayout(mic_header)

        self.mic_gain_slider = QSlider(Qt.Horizontal)
        self.mic_gain_slider.setRange(0, 200)
        self.mic_gain_slider.setValue(100)
        self.mic_gain_slider.setCursor(Qt.PointingHandCursor)
        self.mic_gain_slider.valueChanged.connect(self._on_mic_gain_changed)
        mic_l.addWidget(self.mic_gain_slider)

        self.mic_meter = MinimalLedMeter(is_stereo=False)
        mic_l.addWidget(self.mic_meter)

        mic_tools = QHBoxLayout()
        mic_tools.setContentsMargins(0, 4, 0, 0)
        mic_tools.setSpacing(10)

        lbl_gate = QLabel("Noise Gate:")
        lbl_gate.setStyleSheet(f"color: {c['muted']}; font-size: 12px; border: none;")
        mic_tools.addWidget(lbl_gate)

        self.combo_noise_gate = QComboBox()
        self.combo_noise_gate.addItem("Off", 0.0)
        self.combo_noise_gate.addItem("Low (-42 dB)", 0.008)
        self.combo_noise_gate.addItem("Med (-36 dB)", 0.016)
        self.combo_noise_gate.addItem("High (-24 dB)", 0.060)
        self.combo_noise_gate.setCursor(Qt.PointingHandCursor)
        self.combo_noise_gate.setStyleSheet("font-size: 12px; padding: 4px 10px;")
        self.combo_noise_gate.currentIndexChanged.connect(self._on_noise_gate_changed)
        mic_tools.addWidget(self.combo_noise_gate)

        mic_tools.addStretch()

        self.btn_mic_test = QPushButton(" Test Mic")
        self.btn_mic_test.setIcon(svg_icon("headset", c["primary"], 15))
        self.btn_mic_test.setIconSize(QSize(15, 15))
        self.btn_mic_test.setFixedHeight(32)
        self.btn_mic_test.setCursor(Qt.PointingHandCursor)
        self.btn_mic_test.setToolTip("Listen to your phone's microphone locally in PC headphones for 5 seconds")
        self.btn_mic_test.setStyleSheet(
            f"background-color: {c['surface_container_high']}; color: {c['primary']}; "
            f"border: 1px solid {c['outline_variant']}; border-radius: 16px; font-weight: bold; font-size: 12px; padding: 0 14px;"
        )
        self.btn_mic_test.clicked.connect(self._toggle_mic_test)
        mic_tools.addWidget(self.btn_mic_test)

        mic_l.addLayout(mic_tools)
        self.deck_layout.addWidget(self.mic_widget)
        audio_l.addWidget(self.deck_card)

        audio_l.addStretch()

        # Hero Action Pill Button
        self.btn_toggle = QPushButton("  START STREAMING")
        self.btn_toggle.setIcon(svg_icon("play", c["on_primary"], 18))
        self.btn_toggle.setIconSize(QSize(18, 18))
        self.btn_toggle.setFixedHeight(50)
        self.btn_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_toggle.setFont(QFont("sans-serif", 13, QFont.Bold))
        self.btn_toggle.setStyleSheet(
            f"QPushButton {{ background-color: {c['primary']}; color: {c['on_primary']}; "
            "border-radius: 25px; border: none; letter-spacing: 0.4px; }}"
            f"QPushButton:hover {{ background-color: #7DD3FC; }}"
        )
        self.btn_toggle.clicked.connect(self.toggle_streaming)
        audio_l.addWidget(self.btn_toggle)

        self.lbl_telemetry = QLabel("Ready • Press Start Streaming")
        self.lbl_telemetry.setAlignment(Qt.AlignCenter)
        self.lbl_telemetry.setFont(QFont("monospace", 10))
        self.lbl_telemetry.setStyleSheet(f"color: {c['muted']};")
        audio_l.addWidget(self.lbl_telemetry)

        self.main_tabs.addTab(audio_tab, svg_icon("headset", c["on_surface"], 16), " Audio")

        # ================= TAB 2: CONNECTION =================
        conn_tab = QWidget()
        conn_tab.setStyleSheet(f"background-color: {c['surface']};")
        conn_l = QVBoxLayout(conn_tab)
        conn_l.setContentsMargins(0, 6, 0, 0)
        conn_l.setSpacing(12)

        # Wired USB Card
        usb_card = QFrame()
        usb_card.setStyleSheet(
            f"background-color: {c['surface_container']}; "
            f"border: 1px solid {c['outline_variant']}; border-radius: 18px;"
        )
        usb_l = QVBoxLayout(usb_card)
        usb_l.setContentsMargins(16, 14, 16, 14)
        usb_l.setSpacing(10)

        lbl_usb_hdr = QLabel("WIRED USB")
        lbl_usb_hdr.setStyleSheet(f"color: {c['muted']}; font-size: 11px; font-weight: bold; letter-spacing: 0.6px; border: none;")
        usb_l.addWidget(lbl_usb_hdr)

        usb_btns = QHBoxLayout()
        usb_btns.setSpacing(10)

        btn_usb_mode = QPushButton(" Use USB")
        btn_usb_mode.setIcon(svg_icon("usb", c["on_surface"], 15))
        btn_usb_mode.setFixedHeight(36)
        btn_usb_mode.setCursor(Qt.PointingHandCursor)
        btn_usb_mode.setStyleSheet(self._studio_btn_style())
        btn_usb_mode.clicked.connect(self._switch_to_usb_mode)
        usb_btns.addWidget(btn_usb_mode)

        btn_usb_wifi = QPushButton(" USB → Wi-Fi")
        btn_usb_wifi.setIcon(svg_icon("zap", c["on_surface"], 15))
        btn_usb_wifi.setFixedHeight(36)
        btn_usb_wifi.setCursor(Qt.PointingHandCursor)
        btn_usb_wifi.setStyleSheet(self._studio_btn_style())
        btn_usb_wifi.clicked.connect(self._auto_switch_usb_to_wifi)
        usb_btns.addWidget(btn_usb_wifi)

        btn_apk = QPushButton(" Install APK")
        btn_apk.setIcon(svg_icon("download", c["on_primary_container"], 15))
        btn_apk.setFixedHeight(36)
        btn_apk.setCursor(Qt.PointingHandCursor)
        btn_apk.setStyleSheet(self._studio_btn_style(accent=True))
        btn_apk.clicked.connect(self._on_install_apk_clicked)
        usb_btns.addWidget(btn_apk)

        usb_l.addLayout(usb_btns)
        conn_l.addWidget(usb_card)

        # Wi-Fi Direct / Pairing Card
        wifi_card = QFrame()
        wifi_card.setStyleSheet(
            f"background-color: {c['surface_container']}; "
            f"border: 1px solid {c['outline_variant']}; border-radius: 18px;"
        )
        wf_l = QVBoxLayout(wifi_card)
        wf_l.setContentsMargins(16, 14, 16, 14)
        wf_l.setSpacing(10)

        lbl_wf_hdr = QLabel("WIRELESS ADB (WI-FI)")
        lbl_wf_hdr.setStyleSheet(f"color: {c['muted']}; font-size: 11px; font-weight: bold; letter-spacing: 0.6px; border: none;")
        wf_l.addWidget(lbl_wf_hdr)

        wf_actions = QHBoxLayout()
        wf_actions.setSpacing(10)

        btn_wf_find = QPushButton(" Auto-Find")
        btn_wf_find.setIcon(svg_icon("zap", c["on_primary_container"], 15))
        btn_wf_find.setFixedHeight(36)
        btn_wf_find.setCursor(Qt.PointingHandCursor)
        btn_wf_find.setStyleSheet(self._studio_btn_style(accent=True))
        btn_wf_find.clicked.connect(self._auto_find_and_connect)
        wf_actions.addWidget(btn_wf_find)

        btn_wf_qr = QPushButton(" QR Pair")
        btn_wf_qr.setIcon(svg_icon("qr", c["on_surface"], 15))
        btn_wf_qr.setFixedHeight(36)
        btn_wf_qr.setCursor(Qt.PointingHandCursor)
        btn_wf_qr.setStyleSheet(self._studio_btn_style())
        btn_wf_qr.clicked.connect(lambda: WirelessQrDialog(self.adb, parent=self).exec())
        wf_actions.addWidget(btn_wf_qr)

        btn_wf_code = QPushButton(" 6-Digit Code")
        btn_wf_code.setIcon(svg_icon("key", c["on_surface"], 15))
        btn_wf_code.setFixedHeight(36)
        btn_wf_code.setCursor(Qt.PointingHandCursor)
        btn_wf_code.setStyleSheet(self._studio_btn_style())
        btn_wf_code.clicked.connect(
            lambda: WirelessPairDialog(self.adb, default_ip=self.wifi_ip_input.text().strip(), parent=self).exec()
        )
        wf_actions.addWidget(btn_wf_code)
        wf_l.addLayout(wf_actions)

        manual_row = QHBoxLayout()
        manual_row.setSpacing(8)
        self.wifi_ip_input.setPlaceholderText("Phone IP (e.g. 192.168.1.50)")
        manual_row.addWidget(self.wifi_ip_input, 1)
        self.wifi_port_spin.setFixedWidth(92)
        manual_row.addWidget(self.wifi_port_spin)
        btn_wf_conn = QPushButton("Connect")
        btn_wf_conn.setFixedHeight(38)
        btn_wf_conn.setCursor(Qt.PointingHandCursor)
        btn_wf_conn.setStyleSheet(
            f"QPushButton {{ background-color: {c['primary']}; color: {c['on_primary']}; "
            "border: none; border-radius: 19px; padding: 0 18px; font-size: 12px; font-weight: 700; }}"
            "QPushButton:hover { background-color: #7DD3FC; }"
        )
        btn_wf_conn.clicked.connect(self._connect_wireless_adb)
        manual_row.addWidget(btn_wf_conn)
        wf_l.addLayout(manual_row)

        conn_l.addWidget(wifi_card)

        # Remembered Wi-Fi Devices List
        lbl_saved = QLabel("REMEMBERED WI-FI DEVICES")
        lbl_saved.setStyleSheet(f"color: {c['muted']}; font-size: 11px; font-weight: bold; letter-spacing: 0.6px;")
        conn_l.addWidget(lbl_saved)

        saved_scroll = QScrollArea()
        saved_scroll.setWidgetResizable(True)
        saved_scroll.setFrameShape(QFrame.NoFrame)
        saved_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        saved_scroll.viewport().setStyleSheet("background: transparent;")
        self.saved_tab_container = QWidget()
        self.saved_tab_container.setStyleSheet("background: transparent;")
        self.saved_tab_layout = QVBoxLayout(self.saved_tab_container)
        self.saved_tab_layout.setContentsMargins(0, 0, 4, 0)
        self.saved_tab_layout.setSpacing(8)
        saved_scroll.setWidget(self.saved_tab_container)
        conn_l.addWidget(saved_scroll, 1)

        self.main_tabs.addTab(conn_tab, svg_icon("usb", c["on_surface"], 16), " Connection")

        # ================= TAB 3: SETTINGS =================
        settings_tab = QWidget()
        settings_tab.setStyleSheet(f"background-color: {c['surface']};")
        st_l = QVBoxLayout(settings_tab)
        st_l.setContentsMargins(0, 6, 0, 0)
        st_l.setSpacing(14)

        aud_cfg_card = QFrame()
        aud_cfg_card.setStyleSheet(
            f"background-color: {c['surface_container']}; "
            f"border: 1px solid {c['outline_variant']}; border-radius: 18px;"
        )
        ac_l = QVBoxLayout(aud_cfg_card)
        ac_l.setContentsMargins(16, 14, 16, 14)
        ac_l.setSpacing(10)

        lbl_src = QLabel("PC AUDIO CAPTURE SOURCE")
        lbl_src.setStyleSheet(f"color: {c['muted']}; font-size: 11px; font-weight: bold; letter-spacing: 0.6px; border: none;")
        ac_l.addWidget(lbl_src)

        self._populate_audio_sources()
        ac_l.addWidget(self.source_combo)

        lbl_lat = QLabel("LATENCY BUFFER PRESET")
        lbl_lat.setStyleSheet(f"color: {c['muted']}; font-size: 11px; font-weight: bold; letter-spacing: 0.6px; border: none;")
        ac_l.addWidget(lbl_lat)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(10)
        self.btn_p10 = QPushButton("10 ms (Low)")
        self.btn_p20 = QPushButton("20 ms (Default)")
        self.btn_p40 = QPushButton("40 ms (Safe)")
        for b, frames in ((self.btn_p10, 480), (self.btn_p20, 960), (self.btn_p40, 1920)):
            b.setCheckable(True)
            b.setFixedHeight(36)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _, f=frames: self._set_latency_preset(f))
            preset_row.addWidget(b)
        self.btn_p20.setChecked(True)
        ac_l.addLayout(preset_row)
        st_l.addWidget(aud_cfg_card)

        net_card = QFrame()
        net_card.setStyleSheet(
            f"background-color: {c['surface_container']}; "
            f"border: 1px solid {c['outline_variant']}; border-radius: 18px;"
        )
        nc_l = QVBoxLayout(net_card)
        nc_l.setContentsMargins(16, 14, 16, 14)
        nc_l.setSpacing(10)

        lbl_ports = QLabel("NETWORK PORTS & TOOLS")
        lbl_ports.setStyleSheet(f"color: {c['muted']}; font-size: 11px; font-weight: bold; letter-spacing: 0.6px; border: none;")
        nc_l.addWidget(lbl_ports)

        port_grid = QGridLayout()
        port_grid.setSpacing(10)
        port_grid.addWidget(QLabel("Speaker TCP Port:"), 0, 0)
        port_grid.addWidget(self.port_spin, 0, 1)
        port_grid.addWidget(QLabel("Microphone TCP Port:"), 1, 0)
        port_grid.addWidget(self.mic_port_spin, 1, 1)
        nc_l.addLayout(port_grid)

        tools_row = QHBoxLayout()
        tools_row.setSpacing(10)
        btn_copy_cmd = QPushButton(" Copy ADB Forward")
        btn_copy_cmd.setIcon(svg_icon("copy", c["on_surface"], 15))
        btn_copy_cmd.setFixedHeight(36)
        btn_copy_cmd.setCursor(Qt.PointingHandCursor)
        btn_copy_cmd.setStyleSheet(self._studio_btn_style())
        btn_copy_cmd.clicked.connect(self._copy_forward_command)
        tools_row.addWidget(btn_copy_cmd)

        btn_guide = QPushButton(" Wireless Guide")
        btn_guide.setIcon(svg_icon("book", c["on_surface"], 15))
        btn_guide.setFixedHeight(36)
        btn_guide.setCursor(Qt.PointingHandCursor)
        btn_guide.setStyleSheet(self._studio_btn_style())
        btn_guide.clicked.connect(self._open_wireless_guide)
        tools_row.addWidget(btn_guide)
        nc_l.addLayout(tools_row)

        st_l.addWidget(net_card)
        st_l.addStretch()

        self.main_tabs.addTab(settings_tab, svg_icon("settings", c["on_surface"], 16), " Settings")

        root_layout.addWidget(self.main_tabs, 1)

        # Initialize view state for the default mode
        self._set_mode(MODE_SPEAKER, animate=False)

    def _animate_tab_change(self, index: int):
        w = self.main_tabs.widget(index)
        if w is None:
            return
        end_pos = w.pos()
        start_pos = QPoint(end_pos.x(), end_pos.y() + 8)
        anim = QPropertyAnimation(w, b"pos", self)
        anim.setDuration(130)
        anim.setStartValue(start_pos)
        anim.setEndValue(end_pos)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.start(QPropertyAnimation.DeleteWhenStopped)
        self._tab_anim = anim

    def _animate_deck(self):
        end_pos = self.deck_card.pos()
        start_pos = QPoint(end_pos.x(), end_pos.y() + 6)
        anim = QPropertyAnimation(self.deck_card, b"pos", self)
        anim.setDuration(120)
        anim.setStartValue(start_pos)
        anim.setEndValue(end_pos)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.start(QPropertyAnimation.DeleteWhenStopped)
        self._deck_anim = anim

    @staticmethod
    def _studio_btn_style(accent: bool = False) -> str:
        c = STUDIO
        if accent:
            return (
                f"QPushButton {{ background-color: {c['primary_container']}; color: {c['on_primary_container']}; "
                f"border: 1px solid {c['primary']}; border-radius: 18px; padding: 0 14px; font-size: 12px; font-weight: 700; }}"
                f"QPushButton:hover {{ background-color: {c['primary']}; color: {c['on_primary']}; }}"
            )
        return (
            f"QPushButton {{ background-color: {c['surface_container_high']}; color: {c['on_surface']}; "
            f"border: 1px solid {c['outline_variant']}; border-radius: 18px; padding: 0 14px; font-size: 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {c['surface_container_highest']}; border-color: {c['outline']}; }}"
        )

    def _populate_audio_sources(self):
        self.source_combo.clear()
        devs = list_audio_devices("auto")
        if not devs:
            self.source_combo.addItem("Default Audio Loopback", "")
            return
        for d in devs:
            if "sonopipe" in d.id.lower():
                continue
            self.source_combo.addItem(d.name, d.id)

    def _set_latency_preset(self, frames: int):
        self._on_preset_changed(frames)
        self.btn_p10.setChecked(frames == 480)
        self.btn_p20.setChecked(frames == 960)
        self.btn_p40.setChecked(frames == 1920)

    def _apply_theme(self):
        c = STUDIO
        self.setStyleSheet(
            studio_base_stylesheet()
            + f"""
            QPushButton[checkable="true"] {{
                background-color: transparent;
                color: {c['on_surface_variant']};
                border: none;
                border-radius: 12px;
            }}
            QPushButton[checkable="true"]:hover {{
                background-color: {c['surface_container_high']};
            }}
            QPushButton[checkable="true"]:checked {{
                background-color: {c['primary_container']};
                color: {c['on_primary_container']};
                border: 1px solid {c['primary']};
            }}
            QSlider::groove:horizontal {{
                height: 6px;
                background: {c['surface_container_highest']};
                border-radius: 3px;
            }}
            QSlider::sub-page:horizontal {{
                background: {c['primary']};
                border-radius: 3px;
            }}
            QSlider::handle:horizontal {{
                background: {c['on_surface']};
                border: 2px solid {c['primary']};
                width: 16px;
                height: 16px;
                margin-top: -6px;
                margin-bottom: -6px;
                border-radius: 9px;
            }}
            """
        )

    def _open_wifi_dialog(self):
        self.main_tabs.setCurrentIndex(1)

    def _set_mode(self, mode: str, animate: bool = False):
        self.current_mode = mode
        if mode == MODE_SPEAKER:
            self.spk_widget.setVisible(True)
            self.deck_divider.setVisible(False)
            self.mic_widget.setVisible(False)
            self.btn_toggle.setText("  START SPEAKER STREAM")
        elif mode == MODE_MIC:
            self.spk_widget.setVisible(False)
            self.deck_divider.setVisible(False)
            self.mic_widget.setVisible(True)
            self.btn_toggle.setText("  START MICROPHONE")
        else:  # MODE_DUPLEX
            self.spk_widget.setVisible(True)
            self.deck_divider.setVisible(True)
            self.mic_widget.setVisible(True)
            self.btn_toggle.setText("  START HEADSET DUPLEX")
        if animate:
            self._animate_deck()

    def refresh_devices(self, select_serial: Optional[str] = None):
        c = MD3
        prev_serial = select_serial or (self.device_combo.currentData() or "")
        self.device_combo.clear()
        if not self.adb.is_available():
            self.device_combo.addItem("⚠ ADB not found in PATH", "")
            self.lbl_device_status.setText("Install android-tools or check PATH")
            self.status_dot.setStyleSheet(f"color: {c['error']};")
            self._refresh_quick_wifi_bar()
            self._refresh_saved_tab()
            return

        devices = self.adb.list_devices()
        if not devices:
            self.device_combo.addItem("○ No devices connected", "")
            self.lbl_device_status.setText("Plug in USB, click ⚡ Auto, or tap a saved Wi-Fi chip")
            self.status_dot.setStyleSheet(f"color: {c['muted']};")
            self._refresh_quick_wifi_bar()
            self._refresh_saved_tab()
            return

        active_count = 0
        select_idx = -1
        first_usb_idx = -1
        first_active_idx = -1
        for idx, dev in enumerate(devices):
            is_wifi = ":" in dev.serial
            tag = " [Wi-Fi]" if is_wifi else " [USB]"
            name = dev.model or ("Wireless Device" if is_wifi else "Android Device")
            state_warning = f" — ⚠ {dev.state.upper()}" if dev.state != "device" else ""
            label = f"{name}{tag} ({dev.serial}){state_warning}"
            self.device_combo.addItem(label, dev.serial)
            if prev_serial and dev.serial == prev_serial:
                select_idx = idx
            if dev.state == "device":
                active_count += 1
                if first_active_idx == -1:
                    first_active_idx = idx
                if not is_wifi and first_usb_idx == -1:
                    first_usb_idx = idx
                # Automatically remember any connected Wi-Fi device
                if is_wifi:
                    host, p_str = dev.serial.rsplit(":", 1)
                    try:
                        port = int(p_str)
                    except ValueError:
                        port = 5555
                    self.wifi_store.save_device(host, port, model=dev.model)

        if select_idx == -1:
            if first_usb_idx != -1:
                select_idx = first_usb_idx
            elif first_active_idx != -1:
                select_idx = first_active_idx
            else:
                select_idx = 0

        self.device_combo.blockSignals(True)
        self.device_combo.setCurrentIndex(select_idx)
        self.device_combo.blockSignals(False)
        self._update_device_status_label(len(devices))

        if active_count > 0:
            self.status_dot.setStyleSheet(
                f"color: {c['success']};" if (self.streamer or self.mic_receiver) else f"color: {c['primary']};"
            )
        else:
            self.status_dot.setStyleSheet(f"color: {c['warning']};")

        self._refresh_quick_wifi_bar()
        self._refresh_saved_tab()

    def _refresh_saved_tab(self):
        """Render remembered Wi-Fi device cards inside the Connection tab."""
        c = STUDIO
        while self.saved_tab_layout.count():
            item = self.saved_tab_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        active_serials = {
            self.device_combo.itemData(i)
            for i in range(self.device_combo.count())
            if self.device_combo.itemData(i)
        }
        saved = self.wifi_store.list_devices()
        if not saved:
            lbl = QLabel("No remembered Wi-Fi devices yet.")
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setStyleSheet(f"color: {c['muted']}; font-size: 12px; padding: 16px;")
            self.saved_tab_layout.addWidget(lbl)
            self.saved_tab_layout.addStretch()
            return

        for dev in saved:
            host = dev["host"]
            port = int(dev.get("port", 5555))
            serial = f"{host}:{port}"
            model = dev.get("model") or "Android Wi-Fi"
            auto_conn = bool(dev.get("auto_connect", True))
            is_connected = serial in active_serials

            card = QFrame()
            card.setStyleSheet(
                f"background-color: {c['surface_container']}; "
                f"border: 1px solid {c['primary'] if is_connected else c['outline_variant']}; "
                "border-radius: 16px;"
            )
            row = QHBoxLayout(card)
            row.setContentsMargins(14, 10, 12, 10)
            row.setSpacing(10)

            info_col = QVBoxLayout()
            info_col.setSpacing(2)
            name_lbl = QLabel(f"{model}  {'●' if is_connected else ''}")
            name_lbl.setStyleSheet(
                f"color: {c['success'] if is_connected else c['on_surface']}; "
                "font-weight: 700; font-size: 13px; border: none;"
            )
            info_col.addWidget(name_lbl)

            addr_lbl = QLabel(serial)
            addr_lbl.setStyleSheet(f"color: {c['muted']}; font-family: {c['font_mono']}; font-size: 11px; border: none;")
            info_col.addWidget(addr_lbl)
            row.addLayout(info_col, 1)

            btn_auto = QPushButton("Auto" if auto_conn else "Manual")
            btn_auto.setCheckable(True)
            btn_auto.setChecked(auto_conn)
            btn_auto.setFixedHeight(30)
            btn_auto.setCursor(Qt.PointingHandCursor)
            btn_auto.setStyleSheet(
                f"QPushButton {{ background-color: {c['surface_container_high']}; color: {c['muted']}; "
                f"border: 1px solid {c['outline_variant']}; border-radius: 15px; padding: 0 10px; font-size: 11px; font-weight: 600; }}"
                f"QPushButton:checked {{ background-color: {c['primary_container']}; color: {c['on_primary_container']}; border-color: {c['primary']}; }}"
            )
            btn_auto.clicked.connect(lambda checked, s=serial: self._toggle_saved_auto(s, checked))
            row.addWidget(btn_auto)

            btn_act = QPushButton("Disconnect" if is_connected else "Connect")
            btn_act.setFixedHeight(30)
            btn_act.setCursor(Qt.PointingHandCursor)
            btn_act.setStyleSheet(self._studio_btn_style(accent=not is_connected))
            if is_connected:
                btn_act.clicked.connect(lambda _, s=serial: self._disconnect_wifi_target(s))
            else:
                btn_act.clicked.connect(lambda _, h=host, p=port: self._quick_connect_saved(h, p))
            row.addWidget(btn_act)

            btn_del = QPushButton()
            btn_del.setIcon(svg_icon("trash", c["muted"], 14))
            btn_del.setIconSize(QSize(14, 14))
            btn_del.setFixedSize(30, 30)
            btn_del.setCursor(Qt.PointingHandCursor)
            btn_del.setToolTip("Forget device")
            btn_del.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; border-radius: 15px; }}"
                f"QPushButton:hover {{ background-color: {c['error_container']}; }}"
            )
            btn_del.clicked.connect(lambda _, s=serial: self._forget_saved_device(s))
            row.addWidget(btn_del)

            self.saved_tab_layout.addWidget(card)

        self.saved_tab_layout.addStretch()

    def _toggle_saved_auto(self, serial: str, enabled: bool):
        self.wifi_store.set_auto_connect(serial, enabled)
        self._refresh_saved_tab()

    def _forget_saved_device(self, serial: str):
        self.wifi_store.remove_device(serial)
        self._refresh_quick_wifi_bar()
        self._refresh_saved_tab()

    def _disconnect_wifi_target(self, serial: str):
        self.adb.disconnect_wireless(serial)
        self.refresh_devices()

    def _on_device_selection_changed(self, _index: int):
        self._update_device_status_label()

    def _update_device_status_label(self, total_devices: Optional[int] = None):
        selected_serial = self.device_combo.currentData() or ""
        if ":" in selected_serial:
            self.lbl_device_status.setText(f"Connected wirelessly via Wi-Fi ({selected_serial})")
        elif selected_serial:
            self.lbl_device_status.setText(f"Connected via USB cable ({selected_serial})")
        elif total_devices is not None:
            self.lbl_device_status.setText(f"Detected {total_devices} device(s)")

    def _refresh_quick_wifi_bar(self):
        """Show 1-click MD3 chips for remembered Wi-Fi devices not currently connected."""
        c = MD3
        while self.quick_wifi_layout.count():
            item = self.quick_wifi_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        active_serials = {
            self.device_combo.itemData(i)
            for i in range(self.device_combo.count())
            if self.device_combo.itemData(i)
        }
        saved = [
            d for d in self.wifi_store.list_devices()
            if d.get("serial") not in active_serials
        ]

        if not saved:
            self.quick_wifi_bar.setVisible(False)
            return

        lbl = QLabel("Saved:")
        lbl.setStyleSheet(f"color: {c['muted']}; font-size: 11px; font-weight: 600; border: none;")
        self.quick_wifi_layout.addWidget(lbl)

        for dev in saved[:2]:
            host = dev["host"]
            port = int(dev.get("port", 5555))
            name = dev.get("model") or host
            short_name = name if len(name) <= 16 else name[:15] + "…"
            chip = QPushButton(f" {short_name}")
            chip.setIcon(svg_icon("wifi", c["primary"], 13))
            chip.setIconSize(QSize(13, 13))
            chip.setFixedHeight(28)
            chip.setCursor(Qt.PointingHandCursor)
            chip.setToolTip(f"Connect to {name} ({host}:{port})")
            chip.setStyleSheet(
                f"QPushButton {{ background-color: {c['surface_container_high']}; color: {c['primary']}; "
                f"border: 1px solid {c['outline_variant']}; border-radius: 14px; "
                "padding: 0 12px; font-size: 11px; font-weight: 600; }}"
                f"QPushButton:hover {{ background-color: {c['primary_container']}; color: {c['on_primary_container']}; }}"
            )
            chip.clicked.connect(lambda _, h=host, p=port: self._quick_connect_saved(h, p))
            self.quick_wifi_layout.addWidget(chip)

        self.quick_wifi_layout.addStretch()
        self.quick_wifi_bar.setVisible(True)

    def _quick_connect_saved(self, host: str, port: int):
        self.lbl_device_status.setText(f"Connecting to {host}:{port}...")
        self._wifi_conn_worker = WifiConnectWorker(self.adb, host, port)
        self._wifi_conn_worker.finished.connect(self._on_quick_wifi_connected)
        self._wifi_conn_worker.start()

    def _on_quick_wifi_connected(self, ok: bool, msg: str, host: str, port: int):
        if ok:
            self.wifi_ip_input.setText(host)
            self.wifi_port_spin.setValue(port)
            self.wifi_store.save_device(host, port)
            self.refresh_devices(select_serial=f"{host}:{port}")
        else:
            self.refresh_devices()
            QMessageBox.warning(self, "Connection Failed", f"Could not connect to {host}:{port}:\n\n{msg}")

    def _auto_reconnect_saved_wifi(self):
        """Silently reconnect to remembered auto-connect Wi-Fi devices on startup (only if no device is connected)."""
        devices = self.adb.list_devices()
        if any(d.state == "device" for d in devices):
            return
        candidates = self.wifi_store.get_auto_connect_devices()
        if not candidates:
            return
        self.lbl_device_status.setText("Reconnecting to remembered Wi-Fi device...")
        self._auto_reconn_worker = AutoReconnectWorker(self.adb, candidates)
        self._auto_reconn_worker.finished.connect(self._on_auto_reconnect_finished)
        self._auto_reconn_worker.start()

    def _on_auto_reconnect_finished(self, connected_serial: str):
        devices = self.adb.list_devices()
        usb_dev = next((d for d in devices if ":" not in d.serial and d.state == "device"), None)
        if usb_dev:
            self.refresh_devices(select_serial=usb_dev.serial)
            return
        if connected_serial:
            host, p_str = connected_serial.rsplit(":", 1)
            self.wifi_ip_input.setText(host)
            self.wifi_port_spin.setValue(int(p_str))
            self.refresh_devices(select_serial=connected_serial)
        else:
            self.refresh_devices()

    def _switch_to_usb_mode(self):
        """Disconnect wireless ADB sessions and select the wired USB device."""
        devices = self.adb.list_devices()
        usb_devs = [d for d in devices if ":" not in d.serial and d.state == "device"]
        if not usb_devs:
            QMessageBox.information(
                self,
                "USB (Wired Mode)",
                "Подключите телефон к ПК по USB-кабелю с включённой отладкой по USB и нажмите ↻.",
            )
            self.refresh_devices()
            return
        for d in devices:
            if ":" in d.serial:
                self.adb.disconnect_wireless(d.serial)
        self.refresh_devices(select_serial=usb_devs[0].serial)

    def _auto_find_and_connect(self):
        """Discovers phone on Wi-Fi via mDNS in the background and connects immediately."""
        self.lbl_device_status.setText("Scanning Wi-Fi network via mDNS...")
        self.btn_quick_find.setEnabled(False)
        self._wifi_scan_worker = WifiScanWorker(self.adb)
        self._wifi_scan_worker.finished.connect(self._on_auto_find_finished)
        self._wifi_scan_worker.start()

    def _on_auto_find_finished(self, services: list):
        self.btn_quick_find.setEnabled(True)
        if not services:
            devices = self.adb.list_devices()
            usb_devs = [d for d in devices if ":" not in d.serial and d.state == "device"]
            if usb_devs:
                self._auto_switch_usb_to_wifi()
                return

            QMessageBox.information(
                self,
                "Auto-Find via Wi-Fi",
                "No Wireless ADB devices found on local Wi-Fi.\n\n"
                "1. Make sure phone is on the same Wi-Fi network.\n"
                "2. Ensure 'Wireless Debugging' is ON in Developer options.\n"
                "3. Or click 📶 Wi-Fi → QR Pair / 6-Digit Code."
            )
            self.refresh_devices()
            return

        srv_name, _, ip_port = services[0]
        if ":" in ip_port:
            host, port_str = ip_port.split(":", 1)
            port = int(port_str)
        else:
            host, port = ip_port, 5555

        self.wifi_ip_input.setText(host)
        self.wifi_port_spin.setValue(port)
        self._quick_connect_saved(host, port)

    # Alias for compatibility with settings dialog
    _auto_find_mdns = _auto_find_and_connect

    def _auto_switch_usb_to_wifi(self):
        devices = self.adb.list_devices()
        usb_devices = [d for d in devices if ":" not in d.serial and d.state == "device"]
        if not usb_devices:
            QMessageBox.warning(self, "No USB Device", "Please connect phone via USB first.")
            return

        target_dev = usb_devices[0]
        target_serial = target_dev.serial
        ip = self.adb.get_device_wlan_ip(target_serial)
        if not ip:
            QMessageBox.warning(self, "IP Not Found", "Could not detect phone Wi-Fi IP.")
            return

        self.adb.enable_tcpip(5555, serial=target_serial)
        ok, _ = self.adb.connect_wireless(ip, 5555)
        if ok:
            self.wifi_ip_input.setText(ip)
            self.wifi_port_spin.setValue(5555)
            self.wifi_store.save_device(ip, 5555, model=target_dev.model)
            self.refresh_devices(select_serial=f"{ip}:5555")
            QMessageBox.information(
                self,
                "Wireless Connected",
                f"Connected wirelessly to {ip}:5555 and remembered this device!\nYou can now unplug USB.",
            )
        else:
            self.refresh_devices()

    def _open_settings_dialog(self):
        dlg = SettingsDialog(self)
        dlg.exec()

    def toggle_streaming(self):
        is_active = (self.streamer and self.streamer.is_running) or (self.mic_receiver and self.mic_receiver.is_running)
        if is_active:
            self.stop_streaming()
        else:
            self.start_streaming()

    def start_streaming(self):
        port = self.port_spin.value()
        mic_port = self.mic_port_spin.value()
        selected_serial = self.device_combo.currentData() or None

        if not selected_serial:
            QMessageBox.warning(
                self,
                "No Device Selected",
                "Please connect an Android phone via USB or Wireless ADB before starting the stream.",
            )
            return

        for dev in self.adb.list_devices():
            if dev.serial == selected_serial and dev.state != "device":
                QMessageBox.warning(
                    self,
                    "Device Offline or Unauthorized",
                    f"Selected device '{selected_serial}' is currently {dev.state.upper()}.\n\n"
                    "• If using Wireless ADB, make sure phone screen is awake and reconnect.\n"
                    "• If prompt appears on phone, tap 'Allow debugging'.",
                )
                return

        # 1. Forward ports via ADB
        if self.adb.is_available():
            if self.current_mode in (MODE_SPEAKER, MODE_DUPLEX):
                self.adb.forward_port(local_port=port, remote_port=port, serial=selected_serial)
            if self.current_mode in (MODE_MIC, MODE_DUPLEX):
                self.adb.forward_port(local_port=mic_port, remote_port=mic_port, serial=selected_serial)

        # 2. Start Speaker Streamer
        if self.current_mode in (MODE_SPEAKER, MODE_DUPLEX):
            vol = self.vol_slider.value() / 100.0
            self.streamer = AudioStreamer(
                host="127.0.0.1",
                port=port,
                sample_rate=48000,
                channels=2,
                chunk_frames=self.chunk_frames,
                volume=vol,
                backend="auto",
                on_stats_update=lambda st: self.signals.stats_updated.emit(st),
                on_error=lambda err: self.signals.error_occurred.emit(err),
            )
            try:
                self.streamer.start()
            except Exception as e:
                QMessageBox.critical(self, "Speaker Error", f"Failed to start stream: {e}")
                self.stop_streaming()
                return

        # 3. Start Microphone Receiver
        if self.current_mode in (MODE_MIC, MODE_DUPLEX):
            gain = self.mic_gain_slider.value() / 100.0
            self.mic_receiver = MicReceiver(
                host="127.0.0.1",
                port=mic_port,
                gain=gain,
                on_stats_update=lambda st: self.signals.mic_stats_updated.emit(st),
                on_error=lambda err: self.signals.error_occurred.emit(err),
            )
            gate_val = self.combo_noise_gate.currentData()
            if gate_val is not None:
                self.mic_receiver.set_noise_gate(float(gate_val))

            try:
                self.mic_receiver.start()
            except Exception as e:
                QMessageBox.critical(self, "Microphone Error", f"Failed to start microphone: {e}")
                self.stop_streaming()
                return

        self._save_settings()

        c = STUDIO
        self.btn_toggle.setText("  STOP STREAMING")
        self.btn_toggle.setIcon(svg_icon("stop", c["on_error_container"], 18))
        self.btn_toggle.setStyleSheet(
            f"QPushButton {{ background-color: {c['error_container']}; color: {c['on_error_container']}; "
            f"border-radius: 25px; border: 1px solid {c['error']}; font-weight: bold; letter-spacing: 0.4px; }}"
            f"QPushButton:hover {{ background-color: {c['error']}; color: #FFFFFF; }}"
        )
        self.status_dot.setStyleSheet(f"color: {c['success']};")
        self._pulse_anim.start()

        if self.tray_icon:
            self.tray_icon.setIcon(self._create_app_icon(True))
            self.tray_icon.setToolTip(f"Sonopipe: Streaming ({self.current_mode.upper()})")
            if hasattr(self, 'tray_act_stream'):
                self.tray_act_stream.setText("Stop Streaming")

    def stop_streaming(self):
        self._stop_mic_test()

        if self.streamer:
            self.streamer.stop()
            self.streamer = None

        if self.mic_receiver:
            self.mic_receiver.stop()
            self.mic_receiver = None

        self.spk_meter.set_levels(0.0, 0.0, 0.0, 0.0)
        self.mic_meter.set_levels(0.0, 0.0, 0.0, 0.0)

        c = STUDIO
        self._pulse_anim.stop()
        self.btn_toggle.setIcon(svg_icon("play", c["on_primary"], 18))
        self.btn_toggle.setStyleSheet(
            f"QPushButton {{ background-color: {c['primary']}; color: {c['on_primary']}; "
            "border-radius: 25px; border: none; font-weight: bold; letter-spacing: 0.4px; }}"
            f"QPushButton:hover {{ background-color: #7DD3FC; }}"
        )
        self._set_mode(self.current_mode)
        self.status_dot.setStyleSheet(f"color: {c['primary']};")
        self.lbl_telemetry.setText("Ready • Press Start Streaming")

        if self.tray_icon:
            self.tray_icon.setIcon(self._create_app_icon(False))
            self.tray_icon.setToolTip("Sonopipe: Idle")
            if hasattr(self, 'tray_act_stream'):
                self.tray_act_stream.setText("Start Streaming")

    def _on_stats_updated(self, stats: dict):
        l_rms = stats.get("left_rms", stats.get("rms_level", 0.0))
        r_rms = stats.get("right_rms", stats.get("rms_level", 0.0))
        l_peak = stats.get("left_peak", stats.get("peak_level", 0.0))
        r_peak = stats.get("right_peak", stats.get("peak_level", 0.0))
        self.spk_meter.set_levels(l_rms, r_rms, l_peak, r_peak)

        rate = stats.get("kb_per_sec", 0.0)
        uptime = int(stats.get("uptime", 0))
        mins, secs = divmod(uptime, 60)
        self.lbl_telemetry.setText(f"● Live  •  {rate:5.1f} KB/s  •  ~20 ms  •  {mins:02d}:{secs:02d}")

    def _on_mic_stats_updated(self, stats: dict):
        mic_rms = stats.get("mic_rms", 0.0)
        mic_peak = stats.get("mic_peak", 0.0)
        self.mic_meter.set_levels(mic_rms, 0.0, mic_peak, 0.0)

        if self.current_mode == MODE_MIC:
            rate = stats.get("mic_kb_per_sec", 0.0)
            self.lbl_telemetry.setText(f"● Live Mic  •  {rate:5.1f} KB/s  •  PipeWire monitor")

    def _on_error_occurred(self, err_msg: str):
        self.stop_streaming()
        self.status_dot.setStyleSheet("color: #EF4444;")
        QMessageBox.warning(self, "Stream Interrupted", f"Transmission stopped:\n\n{err_msg}")

    def _on_volume_changed(self, value: int):
        self.lbl_vol_val.setText(f"{value}%")
        if self.streamer:
            self.streamer.volume = value / 100.0

    def _toggle_mute(self):
        c = STUDIO
        if self.is_muted:
            self.is_muted = False
            self.btn_mute_spk.setIcon(svg_icon("speaker", c["on_surface_variant"], 16))
            self.vol_slider.setValue(self.saved_volume)
        else:
            self.saved_volume = self.vol_slider.value()
            self.is_muted = True
            self.btn_mute_spk.setIcon(svg_icon("mute", c["error"], 16))
            self.vol_slider.setValue(0)

    def _on_mic_gain_changed(self, value: int):
        self.lbl_mic_gain.setText(f"{value}%")
        if self.mic_receiver:
            self.mic_receiver.set_gain(value / 100.0)

    def _toggle_mic_mute(self):
        c = STUDIO
        if self.is_mic_muted:
            self.is_mic_muted = False
            self.btn_mic_mute.setIcon(svg_icon("mic", c["on_surface_variant"], 16))
            self.mic_gain_slider.setValue(self.saved_mic_gain)
        else:
            self.saved_mic_gain = self.mic_gain_slider.value()
            self.is_mic_muted = True
            self.btn_mic_mute.setIcon(svg_icon("mic_off", c["error"], 16))
            self.mic_gain_slider.setValue(0)

    def _on_noise_gate_changed(self, idx: int):
        val = self.combo_noise_gate.currentData()
        if self.mic_receiver and val is not None:
            self.mic_receiver.set_noise_gate(float(val))

    def _toggle_mic_test(self):
        if self.mic_tester.is_active:
            self._stop_mic_test()
        else:
            if not self.mic_receiver or not self.mic_receiver.is_running:
                QMessageBox.information(
                    self,
                    "Mic Not Streaming",
                    "Please start streaming in Mic or Headset mode first to test your microphone."
                )
                return

            if self.mic_tester.start():
                self.mic_receiver.set_loopback(True, self.mic_tester.write_chunk)
                self.mic_test_countdown = 6
                self.btn_mic_test.setText(f"⏹ ({self.mic_test_countdown}s)")
                self.btn_mic_test.setStyleSheet("background-color: #991B1B; color: #FCA5A5; font-weight: bold;")
                self.mic_test_timer.start()

    def _on_mic_test_tick(self):
        self.mic_test_countdown -= 1
        if self.mic_test_countdown <= 0:
            self._stop_mic_test()
        else:
            self.btn_mic_test.setText(f"⏹ ({self.mic_test_countdown}s)")

    def _stop_mic_test(self):
        self.mic_test_timer.stop()
        self.mic_tester.stop()
        if self.mic_receiver:
            self.mic_receiver.set_loopback(False)
        self.btn_mic_test.setText("🎧 Test Mic")
        self.btn_mic_test.setStyleSheet("background-color: #1E293B; color: #38BDF8; font-weight: bold; font-size: 11px; padding: 3px 8px;")

    def _on_preset_changed(self, frames: int):
        self.chunk_frames = frames

    def _connect_wireless_adb(self):
        text = self.wifi_ip_input.text().strip()
        port = self.wifi_port_spin.value()
        if not text:
            return
        if ":" in text:
            host, port_str = text.split(":", 1)
            try:
                port = int(port_str)
                self.wifi_ip_input.setText(host)
                self.wifi_port_spin.setValue(port)
            except ValueError:
                pass
        else:
            host = text

        self._save_settings()
        ok, msg = self.adb.connect_wireless(host, port)
        if ok:
            self.wifi_store.save_device(host, port)
            self.refresh_devices(select_serial=f"{host}:{port}")
            QMessageBox.information(self, "Connected", f"Connected wirelessly to {host}:{port}!")
        else:
            self.refresh_devices()
            QMessageBox.warning(self, "Failed", f"Could not connect to {host}:{port}:\n\n{msg}")

    def _disconnect_wireless_adb(self):
        text = self.wifi_ip_input.text().strip()
        port = self.wifi_port_spin.value()
        target = f"{text}:{port}" if text else None
        self.adb.disconnect_wireless(target)
        self.refresh_devices()

    def _copy_forward_command(self):
        port = self.port_spin.value()
        mic_port = self.mic_port_spin.value()
        cmd = f"adb forward tcp:{port} tcp:{port} && adb forward tcp:{mic_port} tcp:{mic_port}"
        QApplication.clipboard().setText(cmd)
        QMessageBox.information(self, "Copied", f"Command copied to clipboard:\n\n{cmd}")

    def _on_install_apk_clicked(self):
        selected_serial = self.device_combo.currentData() or None
        self.apk_worker = ApkInstallWorker(serial=selected_serial)
        self.apk_worker.finished.connect(lambda ok, msg: QMessageBox.information(self, "APK Install", msg) if ok else QMessageBox.warning(self, "APK Install", msg))
        self.apk_worker.start()

    def _open_wireless_guide(self):
        dlg = WirelessGuideDialog(self)
        dlg.exec()

    def _create_app_icon(self, is_streaming: bool = False) -> QIcon:
        pix = QPixmap(32, 32)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        bg_col = QColor("#0284C7") if not is_streaming else QColor("#10B981")
        p.setBrush(QBrush(bg_col))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(2, 2, 28, 28, 8, 8)
        p.setPen(QPen(QColor("#FFFFFF"), 2.5))
        p.drawLine(10, 16, 10, 16)
        p.drawLine(16, 11, 16, 21)
        p.drawLine(22, 7, 22, 25)
        p.end()
        return QIcon(pix)

    def _init_tray_icon(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        self.tray_icon = QSystemTrayIcon(self._create_app_icon(False), self)
        self.tray_icon.setToolTip("Sonopipe: Idle")

        menu = QMenu()
        self.tray_act_toggle_win = menu.addAction("Show Sonopipe")
        self.tray_act_toggle_win.triggered.connect(self._toggle_window_visibility)

        menu.addSeparator()
        self.tray_act_stream = menu.addAction("Start Streaming")
        self.tray_act_stream.triggered.connect(self.toggle_streaming)

        self.tray_act_mute_spk = menu.addAction("Mute Speaker")
        self.tray_act_mute_spk.triggered.connect(self._toggle_mute)

        self.tray_act_mute_mic = menu.addAction("Mute Mic")
        self.tray_act_mute_mic.triggered.connect(self._toggle_mic_mute)

        menu.addSeparator()
        act_quit = menu.addAction("Quit Sonopipe")
        act_quit.triggered.connect(self._quit_app)

        self.tray_icon.setContextMenu(menu)
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self._toggle_window_visibility()

    def _toggle_window_visibility(self):
        if self.isVisible():
            self.hide()
            if hasattr(self, 'tray_act_toggle_win'):
                self.tray_act_toggle_win.setText("Show Sonopipe")
        else:
            self.show()
            self.raise_()
            self.activateWindow()
            if hasattr(self, 'tray_act_toggle_win'):
                self.tray_act_toggle_win.setText("Hide Sonopipe")

    def _quit_app(self):
        self._stop_mic_test()
        self._save_settings()
        self.stop_streaming()
        if self.tray_icon:
            self.tray_icon.hide()
        QApplication.quit()

    def closeEvent(self, event):
        if self.tray_icon and self.tray_icon.isVisible():
            self.hide()
            self.tray_icon.showMessage(
                "Sonopipe",
                "Sonopipe minimized to system tray. Click to restore.",
                QSystemTrayIcon.Information,
                2000
            )
            if hasattr(self, 'tray_act_toggle_win'):
                self.tray_act_toggle_win.setText("Show Sonopipe")
            event.ignore()
        else:
            self._stop_mic_test()
            self._save_settings()
            self.stop_streaming()
            event.accept()

    def _save_settings(self):
        self.settings.setValue("mode", self.current_mode)
        self.settings.setValue("volume", self.vol_slider.value())
        self.settings.setValue("mic_gain", self.mic_gain_slider.value())
        self.settings.setValue("chunk_frames", self.chunk_frames)
        self.settings.setValue("wifi_ip", self.wifi_ip_input.text().strip())
        self.settings.setValue("wifi_port", self.wifi_port_spin.value())

    def _load_saved_settings(self):
        saved_mode = self.settings.value("mode", MODE_SPEAKER)
        if saved_mode == MODE_MIC:
            self.btn_mode_mic.setChecked(True)
            self._set_mode(MODE_MIC)
        elif saved_mode == MODE_DUPLEX:
            self.btn_mode_dup.setChecked(True)
            self._set_mode(MODE_DUPLEX)
        else:
            self.btn_mode_spk.setChecked(True)
            self._set_mode(MODE_SPEAKER)

        vol = int(self.settings.value("volume", 100))
        self.vol_slider.setValue(vol)

        gain = int(self.settings.value("mic_gain", 100))
        self.mic_gain_slider.setValue(gain)

        frames = int(self.settings.value("chunk_frames", 960))
        self.chunk_frames = frames
        self._set_latency_preset(frames)

        ip = str(self.settings.value("wifi_ip", ""))
        if ip:
            self.wifi_ip_input.setText(ip)

        port = int(self.settings.value("wifi_port", 5555))
        self.wifi_port_spin.setValue(port)


def run_gui() -> int:
    os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.wayland*=false")
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()
