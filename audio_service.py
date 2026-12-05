import sys
import time
import ctypes
import os
import threading
import subprocess
import tempfile
import hashlib
import json
import urllib.request
import urllib.parse
from PyQt6.QtCore import QObject, pyqtSignal, QThread

from comtypes import COMObject
try:
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation, IAudioEndpointVolumeCallback
except Exception:
    IAudioEndpointVolumeCallback = object

class AudioEndpointVolumeCallback(COMObject):
    _com_interfaces_ = [IAudioEndpointVolumeCallback]

    def __init__(self, callback_func):
        super().__init__()
        self.callback_func = callback_func

    def OnNotify(self, pNotify):
        try:
            data = pNotify.contents
            vol = int(round(data.fMasterVolume * 100))
            muted = bool(data.bMuted)
            self.callback_func(vol, muted)
        except Exception:
            pass
        return 0

# Win32 Virtual Key Codes
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_VOLUME_MUTE = 0xAD

def send_win32_key(vk):
    try:
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
    except Exception as e:
        print(f"Error triggering key {vk}: {e}")

class AudioController(QObject):
    volume_changed = pyqtSignal(int, bool) # volume_percent, is_muted

    def __init__(self):
        super().__init__()
        self.endpoint = None
        self.peak_meter = None
        self._endpoint_id = None
        self._peak_meters = []
        self._enumerator = None
        self._last_meter_refresh = 0.0
        self._cb = None
        self.init_pycaw()

    def _bind_default_endpoint(self):
        """Binds (or re-binds on device connect/disconnect) the default playback volume endpoint."""
        try:
            device = AudioUtilities.GetSpeakers()
            new_id = getattr(device, "id", None)
            if new_id and new_id == self._endpoint_id and self.endpoint is not None:
                return
            self.cleanup()
            self._endpoint_id = new_id
            if hasattr(device, "EndpointVolume"):
                self.endpoint = device.EndpointVolume
                try:
                    self._cb = AudioEndpointVolumeCallback(self._on_notify)
                    self.endpoint.RegisterControlChangeNotify(self._cb)
                except Exception as ex:
                    print(f"RegisterControlChangeNotify warning: {ex}")
            else:
                self.endpoint = None
            if hasattr(device, "_dev") and device._dev:
                meter = device._dev.Activate(IAudioMeterInformation._iid_, 7, None)
                self.peak_meter = meter.QueryInterface(IAudioMeterInformation)
            else:
                self.peak_meter = None
            if self.endpoint is not None:
                self._on_notify(self.get_volume(), self.get_mute())
        except Exception as e:
            print(f"Pycaw bind warning: {e}")
            self.endpoint = None
            self.peak_meter = None
            self._endpoint_id = None

    def _refresh_peak_meters(self):
        meters = []
        try:
            if self._enumerator is None:
                self._enumerator = AudioUtilities.GetDeviceEnumerator()
            self._bind_default_endpoint()
            col = self._enumerator.EnumAudioEndpoints(0, 1)  # eRender, DEVICE_STATE_ACTIVE
            cnt = col.GetCount()
            for idx in range(cnt):
                try:
                    dev = col.Item(idx)
                    iface = dev.Activate(IAudioMeterInformation._iid_, 7, None)
                    meters.append(iface.QueryInterface(IAudioMeterInformation))
                except Exception:
                    pass
        except Exception:
            self._enumerator = None
        if not meters and self.peak_meter is not None:
            meters = [self.peak_meter]
        self._peak_meters = meters
        self._last_meter_refresh = time.time()

    def init_pycaw(self):
        self._refresh_peak_meters()

    def _on_notify(self, vol, is_muted):
        try:
            self.volume_changed.emit(vol, is_muted)
        except Exception:
            pass

    def cleanup(self):
        if self.endpoint and self._cb:
            try:
                self.endpoint.UnregisterControlChangeNotify(self._cb)
            except Exception:
                pass
        self._cb = None

    def get_peak_value(self):
        # Fast cached read across ALL active render endpoints (Speakers + Bluetooth + USB)
        now = time.time()
        if (now - self._last_meter_refresh) > 3.0:
            self._refresh_peak_meters()
        best = 0.0
        needs_refresh = False
        for meter in self._peak_meters:
            try:
                val = float(meter.GetPeakValue())
                if val > best:
                    best = val
            except Exception:
                needs_refresh = True
        if needs_refresh:
            self._refresh_peak_meters()
        return best

    def get_volume(self):
        if self.endpoint:
            try:
                scalar = self.endpoint.GetMasterVolumeLevelScalar()
                return int(round(scalar * 100))
            except Exception:
                pass
        return 50

    def get_mute(self):
        if self.endpoint:
            try:
                return bool(self.endpoint.GetMute())
            except Exception:
                pass
        return False

    def set_volume(self, percent):
        percent = max(0, min(100, percent))
        if self.endpoint:
            try:
                self.endpoint.SetMasterVolumeLevelScalar(percent / 100.0, None)
                if percent > 0 and self.endpoint.GetMute():
                    self.endpoint.SetMute(False, None)
                self.volume_changed.emit(percent, False)
                return True
            except Exception as e:
                print(f"Set volume error: {e}")
        return False

    def set_mute(self, is_muted):
        if self.endpoint:
            try:
                self.endpoint.SetMute(is_muted, None)
                vol = self.get_volume()
                self.volume_changed.emit(vol, is_muted)
                return True
            except Exception:
                pass
        send_win32_key(VK_VOLUME_MUTE)
        return False

    def toggle_mute(self):
        new_state = not self.get_mute()
        self.set_mute(new_state)
        return new_state

    # Media Playback controls
    def play_pause(self):
        send_win32_key(VK_MEDIA_PLAY_PAUSE)

    def next_track(self):
        send_win32_key(VK_MEDIA_NEXT_TRACK)

    def prev_track(self):
        send_win32_key(VK_MEDIA_PREV_TRACK)


class MediaInfoWorker(QThread):
    media_updated = pyqtSignal(str, str, bool, str, str, float, float)  # title, artist, active, status, art_path, pos_sec, dur_sec

    def __init__(self):
        super().__init__()
        self._running = True
        self._wake = threading.Event()
        self._proc = None
        self._seek_lock = threading.Lock()
        self._pending_seek = None
        script_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
        self.helper_script = os.path.join(script_dir, "media_helper.ps1")
        if not os.path.exists(self.helper_script):
            self.helper_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "media_helper.ps1")
        self.last_title = ""
        self.last_artist = ""
        self.last_art_path = ""

    def request_poll(self):
        self._wake.set()

    def seek_to(self, pos_sec):
        with self._seek_lock:
            self._pending_seek = max(0, int(round(pos_sec)))
        self._wake.set()

    def _perform_seek(self, pos_sec):
        if self._proc is None or self._proc.poll() is not None:
            self._proc = self._start_proc()
        if self._proc is None:
            return
        try:
            self._proc.stdin.write(f"seek {int(pos_sec)}\n")
            self._proc.stdin.flush()
            self._proc.stdout.readline()
        except Exception:
            try:
                self._proc.kill()
            except Exception:
                pass
            self._proc = None

    def stop(self):
        self._running = False
        self._wake.set()
        self.wait(1500)

    def _safe_emit(self, title, artist, active, status="None", art_path="", pos_sec=0.0, dur_sec=0.0):
        try:
            self.media_updated.emit(title, artist, active, status, art_path, float(pos_sec), float(dur_sec))
        except Exception:
            pass

    def _fetch_online_art(self, title, artist):
        try:
            cache_dir = os.path.join(tempfile.gettempdir(), "notch_art_cache")
            os.makedirs(cache_dir, exist_ok=True)
            track_hash = hashlib.md5(f"{title}-{artist}".encode("utf-8")).hexdigest()
            cached_file = os.path.join(cache_dir, f"{track_hash}.jpg")
            if os.path.exists(cached_file) and os.path.getsize(cached_file) > 100:
                return cached_file

            query = f"{title} {artist}".strip()
            url = f"https://itunes.apple.com/search?term={urllib.parse.quote(query)}&entity=song&limit=1"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                data = json.loads(resp.read().decode())
                if data.get("resultCount", 0) > 0:
                    art_url = data["results"][0].get("artworkUrl100", "").replace("100x100bb", "600x600bb")
                    if art_url:
                        with urllib.request.urlopen(art_url, timeout=3) as img_resp:
                            with open(cached_file, "wb") as f:
                                f.write(img_resp.read())
                        return cached_file
        except Exception:
            pass
        return ""

    def _start_proc(self):
        if not os.path.exists(self.helper_script):
            return None
        try:
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", self.helper_script, "-Action", "daemon"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, bufsize=1, startupinfo=startupinfo
            )
            ready = proc.stdout.readline().strip()
            if ready == "READY":
                return proc
            proc.kill()
        except Exception:
            pass
        return None

    def _poll_once(self):
        if self._proc is None or self._proc.poll() is not None:
            self._proc = self._start_proc()
        if self._proc is None:
            return
        try:
            self._proc.stdin.write("poll\n")
            self._proc.stdin.flush()
            out = self._proc.stdout.readline().strip()
            if out and out != "NO_SESSION" and "|||" in out:
                parts = out.split("|||")
                title = parts[0].strip() or "Unknown Title"
                artist = parts[1].strip() or "Unknown Artist"
                status = parts[2].strip() if len(parts) > 2 else "Playing"
                art_path = parts[3].strip() if len(parts) > 3 else ""
                try:
                    pos_sec = float(parts[4].strip()) if len(parts) > 4 else 0.0
                    dur_sec = float(parts[5].strip()) if len(parts) > 5 else 0.0
                except Exception:
                    pos_sec, dur_sec = 0.0, 0.0

                if art_path and os.path.exists(art_path) and os.path.getsize(art_path) > 100:
                    self.last_art_path = art_path
                elif title != self.last_title or artist != self.last_artist:
                    # Emit metadata right away, then fetch online fallback art asynchronously if no local art
                    self.last_art_path = ""
                    self._safe_emit(title, artist, True, status, "", pos_sec, dur_sec)
                    online_art = self._fetch_online_art(title, artist)
                    if online_art:
                        self.last_art_path = online_art
                        self._safe_emit(title, artist, True, status, online_art, pos_sec, dur_sec)
                    self.last_title = title
                    self.last_artist = artist
                    return

                self._safe_emit(title, artist, True, status, self.last_art_path, pos_sec, dur_sec)
                self.last_title = title
                self.last_artist = artist
            else:
                self.last_title = ""
                self.last_artist = ""
                self.last_art_path = ""
                self._safe_emit("No active media session", "", False, "None", "")
        except Exception:
            try:
                self._proc.kill()
            except Exception:
                pass
            self._proc = None

    def run(self):
        if not os.path.exists(self.helper_script):
            self._safe_emit("No active media session", "", False, "None", "")
            return
        self._proc = self._start_proc()
        while self._running:
            seek_target = None
            with self._seek_lock:
                if self._pending_seek is not None:
                    seek_target = self._pending_seek
                    self._pending_seek = None
            if seek_target is not None:
                self._perform_seek(seek_target)
                time.sleep(0.12)
            self._poll_once()
            self._wake.wait(timeout=0.8)
            self._wake.clear()
        if self._proc is not None:
            try:
                self._proc.stdin.write("quit\n")
                self._proc.stdin.flush()
                self._proc.wait(timeout=1.5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
