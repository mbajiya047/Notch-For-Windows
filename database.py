import sqlite3
import os
import sys
import time


def _resolve_db_path():
    """Stores notch_data.db persistently next to the EXE (or %LOCALAPPDATA%/DynamicNotch) when frozen."""
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidate = os.path.join(exe_dir, "notch_data.db")
        try:
            probe = os.path.join(exe_dir, ".dn_write_probe")
            with open(probe, "w"):
                pass
            os.remove(probe)
            return candidate
        except Exception:
            local_dir = os.path.join(os.environ.get("LOCALAPPDATA", exe_dir), "DynamicNotch")
            os.makedirs(local_dir, exist_ok=True)
            return os.path.join(local_dir, "notch_data.db")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "notch_data.db")


DB_PATH = _resolve_db_path()

DEFAULT_SETTINGS = {
    "hotkey": "ctrl+space",
    "start_with_windows": "0",
    "auto_update_check": "1",
    "clipboard_enabled": "1",
    "clipboard_paused": "0",
    "max_clipboard_items": "50",
    "auto_delete_days": "never",
    "theme_preset": "auto",
    "glow_intensity": "100",
    "monitor_index": "0",
    "top_offset_px": "0",
    "pill_show_battery": "1",
    "pill_show_face": "1",
    "pill_show_wave": "1",
    "pill_show_clock": "1",
    "pill_show_privacy": "1",
    "open_on_hover": "1",
    "hud_popups_enabled": "1",
    "auto_collapse_ms": "180",
    "clock_24h": "1",
    "timer_focus_min": "25",
    "timer_break_min": "5",
}

def get_connection():
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA synchronous=NORMAL;")
    except Exception:
        pass
    return conn

def init_db():
    conn = get_connection()
    c = conn.cursor()
    try:
        c.execute("PRAGMA journal_mode=WAL;")
    except Exception:
        pass

    # Settings table
    c.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)

    # Populate default settings if missing
    for k, v in DEFAULT_SETTINGS.items():
        c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

    # Clipboard history table
    c.execute("""
        CREATE TABLE IF NOT EXISTS clipboard_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL,
            content_type TEXT NOT NULL,
            is_pinned INTEGER DEFAULT 0,
            created_at REAL NOT NULL
        )
    """)

    conn.commit()
    conn.close()

# --- Settings ---
def get_setting(key, default=None):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT value FROM settings WHERE key = ?", (key,))
    row = c.fetchone()
    conn.close()
    if row:
        return row["value"]
    return default if default is not None else DEFAULT_SETTINGS.get(key)

def set_setting(key, value):
    conn = get_connection()
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, str(value)))
    conn.commit()
    conn.close()


def set_settings_bulk(items):
    """Persists multiple (key, value) pairs in one SQLite transaction."""
    pairs = [(str(k), str(v)) for k, v in items]
    if not pairs:
        return
    conn = get_connection()
    c = conn.cursor()
    c.executemany("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", pairs)
    conn.commit()
    conn.close()


def get_all_settings():
    """Fetches all settings in one SQLite round-trip merged with DEFAULT_SETTINGS."""
    res = dict(DEFAULT_SETTINGS)
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT key, value FROM settings")
    for row in c.fetchall():
        res[row["key"]] = row["value"]
    conn.close()
    return res


def reset_user_settings(preserve_keys=None):
    """Restores all known settings in DEFAULT_SETTINGS while optionally keeping specific keys."""
    keep = set(preserve_keys or ())
    conn = get_connection()
    c = conn.cursor()
    for k, v in DEFAULT_SETTINGS.items():
        if k not in keep:
            c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, str(v)))
    conn.commit()
    conn.close()

# --- Clipboard History ---
def add_clipboard_item(content, content_type="text"):
    if not content or not content.strip():
        return None
    content = content.strip()
    conn = get_connection()
    c = conn.cursor()

    # Check if duplicate of most recent item
    c.execute("SELECT id, content FROM clipboard_history ORDER BY id DESC LIMIT 1")
    last = c.fetchone()
    if last and last["content"] == content:
        # Update timestamp only
        c.execute("UPDATE clipboard_history SET created_at = ? WHERE id = ?", (time.time(), last["id"]))
        conn.commit()
        item_id = last["id"]
        conn.close()
        return item_id

    now = time.time()
    c.execute(
        "INSERT INTO clipboard_history (content, content_type, is_pinned, created_at) VALUES (?, ?, 0, ?)",
        (content, content_type, now)
    )
    conn.commit()
    item_id = c.lastrowid
    conn.close()

    # Auto purge based on max items
    purge_clipboard()
    return item_id

def get_clipboard_items(search_query=None, content_type=None, limit=50):
    conn = get_connection()
    c = conn.cursor()
    clauses = []
    params = []
    if content_type and str(content_type).lower() != "all":
        clauses.append("LOWER(content_type) = ?")
        params.append(str(content_type).lower())
    if search_query and search_query.strip():
        clauses.append("content LIKE ?")
        params.append(f"%{search_query.strip()}%")
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    c.execute(f"""
        SELECT * FROM clipboard_history
        {where_sql}
        ORDER BY is_pinned DESC, id DESC
        LIMIT ?
    """, tuple(params))
    rows = c.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_clip_images_dir():
    return os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "clip_images")

def _cleanup_orphan_images(candidate_paths):
    paths = [p for p in (candidate_paths or []) if p]
    if not paths:
        return
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT content FROM clipboard_history WHERE content_type = 'image'")
    still_used = {r["content"] for r in c.fetchall()}
    conn.close()
    for p in set(paths):
        if p not in still_used and os.path.isfile(p):
            try:
                os.remove(p)
            except OSError:
                pass

def toggle_pin_clipboard(item_id):
    conn = get_connection()
    c = conn.cursor()
    c.execute("UPDATE clipboard_history SET is_pinned = 1 - is_pinned WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()

def delete_clipboard_item(item_id):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT content, content_type FROM clipboard_history WHERE id = ?", (item_id,))
    row = c.fetchone()
    c.execute("DELETE FROM clipboard_history WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    if row and row["content_type"] == "image":
        _cleanup_orphan_images([row["content"]])

def clear_clipboard_history():
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT content FROM clipboard_history WHERE is_pinned = 0 AND content_type = 'image'")
    old_imgs = [r["content"] for r in c.fetchall()]
    # Keep pinned items or clear all unpinned
    c.execute("DELETE FROM clipboard_history WHERE is_pinned = 0")
    conn.commit()
    conn.close()
    _cleanup_orphan_images(old_imgs)

def purge_clipboard():
    try:
        max_items = int(get_setting("max_clipboard_items", "50"))
    except ValueError:
        max_items = 50

    auto_del = get_setting("auto_delete_days", "never")
    now = time.time()

    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT content FROM clipboard_history WHERE is_pinned = 0 AND content_type = 'image'")
    img_candidates = [r["content"] for r in c.fetchall()]

    # Time based purge (unpinned only)
    if auto_del == "1 hour":
        cutoff = now - 3600
        c.execute("DELETE FROM clipboard_history WHERE is_pinned = 0 AND created_at < ?", (cutoff,))
    elif auto_del == "1 day":
        cutoff = now - 86400
        c.execute("DELETE FROM clipboard_history WHERE is_pinned = 0 AND created_at < ?", (cutoff,))
    elif auto_del == "7 days":
        cutoff = now - (7 * 86400)
        c.execute("DELETE FROM clipboard_history WHERE is_pinned = 0 AND created_at < ?", (cutoff,))

    # Limit total items
    c.execute("""
        DELETE FROM clipboard_history
        WHERE is_pinned = 0 AND id NOT IN (
            SELECT id FROM clipboard_history
            ORDER BY is_pinned DESC, id DESC
            LIMIT ?
        )
    """, (max_items,))

    conn.commit()
    conn.close()
    _cleanup_orphan_images(img_candidates)

# Initialize on import
init_db()
