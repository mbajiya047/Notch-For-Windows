import threading
import time
import pythoncom
from PyQt6.QtCore import QObject, pyqtSignal, QThread
from PyQt6.QtGui import QGuiApplication


class BrightnessSetWorker(QThread):
    def __init__(self):
        super().__init__()
        self._target = None
        self._cond = threading.Condition()
        self._running = True

    def set_target(self, val):
        with self._cond:
            self._target = int(val)
            self._cond.notify()

    def run(self):
        pythoncom.CoInitialize()
        wmi_conn = None
        try:
            import wmi
            wmi_conn = wmi.WMI(namespace="wmi")
        except Exception:
            wmi_conn = None

        import screen_brightness_control as sbc
        try:
            while self._running:
                target = None
                with self._cond:
                    while self._target is None and self._running:
                        self._cond.wait(timeout=0.5)
                    if not self._running:
                        break
                    target = self._target
                    self._target = None

                if target is not None:
                    done = False
                    if wmi_conn is not None:
                        try:
                            methods = wmi_conn.WmiMonitorBrightnessMethods()
                            if methods:
                                methods[0].WmiSetBrightness(int(target), 0)
                                done = True
                        except Exception:
                            pass
                    if not done:
                        try:
                            sbc.set_brightness(target, display=0)
                        except Exception:
                            pass
        finally:
            pythoncom.CoUninitialize()

    def stop(self):
        self._running = False
        with self._cond:
            self._cond.notify_all()
        self.wait(1000)


class BrightnessMonitorThread(QThread):
    brightness_polled = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self._running = True
        self.last_brightness = None

    def run(self):
        pythoncom.CoInitialize()
        watcher = None
        wmi_err_type = None
        try:
            import wmi
            c = wmi.WMI(namespace="wmi")
            watcher = c.WmiMonitorBrightnessEvent.watch_for(notification_type="Creation")
            wmi_err_type = wmi.x_wmi_timed_out
        except Exception:
            watcher = None

        try:
            if watcher is not None:
                # Event-driven instant WMI brightness listener (~0ms latency)
                while self._running:
                    try:
                        ev = watcher(timeout_ms=500)
                        val = int(ev.Brightness)
                        if val != self.last_brightness:
                            self.last_brightness = val
                            self.brightness_polled.emit(val)
                    except wmi_err_type:
                        continue
                    except Exception:
                        time.sleep(0.5)
            else:
                # Fallback fast polling
                import screen_brightness_control as sbc
                while self._running:
                    for _ in range(5):
                        if not self._running:
                            return
                        time.sleep(0.1)
                    try:
                        b = sbc.get_brightness(display=0)
                        val = b[0] if isinstance(b, list) else b
                        if val is not None:
                            val = int(val)
                            if val != self.last_brightness:
                                self.last_brightness = val
                                self.brightness_polled.emit(val)
                    except Exception:
                        pass
        finally:
            pythoncom.CoUninitialize()

    def stop(self):
        self._running = False
        self.wait(1500)


class DisplayController(QObject):
    brightness_changed = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.brightness_available = True
        self._cached_brightness = 80
        self._set_worker = BrightnessSetWorker()
        self._monitor = BrightnessMonitorThread()
        self._monitor.brightness_polled.connect(self._on_polled_brightness)
        self._init_brightness()

    def _init_brightness(self):
        try:
            import screen_brightness_control as sbc
            b = sbc.get_brightness(display=0)
            if b is not None:
                val = b[0] if isinstance(b, list) else b
                if val is not None:
                    self.brightness_available = True
                    self._cached_brightness = int(val)
                    self._monitor.last_brightness = int(val)
                    self._set_worker.start()
                    self._monitor.start()
                    return
            self.brightness_available = False
        except Exception:
            self.brightness_available = False

    def _on_polled_brightness(self, val):
        if val != self._cached_brightness:
            self._cached_brightness = val
            self.brightness_changed.emit(val)

    def get_cached_brightness(self):
        return self._cached_brightness

    def get_brightness(self):
        return self._cached_brightness

    def set_brightness(self, value):
        if not self.brightness_available:
            return False, "Brightness control is not available on this display."
        val = max(0, min(100, int(value)))
        self._cached_brightness = val
        self._monitor.last_brightness = val
        self._set_worker.set_target(val)
        return True, f"{val}%"

    def set_brightness_async(self, value):
        return self.set_brightness(value)

    def cleanup(self):
        if self._set_worker.isRunning():
            self._set_worker.stop()
        if self._monitor.isRunning():
            self._monitor.stop()

    @staticmethod
    def get_screens_info():
        screens = QGuiApplication.screens()
        info = []
        for i, sc in enumerate(screens):
            geom = sc.geometry()
            is_primary = (sc == QGuiApplication.primaryScreen())
            info.append({
                "index": i,
                "name": sc.name(),
                "width": geom.width(),
                "height": geom.height(),
                "x": geom.x(),
                "y": geom.y(),
                "is_primary": is_primary
            })
        return info

    @staticmethod
    def get_notch_position(notch_width, notch_height, display_mode="primary"):
        screens = QGuiApplication.screens()
        target_screen = QGuiApplication.primaryScreen()
        if display_mode != "primary" and len(screens) > 1:
            for s in screens:
                if s != QGuiApplication.primaryScreen():
                    target_screen = s
                    break

        geom = target_screen.geometry()
        x = geom.x() + (geom.width() - notch_width) // 2
        y = geom.y()
        return x, y
