import json
import urllib.request
import urllib.error
import threading
from PyQt6.QtCore import QObject, pyqtSignal, QThread

class LocalAIService(QObject):
    status_changed = pyqtSignal(str, str, list) # status ("ready", "offline", "no_models"), message, model_list

    def __init__(self, endpoint="http://localhost:11434"):
        super().__init__()
        self.endpoint = endpoint.rstrip("/")
        self.current_model = "llama3"
        self.is_connected = False
        self.available_models = []

    def set_endpoint(self, endpoint):
        self.endpoint = endpoint.rstrip("/")

    def _safe_emit_status(self, status, msg, models):
        try:
            self.status_changed.emit(status, msg, models)
        except Exception:
            pass

    def check_connection(self):
        """Checks if Ollama / local AI is reachable and retrieves models."""
        candidates = [self.endpoint]
        if "localhost" in self.endpoint:
            candidates.append(self.endpoint.replace("localhost", "127.0.0.1"))

        for base_url in candidates:
            url = f"{base_url}/api/tags"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "WindowsNotchAI/1.0"})
                with urllib.request.urlopen(req, timeout=2.5) as response:
                    if response.status == 200:
                        self.endpoint = base_url
                        data = json.loads(response.read().decode("utf-8"))
                        models = [m.get("name", "").split(":")[0] for m in data.get("models", [])]
                        full_models = [m.get("name", "") for m in data.get("models", [])]
                        self.available_models = full_models if full_models else models
                        if not self.available_models:
                            self.is_connected = False
                            self._safe_emit_status("no_models", "No local AI model found.\nRun 'ollama run llama3' in terminal.", [])
                            return False, "no_models", []
                        else:
                            self.is_connected = True
                            if self.current_model not in self.available_models:
                                self.current_model = self.available_models[0]
                            self._safe_emit_status("ready", f"Connected ({len(self.available_models)} models)", self.available_models)
                            return True, "ready", self.available_models
            except Exception:
                continue

        self.is_connected = False
        self.available_models = []
        self._safe_emit_status("offline", "Local AI Offline\nStart Ollama to use AI.", [])
        return False, "offline", []


class AIStreamWorker(QThread):
    chunk_received = pyqtSignal(str)
    generation_finished = pyqtSignal(str)
    generation_error = pyqtSignal(str)

    def __init__(self, endpoint, model, prompt, conversation_history=None):
        super().__init__()
        self.endpoint = endpoint.rstrip("/")
        self.model = model
        self.prompt = prompt
        self.conversation_history = conversation_history or []
        self._is_cancelled = False

    def cancel(self):
        self._is_cancelled = True

    def run(self):
        # Format messages for Ollama /api/chat
        messages = []
        # System instructions
        messages.append({
            "role": "system",
            "content": "You are Windows Notch AI, a helpful, fast, concise desktop assistant. Provide clear, direct answers with neat formatting. Avoid unnecessary pleasantries."
        })
        for msg in self.conversation_history[-6:]:
            messages.append({"role": msg["role"], "content": msg["content"]})
        messages.append({"role": "user", "content": self.prompt})

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "options": {
                "temperature": 0.7,
                "top_p": 0.9
            }
        }

        full_response = ""
        url = f"{self.endpoint}/api/chat"

        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": "WindowsNotchAI/1.0"}
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                for line in resp:
                    if self._is_cancelled:
                        break
                    if not line:
                        continue
                    try:
                        chunk_obj = json.loads(line.decode("utf-8"))
                        msg_obj = chunk_obj.get("message", {})
                        content_piece = msg_obj.get("content", "")
                        if content_piece:
                            full_response += content_piece
                            self.chunk_received.emit(content_piece)
                        if chunk_obj.get("done", False):
                            break
                    except Exception:
                        continue
            
            if not self._is_cancelled:
                self.generation_finished.emit(full_response)
        except urllib.error.URLError as e:
            self.generation_error.emit(f"Connection error: {e.reason}")
        except Exception as e:
            self.generation_error.emit(f"AI error: {str(e)}")
