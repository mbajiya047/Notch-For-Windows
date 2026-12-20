import ctypes
from ctypes import wintypes
import math
import os
import struct
import threading
import time
import uuid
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


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


class _DEVPROPKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", wintypes.ULONG)]


class _SERVICE_STATUS_PROCESS(ctypes.Structure):
    _fields_ = [
        ("dwServiceType", wintypes.DWORD),
        ("dwCurrentState", wintypes.DWORD),
        ("dwControlsAccepted", wintypes.DWORD),
        ("dwWin32ExitCode", wintypes.DWORD),
        ("dwServiceSpecificExitCode", wintypes.DWORD),
        ("dwCheckPoint", wintypes.DWORD),
        ("dwWaitHint", wintypes.DWORD),
        ("dwProcessId", wintypes.DWORD),
        ("dwServiceFlags", wintypes.DWORD),
    ]


def _make_guid(guid_str):
    raw = uuid.UUID(guid_str).bytes_le
    d1, d2, d3 = struct.unpack_from("<IHH", raw, 0)
    return _GUID(d1, d2, d3, (ctypes.c_ubyte * 8)(*raw[8:]))


class PrivacyMonitor:
    """Detects active Windows camera & microphone access via Registry, CfgMgr32 device power, FrameServer & CoreAudio."""

    _SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\{}"
    _KSCAT_VIDEO_CAMERA = _make_guid("{E5323777-F976-4F5B-9B55-B94699C46E44}")
    _CAMERA_CLASS_GUID = "{CA3E7AB9-B4C3-4AE6-8251-579EF933890F}"
    _DEVPKEY_POWER_DATA = _DEVPROPKEY(_make_guid("{A45C254E-DF1C-4EFD-8020-67D146A850E0}"), 32)
    _DEVPKEY_FRIENDLY_NAME = _DEVPROPKEY(_make_guid("{A45C254E-DF1C-4EFD-8020-67D146A850E0}"), 14)
    _DEVPKEY_INSTANCE_ID = _DEVPROPKEY(_make_guid("{78C34FC8-104A-4ACA-9EA4-524D52996E57}"), 256)
    _win32_ready = False
    _cfg = None
    _advapi = None
    _tls = threading.local()

    @classmethod
    def _ensure_win32_apis(cls):
        if cls._win32_ready:
            return
        # Private WinDLL handles prevent mutating global windll argtypes used by network_service.py
        cfg = ctypes.WinDLL("cfgmgr32")
        cfg.CM_Get_Device_Interface_List_SizeW.argtypes = [ctypes.POINTER(wintypes.ULONG), ctypes.POINTER(_GUID), wintypes.LPCWSTR, wintypes.ULONG]
        cfg.CM_Get_Device_Interface_List_SizeW.restype = wintypes.ULONG
        cfg.CM_Get_Device_Interface_ListW.argtypes = [ctypes.POINTER(_GUID), wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.ULONG, wintypes.ULONG]
        cfg.CM_Get_Device_Interface_ListW.restype = wintypes.ULONG
        cfg.CM_Get_Device_Interface_PropertyW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(_DEVPROPKEY), ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p, ctypes.POINTER(wintypes.ULONG), wintypes.ULONG]
        cfg.CM_Get_Device_Interface_PropertyW.restype = wintypes.ULONG
        cfg.CM_Get_Device_ID_List_SizeW.argtypes = [ctypes.POINTER(wintypes.ULONG), wintypes.LPCWSTR, wintypes.ULONG]
        cfg.CM_Get_Device_ID_List_SizeW.restype = wintypes.ULONG
        cfg.CM_Get_Device_ID_ListW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.ULONG, wintypes.ULONG]
        cfg.CM_Get_Device_ID_ListW.restype = wintypes.ULONG
        cfg.CM_Locate_DevNodeW.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.LPCWSTR, wintypes.ULONG]
        cfg.CM_Locate_DevNodeW.restype = wintypes.ULONG
        cfg.CM_Get_DevNode_PropertyW.argtypes = [wintypes.DWORD, ctypes.POINTER(_DEVPROPKEY), ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p, ctypes.POINTER(wintypes.ULONG), wintypes.ULONG]
        cfg.CM_Get_DevNode_PropertyW.restype = wintypes.ULONG

        advapi = ctypes.WinDLL("advapi32")
        advapi.OpenSCManagerW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        advapi.OpenSCManagerW.restype = wintypes.HANDLE
        advapi.OpenServiceW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD]
        advapi.OpenServiceW.restype = wintypes.HANDLE
        advapi.QueryServiceStatusEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        advapi.QueryServiceStatusEx.restype = wintypes.BOOL
        advapi.CloseServiceHandle.argtypes = [wintypes.HANDLE]
        advapi.CloseServiceHandle.restype = wintypes.BOOL

        cls._cfg = cfg
        cls._advapi = advapi
        cls._win32_ready = True

    @staticmethod
    def _format_app_name(raw_key, is_nonpackaged=False):
        if is_nonpackaged:
            name = os.path.basename(raw_key.replace("#", "\\"))
            return name[:-4] if name.lower().endswith(".exe") else name
        base = raw_key.split("_")[0]
        return base.split(".")[-1] if "." in base else base

    @staticmethod
    def _is_entry_active(parent_key, sub_name):
        with winreg.OpenKey(parent_key, sub_name, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as ak:
            try:
                start, _ = winreg.QueryValueEx(ak, "LastUsedTimeStart")
            except FileNotFoundError:
                return False
            if not start:
                return False
            try:
                stop, _ = winreg.QueryValueEx(ak, "LastUsedTimeStop")
            except FileNotFoundError:
                stop = 0
            return stop == 0 or start > stop

    @classmethod
    def _scan_capability(cls, cap_name):
        apps = []
        subpath = cls._SUBKEY.format(cap_name)
        flags = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(root, subpath, 0, flags) as key:
                    n_sub, _, _ = winreg.QueryInfoKey(key)
                    for i in range(n_sub):
                        sub_name = winreg.EnumKey(key, i)
                        if sub_name == "NonPackaged":
                            with winreg.OpenKey(key, sub_name, 0, flags) as np_key:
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
    def _detect_hardware_cameras(cls):
        """Returns (active_camera_names, has_d3_capable_camera) via CfgMgr32 PnP power state."""
        cls._ensure_win32_apis()
        cfg = cls._cfg
        dev_ids = []
        seen = set()

        bl = wintypes.ULONG(0)
        if cfg.CM_Get_Device_Interface_List_SizeW(ctypes.byref(bl), ctypes.byref(cls._KSCAT_VIDEO_CAMERA), None, 0) == 0 and bl.value > 1:
            ibuf = ctypes.create_unicode_buffer(bl.value)
            if cfg.CM_Get_Device_Interface_ListW(ctypes.byref(cls._KSCAT_VIDEO_CAMERA), None, ibuf, bl.value, 0) == 0:
                for iface in ibuf[:bl.value].split("\x00"):
                    if not iface:
                        continue
                    pt, sz = wintypes.ULONG(0), wintypes.ULONG(0)
                    cfg.CM_Get_Device_Interface_PropertyW(iface, ctypes.byref(cls._DEVPKEY_INSTANCE_ID), ctypes.byref(pt), None, ctypes.byref(sz), 0)
                    if sz.value >= 2:
                        dbuf = ctypes.create_unicode_buffer(sz.value // 2 + 1)
                        if cfg.CM_Get_Device_Interface_PropertyW(iface, ctypes.byref(cls._DEVPKEY_INSTANCE_ID), ctypes.byref(pt), dbuf, ctypes.byref(sz), 0) == 0 and dbuf.value:
                            key_l = dbuf.value.lower()
                            if key_l not in seen:
                                seen.add(key_l)
                                dev_ids.append(dbuf.value)

        id_len = wintypes.ULONG(0)
        if cfg.CM_Get_Device_ID_List_SizeW(ctypes.byref(id_len), cls._CAMERA_CLASS_GUID, 0x200) == 0 and id_len.value > 1:
            cbuf = ctypes.create_unicode_buffer(id_len.value)
            if cfg.CM_Get_Device_ID_ListW(cls._CAMERA_CLASS_GUID, cbuf, id_len.value, 0x200) == 0:
                for did in cbuf[:id_len.value].split("\x00"):
                    if did and did.lower() not in seen:
                        seen.add(did.lower())
                        dev_ids.append(did)

        active_names = []
        has_d3_cam = False
        for did in dev_ids:
            dn = wintypes.DWORD(0)
            if cfg.CM_Locate_DevNodeW(ctypes.byref(dn), did, 0) != 0:
                continue
            pt, psz = wintypes.ULONG(0), wintypes.ULONG(0)
            cfg.CM_Get_DevNode_PropertyW(dn, ctypes.byref(cls._DEVPKEY_POWER_DATA), ctypes.byref(pt), None, ctypes.byref(psz), 0)
            if psz.value < 12:
                continue
            pbuf = (ctypes.c_ubyte * psz.value)()
            if cfg.CM_Get_DevNode_PropertyW(dn, ctypes.byref(cls._DEVPKEY_POWER_DATA), ctypes.byref(pt), pbuf, ctypes.byref(psz), 0) != 0:
                continue
            _pd_sz, pwr_state, caps = struct.unpack_from("<3I", bytes(pbuf[:12]), 0)
            d3_supported = bool(caps & 0x8)
            if d3_supported:
                has_d3_cam = True
            if d3_supported and pwr_state == 1:  # PowerDeviceD0 (actively streaming)
                nsz = wintypes.ULONG(0)
                name = "Camera"
                cfg.CM_Get_DevNode_PropertyW(dn, ctypes.byref(cls._DEVPKEY_FRIENDLY_NAME), ctypes.byref(pt), None, ctypes.byref(nsz), 0)
                if nsz.value >= 2:
                    nbuf = ctypes.create_unicode_buffer(nsz.value // 2 + 1)
                    if cfg.CM_Get_DevNode_PropertyW(dn, ctypes.byref(cls._DEVPKEY_FRIENDLY_NAME), ctypes.byref(pt), nbuf, ctypes.byref(nsz), 0) == 0 and nbuf.value:
                        name = nbuf.value.strip()
                if name not in active_names:
                    active_names.append(name)
        return active_names, has_d3_cam

    @classmethod
    def _is_frameserver_running(cls):
        cls._ensure_win32_apis()
        advapi = cls._advapi
        scm = advapi.OpenSCManagerW(None, None, 0x0001)
        if not scm:
            return False
        svc = None
        try:
            svc = advapi.OpenServiceW(scm, "FrameServer", 0x0004)
            if not svc:
                return False
            ssp = _SERVICE_STATUS_PROCESS()
            need = wintypes.DWORD(0)
            if advapi.QueryServiceStatusEx(svc, 0, ctypes.byref(ssp), ctypes.sizeof(ssp), ctypes.byref(need)):
                return ssp.dwCurrentState == 4  # SERVICE_RUNNING
            return False
        finally:
            if svc:
                advapi.CloseServiceHandle(svc)
            advapi.CloseServiceHandle(scm)

    @classmethod
    def release_thread_com(cls):
        """Releases cached thread-local CoreAudio COM references before CoUninitialize."""
        cls._tls.mic_dev_enum = None

    @classmethod
    def _detect_active_mic_sessions(cls):
        """Detects active Windows CoreAudio microphone capture sessions when Registry tracking lags."""
        apps = []
        ad_hoc_com = False
        try:
            import comtypes
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioSessionManager2, IAudioSessionControl2

            dev_enum = getattr(cls._tls, "mic_dev_enum", None)
            if dev_enum is None:
                try:
                    dev_enum = AudioUtilities.GetDeviceEnumerator()
                except comtypes.COMError as ce:
                    # CO_E_NOTINITIALIZED (-2147221008) when invoked off a COM-initialized worker thread
                    if getattr(ce, "hresult", None) == -2147221008:
                        comtypes.CoInitialize()
                        ad_hoc_com = True
                        dev_enum = AudioUtilities.GetDeviceEnumerator()
                    else:
                        return apps
                cls._tls.mic_dev_enum = dev_enum

            for role in (0, 1):  # eConsole, eCommunications
                try:
                    mic_dev = dev_enum.GetDefaultAudioEndpoint(1, role)
                    if not mic_dev:
                        continue
                    unk = mic_dev.Activate(IAudioSessionManager2._iid_, CLSCTX_ALL, None)
                    if not unk:
                        continue
                    mgr = unk.QueryInterface(IAudioSessionManager2)
                    enum = mgr.GetSessionEnumerator()
                    if not enum:
                        continue
                    count = int(enum.GetCount() or 0)
                    for i in range(count):
                        sess = enum.GetSession(i)
                        if not sess or sess.GetState() != 1:  # AudioSessionStateActive
                            continue
                        ctrl2 = sess.QueryInterface(IAudioSessionControl2)
                        pid = int(ctrl2.GetProcessId() or 0)
                        if pid <= 0:
                            continue
                        try:
                            name = psutil.Process(pid).name()
                            clean = name[:-4] if name.lower().endswith(".exe") else name
                        except Exception:
                            clean = "Microphone"
                        if clean and clean not in apps:
                            apps.append(clean)
                except comtypes.COMError as ce:
                    # Drop possibly stale enumerator on device topology changes (keep valid eConsole errors benign)
                    if getattr(ce, "hresult", None) not in (-2147023728,):  # E_NOTFOUND (no mic connected)
                        cls._tls.mic_dev_enum = None
                except Exception:
                    pass
        except Exception:
            cls._tls.mic_dev_enum = None
        finally:
            if ad_hoc_com:
                cls._tls.mic_dev_enum = None
                try:
                    import comtypes
                    comtypes.CoUninitialize()
                except Exception:
                    pass
        return apps

    @classmethod
    def get_active_status(cls):
        try:
            mic_apps = cls._scan_capability("microphone")
            for a in cls._detect_active_mic_sessions():
                if a not in mic_apps:
                    mic_apps.append(a)

            cam_apps = cls._scan_capability("webcam")
            hw_cams, _has_d3_cam = cls._detect_hardware_cameras()
            if hw_cams and not cam_apps:
                cam_apps.extend(hw_cams)
            elif not cam_apps and cls._is_frameserver_running():
                cam_apps.append("Camera")
            return mic_apps, cam_apps
        except Exception:
            return [], []


class SystemTelemetryWorker(QThread):
    """Samples Power, Privacy LEDs, Night Light/DND, and Network Speed off the GUI thread."""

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
        com_inited = False
        try:
            import comtypes
            comtypes.CoInitialize()
            com_inited = True
        except Exception:
            pass

        try:
            net_tracker = NetworkSpeedTracker()
            last_power = None
            tick = 0
            while self._running:
                plugged, pct, rem_sec = SystemPower.get_detailed_status()
                cur_power = (plugged, pct, rem_sec)
                if cur_power != last_power:
                    last_power = cur_power
                    self.power_updated.emit(plugged, pct, rem_sec)

                if self._force_metrics or (tick % 2) == 0:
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
        finally:
            PrivacyMonitor.release_thread_com()
            if com_inited:
                try:
                    import comtypes
                    comtypes.CoUninitialize()
                except Exception:
                    pass

    def request_stop(self):
        self._running = False
        with self._cond:
            self._cond.notify_all()

    def stop(self, wait_ms=3000):
        self.request_stop()
        return self.wait(wait_ms)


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


_DWM_API = None
_USER32_DRAG_API = None


def _get_dwm_api():
    global _DWM_API
    if _DWM_API is None:
        lib = ctypes.WinDLL("dwmapi")
        lib.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        lib.DwmSetWindowAttribute.restype = ctypes.c_long
        _DWM_API = lib
    return _DWM_API


def _get_user32_drag_api():
    global _USER32_DRAG_API
    if _USER32_DRAG_API is None:
        lib = ctypes.WinDLL("user32")
        lib.ReleaseCapture.argtypes = []
        lib.ReleaseCapture.restype = wintypes.BOOL
        lib.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        lib.SendMessageW.restype = ctypes.c_ssize_t
        _USER32_DRAG_API = lib
    return _USER32_DRAG_API


def apply_dwm_rounded_card(widget, border_colorref=0x00F8BD38):
    """Applies native Windows 11 DWM GPU-composited rounded corners & subtle colored rim."""
    try:
        hwnd = wintypes.HWND(int(widget.winId()))
        dwmapi = _get_dwm_api()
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
        hwnd = wintypes.HWND(int(widget.winId()))
        user32 = _get_user32_drag_api()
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
        scroll_area.destroyed.connect(self._on_sa_destroyed)
        scroll_area.installEventFilter(self)
        scroll_area.viewport().installEventFilter(self)

    def _on_sa_destroyed(self, *_args):
        self._sa = None
        if self._timer.isActive():
            self._timer.stop()

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Type.Wheel or self._sa is None:
            return False
        try:
            sa = self._sa
            if obj not in (sa, sa.viewport()):
                return False
            sb = sa.verticalScrollBar()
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
                self._timer.setInterval(detect_display_frame_ms(sa))
                self._timer.start()
            self._target_y = max(0.0, min(float(sb.maximum()), self._target_y - float(delta)))
            event.accept()
            return True
        except RuntimeError:
            self._sa = None
            if self._timer.isActive():
                self._timer.stop()
            return False

    def _tick(self):
        if self._sa is None:
            self._timer.stop()
            return
        try:
            sb = self._sa.verticalScrollBar()
        except RuntimeError:
            self._sa = None
            self._timer.stop()
            return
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


