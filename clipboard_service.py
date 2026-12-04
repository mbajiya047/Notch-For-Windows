import re
import time
import os
import sys
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import database as db

class ClipboardService(QObject):
    item_added = pyqtSignal(dict) # new clipboard item dict
    monitoring_toggled = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        self.last_text = ""
        self._is_monitoring = True
        self.clipboard = QApplication.clipboard()
        self.clipboard.dataChanged.connect(self.on_clipboard_changed)
        self.load_settings()

    def load_settings(self):
        enabled = db.get_setting("clipboard_enabled", "1") == "1"
        paused = db.get_setting("clipboard_paused", "0") == "1"
        self._is_monitoring = enabled and not paused

    def is_monitoring(self):
        return self._is_monitoring

    def toggle_pause(self):
        current_paused = db.get_setting("clipboard_paused", "0") == "1"
        new_paused = not current_paused
        db.set_setting("clipboard_paused", "1" if new_paused else "0")
        self._is_monitoring = not new_paused
        self.monitoring_toggled.emit(self._is_monitoring)
        return self._is_monitoring

    def on_clipboard_changed(self):
        if not self._is_monitoring:
            return

        try:
            text = self.clipboard.text()
            if not text or not text.strip():
                return
            text = text.strip()

            # Ignore if identical to last captured text to prevent loops
            if text == self.last_text:
                return

            self.last_text = text
            content_type = self.detect_type(text)

            item_id = db.add_clipboard_item(text, content_type)
            if item_id:
                new_item = {
                    "id": item_id,
                    "content": text,
                    "content_type": content_type,
                    "is_pinned": 0,
                    "created_at": time.time()
                }
                self.item_added.emit(new_item)
        except Exception as e:
            print(f"Clipboard capture error: {e}")

    @staticmethod
    def detect_type(text):
        # URL detection
        url_regex = re.compile(
            r'^(?:http|ftp)s?://' # http:// or https://
            r'(?:(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+(?:[A-Z]{2,6}\.?|[A-Z0-9-]{2,}\.?)|' # domain...
            r'localhost|' # localhost...
            r'\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})' # ...or ip
            r'(?::\d+)?' # optional port
            r'(?:/?|[/?]\S+)$', re.IGNORECASE
        )
        if url_regex.match(text) or text.startswith("www."):
            return "url"

        # Code detection
        code_keywords = [
            "def ", "class ", "import ", "from ", "function ", "const ", "let ", "var ",
            "SELECT ", "FROM ", "WHERE ", "public static", "void ", "<html", "console.log",
            "=>", "return ", "if (", "for (", "while (", "{", "}"
        ]
        if any(kw in text for kw in code_keywords) and ("\n" in text or ";" in text or "{" in text):
            return "code"

        return "text"

    def copy_text(self, text):
        """Copies text back to Windows clipboard."""
        self.last_text = text.strip() # prevent re-capturing
        self.clipboard.setText(text)
        return True

    @staticmethod
    def format_time_ago(timestamp):
        diff = max(0, time.time() - timestamp)
        if diff < 60:
            return "Just now"
        elif diff < 3600:
            m = int(diff // 60)
            return f"{m}m ago"
        elif diff < 86400:
            h = int(diff // 3600)
            return f"{h}h ago"
        else:
            d = int(diff // 86400)
            return f"{d}d ago"
