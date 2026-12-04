import keyboard
from PyQt6.QtCore import QObject, pyqtSignal

class HotkeyService(QObject):
    hotkey_triggered = pyqtSignal()

    def __init__(self, initial_hotkey="ctrl+space"):
        super().__init__()
        self.current_hotkey = initial_hotkey
        self.hook_id = None
        self.register_hotkey(initial_hotkey)

    def register_hotkey(self, hotkey_str):
        if self.hook_id is not None:
            try:
                keyboard.remove_hotkey(self.hook_id)
            except Exception:
                pass
            self.hook_id = None

        self.current_hotkey = hotkey_str
        try:
            self.hook_id = keyboard.add_hotkey(hotkey_str, self._on_triggered)
            return True
        except Exception as e:
            print(f"Failed to register global hotkey {hotkey_str}: {e}")
            return False

    def _on_triggered(self):
        self.hotkey_triggered.emit()

    def cleanup(self):
        if self.hook_id is not None:
            try:
                keyboard.remove_hotkey(self.hook_id)
            except Exception:
                pass
            self.hook_id = None
