import math
import os
import sys
import time

from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QPoint, QPointF, QRectF, QSize
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QBrush, QPen, QLinearGradient, QPixmap, QIcon, QCursor, QFont, QPalette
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


def _lerp_color(c0, c1, t):
    clamped = 0.0 if t <= 0.0 else (1.0 if t >= 1.0 else t)
    return QColor(
        int(round(c0.red() + (c1.red() - c0.red()) * clamped)),
        int(round(c0.green() + (c1.green() - c0.green()) * clamped)),
        int(round(c0.blue() + (c1.blue() - c0.blue()) * clamped)),
        int(round(c0.alpha() + (c1.alpha() - c0.alpha()) * clamped)),
    )


class AppleStudioButton(QPushButton):
    """144Hz vector-animated monochrome button with smooth hover, active morph & tactile spring."""

    def __init__(self, text="", parent=None, kind="choice", align_left=False, font_px=11, radius=11.0):
        super().__init__(text, parent)
        self._kind = kind
        self._align_left = bool(align_left)
        self._font_px = int(round(font_px))
        self._radius = float(radius)

        self._hovered = False
        self._pressed = False
        self._active = False
        self._hover_t = 0.0
        self._active_t = 0.0
        self._press_t = 0.0
        self._last_ts = time.perf_counter()

        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

        self._anim_timer = QTimer(self)
        self._anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._anim_timer.timeout.connect(self._tick_anim)

    def set_active(self, active, immediate=False):
        want = bool(active)
        self._active = want
        target = 1.0 if want else 0.0
        if immediate or not self.isVisible():
            self._active_t = target
            self.update()
        else:
            self._ensure_anim()

    def set_align_left(self, align_left):
        want = bool(align_left)
        if self._align_left != want:
            self._align_left = want
            self.update()

    def _ensure_anim(self):
        if not self._anim_timer.isActive():
            self._last_ts = time.perf_counter()
            self._anim_timer.setInterval(detect_display_frame_ms(self))
            self._anim_timer.start()

    def _tick_anim(self):
        now = time.perf_counter()
        dt = max(0.001, min(0.05, now - self._last_ts))
        self._last_ts = now

        ht = 1.0 if self._hovered else 0.0
        at = 1.0 if self._active else 0.0
        pt = 1.0 if self._pressed else 0.0

        ah = 1.0 - math.exp(-dt * 22.0)
        aa = 1.0 - math.exp(-dt * 19.0)
        ap = 1.0 - math.exp(-dt * 34.0)

        self._hover_t += (ht - self._hover_t) * ah
        self._active_t += (at - self._active_t) * aa
        self._press_t += (pt - self._press_t) * ap

        done = True
        for cur, tgt in ((self._hover_t, ht), (self._active_t, at), (self._press_t, pt)):
            if abs(cur - tgt) > 0.004:
                done = False
                break
        if done:
            self._hover_t = ht
            self._active_t = at
            self._press_t = pt
            self._anim_timer.stop()
        self.update()

    def enterEvent(self, e):
        self._hovered = True
        self._ensure_anim()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hovered = False
        self._pressed = False
        self._ensure_anim()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self._ensure_anim()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if self._pressed:
            self._pressed = False
            self._ensure_anim()
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        h = float(self.height())
        ht = self._hover_t
        at = self._active_t
        pt = self._press_t

        if pt > 0.002:
            s = 1.0 - 0.022 * pt
            p.translate(w * 0.5, h * 0.5)
            p.scale(s, s)
            p.translate(-w * 0.5, -h * 0.5)

        if self._kind == "toggle":
            bg = _lerp_color(_lerp_color(QColor(8, 8, 8), QColor(22, 22, 22), ht), _lerp_color(QColor(20, 20, 20), QColor(34, 34, 34), ht), at)
            border_c = _lerp_color(_lerp_color(QColor(255, 255, 255, 42), QColor(255, 255, 255, 145), ht), QColor(255, 255, 255, 255), at)
            border_w = 1.0 + 0.5 * at
            text_c = _lerp_color(_lerp_color(QColor(181, 181, 181), QColor(255, 255, 255), ht), QColor(255, 255, 255), at)
            bold = at >= 0.45
        elif self._kind == "primary":
            bg = _lerp_color(QColor(255, 255, 255), QColor(232, 232, 232), ht)
            border_c = QColor(255, 255, 255)
            border_w = 1.0 + 0.45 * ht
            text_c = QColor(0, 0, 0)
            bold = True
        elif self._kind == "subtle":
            bg = _lerp_color(QColor(17, 17, 17), QColor(38, 38, 38), ht)
            border_c = _lerp_color(QColor(255, 255, 255, 80), QColor(255, 255, 255, 255), ht)
            border_w = 1.0 + 0.25 * ht
            text_c = QColor(255, 255, 255)
            bold = False
        elif self._kind == "close":
            bg = _lerp_color(QColor(17, 17, 17), QColor(255, 255, 255), ht)
            border_c = _lerp_color(QColor(255, 255, 255, 85), QColor(255, 255, 255, 255), ht)
            border_w = 1.0 + 0.25 * ht
            text_c = _lerp_color(QColor(255, 255, 255), QColor(0, 0, 0), ht)
            bold = True
        elif self._kind == "hotkey":
            bg = _lerp_color(_lerp_color(QColor(13, 13, 13), QColor(30, 30, 30), ht), QColor(255, 255, 255), at)
            border_c = _lerp_color(_lerp_color(QColor(255, 255, 255, 95), QColor(255, 255, 255, 255), ht), QColor(255, 255, 255, 255), at)
            border_w = 1.0 + 0.5 * at
            text_c = _lerp_color(QColor(255, 255, 255), QColor(0, 0, 0), at)
            bold = True
        else:  # "choice"
            bg = _lerp_color(_lerp_color(QColor(15, 15, 15), QColor(31, 31, 31), ht), _lerp_color(QColor(255, 255, 255), QColor(234, 234, 234), ht), at)
            border_c = _lerp_color(_lerp_color(QColor(255, 255, 255, 58), QColor(255, 255, 255, 240), ht), QColor(255, 255, 255, 255), at)
            border_w = 1.0 + 0.45 * max(at, ht)
            text_c = _lerp_color(QColor(255, 255, 255), QColor(0, 0, 0), at)
            bold = at >= 0.45

        if pt > 0.01 and at > 0.5:
            bg = _lerp_color(bg, QColor(210, 210, 210), pt * 0.45)

        inset = border_w * 0.5
        rect = QRectF(inset, inset, w - border_w, h - border_w)
        p.setBrush(bg)
        p.setPen(QPen(border_c, border_w))
        p.drawRoundedRect(rect, self._radius, self._radius)

        family = "Segoe UI Variable Display" if self._kind in ("primary", "hotkey", "close") else "Segoe UI Variable Text"
        font = QFont(family)
        font.setPixelSize(self._font_px)
        font.setWeight(QFont.Weight.Bold if bold else QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(text_c)

        txt = self.text()
        if self._kind == "toggle":
            tw = float(p.fontMetrics().horizontalAdvance(txt))
            total_w = 14.0 + tw
            x0 = (w - total_w) * 0.5
            dot_cx = x0 + 4.0
            dot_cy = h * 0.5
            if at > 0.02:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, int(65 * at)))
                p.drawEllipse(QPointF(dot_cx, dot_cy), 6.0, 6.0)
            p.setPen(QPen(_lerp_color(QColor(150, 150, 150), QColor(255, 255, 255), at), 1.2))
            p.setBrush(QColor(255, 255, 255, int(255 * at)))
            p.drawEllipse(QPointF(dot_cx, dot_cy), 2.8 + 0.5 * at, 2.8 + 0.5 * at)
            p.setPen(text_c)
            p.drawText(QRectF(x0 + 13.0, 0.0, tw + 4.0, h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)
            return

        icon = self.icon()
        has_icon = not icon.isNull()
        if self._align_left:
            x_cur = 11.0
            if has_icon:
                pix = icon.pixmap(QSize(16, 16))
                p.drawPixmap(int(x_cur), int((h - 16.0) * 0.5), pix)
                x_cur += 22.0
            p.drawText(QRectF(x_cur, 0.0, max(10.0, w - x_cur - 10.0), h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)
        else:
            if has_icon:
                tw = float(p.fontMetrics().horizontalAdvance(txt))
                pix = icon.pixmap(QSize(16, 16))
                x0 = (w - (20.0 + tw)) * 0.5
                p.drawPixmap(int(x0), int((h - 16.0) * 0.5), pix)
                p.drawText(QRectF(x0 + 20.0, 0.0, tw + 4.0, h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)
            else:
                ty = -0.5 if self._kind == "close" else 0.0
                p.drawText(QRectF(0.0, ty, w, h), Qt.AlignmentFlag.AlignCenter, txt)


class HotkeyRecorderButton(AppleStudioButton):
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
        super().__init__("", parent, kind="hotkey", font_px=12, radius=12.0)
        self._listening = False
        self._hotkey = initial_hotkey or "ctrl+space"
        self.setFixedHeight(34)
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
        else:
            self.setText(f"Shortcut:  {_format_hotkey_label(self._hotkey)}")
        self.set_active(self._listening, immediate=not self.isVisible())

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
        self._hover_t = 0.0
        self._down_t = 0.0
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
        ah = 1.0 - math.exp(-dt * 22.0)
        ad = 1.0 - math.exp(-dt * 30.0)

        diff = self._target_ratio - self._vis_ratio
        ht = 1.0 if self._hovered else 0.0
        dt_t = 1.0 if self._down else 0.0
        self._hover_t += (ht - self._hover_t) * ah
        self._down_t += (dt_t - self._down_t) * ad

        done_pos = abs(diff) < 0.0012
        done_ht = abs(ht - self._hover_t) < 0.004
        done_dt = abs(dt_t - self._down_t) < 0.004
        if done_pos:
            self._vis_ratio = self._target_ratio
        else:
            self._vis_ratio += diff * alpha
        if done_ht:
            self._hover_t = ht
        if done_dt:
            self._down_t = dt_t
        if done_pos and done_ht and done_dt:
            self._ease_timer.stop()
        self.update()

    def _ratio_and_val_from_x(self, pos_x):
        pad = 9.0
        w = max(1.0, float(self.width()) - pad * 2.0)
        ratio = max(0.0, min(1.0, (float(pos_x) - pad) / w))
        val = int(round(self._min + ratio * (self._max - self._min)))
        return ratio, val

    def enterEvent(self, e):
        self._hovered = True
        self._start_ease()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hovered = False
        self._start_ease()
        super().leaveEvent(e)

    def wheelEvent(self, event):
        dy = event.angleDelta().y()
        if dy != 0:
            delta = self._step if dy > 0 else -self._step
            self.setValue(self._value + delta)
            self.sliderReleased.emit()
            event.accept()
            return
        super().wheelEvent(event)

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
        halo_mix = max(self._hover_t * 0.72, self._down_t)
        if halo_mix > 0.01:
            p.setBrush(QColor(255, 255, 255, int(68 * halo_mix)))
            halo_r = 6.5 + 4.2 * halo_mix
            p.drawEllipse(QPointF(kx, cy), halo_r, halo_r)

        r = 6.5 + 0.55 * self._hover_t + 0.65 * self._down_t
        p.setBrush(QColor(255, 255, 255))
        p.setPen(QPen(QColor(0, 0, 0), 2.0))
        p.drawEllipse(QPointF(kx, cy), r, r)


class _SlidingTabBar(QWidget):
    """144Hz segmented tab bar with physically gliding white capsule & color crossfade."""

    tab_clicked = pyqtSignal(int)

    def __init__(self, titles, parent=None):
        super().__init__(parent)
        self._titles = list(titles)
        n = max(1, len(self._titles))
        self._idx = 0
        self._pill_pos = 0.0
        self._hover_idx = -1
        self._hover_alphas = [0.0] * n
        self._press_t = 0.0
        self._pressed_idx = -1
        self._last_ts = time.perf_counter()

        self.setFixedHeight(36)
        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)

    def titles(self):
        return list(self._titles)

    def set_current_index(self, idx, immediate=False):
        n = len(self._titles)
        safe = max(0, min(n - 1, int(idx)))
        self._idx = safe
        if immediate or not self.isVisible():
            self._pill_pos = float(safe)
            self.update()
        else:
            self._ensure_timer()

    def _ensure_timer(self):
        if not self._timer.isActive():
            self._last_ts = time.perf_counter()
            self._timer.setInterval(detect_display_frame_ms(self))
            self._timer.start()

    def _idx_from_x(self, x):
        n = max(1, len(self._titles))
        pad = 3.0
        seg_w = max(1.0, (float(self.width()) - pad * 2.0) / float(n))
        return max(0, min(n - 1, int((float(x) - pad) / seg_w)))

    def _tick(self):
        now = time.perf_counter()
        dt = max(0.001, min(0.05, now - self._last_ts))
        self._last_ts = now

        ap = 1.0 - math.exp(-dt * 22.0)
        ah = 1.0 - math.exp(-dt * 20.0)
        apr = 1.0 - math.exp(-dt * 32.0)

        tgt_pos = float(self._idx)
        self._pill_pos += (tgt_pos - self._pill_pos) * ap
        done = abs(tgt_pos - self._pill_pos) < 0.002
        if done:
            self._pill_pos = tgt_pos

        pt = 1.0 if self._pressed_idx >= 0 else 0.0
        self._press_t += (pt - self._press_t) * apr
        if abs(pt - self._press_t) < 0.004:
            self._press_t = pt
        else:
            done = False

        for i in range(len(self._titles)):
            ht = 1.0 if (i == self._hover_idx and i != self._idx) else 0.0
            self._hover_alphas[i] += (ht - self._hover_alphas[i]) * ah
            if abs(ht - self._hover_alphas[i]) < 0.004:
                self._hover_alphas[i] = ht
            else:
                done = False

        if done:
            self._timer.stop()
        self.update()

    def mouseMoveEvent(self, e):
        idx = self._idx_from_x(e.position().x())
        if idx != self._hover_idx:
            self._hover_idx = idx
            self._ensure_timer()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self._hover_idx = -1
        self._pressed_idx = -1
        self._ensure_timer()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            idx = self._idx_from_x(e.position().x())
            self._pressed_idx = idx
            self._ensure_timer()
            if idx != self._idx:
                self.tab_clicked.emit(idx)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if self._pressed_idx >= 0:
            self._pressed_idx = -1
            self._ensure_timer()
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        h = float(self.height())
        n = max(1, len(self._titles))
        pad = 3.0
        seg_w = max(10.0, (w - pad * 2.0) / float(n))
        pill_h = h - pad * 2.0

        p.setBrush(QColor(10, 10, 10))
        p.setPen(QPen(QColor(255, 255, 255, 52), 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 13.0, 13.0)

        p.setPen(Qt.PenStyle.NoPen)
        for i in range(n):
            ha = self._hover_alphas[i]
            if ha > 0.01:
                rx = pad + float(i) * seg_w
                p.setBrush(QColor(255, 255, 255, int(24 * ha)))
                p.drawRoundedRect(QRectF(rx, pad, seg_w, pill_h), 10.0, 10.0)

        px = pad + self._pill_pos * seg_w
        pill_rect = QRectF(px, pad, seg_w, pill_h)
        if self._press_t > 0.01 and self._pressed_idx == self._idx:
            inset = 1.0 * self._press_t
            pill_rect = pill_rect.adjusted(inset, inset * 0.6, -inset, -inset * 0.6)
        p.setBrush(QColor(255, 255, 255))
        p.drawRoundedRect(pill_rect, 10.0, 10.0)

        font = QFont("Segoe UI Variable Text")
        font.setPixelSize(11)
        for i, title in enumerate(self._titles):
            cover = max(0.0, min(1.0, 1.0 - abs(self._pill_pos - float(i))))
            font.setWeight(QFont.Weight.Bold if cover >= 0.45 else QFont.Weight.DemiBold)
            p.setFont(font)
            p.setPen(_lerp_color(QColor(235, 235, 235), QColor(0, 0, 0), cover))
            rx = pad + float(i) * seg_w
            p.drawText(QRectF(rx, 0.0, seg_w, h), Qt.AlignmentFlag.AlignCenter, title)


class _SlidingStackedWidget(QStackedWidget):
    """144Hz interruptible parallax-crossfade transitions between settings tabs."""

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
            glide = min(135.0, w * 0.26)
            old_shift = self.progress * glide * self.direction
            new_shift = (1.0 - self.progress) * glide * self.direction
            p.setOpacity(max(0.0, 1.0 - min(1.0, self.progress * 1.35)))
            p.drawPixmap(QPointF(-old_shift, 0.0), self.pix_old)
            p.setOpacity(min(1.0, self.progress * 1.15))
            p.drawPixmap(QPointF(new_shift, 0.0), self.pix_new)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._overlay = self._Overlay(self)
        self._anim_start = 0.0
        self._anim_dur = 0.24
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

        if self._timer.isActive() and self._overlay.isVisible():
            old_pix = self._overlay.grab()
        else:
            old_pix = self.widget(old_idx).grab()

        new_w = self.widget(idx)
        self._overlay.direction = 1 if idx > old_idx else -1
        self._overlay.pix_old = old_pix
        self.setCurrentIndex(idx)
        new_w.resize(self.size())
        if new_w.layout() is not None:
            new_w.layout().activate()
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
        self._overlay.progress = 1.0 - pow(1.0 - raw, 4.0)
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

        # 144Hz smooth fade-in / fade-out window transitions
        self._fade_start = 0.0
        self._fade_mode = "in"
        self._allow_immediate_close = False
        self._fade_timer = QTimer(self)
        self._fade_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._fade_timer.timeout.connect(self._tick_fade)

        # 144Hz footer status highlight pulse (palette-based, zero QSS reparse)
        self._status_flash_start = 0.0
        self._status_timer = QTimer(self)
        self._status_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._status_timer.timeout.connect(self._tick_status_pulse)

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
        if isinstance(btn, AppleStudioButton):
            btn.set_align_left(align_left)
            btn.set_active(active, immediate=not btn.isVisible())

    @staticmethod
    def _style_toggle_btn(btn, on):
        if isinstance(btn, AppleStudioButton):
            btn.set_active(on, immediate=not btn.isVisible())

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
        app_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        app_title.setStyleSheet(
            "color: #FFFFFF; font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; "
            "font-size: 16px; font-weight: 700;"
        )
        app_sub = QLabel(f"Live Personalization Studio  •  v{APP_VERSION}")
        app_sub.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        app_sub.setStyleSheet(
            "color: #D4D4D4; font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; "
            "font-size: 11px; font-weight: 600;"
        )
        title_col.addWidget(app_title)
        title_col.addWidget(app_sub)
        title_bar.addLayout(title_col, stretch=1)

        live_badge = QLabel("● Live Sync")
        live_badge.setFixedHeight(24)
        live_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        live_badge.setStyleSheet("""
            background: #111111; color: #FFFFFF;
            border: 1px solid rgba(255, 255, 255, 115); border-radius: 12px;
            font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
            font-size: 10.5px; font-weight: 700; padding: 0 10px;
        """)
        title_bar.addWidget(live_badge)

        close_x = AppleStudioButton("×", kind="close", font_px=15, radius=14.0)
        close_x.setFixedSize(28, 28)
        close_x.clicked.connect(self.close)
        title_bar.addWidget(close_x)
        root.addLayout(title_bar)

        # Gliding 144Hz Navigation Tab Bar
        self.tab_bar = _SlidingTabBar(["Appearance & Pill", "Display & Controls", "Clipboard & App"])
        self.tab_bar.tab_clicked.connect(self._switch_tab)
        root.addWidget(self.tab_bar)

        # Page Stack with 144Hz parallax crossfade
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
            "font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; "
            "font-size: 11px; font-weight: 600;"
        )
        self._apply_footer_shade(212)
        footer.addWidget(self.footer_status, stretch=1)

        reset_btn = AppleStudioButton("Reset Defaults", kind="subtle", font_px=11, radius=11.0)
        reset_btn.setFixedHeight(32)
        reset_btn.setFixedWidth(106)
        reset_btn.clicked.connect(self._on_reset_defaults)
        footer.addWidget(reset_btn)

        done_btn = AppleStudioButton("Done", kind="primary", font_px=12, radius=11.0)
        done_btn.setFixedHeight(32)
        done_btn.setMinimumWidth(88)
        done_btn.clicked.connect(self.close)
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
            btn = AppleStudioButton(label, kind="choice", align_left=True, font_px=11, radius=11.0)
            btn.setFixedHeight(36)
            btn.setIcon(_make_swatch_icon(hex1, hex2))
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
            btn = AppleStudioButton(title, kind="toggle", font_px=11, radius=11.0)
            btn.setFixedHeight(34)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _c=False, k=key: self._toggle_pill_module(k))
            pill_grid.addWidget(btn, i // 2, i % 2)
            self._pill_buttons[key] = btn

        self.clock_fmt_btn = AppleStudioButton("Clock: 24-Hour", kind="toggle", font_px=11, radius=11.0)
        self.clock_fmt_btn.setFixedHeight(34)
        self.clock_fmt_btn.setToolTip("Switch pill clock between 24-hour and 12-hour format")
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

        hk_reset = AppleStudioButton("Default (Ctrl+Space)", kind="subtle", font_px=11, radius=11.0)
        hk_reset.setFixedHeight(34)
        hk_reset.setFixedWidth(138)
        hk_reset.clicked.connect(lambda: self._on_hotkey_captured("ctrl+space"))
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
        self.hover_open_btn = AppleStudioButton("", kind="toggle", font_px=11, radius=11.0)
        self.hover_open_btn.setFixedHeight(34)
        self.hover_open_btn.clicked.connect(lambda: self._toggle_bool_setting("open_on_hover"))
        trig_row.addWidget(self.hover_open_btn, stretch=1)

        self.hud_popup_btn = AppleStudioButton("", kind="toggle", font_px=11, radius=11.0)
        self.hud_popup_btn.setFixedHeight(34)
        self.hud_popup_btn.clicked.connect(lambda: self._toggle_bool_setting("hud_popups_enabled"))
        trig_row.addWidget(self.hud_popup_btn, stretch=1)
        trig_lay.addLayout(trig_row)

        trig_lay.addWidget(self._make_field_label("Auto-Collapse After Cursor Leaves:"))

        delay_row = QHBoxLayout()
        delay_row.setSpacing(6)
        for ms_val, label in _COLLAPSE_DELAY_OPTIONS:
            b = AppleStudioButton(label, kind="choice", font_px=11, radius=11.0)
            b.setFixedHeight(30)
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
        self.clip_capture_btn = AppleStudioButton("", kind="toggle", font_px=11, radius=11.0)
        self.clip_capture_btn.setFixedHeight(34)
        self.clip_capture_btn.clicked.connect(self._toggle_clipboard_pause)
        top_clip.addWidget(self.clip_capture_btn, stretch=1)

        self.clip_clear_btn = AppleStudioButton("Clear Unpinned Clips", kind="subtle", font_px=11, radius=11.0)
        self.clip_clear_btn.setFixedHeight(34)
        self.clip_clear_btn.clicked.connect(self._clear_clips_now)
        top_clip.addWidget(self.clip_clear_btn, stretch=1)
        clip_lay.addLayout(top_clip)

        clip_lay.addWidget(self._make_field_label("Max Saved Clips:"))
        lim_row = QHBoxLayout()
        lim_row.setSpacing(6)
        for val, lbl in _CLIP_LIMIT_OPTIONS:
            b = AppleStudioButton(f"{lbl} items", kind="choice", font_px=11, radius=11.0)
            b.setFixedHeight(30)
            b.clicked.connect(lambda _c=False, v=val: self._set_clip_limit(v))
            lim_row.addWidget(b, stretch=1)
            self._clip_limit_buttons[val] = b
        clip_lay.addLayout(lim_row)

        clip_lay.addWidget(self._make_field_label("Auto-Delete Unpinned Older Than:"))
        age_row = QHBoxLayout()
        age_row.setSpacing(6)
        for val, lbl in _CLIP_AGE_OPTIONS:
            b = AppleStudioButton(lbl, kind="choice", font_px=11, radius=11.0)
            b.setFixedHeight(30)
            b.clicked.connect(lambda _c=False, v=val: self._set_clip_age(v))
            age_row.addWidget(b, stretch=1)
            self._clip_age_buttons[val] = b
        clip_lay.addLayout(age_row)
        lay.addWidget(clip_card)

        # Card 2: System & Updates
        sys_card, sys_lay = self._make_card("Windows Integration & Updates", f"Build v{APP_VERSION}")
        sys_row = QHBoxLayout()
        sys_row.setSpacing(7)
        self.startup_btn = AppleStudioButton("", kind="toggle", font_px=11, radius=11.0)
        self.startup_btn.setFixedHeight(34)
        self.startup_btn.clicked.connect(self._toggle_startup)
        sys_row.addWidget(self.startup_btn, stretch=1)

        self.auto_upd_btn = AppleStudioButton("", kind="toggle", font_px=11, radius=11.0)
        self.auto_upd_btn.setFixedHeight(34)
        self.auto_upd_btn.clicked.connect(self._toggle_auto_update)
        sys_row.addWidget(self.auto_upd_btn, stretch=1)
        sys_lay.addLayout(sys_row)

        chk_upd_btn = AppleStudioButton("Check GitHub for Updates Now", kind="subtle", font_px=11, radius=11.0)
        chk_upd_btn.setFixedHeight(32)
        chk_upd_btn.clicked.connect(self._open_update_check)
        sys_lay.addWidget(chk_upd_btn)

        sys_lay.addWidget(self._make_field_label("Default Focus Timer Duration:"))
        focus_row = QHBoxLayout()
        focus_row.setSpacing(6)
        for val, lbl in _FOCUS_PRESET_OPTIONS:
            fb = AppleStudioButton(lbl, kind="choice", font_px=11, radius=11.0)
            fb.setFixedHeight(30)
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
        self.tab_bar.set_current_index(idx, immediate=not self.isVisible())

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
            b = AppleStudioButton(label, kind="choice", font_px=11, radius=11.0)
            b.setFixedHeight(32)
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
            want_txt = f"{title}: {'On' if on else 'Off'}"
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
        self.hover_open_btn.setText(f"Open on Hover: {'On' if hover_on else 'Click Only'}")
        self._style_toggle_btn(self.hover_open_btn, hover_on)

        hud_on = s.get("hud_popups_enabled", "1") == "1"
        self.hud_popup_btn.setText(f"Hardware HUD Popups: {'On' if hud_on else 'Off'}")
        self._style_toggle_btn(self.hud_popup_btn, hud_on)

        delay_val = s.get("auto_collapse_ms", "180")
        for val, b in self._collapse_buttons.items():
            self._style_choice_btn(b, val == delay_val)

        clip_paused = s.get("clipboard_paused", "0") == "1"
        self.clip_capture_btn.setText(f"Capture: {'Paused' if clip_paused else 'Active'}")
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
        self.startup_btn.setText(f"Windows Startup: {'On' if startup_on else 'Off'}")
        self._style_toggle_btn(self.startup_btn, startup_on)

        auto_upd = s.get("auto_update_check", "1") == "1"
        self.auto_upd_btn.setText(f"Auto-Check Updates: {'On' if auto_upd else 'Off'}")
        self._style_toggle_btn(self.auto_upd_btn, auto_upd)

    def sync_from_db(self, refresh_startup=True):
        self._settings_cache = db.get_all_settings()
        self._apply_cached_ui(refresh_startup=refresh_startup)

    def _flush_pending_writes(self):
        if not self._pending_db_writes:
            return
        items = list(self._pending_db_writes.items())
        self._pending_db_writes.clear()
        db.set_settings_bulk(items)

    def _commit_setting(self, key, val, msg=None, refresh_clipboard=False):
        sval = str(val)
        self._settings_cache[key] = sval
        if refresh_clipboard:
            self._flush_pending_writes()
            db.set_setting(key, sval)
        else:
            self._pending_db_writes[key] = sval
            self._db_flush_timer.start()
        self._apply_cached_ui(refresh_startup=False)
        self._notify_notch(msg, refresh_clipboard=refresh_clipboard)

    def _apply_footer_shade(self, val):
        c = max(0, min(255, int(val)))
        pal = self.footer_status.palette()
        pal.setColor(QPalette.ColorRole.WindowText, QColor(c, c, c))
        self.footer_status.setPalette(pal)

    def _set_status(self, msg):
        if not msg:
            return
        self.footer_status.setText(msg)
        self._apply_footer_shade(255)
        if self.isVisible():
            self._status_flash_start = time.perf_counter()
            if not self._status_timer.isActive():
                self._status_timer.setInterval(detect_display_frame_ms(self))
                self._status_timer.start()

    def _tick_status_pulse(self):
        raw = min(1.0, max(0.0, (time.perf_counter() - self._status_flash_start) / 0.55))
        eased = 1.0 - pow(1.0 - raw, 3.0)
        self._apply_footer_shade(255.0 - 43.0 * eased)
        if raw >= 1.0:
            self._status_timer.stop()

    def _notify_notch(self, msg=None, refresh_clipboard=False):
        if msg:
            self._set_status(msg)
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
        self._set_status(f"Glow intensity set to {val}%")
        if self.notch is not None and hasattr(self.notch, "set_live_glow_intensity"):
            self.notch.set_live_glow_intensity(val)
        self._pending_db_writes["glow_intensity"] = sval
        self._db_flush_timer.start()

    def _toggle_pill_module(self, key):
        cur_on = self._settings_cache.get(key, "1") == "1"
        if cur_on:
            enabled_count = sum(1 for k, _, _ in _PILL_MODULE_ITEMS if self._settings_cache.get(k, "1") == "1")
            if enabled_count <= 1:
                self._set_status("Keep at least 1 widget visible on the pill")
                return
        self._commit_setting(key, "0" if cur_on else "1", "Updated collapsed pill layout")

    def _toggle_clock_format(self):
        cur_24h = self._settings_cache.get("clock_24h", "1") == "1"
        self._commit_setting("clock_24h", "0" if cur_24h else "1", f"Clock switched to {'12-Hour' if cur_24h else '24-Hour'} format")

    def _set_focus_preset(self, mins_str):
        sval = str(mins_str)
        self._settings_cache["timer_focus_min"] = sval
        self._pending_db_writes["timer_focus_min"] = sval
        self._db_flush_timer.start()
        self._apply_cached_ui(refresh_startup=False)
        if self.notch is not None and hasattr(self.notch, "timer_ctrl"):
            self.notch.timer_ctrl.reload_idle_presets()
        self._set_status(f"Default Focus timer set to {mins_str} min")

    def _set_monitor(self, idx):
        self._commit_setting("monitor_index", str(idx), f"Moved notch to Display {idx + 1}")

    def _on_offset_changed(self, val):
        sval = str(val)
        self._settings_cache["top_offset_px"] = sval
        self.offset_val_lbl.setText(f"{val} px")
        self._set_status(f"Top gap set to {val} px")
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
            self._set_status(f"Hotkey updated to {_format_hotkey_label(combo)}")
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
        self._set_status("Cleared unpinned clipboard items")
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
        self._set_status("Checking GitHub releases in DynamicNotch...")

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

    def _tick_fade(self):
        dur = 0.18 if self._fade_mode == "in" else 0.13
        raw = min(1.0, max(0.0, (time.perf_counter() - self._fade_start) / dur))
        if self._fade_mode == "in":
            self.setWindowOpacity(1.0 - pow(1.0 - raw, 4.0))
            if raw >= 1.0:
                self._fade_timer.stop()
        else:
            self.setWindowOpacity(pow(1.0 - raw, 3.0))
            if raw >= 1.0:
                self._fade_timer.stop()
                self._allow_immediate_close = True
                super().close()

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
        self._allow_immediate_close = False
        self._fade_mode = "in"
        self._ensure_bg_cache()
        self.setWindowOpacity(0.0)
        self.show()
        self._dwm_rounded = apply_dwm_rounded_card(self, border_colorref=0x00666666)
        self.raise_()
        self.activateWindow()
        self._fade_start = time.perf_counter()
        self._fade_timer.setInterval(detect_display_frame_ms(self))
        self._fade_timer.start()

    def closeEvent(self, event):
        if (
            not self._allow_immediate_close
            and not QApplication.closingDown()
            and self.isVisible()
            and self.windowOpacity() > 0.05
        ):
            event.ignore()
            if self._fade_mode != "out" or not self._fade_timer.isActive():
                self._flush_pending_writes()
                self._fade_mode = "out"
                self._fade_start = time.perf_counter()
                self._fade_timer.setInterval(detect_display_frame_ms(self))
                self._fade_timer.start()
            return
        self._fade_timer.stop()
        self._status_timer.stop()
        self._flush_pending_writes()
        super().closeEvent(event)

    # ------------------------------------------
    # Native DWM Window Dragging & Cached High-DPI Glass Paint
    # ------------------------------------------
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 72:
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
