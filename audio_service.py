import sys
import time
import ctypes
import os
import re
import threading
import subprocess
import tempfile
import hashlib
import json
import urllib.request
import urllib.parse
from PyQt6.QtCore import QObject, pyqtSignal, QThread

from comtypes import COMObject, GUID, IUnknown, COMMETHOD, HRESULT
import comtypes
from ctypes import wintypes
try:
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation, IAudioEndpointVolumeCallback
except Exception:
    IAudioEndpointVolumeCallback = object

CLSID_PolicyConfigClient = GUID("{870af99c-171d-4f9e-af0d-e63df40c2bc9}")
IID_IPolicyConfig = GUID("{f8679f50-850a-41cf-9c72-430f290290c8}")


class IPolicyConfig(IUnknown):
    _iid_ = IID_IPolicyConfig
    _methods_ = [
        COMMETHOD([], HRESULT, "GetMixFormat"),
        COMMETHOD([], HRESULT, "GetDeviceFormat"),
        COMMETHOD([], HRESULT, "ResetDeviceFormat"),
        COMMETHOD([], HRESULT, "SetDeviceFormat"),
        COMMETHOD([], HRESULT, "GetProcessingPeriod"),
        COMMETHOD([], HRESULT, "SetProcessingPeriod"),
        COMMETHOD([], HRESULT, "GetShareMode"),
        COMMETHOD([], HRESULT, "SetShareMode"),
        COMMETHOD([], HRESULT, "GetPropertyValue"),
        COMMETHOD([], HRESULT, "SetPropertyValue"),
        COMMETHOD(
            [], HRESULT, "SetDefaultEndpoint",
            (["in"], wintypes.LPCWSTR, "wszDeviceId"),
            (["in"], wintypes.UINT, "role"),
        ),
        COMMETHOD([], HRESULT, "SetEndpointVisibility"),
    ]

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

class PeakMeterWorker(QThread):
    """Samples WASAPI audio peaks on a dedicated COM thread so UI animations never stall."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.latest_peak = 0.0
        self._running = True
        self._force_refresh = False
        self._enumerator = None
        self._meters = []
        self._last_refresh = 0.0

    def request_refresh(self):
        self._force_refresh = True

    def _scan_meters(self):
        meters = []
        try:
            if self._enumerator is None:
                self._enumerator = AudioUtilities.GetDeviceEnumerator()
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
        self._meters = meters
        self._last_refresh = time.monotonic()
        self._force_refresh = False

    def run(self):
        comtypes.CoInitialize()
        try:
            self._scan_meters()
            while self._running:
                now = time.monotonic()
                if self._force_refresh or (now - self._last_refresh) > 3.5:
                    self._scan_meters()
                best = 0.0
                err = False
                for m in self._meters:
                    try:
                        val = float(m.GetPeakValue())
                        if val > best:
                            best = val
                    except Exception:
                        err = True
                self.latest_peak = best
                if err:
                    self._force_refresh = True
                time.sleep(0.022)
        finally:
            self._meters = []
            self._enumerator = None
            comtypes.CoUninitialize()

    def stop(self):
        self._running = False
        self.wait(1000)


class AudioController(QObject):
    volume_changed = pyqtSignal(int, bool) # volume_percent, is_muted
    audio_hub_updated = pyqtSignal(list, list) # devices, apps
    lyrics_updated = pyqtSignal(str, str, list, str) # title, artist, synced_lines, plain_snippet

    def __init__(self):
        super().__init__()
        self.endpoint = None
        self._endpoint_id = None
        self._cached_vol = 50
        self._cached_muted = False
        self._cb = None
        self._hub_worker = AudioHubWorker()
        self._hub_worker.hub_updated.connect(self.audio_hub_updated.emit)
        self._hub_worker.default_switched.connect(self._on_default_device_switched)
        self._lyrics_worker = LyricsWorker()
        self._lyrics_worker.lyrics_ready.connect(self.lyrics_updated.emit)
        self._peak_worker = PeakMeterWorker()
        self.init_pycaw()
        self._peak_worker.start()

    def _on_default_device_switched(self):
        self._endpoint_id = None
        self._bind_default_endpoint()
        if hasattr(self, "_peak_worker"):
            self._peak_worker.request_refresh()

    def _bind_default_endpoint(self):
        """Binds (or re-binds on device connect/disconnect) the default playback volume endpoint."""
        try:
            device = AudioUtilities.GetSpeakers()
            new_id = getattr(device, "id", None)
            if new_id and new_id == self._endpoint_id and self.endpoint is not None:
                return
            self._unregister_callback()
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
            if self.endpoint is not None:
                try:
                    self._cached_vol = int(round(self.endpoint.GetMasterVolumeLevelScalar() * 100))
                    self._cached_muted = bool(self.endpoint.GetMute())
                except Exception:
                    pass
                self._on_notify(self._cached_vol, self._cached_muted)
        except Exception as e:
            print(f"Pycaw bind warning: {e}")
            self.endpoint = None
            self._endpoint_id = None

    def init_pycaw(self):
        self._bind_default_endpoint()

    def _on_notify(self, vol, is_muted):
        self._cached_vol = int(vol)
        self._cached_muted = bool(is_muted)
        try:
            self.volume_changed.emit(self._cached_vol, self._cached_muted)
        except Exception:
            pass

    def _unregister_callback(self):
        if self.endpoint and self._cb:
            try:
                self.endpoint.UnregisterControlChangeNotify(self._cb)
            except Exception:
                pass
        self._cb = None

    def cleanup(self):
        self._unregister_callback()
        if hasattr(self, "_peak_worker") and self._peak_worker.isRunning():
            self._peak_worker.stop()
        if hasattr(self, "_hub_worker") and self._hub_worker.isRunning():
            self._hub_worker.stop()
        if hasattr(self, "_lyrics_worker") and self._lyrics_worker.isRunning():
            self._lyrics_worker.stop()

    def get_peak_value(self):
        return float(getattr(self._peak_worker, "latest_peak", 0.0))

    def get_volume(self):
        return int(getattr(self, "_cached_vol", 50))

    def get_mute(self):
        return bool(getattr(self, "_cached_muted", False))

    def set_volume(self, percent):
        percent = max(0, min(100, int(percent)))
        self._cached_vol = percent
        if self.endpoint:
            try:
                self.endpoint.SetMasterVolumeLevelScalar(percent / 100.0, None)
                if percent > 0 and self._cached_muted:
                    self.endpoint.SetMute(False, None)
                    self._cached_muted = False
                self.volume_changed.emit(percent, False)
                return True
            except Exception as e:
                print(f"Set volume error: {e}")
        return False

    def set_mute(self, is_muted):
        self._cached_muted = bool(is_muted)
        if self.endpoint:
            try:
                self.endpoint.SetMute(self._cached_muted, None)
                self.volume_changed.emit(self._cached_vol, self._cached_muted)
                return True
            except Exception:
                pass
        send_win32_key(VK_VOLUME_MUTE)
        return False

    # Media Playback controls
    def play_pause(self):
        send_win32_key(VK_MEDIA_PLAY_PAUSE)

    def next_track(self):
        send_win32_key(VK_MEDIA_NEXT_TRACK)

    def prev_track(self):
        send_win32_key(VK_MEDIA_PREV_TRACK)

    # Output Switcher & Per-App Volume Mixer (Async COM worker)
    def _ensure_hub_worker(self):
        if not self._hub_worker.isRunning():
            self._hub_worker.start()

    def refresh_audio_hub_async(self):
        self._ensure_hub_worker()
        self._hub_worker.request_refresh()

    def set_default_output_device(self, device_id):
        self._ensure_hub_worker()
        self._hub_worker.request_switch_device(device_id)

    def set_app_volume(self, app_key, percent):
        self._ensure_hub_worker()
        self._hub_worker.request_app_volume(app_key, percent)

    def set_app_mute(self, app_key, is_muted):
        self._ensure_hub_worker()
        self._hub_worker.request_app_mute(app_key, is_muted)

    def fetch_lyrics_async(self, title, artist, duration_sec=0.0):
        if not self._lyrics_worker.isRunning():
            self._lyrics_worker.start()
        self._lyrics_worker.request_lyrics(title, artist, duration_sec)


def _clean_track_field(text):
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", str(text or ""))
    s = re.sub(r"\s*-\s*Topic$", "", s, flags=re.IGNORECASE)
    s = s.split("|", 1)[0]
    s = re.sub(r"\s+(feat\.|ft\.)\s+.*$", "", s, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", s).strip()


def parse_lrc_lines(lrc_text):
    """Parses LRC synced timestamps into sorted (seconds, text) tuples."""
    if not lrc_text:
        return []
    ts_re = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")
    parsed = []
    for raw_line in lrc_text.splitlines():
        stamps = ts_re.findall(raw_line)
        if not stamps:
            continue
        lyric = ts_re.sub("", raw_line).strip() or "♪"
        for mm, ss in stamps:
            try:
                sec = int(mm) * 60.0 + float(ss)
                parsed.append((sec, lyric))
            except ValueError:
                pass
    parsed.sort(key=lambda pair: pair[0])
    return parsed


class LyricsWorker(QObject):
    """Fetches & caches time-synced LRC lyrics from lrclib.net off the UI thread."""
    lyrics_ready = pyqtSignal(str, str, list, str)  # orig_title, orig_artist, synced_lines, plain_snippet

    def __init__(self):
        super().__init__()
        self._running = True
        self._cond = threading.Condition()
        self._pending = None
        self._cache = {}
        self._thread = None
        self._done_event = threading.Event()
        self._done_event.set()

    def isRunning(self):
        t = self._thread
        return bool(t is not None and t.is_alive())

    def wait(self, timeout_ms=-1):
        timeout = None if timeout_ms is None or timeout_ms < 0 else (timeout_ms / 1000.0)
        return self._done_event.wait(timeout=timeout)

    def _entry(self):
        try:
            self.run()
        finally:
            self._done_event.set()

    def start(self):
        if self.isRunning():
            return
        self._running = True
        self._done_event.clear()
        self._thread = threading.Thread(target=self._entry, daemon=True)
        self._thread.start()

    def request_lyrics(self, title, artist, duration_sec=0.0):
        t = (title or "").strip()
        a = (artist or "").strip()
        if not t:
            return
        with self._cond:
            self._pending = (t, a, float(duration_sec or 0.0))
            self._cond.notify()

    @staticmethod
    def _fetch_json(url):
        req = urllib.request.Request(url, headers={"User-Agent": "DynamicNotch/1.2.3"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _lookup_track(self, title, artist, dur_sec):
        key = (title, artist)
        if key in self._cache:
            return self._cache[key]

        ct = _clean_track_field(title) or title
        ca = _clean_track_field(artist) or artist
        record = None

        # 1. Exact track + artist lookup (omits strict duration so YouTube/Spotify edits still match)
        try:
            q = {"track_name": ct}
            if ca and "unknown" not in ca.lower():
                q["artist_name"] = ca
            url = "https://lrclib.net/api/get?" + urllib.parse.urlencode(q)
            data = self._fetch_json(url)
            if isinstance(data, dict) and (data.get("syncedLyrics") or data.get("plainLyrics")):
                record = data
        except Exception:
            record = None

        # 2. Fallback fuzzy search when YouTube/browser titles contain extra qualifiers
        if record is None and self._running:
            try:
                query_str = f"{ct} {ca}".strip() if (ca and "unknown" not in ca.lower()) else ct
                url = "https://lrclib.net/api/search?" + urllib.parse.urlencode({"q": query_str})
                items = self._fetch_json(url)
                if isinstance(items, list) and items:
                    synced_hits = [r for r in items if isinstance(r, dict) and r.get("syncedLyrics")]
                    plain_hits = [r for r in items if isinstance(r, dict) and r.get("plainLyrics")]
                    record = (synced_hits or plain_hits or [None])[0]
            except Exception:
                record = None

        synced = []
        plain_snippet = ""
        if record:
            synced = parse_lrc_lines(record.get("syncedLyrics") or "")
            if not synced:
                raw_plain = (record.get("plainLyrics") or "").strip()
                lines = [ln.strip() for ln in raw_plain.splitlines() if ln.strip()]
                if lines:
                    plain_snippet = lines[0]

        if len(self._cache) >= 60:
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = (synced, plain_snippet)
        return synced, plain_snippet

    def run(self):
        while self._running:
            with self._cond:
                while self._running and self._pending is None:
                    self._cond.wait(timeout=0.5)
                if not self._running:
                    return
                title, artist, dur_sec = self._pending
                self._pending = None
            synced, plain_snippet = self._lookup_track(title, artist, dur_sec)
            if self._running:
                self.lyrics_ready.emit(title, artist, synced, plain_snippet)

    def stop(self):
        self._running = False
        with self._cond:
            self._cond.notify_all()
        self.wait(800)


class AudioHubWorker(QThread):
    """Background COM STA worker for active render endpoint enumeration, switching & per-app sessions."""
    hub_updated = pyqtSignal(list, list)  # devices, apps
    default_switched = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._running = True
        self._cond = threading.Condition()
        self._pending_refresh = False
        self._pending_device = None
        self._pending_app_vols = {}
        self._pending_app_mutes = {}
        self._session_map = {}

    def request_refresh(self):
        with self._cond:
            self._pending_refresh = True
            self._cond.notify()

    def request_switch_device(self, device_id):
        with self._cond:
            self._pending_device = device_id
            self._pending_refresh = True
            self._cond.notify()

    def request_app_volume(self, app_key, percent):
        with self._cond:
            self._pending_app_vols[app_key] = max(0, min(100, int(percent)))
            self._cond.notify()

    def request_app_mute(self, app_key, is_muted):
        with self._cond:
            self._pending_app_mutes[app_key] = bool(is_muted)
            self._cond.notify()

    def _scan_hub(self):
        devices = []
        default_id = None
        try:
            sp = AudioUtilities.GetSpeakers()
            default_id = getattr(sp, "id", None)
        except Exception:
            default_id = None

        try:
            enumerator = AudioUtilities.GetDeviceEnumerator()
            col = enumerator.EnumAudioEndpoints(0, 1)  # eRender, DEVICE_STATE_ACTIVE
            cnt = col.GetCount()
            for i in range(cnt):
                try:
                    dev = AudioUtilities.CreateDevice(col.Item(i))
                    did = getattr(dev, "id", "")
                    name = getattr(dev, "FriendlyName", "") or "Audio Output"
                    if did:
                        devices.append({
                            "id": did,
                            "name": name,
                            "is_default": (did == default_id),
                        })
                except Exception:
                    pass
        except Exception:
            pass

        devices.sort(key=lambda d: (not d["is_default"], d["name"].lower()))

        grouped = {}
        sess_map = {}
        try:
            for s in AudioUtilities.GetAllSessions():
                sv = getattr(s, "SimpleAudioVolume", None)
                if sv is None:
                    continue
                if s.Process:
                    raw = s.Process.name()
                    key = raw.lower()
                    disp = raw[:-4] if raw.lower().endswith(".exe") else raw
                else:
                    key = "__system__"
                    disp = "System Sounds"
                try:
                    vol = int(round(float(sv.GetMasterVolume()) * 100.0))
                    muted = bool(sv.GetMute())
                except Exception:
                    continue
                active = (getattr(s, "State", 0) == 1)
                sess_map.setdefault(key, []).append(sv)
                if key not in grouped:
                    grouped[key] = {
                        "key": key,
                        "name": disp,
                        "volume": vol,
                        "muted": muted,
                        "active": active,
                    }
                else:
                    grouped[key]["active"] = grouped[key]["active"] or active
                    grouped[key]["volume"] = max(grouped[key]["volume"], vol)
                    grouped[key]["muted"] = grouped[key]["muted"] and muted
        except Exception:
            pass

        self._session_map = sess_map
        apps = sorted(grouped.values(), key=lambda a: (not a["active"], a["key"] == "__system__", a["name"].lower()))
        return devices, apps

    def _apply_device_switch(self, device_id):
        try:
            pc = comtypes.CoCreateInstance(CLSID_PolicyConfigClient, interface=IPolicyConfig)
            for role in (0, 1, 2):
                pc.SetDefaultEndpoint(device_id, role)
            self.default_switched.emit()
            return True
        except Exception as e:
            print(f"Output switch error: {e}")
            return False

    def _get_session_handles(self, key):
        handles = self._session_map.get(key)
        if not handles:
            self._scan_hub()
            handles = self._session_map.get(key, [])
        return handles

    def run(self):
        comtypes.CoInitialize()
        try:
            while self._running:
                with self._cond:
                    while (
                        self._running
                        and not self._pending_refresh
                        and self._pending_device is None
                        and not self._pending_app_vols
                        and not self._pending_app_mutes
                    ):
                        self._cond.wait(timeout=0.5)
                    if not self._running:
                        return
                    dev_id = self._pending_device
                    self._pending_device = None
                    vols = dict(self._pending_app_vols)
                    self._pending_app_vols.clear()
                    mutes = dict(self._pending_app_mutes)
                    self._pending_app_mutes.clear()
                    do_refresh = self._pending_refresh
                    self._pending_refresh = False

                if dev_id:
                    self._apply_device_switch(dev_id)

                for key, pct in vols.items():
                    for sv in self._get_session_handles(key):
                        try:
                            sv.SetMasterVolume(pct / 100.0, None)
                            if pct > 0 and sv.GetMute():
                                sv.SetMute(False, None)
                        except Exception:
                            pass

                for key, muted in mutes.items():
                    for sv in self._get_session_handles(key):
                        try:
                            sv.SetMute(bool(muted), None)
                        except Exception:
                            pass

                if do_refresh:
                    devices, apps = self._scan_hub()
                    self.hub_updated.emit(devices, apps)
        finally:
            comtypes.CoUninitialize()

    def stop(self):
        self._running = False
        with self._cond:
            self._cond.notify_all()
        self.wait(1500)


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

    def request_stop(self):
        self._running = False
        self._wake.set()
        proc = self._proc
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass

    def stop(self, wait_ms=3000):
        self.request_stop()
        return self.wait(wait_ms)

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
                self._proc.wait(timeout=0.35)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
