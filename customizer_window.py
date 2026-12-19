import math
import os
import sys
import time

from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QPoint, QPointF, QRectF
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QBrush, QPen, QLinearGradient, QPixmap, QIcon, QCursor
from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QHBoxLayout, QVBoxLayout,
    QGridLayout, QStackedWidget, QFrame
)

current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.insert(0, current_dir)

import database as db
import startup_service
from system_tools_service import apply_dwm_rounded_card, detect_display_frame_ms, start_native_window_drag
from updater_service import APP_VERSION


# Single source of truth for glass/glow theme presets shared with main.py
NOTCH_THEME_PRESETS = {
    "auto": ("Album Art Auto", "#22D3EE", "#D946EF", "Matches track cover"),
    "cyan": ("Liquid Cyan", "#22D3EE", "#3B82F6", "Ice sapphire glass"),
    "violet": ("Nebula Violet", "#A855F7", "#EC4899", "Iris & neon rose"),
    "emerald": ("Mint Emerald", "#10B981", "#34D399", "Cool aurora jade"),
    "sunset": ("Solar Amber", "#F59E0B", "#F43F5E", "Warm amber coral"),
    "mono": ("Frosted Silver", "#E2E8F0", "#94A3B8", "Clean neutral ice"),
}

_PILL_MODULE_ITEMS = [
    ("pill_show_battery", "Battery %", "Show battery level & bolt"),
    ("pill_show_face", "Living Face", "Animated companion mood"),
    ("pill_show_wave", "Sound Wave", "Live audio visualizer"),
    ("pill_show_clock", "Clock", "Compact digital time"),
    ("pill_show_privacy", "Privacy LED", "Mic / camera active dots"),
]

_COLLAPSE_DELAY_OPTIONS = [
    ("180", "Instant (0.18s)"),
    ("450", "Snappy (0.45s)"),
    ("900", "Relaxed (0.9s)"),
    ("1800", "Hold (1.8s)"),
]

_CLIP_LIMIT_OPTIONS = [("25", "25"), ("50", "50"), ("100", "100"), ("200", "200")]
_CLIP_AGE_OPTIONS = [("never", "Never"), ("1 hour", "1 Hour"), ("1 day", "1 Day"), ("7 days", "7 Days")]
_FOCUS_PRESET_OPTIONS = [("15", "15m"), ("25", "25m"), ("45", "45m"), ("60", "60m")]


def get_theme_qcolors(preset_key, album_c1=None, album_c2=None):
    """Returns (primary_QColor, secondary_QColor) for the requested theme preset."""
    key = (preset_key or "auto").lower()
    if key == "auto" and album_c1 is not None and album_c2 is not None:
        return QColor(album_c1), QColor(album_c2)
    _, hex1, hex2, _ = NOTCH_THEME_PRESETS.get(key, NOTCH_THEME_PRESETS["auto"])
    return QColor(hex1), QColor(hex2)


def _format_hotkey_label(hotkey_str):
    parts = [p.strip().capitalize() for p in (hotkey_str or "ctrl+space").split("+") if p.strip()]
    return " + ".join(parts) if parts else "Ctrl + Space"


def _make_swatch_icon(hex1, hex2):
    pix = QPixmap(16, 16)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    grad = QLinearGradient(0, 0, 16, 16)
    grad.setColorAt(0.0, QColor(hex1))
    grad.setColorAt(1.0, QColor(hex2))
    p.setBrush(QBrush(grad))
    p.setPen(QPen(QColor(255, 255, 255, 220), 1.2))
    p.drawEllipse(2, 2, 12, 12)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(0, 0, 0, 130), 1.0))
    p.drawEllipse(1, 1, 14, 14)
    p.end()
    return QIcon(pix)


class HotkeyRecorderButton(QPushButton):
    """Interactive shortcut capture button rejecting bare single keys without modifiers."""

    hotkey_captured = pyqtSignal(str)
    capture_hint = pyqtSignal(str, bool)  # (message, is_error)

    _MODIFIER_KEYS = {
        Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt,
        Qt.Key.Key_Meta, Qt.Key.Key_Super_L, Qt.Key.Key_Super_R,
    }
    _KEY_ALIASES = {
        Qt.Key.Key_Space: "space",
        Qt.Key.Key_Return: "enter",
        Qt.Key.Key_Enter: "enter",
        Qt.Key.Key_Tab: "tab",
        Qt.Key.Key_Backspace: "backspace",
        Qt.Key.Key_Insert: "insert",
        Qt.Key.Key_Delete: "delete",
        Qt.Key.Key_Home: "home",
        Qt.Key.Key_End: "end",
        Qt.Key.Key_PageUp: "page up",
        Qt.Key.Key_PageDown: "page down",
        Qt.Key.Key_Up: "up",
        Qt.Key.Key_Down: "down",
        Qt.Key.Key_Left: "left",
        Qt.Key.Key_Right: "right",
        Qt.Key.Key_QuoteLeft: "`",
    }

    def __init__(self, initial_hotkey="ctrl+space", parent=None):
        super().__init__(parent)
        self._listening = False
        self._hotkey = initial_hotkey or "ctrl+space"
        self.setFixedHeight(34)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.clicked.connect(self.start_listening)
        self._refresh_visuals()

    def set_hotkey(self, hk):
        self._hotkey = (hk or "ctrl+space").strip().lower()
        self._listening = False
        self._refresh_visuals()

    def start_listening(self):
        self._listening = True
        self._refresh_visuals()
        self.setFocus()
        self.grabKeyboard()
        self.capture_hint.emit("Press your shortcut combo (Esc cancels)", False)

    def _stop_listening(self):
        if self._listening:
            self._listening = False
            try:
                self.releaseKeyboard()
            except Exception:
                pass
            self._refresh_visuals()

    def _refresh_visuals(self):
        if self._listening:
            self.setText("Listening... Press keys")
            self.setStyleSheet("""
                QPushButton {
                    background: #FFFFFF; color: #000000;
                    border: 1.5px solid #FFFFFF; border-radius: 12px;
                    font-family: 'Segoe UI Variable Display', -apple-system, sans-serif;
                    font-size: 11.5px; font-weight: 700; padding: 0 12px;
                }
            """)
        else:
            self.setText(f"Shortcut:  {_format_hotkey_label(self._hotkey)}")
            self.setStyleSheet("""
                QPushButton {
                    background: #0D0D0D; color: #FFFFFF;
                    border: 1px solid rgba(255, 255, 255, 95); border-radius: 12px;
                    font-family: 'Segoe UI Variable Display', -apple-system, sans-serif;
                    font-size: 11.5px; font-weight: 700; padding: 0 12px;
                }
                QPushButton:hover {
                    background: #1E1E1E; color: #FFFFFF; border: 1px solid #FFFFFF;
                }
            """)

    @classmethod
    def _qt_key_to_name(cls, key):
        if key in cls._KEY_ALIASES:
            return cls._KEY_ALIASES[key]
        if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F12:
            return f"f{key - Qt.Key.Key_F1 + 1}"
        if Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            return chr(ord("a") + (key - Qt.Key.Key_A))
        if Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            return chr(ord("0") + (key - Qt.Key.Key_0))
        return None

    def keyPressEvent(self, event):
        if not self._listening:
            super().keyPressEvent(event)
            return

        key = event.key()
        if key == Qt.Key.Key_Escape:
            self._stop_listening()
            self.capture_hint.emit("Cancelled — kept previous shortcut", False)
            return

        if key in self._MODIFIER_KEYS:
            return

        key_name = self._qt_key_to_name(key)
        if not key_name:
            self.capture_hint.emit("Unsupported key — try A-Z, 0-9, Space, or F1-F12", True)
            return

        mods = event.modifiers()
        parts = []
        if mods & Qt.KeyboardModifier.ControlModifier:
            parts.append("ctrl")
        if mods & Qt.KeyboardModifier.AltModifier:
            parts.append("alt")
        if mods & Qt.KeyboardModifier.ShiftModifier:
            parts.append("shift")

        is_fn_key = key_name.startswith("f") and len(key_name) in (2, 3) and key_name[1:].isdigit()
        if not parts and not is_fn_key:
            self.capture_hint.emit("Include Ctrl, Alt, or Shift (or use F1-F12)", True)
            return

        parts.append(key_name)
        combo = "+".join(parts)
        self._stop_listening()
        self.hotkey_captured.emit(combo)

    def focusOutEvent(self, event):
        self._stop_listening()
        super().focusOutEvent(event)


class AppleStudioSlider(QWidget):
    """Custom 144Hz vector slider with continuous sub-pixel thumb tracking and click-anywhere jump."""

    valueChanged = pyqtSignal(int)
    sliderReleased = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._min = 0
        self._max = 100
        self._step = 1
        self._value = 0
        self._vis_ratio = 0.0
        self._target_ratio = 0.0
        self._down = False
        self._hovered = False
        self._last_ts = time.perf_counter()
        self.setFixedHeight(22)
        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

        self._ease_timer = QTimer(self)
        self._ease_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._ease_timer.timeout.connect(self._tick_ease)

    def setRange(self, minimum, maximum):
        self._min = int(minimum)
        self._max = max(self._min + 1, int(maximum))
        self.setValue(self._value)

    def setSingleStep(self, step):
        self._step = max(1, int(step))

    def minimum(self):
        return self._min

    def maximum(self):
        return self._max

    def value(self):
        return self._value

    def setValue(self, val):
        clamped = max(self._min, min(self._max, int(val)))
        ratio = float(clamped - self._min) / float(self._max - self._min)
        if not self._down:
            self._target_ratio = ratio
        changed = clamped != self._value
        self._value = clamped
        if self.signalsBlocked() and not self._down:
            self._vis_ratio = ratio
            self._ease_timer.stop()
            self.update()
        else:
            self._start_ease()
        if changed and not self.signalsBlocked():
            self.valueChanged.emit(clamped)

    def _start_ease(self):
        if not self._ease_timer.isActive():
            self._last_ts = time.perf_counter()
            self._ease_timer.setInterval(detect_display_frame_ms(self))
            self._ease_timer.start()
        self.update()

    def _tick_ease(self):
        now = time.perf_counter()
        dt = max(0.001, min(0.05, now - self._last_ts))
        self._last_ts = now
        alpha = 1.0 - math.exp(-dt * (38.0 if self._down else 24.0))
        diff = self._target_ratio - self._vis_ratio
        if abs(diff) < 0.0015:
            self._vis_ratio = self._target_ratio
            self._ease_timer.stop()
        else:
            self._vis_ratio += diff * alpha
        self.update()

    def _ratio_and_val_from_x(self, pos_x):
        pad = 9.0
        w = max(1.0, float(self.width()) - pad * 2.0)
        ratio = max(0.0, min(1.0, (float(pos_x) - pad) / w))
        val = int(round(self._min + ratio * (self._max - self._min)))
        return ratio, val

    def enterEvent(self, e):
        self._hovered = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hovered = False
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._down = True
            ratio, val = self._ratio_and_val_from_x(event.position().x())
            self._target_ratio = ratio
            self.setValue(val)
            self._start_ease()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._down:
            ratio, val = self._ratio_and_val_from_x(event.position().x())
            self._target_ratio = ratio
            self.setValue(val)
            self._start_ease()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._down:
            ratio, val = self._ratio_and_val_from_x(event.position().x())
            self._down = False
            self._target_ratio = float(val - self._min) / float(self._max - self._min)
            self.setValue(val)
            self._start_ease()
            self.sliderReleased.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        cy = float(self.height()) / 2.0
        pad = 9.0
        track_w = max(12.0, w - pad * 2.0)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(38, 38, 38, 240))
        p.drawRoundedRect(QRectF(pad, cy - 3.0, track_w, 6.0), 3.0, 3.0)

        fill_w = max(0.0, track_w * self._vis_ratio)
        if fill_w > 0.5:
            grad = QLinearGradient(pad, 0.0, pad + fill_w, 0.0)
            grad.setColorAt(0.0, QColor("#D4D4D4"))
            grad.setColorAt(1.0, QColor("#FFFFFF"))
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(QRectF(pad, cy - 3.0, fill_w, 6.0), 3.0, 3.0)

        kx = pad + fill_w
        if self._hovered or self._down:
            p.setBrush(QColor(255, 255, 255, 65 if self._down else 42))
            p.drawEllipse(QPointF(kx, cy), 10.5 if self._down else 9.0, 10.5 if self._down else 9.0)

        r = 7.6 if self._down else (7.0 if self._hovered else 6.5)
        p.setBrush(QColor(255, 255, 255))
        p.setPen(QPen(QColor(0, 0, 0), 2.0))
        p.drawEllipse(QPointF(kx, cy), r, r)


class _SlidingStackedWidget(QStackedWidget):
    """144Hz snapshot-composited horizontal slide transitions between settings tabs."""

    class _Overlay(QWidget):
        def __init__(self, parent):
            super().__init__(parent)
            self.pix_old = None
            self.pix_new = None
            self.progress = 0.0
            self.direction = 1
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.hide()

        def paintEvent(self, e):
            if self.pix_old is None or self.pix_new is None:
                return
            p = QPainter(self)
            p.fillRect(self.rect(), QColor(0, 0, 0))
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            w = float(self.width())
            offset = self.progress * w * self.direction
            p.setOpacity(max(0.15, 1.0 - self.progress * 0.7))
            p.drawPixmap(QPointF(-offset, 0.0), self.pix_old)
            p.setOpacity(min(1.0, 0.35 + self.progress * 0.65))
            p.drawPixmap(QPointF((w * self.direction) - offset, 0.0), self.pix_new)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._overlay = self._Overlay(self)
        self._anim_start = 0.0
        self._anim_dur = 0.17
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._overlay.setGeometry(self.rect())

    def slide_to(self, idx):
        old_idx = self.currentIndex()
        if idx == old_idx:
            return
        if not self.isVisible() or self.width() <= 0 or old_idx < 0:
            self.setCurrentIndex(idx)
            return

        old_w = self.widget(old_idx)
        new_w = self.widget(idx)
        self._overlay.direction = 1 if idx > old_idx else -1
        self._overlay.pix_old = old_w.grab()
        self.setCurrentIndex(idx)
        new_w.resize(self.size())
        self._overlay.pix_new = new_w.grab()
        self._overlay.progress = 0.0
        self._overlay.setGeometry(self.rect())
        self._overlay.show()
        self._overlay.raise_()
        self._anim_start = time.perf_counter()
        self._timer.setInterval(detect_display_frame_ms(self))
        self._timer.start()

    def _tick(self):
        raw = min(1.0, max(0.0, (time.perf_counter() - self._anim_start) / self._anim_dur))
        self._overlay.progress = 1.0 - pow(1.0 - raw, 3.0)
        if raw >= 1.0:
            self._timer.stop()
            self._overlay.hide()
            self._overlay.pix_old = None
            self._overlay.pix_new = None
        else:
            self._overlay.update()


class NotchCustomizerWindow(QWidget):
    """Native DWM-rounded Apple-glass Customizer Studio with 144Hz animations & zero-stutter drag."""

    def __init__(self, notch_window=None, app_icon=None):
        super().__init__()
        self.notch = notch_window
        self._dwm_rounded = False
        self._bg_cache = None
        self._bg_dpr = None
        self._settings_cache = {}
        self._startup_cached = None
        self._last_screens_sig = None
        self._tab_buttons = []
        self._theme_buttons = {}
        self._pill_buttons = {}
        self._monitor_buttons = []
        self._collapse_buttons = {}
        self._clip_limit_buttons = {}
        self._clip_age_buttons = {}
        self._focus_preset_buttons = {}

        # Debounce SQLite commits while dragging sliders (144Hz live preview -> 1 clean write)
        self._pending_db_writes = {}
        self._db_flush_timer = QTimer(self)
        self._db_flush_timer.setSingleShot(True)
        self._db_flush_timer.setInterval(140)
        self._db_flush_timer.timeout.connect(self._flush_pending_writes)

        # 144Hz smooth fade-in timer
        self._fade_start = 0.0
        self._fade_timer = QTimer(self)
        self._fade_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._fade_timer.timeout.connect(self._tick_fade_in)

        self.setWindowTitle("DynamicNotch Customizer Studio")
        if app_icon is not None:
            self.setWindowIcon(app_icon)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
        )
        self.setFixedSize(560, 610)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setObjectName("dnCustomizerStudio")
        self.setStyleSheet("""
            QWidget#dnCustomizerStudio { background-color: #000000; }
            QToolTip {
                background-color: #0D0D0D; color: #FFFFFF;
                border: 1px solid #FFFFFF; border-radius: 6px; padding: 4px 7px;
            }
        """)

        self._build_ui()
        self.sync_from_db(refresh_startup=True)

    # ------------------------------------------
    # Shared UI Factories (Zero Duplication)
    # ------------------------------------------
    @staticmethod
    def _set_black_surface(widget):
        pal = widget.palette()
        pal.setColor(pal.ColorRole.Window, QColor(0, 0, 0))
        widget.setPalette(pal)
        widget.setAutoFillBackground(True)

    @staticmethod
    def _make_field_label(text, size=10.5):
        lbl = QLabel(text)
        lbl.setStyleSheet(
            "background: transparent; border: none; color: #FFFFFF; "
            "font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; "
            f"font-size: {size}px; font-weight: 600;"
        )
        return lbl

    @staticmethod
    def _make_card(title, subtitle=None):
        card = QFrame()
        card.setStyleSheet("""
            QFrame {
                background: #0A0A0A;
                border: 1px solid rgba(255, 255, 255, 52);
                border-radius: 16px;
            }
        """)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 11, 14, 12)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        t_lbl = QLabel(title)
        t_lbl.setStyleSheet(
            "background: transparent; border: none; color: #FFFFFF; "
            "font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; "
            "font-size: 12.5px; font-weight: 700;"
        )
        hdr.addWidget(t_lbl)
        hdr.addStretch()
        if subtitle:
            s_lbl = QLabel(subtitle)
            s_lbl.setStyleSheet(
                "background: transparent; border: none; color: #D4D4D4; "
                "font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; "
                "font-size: 10.5px; font-weight: 600;"
            )
            hdr.addWidget(s_lbl)
        lay.addLayout(hdr)
        return card, lay

    @staticmethod
    def _style_choice_btn(btn, active, align_left=False):
        state_key = (bool(active), bool(align_left))
        if btn.property("_dn_btn_state") == state_key:
            return
        btn.setProperty("_dn_btn_state", state_key)
        align_css = "text-align: left; padding: 0 11px;" if align_left else "padding: 0 10px;"
        if active:
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: #FFFFFF; color: #000000;
                    border: 1px solid #FFFFFF; border-radius: 11px;
                    font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
                    font-size: 11px; font-weight: 700; {align_css}
                }}
                QPushButton:hover {{ background: #EAEAEA; border: 1.5px solid #FFFFFF; }}
            """)
        else:
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: #0F0F0F; color: #FFFFFF;
                    border: 1px solid rgba(255, 255, 255, 58); border-radius: 11px;
                    font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
                    font-size: 11px; font-weight: 600; {align_css}
                }}
                QPushButton:hover {{
                    background: #1F1F1F; color: #FFFFFF;
                    border: 1px solid #FFFFFF;
                }}
            """)

    @staticmethod
    def _style_toggle_btn(btn, on):
        state_key = ("toggle", bool(on))
        if btn.property("_dn_btn_state") == state_key:
            return
        btn.setProperty("_dn_btn_state", state_key)
        if on:
            btn.setStyleSheet("""
                QPushButton {
                    background: #141414; color: #FFFFFF;
                    border: 1.5px solid #FFFFFF; border-radius: 11px;
                    font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
                    font-size: 11px; font-weight: 700; padding: 0 10px;
                }
                QPushButton:hover { background: #222222; border: 1.5px solid #FFFFFF; }
            """)
        else:
            btn.setStyleSheet("""
                QPushButton {
                    background: #080808; color: #B5B5B5;
                    border: 1px solid rgba(255, 255, 255, 42); border-radius: 11px;
                    font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
                    font-size: 11px; font-weight: 600; padding: 0 10px;
                }
                QPushButton:hover {
                    background: #161616; color: #FFFFFF;
                    border: 1px solid rgba(255, 255, 255, 130);
                }
            """)

    # ------------------------------------------
    # Window UI Layout
    # ------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Top Draggable Title Bar
        title_bar = QHBoxLayout()
        title_bar.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        app_title = QLabel("DynamicNotch Customizer")
        app_title.setStyleSheet(
            "color: #FFFFFF; font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; "
            "font-size: 16px; font-weight: 700;"
        )
        app_sub = QLabel(f"Live Personalization Studio  •  v{APP_VERSION}")
        app_sub.setStyleSheet(
            "color: #D4D4D4; font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; "
            "font-size: 11px; font-weight: 600;"
        )
        title_col.addWidget(app_title)
        title_col.addWidget(app_sub)
        title_bar.addLayout(title_col, stretch=1)

        live_badge = QLabel("● Live Sync")
        live_badge.setFixedHeight(24)
        live_badge.setStyleSheet("""
            background: #111111; color: #FFFFFF;
            border: 1px solid rgba(255, 255, 255, 115); border-radius: 12px;
            font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
            font-size: 10.5px; font-weight: 700; padding: 0 10px;
        """)
        title_bar.addWidget(live_badge)

        close_x = QPushButton("×")
        close_x.setFixedSize(28, 28)
        close_x.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        close_x.clicked.connect(self.close)
        close_x.setStyleSheet("""
            QPushButton {
                background: #111111; color: #FFFFFF;
                border: 1px solid rgba(255, 255, 255, 85); border-radius: 14px;
                font-size: 15px; font-weight: 700;
            }
            QPushButton:hover { background: #FFFFFF; color: #000000; border-color: #FFFFFF; }
        """)
        title_bar.addWidget(close_x)
        root.addLayout(title_bar)

        # Navigation Tabs
        nav_row = QHBoxLayout()
        nav_row.setSpacing(6)
        tabs = ["Appearance && Pill", "Display && Controls", "Clipboard && App"]
        for idx, text in enumerate(tabs):
            tb = QPushButton(text)
            tb.setFixedHeight(32)
            tb.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            tb.clicked.connect(lambda _checked=False, i=idx: self._switch_tab(i))
            nav_row.addWidget(tb, stretch=1)
            self._tab_buttons.append(tb)
        root.addLayout(nav_row)

        # Page Stack with 144Hz slide transition
        self.stack = _SlidingStackedWidget()
        self.stack.addWidget(self._build_appearance_page())
        self.stack.addWidget(self._build_behavior_page())
        self.stack.addWidget(self._build_system_page())
        root.addWidget(self.stack, stretch=1)

        # Footer Bar
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.footer_status = QLabel("All changes save automatically & apply live")
        self.footer_status.setStyleSheet(
            "color: #D4D4D4; font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; "
            "font-size: 11px; font-weight: 600;"
        )
        footer.addWidget(self.footer_status, stretch=1)

        reset_btn = QPushButton("Reset Defaults")
        reset_btn.setFixedHeight(32)
        reset_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        reset_btn.clicked.connect(self._on_reset_defaults)
        reset_btn.setStyleSheet("""
            QPushButton {
                background: #111111; color: #FFFFFF;
                border: 1px solid rgba(255, 255, 255, 80); border-radius: 11px;
                font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
                font-size: 11px; font-weight: 600; padding: 0 12px;
            }
            QPushButton:hover { background: #262626; color: #FFFFFF; border-color: #FFFFFF; }
        """)
        footer.addWidget(reset_btn)

        done_btn = QPushButton("Done")
        done_btn.setFixedHeight(32)
        done_btn.setMinimumWidth(88)
        done_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        done_btn.clicked.connect(self.close)
        done_btn.setStyleSheet("""
            QPushButton {
                background: #FFFFFF; color: #000000;
                border: 1px solid #FFFFFF; border-radius: 11px;
                font-family: 'Segoe UI Variable Display', -apple-system, sans-serif;
                font-size: 11.5px; font-weight: 700; padding: 0 16px;
            }
            QPushButton:hover { background: #E5E5E5; border: 1.5px solid #FFFFFF; }
        """)
        footer.addWidget(done_btn)
        root.addLayout(footer)

        self._switch_tab(0)

    def _build_appearance_page(self):
        page = QWidget()
        self._set_black_surface(page)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(10)

        # Card 1: Theme Presets
        theme_card, theme_lay = self._make_card("Glass & Glow Theme", "Colors notch border & waves")
        grid = QGridLayout()
        grid.setSpacing(7)
        for i, (key, (label, hex1, hex2, _desc)) in enumerate(NOTCH_THEME_PRESETS.items()):
            btn = QPushButton(label)
            btn.setFixedHeight(36)
            btn.setIcon(_make_swatch_icon(hex1, hex2))
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.clicked.connect(lambda _c=False, k=key: self._set_theme(k))
            grid.addWidget(btn, i // 2, i % 2)
            self._theme_buttons[key] = btn
        theme_lay.addLayout(grid)
        lay.addWidget(theme_card)

        # Card 2: Glow Intensity
        glow_card, glow_lay = self._make_card("Border & Ambient Glow Intensity", "0% subtle — 150% vivid")
        glow_row = QHBoxLayout()
        glow_row.setSpacing(10)
        self.glow_slider = AppleStudioSlider()
        self.glow_slider.setRange(0, 150)
        self.glow_slider.setSingleStep(5)
        self.glow_slider.valueChanged.connect(self._on_glow_changed)
        self.glow_slider.sliderReleased.connect(self._flush_pending_writes)
        glow_row.addWidget(self.glow_slider, stretch=1)

        self.glow_val_lbl = QLabel("100%")
        self.glow_val_lbl.setFixedWidth(44)
        self.glow_val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.glow_val_lbl.setStyleSheet(
            "background: transparent; border: none; color: #FFFFFF; "
            "font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; "
            "font-size: 12px; font-weight: 700;"
        )
        glow_row.addWidget(self.glow_val_lbl)
        glow_lay.addLayout(glow_row)
        lay.addWidget(glow_card)

        # Card 3: Collapsed Pill Widgets
        pill_card, pill_lay = self._make_card("Collapsed Pill Widgets", "Show or hide idle pill items")
        pill_grid = QGridLayout()
        pill_grid.setSpacing(7)
        for i, (key, title, tip) in enumerate(_PILL_MODULE_ITEMS):
            btn = QPushButton(title)
            btn.setFixedHeight(34)
            btn.setToolTip(tip)
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.clicked.connect(lambda _c=False, k=key: self._toggle_pill_module(k))
            pill_grid.addWidget(btn, i // 2, i % 2)
            self._pill_buttons[key] = btn

        self.clock_fmt_btn = QPushButton()
        self.clock_fmt_btn.setFixedHeight(34)
        self.clock_fmt_btn.setToolTip("Switch pill clock between 24-hour and 12-hour format")
        self.clock_fmt_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.clock_fmt_btn.clicked.connect(self._toggle_clock_format)
        pill_grid.addWidget(self.clock_fmt_btn, 2, 1)

        pill_lay.addLayout(pill_grid)
        lay.addWidget(pill_card)
        lay.addStretch()
        return page

    def _build_behavior_page(self):
        page = QWidget()
        self._set_black_surface(page)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(10)

        # Card 1: Monitor & Edge Offset
        disp_card, disp_lay = self._make_card("Display & Notch Placement", "Move across screens live")
        self.monitor_host = QGridLayout()
        self.monitor_host.setSpacing(7)
        disp_lay.addLayout(self.monitor_host)

        offset_row = QHBoxLayout()
        offset_row.setSpacing(10)
        offset_row.addWidget(self._make_field_label("Top Gap:", size=11))
        self.offset_slider = AppleStudioSlider()
        self.offset_slider.setRange(0, 24)
        self.offset_slider.valueChanged.connect(self._on_offset_changed)
        self.offset_slider.sliderReleased.connect(self._flush_pending_writes)
        offset_row.addWidget(self.offset_slider, stretch=1)
        self.offset_val_lbl = QLabel("0 px")
        self.offset_val_lbl.setFixedWidth(48)
        self.offset_val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.offset_val_lbl.setStyleSheet(
            "background: transparent; border: none; color: #FFFFFF; "
            "font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; "
            "font-size: 11.5px; font-weight: 700;"
        )
        offset_row.addWidget(self.offset_val_lbl)
        disp_lay.addLayout(offset_row)
        lay.addWidget(disp_card)

        # Card 2: Global Hotkey
        hk_card, hk_lay = self._make_card("Global Toggle Hotkey", "Open/close notch from anywhere")
        hk_row = QHBoxLayout()
        hk_row.setSpacing(8)
        self.hotkey_recorder = HotkeyRecorderButton()
        self.hotkey_recorder.hotkey_captured.connect(self._on_hotkey_captured)
        self.hotkey_recorder.capture_hint.connect(self._on_hotkey_hint)
        hk_row.addWidget(self.hotkey_recorder, stretch=1)

        hk_reset = QPushButton("Default (Ctrl+Space)")
        hk_reset.setFixedHeight(34)
        hk_reset.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        hk_reset.clicked.connect(lambda: self._on_hotkey_captured("ctrl+space"))
        self._style_choice_btn(hk_reset, False)
        hk_row.addWidget(hk_reset)
        hk_lay.addLayout(hk_row)

        self.hotkey_status_lbl = QLabel("")
        self.hotkey_status_lbl.setStyleSheet(
            "background: transparent; border: none; color: #D4D4D4; "
            "font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; "
            "font-size: 10.5px; font-weight: 600;"
        )
        hk_lay.addWidget(self.hotkey_status_lbl)
        lay.addWidget(hk_card)

        # Card 3: Triggers & Auto-Collapse
        trig_card, trig_lay = self._make_card("Interaction & Hardware HUD", "Hover behavior & alerts")
        trig_row = QHBoxLayout()
        trig_row.setSpacing(7)
        self.hover_open_btn = QPushButton()
        self.hover_open_btn.setFixedHeight(34)
        self.hover_open_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.hover_open_btn.clicked.connect(lambda: self._toggle_bool_setting("open_on_hover"))
        trig_row.addWidget(self.hover_open_btn, stretch=1)

        self.hud_popup_btn = QPushButton()
        self.hud_popup_btn.setFixedHeight(34)
        self.hud_popup_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.hud_popup_btn.clicked.connect(lambda: self._toggle_bool_setting("hud_popups_enabled"))
        trig_row.addWidget(self.hud_popup_btn, stretch=1)
        trig_lay.addLayout(trig_row)

        trig_lay.addWidget(self._make_field_label("Auto-Collapse After Cursor Leaves:"))

        delay_row = QHBoxLayout()
        delay_row.setSpacing(6)
        for ms_val, label in _COLLAPSE_DELAY_OPTIONS:
            b = QPushButton(label)
            b.setFixedHeight(30)
            b.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            b.clicked.connect(lambda _c=False, v=ms_val: self._set_collapse_delay(v))
            delay_row.addWidget(b, stretch=1)
            self._collapse_buttons[ms_val] = b
        trig_lay.addLayout(delay_row)
        lay.addWidget(trig_card)
        lay.addStretch()
        return page

    def _build_system_page(self):
        page = QWidget()
        self._set_black_surface(page)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(10)

        # Card 1: Clipboard History Rules
        clip_card, clip_lay = self._make_card("Clipboard Capture & Retention", "Synced with Clips tab")
        top_clip = QHBoxLayout()
        top_clip.setSpacing(7)
        self.clip_capture_btn = QPushButton()
        self.clip_capture_btn.setFixedHeight(34)
        self.clip_capture_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.clip_capture_btn.clicked.connect(self._toggle_clipboard_pause)
        top_clip.addWidget(self.clip_capture_btn, stretch=1)

        self.clip_clear_btn = QPushButton("Clear Unpinned Clips")
        self.clip_clear_btn.setFixedHeight(34)
        self.clip_clear_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.clip_clear_btn.clicked.connect(self._clear_clips_now)
        self._style_choice_btn(self.clip_clear_btn, False)
        top_clip.addWidget(self.clip_clear_btn, stretch=1)
        clip_lay.addLayout(top_clip)

        clip_lay.addWidget(self._make_field_label("Max Saved Clips:"))
        lim_row = QHBoxLayout()
        lim_row.setSpacing(6)
        for val, lbl in _CLIP_LIMIT_OPTIONS:
            b = QPushButton(f"{lbl} items")
            b.setFixedHeight(30)
            b.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            b.clicked.connect(lambda _c=False, v=val: self._set_clip_limit(v))
            lim_row.addWidget(b, stretch=1)
            self._clip_limit_buttons[val] = b
        clip_lay.addLayout(lim_row)

        clip_lay.addWidget(self._make_field_label("Auto-Delete Unpinned Older Than:"))
        age_row = QHBoxLayout()
        age_row.setSpacing(6)
        for val, lbl in _CLIP_AGE_OPTIONS:
            b = QPushButton(lbl)
            b.setFixedHeight(30)
            b.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            b.clicked.connect(lambda _c=False, v=val: self._set_clip_age(v))
            age_row.addWidget(b, stretch=1)
            self._clip_age_buttons[val] = b
        clip_lay.addLayout(age_row)
        lay.addWidget(clip_card)

        # Card 2: System & Updates
        sys_card, sys_lay = self._make_card("Windows Integration & Updates", f"Build v{APP_VERSION}")
        sys_row = QHBoxLayout()
        sys_row.setSpacing(7)
        self.startup_btn = QPushButton()
        self.startup_btn.setFixedHeight(34)
        self.startup_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.startup_btn.clicked.connect(self._toggle_startup)
        sys_row.addWidget(self.startup_btn, stretch=1)

        self.auto_upd_btn = QPushButton()
        self.auto_upd_btn.setFixedHeight(34)
        self.auto_upd_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.auto_upd_btn.clicked.connect(self._toggle_auto_update)
        sys_row.addWidget(self.auto_upd_btn, stretch=1)
        sys_lay.addLayout(sys_row)

        chk_upd_btn = QPushButton("Check GitHub for Updates Now")
        chk_upd_btn.setFixedHeight(32)
        chk_upd_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        chk_upd_btn.clicked.connect(self._open_update_check)
        self._style_choice_btn(chk_upd_btn, False)
        sys_lay.addWidget(chk_upd_btn)

        sys_lay.addWidget(self._make_field_label("Default Focus Timer Duration:"))
        focus_row = QHBoxLayout()
        focus_row.setSpacing(6)
        for val, lbl in _FOCUS_PRESET_OPTIONS:
            fb = QPushButton(lbl)
            fb.setFixedHeight(30)
            fb.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            fb.clicked.connect(lambda _c=False, v=val: self._set_focus_preset(v))
            focus_row.addWidget(fb, stretch=1)
            self._focus_preset_buttons[val] = fb
        sys_lay.addLayout(focus_row)

        lay.addWidget(sys_card)
        lay.addStretch()
        return page

    # ------------------------------------------
    # Synchronization & Live Apply
    # ------------------------------------------
    def _switch_tab(self, idx):
        self.stack.slide_to(idx)
        for i, btn in enumerate(self._tab_buttons):
            self._style_choice_btn(btn, i == idx)

    def _rebuild_monitor_buttons(self, selected_idx):
        screens = QApplication.screens()
        if not screens:
            return
        safe_idx = selected_idx if 0 <= selected_idx < len(screens) else 0
        primary = QApplication.primaryScreen()
        sig = tuple((s.geometry().x(), s.geometry().y(), s.geometry().width(), s.geometry().height(), s == primary) for s in screens)

        if sig == self._last_screens_sig and self._monitor_buttons:
            for i, b in self._monitor_buttons:
                self._style_choice_btn(b, i == safe_idx)
            return

        self._last_screens_sig = sig
        while self.monitor_host.count():
            ch = self.monitor_host.takeAt(0)
            if ch.widget() is not None:
                ch.widget().deleteLater()
        self._monitor_buttons = []

        for i, scr in enumerate(screens):
            geo = scr.geometry()
            tag = "Primary" if scr == primary else f"Display {i + 1}"
            label = f"{i + 1}: {tag} ({geo.width()}×{geo.height()})"
            b = QPushButton(label)
            b.setFixedHeight(32)
            b.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            b.clicked.connect(lambda _c=False, m=i: self._set_monitor(m))
            self._style_choice_btn(b, i == safe_idx)
            self.monitor_host.addWidget(b, i // 2, i % 2)
            self._monitor_buttons.append((i, b))

    def _apply_cached_ui(self, refresh_startup=False):
        s = self._settings_cache
        cur_theme = s.get("theme_preset", "auto")
        for k, btn in self._theme_buttons.items():
            self._style_choice_btn(btn, k == cur_theme, align_left=True)

        try:
            glow_pct = max(0, min(150, int(s.get("glow_intensity", "100"))))
        except ValueError:
            glow_pct = 100
        self.glow_slider.blockSignals(True)
        self.glow_slider.setValue(glow_pct)
        self.glow_slider.blockSignals(False)
        self.glow_val_lbl.setText(f"{glow_pct}%")

        for k, title, _tip in _PILL_MODULE_ITEMS:
            on = s.get(k, "1") == "1"
            btn = self._pill_buttons[k]
            want_txt = f"●  {title}: On" if on else f"{title}: Off"
            if btn.text() != want_txt:
                btn.setText(want_txt)
            self._style_toggle_btn(btn, on)

        is_24h = s.get("clock_24h", "1") == "1"
        want_clk = f"Clock: {'24-Hour' if is_24h else '12-Hour'}"
        if self.clock_fmt_btn.text() != want_clk:
            self.clock_fmt_btn.setText(want_clk)
        self._style_toggle_btn(self.clock_fmt_btn, True)

        focus_min = s.get("timer_focus_min", "25")
        for val, fb in self._focus_preset_buttons.items():
            self._style_choice_btn(fb, val == focus_min)

        try:
            mon_idx = int(s.get("monitor_index", "0"))
        except ValueError:
            mon_idx = 0
        self._rebuild_monitor_buttons(mon_idx)

        try:
            top_off = max(0, min(24, int(s.get("top_offset_px", "0"))))
        except ValueError:
            top_off = 0
        self.offset_slider.blockSignals(True)
        self.offset_slider.setValue(top_off)
        self.offset_slider.blockSignals(False)
        self.offset_val_lbl.setText(f"{top_off} px")

        hk = s.get("hotkey", "ctrl+space")
        self.hotkey_recorder.set_hotkey(hk)
        self.hotkey_status_lbl.setText(f"Active shortcut: {_format_hotkey_label(hk)}")

        hover_on = s.get("open_on_hover", "1") == "1"
        self.hover_open_btn.setText(f"{'●  ' if hover_on else ''}Open on Hover: {'On' if hover_on else 'Click Only'}")
        self._style_toggle_btn(self.hover_open_btn, hover_on)

        hud_on = s.get("hud_popups_enabled", "1") == "1"
        self.hud_popup_btn.setText(f"{'●  ' if hud_on else ''}Hardware HUD Popups: {'On' if hud_on else 'Off'}")
        self._style_toggle_btn(self.hud_popup_btn, hud_on)

        delay_val = s.get("auto_collapse_ms", "180")
        for val, b in self._collapse_buttons.items():
            self._style_choice_btn(b, val == delay_val)

        clip_paused = s.get("clipboard_paused", "0") == "1"
        self.clip_capture_btn.setText(f"{'●  ' if not clip_paused else ''}Capture: {'Paused' if clip_paused else 'Active'}")
        self._style_toggle_btn(self.clip_capture_btn, not clip_paused)

        max_clips = s.get("max_clipboard_items", "50")
        for val, b in self._clip_limit_buttons.items():
            self._style_choice_btn(b, val == max_clips)

        auto_del = s.get("auto_delete_days", "never")
        for val, b in self._clip_age_buttons.items():
            self._style_choice_btn(b, val == auto_del)

        if refresh_startup or self._startup_cached is None:
            self._startup_cached = startup_service.is_startup_enabled()
        startup_on = bool(self._startup_cached)
        self.startup_btn.setText(f"{'●  ' if startup_on else ''}Windows Startup: {'On' if startup_on else 'Off'}")
        self._style_toggle_btn(self.startup_btn, startup_on)

        auto_upd = s.get("auto_update_check", "1") == "1"
        self.auto_upd_btn.setText(f"{'●  ' if auto_upd else ''}Auto-Check Updates: {'On' if auto_upd else 'Off'}")
        self._style_toggle_btn(self.auto_upd_btn, auto_upd)

    def sync_from_db(self, refresh_startup=True):
        self._settings_cache = db.get_all_settings()
        self._apply_cached_ui(refresh_startup=refresh_startup)

    def _flush_pending_writes(self):
        if not self._pending_db_writes:
            return
        items = list(self._pending_db_writes.items())
        self._pending_db_writes.clear()
        for k, v in items:
            db.set_setting(k, v)

    def _commit_setting(self, key, val, msg=None, refresh_clipboard=False):
        sval = str(val)
        self._settings_cache[key] = sval
        db.set_setting(key, sval)
        self._apply_cached_ui(refresh_startup=False)
        self._notify_notch(msg, refresh_clipboard=refresh_clipboard)

    def _notify_notch(self, msg=None, refresh_clipboard=False):
        if msg:
            self.footer_status.setText(msg)
        if self.notch is not None:
            if hasattr(self.notch, "apply_user_preferences"):
                self.notch.apply_user_preferences(settings=dict(self._settings_cache))
            if refresh_clipboard:
                if hasattr(self.notch, "clipboard_svc"):
                    self.notch.clipboard_svc.load_settings()
                db.purge_clipboard()
                if hasattr(self.notch, "update_clipboard_island_view"):
                    self.notch.update_clipboard_island_view()

    def _set_theme(self, key):
        label = NOTCH_THEME_PRESETS.get(key, ("Custom",))[0]
        self._commit_setting("theme_preset", key, f"Applied theme: {label}")

    def _on_glow_changed(self, val):
        sval = str(val)
        self._settings_cache["glow_intensity"] = sval
        self.glow_val_lbl.setText(f"{val}%")
        self.footer_status.setText(f"Glow intensity set to {val}%")
        if self.notch is not None and hasattr(self.notch, "set_live_glow_intensity"):
            self.notch.set_live_glow_intensity(val)
        self._pending_db_writes["glow_intensity"] = sval
        self._db_flush_timer.start()

    def _toggle_pill_module(self, key):
        cur_on = self._settings_cache.get(key, "1") == "1"
        if cur_on:
            enabled_count = sum(1 for k, _, _ in _PILL_MODULE_ITEMS if self._settings_cache.get(k, "1") == "1")
            if enabled_count <= 1:
                self.footer_status.setText("Keep at least 1 widget visible on the pill")
                return
        self._commit_setting(key, "0" if cur_on else "1", "Updated collapsed pill layout")

    def _toggle_clock_format(self):
        cur_24h = self._settings_cache.get("clock_24h", "1") == "1"
        self._commit_setting("clock_24h", "0" if cur_24h else "1", f"Clock switched to {'12-Hour' if cur_24h else '24-Hour'} format")

    def _set_focus_preset(self, mins_str):
        self._settings_cache["timer_focus_min"] = str(mins_str)
        db.set_setting("timer_focus_min", str(mins_str))
        self._apply_cached_ui(refresh_startup=False)
        if self.notch is not None and hasattr(self.notch, "timer_ctrl"):
            self.notch.timer_ctrl.reload_idle_presets()
        self.footer_status.setText(f"Default Focus timer set to {mins_str} min")

    def _set_monitor(self, idx):
        self._commit_setting("monitor_index", str(idx), f"Moved notch to Display {idx + 1}")

    def _on_offset_changed(self, val):
        sval = str(val)
        self._settings_cache["top_offset_px"] = sval
        self.offset_val_lbl.setText(f"{val} px")
        self.footer_status.setText(f"Top gap set to {val} px")
        if self.notch is not None and hasattr(self.notch, "set_live_top_offset"):
            self.notch.set_live_top_offset(val)
        self._pending_db_writes["top_offset_px"] = sval
        self._db_flush_timer.start()

    def _on_hotkey_hint(self, msg, is_error):
        color = "#FFFFFF" if is_error else "#D4D4D4"
        weight = "700" if is_error else "600"
        self.hotkey_status_lbl.setStyleSheet(
            f"background: transparent; border: none; color: {color}; "
            f"font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10.5px; font-weight: {weight};"
        )
        self.hotkey_status_lbl.setText(msg)

    def _on_hotkey_captured(self, combo):
        ok = True
        if self.notch is not None and hasattr(self.notch, "update_hotkey"):
            ok = self.notch.update_hotkey(combo)
        else:
            db.set_setting("hotkey", combo)

        if ok:
            self._settings_cache["hotkey"] = combo
            self._apply_cached_ui(refresh_startup=False)
            self._on_hotkey_hint(f"Saved shortcut: {_format_hotkey_label(combo)}", False)
            self.footer_status.setText(f"Hotkey updated to {_format_hotkey_label(combo)}")
        else:
            self._on_hotkey_hint(f"Could not bind '{_format_hotkey_label(combo)}' — kept previous", True)

    def _toggle_bool_setting(self, key):
        cur = self._settings_cache.get(key, "1") == "1"
        self._commit_setting(key, "0" if cur else "1", "Updated notch interaction preference")

    def _set_collapse_delay(self, ms_val):
        self._commit_setting("auto_collapse_ms", str(ms_val), f"Auto-collapse delay set to {ms_val} ms")

    def _toggle_clipboard_pause(self):
        cur = self._settings_cache.get("clipboard_paused", "0") == "1"
        self._commit_setting(
            "clipboard_paused", "0" if cur else "1",
            "Clipboard capture resumed" if cur else "Clipboard capture paused",
            refresh_clipboard=True,
        )

    def _set_clip_limit(self, val):
        self._commit_setting("max_clipboard_items", str(val), f"Max clipboard items set to {val}", refresh_clipboard=True)

    def _set_clip_age(self, val):
        self._commit_setting("auto_delete_days", str(val), f"Auto-delete rule updated ({val})", refresh_clipboard=True)

    def _clear_clips_now(self):
        if self.notch is not None and hasattr(self.notch, "on_clear_clips_clicked"):
            self.notch.on_clear_clips_clicked()
        else:
            db.clear_clipboard_history()
        self.clip_clear_btn.setText("Cleared!")
        self.footer_status.setText("Cleared unpinned clipboard items")
        QTimer.singleShot(1100, lambda: self.clip_clear_btn.setText("Clear Unpinned Clips"))

    def _toggle_startup(self):
        cur = bool(self._startup_cached) if self._startup_cached is not None else startup_service.is_startup_enabled()
        if startup_service.set_startup_enabled(not cur):
            self._startup_cached = not cur
            self._commit_setting("start_with_windows", "1" if not cur else "0", "Updated Windows startup preference")
        else:
            self._apply_cached_ui(refresh_startup=True)

    def _toggle_auto_update(self):
        cur = self._settings_cache.get("auto_update_check", "1") == "1"
        self._commit_setting("auto_update_check", "0" if cur else "1", "Updated auto-check preference")

    def _open_update_check(self):
        if self.notch is not None:
            self.notch.expand_to_notch(by_hover=False)
            self.notch.switch_island_mode(3)
            self.notch.check_for_updates(silent=False)
        self.footer_status.setText("Checking GitHub releases in DynamicNotch...")

    def _on_reset_defaults(self):
        self._pending_db_writes.clear()
        self._db_flush_timer.stop()
        db.reset_user_settings()
        startup_service.set_startup_enabled(False)
        self._startup_cached = False
        if self.notch is not None and hasattr(self.notch, "update_hotkey"):
            self.notch.update_hotkey(db.get_setting("hotkey", "ctrl+space"))
        self.sync_from_db(refresh_startup=False)
        self._notify_notch("Restored all settings to factory defaults", refresh_clipboard=True)

    def _tick_fade_in(self):
        raw = min(1.0, max(0.0, (time.perf_counter() - self._fade_start) / 0.14))
        eased = 1.0 - pow(1.0 - raw, 3.0)
        self.setWindowOpacity(eased)
        if raw >= 1.0:
            self._fade_timer.stop()

    def show_centered(self):
        self._flush_pending_writes()
        self.sync_from_db(refresh_startup=True)
        scr = QApplication.primaryScreen()
        if self.notch is not None and hasattr(self.notch, "_target_screen"):
            scr = self.notch._target_screen() or scr
        if scr is not None:
            geo = scr.availableGeometry()
            x = geo.x() + (geo.width() - self.width()) // 2
            y = geo.y() + max(48, (geo.height() - self.height()) // 2)
            self.move(x, y)
        self._fade_timer.stop()
        self.setWindowOpacity(0.0)
        self.show()
        self._dwm_rounded = apply_dwm_rounded_card(self, border_colorref=0x00666666)
        self.raise_()
        self.activateWindow()
        self._fade_start = time.perf_counter()
        self._fade_timer.setInterval(detect_display_frame_ms(self))
        self._fade_timer.start()

    def closeEvent(self, event):
        self._fade_timer.stop()
        self._flush_pending_writes()
        super().closeEvent(event)

    # ------------------------------------------
    # Native DWM Window Dragging & Cached High-DPI Glass Paint
    # ------------------------------------------
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 64:
            if start_native_window_drag(self):
                event.accept()
                return
        super().mousePressEvent(event)

    def _ensure_bg_cache(self):
        dpr = float(self.devicePixelRatioF() or 1.0)
        if self._bg_cache is not None and self._bg_dpr == dpr:
            return
        self._bg_dpr = dpr
        pix = QPixmap(int(round(self.width() * dpr)), int(round(self.height() * dpr)))
        pix.setDevicePixelRatio(dpr)

        p = QPainter(pix)
        p.fillRect(self.rect(), QColor(0, 0, 0))

        if not self._dwm_rounded:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255, 110), 1.5))
            p.drawRect(self.rect().adjusted(1, 1, -1, -1))
        p.end()
        self._bg_cache = pix

    def paintEvent(self, event):
        self._ensure_bg_cache()
        p = QPainter(self)
        p.drawPixmap(0, 0, self._bg_cache)
