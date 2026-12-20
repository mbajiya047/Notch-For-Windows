import sys
import os
import math
import random
import ctypes
from ctypes import wintypes
import time
import winreg

# Per-monitor High DPI awareness
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

from PyQt6.QtCore import (
    Qt, QTimer, QPointF, QRect, QRectF, QPropertyAnimation, QEasingCurve,
    pyqtProperty, pyqtSignal, QTime, QSize
)
from PyQt6.QtGui import (
    QPainter, QColor, QBrush, QPen, QPainterPath, QFont, QFontMetricsF, QIcon,
    QLinearGradient, QRadialGradient, QTransform, QAction, QCursor, QPixmap, QRegion
)
from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton,
    QHBoxLayout, QVBoxLayout, QStackedWidget, QSystemTrayIcon,
    QMenu, QFrame, QLineEdit, QScrollArea
)

# Add current directory to path for clean modular imports
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.insert(0, current_dir)

# Import internal services
import database as db
from audio_service import AudioController, MediaInfoWorker
from display_service import DisplayController
from network_service import NetworkController
from clipboard_service import ClipboardService
from hotkey_service import HotkeyService
import startup_service as startup_service
from customizer_window import get_theme_qcolors, NotchCustomizerWindow
from drop_shelf_widget import AppleDropShelfWidget
from focus_timer_widget import AppleCollapsedTimerBadge, AppleTimerIslandWidget, FocusTimerController
from system_tools_service import (
    NetworkSpeedTracker,
    PrivacyMonitor,
    QuickToolsController,
    SingleInstanceBridge,
    SmoothScrollController,
    SystemPower,
    SystemTelemetryWorker,
    detect_display_frame_ms,
    disable_high_res_timer,
    enable_high_res_timer,
)
from updater_service import (
    APP_VERSION,
    UpdateCheckerWorker,
    UpdateDownloadWorker,
    launch_self_replace_and_restart,
)


# ==========================================
# VECTOR CUSTOM WIDGETS (Apple-Style Clean Drawing)
# ==========================================
class AppleBatteryWidget(QWidget):
    def __init__(self, show_bolt=True, parent=None):
        super().__init__(parent)
        self.show_bolt = show_bolt
        self.setFixedSize(68 if show_bolt else 60, 16)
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

        # 1. High-DPI Tabular Percentage Number (Crisp white when charging/normal, red/amber when low)
        if self.percent <= 15 and not self.is_plugged:
            num_col = QColor(248, 113, 113)  # Red
        elif self.percent <= 25 and not self.is_plugged:
            num_col = QColor(251, 191, 36)   # Amber
        else:
            num_col = QColor(255, 255, 255)  # Pure Crisp White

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
        bx = 34.0
        by = 3.0
        bw = 19.0
        bh = 10.0

        # Capsule border
        painter.setPen(QPen(QColor(255, 255, 255, 165), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(bx, by, bw, bh), 2.5, 2.5)

        # Terminal cap
        painter.fillRect(QRectF(bx + bw + 1.0, by + 3.0, 1.5, 4.0), QColor(255, 255, 255, 165))

        # Fill level (vivid bright neon emerald green)
        fill_w = max(0.0, (bw - 3.0) * (self.percent / 100.0))
        fill_color = QColor(74, 222, 128) if (self.is_plugged or self.percent > 20) else (
            QColor(248, 113, 113) if self.percent <= 15 else QColor(250, 204, 21)
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(fill_color))
        painter.drawRoundedRect(QRectF(bx + 1.5, by + 1.5, fill_w, bh - 3.0), 1.5, 1.5)

        # 3. Vibrant Emerald Lightning Bolt icon when plugged in
        if self.show_bolt and self.is_plugged:
            lx = bx + bw + 5.5
            ly = 8.0
            bolt = QPainterPath()
            bolt.moveTo(lx + 1.8, ly - 4.5)
            bolt.lineTo(lx - 1.5, ly + 0.4)
            bolt.lineTo(lx + 0.4, ly + 0.4)
            bolt.lineTo(lx - 1.2, ly + 4.5)
            bolt.lineTo(lx + 2.2, ly - 0.5)
            bolt.lineTo(lx + 0.3, ly - 0.5)
            bolt.closeSubpath()
            painter.setBrush(QBrush(QColor(74, 222, 128)))
            painter.drawPath(bolt)


class AppleFaceCompanionWidget(QWidget):
    """
    Apple Dynamic Island Living Face Companion (Advanced Expressive Vector Engine).
    Features:
    - Dynamic multi-shape mouths: warm smile, open :D laugh with tongue tint, curious 'o',
      playful smirk, and audio-synced singing/vibing grin
    - Expressive eyes with subtle live gaze catchlights, ^ ^ happy arcs, > < giggle eyes,
      natural blinks/double-blinks, and playful winks
    - Smooth head tilt physics & vertical breathing/bounce
    - Floating sparkle / music-note micro-accents and rosy cheek blush on poke
    """
    def __init__(self, size=28, show_ring=False, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._size = size
        self.show_ring = show_ring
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
        self.mouth_open = 0.0        # 0.0 closed smile -> 1.0 open :D laugh / sing
        self.target_mouth_open = 0.0
        self.mouth_mode = 'smile'    # 'smile', 'laugh', 'curious', 'smirk', 'sing', 'sleepy'
        self.tilt_deg = 0.0
        self.target_tilt_deg = 0.0
        self.bounce_y = 0.0
        self.target_bounce_y = 0.0
        self.blush_opacity = 0.0
        self.sparkle_opacity = 0.0
        self.music_note_opacity = 0.0
        self.is_happy = False
        self.is_giggle = False
        self.is_starry = False

        # System context mood flags
        self.low_battery = False
        self.is_charging = False
        self.privacy_watching = False
        self._last_cursor_dx = None
        self._last_cursor_dy = None

        # Activity State Machine
        self.current_activity = 'idle'
        self.activity_start_time = time.time()
        self.activity_duration = 0.0
        self.next_action_time = time.time() + 1.4
        self.last_user_activity = time.time()

        # Audio groove state
        self.is_grooving = False
        self.groove_phase = 0.0
        self.groove_intensity = 0.0

        # Display-matched frame loop when visible; paused when hidden
        self._last_tick_ts = time.perf_counter()
        self._cur_dt = 0.014
        self.anim_timer = QTimer(self)
        self.anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.anim_timer.timeout.connect(self._animation_tick)

    def showEvent(self, e):
        super().showEvent(e)
        if not self.anim_timer.isActive():
            self._last_tick_ts = time.perf_counter()
            self.anim_timer.start(detect_display_frame_ms(self))

    def hideEvent(self, e):
        if self.anim_timer.isActive():
            self.anim_timer.stop()
        super().hideEvent(e)

    def _animation_tick(self):
        now = time.time()
        perf_now = time.perf_counter()
        dt = max(0.002, min(0.05, perf_now - self._last_tick_ts))
        self._last_tick_ts = perf_now
        self._cur_dt = dt

        # 1. Idle gentle breathing & sleepy transition (after 180s idle OR low battery when unplugged)
        idle_time = now - self.last_user_activity
        if self.low_battery and not self.is_grooving and self.current_activity not in ('sleepy', 'happy', 'curious', 'wink_l', 'wink_r'):
            self._start_activity('sleepy', 10.0)
        elif idle_time > 180.0 and self.current_activity not in ('sleepy', 'groove'):
            self._start_activity('sleepy', 60.0)

        # 2. Activity state machine
        if self.current_activity == 'idle':
            self.target_bounce_y = math.sin(now * 1.5) * 0.34
            self.target_mouth_smile = 1.0 + math.sin(now * 1.0) * 0.10
            if now >= self.next_action_time:
                self._pick_next_activity()
        else:
            elapsed = now - self.activity_start_time
            if elapsed >= self.activity_duration and self.current_activity != 'groove':
                self._finish_activity()
            else:
                self._update_current_activity(elapsed)

        # 3. Frame-rate independent smooth exponential spring interpolation
        a_eye = 1.0 - math.exp(-dt * 7.5)
        a_smile = 1.0 - math.exp(-dt * 7.0)
        a_open = 1.0 - math.exp(-dt * 8.2)
        a_tilt = 1.0 - math.exp(-dt * 6.5)
        a_bounce = 1.0 - math.exp(-dt * 8.8)
        self.eye_offset_x += (self.target_offset_x - self.eye_offset_x) * a_eye
        self.eye_offset_y += (self.target_offset_y - self.eye_offset_y) * a_eye
        self.mouth_smile += (self.target_mouth_smile - self.mouth_smile) * a_smile
        self.mouth_open += (self.target_mouth_open - self.mouth_open) * a_open
        self.tilt_deg += (self.target_tilt_deg - self.tilt_deg) * a_tilt
        self.bounce_y += (self.target_bounce_y - self.bounce_y) * a_bounce

        # 4. Fade micro-accents
        if self.blush_opacity > 0.0:
            self.blush_opacity = max(0.0, self.blush_opacity - dt * 0.7)
        if self.sparkle_opacity > 0.0 and self.current_activity not in ('happy', 'groove'):
            self.sparkle_opacity = max(0.0, self.sparkle_opacity - dt * 1.1)
        if self.music_note_opacity > 0.0 and self.current_activity != 'groove':
            self.music_note_opacity = max(0.0, self.music_note_opacity - dt * 1.0)

        self.update()

    def _pick_next_activity(self):
        if self.is_grooving:
            self._start_activity('groove', 1.0)
            return

        choice = random.choices(
            ['blink', 'look_left', 'look_right', 'curious', 'happy', 'laugh', 'wink', 'double_blink'],
            weights=[30, 14, 14, 10, 12, 9, 7, 4]
        )[0]

        if choice == 'blink':
            self._start_activity('blink', 0.16)
        elif choice == 'double_blink':
            self._start_activity('double_blink', 0.32)
        elif choice == 'look_left':
            self.target_offset_x = -1.7
            self.target_offset_y = -0.2
            self.target_tilt_deg = -6.0
            self.mouth_mode = 'smile'
            self._start_activity('look', 1.2)
        elif choice == 'look_right':
            self.target_offset_x = 1.7
            self.target_offset_y = -0.2
            self.target_tilt_deg = 6.0
            self.mouth_mode = 'smile'
            self._start_activity('look', 1.2)
        elif choice == 'curious':
            self.target_offset_x = random.choice([-1.0, 1.0])
            self.target_offset_y = -1.0
            self.target_tilt_deg = random.choice([-8.0, 8.0])
            self.mouth_mode = 'curious'
            self._start_activity('curious', 1.1)
        elif choice == 'happy':
            self.target_bounce_y = -1.6
            self.target_mouth_smile = 1.45
            self.mouth_mode = 'smile'
            self.is_happy = True
            self.sparkle_opacity = 1.0
            self._start_activity('happy', 1.0)
        elif choice == 'laugh':
            self.target_bounce_y = -1.8
            self.target_mouth_open = 1.0
            self.mouth_mode = 'laugh'
            self.is_happy = True
            self.blush_opacity = 0.85
            self.sparkle_opacity = 1.0
            self._start_activity('happy', 1.1)
        elif choice == 'wink':
            self.mouth_mode = 'smirk'
            self.target_tilt_deg = 7.0 if random.random() > 0.5 else -7.0
            self._start_activity('wink_l' if self.target_tilt_deg < 0 else 'wink_r', 0.5)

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
            self.eye_scale_y_r = 1.08
            self.target_mouth_smile = 1.35
        elif self.current_activity == 'wink_r':
            self.eye_scale_y_r = 0.08
            self.eye_scale_y_l = 1.08
            self.target_mouth_smile = 1.35
        elif self.current_activity == 'curious':
            self.eye_scale_y_l = 1.16
            self.eye_scale_y_r = 1.16
        elif self.current_activity == 'happy':
            bounce = math.sin(p * math.pi * 3.0) * math.exp(-p * 2.5)
            self.target_bounce_y = -1.8 * bounce
            if self.mouth_mode == 'laugh':
                self.target_mouth_open = 0.75 + 0.25 * math.sin(p * math.pi * 6.0)
        elif self.current_activity == 'sleepy':
            t = time.time()
            self.eye_scale_y_l = 0.24 if self.low_battery else 0.12
            self.eye_scale_y_r = self.eye_scale_y_l
            self.mouth_mode = 'sleepy'
            self.target_offset_x = 0.0
            self.target_offset_y = 0.45
            self.target_tilt_deg = math.sin(t * 0.9) * 3.0
            self.target_bounce_y = math.sin(t * 1.5) * 0.6
        elif self.current_activity == 'groove':
            self.groove_phase += 4.25 * getattr(self, "_cur_dt", 0.014)
            self.mouth_mode = 'sing'
            self.target_bounce_y = -math.fabs(math.sin(self.groove_phase)) * (0.65 + self.groove_intensity * 1.15)
            self.target_mouth_open = min(0.85, 0.22 + self.groove_intensity * 0.58 * math.fabs(math.sin(self.groove_phase * 1.1)))
            self.target_mouth_smile = 1.15 + self.groove_intensity * 0.28
            self.target_tilt_deg = math.sin(self.groove_phase * 0.5) * 4.5
            self.target_offset_x = math.sin(self.groove_phase * 0.5) * 0.8
            self.sparkle_opacity = min(1.0, self.groove_intensity * 0.95)
            self.music_note_opacity = min(1.0, 0.45 + self.groove_intensity * 0.5)
            blink_t = elapsed % 3.6
            if blink_t < 0.14:
                b_scale = math.cos((blink_t / 0.14) * math.pi * 2.0)
                self.eye_scale_y_l = max(0.10, (b_scale + 1.0) / 2.0)
                self.eye_scale_y_r = self.eye_scale_y_l
            else:
                self.eye_scale_y_l = 1.05
                self.eye_scale_y_r = 1.05

    def _finish_activity(self):
        self.current_activity = 'idle'
        self.eye_scale_y_l = 1.0
        self.eye_scale_y_r = 1.0
        self.target_offset_x = 0.0
        self.target_offset_y = 0.0
        self.target_mouth_smile = 1.0
        self.target_mouth_open = 0.0
        self.mouth_mode = 'smile'
        self.target_tilt_deg = 0.0
        self.target_bounce_y = 0.0
        self.is_happy = False
        self.is_giggle = False
        self.is_starry = False
        self.next_action_time = time.time() + random.uniform(1.5, 3.6)

    def set_system_mood(self, low_battery=None, charging=None, privacy_active=None):
        if low_battery is not None:
            was_low = self.low_battery
            self.low_battery = bool(low_battery)
            if not self.low_battery and was_low and self.current_activity == 'sleepy':
                self._finish_activity()
        if charging is not None:
            self.is_charging = bool(charging)
        if privacy_active is not None:
            self.privacy_watching = bool(privacy_active)

    def trigger_delight(self):
        self.last_user_activity = time.time()
        self.is_starry = True
        self.is_happy = True
        self.is_giggle = False
        self.sparkle_opacity = 1.0
        self.blush_opacity = 0.7
        self.target_bounce_y = -2.0
        self.mouth_mode = 'laugh'
        self.target_mouth_open = 0.85
        self._start_activity('happy', 1.45)

    def trigger_song_pop(self):
        self.last_user_activity = time.time()
        self.music_note_opacity = 1.0
        self.sparkle_opacity = 0.9
        self.target_bounce_y = -1.7
        self.target_tilt_deg = 6.0 if random.random() > 0.5 else -6.0
        if not self.is_grooving:
            self.mouth_mode = 'smile'
            self.target_mouth_smile = 1.4
            self.is_happy = True
            self._start_activity('happy', 0.95)

    def trigger_groove(self, peak_value):
        groove_active = (peak_value > 0.035)
        if groove_active:
            self.last_user_activity = time.time()
        self.is_grooving = groove_active
        self.groove_intensity = min(1.0, peak_value * 2.5)
        if groove_active and self.current_activity != 'groove':
            self.is_starry = False
            self._start_activity('groove', 1.0)
        elif not groove_active and self.current_activity == 'groove':
            self._finish_activity()

    def track_cursor(self, dx, dy):
        moved = (
            self._last_cursor_dx is None
            or (abs(dx - self._last_cursor_dx) + abs(dy - self._last_cursor_dy)) > 2.5
        )
        self._last_cursor_dx = dx
        self._last_cursor_dy = dy
        dist = math.hypot(dx, dy)
        if moved and dist < 560:
            self.last_user_activity = time.time()
        if dist < 620 and self.current_activity in ('idle', 'look'):
            self.target_offset_x = max(-2.1, min(2.1, dx / 145.0))
            self.target_offset_y = max(-1.3, min(1.3, dy / 120.0))
            self.target_tilt_deg = max(-7.0, min(7.0, dx / 65.0))

    def trigger_hover(self):
        self.last_user_activity = time.time()
        self.is_starry = False
        self.is_giggle = False
        self.target_bounce_y = -1.2
        self.eye_scale_y_l = 1.15
        self.eye_scale_y_r = 1.15
        self.target_offset_y = -0.6
        self.mouth_mode = 'curious'
        self.sparkle_opacity = 0.85
        self._start_activity('curious', 0.85)

    def trigger_poke(self):
        self.last_user_activity = time.time()
        self.blush_opacity = 1.0
        self.sparkle_opacity = 1.0
        self.target_bounce_y = -2.2
        self.target_mouth_open = 1.0
        self.mouth_mode = 'laugh'
        self.is_happy = True
        self.is_starry = False
        self.is_giggle = True
        self._start_activity('happy', 1.2)

    def mousePressEvent(self, e):
        self.trigger_poke()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        scale = w / (36.0 if self.show_ring else 34.0)

        cx = w / 2.0
        cy = (h / 2.0) + ((0.5 * scale) if self.show_ring else (1.2 * scale)) + self.bounce_y

        if self.show_ring:
            if self.is_starry:
                ring_col = QColor(74, 222, 128, 245)
            elif self.low_battery:
                ring_col = QColor(251, 191, 36, 235)
            elif self.is_grooving:
                ring_col = QColor(125, 211, 252, 245)
            elif self.privacy_watching:
                ring_col = QColor(251, 146, 60, 235)
            else:
                ring_col = QColor(255, 255, 255, 235)
            p.setPen(QPen(ring_col, 1.35))
            p.setBrush(Qt.BrushStyle.NoBrush)
            ring_r = min(w, h) / 2.0 - 2.2
            p.drawEllipse(QPointF(cx, h / 2.0), ring_r, ring_r)

        p.save()
        p.translate(cx, cy)
        if abs(self.tilt_deg) > 0.1:
            p.rotate(self.tilt_deg)

        eye_r = 2.4 * scale
        eye_spacing = 6.1 * scale
        eye_y = -2.4 * scale + self.eye_offset_y
        mouth_y = 3.6 * scale

        # Soft Rosy Cheek Blush on poke/laugh
        if self.blush_opacity > 0.05:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(251, 113, 133, int(165 * self.blush_opacity)))
            p.drawEllipse(QPointF(-eye_spacing - 1.4*scale, eye_y + 3.4*scale), 2.3*scale, 1.3*scale)
            p.drawEllipse(QPointF(eye_spacing + 1.4*scale, eye_y + 3.4*scale), 2.3*scale, 1.3*scale)

        # Tiny sparkle / music-note accents during delight or groove
        if self.sparkle_opacity > 0.1:
            scol = QColor(253, 224, 71, int(210 * self.sparkle_opacity))
            p.setPen(QPen(scol, 1.1 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            sx, sy = eye_spacing + 4.2*scale, eye_y - 4.2*scale
            p.drawLine(QPointF(sx - 1.6*scale, sy), QPointF(sx + 1.6*scale, sy))
            p.drawLine(QPointF(sx, sy - 1.6*scale), QPointF(sx, sy + 1.6*scale))
        if self.music_note_opacity > 0.12:
            ncol = QColor(103, 232, 249, int(230 * self.music_note_opacity))
            bob = math.sin(time.time() * 6.5) * 1.1 * scale
            nx, ny = -eye_spacing - 4.0*scale, eye_y - 3.6*scale + bob
            p.setPen(QPen(ncol, 1.15 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(nx + 0.8*scale, ny - 2.6*scale), QPointF(nx + 0.8*scale, ny + 0.8*scale))
            p.drawLine(QPointF(nx + 0.8*scale, ny - 2.6*scale), QPointF(nx + 2.4*scale, ny - 1.8*scale))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(ncol))
            p.drawEllipse(QPointF(nx - 0.1*scale, ny + 0.9*scale), 1.3*scale, 1.0*scale)

        # Eyes
        lx = -eye_spacing + self.eye_offset_x
        rx = eye_spacing + self.eye_offset_x

        if self.is_starry:
            # Starry delighted 4-point eyes on charger plug
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(QColor(253, 224, 71)))
            sr = 3.0 * scale
            for ex in (lx, rx):
                star = QPainterPath()
                star.moveTo(ex, eye_y - sr)
                star.lineTo(ex + sr * 0.34, eye_y - sr * 0.34)
                star.lineTo(ex + sr, eye_y)
                star.lineTo(ex + sr * 0.34, eye_y + sr * 0.34)
                star.lineTo(ex, eye_y + sr)
                star.lineTo(ex - sr * 0.34, eye_y + sr * 0.34)
                star.lineTo(ex - sr, eye_y)
                star.lineTo(ex - sr * 0.34, eye_y - sr * 0.34)
                star.closeSubpath()
                p.drawPath(star)
        elif self.is_giggle:
            # Giggling > < eyes on click/poke
            p.setPen(QPen(QColor(255, 255, 255), 1.6 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            g_l = QPainterPath()
            g_l.moveTo(lx - 1.8*scale, eye_y - 1.6*scale)
            g_l.lineTo(lx + 1.2*scale, eye_y)
            g_l.lineTo(lx - 1.8*scale, eye_y + 1.6*scale)
            p.drawPath(g_l)
            g_r = QPainterPath()
            g_r.moveTo(rx + 1.8*scale, eye_y - 1.6*scale)
            g_r.lineTo(rx - 1.2*scale, eye_y)
            g_r.lineTo(rx + 1.8*scale, eye_y + 1.6*scale)
            p.drawPath(g_r)
        elif self.is_happy and self.eye_scale_y_l > 0.4:
            # Happy crescent ^ ^ eyes
            p.setPen(QPen(QColor(255, 255, 255), 1.6 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            for ex in (lx, rx):
                arc = QPainterPath()
                arc.moveTo(ex - eye_r, eye_y + 0.9*scale)
                arc.quadTo(ex, eye_y - 2.2*scale, ex + eye_r, eye_y + 0.9*scale)
                p.drawPath(arc)
        else:
            for ex, ey_scale in ((lx, self.eye_scale_y_l), (rx, self.eye_scale_y_r)):
                if ey_scale > 0.25:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(255, 255, 255))
                    p.drawEllipse(QPointF(ex, eye_y), eye_r, eye_r * ey_scale)
                    # Alive directional pupil following cursor offset
                    p.setBrush(QColor(15, 23, 42, 210))
                    px_off = max(-0.8, min(0.8, self.eye_offset_x * 0.35)) * scale
                    py_off = max(-0.5, min(0.5, self.eye_offset_y * 0.35)) * scale
                    p.drawEllipse(
                        QPointF(ex + px_off, eye_y + py_off * ey_scale),
                        0.85 * scale, 0.85 * scale * min(1.0, ey_scale)
                    )
                    p.setBrush(QColor(255, 255, 255, 230))
                    p.drawEllipse(
                        QPointF(ex + px_off - 0.35*scale, eye_y + py_off * ey_scale - 0.35*scale),
                        0.32 * scale, 0.32 * scale
                    )
                else:
                    p.setPen(QPen(QColor(255, 255, 255), 1.4 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawLine(QPointF(ex - eye_r, eye_y), QPointF(ex + eye_r, eye_y))

        # Advanced Dynamic Mouth Shapes
        if self.mouth_mode in ('laugh', 'sing') and self.mouth_open > 0.15:
            # Open happy :D grin / singing mouth with coral tongue accent
            mw = (5.2 + 0.8 * self.mouth_open) * scale
            mh = (4.8 * self.mouth_open) * scale
            mouth_path = QPainterPath()
            mouth_path.moveTo(-mw, mouth_y - 1.0*scale)
            mouth_path.quadTo(0.0, mouth_y - 0.4*scale, mw, mouth_y - 1.0*scale)
            mouth_path.quadTo(0.0, mouth_y + mh, -mw, mouth_y - 1.0*scale)
            mouth_path.closeSubpath()

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255))
            p.drawPath(mouth_path)

            # Inner tongue tint when wide open
            if self.mouth_open > 0.45:
                p.save()
                p.setClipPath(mouth_path)
                p.setBrush(QColor(251, 113, 133, 220))
                p.drawEllipse(QPointF(0.0, mouth_y + mh * 0.62), mw * 0.52, mh * 0.42)
                p.restore()
        elif self.mouth_mode == 'curious':
            # Cute curious 'o' mouth
            p.setPen(QPen(QColor(255, 255, 255), 1.5 * scale))
            p.setBrush(QColor(255, 255, 255, 35))
            p.drawEllipse(QPointF(0.0, mouth_y + 0.4*scale), 2.1*scale, 2.5*scale)
        elif self.mouth_mode == 'smirk':
            # Playful 'ω' cat-smile
            p.setPen(QPen(QColor(255, 255, 255), 1.6 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            w_path = QPainterPath()
            w_path.moveTo(-4.8*scale, mouth_y - 0.5*scale)
            w_path.quadTo(-2.4*scale, mouth_y + 2.2*scale, 0.0, mouth_y - 0.2*scale)
            w_path.quadTo(2.4*scale, mouth_y + 2.2*scale, 4.8*scale, mouth_y - 0.5*scale)
            p.drawPath(w_path)
        elif self.mouth_mode == 'sleepy':
            # Soft breathing 'o'
            p.setPen(QPen(QColor(255, 255, 255, 200), 1.3 * scale))
            p.setBrush(Qt.BrushStyle.NoBrush)
            breath = 1.0 + 0.35 * math.sin(time.time() * 2.0)
            p.drawEllipse(QPointF(0.0, mouth_y + 0.3*scale), 1.4*scale * breath, 1.7*scale * breath)
        else:
            # Smooth expressive smile with dimple lift
            pen_mouth = QPen(QColor(255, 255, 255), 1.7 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(pen_mouth)
            p.setBrush(Qt.BrushStyle.NoBrush)
            mouth_w = 5.2 * scale
            m_depth = 2.6 * scale * self.mouth_smile
            m_path = QPainterPath()
            m_path.moveTo(-mouth_w, mouth_y - 0.9*scale)
            m_path.quadTo(0.0, mouth_y + m_depth, mouth_w, mouth_y - 0.9*scale)
            p.drawPath(m_path)

        p.restore()


class ApplePillDivider(QWidget):
    def __init__(self, height=13, parent=None):
        super().__init__(parent)
        self.setFixedSize(1, height)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(0, 0, 1, self.height(), QColor(255, 255, 255, 65))


class AppleWaveformWidget(QWidget):
    """
    Symmetrical 10-bar dual-burst sound wave matching Apple Dynamic Island music wave.
    Supports vibrant Cyan-to-Violet gradient in the front pill.
    """
    PROFILE = [0.426, 0.705, 1.000, 0.705, 0.410, 0.557, 0.705, 1.000, 0.705, 0.426]

    def __init__(self, gradient_mode=False, parent=None):
        super().__init__(parent)
        self.gradient_mode = gradient_mode
        self.setFixedSize(36 if gradient_mode else 44, 16)
        self.bars = [3.5 if gradient_mode else 2.4] * 10
        self.is_playing = False
        self._accent_c1 = None
        self._accent_c2 = None
        self._last_sync_ts = time.perf_counter()

    def set_accent_colors(self, c1, c2):
        self._accent_c1 = QColor(c1) if c1 else None
        self._accent_c2 = QColor(c2) if c2 else None
        self.update()

    def update_audio_sync(self, peak_val, is_media_playing=False):
        """Syncs the 10 dual-burst equalizer bars in real-time using frame-rate-independent dt smoothing."""
        now_p = time.perf_counter()
        dt = max(0.002, min(0.05, now_p - self._last_sync_ts))
        self._last_sync_ts = now_p

        is_audio_active = bool(is_media_playing) or (peak_val > 0.015)
        self.is_playing = is_audio_active

        if is_audio_active:
            t = time.time() * 9.0
            eff_peak = max(peak_val * 1.15, 0.64 if is_media_playing else 0.0)
            phases = [0.0, 0.6, 1.2, 1.8, 2.4, 3.0, 3.6, 4.2, 4.8, 5.4]
            targets = []
            for i, base_p in enumerate(self.PROFILE):
                w1 = math.sin(t + phases[i])
                w2 = math.sin(t * 1.45 - phases[i] * 0.7)
                pulse = 0.56 + 0.44 * (0.65 * w1 + 0.35 * w2 + 1.0) * 0.5
                h = 2.6 + (eff_peak * 11.4 * base_p * pulse)
                targets.append(max(2.6, min(14.0, h)))
        else:
            if self.gradient_mode:
                targets = [max(2.4, p * 5.2) for p in self.PROFILE]
            else:
                targets = [2.4] * 10

        att = 1.0 - math.exp(-dt * 24.0)
        dec = 1.0 - math.exp(-dt * 9.5)
        moved = is_audio_active
        for i in range(10):
            old_b = self.bars[i]
            alpha = att if targets[i] >= old_b else dec
            new_b = old_b + (targets[i] - old_b) * alpha
            if abs(new_b - old_b) > 0.025:
                moved = True
                self.bars[i] = new_b
            elif not is_audio_active and abs(old_b - targets[i]) <= 0.025:
                self.bars[i] = targets[i]

        if moved:
            self.update()
        return moved

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)

        w = float(self.width())
        if self.gradient_mode:
            grad = QLinearGradient(0, 0, w, 0)
            alpha = 255 if self.is_playing else 215
            if self._accent_c1 is not None and self._accent_c2 is not None:
                c1 = QColor(self._accent_c1.red(), self._accent_c1.green(), self._accent_c1.blue(), alpha)
                c2 = QColor(self._accent_c2.red(), self._accent_c2.green(), self._accent_c2.blue(), alpha)
                cm = _lerp_qcolor(c1, c2, 0.5)
                grad.setColorAt(0.0, c1)
                grad.setColorAt(0.5, cm)
                grad.setColorAt(1.0, c2)
            else:
                grad.setColorAt(0.0, QColor(34, 211, 238, alpha))   # Bright Neon Cyan
                grad.setColorAt(0.5, QColor(96, 165, 250, alpha))   # Luminous Electric Blue
                grad.setColorAt(1.0, QColor(217, 70, 239, alpha))   # Vivid Magenta-Violet
            painter.setBrush(QBrush(grad))
            bw = 2.0
            gap = 1.5
        else:
            if self.is_playing:
                color = QColor(255, 55, 95)
            else:
                color = QColor(82, 82, 91, 150)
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
    def __init__(self, icon_type, size=28, bg_color=None, fg_color=None, glow_ring=False, parent=None):
        super().__init__(parent)
        self.icon_type = icon_type
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bg_color = bg_color or QColor(39, 39, 42)
        self.fg_color = fg_color or QColor(228, 228, 231)
        self.glow_ring = glow_ring
        self.hovered = False
        self.pressed = False
        self.active = False
        self.has_badge = False
        self.glow_c1 = QColor(56, 189, 248)
        self.glow_c2 = QColor(30, 64, 175)

    def set_glow_colors(self, c1, c2):
        if c1 and c2:
            self.glow_c1 = QColor(c1)
            self.glow_c2 = QColor(c2)
            self.update()

    def set_icon_type(self, icon_type):
        if self.icon_type != icon_type:
            self.icon_type = icon_type
            self.update()

    def set_active(self, active):
        if self.active != bool(active):
            self.active = bool(active)
            self.update()

    def set_badge(self, has_badge):
        if self.has_badge != bool(has_badge):
            self.has_badge = bool(has_badge)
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
        if self.active:
            bg = QColor(14, 116, 214)
        elif self.pressed:
            bg = bg.darker(115)
        elif self.hovered:
            bg = bg.lighter(125)

        p.setPen(QPen(QColor(125, 211, 252, 230), 1.1) if self.active else Qt.PenStyle.NoPen)
        p.setBrush(QBrush(bg))
        if self.glow_ring:
            r_in = QRectF(1.8, 1.8, self.width() - 3.6, self.height() - 3.6)
            gc1 = self.glow_c1
            gc2 = self.glow_c2
            glow_bg = QRadialGradient(rect.center(), self.width() * 0.52)
            glow_bg.setColorAt(0.0, QColor(gc2.red() // 2, gc2.green() // 2, gc2.blue() // 2, 195))
            glow_bg.setColorAt(0.75, QColor(14, 22, 42, 222))
            glow_bg.setColorAt(1.0, QColor(gc1.red(), gc1.green(), gc1.blue(), 155))
            p.setBrush(QBrush(glow_bg))
            p.drawEllipse(r_in)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(gc1.red(), gc1.green(), gc1.blue(), 205), 3.2))
            p.drawEllipse(r_in)
            p.setPen(QPen(_lerp_qcolor(gc1, QColor(255, 255, 255), 0.72), 1.5))
            p.drawEllipse(r_in)
        else:
            p.drawEllipse(rect.adjusted(0.5, 0.5, -0.5, -0.5) if self.active else rect)

        fg = QColor(255, 255, 255) if self.active else self.fg_color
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

        elif self.icon_type == 'copy':
            p.setPen(QPen(fg, 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(cx - 4.0, cy - 4.5, 6.0, 6.0), 1.0, 1.0)
            p.setBrush(QBrush(bg))
            p.drawRoundedRect(QRectF(cx - 2.0, cy - 2.5, 6.0, 6.0), 1.0, 1.0)

        elif self.icon_type == 'lyrics':
            p.setPen(QPen(fg, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawLine(QPointF(cx - 4.5, cy - 3.2), QPointF(cx + 4.5, cy - 3.2))
            p.drawLine(QPointF(cx - 4.5, cy), QPointF(cx + 3.0, cy))
            p.drawLine(QPointF(cx - 4.5, cy + 3.2), QPointF(cx + 4.5, cy + 3.2))

        elif self.icon_type == 'settings':
            p.setPen(QPen(fg, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            for k in range(8):
                ang = k * (math.pi / 4.0)
                p.drawLine(
                    QPointF(cx + math.cos(ang) * 3.1, cy + math.sin(ang) * 3.1),
                    QPointF(cx + math.cos(ang) * 4.9, cy + math.sin(ang) * 4.9),
                )
            p.setPen(QPen(fg, 1.55))
            p.setBrush(QBrush(bg))
            p.drawEllipse(QPointF(cx, cy), 3.1, 3.1)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(fg))
            p.drawEllipse(QPointF(cx, cy), 1.2, 1.2)

        if self.has_badge:
            p.setPen(QPen(QColor(15, 23, 42), 0.9))
            p.setBrush(QBrush(QColor(34, 211, 238)))
            p.drawEllipse(QPointF(self.width() - 3.2, 3.2), 2.5, 2.5)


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
        if self.is_active:
            grad = QLinearGradient(0, 0, w, 0)
            grad.setColorAt(0.0, QColor(37, 99, 235))
            grad.setColorAt(0.55, QColor(14, 165, 233))
            grad.setColorAt(1.0, QColor(34, 211, 238))
            p.setPen(QPen(QColor(186, 230, 253, 255), 1.4))
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(QRectF(0.6, 0.6, w - 1.2, h - 1.2), 11.0, 11.0)
        else:
            bg = QColor(255, 255, 255, 52) if self.hovered else QColor(255, 255, 255, 30)
            border_col = QColor(255, 255, 255, 95) if self.hovered else QColor(255, 255, 255, 55)
            p.setPen(QPen(border_col, 0.9))
            p.setBrush(QBrush(bg))
            p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 11.0, 11.0)

        fg = QColor(255, 255, 255) if self.is_active else (QColor(244, 244, 245) if self.hovered else QColor(212, 212, 216))

        p.save()
        ix = ((w - 9.0) / 2.0) if not self.label_text else 8.0
        iy = h / 2.0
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

        elif self.icon_type == 'audio':
            p.translate(ix, iy - 4.5)
            p.fillRect(QRectF(0.0, 4.0, 1.8, 5.0), fg)
            p.fillRect(QRectF(3.5, 0.8, 1.8, 8.2), fg)
            p.fillRect(QRectF(7.0, 2.4, 1.8, 6.6), fg)

        elif self.icon_type == 'timer':
            p.translate(ix, iy - 4.5)
            p.setPen(QPen(fg, 1.15, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(0.4, 1.2, 7.6, 7.6))
            p.drawLine(QPointF(3.2, 0.0), QPointF(5.2, 0.0))
            p.drawLine(QPointF(4.2, 5.0), QPointF(4.2, 2.7))
            p.drawLine(QPointF(4.2, 5.0), QPointF(6.0, 5.6))

        elif self.icon_type == 'shelf':
            p.translate(ix, iy - 4.5)
            p.setPen(QPen(fg, 1.15, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawLine(QPointF(4.5, 0.4), QPointF(4.5, 5.6))
            p.drawLine(QPointF(2.4, 3.6), QPointF(4.5, 5.8))
            p.drawLine(QPointF(6.6, 3.6), QPointF(4.5, 5.8))
            p.drawLine(QPointF(0.8, 6.4), QPointF(0.8, 8.2))
            p.drawLine(QPointF(0.8, 8.2), QPointF(8.2, 8.2))
            p.drawLine(QPointF(8.2, 8.2), QPointF(8.2, 6.4))

        p.restore()

        if self.label_text:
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


_DEFAULT_GLOW_PRIMARY = QColor(34, 211, 238)
_DEFAULT_GLOW_SECONDARY = QColor(217, 70, 239)


def _lerp_qcolor(c1, c2, t):
    t = max(0.0, min(1.0, float(t)))
    return QColor(
        int(c1.red() + (c2.red() - c1.red()) * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue() + (c2.blue() - c1.blue()) * t),
        int(c1.alpha() + (c2.alpha() - c1.alpha()) * t),
    )


def extract_album_palette(pixmap):
    """Extracts a vibrant two-color ambient glow palette from a QPixmap album cover."""
    if pixmap is None or pixmap.isNull():
        return QColor(_DEFAULT_GLOW_PRIMARY), QColor(_DEFAULT_GLOW_SECONDARY)

    img = pixmap.toImage().scaled(
        16, 16,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )
    bins = {}  # bin_idx -> [weight_sum, hue_sum, sat_sum, val_sum]
    n_bins = 18
    for y in range(img.height()):
        for x in range(img.width()):
            col = img.pixelColor(x, y)
            h, s, v, _ = col.getHsvF()
            if h < 0.0 or v < 0.14 or s < 0.18:
                continue
            w = 0.25 + (s ** 1.35) * v
            b_idx = int((h % 1.0) * n_bins) % n_bins
            entry = bins.get(b_idx)
            if entry is None:
                bins[b_idx] = [w, h * w, s * w, v * w]
            else:
                entry[0] += w
                entry[1] += h * w
                entry[2] += s * w
                entry[3] += v * w

    if not bins:
        return QColor(125, 211, 252), QColor(224, 242, 254)

    ranked = sorted(bins.items(), key=lambda kv: kv[1][0], reverse=True)
    b1, st1 = ranked[0]
    w1 = st1[0]
    h1 = (st1[1] / w1) % 1.0
    s1 = max(0.62, min(0.96, (st1[2] / w1) * 1.15))
    v1 = max(0.88, min(1.0, (st1[3] / w1) * 1.18))
    c1 = QColor.fromHsvF(h1, s1, v1)

    c2 = None
    for b2, st2 in ranked[1:]:
        dist = min(abs(b2 - b1), n_bins - abs(b2 - b1))
        if dist >= 2 and st2[0] >= w1 * 0.18:
            w2 = st2[0]
            h2 = (st2[1] / w2) % 1.0
            s2 = max(0.58, min(0.96, (st2[2] / w2) * 1.12))
            v2 = max(0.88, min(1.0, (st2[3] / w2) * 1.18))
            c2 = QColor.fromHsvF(h2, s2, v2)
            break

    if c2 is None:
        c2 = QColor.fromHsvF((h1 + 0.11) % 1.0, max(0.55, s1 * 0.9), 0.96)
    return c1, c2


class AppleAlbumArtWidget(QWidget):
    palette_changed = pyqtSignal(QColor, QColor)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(40, 40)
        self.pixmap = None
        self.old_pixmap = None
        self._scaled_cur = None
        self._scaled_old = None
        self.current_path = ""
        self._rim_color = QColor(255, 255, 255, 48)
        self._fallback_coral = False
        self._flip_active = False
        self._flip_start = 0.0
        self._flip_duration = 0.42
        self._flip_timer = QTimer(self)
        self._flip_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._flip_timer.timeout.connect(self._tick_flip)

    def _prescale_cover(self, px):
        if px is None or px.isNull():
            return None
        dpr = max(1.0, float(self.devicePixelRatioF() or 1.0))
        tw = int(round(self.width() * dpr))
        th = int(round(self.height() * dpr))
        scaled = px.scaled(tw, th, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        sx = (scaled.width() - tw) // 2
        sy = (scaled.height() - th) // 2
        cropped = scaled.copy(sx, sy, tw, th)
        cropped.setDevicePixelRatio(dpr)
        return cropped

    def _tick_flip(self):
        elapsed = time.perf_counter() - self._flip_start
        if elapsed >= self._flip_duration:
            self._flip_active = False
            self.old_pixmap = None
            self._scaled_old = None
            self._flip_timer.stop()
        self.update()

    def trigger_flip(self, prev_px=None):
        if prev_px is not None:
            self.old_pixmap = prev_px
            self._scaled_old = self._prescale_cover(prev_px)
        self._flip_active = True
        self._flip_start = time.perf_counter()
        if not self._flip_timer.isActive():
            self._flip_timer.start(detect_display_frame_ms(self))
        self.update()

    def set_album_art(self, art_source, animate_flip=False, fallback_coral=False):
        """Sets the album art from a file path or QPixmap, extracts its palette, and optionally flips 3D."""
        prev_px = self.pixmap
        prev_coral = self._fallback_coral
        new_px = None
        new_path = ""

        if isinstance(art_source, str):
            if art_source == self.current_path and self.pixmap is not None and not animate_flip:
                return
            if art_source and os.path.exists(art_source):
                px = QPixmap(art_source)
                if not px.isNull():
                    new_px = px
                    new_path = art_source
        elif isinstance(art_source, QPixmap) and not art_source.isNull():
            new_px = art_source

        self._fallback_coral = bool(fallback_coral) and (new_px is None)
        if new_px is None and self.pixmap is None and not animate_flip:
            if self._fallback_coral != prev_coral:
                if self._fallback_coral:
                    c1, c2 = QColor(250, 45, 72), QColor(251, 113, 133)
                    self._rim_color = QColor(251, 113, 133, 155)
                else:
                    c1, c2 = QColor(_DEFAULT_GLOW_PRIMARY), QColor(_DEFAULT_GLOW_SECONDARY)
                    self._rim_color = QColor(255, 255, 255, 48)
                self.palette_changed.emit(c1, c2)
            return

        changed = (new_path != self.current_path) or ((new_px is None) != (prev_px is None))
        prev_scaled = self._scaled_cur
        self.pixmap = new_px
        self._scaled_cur = self._prescale_cover(new_px)
        self.current_path = new_path

        if new_px is not None:
            c1, c2 = extract_album_palette(new_px)
            self._rim_color = QColor(c1.red(), c1.green(), c1.blue(), 165)
            self.palette_changed.emit(c1, c2)
        elif self._fallback_coral:
            self._rim_color = QColor(251, 113, 133, 155)
            self.palette_changed.emit(QColor(250, 45, 72), QColor(251, 113, 133))
        else:
            self._rim_color = QColor(255, 255, 255, 48)
            self.palette_changed.emit(QColor(_DEFAULT_GLOW_PRIMARY), QColor(_DEFAULT_GLOW_SECONDARY))

        if animate_flip or (changed and (prev_px is not None or new_px is not None)):
            self.trigger_flip(prev_px)
        else:
            self.update()

    def _draw_cover(self, p, px, pre_scaled=None):
        rect = QRectF(0, 0, self.width(), self.height())
        if px and not px.isNull():
            path = QPainterPath()
            path.addRoundedRect(rect, 10.0, 10.0)
            p.save()
            p.setClipPath(path)

            if pre_scaled is not None:
                p.drawPixmap(0, 0, pre_scaled)
            else:
                scaled = px.scaled(
                    self.size(),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation
                )
                sx = (scaled.width() - self.width()) // 2
                sy = (scaled.height() - self.height()) // 2
                p.drawPixmap(0, 0, scaled, sx, sy, self.width(), self.height())
            p.restore()

            p.setPen(QPen(self._rim_color, 1.15))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 10.0, 10.0)
            return

        # Default fallback: Apple Music Coral Gradient Card with Music Note
        grad = QLinearGradient(0, 0, 40, 40)
        grad.setColorAt(0.0, QColor(250, 45, 72))
        grad.setColorAt(1.0, QColor(251, 113, 133))

        p.setPen(QPen(QColor(255, 255, 255, 45), 0.8))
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

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        if self._flip_active:
            raw_t = min(1.0, max(0.0, (time.perf_counter() - self._flip_start) / self._flip_duration))
            # Smooth cubic ease
            t = 4 * raw_t * raw_t * raw_t if raw_t < 0.5 else 1 - pow(-2 * raw_t + 2, 3) / 2.0
            angle = t * math.pi
            cos_a = math.cos(angle)
            sin_a = math.sin(angle)
            scale_x = max(0.03, abs(cos_a))
            active_px = self.old_pixmap if t < 0.5 else self.pixmap
            active_scaled = self._scaled_old if t < 0.5 else self._scaled_cur

            w = float(self.width())
            h = float(self.height())
            cx, cy = w / 2.0, h / 2.0

            # Right-to-left 3D horizontal page-flip perspective transform
            skew_y = (-0.16 if t < 0.5 else 0.16) * sin_a
            xf = QTransform()
            xf.translate(cx, cy)
            xf.shear(0.0, skew_y)
            xf.scale(scale_x, 1.0 - 0.06 * sin_a)
            xf.translate(-cx, -cy)
            p.setTransform(xf)
            self._draw_cover(p, active_px, active_scaled)

            # Edge-on 3D shading sheen during flip
            if sin_a > 0.08:
                shade_path = QPainterPath()
                shade_path.addRoundedRect(QRectF(0, 0, w, h), 10.0, 10.0)
                p.setClipPath(shade_path)
                p.fillRect(QRectF(0, 0, w, h), QColor(0, 0, 0, int(115 * sin_a)))
            p.resetTransform()
            return

        self._draw_cover(p, self.pixmap, self._scaled_cur)


class AppleTrackProgressWidget(QWidget):
    """
    Interactive glowing cyan-to-white track scrub bar with white glowing knob and elapsed/total time.
    Supports click-to-seek, smooth dragging forward/backward, and scroll-wheel ±5s scrubbing.
    """
    seekRequested = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(16)
        self.pos_sec = 0.0
        self.dur_sec = 0.0
        self._dragging = False
        self._hovered = False
        self._rewind_active = False
        self._rewind_start_time = 0.0
        self._rewind_duration = 0.42
        self._rewind_from_ratio = 0.0
        self._rewind_to_ratio = 0.0
        self._rewind_visual_ratio = 0.0
        self._rewind_from_pos = 0.0
        self._rewind_to_pos = 0.0
        self._rewind_timer = QTimer(self)
        self._rewind_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._rewind_timer.timeout.connect(self._tick_rewind)
        self._accent_c1 = QColor(34, 211, 238)
        self._accent_c2 = QColor(186, 230, 253)
        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

    def set_accent_colors(self, c1, c2):
        if c1 and c2:
            self._accent_c1 = QColor(c1)
            self._accent_c2 = _lerp_qcolor(QColor(c1), QColor(255, 255, 255), 0.65)
            self.update()

    def _tick_rewind(self):
        raw_t = min(1.0, max(0.0, (time.time() - self._rewind_start_time) / self._rewind_duration))
        # Smooth cubic ease-out reverse sweep settling gently at start
        ease = 1.0 - pow(1.0 - raw_t, 3.0)
        self._rewind_visual_ratio = self._rewind_from_ratio + (self._rewind_to_ratio - self._rewind_from_ratio) * ease
        self.pos_sec = self._rewind_from_pos + (self._rewind_to_pos - self._rewind_from_pos) * ease
        if raw_t >= 1.0:
            self._rewind_active = False
            self._rewind_timer.stop()
            self.pos_sec = self._rewind_to_pos
            self._rewind_visual_ratio = self._rewind_to_ratio
        self.update()

    def start_rewind(self, target_pos, new_dur):
        old_ratio = self._rewind_visual_ratio if self._rewind_active else (max(0.0, min(1.0, self.pos_sec / self.dur_sec)) if self.dur_sec > 0.0 else 0.0)
        old_pos = max(0.0, float(self.pos_sec))
        self.dur_sec = max(0.0, float(new_dur))
        tgt = max(0.0, min(self.dur_sec, float(target_pos))) if self.dur_sec > 0.0 else 0.0
        new_ratio = (tgt / self.dur_sec) if self.dur_sec > 0.0 else 0.0

        if self._dragging or old_ratio <= new_ratio + 0.02:
            self._rewind_active = False
            if self._rewind_timer.isActive():
                self._rewind_timer.stop()
            self.pos_sec = tgt
            self.update()
            return

        self._rewind_from_ratio = old_ratio
        self._rewind_to_ratio = new_ratio
        self._rewind_visual_ratio = old_ratio
        self._rewind_from_pos = old_pos
        self._rewind_to_pos = tgt
        self._rewind_active = True
        self._rewind_start_time = time.time()
        if not self._rewind_timer.isActive():
            self._rewind_timer.start(detect_display_frame_ms(self))
        self.update()

    def set_timeline(self, pos_sec, dur_sec):
        self.dur_sec = max(0.0, float(dur_sec))
        if not self._dragging and not self._rewind_active:
            pos_val = max(0.0, float(pos_sec))
            self.pos_sec = min(self.dur_sec, pos_val) if self.dur_sec > 0.0 else 0.0
        self.update()

    @staticmethod
    def _fmt(sec):
        m, s = divmod(max(0, int(sec)), 60)
        return f"{m}:{s:02d}"

    def _display_seconds(self):
        if self.dur_sec <= 0.0:
            return 0, 0
        dur_disp = max(1, int(round(self.dur_sec)))
        raw = self.pos_sec if self._dragging else (self.pos_sec + 0.05)
        pos_disp = min(dur_disp, max(0, int(raw)))
        return pos_disp, dur_disp

    def _layout_metrics(self):
        w = float(self.width())
        font = QFont("Segoe UI Variable Text", 8, QFont.Weight.DemiBold)
        fm = QFontMetricsF(font)
        if self.dur_sec > 0.0:
            pos_disp, dur_disp = self._display_seconds()
            time_str = f"{self._fmt(pos_disp)} / {self._fmt(dur_disp)}"
            dur_str = self._fmt(dur_disp)
            reserve_str = f"{''.join('8' if c.isdigit() else c for c in dur_str)} / {''.join('8' if c.isdigit() else c for c in dur_str)}"
        else:
            time_str = "--:-- / --:--"
            reserve_str = "--:-- / --:--"
        tw = max(fm.horizontalAdvance(time_str), fm.horizontalAdvance(reserve_str)) + 4.0
        bar_x = 7.0
        bar_w = max(24.0, w - tw - 17.0)
        return w, bar_x, bar_w, tw, time_str, font, fm

    def _pos_from_x(self, x):
        if self.dur_sec <= 0.0:
            return 0.0
        _, bar_x, bar_w, _, _, _, _ = self._layout_metrics()
        ratio = max(0.0, min(1.0, (float(x) - bar_x) / bar_w))
        return ratio * self.dur_sec

    def enterEvent(self, e):
        self._hovered = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        if not self._dragging:
            self._hovered = False
            self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.dur_sec > 0.0:
            if self._rewind_active:
                self._rewind_active = False
                self._rewind_timer.stop()
            self._dragging = True
            self.pos_sec = self._pos_from_x(e.position().x())
            self.update()
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._dragging and self.dur_sec > 0.0:
            self.pos_sec = self._pos_from_x(e.position().x())
            self.update()
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._dragging and e.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._hovered = self.rect().contains(e.position().toPoint())
            if self.dur_sec > 0.0:
                self.pos_sec = self._pos_from_x(e.position().x())
                self.update()
                self.seekRequested.emit(int(round(self.pos_sec)))
            else:
                self.update()
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def wheelEvent(self, e):
        if self.dur_sec > 0.0:
            delta = 5.0 if e.angleDelta().y() > 0 else -5.0
            self.pos_sec = max(0.0, min(self.dur_sec, self.pos_sec + delta))
            self.update()
            self.seekRequested.emit(int(round(self.pos_sec)))
            e.accept()
            return
        super().wheelEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = float(self.height())
        cy = h / 2.0

        w, bar_x, bar_w, tw, time_str, font, fm = self._layout_metrics()
        active_scrub = self._hovered or self._dragging or self._rewind_active
        bar_h = 4.2 if active_scrub else 3.0
        bar_r = bar_h / 2.0

        track_rect = QRectF(bar_x, cy - bar_r, bar_w, bar_h)
        track_clip = QPainterPath()
        track_clip.addRoundedRect(track_rect, bar_r, bar_r)

        # Track background
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(82, 82, 91, 200) if active_scrub else QColor(63, 63, 70, 170))
        p.drawPath(track_clip)

        if self._rewind_active:
            ratio = max(0.0, min(1.0, self._rewind_visual_ratio))
        else:
            ratio = max(0.0, min(1.0, self.pos_sec / self.dur_sec)) if self.dur_sec > 0.0 else 0.0
        fill_w = bar_w * ratio
        if fill_w > 0.25:
            p.save()
            p.setClipPath(track_clip)
            grad = QLinearGradient(bar_x, 0, bar_x + fill_w, 0)
            grad.setColorAt(0.0, self._accent_c1)
            grad.setColorAt(1.0, self._accent_c2)
            p.fillRect(QRectF(bar_x, cy - bar_r, fill_w, bar_h), grad)
            p.restore()

        # Glowing white dot knob (scales smoothly on hover/drag)
        kx = bar_x + fill_w
        outer_r = 6.8 if active_scrub else 5.2
        inner_r = 3.8 if active_scrub else 2.9
        p.setBrush(QColor(self._accent_c1.red(), self._accent_c1.green(), self._accent_c1.blue(), 215 if active_scrub else 185))
        p.drawEllipse(QPointF(kx, cy), outer_r, outer_r)
        p.setBrush(QColor(255, 255, 255))
        p.drawEllipse(QPointF(kx, cy), inner_r, inner_r)

        # High-DPI vector timestamp readout (avoids ClearType subpixel glitch on translucent layer)
        txt_w = fm.horizontalAdvance(time_str)
        tx = w - txt_w - 1.0
        baseline_y = (h + fm.ascent() - fm.descent()) / 2.0
        tpath = QPainterPath()
        tpath.addText(QPointF(tx, baseline_y), font, time_str)
        p.setBrush(QBrush(QColor(244, 244, 245) if active_scrub else QColor(212, 212, 216)))
        p.drawPath(tpath)


class AppleVectorIconWidget(QWidget):
    def __init__(self, icon_type, size=16, color=None, parent=None):
        super().__init__(parent)
        self.icon_type = icon_type
        self.setFixedSize(size, size)
        self.color = color or QColor(255, 255, 255)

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


class AppleHardwareHudWidget(QWidget):
    """Smooth temporary pill HUD overlay for Volume, Mute, Brightness, and Power state."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind = "volume"
        self.target_val = 50
        self.visual_val = 50.0
        self.muted = False
        self.setFixedSize(296, 38)

        self._ease_timer = QTimer(self)
        self._ease_timer.timeout.connect(self._tick_ease)

    def _tick_ease(self):
        target = 0.0 if self.muted else float(self.target_val)
        diff = target - self.visual_val
        if abs(diff) < 0.35:
            self.visual_val = target
            self._ease_timer.stop()
        else:
            self.visual_val += diff * 0.38
        self.update()

    def set_hud(self, kind, value, muted=False):
        prev_kind = self.kind
        self.kind = kind
        self.muted = bool(muted)
        self.target_val = max(0, min(100, int(value)))
        target = 0.0 if self.muted else float(self.target_val)
        if prev_kind != self.kind and not self.isVisible():
            self.visual_val = target
        elif not self._ease_timer.isActive():
            self._ease_timer.start(16)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        w, h = float(self.width()), float(self.height())
        cy = h / 2.0

        # Theme colors per hardware event
        if self.kind == "mute":
            accent_a = QColor(239, 68, 68)
            accent_b = QColor(252, 165, 165)
            badge_bg = QColor(239, 68, 68, 42)
            icon_col = QColor(248, 113, 113)
            label_txt = "Muted"
        elif self.kind == "brightness":
            accent_a = QColor(245, 158, 11)
            accent_b = QColor(254, 240, 138)
            badge_bg = QColor(245, 158, 11, 42)
            icon_col = QColor(251, 191, 36)
            label_txt = "Brightness"
        elif self.kind == "charging":
            accent_a = QColor(22, 163, 74)
            accent_b = QColor(134, 239, 172)
            badge_bg = QColor(34, 197, 94, 42)
            icon_col = QColor(74, 222, 128)
            label_txt = "Charging"
        elif self.kind == "battery":
            low = self.target_val <= 25
            accent_a = QColor(217, 119, 6) if low else QColor(59, 130, 246)
            accent_b = QColor(252, 211, 77) if low else QColor(186, 230, 253)
            badge_bg = QColor(245, 158, 11, 38) if low else QColor(59, 130, 246, 38)
            icon_col = QColor(251, 191, 36) if low else QColor(228, 228, 231)
            label_txt = "On Battery"
        else:
            accent_a = QColor(14, 165, 233)
            accent_b = QColor(186, 230, 253)
            badge_bg = QColor(56, 189, 248, 42)
            icon_col = QColor(125, 211, 252)
            label_txt = "Volume"

        # 1. Left circular icon badge (22x22)
        badge_rect = QRectF(12.0, cy - 11.0, 22.0, 22.0)
        p.setPen(QPen(QColor(icon_col.red(), icon_col.green(), icon_col.blue(), 110), 0.9))
        p.setBrush(QBrush(badge_bg))
        p.drawEllipse(badge_rect)

        icx, icy = badge_rect.center().x(), badge_rect.center().y()
        if self.kind in ("volume", "mute"):
            cone = QPainterPath()
            cone.moveTo(icx - 5.2, icy - 2.0)
            cone.lineTo(icx - 3.0, icy - 2.0)
            cone.lineTo(icx - 0.2, icy - 4.4)
            cone.lineTo(icx - 0.2, icy + 4.4)
            cone.lineTo(icx - 3.0, icy + 2.0)
            cone.lineTo(icx - 5.2, icy + 2.0)
            cone.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(icon_col))
            p.drawPath(cone)
            if self.kind == "mute":
                p.setPen(QPen(icon_col, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(icx + 1.8, icy - 2.5), QPointF(icx + 5.6, icy + 2.5))
                p.drawLine(QPointF(icx + 5.6, icy - 2.5), QPointF(icx + 1.8, icy + 2.5))
            else:
                p.setPen(QPen(icon_col, 1.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.setBrush(Qt.BrushStyle.NoBrush)
                if self.target_val > 0:
                    p.drawArc(QRectF(icx - 1.2, icy - 3.2, 4.4, 6.4), -60 * 16, 120 * 16)
                if self.target_val > 50:
                    p.drawArc(QRectF(icx + 0.5, icy - 4.8, 5.2, 9.6), -60 * 16, 120 * 16)
        elif self.kind == "brightness":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(icon_col))
            p.drawEllipse(QRectF(icx - 2.8, icy - 2.8, 5.6, 5.6))
            p.setPen(QPen(icon_col, 1.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for i in range(8):
                ang = i * (math.pi / 4.0)
                p.drawLine(
                    QPointF(icx + math.cos(ang) * 4.3, icy + math.sin(ang) * 4.3),
                    QPointF(icx + math.cos(ang) * 6.0, icy + math.sin(ang) * 6.0),
                )
        elif self.kind == "charging":
            bolt = QPainterPath()
            bolt.moveTo(icx + 1.2, icy - 5.6)
            bolt.lineTo(icx - 3.2, icy + 0.6)
            bolt.lineTo(icx + 0.1, icy + 0.6)
            bolt.lineTo(icx - 1.2, icy + 5.6)
            bolt.lineTo(icx + 3.2, icy - 0.6)
            bolt.lineTo(icx - 0.1, icy - 0.6)
            bolt.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(icon_col))
            p.drawPath(bolt)
        else:
            body = QRectF(icx - 5.6, icy - 3.4, 10.0, 6.8)
            p.setPen(QPen(icon_col, 1.15))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(body, 1.6, 1.6)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(icon_col))
            p.drawRoundedRect(QRectF(icx + 4.8, icy - 1.5, 1.6, 3.0), 0.7, 0.7)
            fill_w = max(1.6, 7.6 * (self.target_val / 100.0))
            p.drawRoundedRect(QRectF(icx - 4.4, icy - 2.2, fill_w, 4.4), 0.8, 0.8)

        # 2. Label
        p.setFont(QFont("Segoe UI Variable Display", 11, QFont.Weight.DemiBold))
        p.setPen(QColor(244, 244, 245))
        p.drawText(QRectF(40.0, 0.0, 72.0, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label_txt)

        # 3. Smooth Progress Capsule
        bar_rect = QRectF(116.0, cy - 3.5, 128.0, 7.0)
        bar_path = QPainterPath()
        bar_path.addRoundedRect(bar_rect, 3.5, 3.5)
        p.setPen(QPen(QColor(186, 230, 253, 55), 0.7))
        p.setBrush(QBrush(QColor(255, 255, 255, 28)))
        p.drawPath(bar_path)

        ratio = max(0.0, min(1.0, self.visual_val / 100.0))
        if ratio > 0.01:
            p.save()
            p.setClipPath(bar_path)
            fill_w = max(6.0, bar_rect.width() * ratio)
            fill_grad = QLinearGradient(bar_rect.left(), 0, bar_rect.left() + fill_w, 0)
            fill_grad.setColorAt(0.0, accent_a)
            fill_grad.setColorAt(1.0, accent_b)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(fill_grad))
            p.drawRoundedRect(QRectF(bar_rect.left(), bar_rect.top(), fill_w, bar_rect.height()), 3.5, 3.5)
            p.restore()

        # 4. Right Percentage / Mute Text
        p.setFont(QFont("Segoe UI Variable Small", 10, QFont.Weight.Bold))
        p.setPen(QColor(252, 165, 165) if self.kind == "mute" else QColor(244, 244, 245))
        right_txt = "Mute" if self.kind == "mute" else f"{int(round(self.visual_val))}%"
        p.drawText(QRectF(248.0, 0.0, w - 260.0, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, right_txt)


class ApplePrivacyLedWidget(QWidget):
    """iOS-style glowing green (Camera) and orange (Microphone) privacy indicator dots."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mic_apps = []
        self._cam_apps = []
        self.setFixedSize(0, 16)
        self.hide()

    def set_status(self, mic_apps, cam_apps):
        new_mic = list(mic_apps or [])
        new_cam = list(cam_apps or [])
        changed = (new_mic != self._mic_apps) or (new_cam != self._cam_apps)
        self._mic_apps = new_mic
        self._cam_apps = new_cam

        n = int(bool(self._cam_apps)) + int(bool(self._mic_apps))
        if n == 0:
            self.setFixedSize(0, 16)
            self.setToolTip("")
            self.hide()
        else:
            self.setFixedSize(12 if n == 1 else 22, 16)
            tips = []
            if self._cam_apps:
                tips.append(f"Camera: {', '.join(self._cam_apps[:3])}")
            if self._mic_apps:
                tips.append(f"Mic: {', '.join(self._mic_apps[:3])}")
            self.setToolTip(" | ".join(tips))
            self.show()

        if changed:
            self.update()
        return changed, n

    def _draw_led(self, p, cx, cy, core_color, pulse):
        halo_r = 4.8 + pulse * 1.4
        halo = QRadialGradient(QPointF(cx, cy), halo_r)
        halo.setColorAt(0.0, QColor(core_color.red(), core_color.green(), core_color.blue(), int(145 + pulse * 75)))
        halo.setColorAt(0.55, QColor(core_color.red(), core_color.green(), core_color.blue(), int(55 + pulse * 45)))
        halo.setColorAt(1.0, QColor(core_color.red(), core_color.green(), core_color.blue(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(halo))
        p.drawEllipse(QPointF(cx, cy), halo_r, halo_r)

        p.setBrush(QBrush(core_color))
        p.drawEllipse(QPointF(cx, cy), 3.1, 3.1)

        # Tiny specular core dot
        p.setBrush(QBrush(QColor(255, 255, 255, int(135 + pulse * 55))))
        p.drawEllipse(QPointF(cx - 0.8, cy - 0.8), 1.0, 1.0)

    def paintEvent(self, e):
        leds = []
        if self._cam_apps:
            leds.append(QColor(34, 197, 94))   # Camera: iOS Emerald Green
        if self._mic_apps:
            leds.append(QColor(249, 115, 22))  # Microphone: iOS Amber-Orange
        if not leds:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pulse = 0.5 + 0.5 * math.sin(time.time() * 4.2)
        cy = self.height() / 2.0

        if len(leds) == 1:
            self._draw_led(p, self.width() / 2.0, cy, leds[0], pulse)
        else:
            self._draw_led(p, 5.5, cy, leds[0], pulse)
            self._draw_led(p, 16.5, cy, leds[1], pulse)


class AppleVerticalPillSlider(QWidget):
    """
    Control-Center style vertical rounded pill slider (bottom-up white fill)
    with embedded vector icon and percentage readout.
    """
    valueChanged = pyqtSignal(int)

    def __init__(self, icon_type="speaker", accent_color=QColor(59, 130, 246), initial=50, parent=None):
        super().__init__(parent)
        self.icon_type = icon_type
        self.accent_color = accent_color
        self._value = max(0, min(100, int(initial)))
        self._visual_val = float(self._value)
        self._slider_down = False
        self.setFixedSize(50, 120)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._last_ease_ts = time.perf_counter()
        self._ease_timer = QTimer(self)
        self._ease_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._ease_timer.timeout.connect(self._tick_ease)

    def _tick_ease(self):
        now = time.perf_counter()
        dt = max(0.002, min(0.05, now - self._last_ease_ts))
        self._last_ease_ts = now
        alpha = 1.0 - math.exp(-dt * 24.0)
        diff = float(self._value) - self._visual_val
        if abs(diff) < 0.25:
            self._visual_val = float(self._value)
            self._ease_timer.stop()
        else:
            self._visual_val += diff * alpha
        self.update()

    def value(self):
        return self._value

    def setValue(self, val):
        val = max(0, min(100, int(val)))
        if val != self._value:
            self._value = val
            if self._slider_down:
                self._visual_val = float(val)
                if self._ease_timer.isActive():
                    self._ease_timer.stop()
                self.update()
            else:
                if not self._ease_timer.isActive():
                    self._last_ease_ts = time.perf_counter()
                    self._ease_timer.start(detect_display_frame_ms(self))
            if not self.signalsBlocked():
                self.valueChanged.emit(self._value)

    def isSliderDown(self):
        return self._slider_down

    def _val_from_y(self, y):
        h = max(1.0, float(self.height()))
        ratio = 1.0 - (float(y) / h)
        return max(0, min(100, int(round(ratio * 100.0))))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._slider_down = True
            self.setValue(self._val_from_y(e.position().y()))
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._slider_down:
            self.setValue(self._val_from_y(e.position().y()))
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._slider_down = False
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        h = float(self.height())
        radius = 18.0

        clip_path = QPainterPath()
        clip_path.addRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), radius, radius)

        p.save()
        p.setClipPath(clip_path)

        # Deep sapphire frosted glass track
        track_grad = QLinearGradient(0, 0, 0, h)
        track_grad.setColorAt(0.0, QColor(24, 38, 66, 220))
        track_grad.setColorAt(1.0, QColor(12, 20, 38, 236))
        p.fillRect(QRectF(0, 0, w, h), track_grad)

        # Smooth bottom-up ice-white glossy fill
        fill_h = (self._visual_val / 100.0) * h
        fill_top = h - fill_h
        if fill_h > 0.5:
            fill_grad = QLinearGradient(0, fill_top, 0, h)
            fill_grad.setColorAt(0.0, QColor(255, 255, 255))
            fill_grad.setColorAt(0.45, QColor(240, 249, 255))
            fill_grad.setColorAt(1.0, QColor(224, 242, 254))
            p.fillRect(QRectF(0, fill_top, w, fill_h), fill_grad)
            if fill_top > 3.0 and fill_top < h - 3.0:
                p.fillRect(QRectF(0, fill_top, w, 1.2), QColor(255, 255, 255, 220))

        p.restore()

        # Subtle cyan glass rim border
        rim = QLinearGradient(0, 0, 0, h)
        rim.setColorAt(0.0, QColor(186, 230, 253, 175))
        rim.setColorAt(0.5, QColor(56, 189, 248, 95))
        rim.setColorAt(1.0, QColor(56, 189, 248, 65))
        p.setPen(QPen(rim, 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), radius, radius)

        # High-DPI crisp rounded vector percentage text at top
        txt_col = QColor(15, 23, 42) if fill_top < 24 else QColor(248, 250, 252)
        font = QFont("Arial Rounded MT Bold")
        font.setPointSizeF(9.0)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.35)
        fm = QFontMetricsF(font)
        pct_str = f"{self._value}%"
        tw = fm.horizontalAdvance(pct_str)
        tx = (w - tw) / 2.0
        ty = 6.5 + fm.ascent()
        tpath = QPainterPath()
        tpath.addText(QPointF(tx, ty), font, pct_str)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(txt_col))
        p.drawPath(tpath)

        # Icon cleanly centered near bottom
        cx = w / 2.0
        cy = h - 17.0
        icon_col = self.accent_color if fill_top < (cy + 5) else QColor(248, 250, 252)
        p.setPen(QPen(icon_col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)

        if self.icon_type == "sun":
            p.setBrush(QBrush(icon_col))
            p.drawEllipse(QPointF(cx, cy), 3.4, 3.4)
            p.setBrush(Qt.BrushStyle.NoBrush)
            for i in range(8):
                ang = i * (math.pi / 4.0)
                p.drawLine(
                    QPointF(cx + math.cos(ang) * 5.2, cy + math.sin(ang) * 5.2),
                    QPointF(cx + math.cos(ang) * 7.3, cy + math.sin(ang) * 7.3),
                )
        else:
            sp = QPainterPath()
            sp.moveTo(cx - 5.5, cy - 2.3)
            sp.lineTo(cx - 2.8, cy - 2.3)
            sp.lineTo(cx + 0.6, cy - 5.2)
            sp.lineTo(cx + 0.6, cy + 5.2)
            sp.lineTo(cx - 2.8, cy + 2.3)
            sp.lineTo(cx - 5.5, cy + 2.3)
            sp.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(icon_col))
            p.drawPath(sp)
            p.setPen(QPen(icon_col, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(cx + 0.6, cy - 3.6, 4.6, 7.2), -45 * 16, 90 * 16)
            p.drawArc(QRectF(cx + 1.6, cy - 5.6, 6.2, 11.2), -45 * 16, 90 * 16)


class AppleHorizontalPillSlider(QWidget):
    """Sleek horizontal capsule slider for per-app audio levels."""
    valueChanged = pyqtSignal(int)

    def __init__(self, initial=100, muted=False, accent=QColor(56, 189, 248), parent=None):
        super().__init__(parent)
        self._value = max(0, min(100, int(initial)))
        self._muted = bool(muted)
        self._accent = QColor(accent)
        self._slider_down = False
        self.setFixedHeight(16)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

    def set_muted(self, muted):
        self._muted = bool(muted)
        self.update()

    def _val_from_x(self, x):
        w = max(1.0, float(self.width()) - 8.0)
        return max(0, min(100, int(round(((float(x) - 4.0) / w) * 100.0))))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._slider_down = True
            self._value = self._val_from_x(e.position().x())
            self._muted = False
            self.update()
            self.valueChanged.emit(self._value)
            e.accept()

    def mouseMoveEvent(self, e):
        if self._slider_down:
            val = self._val_from_x(e.position().x())
            if val != self._value or self._muted:
                self._value = val
                self._muted = False
                self.update()
                self.valueChanged.emit(self._value)
            e.accept()

    def mouseReleaseEvent(self, e):
        if self._slider_down:
            self._slider_down = False
            e.accept()

    def wheelEvent(self, e):
        delta = 5 if e.angleDelta().y() > 0 else -5
        self._value = max(0, min(100, self._value + delta))
        if self._value > 0:
            self._muted = False
        self.update()
        self.valueChanged.emit(self._value)
        e.accept()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        cy = h / 2.0
        track = QRectF(3.0, cy - 3.5, max(8.0, w - 6.0), 7.0)
        clip = QPainterPath()
        clip.addRoundedRect(track, 3.5, 3.5)

        p.setPen(QPen(QColor(186, 230, 253, 55), 0.7))
        p.setBrush(QBrush(QColor(255, 255, 255, 26)))
        p.drawPath(clip)

        ratio = 0.0 if self._muted else max(0.0, min(1.0, self._value / 100.0))
        if ratio > 0.01:
            p.save()
            p.setClipPath(clip)
            fw = max(6.0, track.width() * ratio)
            grad = QLinearGradient(track.left(), 0, track.left() + fw, 0)
            grad.setColorAt(0.0, self._accent.darker(115))
            grad.setColorAt(1.0, _lerp_qcolor(self._accent, QColor(255, 255, 255), 0.55))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(QRectF(track.left(), track.top(), fw, track.height()), 3.5, 3.5)
            p.restore()

        kx = track.left() + track.width() * ratio
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(248, 113, 113, 210) if self._muted else QColor(255, 255, 255, 245))
        p.drawEllipse(QPointF(kx, cy), 4.2 if self._slider_down else 3.6, 4.2 if self._slider_down else 3.6)


class AppleMiniMuteButton(QPushButton):
    """Crisp vector speaker / muted toggle button for per-app audio rows."""

    def __init__(self, muted=False, parent=None):
        super().__init__(parent)
        self.muted = bool(muted)
        self.setFixedSize(20, 18)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setToolTip("Unmute app" if self.muted else "Mute app")

    def set_muted(self, muted):
        self.muted = bool(muted)
        self.setToolTip("Unmute app" if self.muted else "Mute app")
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        col = QColor(248, 113, 113) if self.muted else QColor(226, 232, 240)
        cone = QPainterPath()
        cone.moveTo(cx - 5.0, cy - 1.8)
        cone.lineTo(cx - 3.0, cy - 1.8)
        cone.lineTo(cx - 0.5, cy - 4.0)
        cone.lineTo(cx - 0.5, cy + 4.0)
        cone.lineTo(cx - 3.0, cy + 1.8)
        cone.lineTo(cx - 5.0, cy + 1.8)
        cone.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawPath(cone)
        if self.muted:
            p.setPen(QPen(col, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(cx + 1.5, cy - 2.3), QPointF(cx + 5.0, cy + 2.3))
            p.drawLine(QPointF(cx + 5.0, cy - 2.3), QPointF(cx + 1.5, cy + 2.3))
        else:
            p.setPen(QPen(col, 1.15, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(cx - 1.0, cy - 3.0, 4.0, 6.0), -55 * 16, 110 * 16)
            p.drawArc(QRectF(cx + 0.6, cy - 4.4, 4.8, 8.8), -55 * 16, 110 * 16)


class AppleControlToggleTile(QWidget):
    """
    Control-Center split-action pill tile for Wi-Fi, Bluetooth, Airplane Mode, and Hotspot.
    - Clicking the left circular logo toggles On/Off (`toggled_clicked`).
    - Clicking the right side text/space opens that item's Windows Settings (`settings_clicked`).
    """
    toggled_clicked = pyqtSignal()
    settings_clicked = pyqtSignal()

    def __init__(self, icon_type, title, subtitle="Off", active=False, parent=None):
        super().__init__(parent)
        self.icon_type = icon_type
        self.title_text = title
        self.subtitle_text = subtitle
        self.is_active = active
        self._hover_zone = None  # 'icon' | 'side' | None
        self.setFixedHeight(45)
        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

    def set_state(self, active, subtitle=None):
        self.is_active = active
        if subtitle is not None:
            self.subtitle_text = subtitle
        self.update()

    def _zone_at(self, pos_x):
        return 'icon' if pos_x <= 38.0 else 'side'

    def mouseMoveEvent(self, e):
        zone = self._zone_at(e.position().x())
        if zone != self._hover_zone:
            self._hover_zone = zone
            self.update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self._hover_zone = None
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            if self._zone_at(e.position().x()) == 'icon':
                self.toggled_clicked.emit()
            else:
                self.settings_clicked.emit()
        super().mousePressEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        h = float(self.height())

        # Sapphire frosted glass tile fill with subtle cyan glass bevel border
        glass = QLinearGradient(0, 0, w * 0.4, h)
        if self._hover_zone == 'side':
            glass.setColorAt(0.0, QColor(48, 80, 132, 190))
            glass.setColorAt(1.0, QColor(22, 38, 70, 210))
        elif self._hover_zone == 'icon':
            glass.setColorAt(0.0, QColor(40, 68, 114, 185))
            glass.setColorAt(1.0, QColor(18, 32, 58, 205))
        else:
            glass.setColorAt(0.0, QColor(34, 56, 96, 170))
            glass.setColorAt(0.6, QColor(20, 34, 62, 185))
            glass.setColorAt(1.0, QColor(14, 24, 46, 200))

        rim = QLinearGradient(0, 0, 0, h)
        if self._hover_zone:
            rim.setColorAt(0.0, QColor(186, 230, 253, 215))
            rim.setColorAt(1.0, QColor(56, 189, 248, 125))
        else:
            rim.setColorAt(0.0, QColor(186, 230, 253, 145))
            rim.setColorAt(0.5, QColor(56, 189, 248, 80))
            rim.setColorAt(1.0, QColor(56, 189, 248, 45))

        p.setPen(QPen(rim, 1.0))
        p.setBrush(QBrush(glass))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 16.0, 16.0)

        # Left circular icon badge (click zone 1: toggle on/off)
        badge_r = 13.5
        bx = 8.5 + badge_r
        by = h / 2.0
        if self._hover_zone == 'icon':
            p.setPen(QPen(QColor(186, 230, 253, 200), 1.4))
        else:
            p.setPen(Qt.PenStyle.NoPen)
        badge_bg = QColor(255, 255, 255) if self.is_active else (QColor(52, 74, 110, 220) if self._hover_zone == 'icon' else QColor(36, 52, 82, 205))
        p.setBrush(QBrush(badge_bg))
        p.drawEllipse(QPointF(bx, by), badge_r, badge_r)

        icon_fg = QColor(29, 78, 216) if self.is_active else QColor(241, 245, 249)
        p.setPen(QPen(icon_fg, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)

        if self.icon_type == "wifi":
            # Full 3 concentric signal arcs + crisp center dot
            p.drawArc(QRectF(bx - 7.4, by - 4.4, 14.8, 14.8), 45 * 16, 90 * 16)
            p.drawArc(QRectF(bx - 5.0, by - 2.0, 10.0, 10.0), 45 * 16, 90 * 16)
            p.drawArc(QRectF(bx - 2.6, by + 0.4, 5.2, 5.2), 45 * 16, 90 * 16)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(icon_fg))
            p.drawEllipse(QPointF(bx, by + 4.4), 1.35, 1.35)
        elif self.icon_type == "bluetooth":
            bt = QPainterPath()
            bt.moveTo(bx - 2.8, by - 2.6)
            bt.lineTo(bx + 2.8, by + 2.6)
            bt.lineTo(bx, by + 5.4)
            bt.lineTo(bx, by - 5.4)
            bt.lineTo(bx + 2.8, by - 2.6)
            bt.lineTo(bx - 2.8, by + 2.6)
            p.drawPath(bt)
        elif self.icon_type == "airplane":
            # Crisp right-facing aircraft icon matching reference
            ap = QPainterPath()
            ap.moveTo(bx + 6.2, by)          # Nose tip
            ap.lineTo(bx + 1.8, by - 1.2)    # Fuselage top front
            ap.lineTo(bx - 1.2, by - 5.8)    # Top wing tip
            ap.lineTo(bx - 2.6, by - 5.8)    # Top wing trailing
            ap.lineTo(bx - 0.6, by - 1.2)    # Wing root top
            ap.lineTo(bx - 4.2, by - 1.0)    # Tail root top
            ap.lineTo(bx - 5.6, by - 2.8)    # Tail fin top
            ap.lineTo(bx - 6.4, by - 2.8)
            ap.lineTo(bx - 5.4, by)          # Rear tip
            ap.lineTo(bx - 6.4, by + 2.8)
            ap.lineTo(bx - 5.6, by + 2.8)    # Tail fin bottom
            ap.lineTo(bx - 4.2, by + 1.0)    # Tail root bottom
            ap.lineTo(bx - 0.6, by + 1.2)    # Wing root bottom
            ap.lineTo(bx - 2.6, by + 5.8)    # Bottom wing trailing
            ap.lineTo(bx - 1.2, by + 5.8)    # Bottom wing tip
            ap.lineTo(bx + 1.8, by + 1.2)    # Fuselage bottom front
            ap.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(icon_fg))
            p.drawPath(ap)
        elif self.icon_type == "hotspot":
            # Personal hotspot antenna (( • )) matching reference
            p.setPen(QPen(icon_fg, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            # Outer left & right arcs
            p.drawArc(QRectF(bx - 6.6, by - 5.2, 13.2, 10.4), 135 * 16, 90 * 16)
            p.drawArc(QRectF(bx - 6.6, by - 5.2, 13.2, 10.4), -45 * 16, 90 * 16)
            # Inner left & right arcs
            p.drawArc(QRectF(bx - 4.1, by - 3.3, 8.2, 6.6), 135 * 16, 90 * 16)
            p.drawArc(QRectF(bx - 4.1, by - 3.3, 8.2, 6.6), -45 * 16, 90 * 16)
            # Mast stem & center node
            p.drawLine(QPointF(bx, by + 0.6), QPointF(bx, by + 4.4))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(icon_fg))
            p.drawEllipse(QPointF(bx, by - 0.3), 1.4, 1.4)

        # Crisp rounded-display vector Title + Subtitle (click zone 2: open Windows Settings)
        tx = bx + badge_r + 9.0
        tw = max(10.0, w - tx - 17.0)
        font_t = QFont("Arial Rounded MT Bold")
        font_t.setPointSizeF(9.3)
        font_t.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.25)
        fm_t = QFontMetricsF(font_t)
        el_t = fm_t.elidedText(self.title_text, Qt.TextElideMode.ElideRight, tw)
        t_path = QPainterPath()
        t_path.addText(QPointF(tx, 7.5 + fm_t.ascent()), font_t, el_t)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor(255, 255, 255)))
        p.drawPath(t_path)

        sub_col = QColor(186, 230, 253) if self.is_active else QColor(180, 192, 214)
        font_s = QFont("Dubai")
        font_s.setPointSizeF(8.3)
        font_s.setWeight(QFont.Weight.Medium)
        font_s.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.20)
        fm_s = QFontMetricsF(font_s)
        el_s = fm_s.elidedText(self.subtitle_text, Qt.TextElideMode.ElideRight, tw)
        s_path = QPainterPath()
        s_path.addText(QPointF(tx, 20.5 + fm_s.ascent()), font_s, el_s)
        p.setBrush(QBrush(sub_col))
        p.drawPath(s_path)

        # Subtle settings chevron › on the right side
        chev_col = QColor(240, 249, 255, 230) if self._hover_zone == 'side' else QColor(186, 230, 253, 120)
        p.setPen(QPen(chev_col, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        cx_arr = w - 10.5
        cy_arr = h / 2.0
        chev = QPainterPath()
        chev.moveTo(cx_arr - 2.0, cy_arr - 3.2)
        chev.lineTo(cx_arr + 1.3, cy_arr)
        chev.lineTo(cx_arr - 2.0, cy_arr + 3.2)
        p.drawPath(chev)


# ==========================================
# MAIN APPLE DYNAMIC NOTCH
# ==========================================
class AppleDynamicNotch(QWidget):
    restart_requested = pyqtSignal()
    open_customizer_requested = pyqtSignal()

    def __init__(self):
        super().__init__()

        # State definitions
        self.STATE_COLLAPSED = 0
        self.STATE_EXPANDED = 1
        self.STATE_HUD = 2
        self.current_state = self.STATE_COLLAPSED

        # Apple Dynamic Island Dimensions (Pixel-Perfect Horizontal Centered Pill)
        self.COLLAPSED_W = 224
        self.COLLAPSED_H = 32
        self.COLLAPSED_RADIUS = 16

        self.HUD_W = 296
        self.HUD_H = 38
        self.HUD_RADIUS = 19

        self.EXPANDED_W = 476
        self.EXPANDED_H = 88
        self.EXPANDED_LYRICS_H = 116
        self.EXPANDED_CONTROLS_H = 174
        self.EXPANDED_RADIUS = 24

        # Fixed outer layered HWND canvas (never resizes -> 0 CreateDIBSection glitches on Windows 11)
        self.CANVAS_W = 488
        self.CANVAS_H = 182

        self._current_radius = float(self.COLLAPSED_RADIUS)
        self._current_size = QSize(self.COLLAPSED_W, self.COLLAPSED_H)
        self._cur_w_f = float(self.COLLAPSED_W)
        self._cur_h_f = float(self.COLLAPSED_H)
        self._cur_r_f = float(self.COLLAPSED_RADIUS)
        self._anim_start_w = float(self.COLLAPSED_W)
        self._anim_end_w = float(self.COLLAPSED_W)
        self._anim_start_h = float(self.COLLAPSED_H)
        self._anim_end_h = float(self.COLLAPSED_H)
        self._anim_start_radius = float(self.COLLAPSED_RADIUS)

        # Display-synced 144Hz sub-pixel float morph engine (outperforms 60Hz QPropertyAnimation)
        self._morph_active = False
        self._morph_start_ts = 0.0
        self._morph_dur = 0.23
        self._morph_timer = QTimer(self)
        self._morph_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._morph_timer.timeout.connect(self._tick_morph)
        self._last_mask_rect = None
        self._last_exp_mask = None
        self._hover_open_grace_until = 0.0
        self._target_exp_h = self.EXPANDED_H

        self.active_island_mode = 0  # 0=Music, 1=Clipboard, 2=Quick Controls, 3=Settings
        self._last_main_mode = 0
        self._latest_update_info = None
        self._update_checker = None
        self._update_downloader = None
        self._outside_since = None
        self._programmatic_open_until = 0.0
        self.is_pinned = False
        self.last_ac_status = None
        self._hud_ready_at = time.time() + 1.2
        self._last_hud_vol = None
        self._last_hud_muted = None
        self._last_hud_bright = None
        self._last_power_poll_ts = 0.0
        self._mic_apps = []
        self._cam_apps = []
        self.has_active_media = False
        self._last_song_title = ""
        self._cur_artist = ""
        self._lyrics_enabled = False
        self._synced_lyrics = []
        self._plain_lyric = ""
        self._last_lyric_key = None
        self._cur_lyric_text = ""
        self._tl_anchor_pos = 0.0
        self._tl_anchor_ts = time.time()
        self._tl_dur = 0.0
        self._seek_hold_until = 0.0
        self._dwm_blur_applied = False

        # Diagonal circular song-change wave state (top-left -> down-right, 144Hz smooth)
        self._song_wave_active = False
        self._song_wave_start = 0.0
        self._song_wave_duration = 1.65
        self._song_wave_timer = QTimer(self)
        self._song_wave_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._song_wave_timer.timeout.connect(self._tick_song_wave)

        # Adaptive album-art & user-theme ambient glow state
        self._album_glow_c1 = QColor(_DEFAULT_GLOW_PRIMARY)
        self._album_glow_c2 = QColor(_DEFAULT_GLOW_SECONDARY)
        self._glow_c1 = QColor(_DEFAULT_GLOW_PRIMARY)
        self._glow_c2 = QColor(_DEFAULT_GLOW_SECONDARY)
        self._target_glow_c1 = QColor(_DEFAULT_GLOW_PRIMARY)
        self._target_glow_c2 = QColor(_DEFAULT_GLOW_SECONDARY)
        self._glow_lerp_active = False

        # Load persisted user customization settings
        self._load_pref_flags()

        # Services
        self.audio = AudioController()
        self.display = DisplayController()
        self.network = NetworkController()
        self.clipboard_svc = ClipboardService()
        self.timer_ctrl = FocusTimerController(self)
        self.telemetry = SystemTelemetryWorker(self)

        # Setup Window Properties
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAcceptDrops(True)

        # Build UI
        self.setup_ui()
        self._sync_collapsed_modules(animate=False)
        self._apply_theme_target(immediate=True)
        self.apply_centering(self.COLLAPSED_W, self.COLLAPSED_H)

        # Baseline hardware state so startup initialization does not pop a false HUD
        self._last_hud_vol = self.audio.get_volume()
        self._last_hud_muted = self.audio.get_mute()
        self._last_hud_bright = self.display.get_brightness()

        # Service Connections
        self.clipboard_svc.item_added.connect(self.on_clipboard_item_added)
        self.timer_ctrl.ticked.connect(self._on_timer_ticked)
        self.timer_ctrl.finished.connect(self._on_timer_finished)
        self.telemetry.power_updated.connect(lambda p, pct, rem: self._on_telemetry_power(p, pct, rem, initial=False))
        self.telemetry.metrics_updated.connect(self._on_telemetry_metrics)
        self.audio.volume_changed.connect(self.on_system_volume_changed)
        self.audio.audio_hub_updated.connect(self.on_audio_hub_updated)
        self.audio.lyrics_updated.connect(self.on_lyrics_updated)
        self.display.brightness_changed.connect(self.on_system_brightness_changed)
        self.network.status_updated.connect(self.on_network_status_updated)
        self.network.refresh_async()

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

        self.hud_timer = QTimer(self)
        self.hud_timer.setSingleShot(True)
        self.hud_timer.timeout.connect(self._hide_hardware_hud)

        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self.update_system_stats)
        self.tick_timer.start(1000)

        # Display-matched 144Hz visual loop (dt-normalized curves & cursor physics)
        self._last_wave_ts = time.perf_counter()
        self.wave_timer = QTimer(self)
        self.wave_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.wave_timer.timeout.connect(self.animate_waveform)
        self.wave_timer.start(detect_display_frame_ms(self))

        self.media_poll_timer = QTimer(self)
        self.media_poll_timer.timeout.connect(self.poll_media_session)
        self.media_poll_timer.start(900)

        # Initial data sync & start background telemetry monitor
        self._on_telemetry_power(*SystemPower.get_detailed_status(), initial=True)
        self.telemetry.start()
        self.update_system_stats(initial=True)
        self.poll_media_session()
        if db.get_setting("auto_update_check", "1") == "1":
            QTimer.singleShot(3500, lambda: self.check_for_updates(silent=True))

    # --- Geometry Property for Continuous Centering Animation ---
    def get_notch_size(self):
        return self._current_size

    def _load_pref_flags(self, settings=None):
        s = settings if settings is not None else db.get_all_settings()
        self._theme_preset = s.get("theme_preset", "auto")
        try:
            self._glow_intensity = max(0, min(150, int(s.get("glow_intensity", "100")))) / 100.0
        except ValueError:
            self._glow_intensity = 1.0
        try:
            self._monitor_index = max(0, int(s.get("monitor_index", "0")))
        except ValueError:
            self._monitor_index = 0
        try:
            self._top_offset_px = max(0, min(24, int(s.get("top_offset_px", "0"))))
        except ValueError:
            self._top_offset_px = 0
        self._open_on_hover = s.get("open_on_hover", "1") == "1"
        self._hud_popups_enabled = s.get("hud_popups_enabled", "1") == "1"
        self._clock_24h = s.get("clock_24h", "1") == "1"
        try:
            self._auto_collapse_ms = max(120, min(5000, int(s.get("auto_collapse_ms", "180"))))
        except ValueError:
            self._auto_collapse_ms = 180
        self._pill_vis = {
            "battery": s.get("pill_show_battery", "1") == "1",
            "face": s.get("pill_show_face", "1") == "1",
            "wave": s.get("pill_show_wave", "1") == "1",
            "clock": s.get("pill_show_clock", "1") == "1",
            "privacy": s.get("pill_show_privacy", "1") == "1",
        }
        if not any(self._pill_vis[k] for k in ("battery", "face", "wave", "clock", "privacy")):
            self._pill_vis["battery"] = True

    def _target_screen(self):
        screens = QApplication.screens()
        if screens and 0 <= getattr(self, "_monitor_index", 0) < len(screens):
            return screens[self._monitor_index]
        return QApplication.primaryScreen()

    def _cache_screen_geometry(self):
        screen = self._target_screen()
        if screen:
            geo = screen.geometry()
            self._screen_x = geo.x()
            self._screen_w = geo.width()
            self._screen_y = geo.y()
        else:
            self._screen_x = 0
            self._screen_w = 1920
            self._screen_y = 0

    def showEvent(self, event):
        super().showEvent(event)

    def trigger_song_change_wave(self):
        self._song_wave_active = True
        self._song_wave_start = time.perf_counter()
        if not self._song_wave_timer.isActive():
            self._song_wave_timer.start(detect_display_frame_ms(self))
        self.update()

    def _tick_song_wave(self):
        if (time.perf_counter() - self._song_wave_start) >= self._song_wave_duration:
            self._song_wave_active = False
            self._song_wave_timer.stop()
        self.update()

    def apply_centering(self, w=None, h=None):
        """Centers the fixed static transparent canvas at top-center of selected display."""
        self._cache_screen_geometry()
        x = self._screen_x + (self._screen_w - self.CANVAS_W) // 2
        y = self._screen_y + getattr(self, "_top_offset_px", 0)
        self.setGeometry(x, y, self.CANVAS_W, self.CANVAS_H)

    def _set_pill_mask(self, pill_w, pill_h):
        mx = (self.CANVAS_W - int(pill_w)) // 2 - 4
        key = (mx, int(pill_w) + 8, int(pill_h) + 6)
        if key != getattr(self, "_last_mask_rect", None):
            self._last_mask_rect = key
            self.setMask(QRegion(key[0], 0, key[1], key[2], QRegion.RegionType.Rectangle))

    def _collapsed_target_size(self):
        vis = getattr(self, "_pill_vis", {"battery": True, "face": True, "wave": True, "clock": True, "privacy": True})
        show_priv = vis.get("privacy", True)
        n_dots = (int(bool(self._cam_apps)) + int(bool(self._mic_apps))) if show_priv else 0
        extra_w = 18 if n_dots == 1 else (28 if n_dots >= 2 else 0)
        clock_w = 36 if getattr(self, "_clock_24h", True) else 44
        if hasattr(self, "c_timer_badge") and self.c_timer_badge.isVisible():
            extra_w += 6 + self.c_timer_badge.width()

        if all(vis.get(k, True) for k in ("battery", "face", "wave", "clock")):
            base_full = self.COLLAPSED_W + max(0, clock_w - 36)
            return base_full + extra_w, self.COLLAPSED_H

        widths = [w for flag, w in (
            (vis.get("battery", True), 68),
            (vis.get("face", True), 24),
            (vis.get("wave", True), 36),
            (vis.get("clock", True), clock_w),
        ) if flag]
        if not widths:
            base_w = 68 if extra_w else 72
        else:
            n = len(widths)
            n_div = max(0, n - 1)
            n_gaps = max(0, n + n_div - 1)
            base_w = max(72, 22 + sum(widths) + n_div + n_gaps * 6)
        return base_w + extra_w, self.COLLAPSED_H

    def _apply_morph_frame(self, w_f, h_f, r_f):
        self._cur_w_f = float(w_f)
        self._cur_h_f = float(h_f)
        self._cur_r_f = float(r_f)
        self._current_radius = float(r_f)
        w_int = max(1, int(round(self._cur_w_f)))
        h_int = max(1, int(round(self._cur_h_f)))
        self._current_size = QSize(w_int, h_int)

        cw, _ = self._collapsed_target_size()
        clip_x = max(0, (self.EXPANDED_W - w_int) // 2)
        clip_w = max(1, min(self.EXPANDED_W, w_int))

        # Smooth liquid-curtain content handoff with cached mask diffing
        if self.current_state == self.STATE_EXPANDED:
            self.hud_view.hide()
            total_delta = float(self.EXPANDED_W - cw)
            progress = max(0.0, min(1.0, (self._cur_w_f - cw) / total_delta)) if total_delta > 0 else 1.0
            if progress >= 0.25:
                if self.collapsed_view.isVisible():
                    self.collapsed_view.hide()
                mkey = (clip_x, clip_w, h_int)
                if mkey != self._last_exp_mask:
                    self._last_exp_mask = mkey
                    self.expanded_view.setMask(QRegion(clip_x, 0, clip_w, h_int))
                if not self.expanded_view.isVisible():
                    self.expanded_view.show()
            else:
                if self.expanded_view.isVisible():
                    self.expanded_view.hide()
                if not self.collapsed_view.isVisible():
                    self.collapsed_view.show()
        elif self.current_state == self.STATE_HUD:
            self.expanded_view.hide()
            switch_w = min(self.HUD_W - 14, cw + 24)
            if self._cur_w_f >= switch_w:
                if self.collapsed_view.isVisible():
                    self.collapsed_view.hide()
                if not self.hud_view.isVisible():
                    self.hud_view.show()
            else:
                if self.hud_view.isVisible():
                    self.hud_view.hide()
        else:
            if self._cur_w_f < self.HUD_W - 22 and self.hud_view.isVisible():
                self.hud_view.hide()
            if self._cur_w_f > cw + 55 and self.expanded_view.isVisible():
                mkey = (clip_x, clip_w, h_int)
                if mkey != self._last_exp_mask:
                    self._last_exp_mask = mkey
                    self.expanded_view.setMask(QRegion(clip_x, 0, clip_w, h_int))
            else:
                if self.expanded_view.isVisible():
                    self.expanded_view.hide()
                if not self.collapsed_view.isVisible():
                    self.collapsed_view.show()

        self.update()

    def set_notch_size(self, size):
        dw = float(self._anim_end_w - self._anim_start_w)
        dh = float(self._anim_end_h - self._anim_start_h)
        w, h = float(size.width()), float(size.height())
        if abs(dw) >= abs(dh) and abs(dw) > 0.5:
            frac = max(0.0, min(1.0, (w - self._anim_start_w) / dw))
        elif abs(dh) > 0.5:
            frac = max(0.0, min(1.0, (h - self._anim_start_h) / dh))
        else:
            frac = 1.0
        r_f = self._anim_start_radius + frac * (self._target_radius - self._anim_start_radius)
        self._apply_morph_frame(w, h, r_f)

    notch_size = pyqtProperty(QSize, get_notch_size, set_notch_size)

    def setup_ui(self):
        # 1. Collapsed View (centered inside fixed static canvas)
        self.setup_collapsed_view()
        self.collapsed_view.setParent(self)
        self.collapsed_view.setFixedSize(self.COLLAPSED_W, self.COLLAPSED_H)
        self.collapsed_view.move((self.CANVAS_W - self.COLLAPSED_W) // 2, 0)

        # 2. Temporary Hardware HUD Overlay (centered inside fixed static canvas)
        self.hud_view = AppleHardwareHudWidget(self)
        self.hud_view.setFixedSize(self.HUD_W, self.HUD_H)
        self.hud_view.move((self.CANVAS_W - self.HUD_W) // 2, 0)
        self.hud_view.hide()

        # 3. Expanded View (centered inside fixed static canvas)
        self.setup_expanded_view()
        self.expanded_view.setParent(self)
        self.expanded_view.setFixedSize(self.EXPANDED_W, self.EXPANDED_H)
        self.expanded_view.move((self.CANVAS_W - self.EXPANDED_W) // 2, 0)

        self.collapsed_view.show()
        self.expanded_view.hide()
        self._set_pill_mask(self.COLLAPSED_W, self.COLLAPSED_H)

    def resizeEvent(self, event):
        super().resizeEvent(event)

    # ==========================================
    # 1. COLLAPSED VIEW (Apple Pill with Vector Graphics)
    # ==========================================
    def setup_collapsed_view(self):
        self.collapsed_view = QWidget()
        layout = QHBoxLayout(self.collapsed_view)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(6)

        # Left: White Battery % + Green Capsule + Lightning Bolt
        self.c_battery_widget = AppleBatteryWidget(show_bolt=True)
        layout.addWidget(self.c_battery_widget)

        self._c_div_1 = ApplePillDivider(13)
        layout.addWidget(self._c_div_1)

        # Center: Ringed Animated Living Face Companion
        self.c_face_widget = AppleFaceCompanionWidget(size=24, show_ring=True)
        layout.addWidget(self.c_face_widget)

        self._c_div_2 = ApplePillDivider(13)
        layout.addWidget(self._c_div_2)

        # Right-Center: Cyan-to-Purple Dual-Burst Sound Wave
        self.c_wave_widget = AppleWaveformWidget(gradient_mode=True)
        layout.addWidget(self.c_wave_widget)

        self._c_div_3 = ApplePillDivider(13)
        layout.addWidget(self._c_div_3)

        # Far Right: Crisp White Vector Clock + Dynamic Privacy LED Indicator + Live Timer Badge
        self.c_clock_widget = AppleClockWidget()
        self.c_clock_widget.setFixedSize(36, 16)
        layout.addWidget(self.c_clock_widget)

        self.c_privacy_widget = ApplePrivacyLedWidget()
        layout.addWidget(self.c_privacy_widget)

        self.c_timer_badge = AppleCollapsedTimerBadge()
        layout.addWidget(self.c_timer_badge)

    def _sync_collapsed_modules(self, animate=True):
        vis = getattr(self, "_pill_vis", {})
        b_vis = vis.get("battery", True)
        f_vis = vis.get("face", True)
        w_vis = vis.get("wave", True)
        c_vis = vis.get("clock", True)
        p_vis = vis.get("privacy", True)

        self.c_battery_widget.setVisible(b_vis)
        self.c_face_widget.setVisible(f_vis)
        self.c_wave_widget.setVisible(w_vis)
        clock_w = 36 if getattr(self, "_clock_24h", True) else 44
        self.c_clock_widget.setFixedSize(clock_w, 16)
        self.c_clock_widget.setVisible(c_vis)

        self._c_div_1.setVisible(b_vis and (f_vis or w_vis or c_vis))
        self._c_div_2.setVisible(f_vis and (w_vis or c_vis))
        self._c_div_3.setVisible(w_vis and c_vis)

        self.c_privacy_widget.set_status(
            self._mic_apps if p_vis else [],
            self._cam_apps if p_vis else [],
        )
        cw, ch = self._collapsed_target_size()
        self.collapsed_view.setFixedSize(cw, ch)
        if self.collapsed_view.layout() is not None:
            self.collapsed_view.layout().activate()
        self.collapsed_view.move((self.CANVAS_W - cw) // 2, 0)
        if self.current_state == self.STATE_COLLAPSED:
            if animate and (cw, ch) != (self._current_size.width(), self._current_size.height()):
                self.transition_to(cw, ch, self.COLLAPSED_RADIUS, self.STATE_COLLAPSED, 0)
            else:
                self._cur_w_f = float(cw)
                self._cur_h_f = float(ch)
                self._cur_r_f = float(self.COLLAPSED_RADIUS)
                self._current_radius = float(self.COLLAPSED_RADIUS)
                self._current_size = QSize(cw, ch)
                self._set_pill_mask(cw, ch)
                self.update()

    def _on_timer_ticked(self, _running, show_badge, mode, time_txt, progress, _sub):
        if not hasattr(self, "c_timer_badge"):
            return
        prev_w = self.c_timer_badge.width()
        vis_changed = self.c_timer_badge.set_timer_visual(show_badge, mode, time_txt, progress)
        if vis_changed or (show_badge and self.c_timer_badge.width() != prev_w):
            cw, ch = self._collapsed_target_size()
            self.collapsed_view.setFixedSize(cw, ch)
            self.collapsed_view.move((self.CANVAS_W - cw) // 2, 0)
            if self.current_state == self.STATE_COLLAPSED:
                self.transition_to(cw, ch, self.COLLAPSED_RADIUS, self.STATE_COLLAPSED, 0)

    def _on_timer_finished(self, finished_mode):
        for fw in (getattr(self, "c_face_widget", None), getattr(self, "exp_face_widget", None)):
            if fw is not None:
                fw.trigger_delight()
        self.expand_to_notch(by_hover=False)
        self.switch_island_mode(5)

    def _apply_theme_target(self, immediate=False):
        c1, c2 = get_theme_qcolors(
            getattr(self, "_theme_preset", "auto"),
            getattr(self, "_album_glow_c1", _DEFAULT_GLOW_PRIMARY),
            getattr(self, "_album_glow_c2", _DEFAULT_GLOW_SECONDARY),
        )
        self._target_glow_c1 = QColor(c1)
        self._target_glow_c2 = QColor(c2)
        if immediate:
            self._glow_c1 = QColor(c1)
            self._glow_c2 = QColor(c2)
            self._glow_lerp_active = False
            self._apply_ambient_glow_colors(self._glow_c1, self._glow_c2)
        else:
            self._glow_lerp_active = True

    def set_live_glow_intensity(self, pct):
        """Updates notch glow brightness live at 60 FPS with zero SQLite disk I/O."""
        self._glow_intensity = max(0, min(150, int(pct))) / 100.0
        self.update()

    def set_live_top_offset(self, px):
        """Updates notch vertical top gap live at 60 FPS with zero SQLite disk I/O."""
        self._top_offset_px = max(0, min(24, int(px)))
        self.apply_centering(self.COLLAPSED_W, self.COLLAPSED_H)

    def apply_user_preferences(self, settings=None):
        """Reloads persisted customization settings and applies them live without restarting."""
        prev_mon = getattr(self, "_monitor_index", 0)
        prev_off = getattr(self, "_top_offset_px", 0)
        prev_vis = dict(getattr(self, "_pill_vis", {}))
        prev_24h = getattr(self, "_clock_24h", True)
        prev_theme = getattr(self, "_theme_preset", "auto")

        self._load_pref_flags(settings=settings)

        if self._monitor_index != prev_mon or self._top_offset_px != prev_off:
            self.apply_centering(self.COLLAPSED_W, self.COLLAPSED_H)
        if self._pill_vis != prev_vis or self._clock_24h != prev_24h:
            self._sync_collapsed_modules(animate=True)
        if self._theme_preset != prev_theme:
            self._apply_theme_target(immediate=False)
        if hasattr(self, "timer_ctrl"):
            self.timer_ctrl.reload_idle_presets()
        self.update_system_stats(initial=True)
        if self.active_island_mode == 3 and hasattr(self, "s_startup_btn"):
            self._refresh_settings_labels()
        self.update()

    def update_hotkey(self, hotkey_str):
        ok = self.hotkey_svc.register_hotkey(hotkey_str)
        if ok:
            db.set_setting("hotkey", self.hotkey_svc.current_hotkey)
        return ok

    # ==========================================
    # 2. EXPANDED VIEW (Sleek Apple Dynamic Island)
    # ==========================================
    def setup_expanded_view(self):
        self.expanded_view = QWidget()
        exp_layout = QVBoxLayout(self.expanded_view)
        exp_layout.setContentsMargins(8, 4, 8, 6)
        exp_layout.setSpacing(4)

        # Top Mini Toolbar: Apple-style mode chips & controls
        top_bar = QHBoxLayout()
        top_bar.setSpacing(2)

        self.mode_chips = []
        chips_meta = [
            ("music", "Music", 68, 0, "Music Player & Synced Lyrics"),
            ("clips", "Clips", 58, 1, "Clipboard History & Screenshots"),
            ("controls", "Controls", 76, 2, "Quick Toggles, Brightness & Volume"),
            ("audio", "", 25, 4, "Audio Outputs & Per-App Volume Mixer"),
            ("timer", "", 25, 5, "Focus / Break Timer & Stopwatch"),
            ("shelf", "", 25, 6, "File Drop Shelf (Drag & Drop Tray)"),
        ]
        for icon_type, label, width_px, idx, tip in chips_meta:
            btn = AppleChipButton(icon_type, label)
            btn.setFixedWidth(width_px)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda checked, i=idx: self.switch_island_mode(i))
            top_bar.addWidget(btn)
            self.mode_chips.append((idx, btn))

        top_bar.addStretch()

        top_bar.addWidget(ApplePillDivider(13))

        # Living Face Companion in Expanded View (smile)
        self.exp_face_widget = AppleFaceCompanionWidget(size=22, show_ring=True)
        top_bar.addWidget(self.exp_face_widget)

        top_bar.addStretch()

        # Vector Settings Gear Icon between Smile & Battery %
        self.settings_btn = AppleIconButton("settings", size=18, bg_color=QColor(24, 30, 48), fg_color=QColor(212, 212, 216))
        self.settings_btn.setToolTip("Settings & Auto-Update")
        self.settings_btn.clicked.connect(self.toggle_settings_mode)
        top_bar.addWidget(self.settings_btn)

        self.exp_privacy_widget = ApplePrivacyLedWidget()
        top_bar.addWidget(self.exp_privacy_widget)

        top_bar.addStretch()

        # Vector mini battery for expanded view (white text + bolt)
        self.exp_battery_widget = AppleBatteryWidget(show_bolt=True)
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
        self.setup_clipboard_island()
        self.setup_controls_island()
        self.setup_settings_island()
        self.setup_audio_island()

        self.timer_island = AppleTimerIslandWidget(self.timer_ctrl)
        self.island_stack.addWidget(self.timer_island)

        self.drop_shelf = AppleDropShelfWidget()
        self.island_stack.addWidget(self.drop_shelf)

        self.switch_island_mode(0)

    def toggle_settings_mode(self):
        if self.active_island_mode == 3:
            self.switch_island_mode(getattr(self, "_last_main_mode", 0))
        else:
            self.switch_island_mode(3)

    def _expanded_target_heights(self, mode_idx=None):
        m = self.active_island_mode if mode_idx is None else mode_idx
        if m in (1, 2, 3, 4, 5, 6):
            return self.EXPANDED_CONTROLS_H, 130
        if m == 0 and getattr(self, "_lyrics_enabled", False):
            return self.EXPANDED_LYRICS_H, 78
        return self.EXPANDED_H, 50

    def switch_island_mode(self, mode_idx):
        if mode_idx != 3:
            self._last_main_mode = mode_idx
        self.active_island_mode = mode_idx
        self.island_stack.setCurrentIndex(mode_idx)
        for chip_idx, chip in self.mode_chips:
            chip.set_active(chip_idx == mode_idx)
        if hasattr(self, "settings_btn"):
            self.settings_btn.set_active(mode_idx == 3)

        target_h, stack_h = self._expanded_target_heights(mode_idx)
        self._target_exp_h = target_h
        self._target_stack_h = stack_h
        if target_h >= self.expanded_view.height():
            self.island_stack.setFixedHeight(stack_h)
            self.expanded_view.setFixedSize(self.EXPANDED_W, target_h)
        if self.current_state == self.STATE_EXPANDED and self._current_size.height() != target_h:
            self.transition_to(
                self.EXPANDED_W, target_h, self.EXPANDED_RADIUS,
                self.STATE_EXPANDED, 1
            )
        elif self.current_state != self.STATE_EXPANDED:
            self.island_stack.setFixedHeight(stack_h)
            self.expanded_view.setFixedSize(self.EXPANDED_W, target_h)

        if mode_idx == 1 and hasattr(self, "clip_list_layout"):
            self.update_clipboard_island_view()
        elif mode_idx == 4 and hasattr(self, "audio_apps_layout"):
            self.audio.refresh_audio_hub_async()
        elif mode_idx == 2:
            vol = self.audio.get_volume()
            if not self.c_vol_slider.isSliderDown():
                self.c_vol_slider.blockSignals(True)
                self.c_vol_slider.setValue(vol)
                self.c_vol_slider.blockSignals(False)

            b_val = self.display.get_brightness()
            if b_val is not None:
                if not self.c_bright_slider.isSliderDown():
                    self.c_bright_slider.blockSignals(True)
                    self.c_bright_slider.setValue(b_val)
                    self.c_bright_slider.blockSignals(False)

            self.network.refresh_async()
        elif mode_idx == 3 and hasattr(self, "s_startup_btn"):
            self._refresh_settings_labels()

    # ==========================================
    # ISLAND MODE 0: APPLE MUSIC DYNAMIC ISLAND
    # ==========================================
    def setup_music_island(self):
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(4)

        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # Left: High-def Apple Music Album Artwork Card
        self.m_album_art = AppleAlbumArtWidget()
        self.m_album_art.palette_changed.connect(self._on_album_palette_changed)
        layout.addWidget(self.m_album_art)

        # Center: Track & Artist + Bluetooth Headphone Battery Badge
        info = QVBoxLayout()
        info.setSpacing(1)
        self.m_title = AppleVectorLabel("No active media session", font_size=13, font_weight=QFont.Weight.Bold, color=QColor(255, 255, 255))
        info.addWidget(self.m_title)

        artist_row = QHBoxLayout()
        artist_row.setSpacing(6)
        self.m_artist = AppleVectorLabel("Start playback on Spotify, YouTube, or Browser", font_size=11, font_weight=QFont.Weight.DemiBold, color=QColor(228, 228, 231))
        artist_row.addWidget(self.m_artist, stretch=1)

        self.m_bt_badge = QLabel("")
        self.m_bt_badge.setFixedHeight(15)
        self.m_bt_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.m_bt_badge.setStyleSheet("""
            QLabel {
                background: rgba(16, 185, 129, 65); color: #A7F3D0;
                border: 1px solid rgba(52, 211, 153, 125); border-radius: 7px;
                font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 9px; font-weight: 700; padding: 0 5px;
            }
        """)
        self.m_bt_badge.hide()
        artist_row.addWidget(self.m_bt_badge)
        info.addLayout(artist_row)

        # Bottom Row: Cyan-to-Purple Waveform + Live Glowing Progress Seek Bar & Time
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)

        self.m_wave_widget = AppleWaveformWidget(gradient_mode=True)
        bottom_row.addWidget(self.m_wave_widget)

        self.m_progress_widget = AppleTrackProgressWidget()
        self.m_progress_widget.seekRequested.connect(self.on_track_seek_requested)
        bottom_row.addWidget(self.m_progress_widget, stretch=1)
        info.addLayout(bottom_row)
        layout.addLayout(info, stretch=1)

        # Right: High-def Vector Playback Controls + Lyrics Peek Toggle
        controls = QHBoxLayout()
        controls.setSpacing(5)

        prev_btn = AppleIconButton("prev", size=26, bg_color=QColor(32, 34, 42), fg_color=QColor(228, 228, 231))
        prev_btn.clicked.connect(self.on_prev_track_clicked)
        controls.addWidget(prev_btn)

        self.play_btn = AppleIconButton("play", size=34, bg_color=QColor(12, 18, 32), fg_color=QColor(255, 255, 255), glow_ring=True)
        self.play_btn.clicked.connect(self.on_play_pause_clicked)
        controls.addWidget(self.play_btn)

        next_btn = AppleIconButton("next", size=26, bg_color=QColor(32, 34, 42), fg_color=QColor(228, 228, 231))
        next_btn.clicked.connect(self.on_next_track_clicked)
        controls.addWidget(next_btn)

        self.lyrics_btn = AppleIconButton("lyrics", size=22, bg_color=QColor(28, 34, 52), fg_color=QColor(212, 212, 216))
        self.lyrics_btn.setToolTip("Toggle Synced Lyrics Peek")
        self.lyrics_btn.clicked.connect(self.toggle_lyrics_peek)
        controls.addWidget(self.lyrics_btn)

        layout.addLayout(controls)
        root.addLayout(layout)

        # Expandable Synced Lyrics Strip (hidden unless toggled on)
        self.m_lyrics_bar = QLabel("♪ Waiting for playback...")
        self.m_lyrics_bar.setFixedHeight(22)
        self.m_lyrics_bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.m_lyrics_bar.setStyleSheet("""
            QLabel {
                background: rgba(14, 26, 52, 175); color: #E0F2FE;
                border: 1px solid rgba(56, 189, 248, 80); border-radius: 9px;
                font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; font-size: 10.5px; font-weight: 700; padding: 0 8px;
            }
        """)
        self.m_lyrics_bar.hide()
        root.addWidget(self.m_lyrics_bar)
        root.addStretch()

        self.island_stack.addWidget(page)

    def toggle_lyrics_peek(self):
        self._lyrics_enabled = not self._lyrics_enabled
        self.lyrics_btn.set_active(self._lyrics_enabled)
        self.m_lyrics_bar.setVisible(self._lyrics_enabled)

        target_h, stack_h = self._expanded_target_heights(0)
        if self.active_island_mode == 0:
            self._target_exp_h = target_h
            self._target_stack_h = stack_h
            if target_h >= self.expanded_view.height() or self.current_state != self.STATE_EXPANDED:
                self.island_stack.setFixedHeight(stack_h)
                self.expanded_view.setFixedSize(self.EXPANDED_W, target_h)
            if self.current_state == self.STATE_EXPANDED:
                self.transition_to(
                    self.EXPANDED_W, target_h, self.EXPANDED_RADIUS,
                    self.STATE_EXPANDED, 1
                )

        if self._lyrics_enabled:
            if self.has_active_media and self._last_song_title:
                key = (self._last_song_title, self._cur_artist)
                if key != self._last_lyric_key:
                    self._set_lyric_display("♪ Fetching synced lyrics...")
                    self.audio.fetch_lyrics_async(self._last_song_title, self._cur_artist, getattr(self, "_tl_dur", 0.0))
                else:
                    self._sync_live_lyric_line()
            else:
                self._set_lyric_display("♪ Play a song to see synced lyrics")

    def _set_lyric_display(self, text):
        clean = (text or "").strip() or "♪"
        if len(clean) > 64:
            clean = clean[:61] + "..."
        if clean != self._cur_lyric_text:
            self._cur_lyric_text = clean
            self.m_lyrics_bar.setText(clean)

    def on_lyrics_updated(self, title, artist, synced_lines, plain_snippet):
        if title != self._last_song_title:
            return
        self._last_lyric_key = (title, artist)
        self._synced_lyrics = list(synced_lines or [])
        self._plain_lyric = plain_snippet or ""
        if self._lyrics_enabled:
            self._sync_live_lyric_line()

    def _sync_live_lyric_line(self):
        if not self.has_active_media:
            self._set_lyric_display("♪ Play a song to see synced lyrics")
            return
        if self._synced_lyrics:
            t_pos = self._current_timeline_pos() + 0.15
            active_line = self._synced_lyrics[0][1]
            for ts, line in self._synced_lyrics:
                if ts <= t_pos:
                    active_line = line
                else:
                    break
            self._set_lyric_display(f"♪ {active_line}" if active_line != "♪" else "♪ • • •")
        elif self._plain_lyric:
            self._set_lyric_display(f"♪ {self._plain_lyric}")
        else:
            self._set_lyric_display("♪ No synced lyrics found for this track")

    def on_prev_track_clicked(self):
        self.audio.prev_track()
        self.trigger_song_change_wave()
        QTimer.singleShot(180, self.poll_media_session)
        QTimer.singleShot(450, self.poll_media_session)
        QTimer.singleShot(800, self.poll_media_session)

    def on_next_track_clicked(self):
        self.audio.next_track()
        self.trigger_song_change_wave()
        QTimer.singleShot(180, self.poll_media_session)
        QTimer.singleShot(450, self.poll_media_session)
        QTimer.singleShot(800, self.poll_media_session)

    def on_play_pause_clicked(self):
        self.audio.play_pause()
        new_icon = "pause" if self.play_btn.icon_type == "play" else "play"
        self.play_btn.set_icon_type(new_icon)
        QTimer.singleShot(250, self.poll_media_session)

    def _current_timeline_pos(self):
        if not getattr(self, "has_active_media", False):
            return 0.0
        dur = getattr(self, "_tl_dur", 0.0)
        if getattr(self, "media_status", "None") == "Playing":
            elapsed = max(0.0, time.time() - getattr(self, "_tl_anchor_ts", time.time()))
            pos = getattr(self, "_tl_anchor_pos", 0.0) + elapsed
        else:
            pos = getattr(self, "_tl_anchor_pos", 0.0)
        return max(0.0, min(dur, pos)) if dur > 0.0 else max(0.0, pos)

    def on_track_seek_requested(self, target_sec):
        target_f = float(max(0, int(target_sec)))
        self._tl_anchor_pos = target_f
        self._tl_anchor_ts = time.time()
        self._seek_hold_until = time.time() + 1.4
        self.media_worker.seek_to(int(round(target_f)))
        if self._lyrics_enabled:
            self._sync_live_lyric_line()

    # ==========================================
    # ISLAND MODE 1: SMARTER CLIPS ISLAND
    # ==========================================
    def _activate_clip_search(self, event):
        win = self.window()
        if win is not None:
            win.activateWindow()
            win.raise_()
        QLineEdit.mousePressEvent(self.clip_search_input, event)

    def _style_clip_filter_btn(self, btn, active):
        if active:
            btn.setStyleSheet("""
                QPushButton {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #0EA5E9);
                    color: #FFFFFF; border: 1px solid rgba(186, 230, 253, 215); border-radius: 10px;
                    font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 9.5px; font-weight: 700;
                    padding: 0 6px;
                }
            """)
        else:
            btn.setStyleSheet("""
                QPushButton {
                    background: rgba(24, 38, 66, 175); color: #CBD5E1;
                    border: 1px solid rgba(56, 189, 248, 65); border-radius: 10px;
                    font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 9.5px; font-weight: 600;
                    padding: 0 6px;
                }
                QPushButton:hover { background: rgba(38, 64, 110, 210); color: #FFFFFF; border-color: rgba(186, 230, 253, 155); }
            """)

    def _set_clip_filter(self, filter_type):
        self.clip_filter_type = filter_type
        for key, btn in self.clip_filter_btns.items():
            self._style_clip_filter_btn(btn, key == filter_type)
        self.update_clipboard_island_view()

    def setup_clipboard_island(self):
        self.clip_filter_type = "all"
        self.clip_filter_btns = {}

        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(4)

        # Top Search + Type Filter Pills + Clear Unpinned Row
        bar = QHBoxLayout()
        bar.setSpacing(4)

        self.clip_search_input = QLineEdit()
        self.clip_search_input.setPlaceholderText("Search clips...")
        self.clip_search_input.setClearButtonEnabled(True)
        self.clip_search_input.setFixedHeight(22)
        self.clip_search_input.mousePressEvent = self._activate_clip_search
        self.clip_search_input.setStyleSheet("""
            QLineEdit {
                background: rgba(16, 28, 52, 200); color: #F8FAFC;
                border: 1px solid rgba(56, 189, 248, 85); border-radius: 11px;
                font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10.5px; font-weight: 600;
                padding: 0 8px;
            }
            QLineEdit:focus { border: 1px solid #38BDF8; background: rgba(20, 36, 68, 225); }
        """)
        self.clip_search_input.textChanged.connect(lambda _t: self.update_clipboard_island_view())
        bar.addWidget(self.clip_search_input, stretch=1)

        for key, label, bw in (("all", "All", 28), ("text", "Text", 32), ("url", "URL", 30), ("code", "Code", 36), ("image", "Img", 30)):
            f_btn = QPushButton(label)
            f_btn.setFixedSize(bw, 21)
            f_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            f_btn.clicked.connect(lambda _c, k=key: self._set_clip_filter(k))
            self._style_clip_filter_btn(f_btn, key == self.clip_filter_type)
            self.clip_filter_btns[key] = f_btn
            bar.addWidget(f_btn)

        self.clip_quick_clear_btn = QPushButton("Clear")
        self.clip_quick_clear_btn.setFixedSize(38, 21)
        self.clip_quick_clear_btn.setToolTip("Clear unpinned clips (pinned items stay saved)")
        self.clip_quick_clear_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.clip_quick_clear_btn.setStyleSheet("""
            QPushButton {
                background: rgba(127, 29, 29, 110); color: #FECACA;
                border: 1px solid rgba(248, 113, 113, 95); border-radius: 10px;
                font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 9.5px; font-weight: 700;
            }
            QPushButton:hover { background: rgba(220, 38, 38, 185); color: #FFFFFF; }
        """)
        self.clip_quick_clear_btn.clicked.connect(self.on_clear_clips_clicked)
        bar.addWidget(self.clip_quick_clear_btn)
        root.addLayout(bar)

        # Scrollable Clips List (fits 3 compact cards cleanly inside 78px)
        self.clip_scroll = QScrollArea()
        self.clip_scroll.setWidgetResizable(True)
        self.clip_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.clip_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.clip_scroll.setFixedHeight(96)
        self.clip_scroll.setStyleSheet("""
            QScrollArea { background: transparent; border: none; }
            QScrollArea > QWidget > QWidget { background: transparent; }
            QScrollBar:vertical { background: transparent; width: 4px; margin: 1px 0; }
            QScrollBar::handle:vertical { background: rgba(125, 211, 252, 110); border-radius: 2px; min-height: 16px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
        """)

        self.clip_list_host = QWidget()
        self.clip_list_layout = QVBoxLayout(self.clip_list_host)
        self.clip_list_layout.setContentsMargins(0, 0, 2, 0)
        self.clip_list_layout.setSpacing(3)
        self.clip_scroll.setWidget(self.clip_list_host)
        self._clip_smooth_scroll = SmoothScrollController(self.clip_scroll)
        root.addWidget(self.clip_scroll)

        self.island_stack.addWidget(page)
        self.update_clipboard_island_view()

    @staticmethod
    def _build_rounded_thumb(img_path, tw=38, th=24):
        if not img_path or not os.path.exists(img_path):
            return None, ""
        src = QPixmap(img_path)
        if src.isNull():
            return None, ""
        dims = f"{src.width()}×{src.height()}"
        scaled = src.scaled(tw, th, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        out = QPixmap(tw, th)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, tw, th), 5.0, 5.0)
        p.setClipPath(clip)
        sx = (scaled.width() - tw) // 2
        sy = (scaled.height() - th) // 2
        p.drawPixmap(0, 0, scaled, sx, sy, tw, th)
        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 75), 0.9))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(0.45, 0.45, tw - 0.9, th - 0.9), 5.0, 5.0)
        p.end()
        return out, dims

    def _build_clip_row(self, item):
        item_id = item["id"]
        content = item["content"]
        ctype = (item.get("content_type") or "text").lower()
        is_pinned = bool(item.get("is_pinned", 0))
        is_img = (ctype == "image")

        thumb_px = None
        if is_img:
            thumb_px, dims = self._build_rounded_thumb(content)
            preview = f"Screenshot ({dims})" if dims else "Saved Image"
            tooltip_txt = f"{preview}\nClick to copy image back to clipboard"
        else:
            preview = " ".join(content.splitlines()).strip()
            if len(preview) > 46:
                preview = preview[:43] + "..."
            tooltip_txt = content[:500]

        row = QFrame()
        row.setFixedHeight(32 if is_img else 24)
        border_col = "rgba(251, 191, 36, 155)" if is_pinned else "rgba(56, 189, 248, 55)"
        bg_col = "rgba(32, 42, 68, 200)" if is_pinned else "rgba(18, 30, 54, 180)"
        row.setStyleSheet(f"""
            QFrame {{ background: {bg_col}; border: 1px solid {border_col}; border-radius: 9px; }}
            QFrame:hover {{ background: rgba(34, 56, 98, 220); border: 1px solid rgba(125, 211, 252, 165); }}
        """)

        rl = QHBoxLayout(row)
        rl.setContentsMargins(5, 0, 4, 0)
        rl.setSpacing(5)

        if thumb_px is not None:
            thumb_lbl = QLabel()
            thumb_lbl.setFixedSize(38, 24)
            thumb_lbl.setPixmap(thumb_px)
            thumb_lbl.setStyleSheet("background: transparent; border: none;")
            rl.addWidget(thumb_lbl)

        badge_styles = {
            "url": ("URL", "rgba(14, 165, 233, 75)", "#7DD3FC"),
            "code": ("CODE", "rgba(139, 92, 246, 80)", "#DDD6FE"),
            "image": ("IMG", "rgba(16, 185, 129, 80)", "#6EE7B7"),
            "text": ("TXT", "rgba(100, 116, 139, 75)", "#E2E8F0"),
        }
        b_txt, b_bg, b_fg = badge_styles.get(ctype, badge_styles["text"])
        badge = QLabel(b_txt)
        badge.setFixedSize(31, 15)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(f"background: {b_bg}; color: {b_fg}; border: none; border-radius: 6px; font-size: 8.5px; font-weight: 800;")
        rl.addWidget(badge)

        copy_btn = QPushButton(preview or "(empty)")
        copy_btn.setToolTip(tooltip_txt)
        copy_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        copy_btn.setStyleSheet("""
            QPushButton {
                background: transparent; border: none; color: #F8FAFC; text-align: left;
                font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10.5px; font-weight: 600; padding: 0 2px;
            }
            QPushButton:hover { color: #7DD3FC; }
        """)
        copy_btn.clicked.connect(lambda _c, txt=content, b=copy_btn, orig=preview, img=is_img: self._copy_clip_row(txt, b, orig, is_image=img))
        rl.addWidget(copy_btn, stretch=1)

        ago_lbl = QLabel(ClipboardService.format_time_ago(item["created_at"]).replace(" ago", ""))
        ago_lbl.setStyleSheet("background: transparent; border: none; color: #94A3B8; font-size: 9px; font-weight: 600;")
        rl.addWidget(ago_lbl)

        pin_btn = QPushButton("★" if is_pinned else "☆")
        pin_btn.setFixedSize(18, 18)
        pin_btn.setToolTip("Unpin clip" if is_pinned else "Pin clip to top")
        pin_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        pin_col = "#FBBF24" if is_pinned else "#94A3B8"
        pin_btn.setStyleSheet(f"""
            QPushButton {{ background: transparent; border: none; color: {pin_col}; font-size: 12px; font-weight: 700; padding: 0; }}
            QPushButton:hover {{ color: #FDE047; }}
        """)
        pin_btn.clicked.connect(lambda _c, cid=item_id: self._toggle_clip_pin(cid))
        rl.addWidget(pin_btn)

        del_btn = QPushButton("×")
        del_btn.setFixedSize(17, 17)
        del_btn.setToolTip("Delete clip")
        del_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        del_btn.setStyleSheet("""
            QPushButton { background: transparent; border: none; color: #94A3B8; font-size: 13px; font-weight: 700; padding: 0; }
            QPushButton:hover { color: #F87171; }
        """)
        del_btn.clicked.connect(lambda _c, cid=item_id: self._delete_clip_item(cid))
        rl.addWidget(del_btn)
        return row

    @staticmethod
    def _restore_btn_text(btn, text):
        try:
            btn.setText(text)
        except RuntimeError:
            pass

    def _copy_clip_row(self, text, btn, orig_preview, is_image=False):
        if is_image:
            ok = self.clipboard_svc.copy_image(text)
            btn.setText("Copied image!" if ok else "Image missing")
        else:
            self.clipboard_svc.copy_text(text)
            btn.setText("Copied to clipboard!")
        QTimer.singleShot(850, lambda b=btn, t=orig_preview: self._restore_btn_text(b, t))

    def _toggle_clip_pin(self, item_id):
        db.toggle_pin_clipboard(item_id)
        self.update_clipboard_island_view()

    def _delete_clip_item(self, item_id):
        db.delete_clipboard_item(item_id)
        self.update_clipboard_island_view()

    def update_clipboard_island_view(self):
        while self.clip_list_layout.count():
            child = self.clip_list_layout.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()

        query = self.clip_search_input.text().strip() if hasattr(self, "clip_search_input") else ""
        ctype = getattr(self, "clip_filter_type", "all")
        items = db.get_clipboard_items(search_query=query, content_type=ctype, limit=50)
        if items:
            for it in items:
                self.clip_list_layout.addWidget(self._build_clip_row(it))
        else:
            msg = "No matching clips found" if (query or ctype != "all") else "Clipboard empty — press Ctrl+C to capture"
            empty_lbl = QLabel(msg)
            empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_lbl.setFixedHeight(64)
            empty_lbl.setStyleSheet("color: #94A3B8; font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10.5px; font-weight: 600;")
            self.clip_list_layout.addWidget(empty_lbl)
        self.clip_list_layout.addStretch()

    def on_clipboard_item_added(self, item):
        self.update_clipboard_island_view()

    # ==========================================
    # ISLAND MODE 2: QUICK CONTROLS HUD (Control Center)
    # ==========================================
    def setup_controls_island(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(10)

        # Left: 2x2 Quick Toggles Grid (Wi-Fi, Bluetooth, Airplane Mode, Mobile Hotspot)
        toggles_col = QVBoxLayout()
        toggles_col.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        self.c_wifi_tile = AppleControlToggleTile("wifi", "Wi-Fi", "Checking...", active=True)
        self.c_wifi_tile.toggled_clicked.connect(self.on_toggle_wifi)
        self.c_wifi_tile.settings_clicked.connect(lambda: self.open_windows_settings("ms-settings:network-wifi"))
        row1.addWidget(self.c_wifi_tile, stretch=1)

        self.c_bt_tile = AppleControlToggleTile("bluetooth", "Bluetooth", "Checking...", active=True)
        self.c_bt_tile.toggled_clicked.connect(self.on_toggle_bluetooth)
        self.c_bt_tile.settings_clicked.connect(lambda: self.open_windows_settings("ms-settings:bluetooth"))
        row1.addWidget(self.c_bt_tile, stretch=1)
        toggles_col.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.c_airplane_tile = AppleControlToggleTile("airplane", "Airplane", "Off", active=False)
        self.c_airplane_tile.toggled_clicked.connect(self.on_toggle_airplane)
        self.c_airplane_tile.settings_clicked.connect(lambda: self.open_windows_settings("ms-settings:network-airplanemode"))
        row2.addWidget(self.c_airplane_tile, stretch=1)

        self.c_hotspot_tile = AppleControlToggleTile("hotspot", "Hotspot", "Off", active=False)
        self.c_hotspot_tile.toggled_clicked.connect(self.on_toggle_hotspot)
        self.c_hotspot_tile.settings_clicked.connect(lambda: self.open_windows_settings("ms-settings:network-mobilehotspot"))
        row2.addWidget(self.c_hotspot_tile, stretch=1)
        toggles_col.addLayout(row2)

        # Bottom Strip: Quick Tools (Snip, Lock, Night Light, DND) & Live Net Speed
        extras_row = QHBoxLayout()
        extras_row.setSpacing(5)

        extra_ss = """
            QPushButton {
                background: rgba(24, 38, 66, 195); color: #E2E8F0;
                border: 1px solid rgba(56, 189, 248, 80); border-radius: 10px;
                font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
                font-size: 9.5px; font-weight: 700; padding: 0 7px;
            }
            QPushButton:hover { background: rgba(38, 64, 110, 225); color: #FFFFFF; border-color: #BAE6FD; }
        """
        snip_btn = QPushButton("Snip")
        snip_btn.setFixedHeight(24)
        snip_btn.setToolTip("Launch Windows Screen Snip (Win+Shift+S)")
        snip_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        snip_btn.setStyleSheet(extra_ss)
        snip_btn.clicked.connect(QuickToolsController.launch_screen_snip)
        extras_row.addWidget(snip_btn)

        lock_btn = QPushButton("Lock")
        lock_btn.setFixedHeight(24)
        lock_btn.setToolTip("Lock Windows PC immediately")
        lock_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        lock_btn.setStyleSheet(extra_ss)
        lock_btn.clicked.connect(QuickToolsController.lock_workstation)
        extras_row.addWidget(lock_btn)

        self.c_night_btn = QPushButton("Night")
        self.c_night_btn.setFixedHeight(24)
        self.c_night_btn.setToolTip("Toggle Night Light warm display mode")
        self.c_night_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.c_night_btn.clicked.connect(self._on_toggle_night_light)
        extras_row.addWidget(self.c_night_btn)

        self.c_dnd_btn = QPushButton("DND")
        self.c_dnd_btn.setFixedHeight(24)
        self.c_dnd_btn.setToolTip("Toggle Do Not Disturb (silence notifications & HUD popups)")
        self.c_dnd_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.c_dnd_btn.clicked.connect(self._on_toggle_dnd)
        extras_row.addWidget(self.c_dnd_btn)

        self.c_net_lbl = QLabel("↑0K ↓0K")
        self.c_net_lbl.setFixedHeight(24)
        self.c_net_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.c_net_lbl.setToolTip("Live Network Upload / Download Speed")
        self.c_net_lbl.setStyleSheet("""
            background: rgba(15, 23, 42, 185); color: #7DD3FC;
            border: 1px solid rgba(56, 189, 248, 65); border-radius: 10px;
            font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
            font-size: 9px; font-weight: 700; padding: 0 7px;
        """)
        extras_row.addWidget(self.c_net_lbl, stretch=1)
        toggles_col.addLayout(extras_row)
        self._sync_quick_tools_state()

        layout.addLayout(toggles_col, stretch=1)

        # Right: Two Vertical Pill Sliders (Brightness & Volume)
        sliders_row = QHBoxLayout()
        sliders_row.setSpacing(8)

        b_val = self.display.get_brightness()
        self.c_bright_slider = AppleVerticalPillSlider(
            icon_type="sun",
            accent_color=QColor(251, 191, 36),
            initial=b_val if b_val is not None else 80
        )
        self.c_bright_slider.valueChanged.connect(self.on_brightness_changed)
        sliders_row.addWidget(self.c_bright_slider)

        self.c_vol_slider = AppleVerticalPillSlider(
            icon_type="speaker",
            accent_color=QColor(59, 130, 246),
            initial=self.audio.get_volume()
        )
        self.c_vol_slider.valueChanged.connect(self.on_volume_changed)
        sliders_row.addWidget(self.c_vol_slider)

        layout.addLayout(sliders_row)
        self.island_stack.addWidget(page)

    # ==========================================
    # ISLAND MODE 3: SETTINGS & AUTO-UPDATER
    # ==========================================
    def setup_settings_island(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(8)

        # Card 1: Software Update Card (GitHub version check + 1-click self-update)
        upd_card = QFrame()
        upd_card.setFixedHeight(54)
        upd_card.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(28, 48, 84, 195), stop:1 rgba(14, 24, 46, 215));
                border: 1px solid rgba(56, 189, 248, 125);
                border-radius: 16px;
            }
        """)
        upd_layout = QHBoxLayout(upd_card)
        upd_layout.setContentsMargins(12, 6, 10, 6)
        upd_layout.setSpacing(10)

        upd_info = QVBoxLayout()
        upd_info.setSpacing(1)
        self.s_ver_lbl = QLabel(f"DynamicNotch  v{APP_VERSION}")
        self.s_ver_lbl.setStyleSheet(
            "background: transparent; border: none; color: #FFFFFF; "
            "font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; font-size: 12px; font-weight: 700;"
        )
        self.s_status_lbl = QLabel("GitHub Auto-Update ready")
        self.s_status_lbl.setStyleSheet(
            "background: transparent; border: none; color: #BAE6FD; "
            "font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10px; font-weight: 600;"
        )
        upd_info.addWidget(self.s_ver_lbl)
        upd_info.addWidget(self.s_status_lbl)
        upd_layout.addLayout(upd_info, stretch=1)

        self.s_update_btn = QPushButton("Check Update")
        self.s_update_btn.setFixedHeight(30)
        self.s_update_btn.setMinimumWidth(112)
        self.s_update_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.s_update_btn.clicked.connect(self.on_update_action_clicked)
        self._style_update_btn(highlight=False)
        upd_layout.addWidget(self.s_update_btn)

        layout.addWidget(upd_card)

        # Row 2: Customizer Studio + Quick Settings Pills
        prefs_row = QHBoxLayout()
        prefs_row.setSpacing(6)

        pill_ss = """
            QPushButton {
                background: rgba(24, 38, 66, 200); color: #E2E8F0;
                border: 1px solid rgba(56, 189, 248, 95); border-radius: 14px;
                font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10px; font-weight: 700;
                padding: 0 8px;
            }
            QPushButton:hover { background: rgba(38, 64, 110, 225); color: #FFFFFF; border: 1px solid rgba(186, 230, 253, 185); }
        """

        self.s_customize_btn = QPushButton("Customize App")
        self.s_customize_btn.setFixedHeight(34)
        self.s_customize_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.s_customize_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563EB, stop:1 #06B6D4);
                color: #FFFFFF; border: 1px solid #BAE6FD; border-radius: 14px;
                font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; font-size: 10.5px; font-weight: 700;
                padding: 0 10px;
            }
            QPushButton:hover { border: 1.5px solid #FFFFFF; }
        """)
        self.s_customize_btn.clicked.connect(self.open_customizer_requested.emit)
        prefs_row.addWidget(self.s_customize_btn, stretch=1)

        self.s_auto_upd_btn = QPushButton()
        self.s_auto_upd_btn.setFixedHeight(34)
        self.s_auto_upd_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.s_auto_upd_btn.setStyleSheet(pill_ss)
        self.s_auto_upd_btn.clicked.connect(self.on_toggle_auto_update)
        prefs_row.addWidget(self.s_auto_upd_btn, stretch=1)

        self.s_startup_btn = QPushButton()
        self.s_startup_btn.setFixedHeight(34)
        self.s_startup_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.s_startup_btn.clicked.connect(self.on_toggle_startup)
        prefs_row.addWidget(self.s_startup_btn, stretch=1)

        self.s_clear_clips_btn = QPushButton("Clear Clips")
        self.s_clear_clips_btn.setFixedHeight(34)
        self.s_clear_clips_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.s_clear_clips_btn.setStyleSheet(pill_ss)
        self.s_clear_clips_btn.clicked.connect(self.on_clear_clips_clicked)
        prefs_row.addWidget(self.s_clear_clips_btn, stretch=1)

        layout.addLayout(prefs_row)
        self.island_stack.addWidget(page)
        self._refresh_settings_labels()

    # ==========================================
    # ISLAND MODE 4: AUDIO OUTPUTS & PER-APP MIXER
    # ==========================================
    @staticmethod
    def _short_output_label(friendly_name):
        name = (friendly_name or "Output").replace("(R)", "").replace("  ", " ").strip()
        if "(" in name:
            prefix, rest = name.split("(", 1)
            prefix = prefix.strip()
            inner = rest.rstrip(")").strip()
            if len(inner) > 2 and inner[0].isdigit() and inner[1:3] == "- ":
                inner = inner[3:].strip()
            elif len(inner) > 3 and inner[:2].isdigit() and inner[2:4] == "- ":
                inner = inner[4:].strip()
            if prefix.lower().startswith(("head", "ear")) and inner:
                name = inner
            elif inner:
                name = f"{prefix} ({inner})"
        if len(name) > 22:
            name = name[:20].rstrip() + ".."
        return name

    def setup_audio_island(self):
        self._app_vol_sliders = []
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(4)

        # Top Strip: Default Playback Output Device Switcher
        out_bar = QHBoxLayout()
        out_bar.setSpacing(4)

        out_badge = QLabel("Output")
        out_badge.setFixedSize(44, 21)
        out_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        out_badge.setStyleSheet("""
            background: rgba(14, 165, 233, 55); color: #BAE6FD;
            border: 1px solid rgba(56, 189, 248, 95); border-radius: 10px;
            font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 9.5px; font-weight: 700;
        """)
        out_bar.addWidget(out_badge)

        self.audio_dev_scroll = QScrollArea()
        self.audio_dev_scroll.setWidgetResizable(True)
        self.audio_dev_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.audio_dev_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.audio_dev_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.audio_dev_scroll.setFixedHeight(23)
        self.audio_dev_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; } QScrollArea > QWidget > QWidget { background: transparent; }")

        self.audio_dev_host = QWidget()
        self.audio_dev_layout = QHBoxLayout(self.audio_dev_host)
        self.audio_dev_layout.setContentsMargins(0, 0, 0, 0)
        self.audio_dev_layout.setSpacing(4)
        self.audio_dev_scroll.setWidget(self.audio_dev_host)
        out_bar.addWidget(self.audio_dev_scroll, stretch=1)

        ref_btn = QPushButton("↻")
        ref_btn.setFixedSize(22, 21)
        ref_btn.setToolTip("Refresh audio devices & app mixer")
        ref_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        ref_btn.setStyleSheet("""
            QPushButton {
                background: rgba(24, 38, 66, 185); color: #CBD5E1;
                border: 1px solid rgba(56, 189, 248, 75); border-radius: 10px; font-size: 11px; font-weight: 700;
            }
            QPushButton:hover { background: rgba(38, 64, 110, 220); color: #FFFFFF; border-color: #7DD3FC; }
        """)
        ref_btn.clicked.connect(self.audio.refresh_audio_hub_async)
        out_bar.addWidget(ref_btn)
        root.addLayout(out_bar)

        # Bottom Scrollable Per-App Volume Mixer
        self.audio_apps_scroll = QScrollArea()
        self.audio_apps_scroll.setWidgetResizable(True)
        self.audio_apps_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.audio_apps_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.audio_apps_scroll.setFixedHeight(96)
        self.audio_apps_scroll.setStyleSheet("""
            QScrollArea { background: transparent; border: none; }
            QScrollArea > QWidget > QWidget { background: transparent; }
            QScrollBar:vertical { background: transparent; width: 4px; margin: 1px 0; }
            QScrollBar::handle:vertical { background: rgba(125, 211, 252, 110); border-radius: 2px; min-height: 16px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
        """)

        self.audio_apps_host = QWidget()
        self.audio_apps_layout = QVBoxLayout(self.audio_apps_host)
        self.audio_apps_layout.setContentsMargins(0, 0, 2, 0)
        self.audio_apps_layout.setSpacing(3)
        self.audio_apps_scroll.setWidget(self.audio_apps_host)
        self._audio_smooth_scroll = SmoothScrollController(self.audio_apps_scroll)
        root.addWidget(self.audio_apps_scroll)

        self.island_stack.addWidget(page)
        self.on_audio_hub_updated([], [])

    def _switch_audio_output(self, device_id, btn):
        btn.setText("Switching...")
        btn.setEnabled(False)
        self.audio.set_default_output_device(device_id)

    def _build_app_volume_row(self, app_info):
        key = app_info["key"]
        name = app_info["name"]
        vol = int(app_info.get("volume", 100))
        muted = bool(app_info.get("muted", False))
        active = bool(app_info.get("active", False))

        row = QFrame()
        row.setFixedHeight(24)
        border_col = "rgba(56, 189, 248, 125)" if active else "rgba(56, 189, 248, 48)"
        row.setStyleSheet(f"""
            QFrame {{ background: rgba(18, 30, 54, 185); border: 1px solid {border_col}; border-radius: 9px; }}
            QFrame:hover {{ background: rgba(30, 48, 86, 215); border-color: rgba(125, 211, 252, 155); }}
        """)

        rl = QHBoxLayout(row)
        rl.setContentsMargins(5, 0, 5, 0)
        rl.setSpacing(5)

        initial = (name[:1] or "A").upper()
        badge = QLabel(initial)
        badge.setFixedSize(16, 16)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        b_col = "rgba(14, 165, 233, 185)" if active else "rgba(71, 85, 105, 145)"
        badge.setStyleSheet(f"background: {b_col}; color: #FFFFFF; border: none; border-radius: 8px; font-size: 9px; font-weight: 800;")
        rl.addWidget(badge)

        disp = name if len(name) <= 13 else name[:11] + ".."
        name_lbl = QLabel(disp)
        name_lbl.setFixedWidth(84)
        name_lbl.setToolTip(name)
        name_lbl.setStyleSheet("background: transparent; border: none; color: #F8FAFC; font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10.5px; font-weight: 600;")
        rl.addWidget(name_lbl)

        slider = AppleHorizontalPillSlider(initial=vol, muted=muted)
        self._app_vol_sliders.append(slider)
        rl.addWidget(slider, stretch=1)

        pct_lbl = QLabel("Mute" if muted else f"{vol}%")
        pct_lbl.setFixedWidth(30)
        pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        pct_lbl.setStyleSheet(f"background: transparent; border: none; color: {'#FCA5A5' if muted else '#E2E8F0'}; font-size: 9.5px; font-weight: 700;")
        rl.addWidget(pct_lbl)

        mute_btn = AppleMiniMuteButton(muted=muted)
        rl.addWidget(mute_btn)

        def on_slider_changed(new_v):
            pct_lbl.setText(f"{new_v}%")
            pct_lbl.setStyleSheet("background: transparent; border: none; color: #E2E8F0; font-size: 9.5px; font-weight: 700;")
            mute_btn.set_muted(False)
            self.audio.set_app_volume(key, new_v)

        def on_mute_clicked():
            new_m = not mute_btn.muted
            mute_btn.set_muted(new_m)
            slider.set_muted(new_m)
            pct_lbl.setText("Mute" if new_m else f"{slider._value}%")
            pct_lbl.setStyleSheet(f"background: transparent; border: none; color: {'#FCA5A5' if new_m else '#E2E8F0'}; font-size: 9.5px; font-weight: 700;")
            self.audio.set_app_mute(key, new_m)

        slider.valueChanged.connect(on_slider_changed)
        mute_btn.clicked.connect(on_mute_clicked)
        return row

    def on_audio_hub_updated(self, devices, apps):
        if any(getattr(s, "_slider_down", False) for s in getattr(self, "_app_vol_sliders", [])):
            return

        while self.audio_dev_layout.count():
            ch = self.audio_dev_layout.takeAt(0)
            if ch.widget() is not None:
                ch.widget().deleteLater()

        if devices:
            for dev in devices:
                is_def = bool(dev.get("is_default", False))
                full_name = dev.get("name", "Output")
                dev_bat = self.network.match_device_battery(full_name) if hasattr(self.network, "match_device_battery") else None
                bat_suffix = f" · {dev_bat}%" if dev_bat is not None else ""
                label = f"{'● ' if is_def else ''}{self._short_output_label(full_name)}{bat_suffix}"
                btn = QPushButton(label)
                btn.setFixedHeight(21)
                btn.setToolTip(f"{full_name} ({dev_bat}% battery)" if dev_bat is not None else full_name)
                btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
                if is_def:
                    btn.setStyleSheet("""
                        QPushButton {
                            background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(16, 185, 129, 200), stop:1 rgba(14, 165, 233, 210));
                            color: #FFFFFF; border: 1px solid rgba(167, 243, 208, 220); border-radius: 10px;
                            font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 9.5px; font-weight: 700; padding: 0 8px;
                        }
                    """)
                else:
                    btn.setStyleSheet("""
                        QPushButton {
                            background: rgba(24, 38, 66, 185); color: #CBD5E1;
                            border: 1px solid rgba(56, 189, 248, 70); border-radius: 10px;
                            font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 9.5px; font-weight: 600; padding: 0 8px;
                        }
                        QPushButton:hover { background: rgba(38, 64, 110, 220); color: #FFFFFF; border-color: #7DD3FC; }
                    """)
                    btn.clicked.connect(lambda _c, did=dev["id"], b=btn: self._switch_audio_output(did, b))
                self.audio_dev_layout.addWidget(btn)
        else:
            empty_dev = QLabel("Scanning outputs...")
            empty_dev.setStyleSheet("color: #94A3B8; font-size: 9.5px; font-weight: 600;")
            self.audio_dev_layout.addWidget(empty_dev)
        self.audio_dev_layout.addStretch()

        self._app_vol_sliders = []
        while self.audio_apps_layout.count():
            ch = self.audio_apps_layout.takeAt(0)
            if ch.widget() is not None:
                ch.widget().deleteLater()

        if apps:
            for a in apps:
                self.audio_apps_layout.addWidget(self._build_app_volume_row(a))
        else:
            empty_app = QLabel("No active app audio streams right now")
            empty_app.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_app.setFixedHeight(64)
            empty_app.setStyleSheet("color: #94A3B8; font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10.5px; font-weight: 600;")
            self.audio_apps_layout.addWidget(empty_app)
        self.audio_apps_layout.addStretch()

    def _style_settings_pill(self, btn, active):
        if active:
            btn.setStyleSheet("""
                QPushButton {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(37, 99, 235, 220), stop:1 rgba(14, 165, 233, 220));
                    color: #FFFFFF; border: 1px solid rgba(186, 230, 253, 210); border-radius: 14px;
                    font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10.5px; font-weight: 700;
                    padding: 0 10px;
                }
                QPushButton:hover { background: rgba(56, 189, 248, 240); }
            """)
        else:
            btn.setStyleSheet("""
                QPushButton {
                    background: rgba(24, 38, 66, 200); color: #CBD5E1;
                    border: 1px solid rgba(56, 189, 248, 85); border-radius: 14px;
                    font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10.5px; font-weight: 700;
                    padding: 0 10px;
                }
                QPushButton:hover { background: rgba(38, 64, 110, 225); color: #FFFFFF; border: 1px solid rgba(186, 230, 253, 185); }
            """)

    def _style_update_btn(self, highlight=False):
        if highlight:
            self.s_update_btn.setStyleSheet("""
                QPushButton {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563EB, stop:0.55 #0EA5E9, stop:1 #22D3EE);
                    color: #FFFFFF; border: 1px solid #BAE6FD; border-radius: 14px;
                    font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; font-size: 11px; font-weight: 700;
                    padding: 0 12px;
                }
                QPushButton:hover { border: 1.5px solid #FFFFFF; }
            """)
        else:
            self.s_update_btn.setStyleSheet("""
                QPushButton {
                    background: rgba(30, 58, 138, 175); color: #F0F9FF;
                    border: 1px solid rgba(125, 211, 252, 165); border-radius: 14px;
                    font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; font-size: 11px; font-weight: 700;
                    padding: 0 12px;
                }
                QPushButton:hover { background: rgba(37, 99, 235, 210); border: 1px solid #BAE6FD; }
            """)

    def _refresh_settings_labels(self):
        auto_on = db.get_setting("auto_update_check", "1") == "1"
        self.s_auto_upd_btn.setText(f"Auto: {'On' if auto_on else 'Off'}")
        self._style_settings_pill(self.s_auto_upd_btn, auto_on)

        startup_on = startup_service.is_startup_enabled()
        self.s_startup_btn.setText(f"Startup: {'On' if startup_on else 'Off'}")
        self._style_settings_pill(self.s_startup_btn, startup_on)

    def on_toggle_auto_update(self):
        cur = db.get_setting("auto_update_check", "1") == "1"
        db.set_setting("auto_update_check", "0" if cur else "1")
        self._refresh_settings_labels()

    def on_toggle_startup(self):
        cur = startup_service.is_startup_enabled()
        if startup_service.set_startup_enabled(not cur):
            db.set_setting("start_with_windows", "1" if not cur else "0")
        self._refresh_settings_labels()

    def on_clear_clips_clicked(self):
        db.clear_clipboard_history()
        self.update_clipboard_island_view()
        if hasattr(self, "clip_quick_clear_btn"):
            self.clip_quick_clear_btn.setText("Done")
            QTimer.singleShot(1100, lambda b=self.clip_quick_clear_btn: self._restore_btn_text(b, "Clear"))
        self.s_clear_clips_btn.setText("Cleared!")
        QTimer.singleShot(1100, lambda b=self.s_clear_clips_btn: self._restore_btn_text(b, "Clear Clips"))

    def on_update_action_clicked(self):
        if self._update_downloader and self._update_downloader.isRunning():
            return
        if self._latest_update_info:
            self.start_update_download()
        else:
            self.check_for_updates(silent=False)

    def check_for_updates(self, silent=False):
        if self._update_checker and self._update_checker.isRunning():
            return
        if not silent:
            self.s_status_lbl.setText("Checking GitHub for updates...")
            self.s_update_btn.setEnabled(False)
        self._update_checker = UpdateCheckerWorker()
        self._update_checker.check_finished.connect(
            lambda has_upd, ver, url, sha, notes, err: self._on_update_checked(has_upd, ver, url, sha, notes, err, silent)
        )
        self._update_checker.start()

    def _on_update_checked(self, has_update, latest_ver, dl_url, sha256, notes, error_msg, silent):
        self.s_update_btn.setEnabled(True)
        if error_msg:
            if not silent:
                self.s_status_lbl.setText("Offline or unreachable • Try again")
            return

        if has_update:
            self._latest_update_info = {
                "version": latest_ver,
                "url": dl_url,
                "sha256": sha256,
                "notes": notes,
            }
            self.settings_btn.set_badge(True)
            self.s_status_lbl.setText(f"New version v{latest_ver} ready on GitHub!")
            self.s_update_btn.setText(f"Update v{latest_ver}")
            self._style_update_btn(highlight=True)
        else:
            self._latest_update_info = None
            self.settings_btn.set_badge(False)
            self.s_status_lbl.setText(f"You're up to date (v{APP_VERSION})")
            self.s_update_btn.setText("Check Update")
            self._style_update_btn(highlight=False)

    def start_update_download(self):
        if not self._latest_update_info:
            return
        info = self._latest_update_info
        self.s_update_btn.setEnabled(False)
        self.s_update_btn.setText("Downloading...")
        self.s_status_lbl.setText(f"Downloading v{info['version']} (0%)...")
        self._update_downloader = UpdateDownloadWorker(info["url"], info.get("sha256", ""))
        self._update_downloader.progress_changed.connect(
            lambda pct, v=info["version"]: self.s_status_lbl.setText(f"Downloading v{v} ({pct}%)...")
        )
        self._update_downloader.download_finished.connect(self._on_update_downloaded)
        self._update_downloader.start()

    def _on_update_downloaded(self, ok, staged_result, error_msg):
        if ok:
            self.s_status_lbl.setText("Installing update & restarting...")
            self.s_update_btn.setText("Restarting...")
            if launch_self_replace_and_restart(staged_result):
                QTimer.singleShot(150, self.restart_requested.emit)
                return
        self.s_update_btn.setEnabled(True)
        ver = self._latest_update_info["version"] if self._latest_update_info else ""
        self.s_update_btn.setText(f"Update v{ver}" if ver else "Retry Update")
        self.s_status_lbl.setText(f"Update failed: {error_msg[:36]}" if error_msg else "Update failed")

    def on_volume_changed(self, val):
        self.audio.set_volume(val)

    def on_brightness_changed(self, val):
        self.display.set_brightness_async(val)

    def show_hardware_hud(self, kind, value, muted=False):
        """Shows a temporary collapsed-pill HUD overlay for hardware volume, brightness, or power events."""
        if (
            not getattr(self, "_hud_popups_enabled", True)
            or getattr(self, "_dnd_active", False)
            or self.current_state == self.STATE_EXPANDED
        ):
            return
        self.hud_view.set_hud(kind, value, muted=muted)
        self.hud_timer.start(1650)
        if self.current_state != self.STATE_HUD:
            self.transition_to(
                self.HUD_W, self.HUD_H, self.HUD_RADIUS,
                self.STATE_HUD, 2
            )

    def _hide_hardware_hud(self):
        if self.current_state != self.STATE_HUD:
            return
        cw, ch = self._collapsed_target_size()
        self.transition_to(
            cw, ch, self.COLLAPSED_RADIUS,
            self.STATE_COLLAPSED, 0
        )

    def on_system_volume_changed(self, vol, is_muted):
        if not self.c_vol_slider.isSliderDown():
            self.c_vol_slider.blockSignals(True)
            self.c_vol_slider.setValue(vol)
            self.c_vol_slider.blockSignals(False)

        prev_vol = getattr(self, "_last_hud_vol", None)
        prev_muted = getattr(self, "_last_hud_muted", None)
        self._last_hud_vol = vol
        self._last_hud_muted = bool(is_muted)
        if (
            time.time() >= getattr(self, "_hud_ready_at", 0.0)
            and self.current_state != self.STATE_EXPANDED
            and prev_vol is not None
            and (vol != prev_vol or bool(is_muted) != prev_muted)
        ):
            self.show_hardware_hud("mute" if is_muted else "volume", vol, muted=is_muted)

    def on_system_brightness_changed(self, val):
        if not self.c_bright_slider.isSliderDown():
            self.c_bright_slider.blockSignals(True)
            self.c_bright_slider.setValue(val)
            self.c_bright_slider.blockSignals(False)

        prev_bright = getattr(self, "_last_hud_bright", None)
        self._last_hud_bright = val
        if (
            time.time() >= getattr(self, "_hud_ready_at", 0.0)
            and self.current_state != self.STATE_EXPANDED
            and prev_bright is not None
            and val != prev_bright
        ):
            self.show_hardware_hud("brightness", val)

    def on_network_status_updated(self, wifi_on, ssid, bt_on, bt_device, airplane_on, hotspot_on):
        wifi_sub = ssid if (wifi_on and ssid) else ("On" if wifi_on else "Off")
        bt_bat = getattr(self.network, "bt_battery", None)
        if bt_on and bt_device:
            bt_sub = f"{bt_device} • {bt_bat}%" if bt_bat is not None else bt_device
        else:
            bt_sub = "On" if bt_on else "Off"
        self.c_wifi_tile.set_state(wifi_on, wifi_sub)
        self.c_bt_tile.set_state(bt_on, bt_sub)
        self.c_airplane_tile.set_state(airplane_on, "On" if airplane_on else "Off")
        self.c_hotspot_tile.set_state(hotspot_on, "On" if hotspot_on else "Off")

        if hasattr(self, "m_bt_badge"):
            if bt_on and bt_device and bt_bat is not None:
                self.m_bt_badge.setText(f"BT {bt_bat}%")
                self.m_bt_badge.setToolTip(f"{bt_device}: {bt_bat}% battery")
                self.m_bt_badge.show()
            else:
                self.m_bt_badge.hide()

    def open_windows_settings(self, uri):
        try:
            os.startfile(uri)
        except Exception:
            pass

    @staticmethod
    def _style_quick_tool_pill(btn, active, active_grad):
        if active:
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: {active_grad}; color: #FFFFFF;
                    border: 1px solid rgba(255, 255, 255, 200); border-radius: 10px;
                    font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
                    font-size: 9.5px; font-weight: 700; padding: 0 7px;
                }}
            """)
        else:
            btn.setStyleSheet("""
                QPushButton {
                    background: rgba(24, 38, 66, 195); color: #CBD5E1;
                    border: 1px solid rgba(56, 189, 248, 80); border-radius: 10px;
                    font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
                    font-size: 9.5px; font-weight: 700; padding: 0 7px;
                }
                QPushButton:hover { background: rgba(38, 64, 110, 225); color: #FFFFFF; border-color: #BAE6FD; }
            """)

    def _sync_quick_tools_state(self, night_on=None, dnd_on=None):
        if night_on is None:
            night_on = QuickToolsController.is_night_light_enabled()
        if dnd_on is None:
            dnd_on = QuickToolsController.is_dnd_enabled()
        self._dnd_active = bool(dnd_on)
        if hasattr(self, "c_night_btn"):
            self._style_quick_tool_pill(
                self.c_night_btn, night_on,
                "qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #D97706, stop:1 #F59E0B)"
            )
        if hasattr(self, "c_dnd_btn"):
            self._style_quick_tool_pill(
                self.c_dnd_btn, dnd_on,
                "qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6D28D9, stop:1 #9333EA)"
            )

    def _on_toggle_night_light(self):
        new_state = QuickToolsController.toggle_night_light()
        self._sync_quick_tools_state(night_on=new_state, dnd_on=getattr(self, "_dnd_active", False))
        if hasattr(self, "telemetry"):
            self.telemetry.refresh_now()

    def _on_toggle_dnd(self):
        new_state = QuickToolsController.toggle_dnd()
        self._sync_quick_tools_state(night_on=QuickToolsController.is_night_light_enabled(), dnd_on=new_state)
        if hasattr(self, "telemetry"):
            self.telemetry.refresh_now()

    def on_toggle_wifi(self):
        desired = not self.network.wifi_on
        self.c_wifi_tile.set_state(desired, "Turning on..." if desired else "Off")
        self.network.toggle_async("wifi", desired)

    def on_toggle_bluetooth(self):
        desired = not self.network.bt_on
        self.c_bt_tile.set_state(desired, "On" if desired else "Off")
        self.network.toggle_async("bluetooth", desired)

    def on_toggle_airplane(self):
        desired = not self.network.airplane_on
        self.c_airplane_tile.set_state(desired, "Turning on..." if desired else "Turning off...")
        self.network.toggle_async("airplane", desired)

    def on_toggle_hotspot(self):
        desired = not self.network.hotspot_on
        self.c_hotspot_tile.set_state(desired, "Starting..." if desired else "Stopping...")
        self.network.toggle_async("hotspot", desired)

    # ==========================================
    # DATA & MEDIA UPDATES
    # ==========================================
    def poll_media_session(self):
        if not self.media_worker.isRunning():
            self.media_worker.start()
        else:
            self.media_worker.request_poll()

    def on_media_info_updated(self, title, artist, has_session, status="None", art_path="", pos_sec=0.0, dur_sec=0.0):
        now = time.time()
        cur_est = self._current_timeline_pos()
        song_changed = bool(has_session and self._last_song_title and title != self._last_song_title)
        self.has_active_media = has_session
        self.media_status = status  # 'Playing', 'Paused', 'Stopped', 'None'

        dragging = getattr(self.m_progress_widget, "_dragging", False)
        seek_holding = now < getattr(self, "_seek_hold_until", 0.0)
        rep_pos = max(0.0, float(pos_sec))
        rep_dur = max(0.0, float(dur_sec))

        if not has_session:
            self._tl_anchor_pos = 0.0
            self._tl_anchor_ts = now
            self._tl_dur = 0.0
            rewind_trigger = False
        elif dragging or seek_holding:
            self._tl_dur = rep_dur
            self.m_progress_widget.dur_sec = rep_dur
            rewind_trigger = False
        elif song_changed or status != "Playing" or self._tl_dur <= 0.0:
            prev_dur = self._tl_dur
            self._tl_anchor_pos = rep_pos
            self._tl_anchor_ts = now
            self._tl_dur = rep_dur
            rewind_trigger = bool(
                song_changed
                and prev_dur > 0.0
                and rep_dur > 0.0
                and (cur_est / prev_dur) > ((rep_pos / rep_dur) + 0.02)
            )
        else:
            # Smooth monotonic resync: never jump backward for tiny timer/WinRT phase skew
            delta = rep_pos - cur_est
            rewind_trigger = bool(delta < -2.5 and rep_dur > 0.0)
            if abs(delta) > 1.8:
                self._tl_anchor_pos = rep_pos
            else:
                self._tl_anchor_pos = max(cur_est - 0.02, cur_est + delta * 0.25)
            self._tl_anchor_ts = now
            self._tl_dur = rep_dur

        if has_session:
            self._last_song_title = title
            self._cur_artist = artist
            self.m_title.setText(title[:32])
            self.m_artist.setText(artist[:36])
            if rewind_trigger:
                self.m_progress_widget.start_rewind(rep_pos, self._tl_dur)
            elif not dragging and not seek_holding:
                self.m_progress_widget.set_timeline(self._current_timeline_pos(), self._tl_dur)
            if status == "Playing":
                self.play_btn.set_icon_type("pause")
            else:
                self.play_btn.set_icon_type("play")

            # Sync live album art photo from playing song (flip R->L & diagonal wave on song change)
            if art_path and os.path.exists(art_path):
                self.m_album_art.set_album_art(art_path, animate_flip=song_changed, fallback_coral=False)
            else:
                self.m_album_art.set_album_art(None, animate_flip=song_changed, fallback_coral=True)

            if self._lyrics_enabled and (title, artist) != self._last_lyric_key:
                self._synced_lyrics = []
                self._plain_lyric = ""
                self._last_lyric_key = (title, artist)
                self._set_lyric_display("♪ Fetching synced lyrics...")
                self.audio.fetch_lyrics_async(title, artist, self._tl_dur)

            if song_changed:
                self.trigger_song_change_wave()
                if hasattr(self, "c_face_widget"):
                    self.c_face_widget.trigger_song_pop()
                if hasattr(self, "exp_face_widget"):
                    self.exp_face_widget.trigger_song_pop()
        else:
            self._last_song_title = ""
            self._cur_artist = ""
            self._synced_lyrics = []
            self._plain_lyric = ""
            self._last_lyric_key = None
            if self._lyrics_enabled:
                self._set_lyric_display("♪ Play a song to see synced lyrics")
            self.m_title.setText("No active media session")
            self.m_artist.setText("Start playback on Spotify, YouTube, or Browser")
            self.m_progress_widget.set_timeline(0, 0)
            self.play_btn.set_icon_type("play")
            self.m_album_art.set_album_art(None, fallback_coral=False)

    def _on_album_palette_changed(self, c1, c2):
        self._album_glow_c1 = QColor(c1)
        self._album_glow_c2 = QColor(c2)
        self._apply_theme_target(immediate=False)

    def _apply_ambient_glow_colors(self, c1, c2):
        if hasattr(self, "c_wave_widget"):
            self.c_wave_widget.set_accent_colors(c1, c2)
        if hasattr(self, "m_wave_widget"):
            self.m_wave_widget.set_accent_colors(c1, c2)
        if hasattr(self, "m_progress_widget"):
            self.m_progress_widget.set_accent_colors(c1, c2)
        if hasattr(self, "play_btn"):
            self.play_btn.set_glow_colors(c1, c2)
        if hasattr(self, "m_lyrics_bar"):
            self.m_lyrics_bar.setStyleSheet(f"""
                QLabel {{
                    background: rgba(14, 26, 52, 175); color: #F0F9FF;
                    border: 1px solid rgba({c1.red()}, {c1.green()}, {c1.blue()}, 115); border-radius: 9px;
                    font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; font-size: 10.5px; font-weight: 700; padding: 0 8px;
                }}
            """)

    def animate_waveform(self):
        now_p = time.perf_counter()
        dt = max(0.002, min(0.05, now_p - getattr(self, "_last_wave_ts", now_p)))
        self._last_wave_ts = now_p

        # O(1) background-sampled WASAPI peak (zero COM stalls on GUI thread)
        peak_val = self.audio.get_peak_value()
        is_playing = (getattr(self, "media_status", "None") == "Playing") or (peak_val > 0.015)

        if hasattr(self, "c_wave_widget") and self.c_wave_widget.isVisibleTo(self):
            self.c_wave_widget.update_audio_sync(peak_val, is_playing)
        if hasattr(self, "m_wave_widget") and self.current_state == self.STATE_EXPANDED and self.active_island_mode == 0:
            self.m_wave_widget.update_audio_sync(peak_val, is_playing)

        if is_playing and self.play_btn.icon_type != "pause":
            self.play_btn.set_icon_type("pause")
        elif not is_playing and self.play_btn.icon_type != "play":
            self.play_btn.set_icon_type("play")

        # Update visible Face Companion groove and cursor tracking smoothly at display Hz
        cursor_pos = QCursor.pos()
        geom = self.geometry()
        dx = cursor_pos.x() - geom.center().x()
        dy = cursor_pos.y() - geom.center().y()

        if hasattr(self, "c_face_widget") and self.c_face_widget.isVisibleTo(self):
            self.c_face_widget.trigger_groove(peak_val if is_playing else 0.0)
            self.c_face_widget.track_cursor(dx, dy)
        if hasattr(self, "exp_face_widget") and self.current_state == self.STATE_EXPANDED:
            self.exp_face_widget.trigger_groove(peak_val if is_playing else 0.0)
            self.exp_face_widget.track_cursor(dx, dy)

        # Smoothly glide music scrub bar when expanded Music tab is visible
        if (
            self.active_island_mode == 0
            and self.current_state == self.STATE_EXPANDED
            and getattr(self, "has_active_media", False)
            and getattr(self, "media_status", "None") == "Playing"
            and not getattr(self.m_progress_widget, "_dragging", False)
        ):
            self.m_progress_widget.set_timeline(self._current_timeline_pos(), getattr(self, "_tl_dur", 0.0))
            if self._lyrics_enabled:
                self._sync_live_lyric_line()

        # Auto-collapse reliably whenever cursor leaves notch
        self._sync_auto_collapse(cursor_pos)

        # Frame-rate independent smooth ambient album-art glow transitions
        glow_updated = False
        if self._glow_lerp_active:
            glow_updated = True
            a_glow = 1.0 - math.exp(-dt * 11.0)
            self._glow_c1 = _lerp_qcolor(self._glow_c1, self._target_glow_c1, a_glow)
            self._glow_c2 = _lerp_qcolor(self._glow_c2, self._target_glow_c2, a_glow)
            diff1 = abs(self._glow_c1.red() - self._target_glow_c1.red()) + abs(self._glow_c1.green() - self._target_glow_c1.green()) + abs(self._glow_c1.blue() - self._target_glow_c1.blue())
            diff2 = abs(self._glow_c2.red() - self._target_glow_c2.red()) + abs(self._glow_c2.green() - self._target_glow_c2.green()) + abs(self._glow_c2.blue() - self._target_glow_c2.blue())
            if diff1 <= 4 and diff2 <= 4:
                self._glow_c1 = QColor(self._target_glow_c1)
                self._glow_c2 = QColor(self._target_glow_c2)
                self._glow_lerp_active = False
            self._apply_ambient_glow_colors(self._glow_c1, self._glow_c2)

        # Breathe glow ONLY on visible Mic/Cam privacy LEDs
        if self._mic_apps or self._cam_apps:
            if self.current_state == self.STATE_EXPANDED:
                self.exp_privacy_widget.update()
            elif self.c_privacy_widget.isVisibleTo(self):
                self.c_privacy_widget.update()

        # Repaint top-level translucent HWND only when background glass/glow is actively animating
        if glow_updated or self._song_wave_active:
            self.update()

    def _sync_privacy_status(self, mic_apps=None, cam_apps=None):
        if mic_apps is not None and cam_apps is not None:
            self._mic_apps = list(mic_apps or [])
            self._cam_apps = list(cam_apps or [])
        show_priv = getattr(self, "_pill_vis", {}).get("privacy", True)
        changed, n_priv = self.c_privacy_widget.set_status(
            self._mic_apps if show_priv else [],
            self._cam_apps if show_priv else [],
        )
        self.exp_privacy_widget.set_status(self._mic_apps, self._cam_apps)
        for fw in (getattr(self, "c_face_widget", None), getattr(self, "exp_face_widget", None)):
            if fw is not None:
                fw.set_system_mood(privacy_active=bool(n_priv))
        if changed:
            cw, ch = self._collapsed_target_size()
            self.collapsed_view.setFixedSize(cw, ch)
            if self.collapsed_view.layout() is not None:
                self.collapsed_view.layout().activate()
            self.collapsed_view.move((self.CANVAS_W - cw) // 2, 0)
            if self.current_state == self.STATE_COLLAPSED:
                self.transition_to(cw, ch, self.COLLAPSED_RADIUS, self.STATE_COLLAPSED, 0)

    def _on_telemetry_power(self, is_plugged, pct, rem_sec, initial=False):
        self.c_battery_widget.set_status(is_plugged, pct)
        self.exp_battery_widget.set_status(is_plugged, pct)
        rem_txt = SystemPower.format_remaining(rem_sec)
        bat_tip = f"Charging • {pct}%" if is_plugged else (f"Battery {pct}% • {rem_txt}" if rem_txt else f"Battery {pct}%")
        self.c_battery_widget.setToolTip(bat_tip)
        self.exp_battery_widget.setToolTip(bat_tip)

        low_bat = (not is_plugged) and (pct <= 15)
        for fw in (getattr(self, "c_face_widget", None), getattr(self, "exp_face_widget", None)):
            if fw is not None:
                fw.set_system_mood(low_battery=low_bat, charging=is_plugged)

        prev_ac = self.last_ac_status
        self.last_ac_status = is_plugged
        if not initial and prev_ac is not None and is_plugged != prev_ac:
            if is_plugged:
                for fw in (getattr(self, "c_face_widget", None), getattr(self, "exp_face_widget", None)):
                    if fw is not None:
                        fw.trigger_delight()
            if time.time() >= getattr(self, "_hud_ready_at", 0.0) and self.current_state != self.STATE_EXPANDED:
                self.show_hardware_hud("charging" if is_plugged else "battery", pct)

    def _on_telemetry_metrics(self, mic_apps, cam_apps, up_bps, down_bps, night_on, dnd_on):
        self._sync_privacy_status(mic_apps, cam_apps)
        if hasattr(self, "c_net_lbl"):
            self.c_net_lbl.setText(
                f"↑{NetworkSpeedTracker.format_compact(up_bps)} ↓{NetworkSpeedTracker.format_compact(down_bps)}"
            )
        self._sync_quick_tools_state(night_on=night_on, dnd_on=dnd_on)

    def _sync_power_status(self, initial=False):
        self._on_telemetry_power(*SystemPower.get_detailed_status(), initial=initial)

    def update_system_stats(self, initial=False):
        qnow = QTime.currentTime()
        if getattr(self, "_clock_24h", True):
            now_str = qnow.toString("hh:mm")
        else:
            now_str = qnow.toString("h:mm") + ("a" if qnow.hour() < 12 else "p")
        self.c_clock_widget.set_time(now_str)

        if self.active_island_mode == 2 and not self.c_vol_slider.isSliderDown():
            vol = self.audio.get_volume()
            if self.c_vol_slider.value() != vol:
                self.c_vol_slider.blockSignals(True)
                self.c_vol_slider.setValue(vol)
                self.c_vol_slider.blockSignals(False)

        # Frequent automatic network/radio sync while Controls panel is visible
        if self.active_island_mode == 2 and self.current_state == self.STATE_EXPANDED:
            self._net_tick = getattr(self, "_net_tick", 0) + 1
            if self._net_tick >= 2:
                self._net_tick = 0
                self.network.refresh_async()

    # ==========================================
    # ANIMATIONS & STATE TRANSITIONS (144Hz Sub-Pixel Morph Engine)
    # ==========================================
    def _on_transition_finished(self):
        self._last_exp_mask = None
        if self.current_state == self.STATE_COLLAPSED:
            self.expanded_view.clearMask()
            self.expanded_view.hide()
            self.hud_view.hide()
            self.collapsed_view.show()
            cw, ch = self._collapsed_target_size()
            self._cur_w_f, self._cur_h_f = float(cw), float(ch)
            self._cur_r_f = float(self.COLLAPSED_RADIUS)
            self._current_size = QSize(cw, ch)
            self._set_pill_mask(cw, ch)
        elif self.current_state == self.STATE_HUD:
            self.expanded_view.clearMask()
            self.expanded_view.hide()
            self.collapsed_view.hide()
            self.hud_view.show()
            self._set_pill_mask(self.HUD_W, self.HUD_H)
        else:
            self.collapsed_view.hide()
            self.hud_view.hide()
            if hasattr(self, "_target_stack_h") and hasattr(self, "_target_exp_h"):
                self.island_stack.setFixedHeight(self._target_stack_h)
                self.expanded_view.setFixedSize(self.EXPANDED_W, self._target_exp_h)
            self.expanded_view.clearMask()
            self.expanded_view.show()
            self._set_pill_mask(self._current_size.width(), self._current_size.height())

    def _tick_morph(self):
        raw_p = min(1.0, max(0.0, (time.perf_counter() - self._morph_start_ts) / self._morph_dur))
        ease_p = 1.0 - pow(1.0 - raw_p, 3.6)
        w_f = self._anim_start_w + (self._anim_end_w - self._anim_start_w) * ease_p
        h_f = self._anim_start_h + (self._anim_end_h - self._anim_start_h) * ease_p
        r_f = self._anim_start_radius + (self._target_radius - self._anim_start_radius) * ease_p
        self._apply_morph_frame(w_f, h_f, r_f)
        if raw_p >= 1.0:
            self._morph_timer.stop()
            self._morph_active = False
            self._on_transition_finished()

    def transition_to(self, target_w, target_h, target_radius, state, view_mode):
        same_target = (
            (int(round(self._anim_end_w)) == target_w and int(round(self._anim_end_h)) == target_h)
            if self._morph_active
            else (int(round(self._cur_w_f)) == target_w and int(round(self._cur_h_f)) == target_h)
        )
        if self.current_state == state and same_target:
            return

        prev_state = self.current_state
        self.current_state = state
        self._target_radius = float(target_radius)
        self._anim_start_w = float(self._cur_w_f)
        self._anim_end_w = float(target_w)
        self._anim_start_h = float(self._cur_h_f)
        self._anim_end_h = float(target_h)
        self._anim_start_radius = float(self._cur_r_f)
        self._last_exp_mask = None

        if self._morph_timer.isActive():
            self._morph_timer.stop()

        if state in (self.STATE_EXPANDED, self.STATE_HUD) or (prev_state == self.STATE_COLLAPSED and state == self.STATE_COLLAPSED):
            self._set_pill_mask(max(target_w, self._current_size.width()), max(target_h, self._current_size.height()))

        if prev_state == self.STATE_EXPANDED and state == self.STATE_EXPANDED:
            self.collapsed_view.hide()
            self.hud_view.hide()
            self.expanded_view.show()
        elif state == self.STATE_HUD:
            self.expanded_view.hide()
            if prev_state == self.STATE_HUD:
                self.collapsed_view.hide()
                self.hud_view.show()
            else:
                self.collapsed_view.show()
                self.hud_view.hide()
        elif state == self.STATE_EXPANDED:
            self.hud_view.hide()
            self.collapsed_view.show()
            self.expanded_view.hide()
        elif prev_state == self.STATE_COLLAPSED:
            self.expanded_view.hide()
            self.hud_view.hide()
            self.collapsed_view.show()
        else:
            if prev_state == self.STATE_HUD:
                self.expanded_view.hide()
                self.collapsed_view.hide()
            else:
                self.hud_view.hide()
                self.expanded_view.show()
                self.collapsed_view.hide()

        if state == self.STATE_HUD or prev_state == self.STATE_HUD:
            duration_ms = 175
        elif prev_state == self.STATE_EXPANDED and state == self.STATE_EXPANDED:
            duration_ms = 185
        else:
            duration_ms = 240 if state == self.STATE_EXPANDED else 195

        self._morph_dur = duration_ms / 1000.0
        self._morph_start_ts = time.perf_counter()
        self._morph_active = True
        self._morph_timer.start(detect_display_frame_ms(self))

    def _is_cursor_inside_notch(self, global_pos=None):
        pos = global_pos if global_pos is not None else QCursor.pos()
        local_pos = self.mapFromGlobal(pos)
        if self.current_state == self.STATE_EXPANDED:
            pw = max(self._current_size.width(), self.EXPANDED_W)
            target_h, _ = self._expanded_target_heights()
            ph = max(self._current_size.height(), target_h)
            pad_x, pad_b = 6, 16
        elif self.current_state == self.STATE_HUD:
            pw = max(self._current_size.width(), self.HUD_W)
            ph = max(self._current_size.height(), self.HUD_H)
            pad_x, pad_b = 4, 12
        else:
            cw, ch = self._collapsed_target_size()
            pw = max(self._current_size.width(), cw)
            ph = max(self._current_size.height(), ch)
            pad_x, pad_b = 4, 12
        px = (self.width() - pw) // 2
        return QRect(px - pad_x, -10, pw + (pad_x * 2), ph + pad_b).contains(local_pos)

    def _sync_auto_collapse(self, cursor_pos=None):
        if self.current_state != self.STATE_EXPANDED or self.is_pinned:
            self._outside_since = None
            return
        now = time.time()
        # Allow open animation & hover settle grace to finish cleanly before auto-collapsing
        if getattr(self, "_morph_active", False) or now < getattr(self, "_hover_open_grace_until", 0.0):
            self._outside_since = None
            return

        app_dragging = False
        for sl in getattr(self, "_app_vol_sliders", []):
            try:
                if sl._slider_down:
                    app_dragging = True
                    break
            except RuntimeError:
                pass
        typing_search = bool(hasattr(self, "clip_search_input") and self.clip_search_input.hasFocus())
        dragging = (
            self.c_bright_slider.isSliderDown()
            or self.c_vol_slider.isSliderDown()
            or getattr(self.m_progress_widget, "_dragging", False)
            or app_dragging
            or typing_search
        )
        if dragging:
            self._outside_since = None
            self._programmatic_open_until = 0.0
            if self.collapse_timer.isActive():
                self.collapse_timer.stop()
            return

        if self._is_cursor_inside_notch(cursor_pos):
            self._outside_since = None
            self._programmatic_open_until = 0.0
            if self.collapse_timer.isActive():
                self.collapse_timer.stop()
            return

        if now < getattr(self, "_programmatic_open_until", 0.0):
            return

        if self._outside_since is None:
            self._outside_since = now
        elif (now - self._outside_since) >= (getattr(self, "_auto_collapse_ms", 180) / 1000.0):
            self._outside_since = None
            if self.collapse_timer.isActive():
                self.collapse_timer.stop()
            self.collapse_to_idle()

    def expand_to_notch(self, by_hover=False):
        self._outside_since = None
        if self.collapse_timer.isActive():
            self.collapse_timer.stop()
        if hasattr(self, "hud_timer") and self.hud_timer.isActive():
            self.hud_timer.stop()
        if hasattr(self, "hud_view"):
            self.hud_view.hide()
        if not by_hover and not self._is_cursor_inside_notch():
            self._programmatic_open_until = time.time() + 2.0
            self._hover_open_grace_until = 0.0
        else:
            self._programmatic_open_until = 0.0
            self._hover_open_grace_until = time.time() + 0.36
        target_h, stack_h = self._expanded_target_heights()
        if self.active_island_mode == 4 and hasattr(self, "audio_apps_layout"):
            self.audio.refresh_audio_hub_async()
        elif self.active_island_mode == 2:
            vol = self.audio.get_volume()
            if not self.c_vol_slider.isSliderDown():
                self.c_vol_slider.blockSignals(True)
                self.c_vol_slider.setValue(vol)
                self.c_vol_slider.blockSignals(False)

            b_val = self.display.get_brightness()
            if b_val is not None:
                if not self.c_bright_slider.isSliderDown():
                    self.c_bright_slider.blockSignals(True)
                    self.c_bright_slider.setValue(b_val)
                    self.c_bright_slider.blockSignals(False)
            self.network.refresh_async()
        self.transition_to(
            self.EXPANDED_W, target_h, self.EXPANDED_RADIUS,
            self.STATE_EXPANDED, 1
        )

    def collapse_to_idle(self):
        if self.is_pinned:
            return
        if hasattr(self, "clip_search_input") and self.clip_search_input.hasFocus():
            self.clip_search_input.clearFocus()
        self._outside_since = None
        self._programmatic_open_until = 0.0
        cw, ch = self._collapsed_target_size()
        self.transition_to(
            cw, ch, self.COLLAPSED_RADIUS,
            self.STATE_COLLAPSED, 0
        )

    def toggle_pin(self):
        self.is_pinned = not self.is_pinned
        self.pin_btn.set_pinned(self.is_pinned)

    def on_hotkey_triggered(self):
        if self.current_state in (self.STATE_COLLAPSED, self.STATE_HUD):
            self.expand_to_notch(by_hover=False)
            self.activateWindow()
            self.raise_()
        else:
            self.collapse_to_idle()

    # --- Mouse Events ---
    def enterEvent(self, event):
        self._outside_since = None
        if self.collapse_timer.isActive():
            self.collapse_timer.stop()
        if self.current_state in (self.STATE_COLLAPSED, self.STATE_HUD) and not self._is_cursor_inside_notch():
            super().enterEvent(event)
            return
        self._programmatic_open_until = 0.0
        if hasattr(self, "c_face_widget"):
            self.c_face_widget.trigger_hover()
        if hasattr(self, "exp_face_widget"):
            self.exp_face_widget.trigger_hover()
        if self.current_state != self.STATE_EXPANDED and getattr(self, "_open_on_hover", True):
            self.expand_to_notch(by_hover=True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self._is_cursor_inside_notch():
            super().leaveEvent(event)
            return

        if not self.is_pinned and self.current_state == self.STATE_EXPANDED:
            self._programmatic_open_until = 0.0
            self.collapse_timer.start(max(120, int(getattr(self, "_auto_collapse_ms", 180))))
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self.current_state in (self.STATE_COLLAPSED, self.STATE_HUD):
                self.expand_to_notch(by_hover=True)
        super().mousePressEvent(event)

    def dragEnterEvent(self, event):
        if AppleDropShelfWidget.can_accept_mime(event.mimeData()):
            self.switch_island_mode(6)
            if self.current_state != self.STATE_EXPANDED:
                self.expand_to_notch(by_hover=True)
            self._programmatic_open_until = time.time() + 1.5
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event):
        if hasattr(self, "drop_shelf") and self.drop_shelf.handle_mime_data(event.mimeData()):
            self.switch_island_mode(6)
            self._programmatic_open_until = time.time() + 1.5
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    # --- Apple Pure Black Paint Event with Bottom-Only Pure White Converging Border Lights ---
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        pw = float(getattr(self, "_cur_w_f", self._current_size.width()))
        ph = float(getattr(self, "_cur_h_f", self._current_size.height()))
        px = (float(self.width()) - pw) / 2.0
        radius = float(getattr(self, "_cur_r_f", self._current_radius))
        rect = QRectF(px + 0.5, 0.5, pw - 1.0, ph - 1.0)

        # 1. Translucent Frosted Liquid Glass Obsidian Body centered on fixed static canvas
        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, radius, radius)

        painter.save()
        painter.setClipPath(clip_path)

        glass_bg = QLinearGradient(px, 0, px, ph)
        glass_bg.setColorAt(0.0, QColor(26, 40, 68, 222))
        glass_bg.setColorAt(0.55, QColor(16, 26, 48, 230))
        glass_bg.setColorAt(1.0, QColor(10, 16, 30, 238))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(glass_bg))
        painter.drawRoundedRect(rect, radius, radius)

        # Bright Liquid Glass top specular reflection sheen
        sheen_h = min(28.0, ph * 0.48)
        sheen = QLinearGradient(px, 0, px, sheen_h)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 72))
        sheen.setColorAt(0.45, QColor(125, 211, 252, 28))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(QRectF(px, 0, pw, sheen_h), sheen)

        # Soft adaptive album-art / preset radial glow bloom inside the liquid glass
        g1 = self._glow_c1
        g2 = self._glow_c2
        glow_scale = getattr(self, "_glow_intensity", 1.0)
        has_music = getattr(self, "has_active_media", False)
        custom_theme = getattr(self, "_theme_preset", "auto") != "auto"
        if (has_music or custom_theme) and glow_scale > 0.01:
            bloom_r = max(90.0, pw * 0.56)
            base_alpha = 68 if (self.current_state == self.STATE_EXPANDED and self.active_island_mode == 0) else (38 if has_music else 28)
            bloom_alpha = min(210, int(base_alpha * glow_scale))
            bloom = QRadialGradient(QPointF(px + 34.0, ph * 0.58), bloom_r)
            bloom.setColorAt(0.0, QColor(g1.red(), g1.green(), g1.blue(), bloom_alpha))
            bloom.setColorAt(0.55, QColor(g2.red(), g2.green(), g2.blue(), int(bloom_alpha * 0.35)))
            bloom.setColorAt(1.0, QColor(g1.red(), g1.green(), g1.blue(), 0))
            painter.setBrush(QBrush(bloom))
            painter.drawRoundedRect(rect, radius, radius)

        # Brighter medium-paced circular liquid song-change ripple sweeping top-left -> down-right
        if self._song_wave_active:
            raw_p = min(1.0, max(0.0, (time.perf_counter() - self._song_wave_start) / self._song_wave_duration))
            ease_p = 0.5 - 0.5 * math.cos(raw_p * math.pi)
            fade = math.sin(raw_p * math.pi) ** 0.75
            origin = QPointF(px + 24.0, 18.0)
            max_r = math.hypot(pw, ph) + 52.0
            cur_r = max(10.0, max_r * ease_p)

            w_grad = QRadialGradient(origin, cur_r)
            inner_pos = max(0.0, 1.0 - (88.0 / cur_r))
            mid_pos = max(0.0, 1.0 - (38.0 / cur_r))
            w_peak = _lerp_qcolor(g1, QColor(255, 255, 255), 0.58)
            w_grad.setColorAt(0.0, QColor(g1.red(), g1.green(), g1.blue(), 0))
            w_grad.setColorAt(inner_pos, QColor(g1.red(), g1.green(), g1.blue(), int(54 * fade)))
            w_grad.setColorAt(mid_pos, QColor(w_peak.red(), w_peak.green(), w_peak.blue(), int(195 * fade)))
            w_grad.setColorAt(0.95, QColor(g2.red(), g2.green(), g2.blue(), int(140 * fade)))
            w_grad.setColorAt(1.0, QColor(g2.red(), g2.green(), g2.blue(), 0))
            painter.setBrush(QBrush(w_grad))
            painter.drawEllipse(origin, cur_r, cur_r)

        painter.restore()

        # Bright luminous adaptive/theme full-pill perimeter halo
        use_glow_tint = has_music or custom_theme
        halo_outer = _lerp_qcolor(QColor(56, 189, 248), g1, 0.72) if use_glow_tint else QColor(56, 189, 248)
        halo_mid = _lerp_qcolor(QColor(125, 211, 252), g1, 0.52) if use_glow_tint else QColor(125, 211, 252)
        outer_alpha = min(230, int(125 * glow_scale))
        mid_alpha = min(255, int(220 * max(0.35, glow_scale)))
        inner_alpha = min(255, int(255 * max(0.45, min(1.0, glow_scale + 0.25))))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if outer_alpha > 2:
            painter.setPen(QPen(QColor(halo_outer.red(), halo_outer.green(), halo_outer.blue(), outer_alpha), 3.4))
            painter.drawRoundedRect(rect, radius, radius)

        painter.setPen(QPen(QColor(halo_mid.red(), halo_mid.green(), halo_mid.blue(), mid_alpha), 2.0))
        painter.drawRoundedRect(rect, radius, radius)

        painter.setPen(QPen(QColor(255, 255, 255, inner_alpha), 1.15))
        painter.drawRoundedRect(rect, radius, radius)

        if self.current_state == self.STATE_COLLAPSED:
            # Bottom center white subtle indicator highlight
            hl_grad = QLinearGradient(px + pw * 0.38, 0, px + pw * 0.62, 0)
            hl_grad.setColorAt(0.0, QColor(255, 255, 255, 0))
            hl_grad.setColorAt(0.5, QColor(255, 255, 255, 255))
            hl_grad.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.setPen(QPen(hl_grad, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(px + pw * 0.42, ph - 0.8), QPointF(px + pw * 0.58, ph - 0.8))


class DynamicNotchApp:
    def __init__(self):
        # Enable 1ms Windows multimedia timer resolution to match 120/144Hz panels
        enable_high_res_timer()
        # PassThrough scale factor rounding policy prevents fractional scaling blur on 125%/150% screens
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        self.app = QApplication(sys.argv)
        self.app.setQuitOnLastWindowClosed(False)

        self.ipc = SingleInstanceBridge(self.app)
        self.ipc.command_received.connect(self._on_ipc_command)
        self.ipc.start_server()

        base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        icon_path = os.path.join(base_dir, "app_icon.ico")
        self.app_icon = QIcon(icon_path) if os.path.exists(icon_path) else QIcon()
        self.app.setWindowIcon(self.app_icon)

        self.customizer_win = None
        self.notch = AppleDynamicNotch()
        self.notch.restart_requested.connect(self.quit_app)
        self.notch.open_customizer_requested.connect(self.open_customizer)
        self.notch.show()

        self._bind_screen_signals()
        self.setup_tray()
        if "--customizer" in sys.argv[1:]:
            QTimer.singleShot(250, self.open_customizer)

    def _bind_screen_signals(self):
        self.app.screenAdded.connect(self._on_screens_changed)
        self.app.screenRemoved.connect(self._on_screens_changed)
        for scr in self.app.screens():
            try:
                scr.geometryChanged.connect(self._on_screens_changed)
            except Exception:
                pass

    def _on_screens_changed(self, *_args):
        for scr in self.app.screens():
            try:
                scr.geometryChanged.disconnect(self._on_screens_changed)
            except Exception:
                pass
            try:
                scr.geometryChanged.connect(self._on_screens_changed)
            except Exception:
                pass
        if hasattr(self, "notch"):
            self.notch.apply_centering()
        if getattr(self, "customizer_win", None) is not None and self.customizer_win.isVisible():
            self.customizer_win.sync_from_db()

    def _on_ipc_command(self, cmd):
        if cmd == "OPEN_CUSTOMIZER":
            self.open_customizer()
        else:
            self.notch.expand_to_notch(by_hover=False)
            self.notch.activateWindow()
            self.notch.raise_()

    def open_customizer(self):
        if self.customizer_win is None:
            self.customizer_win = NotchCustomizerWindow(self.notch, app_icon=self.app_icon)
        self.customizer_win.show_centered()

    def setup_tray(self):
        self.tray = QSystemTrayIcon(self.app_icon, self.app)
        self.tray.setToolTip("DynamicNotch — Windows Dynamic Island")

        menu = QMenu()

        open_action = QAction("Open Notch", self.app)
        open_action.triggered.connect(self.notch.expand_to_notch)
        menu.addAction(open_action)

        customize_action = QAction("Customize Notch...", self.app)
        customize_action.triggered.connect(self.open_customizer)
        menu.addAction(customize_action)

        menu.addSeparator()

        music_action = QAction("Music Mode", self.app)
        music_action.triggered.connect(lambda: (self.notch.expand_to_notch(), self.notch.switch_island_mode(0)))
        menu.addAction(music_action)

        clip_action = QAction("Clipboard", self.app)
        clip_action.triggered.connect(lambda: (self.notch.expand_to_notch(), self.notch.switch_island_mode(1)))
        menu.addAction(clip_action)

        controls_action = QAction("Controls", self.app)
        controls_action.triggered.connect(lambda: (self.notch.expand_to_notch(), self.notch.switch_island_mode(2)))
        menu.addAction(controls_action)

        audio_action = QAction("Audio Mixer", self.app)
        audio_action.triggered.connect(lambda: (self.notch.expand_to_notch(), self.notch.switch_island_mode(4)))
        menu.addAction(audio_action)

        timer_action = QAction("Focus Timer", self.app)
        timer_action.triggered.connect(lambda: (self.notch.expand_to_notch(), self.notch.switch_island_mode(5)))
        menu.addAction(timer_action)

        shelf_action = QAction("File Drop Shelf", self.app)
        shelf_action.triggered.connect(lambda: (self.notch.expand_to_notch(), self.notch.switch_island_mode(6)))
        menu.addAction(shelf_action)

        settings_action = QAction("Settings & Updates", self.app)
        settings_action.triggered.connect(lambda: (self.notch.expand_to_notch(), self.notch.switch_island_mode(3)))
        menu.addAction(settings_action)

        check_upd_action = QAction("Check for Updates", self.app)
        check_upd_action.triggered.connect(lambda: (self.notch.expand_to_notch(), self.notch.switch_island_mode(3), self.notch.check_for_updates(silent=False)))
        menu.addAction(check_upd_action)

        menu.addSeparator()

        quit_action = QAction("Quit Notch", self.app)
        quit_action.triggered.connect(self.quit_app)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.on_tray_activated)
        self.tray.show()

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.notch.current_state in (self.notch.STATE_COLLAPSED, self.notch.STATE_HUD):
                self.notch.expand_to_notch()
            else:
                self.notch.collapse_to_idle()

    def quit_app(self):
        if getattr(self, "_quitting", False):
            return
        self._quitting = True

        if getattr(self, "customizer_win", None) is not None:
            try:
                self.customizer_win._allow_immediate_close = True
                self.customizer_win.close()
                self.customizer_win.deleteLater()
            except Exception:
                pass

        # Stop visible HUD timers and hide UI immediately
        try:
            self.tray.hide()
        except Exception:
            pass
        for tname in ("wave_timer", "_morph_timer", "_song_wave_timer"):
            tmr = getattr(self.notch, tname, None)
            if tmr is not None and tmr.isActive():
                tmr.stop()
        try:
            self.notch.hide()
        except Exception:
            pass

        if hasattr(self, "ipc"):
            self.ipc.cleanup()
        self.notch.hotkey_svc.cleanup()

        # Phase 1: signal all background workers to stop concurrently before waiting
        telemetry = getattr(self.notch, "telemetry", None)
        if telemetry is not None:
            try:
                telemetry.setParent(None)
            except Exception:
                pass
            if hasattr(telemetry, "request_stop"):
                telemetry.request_stop()
        if hasattr(self.notch, "media_worker") and hasattr(self.notch.media_worker, "request_stop"):
            self.notch.media_worker.request_stop()
        if hasattr(self.notch, "network") and hasattr(self.notch.network, "request_stop"):
            self.notch.network.request_stop()
        if getattr(self.notch, "_update_checker", None):
            self.notch._update_checker.stop()
        if getattr(self.notch, "_update_downloader", None):
            self.notch._update_downloader.stop()

        # Phase 2: stop & wait for worker threads cleanly before destroying notch widgets
        if telemetry is not None and hasattr(telemetry, "stop"):
            telemetry.stop()
        if hasattr(self.notch, "audio") and hasattr(self.notch.audio, "cleanup"):
            self.notch.audio.cleanup()
        if hasattr(self.notch, "display") and hasattr(self.notch.display, "cleanup"):
            self.notch.display.cleanup()
        if hasattr(self.notch, "network") and hasattr(self.notch.network, "cleanup"):
            self.notch.network.cleanup()
        if hasattr(self.notch, "media_worker") and hasattr(self.notch.media_worker, "stop"):
            self.notch.media_worker.stop()
        if getattr(self.notch, "_update_checker", None) and self.notch._update_checker.isRunning():
            self.notch._update_checker.wait(1200)
        if getattr(self.notch, "_update_downloader", None) and self.notch._update_downloader.isRunning():
            self.notch._update_downloader.wait(1200)

        # Prevent Qt child-thread destruction aborts (~QThread while running) if a driver/WMI call stalls
        self._shutdown_orphans = []
        candidates = [
            telemetry,
            getattr(self.notch, "media_worker", None),
            getattr(getattr(self.notch, "audio", None), "_peak_worker", None),
            getattr(getattr(self.notch, "audio", None), "_hub_worker", None),
            getattr(getattr(self.notch, "display", None), "_set_worker", None),
            getattr(getattr(self.notch, "display", None), "_monitor", None),
            getattr(getattr(self.notch, "network", None), "_daemon", None),
        ]
        for w in candidates:
            if w is not None and hasattr(w, "isRunning") and w.isRunning():
                try:
                    w.blockSignals(True)
                    w.setParent(None)
                except Exception:
                    pass
                w.wait(1500)
                if w.isRunning():
                    self._shutdown_orphans.append(w)

        self.notch.close()
        self.notch.deleteLater()
        self.app.processEvents()
        disable_high_res_timer()
        self.app.quit()

    def run(self):
        return self.app.exec()


if __name__ == "__main__":
    ipc_cmd = "OPEN_CUSTOMIZER" if "--customizer" in sys.argv[1:] else "OPEN_NOTCH"
    if "--allow-duplicate" not in sys.argv[1:] and SingleInstanceBridge.notify_existing(ipc_cmd):
        sys.exit(0)
    app_instance = DynamicNotchApp()
    sys.exit(app_instance.run())
