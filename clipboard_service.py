import hashlib
import re
import time
import os
import sys
from PyQt6.QtCore import QObject, pyqtSignal, QByteArray, QBuffer, QIODevice, Qt
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import database as db

class ClipboardService(QObject):
    item_added = pyqtSignal(dict) # new clipboard item dict

    def __init__(self):
        super().__init__()
        self.last_text = ""
        self.last_image_sig = ""
        self._is_monitoring = True
        self.clipboard = QApplication.clipboard()
        self.clipboard.dataChanged.connect(self.on_clipboard_changed)
        self.load_settings()

    def load_settings(self):
        enabled = db.get_setting("clipboard_enabled", "1") == "1"
        paused = db.get_setting("clipboard_paused", "0") == "1"
        self._is_monitoring = enabled and not paused

    @staticmethod
    def _image_signature(img):
        thumb = img.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        thumb.save(buf, "PNG")
        buf.close()
        digest = hashlib.sha256(bytes(ba)).hexdigest()[:14]
        return f"{img.width()}x{img.height()}_{digest}"

    def on_clipboard_changed(self):
        if not self._is_monitoring:
            return

        try:
            text = (self.clipboard.text() or "").strip()
            mime = self.clipboard.mimeData()
            if mime and mime.hasImage() and not text:
                img = self.clipboard.image()
                if img.isNull():
                    return
                sig = self._image_signature(img)
                if sig == self.last_image_sig:
                    return
                self.last_image_sig = sig

                img_dir = db.get_clip_images_dir()
                os.makedirs(img_dir, exist_ok=True)
                img_path = os.path.join(img_dir, f"clip_{sig}.png")
                if not os.path.exists(img_path):
                    if not img.save(img_path, "PNG"):
                        return

                item_id = db.add_clipboard_item(img_path, content_type="image")
                if item_id:
                    self.item_added.emit({
                        "id": item_id,
                        "content": img_path,
                        "content_type": "image",
                        "is_pinned": 0,
                        "created_at": time.time()
                    })
                return

            if not text:
                return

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

    def copy_image(self, img_path):
        """Copies a captured screenshot/image file back to Windows clipboard."""
        if not img_path or not os.path.exists(img_path):
            return False
        img = QImage(img_path)
        if img.isNull():
            return False
        self.last_image_sig = self._image_signature(img)
        self.clipboard.setImage(img)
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
