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
        new_hk = (hotkey_str or "").strip().lower()
        if not new_hk:
            return False

        prev_hk = self.current_hotkey
        if self.hook_id is not None:
            try:
                keyboard.remove_hotkey(self.hook_id)
            except Exception:
                pass
            self.hook_id = None

        try:
            self.hook_id = keyboard.add_hotkey(new_hk, self._on_triggered)
            self.current_hotkey = new_hk
            return True
        except Exception as e:
            print(f"Failed to register global hotkey {new_hk}: {e}")
            if prev_hk and prev_hk != new_hk:
                try:
                    self.hook_id = keyboard.add_hotkey(prev_hk, self._on_triggered)
                    self.current_hotkey = prev_hk
                except Exception:
                    pass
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
