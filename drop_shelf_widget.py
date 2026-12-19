import os
import tempfile
import time

from PyQt6.QtCore import Qt, QMimeData, QUrl, QPoint, pyqtSignal, QSize
from PyQt6.QtGui import QColor, QDrag, QPixmap, QPainter, QPainterPath, QCursor
from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QHBoxLayout, QVBoxLayout,
    QFrame, QScrollArea
)
from system_tools_service import SmoothScrollController

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".ico"}


def _human_size(path):
    if os.path.isdir(path):
        return "Folder"
    try:
        sz = os.path.getsize(path)
    except OSError:
        return ""
    if sz < 1024:
        return f"{sz} B"
    if sz < 1024 * 1024:
        return f"{sz / 1024.0:.0f} KB"
    return f"{sz / (1024.0 * 1024.0):.1f} MB"


def _tag_for_path(path):
    if os.path.isdir(path):
        return "DIR", "rgba(245, 158, 11, 80)", "#FDE68A"
    ext = os.path.splitext(path)[1].lower()
    if ext in _IMAGE_EXTS:
        return "IMG", "rgba(16, 185, 129, 80)", "#6EE7B7"
    if ext in (".zip", ".7z", ".rar", ".tar", ".gz"):
        return "ARC", "rgba(168, 85, 247, 80)", "#DDD6FE"
    if ext:
        return ext.lstrip(".").upper()[:4], "rgba(14, 165, 233, 80)", "#7DD3FC"
    return "FILE", "rgba(100, 116, 139, 80)", "#E2E8F0"


class _DropShelfChip(QFrame):
    """Draggable file/folder row that lets users drag files back out into any Windows app."""

    remove_clicked = pyqtSignal(str)

    def __init__(self, file_path, is_temp=False, parent=None):
        super().__init__(parent)
        self.file_path = file_path
        self.is_temp = is_temp
        self._drag_start = None
        self.setFixedHeight(28)
        self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
        self.setStyleSheet("""
            QFrame {
                background: rgba(20, 34, 62, 200);
                border: 1px solid rgba(56, 189, 248, 80);
                border-radius: 10px;
            }
            QFrame:hover {
                background: rgba(34, 58, 102, 225);
                border: 1px solid rgba(186, 230, 253, 185);
            }
        """)

        rl = QHBoxLayout(self)
        rl.setContentsMargins(6, 0, 5, 0)
        rl.setSpacing(6)

        tag_txt, tag_bg, tag_fg = _tag_for_path(file_path)
        tag_lbl = QLabel(tag_txt)
        tag_lbl.setFixedSize(34, 16)
        tag_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tag_lbl.setStyleSheet(
            f"background: {tag_bg}; color: {tag_fg}; border: none; border-radius: 6px; font-size: 8.5px; font-weight: 800;"
        )
        rl.addWidget(tag_lbl)

        name = os.path.basename(file_path) or file_path
        name_lbl = QLabel(name)
        name_lbl.setToolTip(f"{file_path}\nDrag out into another app, or click ↗ to open")
        name_lbl.setStyleSheet(
            "background: transparent; border: none; color: #F8FAFC; "
            "font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10.5px; font-weight: 600;"
        )
        rl.addWidget(name_lbl, stretch=1)

        sz_txt = _human_size(file_path)
        if sz_txt:
            sz_lbl = QLabel(sz_txt)
            sz_lbl.setStyleSheet("background: transparent; border: none; color: #94A3B8; font-size: 9.5px; font-weight: 600;")
            rl.addWidget(sz_lbl)

        open_btn = QPushButton("↗")
        open_btn.setFixedSize(18, 18)
        open_btn.setToolTip("Open file / folder")
        open_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        open_btn.clicked.connect(self._open_item)
        open_btn.setStyleSheet("""
            QPushButton { background: transparent; border: none; color: #7DD3FC; font-size: 11px; font-weight: 700; }
            QPushButton:hover { color: #FFFFFF; }
        """)
        rl.addWidget(open_btn)

        rm_btn = QPushButton("×")
        rm_btn.setFixedSize(18, 18)
        rm_btn.setToolTip("Remove from shelf")
        rm_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        rm_btn.clicked.connect(lambda: self.remove_clicked.emit(self.file_path))
        rm_btn.setStyleSheet("""
            QPushButton { background: transparent; border: none; color: #94A3B8; font-size: 13px; font-weight: 700; }
            QPushButton:hover { color: #F87171; }
        """)
        rl.addWidget(rm_btn)

    def _open_item(self):
        try:
            os.startfile(self.file_path)
        except Exception:
            pass

    def _build_drag_pixmap(self):
        pix = QPixmap(140, 28)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(1, 1, 138, 26, 10, 10)
        p.fillPath(path, QColor(14, 165, 233, 210))
        p.setPen(QColor(255, 255, 255))
        name = os.path.basename(self.file_path) or self.file_path
        if len(name) > 18:
            name = name[:15] + "..."
        p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, name)
        p.end()
        return pix

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_start is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            if (event.pos() - self._drag_start).manhattanLength() >= QApplication.startDragDistance():
                self._drag_start = None
                if os.path.exists(self.file_path):
                    drag = QDrag(self)
                    mime = QMimeData()
                    mime.setUrls([QUrl.fromLocalFile(self.file_path)])
                    drag.setMimeData(mime)
                    drag.setPixmap(self._build_drag_pixmap())
                    drag.setHotSpot(QPoint(24, 14))
                    drag.exec(Qt.DropAction.CopyAction)
                return
        super().mouseMoveEvent(event)


class AppleDropShelfWidget(QWidget):
    """Temporary drag-and-drop file tray inside DynamicNotch."""

    items_changed = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []  # list of (abs_path, is_temp)
        self._temp_dir = os.path.join(tempfile.gettempdir(), "dn_drop_shelf")
        self.setAcceptDrops(True)
        self._build_ui()
        self._refresh_list()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(5)

        bar = QHBoxLayout()
        bar.setSpacing(6)

        self.info_lbl = QLabel("File Drop Shelf • Drop here or drag items out")
        self.info_lbl.setStyleSheet(
            "background: transparent; border: none; color: #BAE6FD; "
            "font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10px; font-weight: 700;"
        )
        bar.addWidget(self.info_lbl, stretch=1)

        pill_ss = """
            QPushButton {
                background: rgba(24, 38, 66, 195); color: #E2E8F0;
                border: 1px solid rgba(56, 189, 248, 85); border-radius: 10px;
                font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 9.5px; font-weight: 700;
                padding: 0 9px;
            }
            QPushButton:hover { background: rgba(38, 64, 110, 225); color: #FFFFFF; border-color: #BAE6FD; }
        """
        self.paste_btn = QPushButton("Paste")
        self.paste_btn.setFixedHeight(22)
        self.paste_btn.setToolTip("Add copied files or images from Clipboard")
        self.paste_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.paste_btn.setStyleSheet(pill_ss)
        self.paste_btn.clicked.connect(self.paste_from_clipboard)
        bar.addWidget(self.paste_btn)

        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setFixedHeight(22)
        self.clear_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.clear_btn.setStyleSheet(pill_ss)
        self.clear_btn.clicked.connect(self.clear_items)
        bar.addWidget(self.clear_btn)
        root.addLayout(bar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; } QScrollArea > QWidget > QWidget { background: transparent; }")

        self.host = QWidget()
        self.host_lay = QVBoxLayout(self.host)
        self.host_lay.setContentsMargins(0, 0, 0, 0)
        self.host_lay.setSpacing(4)
        self.scroll.setWidget(self.host)
        self._smooth_scroll = SmoothScrollController(self.scroll)
        root.addWidget(self.scroll, stretch=1)

    @staticmethod
    def can_accept_mime(mime):
        if mime is None:
            return False
        if mime.hasUrls() and any(u.isLocalFile() for u in mime.urls()):
            return True
        return bool(mime.hasImage())

    def add_paths(self, paths, is_temp=False):
        added = 0
        existing = {p for p, _ in self._items}
        for raw in paths:
            p = os.path.abspath(str(raw))
            if os.path.exists(p) and p not in existing:
                self._items.insert(0, (p, is_temp))
                existing.add(p)
                added += 1
        if added:
            self._refresh_list()
            self.items_changed.emit(len(self._items))
        return added

    def handle_mime_data(self, mime):
        if mime is None:
            return 0
        if mime.hasUrls():
            local_paths = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]
            if local_paths:
                return self.add_paths(local_paths, is_temp=False)
        if mime.hasImage():
            img = mime.imageData()
            if img is not None and not img.isNull():
                os.makedirs(self._temp_dir, exist_ok=True)
                fpath = os.path.join(self._temp_dir, f"shelf_{int(time.time() * 1000)}.png")
                if img.save(fpath, "PNG"):
                    return self.add_paths([fpath], is_temp=True)
        return 0

    def paste_from_clipboard(self):
        cb = QApplication.clipboard()
        if cb is not None:
            self.handle_mime_data(cb.mimeData())

    def remove_item(self, path):
        kept = []
        for p, is_temp in self._items:
            if p == path:
                if is_temp and os.path.isfile(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
            else:
                kept.append((p, is_temp))
        self._items = kept
        self._refresh_list()
        self.items_changed.emit(len(self._items))

    def clear_items(self):
        for p, is_temp in self._items:
            if is_temp and os.path.isfile(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        self._items = []
        self._refresh_list()
        self.items_changed.emit(0)

    def item_count(self):
        return len(self._items)

    def _refresh_list(self):
        while self.host_lay.count():
            ch = self.host_lay.takeAt(0)
            if ch.widget() is not None:
                ch.widget().deleteLater()

        n = len(self._items)
        self.info_lbl.setText(
            f"{n} item{'s' if n != 1 else ''} ready • Drag out to any app" if n else
            "Drop files anywhere onto notch • Or Paste copied files"
        )

        if self._items:
            for p, is_temp in self._items:
                chip = _DropShelfChip(p, is_temp=is_temp)
                chip.remove_clicked.connect(self.remove_item)
                self.host_lay.addWidget(chip)
        else:
            empty = QFrame()
            empty.setFixedHeight(68)
            empty.setStyleSheet("""
                QFrame {
                    background: rgba(16, 28, 52, 130);
                    border: 1.5px dashed rgba(56, 189, 248, 105);
                    border-radius: 14px;
                }
            """)
            el = QVBoxLayout(empty)
            el.setContentsMargins(8, 6, 8, 6)
            el.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl = QLabel("Drag files or screenshots onto the notch to stage them here")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet(
                "background: transparent; border: none; color: #94A3B8; "
                "font-family: 'Segoe UI Variable Text', -apple-system, sans-serif; font-size: 10.5px; font-weight: 600;"
            )
            el.addWidget(lbl)
            self.host_lay.addWidget(empty)
        self.host_lay.addStretch()

    def dragEnterEvent(self, event):
        if self.can_accept_mime(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        if self.handle_mime_data(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dropEvent(event)
