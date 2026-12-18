import math
import os
import sys
import time
import winsound

from PyQt6.QtCore import Qt, QObject, QTimer, pyqtSignal, QPointF, QRectF
from PyQt6.QtGui import QColor, QPainter, QPen, QBrush, QFont, QFontMetricsF, QPainterPath, QCursor
from PyQt6.QtWidgets import QWidget, QLabel, QPushButton, QHBoxLayout, QVBoxLayout, QFrame

current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.insert(0, current_dir)

import database as db


def format_timer_seconds(total_secs):
    secs = max(0, int(math.ceil(total_secs))) if total_secs > 0 else 0
    hrs, rem = divmod(secs, 3600)
    mins, sec = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{sec:02d}"
    return f"{mins:02d}:{sec:02d}"


_MODE_META = {
    "focus": ("Focus", QColor(249, 115, 22), QColor(251, 146, 60)),
    "break": ("Break", QColor(16, 185, 129), QColor(52, 211, 153)),
    "stopwatch": ("Stopwatch", QColor(34, 211, 238), QColor(59, 130, 246)),
}


class FocusTimerController(QObject):
    """Drift-free Focus / Break countdown and Stopwatch controller."""

    ticked = pyqtSignal(bool, bool, str, str, float, str)  # running, show_badge, mode, time_txt, progress, status_txt
    finished = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mode = "focus"
        self._running = False
        self._target_secs = self._read_default_secs("focus")
        self._elapsed_base = 0.0
        self._started_mono = 0.0
        self._just_finished = False

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(250)
        self._tick_timer.timeout.connect(self._on_tick)

    @staticmethod
    def _read_default_secs(mode):
        if mode == "break":
            try:
                mins = max(1, min(60, int(db.get_setting("timer_break_min", "5"))))
            except ValueError:
                mins = 5
            return float(mins * 60)
        if mode == "focus":
            try:
                mins = max(1, min(180, int(db.get_setting("timer_focus_min", "25"))))
            except ValueError:
                mins = 25
            return float(mins * 60)
        return 0.0

    def current_elapsed(self):
        if self._running:
            return max(0.0, self._elapsed_base + (time.monotonic() - self._started_mono))
        return max(0.0, self._elapsed_base)

    def is_running(self):
        return self._running

    def mode(self):
        return self._mode

    def snapshot(self):
        elapsed = self.current_elapsed()
        if self._mode == "stopwatch":
            txt = format_timer_seconds(elapsed)
            prog = (elapsed % 60.0) / 60.0
            show_badge = self._running or elapsed > 0.2
            sub = "Running" if self._running else ("Paused" if elapsed > 0.2 else "Ready")
        else:
            rem = max(0.0, self._target_secs - elapsed)
            txt = format_timer_seconds(rem)
            prog = max(0.0, min(1.0, rem / max(1.0, self._target_secs)))
            show_badge = self._running or (0.2 < elapsed < self._target_secs)
            if self._just_finished and not self._running:
                sub = "Completed!"
            elif self._running:
                sub = f"{_MODE_META[self._mode][0]} active"
            elif elapsed > 0.2:
                sub = "Paused"
            else:
                sub = f"{int(round(self._target_secs / 60.0))}m preset"
        return self._running, show_badge, self._mode, txt, prog, sub

    def emit_snapshot(self):
        self.ticked.emit(*self.snapshot())

    def set_mode(self, mode):
        if mode not in _MODE_META:
            return
        self._running = False
        self._tick_timer.stop()
        self._mode = mode
        self._elapsed_base = 0.0
        self._just_finished = False
        self._target_secs = self._read_default_secs(mode)
        self.emit_snapshot()

    def reload_idle_presets(self):
        if not self._running and self._elapsed_base < 0.2 and self._mode in ("focus", "break"):
            self._target_secs = self._read_default_secs(self._mode)
            self.emit_snapshot()

    def adjust_minutes(self, delta_mins):
        if self._mode == "stopwatch":
            return
        new_target = max(60.0, min(180 * 60.0, self._target_secs + delta_mins * 60.0))
        self._target_secs = new_target
        if not self._running:
            self._elapsed_base = min(self._elapsed_base, max(0.0, new_target - 60.0))
        self._just_finished = False
        self.emit_snapshot()

    def start_pause(self):
        if self._running:
            self._elapsed_base = self.current_elapsed()
            self._running = False
            self._tick_timer.stop()
        else:
            if self._just_finished and self._mode != "stopwatch":
                self._elapsed_base = 0.0
            self._just_finished = False
            self._started_mono = time.monotonic()
            self._running = True
            self._tick_timer.start()
        self.emit_snapshot()

    def reset(self):
        self._running = False
        self._tick_timer.stop()
        self._elapsed_base = 0.0
        self._just_finished = False
        self._target_secs = self._read_default_secs(self._mode)
        self.emit_snapshot()

    def _on_tick(self):
        if not self._running:
            return
        elapsed = self.current_elapsed()
        if self._mode != "stopwatch" and elapsed >= self._target_secs:
            self._running = False
            self._tick_timer.stop()
            self._elapsed_base = self._target_secs
            self._just_finished = True
            try:
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            except Exception:
                pass
            self.emit_snapshot()
            self.finished.emit(self._mode)
            return
        self.emit_snapshot()


class AppleTimerProgressRing(QWidget):
    """Crisp circular countdown ring indicator."""

    def __init__(self, size=42, stroke=3.4, parent=None):
        super().__init__(parent)
        self._ring_size = size
        self._stroke = stroke
        self._progress = 1.0
        self._color = QColor(249, 115, 22)
        self.setFixedSize(size, size)

    def set_state(self, progress, color):
        self._progress = max(0.0, min(1.0, float(progress)))
        self._color = QColor(color)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pad = self._stroke * 0.8 + 1.0
        rect = QRectF(pad, pad, self.width() - 2 * pad, self.height() - 2 * pad)

        p.setPen(QPen(QColor(255, 255, 255, 42), self._stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect)

        if self._progress > 0.005:
            p.setPen(QPen(self._color, self._stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            span = int(round(-360.0 * 16.0 * self._progress))
            p.drawArc(rect, 90 * 16, span)


class AppleCollapsedTimerBadge(QWidget):
    """Compact mini progress ring + live ticking timer label inside the collapsed pill."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mode = "focus"
        self._time_txt = "25:00"
        self._progress = 1.0
        self._font = QFont("Segoe UI Variable Display", 9, QFont.Weight.Bold)
        self._font.setPointSizeF(9.5)
        self.setFixedSize(56, 16)
        self.hide()

    def set_timer_visual(self, show_badge, mode, time_txt, progress):
        self._mode = mode
        self._time_txt = time_txt
        self._progress = progress
        want_w = 64 if len(time_txt) > 5 else 54
        if self.width() != want_w:
            self.setFixedWidth(want_w)
        changed = (self.isVisible() != bool(show_badge))
        self.setVisible(bool(show_badge))
        self.update()
        return changed

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        _, c1, _ = _MODE_META.get(self._mode, _MODE_META["focus"])

        # Mini circular arc
        ring = QRectF(1.5, 2.0, 12.0, 12.0)
        p.setPen(QPen(QColor(255, 255, 255, 50), 1.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(ring)
        if self._progress > 0.01:
            p.setPen(QPen(c1, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(ring, 90 * 16, int(round(-360.0 * 16.0 * self._progress)))

        # Crisp vector time readout
        fm = QFontMetricsF(self._font)
        baseline = (self.height() + fm.ascent() - fm.descent()) / 2.0
        path = QPainterPath()
        path.addText(QPointF(17.0, baseline), self._font, self._time_txt)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor(255, 255, 255)))
        p.drawPath(path)


class AppleTimerIslandWidget(QWidget):
    """Expanded Focus / Break Timer & Stopwatch page inside DynamicNotch."""

    def __init__(self, controller: FocusTimerController, parent=None):
        super().__init__(parent)
        self.ctrl = controller
        self._mode_btns = {}
        self._build_ui()
        self.ctrl.ticked.connect(self._on_ticked)
        self._on_ticked(*self.ctrl.snapshot())

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(6)

        # Top Mode Bar + Nudge Controls
        top = QHBoxLayout()
        top.setSpacing(5)
        for key, (label, _, _) in _MODE_META.items():
            b = QPushButton(label)
            b.setFixedHeight(23)
            b.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            b.clicked.connect(lambda _c=False, m=key: self.ctrl.set_mode(m))
            top.addWidget(b)
            self._mode_btns[key] = b

        top.addStretch()

        self.minus_btn = QPushButton("-5m")
        self.plus_btn = QPushButton("+5m")
        for nb, delta in ((self.minus_btn, -5), (self.plus_btn, 5)):
            nb.setFixedSize(36, 23)
            nb.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            nb.clicked.connect(lambda _c=False, d=delta: self.ctrl.adjust_minutes(d))
            nb.setStyleSheet("""
                QPushButton {
                    background: rgba(24, 38, 66, 195); color: #CBD5E1;
                    border: 1px solid rgba(56, 189, 248, 80); border-radius: 10px;
                    font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 9.5px; font-weight: 700;
                }
                QPushButton:hover { background: rgba(38, 64, 110, 225); color: #FFFFFF; border-color: #BAE6FD; }
            """)
            top.addWidget(nb)
        root.addLayout(top)

        # Center Display Card
        card = QFrame()
        card.setFixedHeight(72)
        card.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 rgba(24, 42, 76, 195), stop:1 rgba(13, 22, 42, 215));
                border: 1px solid rgba(56, 189, 248, 100);
                border-radius: 16px;
            }
        """)
        cl = QHBoxLayout(card)
        cl.setContentsMargins(12, 8, 12, 8)
        cl.setSpacing(12)

        self.ring = AppleTimerProgressRing(size=44, stroke=3.8)
        cl.addWidget(self.ring)

        mid = QVBoxLayout()
        mid.setSpacing(0)
        self.time_lbl = QLabel("25:00")
        self.time_lbl.setStyleSheet(
            "background: transparent; border: none; color: #FFFFFF; "
            "font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; "
            "font-size: 24px; font-weight: 800;"
        )
        self.sub_lbl = QLabel("25m preset")
        self.sub_lbl.setStyleSheet(
            "background: transparent; border: none; color: #7DD3FC; "
            "font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; "
            "font-size: 10.5px; font-weight: 600;"
        )
        mid.addWidget(self.time_lbl)
        mid.addWidget(self.sub_lbl)
        cl.addLayout(mid, stretch=1)

        self.start_btn = QPushButton("Start")
        self.start_btn.setFixedSize(78, 34)
        self.start_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.start_btn.clicked.connect(self.ctrl.start_pause)
        cl.addWidget(self.start_btn)

        self.reset_btn = QPushButton("Reset")
        self.reset_btn.setFixedSize(58, 34)
        self.reset_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.reset_btn.clicked.connect(self.ctrl.reset)
        self.reset_btn.setStyleSheet("""
            QPushButton {
                background: rgba(30, 41, 59, 195); color: #CBD5E1;
                border: 1px solid rgba(148, 163, 184, 85); border-radius: 13px;
                font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10.5px; font-weight: 700;
            }
            QPushButton:hover { background: rgba(51, 65, 85, 225); color: #FFFFFF; border-color: #BAE6FD; }
        """)
        cl.addWidget(self.reset_btn)

        root.addWidget(card)

    def _on_ticked(self, running, _show_badge, mode, time_txt, progress, sub_txt):
        label, c1, c2 = _MODE_META.get(mode, _MODE_META["focus"])
        self.ring.set_state(progress, c1)
        self.time_lbl.setText(time_txt)
        self.sub_lbl.setText(f"{label} • {sub_txt}")
        self.start_btn.setText("Pause" if running else "Start")

        show_nudge = (mode != "stopwatch")
        self.minus_btn.setVisible(show_nudge)
        self.plus_btn.setVisible(show_nudge)

        self.start_btn.setStyleSheet(f"""
            QPushButton {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {c1.name()}, stop:1 {c2.name()});
                color: #FFFFFF; border: 1px solid rgba(255, 255, 255, 195); border-radius: 13px;
                font-family: 'Segoe UI Variable Display', -apple-system, sans-serif; font-size: 11px; font-weight: 700;
            }}
            QPushButton:hover {{ border: 1.5px solid #FFFFFF; }}
        """)

        for k, btn in self._mode_btns.items():
            active = (k == mode)
            if active:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {c1.name()}, stop:1 {c2.name()});
                        color: #FFFFFF; border: 1px solid #BAE6FD; border-radius: 11px;
                        font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
                        font-size: 10px; font-weight: 700; padding: 0 11px;
                    }}
                """)
            else:
                btn.setStyleSheet("""
                    QPushButton {
                        background: rgba(24, 38, 66, 175); color: #CBD5E1;
                        border: 1px solid rgba(56, 189, 248, 65); border-radius: 11px;
                        font-family: 'Segoe UI Variable Text', -apple-system, sans-serif;
                        font-size: 10px; font-weight: 600; padding: 0 11px;
                    }
                    QPushButton:hover { background: rgba(38, 64, 110, 215); color: #FFFFFF; }
                """)
