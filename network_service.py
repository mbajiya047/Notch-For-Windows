import os
import re
import sys
import time
import queue
import ctypes
from ctypes import wintypes
import subprocess
import comtypes
from PyQt6.QtCore import QObject, pyqtSignal, QThread

class _BT_GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", wintypes.BYTE * 8)]


class _DEVPROPKEY(ctypes.Structure):
    _fields_ = [("fmtid", _BT_GUID), ("pid", wintypes.ULONG)]


_PKEY_BT_BATTERY = _DEVPROPKEY(
    _BT_GUID(0x104EA319, 0x6EE2, 0x4701, (wintypes.BYTE * 8)(0xBD, 0x47, 0x8D, 0xDB, 0xF4, 0x25, 0xBB, 0xE5)), 2
)
_PKEY_DEV_NAME = _DEVPROPKEY(
    _BT_GUID(0xB725F130, 0x47EF, 0x101A, (wintypes.BYTE * 8)(0xA5, 0xF1, 0x02, 0x60, 0x8C, 0x9E, 0xEB, 0xAC)), 10
)


def _normalize_bt_name(name):
    s = (name or "").strip().lower()
    if "(" in s and s.endswith(")"):
        s = s.split("(", 1)[1][:-1].strip()
    s = re.sub(r"^\d+-\s*", "", s)
    s = re.sub(r"\s+\+\d+$", "", s)
    for suf in (" hands-free ag", " hands-free hf", " hands-free", " avrcp transport", " stereo"):
        if s.endswith(suf):
            s = s[:-len(suf)].strip()
    return s


def get_bluetooth_battery_map():
    """Reads native Windows PnP Bluetooth HFP/BLE battery percentages in ~18ms via cfgmgr32."""
    out = {}
    try:
        cfgmgr32 = ctypes.windll.cfgmgr32
        for enum_name in ("BTHENUM", "BTHLEDevice"):
            sz = wintypes.ULONG(0)
            if cfgmgr32.CM_Get_Device_ID_List_SizeW(ctypes.byref(sz), enum_name, 0x100) != 0 or sz.value <= 0:
                continue
            buf = ctypes.create_unicode_buffer(sz.value)
            if cfgmgr32.CM_Get_Device_ID_ListW(enum_name, buf, sz.value, 0x100) != 0:
                continue
            for did in ctypes.wstring_at(buf, sz.value).split("\0"):
                if not did:
                    continue
                dn = wintypes.DWORD(0)
                if cfgmgr32.CM_Locate_DevNodeW(ctypes.byref(dn), did, 0) != 0:
                    continue
                pt, vb, vsz = wintypes.ULONG(0), wintypes.BYTE(0), wintypes.ULONG(1)
                if cfgmgr32.CM_Get_DevNode_PropertyW(dn, ctypes.byref(_PKEY_BT_BATTERY), ctypes.byref(pt), ctypes.byref(vb), ctypes.byref(vsz), 0) == 0:
                    pct = max(0, min(100, int(vb.value)))
                    nb = ctypes.create_unicode_buffer(256)
                    ns = wintypes.ULONG(512)
                    nt = wintypes.ULONG(0)
                    if cfgmgr32.CM_Get_DevNode_PropertyW(dn, ctypes.byref(_PKEY_DEV_NAME), ctypes.byref(nt), nb, ctypes.byref(ns), 0) == 0 and nb.value:
                        norm = _normalize_bt_name(nb.value)
                        if norm:
                            out[norm] = pct
    except Exception:
        pass
    return out


def match_bt_battery(device_name, bat_map):
    if not device_name or not bat_map:
        return None
    norm = _normalize_bt_name(device_name)
    if not norm:
        return None
    if norm in bat_map:
        return bat_map[norm]
    for k, pct in bat_map.items():
        if norm in k or k in norm:
            return pct
    return None

CLSID_RadioManager = comtypes.GUID("{581333F6-28DB-41BE-BC7A-FF201F12F3F6}")
IID_IRadioManager = comtypes.GUID("{DB3AFBFB-08E6-46C6-AA70-BF9A34C30AB7}")


def _set_airplane_mode(enable: bool) -> bool:
    """Sets Windows Airplane Mode natively via IRadioManager::SetSystemRadioState (0=AirplaneOn, 1=RadiosOn)."""
    try:
        ole32 = ctypes.windll.ole32
        ole32.CoInitialize(None)
        ptr = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            ctypes.byref(CLSID_RadioManager), None, 1 | 4,
            ctypes.byref(IID_IRadioManager), ctypes.byref(ptr)
        )
        if hr != 0 or not ptr.value:
            return False
        vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn_set = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int)(vtable[6])
        sys_radio_state = 0 if enable else 1
        hr_set = fn_set(ptr, sys_radio_state)
        fn_rel = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
        fn_rel(ptr)
        return hr_set == 0
    except Exception:
        return False


def _get_airplane_mode():
    """Reads Windows Airplane Mode via IRadioManager::GetSystemRadioState (returns True if AirplaneOn)."""
    try:
        ole32 = ctypes.windll.ole32
        ole32.CoInitialize(None)
        ptr = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            ctypes.byref(CLSID_RadioManager), None, 1 | 4,
            ctypes.byref(IID_IRadioManager), ctypes.byref(ptr)
        )
        if hr != 0 or not ptr.value:
            return None
        vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn_get = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(wintypes.BOOL), ctypes.POINTER(ctypes.c_int)
        )(vtable[5])
        state = ctypes.c_int()
        expl = wintypes.BOOL()
        reason = ctypes.c_int()
        hr_get = fn_get(ptr, ctypes.byref(state), ctypes.byref(expl), ctypes.byref(reason))
        fn_rel = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
        fn_rel(ptr)
        if hr_get == 0:
            return state.value == 0
    except Exception:
        pass
    return None


def _get_helper_path():
    script_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(script_dir, "network_helper.ps1")
    if not os.path.exists(path):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "network_helper.ps1")
    return path


def _parse_status_output(out):
    if "|||" in out:
        parts = out.split("|||")
        if len(parts) >= 6:
            wifi_on = parts[0].strip().lower() == "true"
            ssid = parts[1].strip()
            bt_on = parts[2].strip().lower() == "true"
            bt_device = parts[3].strip()
            airplane_on = parts[4].strip().lower() == "true"
            com_air = _get_airplane_mode()
            if com_air is not None:
                airplane_on = com_air
            hotspot_on = parts[5].strip().lower() == "true"
            return wifi_on, ssid, bt_on, bt_device, airplane_on, hotspot_on
    return None


class PersistentNetworkDaemonThread(QThread):
    """
    Runs a single warm PowerShell WinRT daemon over stdin/stdout pipes so
    all status polls & toggles run ~10x faster (~180-250ms) with zero process-spawn lag.
    """
    status_ready = pyqtSignal(bool, str, bool, str, bool, bool)
    battery_map_ready = pyqtSignal(dict, object)

    def __init__(self):
        super().__init__()
        self._cmd_queue = queue.Queue()
        self._running = True
        self._proc = None
        self._toggle_pending = 0

    def enqueue_status(self):
        if self._toggle_pending > 0:
            return
        self._cmd_queue.put(("status", None, None))

    def enqueue_toggle(self, target, desired_on):
        self._toggle_pending += 1
        self._cmd_queue.put(("toggle", target, desired_on))

    def _start_daemon_proc(self):
        helper = _get_helper_path()
        if not os.path.exists(helper):
            return None
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = subprocess.SW_HIDE
        proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", helper, "-Action", "daemon"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            startupinfo=startupinfo,
        )
        # Wait for READY handshake
        ready = proc.stdout.readline().strip()
        if ready == "READY":
            return proc
        try:
            proc.kill()
        except Exception:
            pass
        return None

    def _send_cmd(self, cmd_line):
        if self._proc is None or self._proc.poll() is not None:
            self._proc = self._start_daemon_proc()
        if self._proc is None:
            return ""
        try:
            self._proc.stdin.write(cmd_line + "\n")
            self._proc.stdin.flush()
            return self._proc.stdout.readline().strip()
        except Exception:
            try:
                self._proc.kill()
            except Exception:
                pass
            self._proc = None
            return ""

    def _emit_with_battery(self, parsed):
        wifi_on, ssid, bt_on, bt_device, airplane_on, hotspot_on = parsed
        bat_map = get_bluetooth_battery_map() if bt_on else {}
        bt_bat = match_bt_battery(bt_device, bat_map) if (bt_on and bt_device) else None
        self.battery_map_ready.emit(bat_map, bt_bat)
        self.status_ready.emit(wifi_on, ssid, bt_on, bt_device, airplane_on, hotspot_on)

    def run(self):
        self._proc = self._start_daemon_proc()
        while self._running:
            try:
                kind, target, desired = self._cmd_queue.get(timeout=0.4)
            except queue.Empty:
                continue

            if not self._running:
                break

            if kind == "status":
                # Coalesce multiple queued status polls into a single call
                while not self._cmd_queue.empty():
                    try:
                        nxt = self._cmd_queue.queue[0]
                        if nxt[0] == "status":
                            self._cmd_queue.get_nowait()
                        else:
                            break
                    except Exception:
                        break
                if self._toggle_pending > 0:
                    continue
                out = self._send_cmd("status")
                parsed = _parse_status_output(out)
                if parsed is not None and self._toggle_pending == 0:
                    self._emit_with_battery(parsed)
            elif kind == "toggle":
                try:
                    if target == "airplane":
                        _set_airplane_mode(desired)
                        time.sleep(0.45)
                        out = self._send_cmd("status")
                    else:
                        state_str = "on" if desired else "off"
                        out = self._send_cmd(f"toggle|{target}|{state_str}")
                    parsed = _parse_status_output(out)
                    if parsed is not None:
                        self._emit_with_battery(parsed)
                finally:
                    self._toggle_pending = max(0, self._toggle_pending - 1)

        # Shutdown daemon cleanly
        if self._proc is not None:
            try:
                self._proc.stdin.write("quit\n")
                self._proc.stdin.flush()
                self._proc.wait(timeout=0.35)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

    def request_stop(self):
        self._running = False
        try:
            self._cmd_queue.put_nowait(("stop", None, None))
        except Exception:
            pass
        proc = self._proc
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass

    def stop(self, wait_ms=3000):
        self.request_stop()
        return self.wait(wait_ms)


class NetworkController(QObject):
    status_updated = pyqtSignal(bool, str, bool, str, bool, bool)

    def __init__(self):
        super().__init__()
        self.wifi_on = True
        self.ssid = ""
        self.bt_on = True
        self.bt_device = ""
        self.bt_battery = None
        self._bt_battery_map = {}
        self.airplane_on = False
        self.hotspot_on = False
        self._daemon = PersistentNetworkDaemonThread()
        self._daemon.battery_map_ready.connect(self._on_battery_map_ready)
        self._daemon.status_ready.connect(self._on_status_ready)
        self._daemon.start()

    def _on_battery_map_ready(self, bat_map, bt_battery):
        self._bt_battery_map = dict(bat_map or {})
        self.bt_battery = bt_battery

    def match_device_battery(self, friendly_name):
        if not self.bt_on or not self.bt_device:
            return None
        return match_bt_battery(friendly_name, self._bt_battery_map)

    def refresh_async(self):
        self._daemon.enqueue_status()

    def _on_status_ready(self, wifi_on, ssid, bt_on, bt_device, airplane_on, hotspot_on):
        self.wifi_on = wifi_on
        self.ssid = ssid
        self.bt_on = bt_on
        self.bt_device = bt_device
        self.airplane_on = airplane_on
        self.hotspot_on = hotspot_on
        self.status_updated.emit(wifi_on, ssid, bt_on, bt_device, airplane_on, hotspot_on)

    def toggle_async(self, target, desired_on):
        self._daemon.enqueue_toggle(target, desired_on)

    def request_stop(self):
        if self._daemon.isRunning():
            self._daemon.request_stop()

    def cleanup(self):
        if self._daemon.isRunning():
            self._daemon.stop()
