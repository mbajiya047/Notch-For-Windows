import ctypes
from ctypes import wintypes
import math
import os
import threading
import time
import winreg
from multiprocessing.connection import Client, Listener

import psutil
from PyQt6.QtCore import QEvent, QObject, QThread, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import QApplication


class SingleInstanceBridge(QObject):
    """Prevents duplicate DynamicNotch instances via Windows named pipe IPC."""

    command_received = pyqtSignal(str)
    PIPE_NAME = r"\\.\pipe\DynamicNotch_SingleInstance_IPC_v1"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._server = None
        self._stop_event = threading.Event()
        self._thread = None

    @classmethod
    def notify_existing(cls, command="OPEN_NOTCH"):
        """If another instance is listening, sends command and returns True."""
        try:
            conn = Client(cls.PIPE_NAME, family="AF_PIPE")
            try:
                conn.send(str(command or "OPEN_NOTCH"))
            finally:
                conn.close()
            return True
        except Exception:
            return False

    def start_server(self):
        if self._server is not None:
            return True
        try:
            self._server = Listener(self.PIPE_NAME, family="AF_PIPE")
        except Exception:
            self._server = None
            return False

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._serve_loop, daemon=True)
        self._thread.start()
        return True

    def _serve_loop(self):
        while not self._stop_event.is_set() and self._server is not None:
            try:
                conn = self._server.accept()
                try:
                    msg = conn.recv()
                finally:
                    conn.close()
                if msg == "__STOP__":
                    break
                if isinstance(msg, str) and msg:
                    self.command_received.emit(msg)
            except Exception:
                if self._stop_event.is_set():
                    break
                time.sleep(0.05)

    def cleanup(self):
        self._stop_event.set()
        if self._server is not None:
            try:
                c = Client(self.PIPE_NAME, family="AF_PIPE")
                c.send("__STOP__")
                c.close()
            except Exception:
                pass
            try:
                self._server.close()
            except Exception:
                pass
            self._server = None


class SystemPower:
    """Reads Windows battery percentage, AC charge state, and remaining battery runtime."""

    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", wintypes.BYTE),
            ("BatteryFlag", wintypes.BYTE),
            ("BatteryLifePercent", wintypes.BYTE),
            ("SystemStatusFlag", wintypes.BYTE),
            ("BatteryLifeTime", wintypes.DWORD),
            ("BatteryFullLifeTime", wintypes.DWORD),
        ]

    @classmethod
    def get_detailed_status(cls):
        try:
            status = cls.SYSTEM_POWER_STATUS()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
                is_plugged = status.ACLineStatus == 1
                percent = min(100, int(status.BatteryLifePercent))
                life_sec = int(status.BatteryLifeTime)
                remaining_sec = None if (is_plugged or life_sec <= 0 or life_sec == 0xFFFFFFFF) else life_sec
                return is_plugged, percent, remaining_sec
        except Exception:
            pass
        return False, 100, None

    @classmethod
    def get_status(cls):
        is_plugged, pct, _ = cls.get_detailed_status()
        return is_plugged, pct

    @staticmethod
    def format_remaining(remaining_sec):
        if remaining_sec is None or remaining_sec <= 0:
            return ""
        mins = max(1, int(round(remaining_sec / 60.0)))
        hrs, rem = divmod(mins, 60)
        return f"{hrs}h {rem}m left" if hrs > 0 else f"{rem}m left"


class NetworkSpeedTracker:
    """Lightweight non-blocking network upload/download throughput sampler via psutil."""

    def __init__(self):
        self._last_ts = None
        self._last_sent = 0
        self._last_recv = 0
        try:
            c = psutil.net_io_counters()
            if c is not None:
                self._last_sent = int(c.bytes_sent)
                self._last_recv = int(c.bytes_recv)
                self._last_ts = time.monotonic()
        except Exception:
            pass

    def sample(self):
        """Returns (up_bytes_per_sec, down_bytes_per_sec)."""
        now = time.monotonic()
        try:
            c = psutil.net_io_counters()
            if c is None:
                return 0.0, 0.0
            cur_sent = int(c.bytes_sent)
            cur_recv = int(c.bytes_recv)
        except Exception:
            return 0.0, 0.0

        if self._last_ts is None:
            self._last_ts = now
            self._last_sent = cur_sent
            self._last_recv = cur_recv
            return 0.0, 0.0

        dt = now - self._last_ts
        if dt < 0.15:
            return 0.0, 0.0
        up_bps = max(0.0, (cur_sent - self._last_sent) / dt)
        down_bps = max(0.0, (cur_recv - self._last_recv) / dt)
        self._last_ts = now
        self._last_sent = cur_sent
        self._last_recv = cur_recv
        return up_bps, down_bps

    @staticmethod
    def format_compact(bps):
        if bps < 1024:
            return f"{int(bps)}B"
        kb = bps / 1024.0
        if kb < 1000:
            return f"{int(round(kb))}K"
        mb = kb / 1024.0
        if mb < 10:
            return f"{mb:.1f}M"
        return f"{int(round(mb))}M"


class QuickToolsController:
    """Windows 11 quick actions: Night Light, Do Not Disturb, Screen Snip, and Lock PC."""

    _NIGHT_LIGHT_KEY = (
        r"Software\Microsoft\Windows\CurrentVersion\CloudStore\Store\DefaultAccount\Current"
        r"\default$windows.data.bluelightreduction.bluelightreductionstate"
        r"\windows.data.bluelightreduction.bluelightreductionstate"
    )
    _NOTIF_SETTINGS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings"
    _TOAST_VALUE_NAME = "NOC_GLOBAL_SETTING_TOASTS_ENABLED"

    @staticmethod
    def launch_screen_snip():
        try:
            os.startfile("ms-screenclip:")
            return True
        except Exception:
            return False

    @staticmethod
    def lock_workstation():
        try:
            return bool(ctypes.windll.user32.LockWorkStation())
        except Exception:
            return False

    @classmethod
    def is_night_light_enabled(cls):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, cls._NIGHT_LIGHT_KEY) as k:
                data, _ = winreg.QueryValueEx(k, "Data")
            return len(data) > 24 and data[18] == 0x15 and data[23:25] == b"\x10\x00"
        except OSError:
            return False

    @classmethod
    def toggle_night_light(cls):
        """Toggles Windows Night Light CloudStore state cleanly; returns new bool state."""
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, cls._NIGHT_LIGHT_KEY, 0, winreg.KEY_READ | winreg.KEY_WRITE
            ) as k:
                raw, reg_type = winreg.QueryValueEx(k, "Data")
                data = bytearray(raw)
                currently_on = len(data) > 24 and data[18] == 0x15 and data[23:25] == b"\x10\x00"

                # Bump embedded CloudStore timestamp bytes so Windows shell picks up the change
                for pos in range(10, min(15, len(data))):
                    if data[pos] < 0xFF:
                        data[pos] += 1
                        break

                if currently_on:
                    new_data = bytearray(max(0, len(data) - 2))
                    if len(data) > 25:
                        new_data[:23] = data[:23]
                        new_data[23:] = data[25:]
                        if len(new_data) > 18:
                            new_data[18] = 0x13
                        winreg.SetValueEx(k, "Data", 0, reg_type, bytes(new_data))
                        return False
                elif len(data) >= 24:
                    new_data = bytearray(len(data) + 2)
                    new_data[:23] = data[:23]
                    new_data[23:25] = b"\x10\x00"
                    new_data[25:] = data[23:]
                    if len(new_data) > 18:
                        new_data[18] = 0x15
                    winreg.SetValueEx(k, "Data", 0, reg_type, bytes(new_data))
                    return True
        except OSError:
            pass
        try:
            os.startfile("ms-settings:nightlight")
        except Exception:
            pass
        return cls.is_night_light_enabled()

    @classmethod
    def is_dnd_enabled(cls):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, cls._NOTIF_SETTINGS_KEY) as k:
                val, _ = winreg.QueryValueEx(k, cls._TOAST_VALUE_NAME)
                return int(val) == 0
        except FileNotFoundError:
            return False
        except OSError:
            return False

    @classmethod
    def toggle_dnd(cls):
        """Toggles Windows desktop toast suppression (Do Not Disturb); returns new DND bool state."""
        cur_dnd = cls.is_dnd_enabled()
        new_dnd = not cur_dnd
        try:
            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, cls._NOTIF_SETTINGS_KEY, 0, winreg.KEY_WRITE
            ) as k:
                winreg.SetValueEx(k, cls._TOAST_VALUE_NAME, 0, winreg.REG_DWORD, 0 if new_dnd else 1)
            return new_dnd
        except OSError:
            return cur_dnd


class PrivacyMonitor:
    """Detects active Windows microphone and webcam access via CapabilityAccessManager ConsentStore."""

    _SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\{}"

    @staticmethod
    def _format_app_name(raw_key, is_nonpackaged=False):
        if is_nonpackaged:
            name = os.path.basename(raw_key.replace("#", "\\"))
            return name[:-4] if name.lower().endswith(".exe") else name
        base = raw_key.split("_")[0]
        return base.split(".")[-1] if "." in base else base

    @staticmethod
    def _is_entry_active(parent_key, sub_name):
        with winreg.OpenKey(parent_key, sub_name) as ak:
            try:
                start, _ = winreg.QueryValueEx(ak, "LastUsedTimeStart")
                stop, _ = winreg.QueryValueEx(ak, "LastUsedTimeStop")
                return bool(start and stop == 0)
            except FileNotFoundError:
                return False

    @classmethod
    def _scan_capability(cls, cap_name):
        apps = []
        subpath = cls._SUBKEY.format(cap_name)
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(root, subpath) as key:
                    n_sub, _, _ = winreg.QueryInfoKey(key)
                    for i in range(n_sub):
                        sub_name = winreg.EnumKey(key, i)
                        if sub_name == "NonPackaged":
                            with winreg.OpenKey(key, sub_name) as np_key:
                                n_np, _, _ = winreg.QueryInfoKey(np_key)
                                for j in range(n_np):
                                    app_key = winreg.EnumKey(np_key, j)
                                    if cls._is_entry_active(np_key, app_key):
                                        app = cls._format_app_name(app_key, is_nonpackaged=True)
                                        if app and app not in apps:
                                            apps.append(app)
                        elif cls._is_entry_active(key, sub_name):
                            app = cls._format_app_name(sub_name, is_nonpackaged=False)
                            if app and app not in apps:
                                apps.append(app)
            except OSError:
                pass
        return apps

    @classmethod
    def get_active_status(cls):
        try:
            return cls._scan_capability("microphone"), cls._scan_capability("webcam")
        except Exception:
            return [], []


class SystemTelemetryWorker(QThread):
    """Samples Power, Registry Privacy LEDs, Night Light/DND, and Network Speed off the GUI thread."""

    power_updated = pyqtSignal(bool, int, object)  # is_plugged, pct, rem_sec
    metrics_updated = pyqtSignal(list, list, float, float, bool, bool)  # mic, cam, up_bps, down_bps, night, dnd

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = True
        self._cond = threading.Condition()
        self._force_metrics = True

    def refresh_now(self):
        with self._cond:
            self._force_metrics = True
            self._cond.notify_all()

    def run(self):
        net_tracker = NetworkSpeedTracker()
        last_power = None
        tick = 0
        while self._running:
            plugged, pct, rem_sec = SystemPower.get_detailed_status()
            cur_power = (plugged, pct, rem_sec)
            if cur_power != last_power:
                last_power = cur_power
                self.power_updated.emit(plugged, pct, rem_sec)

            if self._force_metrics or (tick % 4) == 0:
                self._force_metrics = False
                mic_apps, cam_apps = PrivacyMonitor.get_active_status()
                up_bps, down_bps = net_tracker.sample()
                night_on = QuickToolsController.is_night_light_enabled()
                dnd_on = QuickToolsController.is_dnd_enabled()
                self.metrics_updated.emit(mic_apps, cam_apps, up_bps, down_bps, night_on, dnd_on)

            tick += 1
            with self._cond:
                if not self._running:
                    break
                self._cond.wait(timeout=0.25)

    def stop(self):
        self._running = False
        with self._cond:
            self._cond.notify_all()
        self.wait(1200)


_HIRES_ACTIVE = False


def enable_high_res_timer():
    """Enables 1ms Windows multimedia timer resolution so 120/144Hz Qt animations never quantize to 15.6ms."""
    global _HIRES_ACTIVE
    if not _HIRES_ACTIVE:
        try:
            ctypes.windll.winmm.timeBeginPeriod(1)
            _HIRES_ACTIVE = True
        except Exception:
            pass


def disable_high_res_timer():
    global _HIRES_ACTIVE
    if _HIRES_ACTIVE:
        try:
            ctypes.windll.winmm.timeEndPeriod(1)
        except Exception:
            pass
        _HIRES_ACTIVE = False


def detect_display_frame_ms(widget=None):
    """Returns adaptive frame interval in ms matched to monitor Hz (7ms @ 144Hz, 8ms @ 120Hz, 16ms @ 60Hz)."""
    hz = 60.0
    try:
        scr = widget.screen() if (widget is not None and hasattr(widget, "screen")) else None
        if scr is None:
            scr = QApplication.primaryScreen()
        if scr is not None:
            hz = max(60.0, min(165.0, float(scr.refreshRate() or 60.0)))
    except Exception:
        hz = 60.0
    return max(6, min(16, int(round(1000.0 / hz))))


def apply_dwm_rounded_card(widget, border_colorref=0x00F8BD38):
    """Applies native Windows 11 DWM GPU-composited rounded corners & subtle colored rim."""
    try:
        hwnd = int(widget.winId())
        dwmapi = ctypes.windll.dwmapi
        pref = wintypes.DWORD(2)  # DWMWCP_ROUND
        rc1 = dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        if border_colorref is not None:
            bcol = wintypes.DWORD(int(border_colorref))
            dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(bcol), ctypes.sizeof(bcol))
        return rc1 == 0
    except Exception:
        return False


def start_native_window_drag(widget):
    """Hands frameless window dragging directly to Windows DWM for native 144Hz smooth drag."""
    try:
        hwnd = int(widget.winId())
        user32 = ctypes.windll.user32
        user32.ReleaseCapture()
        user32.SendMessageW(hwnd, 0x0112, 0xF012, 0)  # WM_SYSCOMMAND, SC_MOVE | HTCAPTION
        return True
    except Exception:
        return False


class SmoothScrollController(QObject):
    """Exponential momentum wheel smoothing at monitor refresh rate for QScrollArea."""

    def __init__(self, scroll_area):
        super().__init__(scroll_area)
        self._sa = scroll_area
        self._target_y = 0.0
        self._cur_y = 0.0
        self._last_ts = 0.0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        scroll_area.installEventFilter(self)
        scroll_area.viewport().installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj in (self._sa, self._sa.viewport()) and event.type() == QEvent.Type.Wheel:
            sb = self._sa.verticalScrollBar()
            if sb is None or sb.maximum() <= 0:
                return False
            delta = event.pixelDelta().y()
            if delta == 0:
                delta = event.angleDelta().y() * 0.45
            if delta == 0:
                return False
            if not self._timer.isActive():
                self._cur_y = float(sb.value())
                self._target_y = float(sb.value())
                self._last_ts = time.perf_counter()
                self._timer.setInterval(detect_display_frame_ms(self._sa))
                self._timer.start()
            self._target_y = max(0.0, min(float(sb.maximum()), self._target_y - float(delta)))
            event.accept()
            return True
        return super().eventFilter(obj, event)

    def _tick(self):
        sb = self._sa.verticalScrollBar()
        if sb is None:
            self._timer.stop()
            return
        now = time.perf_counter()
        dt = max(0.001, min(0.05, now - self._last_ts))
        self._last_ts = now
        alpha = 1.0 - math.exp(-dt * 20.0)
        diff = self._target_y - self._cur_y
        if abs(diff) < 0.45:
            self._cur_y = self._target_y
            sb.setValue(int(round(self._cur_y)))
            self._timer.stop()
        else:
            self._cur_y += diff * alpha
            sb.setValue(int(round(self._cur_y)))


