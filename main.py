import sys
import os
import math
import random
import ctypes
from ctypes import wintypes
import time
import threading
import psutil

# Per-monitor High DPI awareness
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

from PyQt6.QtCore import (
    Qt, QTimer, QPoint, QPointF, QRect, QRectF, QPropertyAnimation, QEasingCurve,
    pyqtProperty, pyqtSignal, QTime, QDate, QSize
)
from PyQt6.QtGui import (
    QPainter, QColor, QBrush, QPen, QPainterPath, QFont, QFontMetricsF, QIcon,
    QLinearGradient, QAction, QCursor, QPixmap
)
from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QSlider, QLineEdit,
    QHBoxLayout, QVBoxLayout, QStackedWidget, QSystemTrayIcon,
    QMenu, QGraphicsDropShadowEffect, QFrame, QScrollArea, QComboBox,
    QCheckBox, QFileDialog, QMessageBox, QSizePolicy, QGraphicsOpacityEffect
)

# Add current directory to path for clean modular imports
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.insert(0, current_dir)

# Import internal services
import database as db
from ai_service import LocalAIService, AIStreamWorker
from audio_service import AudioController, MediaInfoWorker
from display_service import DisplayController
from clipboard_service import ClipboardService
from hotkey_service import HotkeyService
import startup_service as startup_service

# Power status reader
class SystemPower:
    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [
            ('ACLineStatus', wintypes.BYTE),
            ('BatteryFlag', wintypes.BYTE),
            ('BatteryLifePercent', wintypes.BYTE),
            ('SystemStatusFlag', wintypes.BYTE),
            ('BatteryLifeTime', wintypes.DWORD),
            ('BatteryFullLifeTime', wintypes.DWORD),
        ]

    @classmethod
    def get_status(cls):
        try:
            status = cls.SYSTEM_POWER_STATUS()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
                is_plugged = status.ACLineStatus == 1
                percent = min(100, int(status.BatteryLifePercent))
                return is_plugged, percent
        except Exception:
            pass
        return False, 100


# ==========================================
# VECTOR CUSTOM WIDGETS (Apple-Style Clean Drawing)
# ==========================================
class AppleBatteryWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(62, 16)
        self.percent = 80
        self.is_plugged = True

    def set_status(self, is_plugged, pct):
        self.is_plugged = is_plugged
        self.percent = max(0, min(100, pct))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        # 1. High-DPI Tabular Percentage Number
        if self.is_plugged:
            num_col = QColor(52, 211, 153)  # Emerald green
        elif self.percent <= 15:
            num_col = QColor(248, 113, 113)  # Red
        elif self.percent <= 25:
            num_col = QColor(251, 191, 36)   # Amber
        else:
            num_col = QColor(243, 244, 246)  # Crisp white

        font = QFont("Segoe UI Variable Display", 10, QFont.Weight.DemiBold)
        fm = QFontMetricsF(font)
        text = f"{self.percent}%"
        baseline_y = (16.0 + fm.ascent() - fm.descent()) / 2.0
        path = QPainterPath()
        path.addText(QPointF(0, baseline_y), font, text)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(num_col))
        painter.drawPath(path)

        # 2. Vector Battery Capsule
        bx = 38.0
        by = 3.0
        bw = 20.0
        bh = 10.0

        # Capsule border
        painter.setPen(QPen(QColor(255, 255, 255, 120), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(bx, by, bw, bh), 2.5, 2.5)

        # Terminal cap
        painter.fillRect(QRectF(bx + bw + 1.0, by + 3.0, 1.5, 4.0), QColor(255, 255, 255, 120))

        # Fill level
        fill_w = max(0.0, (bw - 3.0) * (self.percent / 100.0))
        fill_color = QColor(52, 211, 153) if (self.is_plugged or self.percent > 20) else (
            QColor(248, 113, 113) if self.percent <= 15 else QColor(251, 191, 36)
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(fill_color))
        painter.drawRoundedRect(QRectF(bx + 1.5, by + 1.5, fill_w, bh - 3.0), 1.5, 1.5)


class AppleCameraDotWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(14, 14)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Outer bezel
        painter.setPen(QPen(QColor(38, 42, 53), 1.0))
        painter.setBrush(QBrush(QColor(8, 10, 14)))
        painter.drawEllipse(QRectF(1.0, 1.0, 11.0, 11.0))

        # Inner lens aperture
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(2, 3, 5)))
        painter.drawEllipse(QRectF(3.0, 3.0, 7.0, 7.0))

        # Optical lens blue-violet reflection
        painter.setBrush(QBrush(QColor(59, 130, 246, 200)))
        painter.drawEllipse(QRectF(5.0, 5.0, 2.0, 2.0))


class AppleFaceCompanionWidget(QWidget):
    """
    Apple Dynamic Island Living Face Companion.
    An animated, expressive digital companion that lives inside the Dynamic Island.
    Features:
    - Natural blinks and double-blinks
    - Glancing / looking around (saccadic eye movement)
    - Mouse cursor gaze tracking
    - Real-time music/beat grooving (bobs to audio peaks)
    - Playful winks and happy crescent smiles (^ ^)
    - Interactive touch/poke reaction with soft rosy blush on click
    - Hover excitement when cursor enters the notch
    - Sleepy breathing cycle after periods of inactivity
    - Pure white vector bezier rendering with subtle dashed eyebrows and expression guides
    """
    def __init__(self, size=26, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._size = size
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        # Vector face state variables
        self.eye_scale_y_l = 1.0
        self.eye_scale_y_r = 1.0
        self.eye_offset_x = 0.0
        self.eye_offset_y = 0.0
        self.target_offset_x = 0.0
        self.target_offset_y = 0.0
        self.mouth_smile = 1.0
        self.target_mouth_smile = 1.0
        self.bounce_y = 0.0
        self.target_bounce_y = 0.0
        self.blush_opacity = 0.0
        self.is_happy = False

        # Activity State Machine
        self.current_activity = 'idle'  # 'idle', 'blink', 'double_blink', 'wink_l', 'wink_r', 'look', 'happy', 'sleepy', 'groove'
        self.activity_start_time = time.time()
        self.activity_duration = 0.0
        self.next_action_time = time.time() + 1.5
        self.last_user_activity = time.time()

        # Audio groove state
        self.is_grooving = False
        self.groove_phase = 0.0
        self.groove_intensity = 0.0

        # Frame animation loop (30 FPS)
        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self._animation_tick)
        self.anim_timer.start(33)

    def _animation_tick(self):
        now = time.time()
        dt = 0.033

        # 1. Inactivity check for sleepy mode (>180s idle)
        idle_time = now - self.last_user_activity
        if idle_time > 180.0 and self.current_activity not in ('sleepy', 'groove'):
            self._start_activity('sleepy', 60.0)

        # 2. Activity state machine
        if self.current_activity == 'idle':
            if now >= self.next_action_time:
                self._pick_next_activity()
        else:
            elapsed = now - self.activity_start_time
            if elapsed >= self.activity_duration and self.current_activity != 'groove':
                self._finish_activity()
            else:
                self._update_current_activity(elapsed)

        # 3. Smooth spring interpolation towards targets
        self.eye_offset_x += (self.target_offset_x - self.eye_offset_x) * 0.25
        self.eye_offset_y += (self.target_offset_y - self.eye_offset_y) * 0.25
        self.mouth_smile += (self.target_mouth_smile - self.mouth_smile) * 0.2
        self.bounce_y += (self.target_bounce_y - self.bounce_y) * 0.3

        # 4. Fade rosy cheek blush
        if self.blush_opacity > 0.0:
            self.blush_opacity = max(0.0, self.blush_opacity - dt * 0.8)

        self.update()

    def _pick_next_activity(self):
        if self.is_grooving:
            self._start_activity('groove', 1.0)
            return

        choice = random.choices(
            ['blink', 'look_left', 'look_right', 'look_up', 'happy', 'wink', 'double_blink'],
            weights=[35, 15, 15, 8, 14, 9, 4]
        )[0]

        if choice == 'blink':
            self._start_activity('blink', 0.16)
        elif choice == 'double_blink':
            self._start_activity('double_blink', 0.32)
        elif choice == 'look_left':
            self.target_offset_x = -1.8
            self.target_offset_y = 0.0
            self._start_activity('look', 1.2)
        elif choice == 'look_right':
            self.target_offset_x = 1.8
            self.target_offset_y = 0.0
            self._start_activity('look', 1.2)
        elif choice == 'look_up':
            self.target_offset_x = 0.0
            self.target_offset_y = -1.2
            self._start_activity('look', 1.0)
        elif choice == 'happy':
            self.target_bounce_y = -2.0
            self.target_mouth_smile = 1.45
            self.is_happy = True
            self._start_activity('happy', 0.9)
        elif choice == 'wink':
            self._start_activity('wink_l' if random.random() > 0.5 else 'wink_r', 0.38)

    def _start_activity(self, name, duration):
        self.current_activity = name
        self.activity_start_time = time.time()
        self.activity_duration = duration

    def _update_current_activity(self, elapsed):
        p = min(1.0, elapsed / max(0.01, self.activity_duration))

        if self.current_activity == 'blink':
            scale = math.cos(p * math.pi * 2.0)
            self.eye_scale_y_l = max(0.08, (scale + 1.0) / 2.0)
            self.eye_scale_y_r = self.eye_scale_y_l
        elif self.current_activity == 'double_blink':
            scale = math.cos(p * math.pi * 4.0)
            self.eye_scale_y_l = max(0.08, (scale + 1.0) / 2.0)
            self.eye_scale_y_r = self.eye_scale_y_l
        elif self.current_activity == 'wink_l':
            self.eye_scale_y_l = 0.08
            self.eye_scale_y_r = 1.0
            self.target_mouth_smile = 1.3
        elif self.current_activity == 'wink_r':
            self.eye_scale_y_r = 0.08
            self.eye_scale_y_l = 1.0
            self.target_mouth_smile = 1.3
        elif self.current_activity == 'happy':
            bounce = math.sin(p * math.pi * 3.0) * math.exp(-p * 3.0)
            self.target_bounce_y = -2.2 * bounce
            self.eye_scale_y_l = 0.6 + 0.4 * (1.0 - math.sin(p * math.pi))
            self.eye_scale_y_r = self.eye_scale_y_l
        elif self.current_activity == 'sleepy':
            t = time.time()
            self.eye_scale_y_l = 0.12
            self.eye_scale_y_r = 0.12
            self.target_offset_x = 0.0
            self.target_offset_y = 0.5
            self.target_bounce_y = math.sin(t * 1.5) * 0.8
            self.target_mouth_smile = 0.85
        elif self.current_activity == 'groove':
            self.groove_phase += 0.35
            self.target_bounce_y = -math.fabs(math.sin(self.groove_phase)) * (1.8 + self.groove_intensity * 2.8)
            self.target_mouth_smile = 1.1 + self.groove_intensity * 0.45
            self.target_offset_x = math.sin(self.groove_phase * 0.5) * 1.2
            if random.random() < 0.04:
                self.eye_scale_y_l = 0.12
                self.eye_scale_y_r = 0.12

    def _finish_activity(self):
        self.current_activity = 'idle'
        self.eye_scale_y_l = 1.0
        self.eye_scale_y_r = 1.0
        self.target_offset_x = 0.0
        self.target_offset_y = 0.0
        self.target_mouth_smile = 1.0
        self.target_bounce_y = 0.0
        self.is_happy = False
        self.next_action_time = time.time() + random.uniform(1.8, 4.2)

    def trigger_groove(self, peak_value):
        self.last_user_activity = time.time()
        groove_active = (peak_value > 0.035)
        self.is_grooving = groove_active
        self.groove_intensity = min(1.0, peak_value * 2.5)
        if groove_active and self.current_activity != 'groove':
            self._start_activity('groove', 1.0)
        elif not groove_active and self.current_activity == 'groove':
            self._finish_activity()

    def track_cursor(self, dx, dy):
        dist = math.hypot(dx, dy)
        if dist < 650:
            self.last_user_activity = time.time()
            if self.current_activity in ('idle', 'look'):
                self.target_offset_x = max(-2.0, min(2.0, dx / 160.0))
                self.target_offset_y = max(-1.4, min(1.4, dy / 130.0))

    def trigger_hover(self):
        self.last_user_activity = time.time()
        self.target_mouth_smile = 1.45
        self.target_bounce_y = -1.6
        self.eye_scale_y_l = 1.15
        self.eye_scale_y_r = 1.15
        self.target_offset_y = -0.8
        self._start_activity('look', 0.9)

    def trigger_poke(self):
        self.last_user_activity = time.time()
        self.blush_opacity = 1.0
        self.target_bounce_y = -3.5
        self.target_mouth_smile = 1.6
        self.is_happy = True
        self._start_activity('happy', 1.2)

    def mousePressEvent(self, e):
        self.trigger_poke()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        scale = w / 32.0

        cx = w / 2.0
        cy = (h / 2.0) + self.bounce_y

        eye_r = 2.4 * scale
        eye_spacing = 6.2 * scale
        eye_y = cy - 2.2 * scale + self.eye_offset_y
        mouth_y = cy + 4.2 * scale

        # Faint dashed eyebrows (translucent pure white, matching screenshot)
        eb_pen = QPen(QColor(255, 255, 255, 75), 0.9 * scale, Qt.PenStyle.DotLine)
        p.setPen(eb_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        eb_l = QPainterPath()
        eb_l.moveTo(cx - eye_spacing - 3.5*scale + self.eye_offset_x*0.5, eye_y - 3.2*scale)
        eb_l.quadTo(cx - eye_spacing + self.eye_offset_x*0.5, eye_y - 4.8*scale, cx - eye_spacing + 3.5*scale + self.eye_offset_x*0.5, eye_y - 3.2*scale)
        p.drawPath(eb_l)

        eb_r = QPainterPath()
        eb_r.moveTo(cx + eye_spacing - 3.5*scale + self.eye_offset_x*0.5, eye_y - 3.2*scale)
        eb_r.quadTo(cx + eye_spacing + self.eye_offset_x*0.5, eye_y - 4.8*scale, cx + eye_spacing + 3.5*scale + self.eye_offset_x*0.5, eye_y - 3.2*scale)
        p.drawPath(eb_r)

        # Faint dashed guide trace for smile (matching screenshot)
        faint_m = QPen(QColor(255, 255, 255, 40), 0.7 * scale, Qt.PenStyle.DotLine)
        p.setPen(faint_m)
        faint_path = QPainterPath()
        faint_path.moveTo(cx - 6.2*scale, mouth_y - 2.0*scale)
        faint_path.quadTo(cx, mouth_y + 1.2*scale, cx + 6.2*scale, mouth_y - 2.0*scale)
        p.drawPath(faint_path)

        # Soft Rosy Cheek Blush on poke/happy
        if self.blush_opacity > 0.05:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(251, 113, 133, int(155 * self.blush_opacity)))
            p.drawEllipse(QPointF(cx - eye_spacing - 1.5*scale, eye_y + 3.5*scale), 2.2*scale, 1.3*scale)
            p.drawEllipse(QPointF(cx + eye_spacing + 1.5*scale, eye_y + 3.5*scale), 2.2*scale, 1.3*scale)

        # Eyes: Pure White filled ellipses (or crescent arcs if happy)
        lx = cx - eye_spacing + self.eye_offset_x
        rx = cx + eye_spacing + self.eye_offset_x

        if self.is_happy and self.eye_scale_y_l > 0.4:
            p.setPen(QPen(QColor(255, 255, 255), 1.5 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            c_l = QPainterPath()
            c_l.moveTo(lx - eye_r, eye_y + 0.8*scale)
            c_l.quadTo(lx, eye_y - 2.0*scale, lx + eye_r, eye_y + 0.8*scale)
            p.drawPath(c_l)
            c_r = QPainterPath()
            c_r.moveTo(rx - eye_r, eye_y + 0.8*scale)
            c_r.quadTo(rx, eye_y - 2.0*scale, rx + eye_r, eye_y + 0.8*scale)
            p.drawPath(c_r)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255))
            if self.eye_scale_y_l > 0.2:
                p.drawEllipse(QPointF(lx, eye_y), eye_r, eye_r * self.eye_scale_y_l)
            else:
                p.setPen(QPen(QColor(255, 255, 255), 1.3 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(lx - eye_r, eye_y), QPointF(lx + eye_r, eye_y))
                p.setPen(Qt.PenStyle.NoPen)

            if self.eye_scale_y_r > 0.2:
                p.drawEllipse(QPointF(rx, eye_y), eye_r, eye_r * self.eye_scale_y_r)
            else:
                p.setPen(QPen(QColor(255, 255, 255), 1.3 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(rx - eye_r, eye_y), QPointF(rx + eye_r, eye_y))
                p.setPen(Qt.PenStyle.NoPen)

        # Mouth Smile: Pure White curve with round caps
        pen_mouth = QPen(QColor(255, 255, 255), 1.7 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen_mouth)
        p.setBrush(Qt.BrushStyle.NoBrush)

        mouth_w = 5.2 * scale
        m_path = QPainterPath()
        m_depth = 2.4 * scale * self.mouth_smile
        m_path.moveTo(cx - mouth_w, mouth_y - 0.8 * scale)
        m_path.quadTo(cx, mouth_y + m_depth, cx + mouth_w, mouth_y - 0.8 * scale)
        p.drawPath(m_path)


class AppleWaveformWidget(QWidget):
    """
    Symmetrical 10-bar dual-burst sound wave matching Apple Dynamic Island music wave.
    Expands symmetrically vertically from the center midline, with audio-reactive bouncing
    and resting flat grey dots when paused or silent.
    """
    PROFILE = [0.426, 0.705, 1.000, 0.705, 0.410, 0.557, 0.705, 1.000, 0.705, 0.426]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(44, 16)
        self.bars = [2.4] * 10
        self.is_playing = False

    def update_audio_sync(self, peak_val, is_media_playing=False):
        """Syncs the 10 dual-burst equalizer bars in real-time with actual audio playback."""
        is_audio_active = (peak_val > 0.015) or (is_media_playing and peak_val > 0.005)
        self.is_playing = is_audio_active

        if is_audio_active:
            t = time.time() * 22.0
            eff_peak = max(peak_val, 0.38 if is_media_playing else 0.0)
            phases = [0.0, 0.7, 1.4, 2.1, 2.8, 3.5, 4.2, 4.9, 5.6, 6.3]
            targets = []
            for i, base_p in enumerate(self.PROFILE):
                jitter = 0.78 + 0.30 * math.sin(t * 1.6 + phases[i])
                h = 2.4 + (eff_peak * 11.6 * base_p * jitter)
                targets.append(max(2.4, min(14.0, h)))
        else:
            # Paused or silent: resting 2.4px flat dots at midline
            targets = [2.4] * 10

        # Fast attack, smooth decay
        for i in range(10):
            if targets[i] >= self.bars[i]:
                self.bars[i] = targets[i]
            else:
                self.bars[i] = self.bars[i] * 0.72 + targets[i] * 0.28

        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)

        # Vibrant Coral-Rose ONLY when sound/music is actually playing
        # When paused or silent, muted dark grey resting bars (never red when paused)
        if self.is_playing:
            color = QColor(255, 55, 95)  # Apple Dynamic Island active music wave
        else:
            color = QColor(82, 82, 91, 150)  # Muted grey idle resting state

        painter.setBrush(QBrush(color))

        bw = 2.4
        gap = 2.0
        cy = self.height() / 2.0

        for i, h in enumerate(self.bars):
            bx = 1.0 + float(i) * (bw + gap)
            by = cy - (float(h) / 2.0)
            painter.drawRoundedRect(QRectF(bx, by, bw, float(h)), bw / 2.0, bw / 2.0)


class AppleClockWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(44, 16)
        self.time_str = "12:00"

    def set_time(self, t_str):
        if self.time_str != t_str:
            self.time_str = t_str
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        font = QFont("Segoe UI Variable Display", 10, QFont.Weight.Bold)
        fm = QFontMetricsF(font)
        text_w = fm.horizontalAdvance(self.time_str)
        x = max(0.0, float(self.width()) - text_w)
        baseline_y = (float(self.height()) + fm.ascent() - fm.descent()) / 2.0

        path = QPainterPath()
        path.addText(QPointF(x, baseline_y), font, self.time_str)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(255, 255, 255)))
        painter.drawPath(path)


# ==========================================
# APPLE SF-SYMBOLS STYLE VECTOR CONTROLS
# ==========================================
class AppleIconButton(QPushButton):
    def __init__(self, icon_type, size=28, bg_color=None, fg_color=None, parent=None):
        super().__init__(parent)
        self.icon_type = icon_type
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bg_color = bg_color or QColor(39, 39, 42)
        self.fg_color = fg_color or QColor(228, 228, 231)
        self.hovered = False
        self.pressed = False

    def set_icon_type(self, icon_type):
        if self.icon_type != icon_type:
            self.icon_type = icon_type
            self.update()

    def enterEvent(self, e):
        self.hovered = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.hovered = False
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        self.pressed = True
        self.update()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self.pressed = False
        self.update()
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(0, 0, self.width(), self.height())
        cx, cy = rect.center().x(), rect.center().y()

        bg = self.bg_color
        if self.pressed:
            bg = bg.darker(115)
        elif self.hovered:
            bg = bg.lighter(125)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(bg))
        p.drawEllipse(rect)

        fg = self.fg_color
        if self.hovered and fg == QColor(228, 228, 231):
            fg = QColor(255, 255, 255)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(fg))

        if self.icon_type == 'play':
            s = self.width() * 0.40
            path = QPainterPath()
            path.moveTo(cx - s * 0.32, cy - s * 0.52)
            path.lineTo(cx + s * 0.58, cy)
            path.lineTo(cx - s * 0.32, cy + s * 0.52)
            path.closeSubpath()
            p.drawPath(path)

        elif self.icon_type == 'pause':
            bw = 3.2
            bh = self.width() * 0.40
            gap = 4.0
            p.drawRoundedRect(QRectF(cx - gap/2 - bw, cy - bh/2, bw, bh), 1.2, 1.2)
            p.drawRoundedRect(QRectF(cx + gap/2, cy - bh/2, bw, bh), 1.2, 1.2)

        elif self.icon_type == 'next':
            s = self.width() * 0.26
            t1 = QPainterPath()
            t1.moveTo(cx - s * 0.9, cy - s * 0.6)
            t1.lineTo(cx, cy)
            t1.lineTo(cx - s * 0.9, cy + s * 0.6)
            t1.closeSubpath()
            p.drawPath(t1)

            t2 = QPainterPath()
            t2.moveTo(cx, cy - s * 0.6)
            t2.lineTo(cx + s * 0.9, cy)
            t2.lineTo(cx, cy + s * 0.6)
            t2.closeSubpath()
            p.drawPath(t2)

            p.drawRoundedRect(QRectF(cx + s * 0.9, cy - s * 0.6, 2.0, s * 1.2), 1.0, 1.0)

        elif self.icon_type == 'prev':
            s = self.width() * 0.26
            p.drawRoundedRect(QRectF(cx - s * 0.9 - 2.0, cy - s * 0.6, 2.0, s * 1.2), 1.0, 1.0)

            t1 = QPainterPath()
            t1.moveTo(cx, cy - s * 0.6)
            t1.lineTo(cx - s * 0.9, cy)
            t1.lineTo(cx, cy + s * 0.6)
            t1.closeSubpath()
            p.drawPath(t1)

            t2 = QPainterPath()
            t2.moveTo(cx + s * 0.9, cy - s * 0.6)
            t2.lineTo(cx, cy)
            t2.lineTo(cx + s * 0.9, cy + s * 0.6)
            t2.closeSubpath()
            p.drawPath(t2)

        elif self.icon_type == 'collapse':
            pen = QPen(fg, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            s = 3.5
            path = QPainterPath()
            path.moveTo(cx - s, cy + 1.8)
            path.lineTo(cx, cy - 2.2)
            path.lineTo(cx + s, cy + 1.8)
            p.drawPath(path)

        elif self.icon_type == 'send':
            s = 4.5
            path = QPainterPath()
            path.moveTo(cx - s * 0.8, cy - s * 0.9)
            path.lineTo(cx + s * 1.1, cy)
            path.lineTo(cx - s * 0.8, cy + s * 0.9)
            path.lineTo(cx - s * 0.3, cy)
            path.closeSubpath()
            p.drawPath(path)

        elif self.icon_type == 'copy':
            p.setPen(QPen(fg, 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(cx - 4.0, cy - 4.5, 6.0, 6.0), 1.0, 1.0)
            p.setBrush(QBrush(bg))
            p.drawRoundedRect(QRectF(cx - 2.0, cy - 2.5, 6.0, 6.0), 1.0, 1.0)


class ApplePinButton(QPushButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(18, 18)
        self.is_pinned = False
        self.hovered = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_pinned(self, pinned):
        self.is_pinned = pinned
        self.update()

    def enterEvent(self, e):
        self.hovered = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.hovered = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        bg = QColor(99, 102, 241) if self.is_pinned else (QColor(39, 39, 42) if self.hovered else QColor(24, 24, 27))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(bg))
        p.drawEllipse(QRectF(0, 0, 18, 18))

        fg = QColor(255, 255, 255) if (self.is_pinned or self.hovered) else QColor(161, 161, 170)
        p.save()
        p.translate(9, 9)
        p.rotate(28)
        pen = QPen(fg, 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(QBrush(fg) if self.is_pinned else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(-2.8, -4.5, 5.6, 3.8), 1.0, 1.0)
        p.drawLine(QPointF(0, -0.7), QPointF(0, 4.5))
        p.restore()


class AppleChipButton(QPushButton):
    def __init__(self, icon_type, text, parent=None):
        super().__init__(parent)
        self.icon_type = icon_type
        self.label_text = text
        self.is_active = False
        self.hovered = False
        self.setFixedHeight(23)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_active(self, active):
        self.is_active = active
        self.update()

    def enterEvent(self, e):
        self.hovered = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.hovered = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        w, h = self.width(), self.height()
        bg = QColor(48, 48, 54) if self.is_active else (QColor(36, 36, 42) if self.hovered else QColor(26, 26, 30))
        border_col = QColor(82, 82, 91) if self.is_active else (QColor(55, 55, 62) if self.hovered else QColor(42, 42, 48))

        p.setPen(QPen(border_col, 0.8))
        p.setBrush(QBrush(bg))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 11.0, 11.0)

        fg = QColor(255, 255, 255) if self.is_active else (QColor(244, 244, 245) if self.hovered else QColor(212, 212, 216))

        p.save()
        ix, iy = 8.0, h / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(fg))

        if self.icon_type == 'music':
            p.translate(ix, iy - 5.0)
            p.drawEllipse(QRectF(0, 5.8, 3.2, 2.6))
            p.drawEllipse(QRectF(5.0, 4.8, 3.2, 2.6))
            p.fillRect(QRectF(2.3, 1.2, 0.9, 5.8), fg)
            p.fillRect(QRectF(7.3, 0.2, 0.9, 5.8), fg)
            beam = QPainterPath()
            beam.moveTo(2.3, 1.2)
            beam.lineTo(8.2, 0.2)
            beam.lineTo(8.2, 2.0)
            beam.lineTo(2.3, 3.0)
            beam.closeSubpath()
            p.drawPath(beam)

        elif self.icon_type == 'ai':
            s = 4.0
            path = QPainterPath()
            path.moveTo(ix + 3.5, iy - s)
            path.quadTo(ix + 3.5, iy, ix + 3.5 + s, iy)
            path.quadTo(ix + 3.5, iy, ix + 3.5, iy + s)
            path.quadTo(ix + 3.5, iy, ix + 3.5 - s, iy)
            path.quadTo(ix + 3.5, iy, ix + 3.5, iy - s)
            p.drawPath(path)

        elif self.icon_type == 'clips':
            p.translate(ix, iy - 5.0)
            p.setPen(QPen(fg, 0.9))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(0, 0, 7.0, 9.0), 1.2, 1.2)
            p.fillRect(QRectF(1.8, 2.5, 3.4, 0.9), fg)
            p.fillRect(QRectF(1.8, 4.8, 3.4, 0.9), fg)

        elif self.icon_type == 'controls':
            p.translate(ix, iy - 5.0)
            p.setPen(QPen(fg, 0.9))
            p.drawLine(QPointF(2.0, 0), QPointF(2.0, 9.5))
            p.drawLine(QPointF(6.0, 0), QPointF(6.0, 9.5))
            p.fillRect(QRectF(0.6, 2.2, 2.8, 1.8), fg)
            p.fillRect(QRectF(4.6, 5.5, 2.8, 1.8), fg)

        p.restore()

        font = QFont('Segoe UI Variable Display', 10, QFont.Weight.Bold if self.is_active else QFont.Weight.DemiBold)
        fm = QFontMetricsF(font)
        baseline_y = (h + fm.ascent() - fm.descent()) / 2.0
        path = QPainterPath()
        path.addText(QPointF(21.0, baseline_y), font, self.label_text)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(fg))
        p.drawPath(path)


class AppleVectorLabel(QWidget):
    """
    High-DPI Retina Vector Text Label.
    Uses bezier outline rendering via QPainterPath.addText to completely
    eliminate Windows ClearType subpixel blur, color fringing, and raster downsampling.
    """
    def __init__(self, text="", font_size=12, font_weight=QFont.Weight.Bold, color=QColor(255, 255, 255), parent=None):
        super().__init__(parent)
        self._raw_text = text
        self._font_size = font_size
        self._font_weight = font_weight
        self._font = QFont("Segoe UI Variable Display", font_size, font_weight)
        self._color = color
        fm = QFontMetricsF(self._font)
        self.setFixedHeight(int(fm.height()) + 2)

    def setText(self, text):
        if self._raw_text != text:
            self._raw_text = text
            self.update()

    def text(self):
        return self._raw_text

    def setColor(self, color):
        self._color = color
        self.update()

    def setFontConfig(self, font_size, font_weight, color=None):
        self._font_size = font_size
        self._font_weight = font_weight
        self._font = QFont("Segoe UI Variable Display", font_size, font_weight)
        if color:
            self._color = color
        fm = QFontMetricsF(self._font)
        self.setFixedHeight(int(fm.height()) + 2)
        self.update()

    def paintEvent(self, e):
        if not self._raw_text:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        fm = QFontMetricsF(self._font)
        avail_w = max(10.0, float(self.width()))
        disp_text = fm.elidedText(self._raw_text, Qt.TextElideMode.ElideRight, avail_w)

        baseline_y = (self.height() + fm.ascent() - fm.descent()) / 2.0
        path = QPainterPath()
        path.addText(QPointF(0, baseline_y), self._font, disp_text)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(self._color))
        p.drawPath(path)


class AppleAlbumArtWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(40, 40)
        self.pixmap = None
        self.current_path = ""

    def set_album_art(self, art_source):
        """Sets the album art from a file path or QPixmap. Pass None to show default Apple Music icon."""
        if not art_source:
            if self.pixmap is not None:
                self.pixmap = None
                self.current_path = ""
                self.update()
            return

        if isinstance(art_source, str):
            if art_source == self.current_path and self.pixmap is not None:
                return
            if os.path.exists(art_source):
                px = QPixmap(art_source)
                if not px.isNull():
                    self.pixmap = px
                    self.current_path = art_source
                    self.update()
                    return
        elif isinstance(art_source, QPixmap) and not art_source.isNull():
            self.pixmap = art_source
            self.current_path = ""
            self.update()
            return

        if self.pixmap is not None:
            self.pixmap = None
            self.current_path = ""
            self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        rect = QRectF(0, 0, self.width(), self.height())

        # If live album art photo is loaded, render rounded image with Apple-style glass border
        if self.pixmap and not self.pixmap.isNull():
            path = QPainterPath()
            path.addRoundedRect(rect, 10.0, 10.0)
            p.setClipPath(path)

            scaled = self.pixmap.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation
            )
            sx = (scaled.width() - self.width()) // 2
            sy = (scaled.height() - self.height()) // 2
            p.drawPixmap(0, 0, scaled, sx, sy, self.width(), self.height())

            # Subtle Apple glass border
            p.setClipping(False)
            p.setPen(QPen(QColor(255, 255, 255, 30), 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 10.0, 10.0)
            return

        # Default fallback: Apple Music Coral Gradient Card with Music Note
        grad = QLinearGradient(0, 0, 40, 40)
        grad.setColorAt(0.0, QColor(250, 45, 72))
        grad.setColorAt(1.0, QColor(251, 113, 133))

        p.setPen(QPen(QColor(255, 255, 255, 35), 0.8))
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(rect, 10.0, 10.0)

        p.save()
        p.translate(14.0, 13.0)
        fg = QColor(255, 255, 255)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(fg))

        p.drawEllipse(QRectF(0, 8.5, 4.8, 3.8))
        p.drawEllipse(QRectF(8.0, 7.0, 4.8, 3.8))
        p.fillRect(QRectF(3.8, 1.8, 1.4, 8.5), fg)
        p.fillRect(QRectF(11.8, 0.0, 1.4, 8.5), fg)
        beam = QPainterPath()
        beam.moveTo(3.8, 1.8)
        beam.lineTo(13.2, 0.0)
        beam.lineTo(13.2, 2.8)
        beam.lineTo(3.8, 4.6)
        beam.closeSubpath()
        p.drawPath(beam)
        p.restore()


class AppleVolumeHUD(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(16)
        self.vol = 75

    def set_volume(self, v):
        self.vol = v
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        fg = QColor(228, 228, 231)
        path = QPainterPath()
        path.moveTo(1.0, 5.0)
        path.lineTo(3.5, 5.0)
        path.lineTo(6.5, 2.5)
        path.lineTo(6.5, 13.5)
        path.lineTo(3.5, 11.0)
        path.lineTo(1.0, 11.0)
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(fg))
        p.drawPath(path)

        p.setPen(QPen(fg, 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(5.0, 4.5, 5.0, 7.0), -60 * 16, 120 * 16)
        if self.vol > 50:
            p.drawArc(QRectF(7.0, 3.0, 5.0, 10.0), -60 * 16, 120 * 16)

        font = QFont('Segoe UI Variable Small', 10, QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(fg)
        p.drawText(QRectF(16.0, 0, 120, 16), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, f'Volume {self.vol}%')


class AppleSparkleWidget(QWidget):
    def __init__(self, size=16, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        s = self.width() * 0.42

        path = QPainterPath()
        path.moveTo(cx, cy - s)
        path.quadTo(cx, cy, cx + s, cy)
        path.quadTo(cx, cy, cx, cy + s)
        path.quadTo(cx, cy, cx - s, cy)
        path.quadTo(cx, cy, cx, cy - s)

        p.setPen(Qt.PenStyle.NoPen)
        grad = QLinearGradient(0, 0, self.width(), self.height())
        grad.setColorAt(0.0, QColor(244, 114, 182))
        grad.setColorAt(0.5, QColor(167, 139, 250))
        grad.setColorAt(1.0, QColor(96, 165, 250))
        p.setBrush(QBrush(grad))
        p.drawPath(path)


class AppleVectorIconWidget(QWidget):
    def __init__(self, icon_type, size=16, color=None, parent=None):
        super().__init__(parent)
        self.icon_type = icon_type
        self.setFixedSize(size, size)
        self.color = color or QColor(255, 255, 255)

    def set_color(self, c):
        self.color = c
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        fg = self.color

        if self.icon_type == 'speaker':
            path = QPainterPath()
            path.moveTo(1.5, 5.0)
            path.lineTo(4.0, 5.0)
            path.lineTo(7.0, 2.5)
            path.lineTo(7.0, 13.5)
            path.lineTo(4.0, 11.0)
            path.lineTo(1.5, 11.0)
            path.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(fg))
            p.drawPath(path)

            p.setPen(QPen(fg, 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(5.5, 4.5, 5.0, 7.0), -60 * 16, 120 * 16)
            p.drawArc(QRectF(7.5, 3.0, 5.5, 10.0), -60 * 16, 120 * 16)

        elif self.icon_type == 'sun':
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(fg))
            p.drawEllipse(QRectF(cx - 3.2, cy - 3.2, 6.4, 6.4))
            pen = QPen(fg, 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            for i in range(8):
                angle = i * (math.pi / 4.0)
                r1, r2 = 5.0, 7.2
                x1 = cx + math.cos(angle) * r1
                y1 = cy + math.sin(angle) * r1
                x2 = cx + math.cos(angle) * r2
                y2 = cy + math.sin(angle) * r2
                p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        elif self.icon_type == 'doc':
            p.setPen(QPen(fg, 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(cx - 4.5, cy - 5.5, 9.0, 11.0), 1.5, 1.5)
            p.fillRect(QRectF(cx - 2.5, cy - 2.5, 5.0, 1.0), fg)
            p.fillRect(QRectF(cx - 2.5, cy + 0.5, 5.0, 1.0), fg)
            p.fillRect(QRectF(cx - 2.5, cy + 3.5, 3.0, 1.0), fg)


# ==========================================
# MAIN APPLE DYNAMIC NOTCH
# ==========================================
class AppleDynamicNotch(QWidget):
    def __init__(self):
        super().__init__()

        # State definitions
        self.STATE_COLLAPSED = 0
        self.STATE_EXPANDED = 1
        self.current_state = self.STATE_COLLAPSED

        # Apple Dynamic Island Dimensions (Pixel-Perfect Horizontal Centered Pill)
        self.COLLAPSED_W = 224
        self.COLLAPSED_H = 32
        self.COLLAPSED_RADIUS = 16

        self.EXPANDED_W = 450
        self.EXPANDED_H = 88
        self.EXPANDED_RADIUS = 24

        self._current_radius = self.COLLAPSED_RADIUS
        self._current_size = QSize(self.COLLAPSED_W, self.COLLAPSED_H)

        self.active_island_mode = 0  # 0=Music, 1=AI, 2=Clipboard, 3=Quick Controls
        self.is_pinned = False
        self.last_ac_status = None
        self.has_active_media = False

        # Services
        self.audio = AudioController()
        self.display = DisplayController()
        self.clipboard_svc = ClipboardService()
        self.ai = LocalAIService(endpoint=db.get_setting("ollama_url", "http://localhost:11434"))
        self.ai_worker = None

        # Setup Window Properties
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

        # Build UI
        self.setup_ui()
        self.apply_centering(self.COLLAPSED_W, self.COLLAPSED_H)

        # Service Connections
        self.clipboard_svc.item_added.connect(self.on_clipboard_item_added)
        self.audio.volume_changed.connect(self.on_system_volume_changed)
        self.display.brightness_changed.connect(self.on_system_brightness_changed)
        self.ai.status_changed.connect(self.on_ai_status_changed)

        # Media Worker Thread
        self.media_worker = MediaInfoWorker()
        self.media_worker.media_updated.connect(self.on_media_info_updated)

        # Global Hotkey
        self.hotkey_svc = HotkeyService(db.get_setting("hotkey", "ctrl+space"))
        self.hotkey_svc.hotkey_triggered.connect(self.on_hotkey_triggered)

        # Timers
        self.collapse_timer = QTimer(self)
        self.collapse_timer.setSingleShot(True)
        self.collapse_timer.timeout.connect(self.collapse_to_idle)

        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self.update_system_stats)
        self.tick_timer.start(1000)

        # Waveform animation timer (Real-time 30 FPS audio sync)
        self.wave_timer = QTimer(self)
        self.wave_timer.timeout.connect(self.animate_waveform)
        self.wave_timer.start(35)

        self.media_poll_timer = QTimer(self)
        self.media_poll_timer.timeout.connect(self.poll_media_session)
        self.media_poll_timer.start(2500)

        self.ai_check_timer = QTimer(self)
        self.ai_check_timer.timeout.connect(self.check_ai_status)
        self.ai_check_timer.start(5000)

        # Initial data sync
        self.update_system_stats(initial=True)
        self.poll_media_session()
        self.check_ai_status()

    # --- Geometry Property for Continuous Centering Animation ---
    def get_notch_size(self):
        return self._current_size

    def _cache_screen_geometry(self):
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.geometry()
            self._screen_x = geo.x()
            self._screen_w = geo.width()
            self._screen_y = geo.y()
        else:
            self._screen_x = 0
            self._screen_w = 1920
            self._screen_y = 0

    def apply_centering(self, w, h):
        """Calculates exact dead-center coordinates on primary display and locks window size."""
        if not hasattr(self, "_screen_w"):
            self._cache_screen_geometry()
        x = self._screen_x + (self._screen_w - w) // 2
        y = self._screen_y
        self.setGeometry(x, y, w, h)

    def set_notch_size(self, size):
        self._current_size = size
        w = size.width()
        total_delta = float(self.EXPANDED_W - self.COLLAPSED_W)
        if total_delta > 0:
            progress = max(0.0, min(1.0, (w - self.COLLAPSED_W) / total_delta))
            # Smoothly interpolate radius matching window width progress
            self._current_radius = self.COLLAPSED_RADIUS + progress * (self.EXPANDED_RADIUS - self.COLLAPSED_RADIUS)

            # Crisp direct state swap without blurry raster graphics effects
            if self.current_state == self.STATE_EXPANDED:
                if progress > 0.35 and not self.expanded_view.isVisible():
                    self.collapsed_view.hide()
                    self.expanded_view.show()
                elif progress <= 0.35 and not self.collapsed_view.isVisible():
                    self.expanded_view.hide()
                    self.collapsed_view.show()
            else:
                if progress < 0.65 and not self.collapsed_view.isVisible():
                    self.expanded_view.hide()
                    self.collapsed_view.show()
                elif progress >= 0.65 and not self.expanded_view.isVisible():
                    self.collapsed_view.hide()
                    self.expanded_view.show()

        self.apply_centering(size.width(), size.height())

    notch_size = pyqtProperty(QSize, get_notch_size, set_notch_size)

    def setup_ui(self):
        # 1. Collapsed View
        self.setup_collapsed_view()
        self.collapsed_view.setParent(self)
        self.collapsed_view.setFixedSize(self.COLLAPSED_W, self.COLLAPSED_H)

        # 2. Expanded View
        self.setup_expanded_view()
        self.expanded_view.setParent(self)
        self.expanded_view.setFixedSize(self.EXPANDED_W, self.EXPANDED_H)

        # Initial positioning & visibility (Native direct rendering, zero blur)
        self.collapsed_view.show()
        self.expanded_view.hide()
        self.collapsed_view.move(0, 0)
        self.expanded_view.move((self.COLLAPSED_W - self.EXPANDED_W) // 2, 0)

    def resizeEvent(self, event):
        w = self.width()
        if hasattr(self, "collapsed_view"):
            self.collapsed_view.move((w - self.COLLAPSED_W) // 2, 0)
        if hasattr(self, "expanded_view"):
            self.expanded_view.move((w - self.EXPANDED_W) // 2, 0)
        super().resizeEvent(event)

    # ==========================================
    # 1. COLLAPSED VIEW (Apple Pill with Vector Graphics)
    # ==========================================
    def setup_collapsed_view(self):
        self.collapsed_view = QWidget()
        layout = QHBoxLayout(self.collapsed_view)
        layout.setContentsMargins(6, 0, 6, 0)
        layout.setSpacing(0)

        # Left Container: Vector Battery Capsule (fixed 90px to guarantee symmetry)
        left_container = QWidget()
        left_container.setFixedWidth(90)
        left_layout = QHBoxLayout(left_container)
        left_layout.setContentsMargins(2, 0, 0, 0)
        left_layout.setSpacing(0)
        self.c_battery_widget = AppleBatteryWidget()
        left_layout.addWidget(self.c_battery_widget)
        left_layout.addStretch()
        layout.addWidget(left_container)

        layout.addStretch()

        # Center: Animated Living Apple Face Companion (Dead Center of the Island)
        self.c_face_widget = AppleFaceCompanionWidget(size=26)
        layout.addWidget(self.c_face_widget)

        layout.addStretch()

        # Right Container: Animated 10-bar Dual-burst Sound Wave + Vector Clock (fixed 90px)
        right_container = QWidget()
        right_container.setFixedWidth(90)
        right_layout = QHBoxLayout(right_container)
        right_layout.setContentsMargins(0, 0, 2, 0)
        right_layout.setSpacing(6)
        right_layout.addStretch()
        self.c_wave_widget = AppleWaveformWidget()
        right_layout.addWidget(self.c_wave_widget)
        self.c_clock_widget = AppleClockWidget()
        right_layout.addWidget(self.c_clock_widget)
        layout.addWidget(right_container)

    # ==========================================
    # 2. EXPANDED VIEW (Sleek Apple Dynamic Island)
    # ==========================================
    def setup_expanded_view(self):
        self.expanded_view = QWidget()
        exp_layout = QVBoxLayout(self.expanded_view)
        exp_layout.setContentsMargins(10, 4, 10, 6)
        exp_layout.setSpacing(4)

        # Top Mini Toolbar: Apple-style mode chips & controls
        top_bar = QHBoxLayout()
        top_bar.setSpacing(5)

        self.mode_chips = []
        chips_meta = [("music", "Music", 72, 0), ("ai", "AI", 50, 1), ("clips", "Clips", 64, 2), ("controls", "Controls", 82, 3)]
        for icon_type, label, width_px, idx in chips_meta:
            btn = AppleChipButton(icon_type, label)
            btn.setFixedWidth(width_px)
            btn.clicked.connect(lambda checked, i=idx: self.switch_island_mode(i))
            top_bar.addWidget(btn)
            self.mode_chips.append(btn)

        top_bar.addStretch()

        # Living Face Companion in Expanded View
        self.exp_face_widget = AppleFaceCompanionWidget(size=24)
        top_bar.addWidget(self.exp_face_widget)

        top_bar.addStretch()

        # Vector mini battery for expanded view
        self.exp_battery_widget = AppleBatteryWidget()
        top_bar.addWidget(self.exp_battery_widget)

        # Vector Apple Pin Button
        self.pin_btn = ApplePinButton()
        self.pin_btn.clicked.connect(self.toggle_pin)
        top_bar.addWidget(self.pin_btn)

        # Vector Apple Collapse Button
        collapse_btn = AppleIconButton("collapse", size=18, bg_color=QColor(24, 24, 27), fg_color=QColor(161, 161, 170))
        collapse_btn.clicked.connect(self.collapse_to_idle)
        top_bar.addWidget(collapse_btn)

        exp_layout.addLayout(top_bar)

        # Stacked Island Content Area
        self.island_stack = QStackedWidget()
        self.island_stack.setFixedHeight(50)
        exp_layout.addWidget(self.island_stack)

        self.setup_music_island()
        self.setup_ai_island()
        self.setup_clipboard_island()
        self.setup_controls_island()

        self.switch_island_mode(0)

    def switch_island_mode(self, mode_idx):
        self.active_island_mode = mode_idx
        self.island_stack.setCurrentIndex(mode_idx)
        for idx, chip in enumerate(self.mode_chips):
            chip.set_active(idx == mode_idx)
        if mode_idx == 1:
            QTimer.singleShot(50, self.ai_island_input.setFocus)
        elif mode_idx == 3:
            vol = self.audio.get_volume()
            if not self.c_vol_slider.isSliderDown():
                self.c_vol_slider.blockSignals(True)
                self.c_vol_slider.setValue(vol)
                self.c_vol_slider.blockSignals(False)
            self.c_vol_label.setText(f"{vol}%")
            self.m_vol_hud.set_volume(vol)

            b_val = self.display.get_brightness()
            if b_val is not None:
                if not self.c_bright_slider.isSliderDown():
                    self.c_bright_slider.blockSignals(True)
                    self.c_bright_slider.setValue(b_val)
                    self.c_bright_slider.blockSignals(False)
                self.c_bright_label.setText(f"{b_val}%")

    # ==========================================
    # ISLAND MODE 0: APPLE MUSIC DYNAMIC ISLAND
    # ==========================================
    def setup_music_island(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(10)

        # Left: High-def Apple Music Album Artwork Card
        self.m_album_art = AppleAlbumArtWidget()
        layout.addWidget(self.m_album_art)

        # Center: Track & Artist with Segoe UI Variable typography
        info = QVBoxLayout()
        info.setSpacing(1)
        self.m_title = AppleVectorLabel("No active media session", font_size=13, font_weight=QFont.Weight.Bold, color=QColor(255, 255, 255))
        self.m_artist = AppleVectorLabel("Start playback on Spotify, YouTube, or Browser", font_size=11, font_weight=QFont.Weight.DemiBold, color=QColor(228, 228, 231))
        info.addWidget(self.m_title)
        info.addWidget(self.m_artist)

        # Vector Mini Volume Indicator HUD & Live Synced Waveform
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)
        self.m_vol_hud = AppleVolumeHUD()
        self.m_vol_hud.set_volume(self.audio.get_volume())
        bottom_row.addWidget(self.m_vol_hud)

        self.m_wave_widget = AppleWaveformWidget()
        bottom_row.addWidget(self.m_wave_widget)
        bottom_row.addStretch()
        info.addLayout(bottom_row)
        layout.addLayout(info, stretch=1)

        # Right: High-def Vector Playback Controls
        controls = QHBoxLayout()
        controls.setSpacing(5)

        prev_btn = AppleIconButton("prev", size=28, bg_color=QColor(39, 39, 42), fg_color=QColor(228, 228, 231))
        prev_btn.clicked.connect(self.audio.prev_track)
        controls.addWidget(prev_btn)

        self.play_btn = AppleIconButton("play", size=32, bg_color=QColor(255, 255, 255), fg_color=QColor(0, 0, 0))
        self.play_btn.clicked.connect(self.on_play_pause_clicked)
        controls.addWidget(self.play_btn)

        next_btn = AppleIconButton("next", size=28, bg_color=QColor(39, 39, 42), fg_color=QColor(228, 228, 231))
        next_btn.clicked.connect(self.audio.next_track)
        controls.addWidget(next_btn)

        layout.addLayout(controls)
        self.island_stack.addWidget(page)

    def on_play_pause_clicked(self):
        self.audio.play_pause()
        new_icon = "pause" if self.play_btn.icon_type == "play" else "play"
        self.play_btn.set_icon_type(new_icon)
        QTimer.singleShot(250, self.poll_media_session)

    # ==========================================
    # ISLAND MODE 1: APPLE INTELLIGENCE (LOCAL AI)
    # ==========================================
    def setup_ai_island(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 0, 2, 2)
        layout.setSpacing(4)

        # Input Row
        input_row = QHBoxLayout()
        input_row.setSpacing(6)

        ai_glyph = AppleSparkleWidget(size=18)
        input_row.addWidget(ai_glyph)

        self.ai_island_input = QLineEdit()
        self.ai_island_input.setPlaceholderText("Ask local AI... (Press Enter)")
        self.ai_island_input.setFixedHeight(26)
        self.ai_island_input.setStyleSheet("""
            QLineEdit {
                background: #18181B; color: #FFFFFF; font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
                border: 1px solid #3F3F46; border-radius: 13px; padding: 0 10px; font-size: 11px; font-weight: 500;
            }
            QLineEdit:focus { border: 1px solid #818CF8; }
        """)
        self.ai_island_input.returnPressed.connect(self.send_ai_prompt)
        input_row.addWidget(self.ai_island_input, stretch=1)

        self.ai_send_btn = AppleIconButton("send", size=26, bg_color=QColor(99, 102, 241), fg_color=QColor(255, 255, 255))
        self.ai_send_btn.clicked.connect(self.send_ai_prompt)
        input_row.addWidget(self.ai_send_btn)

        layout.addLayout(input_row)

        # AI Response Preview / Streaming Ticker
        resp_row = QHBoxLayout()
        resp_row.setSpacing(6)

        self.ai_response_label = QLabel("Apple Intelligence ready • Powered by Ollama")
        self.ai_response_label.setStyleSheet("color: #E4E4E7; font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 11px; font-weight: 600;")
        resp_row.addWidget(self.ai_response_label, stretch=1)

        copy_ai_btn = QPushButton("Copy")
        copy_ai_btn.setFixedSize(44, 20)
        copy_ai_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        copy_ai_btn.setStyleSheet("""
            QPushButton {
                background: #27272A; color: #E4E4E7; border: 1px solid #3F3F46;
                border-radius: 4px; font-size: 10px; font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; font-weight: 600;
            }
            QPushButton:hover { background: #3F3F46; color: #FFFFFF; }
        """)
        copy_ai_btn.clicked.connect(self.copy_current_ai_response)
        resp_row.addWidget(copy_ai_btn)

        layout.addLayout(resp_row)
        self.island_stack.addWidget(page)

    def send_ai_prompt(self):
        prompt = self.ai_island_input.text().strip()
        if not prompt:
            return

        self.ai_island_input.clear()
        self.ai_response_label.setText("Thinking...")
        self.ai_response_label.setStyleSheet("color: #818CF8; font-size: 11px; font-weight: 600;")

        if not self.ai.is_connected:
            self.ai_response_label.setText("Local AI Offline • Run 'ollama serve'")
            self.ai_response_label.setStyleSheet("color: #EF4444; font-size: 11px; font-weight: 600;")
            return

        model = self.ai.current_model or "llama3"
        self.current_ai_text = ""

        self.ai_worker = AIStreamWorker(self.ai.endpoint, model, prompt)
        self.ai_worker.chunk_received.connect(self.on_ai_chunk)
        self.ai_worker.generation_finished.connect(self.on_ai_finished)
        self.ai_worker.generation_error.connect(self.on_ai_error)
        self.ai_worker.start()

    def on_ai_chunk(self, chunk):
        self.current_ai_text += chunk
        clean_preview = self.current_ai_text.replace("\n", " ").strip()
        if len(clean_preview) > 58:
            clean_preview = "..." + clean_preview[-55:]
        self.ai_response_label.setText(clean_preview)
        self.ai_response_label.setStyleSheet("color: #F4F4F5; font-size: 11px; font-weight: 600;")

    def on_ai_finished(self, full_text):
        self.current_ai_text = full_text
        clean_preview = full_text.replace("\n", " ").strip()
        if len(clean_preview) > 60:
            clean_preview = clean_preview[:57] + "..."
        self.ai_response_label.setText(f"AI: {clean_preview}")
        self.ai_response_label.setStyleSheet("color: #34D399; font-size: 11px; font-weight: 600;")
        db.add_chat_message("ai", full_text)

    def on_ai_error(self, err):
        self.ai_response_label.setText(f"Error: {err[:50]}")
        self.ai_response_label.setStyleSheet("color: #EF4444; font-size: 11px; font-weight: 600;")

    def copy_current_ai_response(self):
        if hasattr(self, "current_ai_text") and self.current_ai_text:
            self.clipboard_svc.copy_text(self.current_ai_text)
            self.ai_response_label.setText("✓ Copied AI response to clipboard!")

    # ==========================================
    # ISLAND MODE 2: CLIPBOARD ISLAND
    # ==========================================
    def setup_clipboard_island(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(8)

        self.clip_type_badge = AppleVectorIconWidget("doc", size=18, color=QColor(161, 161, 170))
        layout.addWidget(self.clip_type_badge)

        # Snippet Info
        clip_info = QVBoxLayout()
        clip_info.setSpacing(2)
        self.clip_snippet_lbl = QLabel("No clipboard history yet (Ctrl+C to copy)")
        self.clip_snippet_lbl.setStyleSheet("color: #FFFFFF; font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; font-weight: 700; font-size: 12px;")
        self.clip_meta_lbl = QLabel("Press Ctrl+C to capture text, URLs, or code")
        self.clip_meta_lbl.setStyleSheet("color: #E4E4E7; font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-weight: 600; font-size: 10.5px;")
        clip_info.addWidget(self.clip_snippet_lbl)
        clip_info.addWidget(self.clip_meta_lbl)
        layout.addLayout(clip_info, stretch=1)

        # Quick Actions
        actions = QHBoxLayout()
        actions.setSpacing(5)

        self.copy_again_btn = QPushButton("Copy")
        self.copy_again_btn.setFixedHeight(23)
        self.copy_again_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.copy_again_btn.setStyleSheet("""
            QPushButton { background: #6366F1; color: #FFF; border: none; border-radius: 11px; font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; font-size: 10.5px; font-weight: 700; padding: 0 10px; }
            QPushButton:hover { background: #4F46E5; }
        """)
        self.copy_again_btn.clicked.connect(self.copy_latest_clip)
        actions.addWidget(self.copy_again_btn)

        summarize_btn = QPushButton("Summarize")
        summarize_btn.setFixedHeight(23)
        summarize_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        summarize_btn.setStyleSheet("""
            QPushButton { background: #27272A; color: #E0E7FF; border: 1px solid #3F3F46; border-radius: 11px; font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; font-size: 10.5px; font-weight: 700; padding: 0 10px; }
            QPushButton:hover { background: #3F3F46; color: #FFF; }
        """)
        summarize_btn.clicked.connect(self.summarize_latest_clip)
        actions.addWidget(summarize_btn)

        layout.addLayout(actions)
        self.island_stack.addWidget(page)
        self.update_clipboard_island_view()

    def update_clipboard_island_view(self):
        items = db.get_clipboard_items(limit=1)
        if items:
            it = items[0]
            preview = it["content"].replace("\n", " ").strip()
            if len(preview) > 42:
                preview = preview[:39] + "..."
            self.clip_snippet_lbl.setText(preview)
            time_ago = ClipboardService.format_time_ago(it["created_at"])
            self.clip_meta_lbl.setText(f"{it['content_type'].upper()} • {time_ago}")
        else:
            self.clip_snippet_lbl.setText("No clipboard history yet")
            self.clip_meta_lbl.setText("Copy text with Ctrl+C to capture")

    def on_clipboard_item_added(self, item):
        self.update_clipboard_island_view()

    def copy_latest_clip(self):
        items = db.get_clipboard_items(limit=1)
        if items:
            self.clipboard_svc.copy_text(items[0]["content"])
            self.copy_again_btn.setText("Copied!")
            QTimer.singleShot(1000, lambda: self.copy_again_btn.setText("Copy"))

    def summarize_latest_clip(self):
        items = db.get_clipboard_items(limit=1)
        if items:
            self.switch_island_mode(1)
            self.ai_island_input.setText(f"Summarize concisely:\n\"{items[0]['content']}\"")
            self.send_ai_prompt()

    # ==========================================
    # ISLAND MODE 3: QUICK CONTROLS HUD
    # ==========================================
    def setup_controls_island(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(12)

        # Volume Slider with Tabular Percentage
        vol_box = QHBoxLayout()
        vol_box.setSpacing(6)
        vol_icon = AppleVectorIconWidget("speaker", size=16, color=QColor(255, 255, 255))
        vol_box.addWidget(vol_icon)

        self.c_vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.c_vol_slider.setRange(0, 100)
        self.c_vol_slider.setValue(self.audio.get_volume())
        self.c_vol_slider.setStyleSheet(self.get_apple_slider_style("#FFFFFF"))
        self.c_vol_slider.valueChanged.connect(self.on_volume_changed)
        vol_box.addWidget(self.c_vol_slider)

        self.c_vol_label = AppleVectorLabel(f"{self.audio.get_volume()}%", font_size=11, font_weight=QFont.Weight.Bold, color=QColor(255, 255, 255))
        self.c_vol_label.setFixedWidth(38)
        vol_box.addWidget(self.c_vol_label)
        layout.addLayout(vol_box, stretch=1)

        # Brightness Slider with Tabular Percentage
        bright_box = QHBoxLayout()
        bright_box.setSpacing(6)
        bright_icon = AppleVectorIconWidget("sun", size=16, color=QColor(251, 191, 36))
        bright_box.addWidget(bright_icon)

        self.c_bright_slider = QSlider(Qt.Orientation.Horizontal)
        self.c_bright_slider.setRange(0, 100)
        b_val = self.display.get_brightness()
        self.c_bright_slider.setValue(b_val if b_val is not None else 80)
        self.c_bright_slider.setStyleSheet(self.get_apple_slider_style("#FBBF24"))
        self.c_bright_slider.valueChanged.connect(self.on_brightness_changed)
        bright_box.addWidget(self.c_bright_slider)

        self.c_bright_label = AppleVectorLabel(f"{b_val if b_val is not None else 80}%", font_size=11, font_weight=QFont.Weight.Bold, color=QColor(255, 255, 255))
        self.c_bright_label.setFixedWidth(38)
        bright_box.addWidget(self.c_bright_label)
        layout.addLayout(bright_box, stretch=1)

        self.island_stack.addWidget(page)

    def get_apple_slider_style(self, handle_color):
        return f"""
            QSlider::groove:horizontal {{ height: 5px; background: #27272A; border-radius: 2px; }}
            QSlider::sub-page:horizontal {{ background: {handle_color}; border-radius: 2px; }}
            QSlider::handle:horizontal {{ background: #FFFFFF; width: 11px; height: 11px; margin-top: -3px; margin-bottom: -3px; border-radius: 5px; }}
        """

    def on_volume_changed(self, val):
        self.c_vol_label.setText(f"{val}%")
        self.m_vol_hud.set_volume(val)
        self.audio.set_volume(val)

    def on_brightness_changed(self, val):
        self.c_bright_label.setText(f"{val}%")
        self.display.set_brightness_async(val)

    def on_system_volume_changed(self, vol, is_muted):
        if not self.c_vol_slider.isSliderDown():
            self.c_vol_slider.blockSignals(True)
            self.c_vol_slider.setValue(vol)
            self.c_vol_slider.blockSignals(False)
        self.c_vol_label.setText(f"{vol}%")
        self.m_vol_hud.set_volume(vol)

    def on_system_brightness_changed(self, val):
        if not self.c_bright_slider.isSliderDown():
            self.c_bright_slider.blockSignals(True)
            self.c_bright_slider.setValue(val)
            self.c_bright_slider.blockSignals(False)
        self.c_bright_label.setText(f"{val}%")

    # ==========================================
    # DATA & MEDIA UPDATES
    # ==========================================
    def poll_media_session(self):
        if not self.media_worker.isRunning():
            self.media_worker.start()

    def on_media_info_updated(self, title, artist, has_session, status="None", art_path=""):
        self.has_active_media = has_session
        self.media_status = status  # 'Playing', 'Paused', 'Stopped', 'None'

        if has_session:
            self.m_title.setText(title[:32])
            self.m_artist.setText(artist[:36])
            if status == "Playing":
                self.play_btn.set_icon_type("pause")
            else:
                self.play_btn.set_icon_type("play")

            # Sync live album art photo from playing song
            if art_path and os.path.exists(art_path):
                self.m_album_art.set_album_art(art_path)
            else:
                self.m_album_art.set_album_art(None)
        else:
            self.m_title.setText("No active media session")
            self.m_artist.setText("Start playback on Spotify, YouTube, or Browser")
            self.play_btn.set_icon_type("play")
            self.m_album_art.set_album_art(None)

    def animate_waveform(self):
        # Real-time WASAPI audio peak synchronization
        peak_val = self.audio.get_peak_value()
        is_playing = (getattr(self, "media_status", "None") == "Playing") or (peak_val > 0.015)
        self.c_wave_widget.update_audio_sync(peak_val, is_playing)
        if hasattr(self, "m_wave_widget"):
            self.m_wave_widget.update_audio_sync(peak_val, is_playing)
        if is_playing and self.play_btn.icon_type != "pause":
            self.play_btn.set_icon_type("pause")
        elif not is_playing and self.play_btn.icon_type != "play":
            self.play_btn.set_icon_type("play")

        # Update animated Face Companion groove and cursor tracking
        cursor_pos = QCursor.pos()
        geom = self.geometry()
        cx = geom.center().x()
        cy = geom.center().y()
        dx = cursor_pos.x() - cx
        dy = cursor_pos.y() - cy

        if hasattr(self, "c_face_widget"):
            self.c_face_widget.trigger_groove(peak_val if is_playing else 0.0)
            self.c_face_widget.track_cursor(dx, dy)
        if hasattr(self, "exp_face_widget"):
            self.exp_face_widget.trigger_groove(peak_val if is_playing else 0.0)
            self.exp_face_widget.track_cursor(dx, dy)

        # Refresh animated border lights (converging from left & right to mid)
        self.update()

    def check_ai_status(self):
        threading_check = threading.Thread(target=self.ai.check_connection, daemon=True)
        threading_check.start()

    def on_ai_status_changed(self, status, msg, models):
        # Local AI status handled cleanly
        pass

    def update_system_stats(self, initial=False):
        now = QTime.currentTime().toString("hh:mm")
        self.c_clock_widget.set_time(now)

        is_plugged, pct = SystemPower.get_status()
        self.c_battery_widget.set_status(is_plugged, pct)
        self.exp_battery_widget.set_status(is_plugged, pct)

        if self.active_island_mode == 3 and not self.c_vol_slider.isSliderDown():
            vol = self.audio.get_volume()
            if self.c_vol_slider.value() != vol:
                self.c_vol_slider.blockSignals(True)
                self.c_vol_slider.setValue(vol)
                self.c_vol_slider.blockSignals(False)
                self.c_vol_label.setText(f"{vol}%")
                self.m_vol_hud.set_volume(vol)

    # ==========================================
    # ANIMATIONS & STATE TRANSITIONS (Symmetric Centered Spring)
    # ==========================================
    def transition_to(self, target_w, target_h, target_radius, state, view_mode):
        if self.current_state == state and self.width() == target_w:
            return

        self.current_state = state
        self._target_radius = target_radius

        # Stop running animation to avoid stutter or fighting
        if hasattr(self, "anim") and self.anim.state() == QPropertyAnimation.State.Running:
            self.anim.stop()

        # Single view active at start of transition
        if state == self.STATE_EXPANDED:
            self.collapsed_view.show()
            self.expanded_view.hide()
        else:
            self.expanded_view.show()
            self.collapsed_view.hide()

        # Temporarily pause waveform polling during transition to dedicate 100% frame-rate to animation
        if hasattr(self, "wave_timer") and self.wave_timer.isActive():
            self.wave_timer.stop()

        # Smooth Apple spring dynamics (180ms expand, 150ms collapse)
        duration = 180 if state == self.STATE_EXPANDED else 150
        easing = QEasingCurve.Type.OutCubic

        self.anim = QPropertyAnimation(self, b"notch_size")
        self.anim.setDuration(duration)
        self.anim.setStartValue(QSize(self.width(), self.height()))
        self.anim.setEndValue(QSize(target_w, target_h))
        self.anim.setEasingCurve(easing)

        def on_anim_finished():
            if hasattr(self, "wave_timer") and not self.wave_timer.isActive():
                self.wave_timer.start(35)
            if self.current_state == self.STATE_COLLAPSED:
                self.expanded_view.hide()
                self.collapsed_view.show()
            else:
                self.collapsed_view.hide()
                self.expanded_view.show()

        self.anim.finished.connect(on_anim_finished)
        self.anim.start()

    def expand_to_notch(self):
        if self.collapse_timer.isActive():
            self.collapse_timer.stop()
        if self.active_island_mode == 3:
            vol = self.audio.get_volume()
            if not self.c_vol_slider.isSliderDown():
                self.c_vol_slider.blockSignals(True)
                self.c_vol_slider.setValue(vol)
                self.c_vol_slider.blockSignals(False)
            self.c_vol_label.setText(f"{vol}%")
            self.m_vol_hud.set_volume(vol)

            b_val = self.display.get_brightness()
            if b_val is not None:
                if not self.c_bright_slider.isSliderDown():
                    self.c_bright_slider.blockSignals(True)
                    self.c_bright_slider.setValue(b_val)
                    self.c_bright_slider.blockSignals(False)
                self.c_bright_label.setText(f"{b_val}%")
        self.transition_to(
            self.EXPANDED_W, self.EXPANDED_H, self.EXPANDED_RADIUS,
            self.STATE_EXPANDED, 1
        )

    def collapse_to_idle(self):
        if self.is_pinned:
            return
        self.transition_to(
            self.COLLAPSED_W, self.COLLAPSED_H, self.COLLAPSED_RADIUS,
            self.STATE_COLLAPSED, 0
        )

    def toggle_pin(self):
        self.is_pinned = not self.is_pinned
        self.pin_btn.set_pinned(self.is_pinned)

    def on_hotkey_triggered(self):
        if self.current_state == self.STATE_COLLAPSED:
            self.expand_to_notch()
            self.switch_island_mode(1)
            self.activateWindow()
            self.raise_()
            self.ai_island_input.setFocus()
        else:
            self.collapse_to_idle()

    # --- Mouse Events ---
    def enterEvent(self, event):
        if self.collapse_timer.isActive():
            self.collapse_timer.stop()
        if hasattr(self, "c_face_widget"):
            self.c_face_widget.trigger_hover()
        if hasattr(self, "exp_face_widget"):
            self.exp_face_widget.trigger_hover()
        if self.current_state != self.STATE_EXPANDED:
            self.expand_to_notch()
        super().enterEvent(event)

    def leaveEvent(self, event):
        # Only collapse if the cursor has ACTUALLY left the window boundary
        cursor_pos = self.mapFromGlobal(QCursor.pos())
        if self.rect().contains(cursor_pos):
            super().leaveEvent(event)
            return

        # Do not collapse while user is typing in the AI prompt or searching clips
        if hasattr(self, "ai_island_input") and self.ai_island_input.hasFocus():
            super().leaveEvent(event)
            return
        if hasattr(self, "clip_search") and self.clip_search.hasFocus():
            super().leaveEvent(event)
            return

        if not self.is_pinned and self.current_state == self.STATE_EXPANDED:
            # Snappy 180ms buffer: quick response without accidental jitter
            self.collapse_timer.start(180)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self.current_state == self.STATE_COLLAPSED:
                self.expand_to_notch()
        super().mousePressEvent(event)

    def get_border_light_gradient(self, w):
        """Builds dynamic converging bottom border light gradient flowing from left->mid and right->mid in pure white."""
        # Time-based continuous fluid phase (0.0 to 1.0 cycle every 1.8s)
        phase = (time.time() * 0.55) % 1.0

        # Left beam head moves from 0.0 -> 0.5 (left to mid)
        # Right beam head moves from 1.0 -> 0.5 (right to mid)
        p1 = phase * 0.5
        p2 = 1.0 - p1
        spread = 0.11

        # Smooth envelope so beams emerge and converge seamlessly without popping
        if phase < 0.15:
            env = phase / 0.15
        elif phase > 0.85:
            env = (1.0 - phase) / 0.15
        else:
            env = 1.0

        # Pure white only
        base_col = QColor(255, 255, 255, 20)
        mid_col = QColor(255, 255, 255, int(20 + env * 120))
        peak_col = QColor(255, 255, 255, int(35 + env * 220))

        stops = [
            (0.0, base_col),
            (max(0.0, p1 - spread), base_col),
            (max(0.0, p1 - spread * 0.45), mid_col),
            (p1, peak_col),
            (min(1.0, p1 + spread * 0.45), mid_col),
            (min(1.0, p1 + spread), base_col),
            (max(0.0, p2 - spread), base_col),
            (max(0.0, p2 - spread * 0.45), mid_col),
            (p2, peak_col),
            (min(1.0, p2 + spread * 0.45), mid_col),
            (min(1.0, p2 + spread), base_col),
            (1.0, base_col)
        ]
        stops.sort(key=lambda s: s[0])

        grad = QLinearGradient(0, 0, w, 0)
        last = -1.0
        for pos, col in stops:
            if pos > last + 0.001 and pos <= 1.0:
                grad.setColorAt(pos, col)
                last = pos
        return grad

    # --- Apple Pure Black Paint Event with Bottom-Only Pure White Converging Border Lights ---
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        radius = float(self._current_radius)
        rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)

        # 1. Main True Black body + subtle dark glass bezel (perimeter)
        painter.setPen(QPen(QColor(255, 255, 255, 18), 1.0))
        painter.setBrush(QBrush(QColor(0, 0, 0, 255)))
        painter.drawRoundedRect(rect, radius, radius)

        # 2. Dynamic pure white border light gradient (converging left->mid & right->mid)
        grad = self.get_border_light_gradient(w)

        # 3. Bottom contour path ("only at down only")
        rect_bl = QRectF(0.5, h - 2 * radius + 0.5, 2 * radius - 1.0, 2 * radius - 1.0)
        rect_br = QRectF(w - 2 * radius + 0.5, h - 2 * radius + 0.5, 2 * radius - 1.0, 2 * radius - 1.0)

        path = QPainterPath()
        path.arcMoveTo(rect_bl, 205)
        path.arcTo(rect_bl, 205, 65)
        path.lineTo(w - radius, h - 0.5)
        path.arcTo(rect_br, 270, 65)

        # 4. Ethereal outer glow & sharp white inner stroke strictly along bottom
        glow_width = 2.2 if self.current_state == self.STATE_EXPANDED else 2.0
        painter.strokePath(path, QPen(grad, glow_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))

        core_width = 1.2 if self.current_state == self.STATE_EXPANDED else 1.1
        painter.strokePath(path, QPen(grad, core_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))


class WindowsNotchAIApp:
    def __init__(self):
        # PassThrough scale factor rounding policy prevents fractional scaling blur on 125%/150% screens
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        self.app = QApplication(sys.argv)
        self.app.setQuitOnLastWindowClosed(False)

        icon_path = os.path.join(os.path.dirname(__file__), "app_icon.ico")
        self.app_icon = QIcon(icon_path) if os.path.exists(icon_path) else QIcon()
        self.app.setWindowIcon(self.app_icon)

        self.notch = AppleDynamicNotch()
        self.notch.show()

        self.setup_tray()

    def setup_tray(self):
        self.tray = QSystemTrayIcon(self.app_icon, self.app)
        self.tray.setToolTip("Apple Dynamic Notch for Windows")

        menu = QMenu()

        open_action = QAction("Open Notch", self.app)
        open_action.triggered.connect(self.notch.expand_to_notch)
        menu.addAction(open_action)

        ai_action = QAction("AI Mode", self.app)
        ai_action.triggered.connect(lambda: (self.notch.expand_to_notch(), self.notch.switch_island_mode(1)))
        menu.addAction(ai_action)

        music_action = QAction("Music Mode", self.app)
        music_action.triggered.connect(lambda: (self.notch.expand_to_notch(), self.notch.switch_island_mode(0)))
        menu.addAction(music_action)

        clip_action = QAction("Clipboard", self.app)
        clip_action.triggered.connect(lambda: (self.notch.expand_to_notch(), self.notch.switch_island_mode(2)))
        menu.addAction(clip_action)

        menu.addSeparator()

        quit_action = QAction("Quit Notch", self.app)
        quit_action.triggered.connect(self.quit_app)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.on_tray_activated)
        self.tray.show()

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.notch.current_state == self.notch.STATE_COLLAPSED:
                self.notch.expand_to_notch()
            else:
                self.notch.collapse_to_idle()

    def quit_app(self):
        self.notch.hotkey_svc.cleanup()
        if hasattr(self.notch, "audio") and hasattr(self.notch.audio, "cleanup"):
            self.notch.audio.cleanup()
        if hasattr(self.notch, "display") and hasattr(self.notch.display, "cleanup"):
            self.notch.display.cleanup()
        self.tray.hide()
        self.app.quit()

    def run(self):
        return self.app.exec()


if __name__ == "__main__":
    app_instance = WindowsNotchAIApp()
    sys.exit(app_instance.run())
