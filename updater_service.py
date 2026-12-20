import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from PyQt6.QtCore import QObject, pyqtSignal

APP_VERSION = "1.4.5"
GITHUB_API_MANIFEST_URL = "https://api.github.com/repos/mbajiya047/Notch-For-Windows/contents/version.json"
VERSION_MANIFEST_URL = "https://raw.githubusercontent.com/mbajiya047/Notch-For-Windows/main/version.json"
DEFAULT_DOWNLOAD_URL = "https://github.com/mbajiya047/Notch-For-Windows/raw/main/DynamicNotch.exe"
ALLOWED_DOWNLOAD_HOSTS = {
    "github.com",
    "api.github.com",
    "raw.githubusercontent.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}


def parse_version(version_str):
    """Parses semantic version strings like 'v1.1.0' into comparable integer tuples."""
    cleaned = str(version_str or "0.0.0").strip().lstrip("vV")
    parts = []
    for seg in cleaned.split("."):
        digits = "".join(ch for ch in seg if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:4])


def is_newer_version(remote_ver, local_ver=APP_VERSION):
    return parse_version(remote_ver) > parse_version(local_ver)


def _is_trusted_url(url):
    try:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        return parsed.scheme == "https" and (
            host in ALLOWED_DOWNLOAD_HOSTS or host.endswith(".githubusercontent.com")
        )
    except Exception:
        return False


class _DaemonSignalWorker(QObject):
    """QObject signal host running work on a daemon thread so exit never hits ~QThread."""

    def __init__(self):
        super().__init__()
        self._cancelled = False
        self._done_event = threading.Event()
        self._done_event.set()
        self._thread = None

    def isRunning(self):
        t = self._thread
        return bool(t is not None and t.is_alive())

    def stop(self):
        self._cancelled = True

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
        self._cancelled = False
        self._done_event.clear()
        self._thread = threading.Thread(target=self._entry, daemon=True)
        self._thread.start()


class UpdateCheckerWorker(_DaemonSignalWorker):
    """Checks GitHub version.json asynchronously without blocking the UI thread."""
    # has_update, latest_version, download_url, sha256, notes, error_msg
    check_finished = pyqtSignal(bool, str, str, str, str, str)

    def __init__(self, manifest_url=VERSION_MANIFEST_URL):
        super().__init__()
        self.manifest_url = manifest_url

    def _fetch_manifest(self):
        last_err = None
        candidates = [
            (
                GITHUB_API_MANIFEST_URL,
                {
                    "User-Agent": f"DynamicNotch/{APP_VERSION}",
                    "Accept": "application/vnd.github.raw+json",
                    "Cache-Control": "no-cache",
                },
            ),
            (
                f"{self.manifest_url}{'&' if '?' in self.manifest_url else '?'}t={int(time.time())}",
                {"User-Agent": f"DynamicNotch/{APP_VERSION}", "Cache-Control": "no-cache"},
            ),
        ]
        for url, hdrs in candidates:
            if self._cancelled:
                return None
            try:
                req = urllib.request.Request(url, headers=hdrs)
                with urllib.request.urlopen(req, timeout=4) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except Exception as exc:
                last_err = exc
        raise last_err

    def _resolve_commit_pinned_download(self, dl_url):
        """Pins raw /main/ EXE downloads to latest commit SHA to bypass GitHub CDN cache."""
        if self._cancelled or ("/raw/main/" not in dl_url and "/main/" not in dl_url):
            return dl_url
        try:
            req = urllib.request.Request(
                "https://api.github.com/repos/mbajiya047/Notch-For-Windows/commits/main",
                headers={"User-Agent": f"DynamicNotch/{APP_VERSION}", "Accept": "application/vnd.github+json"},
            )
            with urllib.request.urlopen(req, timeout=4) as resp:
                sha = str(json.loads(resp.read().decode("utf-8")).get("sha", "")).strip()
            if sha and len(sha) >= 7:
                return dl_url.replace("/raw/main/", f"/raw/{sha}/").replace("/main/", f"/{sha}/")
        except Exception:
            pass
        return dl_url

    def run(self):
        try:
            data = self._fetch_manifest()
            if self._cancelled or data is None:
                return

            remote_ver = str(data.get("version", "")).strip() or APP_VERSION
            dl_url = str(data.get("download_url", "")).strip() or DEFAULT_DOWNLOAD_URL
            sha256 = str(data.get("sha256", "")).strip().lower()
            notes = str(data.get("notes", "")).strip()

            if not _is_trusted_url(dl_url):
                dl_url = DEFAULT_DOWNLOAD_URL

            has_update = is_newer_version(remote_ver, APP_VERSION)
            if has_update:
                dl_url = self._resolve_commit_pinned_download(dl_url)
            if self._cancelled:
                return
            self.check_finished.emit(has_update, remote_ver, dl_url, sha256, notes, "")
        except Exception as exc:
            if not self._cancelled:
                self.check_finished.emit(False, APP_VERSION, "", "", "", str(exc))


class UpdateDownloadWorker(_DaemonSignalWorker):
    """Downloads the updated DynamicNotch build in chunks with progress & integrity validation."""
    progress_changed = pyqtSignal(int)
    download_finished = pyqtSignal(bool, str, str)  # ok, staged_path_or_mode, error_msg

    def __init__(self, download_url, expected_sha256=""):
        super().__init__()
        self.download_url = download_url or DEFAULT_DOWNLOAD_URL
        self.expected_sha256 = (expected_sha256 or "").strip().lower()

    def run(self):
        if self._cancelled:
            return
        app_dir = os.path.dirname(os.path.abspath(__file__))
        is_frozen = getattr(sys, "frozen", False)

        # If running directly from a cloned git checkout, pull updates seamlessly
        if not is_frozen and os.path.isdir(os.path.join(app_dir, ".git")):
            try:
                self.progress_changed.emit(25)
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                startupinfo.wShowWindow = subprocess.SW_HIDE
                proc = subprocess.run(
                    ["git", "pull", "--ff-only"],
                    cwd=app_dir,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    startupinfo=startupinfo,
                )
                if self._cancelled:
                    return
                if proc.returncode == 0:
                    self.progress_changed.emit(100)
                    self.download_finished.emit(True, "__SOURCE_GIT_PULL__", "")
                    return
                err = (proc.stderr or proc.stdout or "git pull failed").strip()
                self.download_finished.emit(False, "", err)
                return
            except Exception as exc:
                if not self._cancelled:
                    self.download_finished.emit(False, "", str(exc))
                return

        if not _is_trusted_url(self.download_url):
            self.download_finished.emit(False, "", "Untrusted update download URL")
            return

        temp_exe = os.path.join(tempfile.gettempdir(), f"DynamicNotch_update_{os.getpid()}.exe")
        try:
            req = urllib.request.Request(
                self.download_url,
                headers={"User-Agent": f"DynamicNotch/{APP_VERSION}"},
            )
            hasher = hashlib.sha256()
            downloaded = 0

            with urllib.request.urlopen(req, timeout=45) as resp:
                total_len = int(resp.headers.get("Content-Length") or 0)
                with open(temp_exe, "wb") as out_f:
                    while not self._cancelled:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        if downloaded == 0 and chunk[:2] != b"MZ":
                            raise ValueError("Downloaded file is not a valid Windows executable")
                        out_f.write(chunk)
                        hasher.update(chunk)
                        downloaded += len(chunk)
                        if total_len > 0:
                            pct = min(99, int((downloaded * 100) / total_len))
                            self.progress_changed.emit(pct)

            if self._cancelled:
                if os.path.exists(temp_exe):
                    os.remove(temp_exe)
                return

            if downloaded < 5_000_000:
                raise ValueError(f"Downloaded binary too small ({downloaded} bytes)")

            if self.expected_sha256 and hasher.hexdigest().lower() != self.expected_sha256:
                raise ValueError("SHA-256 checksum verification failed")

            self.progress_changed.emit(100)
            self.download_finished.emit(True, temp_exe, "")
        except Exception as exc:
            try:
                if os.path.exists(temp_exe):
                    os.remove(temp_exe)
            except Exception:
                pass
            if not self._cancelled:
                self.download_finished.emit(False, "", str(exc))


def launch_self_replace_and_restart(staged_result):
    """
    Replaces the running executable (or restarts python script) cleanly after exit.
    Returns True if replacement launcher started cleanly.
    """
    is_frozen = getattr(sys, "frozen", False)
    if staged_result == "__SOURCE_GIT_PULL__" or not is_frozen:
        target_py = os.path.abspath(os.path.join(os.path.dirname(__file__), "main.py"))
        pythonw = sys.executable.replace("python.exe", "pythonw.exe")
        exe_to_run = pythonw if os.path.exists(pythonw) else sys.executable
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        subprocess.Popen([exe_to_run, target_py], creationflags=flags, close_fds=True)
        return True

    if not staged_result or not os.path.exists(staged_result):
        return False

    current_exe = os.path.abspath(sys.executable)
    bat_path = os.path.join(tempfile.gettempdir(), f"dn_update_{os.getpid()}.bat")
    bat_script = (
        "@echo off\n"
        "setlocal\n"
        f'set "SRC={staged_result}"\n'
        f'set "DST={current_exe}"\n'
        ":waitloop\n"
        f'tasklist /FI "PID eq {os.getpid()}" 2>NUL | find "{os.getpid()}" >NUL\n'
        "if not errorlevel 1 (\n"
        "    timeout /t 1 /nobreak >NUL\n"
        "    goto waitloop\n"
        ")\n"
        'move /y "%SRC%" "%DST%" >NUL 2>&1\n'
        'if errorlevel 1 copy /y "%SRC%" "%DST%" >NUL 2>&1\n'
        'if exist "%SRC%" del /f /q "%SRC%" >NUL 2>&1\n'
        'start "" "%DST%"\n'
        'del "%~f0"\n'
    )
    with open(bat_path, "w", encoding="utf-8") as bf:
        bf.write(bat_script)

    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = subprocess.SW_HIDE
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    subprocess.Popen(
        ["cmd.exe", "/c", bat_path],
        startupinfo=startupinfo,
        creationflags=flags,
        close_fds=True,
    )
    return True
