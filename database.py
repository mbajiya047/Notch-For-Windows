import sqlite3
import os
import json
import time

DB_PATH = os.path.join(os.path.dirname(__file__), "notch_data.db")

DEFAULT_SETTINGS = {
    "theme": "dark",
    "ollama_url": "http://localhost:11434",
    "ollama_model": "llama3",
    "ai_enabled": "1",
    "hotkey": "ctrl+space",
    "start_with_windows": "0",
    "clipboard_enabled": "1",
    "clipboard_paused": "0",
    "max_clipboard_items": "50",
    "auto_delete_days": "never",
    "notch_display": "primary",
    "volume_step": "5",
    "animation_speed": "normal"
}

def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_connection()
    c = conn.cursor()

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

    # AI Chat conversation history
    c.execute("""
        CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            timestamp REAL NOT NULL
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

def get_all_settings():
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT key, value FROM settings")
    rows = c.fetchall()
    conn.close()
    res = dict(DEFAULT_SETTINGS)
    for r in rows:
        res[r["key"]] = r["value"]
    return res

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

def get_clipboard_items(search_query=None, limit=50):
    conn = get_connection()
    c = conn.cursor()
    if search_query and search_query.strip():
        query = f"%{search_query.strip()}%"
        c.execute("""
            SELECT * FROM clipboard_history
            WHERE content LIKE ?
            ORDER BY is_pinned DESC, id DESC
            LIMIT ?
        """, (query, limit))
    else:
        c.execute("""
            SELECT * FROM clipboard_history
            ORDER BY is_pinned DESC, id DESC
            LIMIT ?
        """, (limit,))
    rows = c.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def toggle_pin_clipboard(item_id):
    conn = get_connection()
    c = conn.cursor()
    c.execute("UPDATE clipboard_history SET is_pinned = 1 - is_pinned WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()

def delete_clipboard_item(item_id):
    conn = get_connection()
    c = conn.cursor()
    c.execute("DELETE FROM clipboard_history WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()

def clear_clipboard_history():
    conn = get_connection()
    c = conn.cursor()
    # Keep pinned items or clear all unpinned
    c.execute("DELETE FROM clipboard_history WHERE is_pinned = 0")
    conn.commit()
    conn.close()

def purge_clipboard():
    try:
        max_items = int(get_setting("max_clipboard_items", "50"))
    except ValueError:
        max_items = 50

    auto_del = get_setting("auto_delete_days", "never")
    now = time.time()

    conn = get_connection()
    c = conn.cursor()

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

# --- AI Chat History ---
def add_chat_message(role, content):
    conn = get_connection()
    c = conn.cursor()
    c.execute("INSERT INTO chat_history (role, content, timestamp) VALUES (?, ?, ?)", (role, content, time.time()))
    conn.commit()
    conn.close()

def get_chat_history(limit=50):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT role, content, timestamp FROM chat_history ORDER BY id ASC LIMIT ?", (limit,))
    rows = c.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def clear_chat_history():
    conn = get_connection()
    c = conn.cursor()
    c.execute("DELETE FROM chat_history")
    conn.commit()
    conn.close()

# --- Data Export / Import ---
def export_all_data():
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT key, value FROM settings")
    settings = {r["key"]: r["value"] for r in c.fetchall()}
    c.execute("SELECT content, content_type, is_pinned, created_at FROM clipboard_history")
    clipboard = [dict(r) for r in c.fetchall()]
    c.execute("SELECT role, content, timestamp FROM chat_history")
    chat = [dict(r) for r in c.fetchall()]
    conn.close()
    return json.dumps({
        "settings": settings,
        "clipboard": clipboard,
        "chat": chat,
        "exported_at": time.time()
    }, indent=2)

def import_data(json_str):
    data = json.loads(json_str)
    conn = get_connection()
    c = conn.cursor()
    if "settings" in data:
        for k, v in data["settings"].items():
            c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, str(v)))
    if "clipboard" in data:
        for item in data["clipboard"]:
            c.execute(
                "INSERT INTO clipboard_history (content, content_type, is_pinned, created_at) VALUES (?, ?, ?, ?)",
                (item["content"], item.get("content_type", "text"), item.get("is_pinned", 0), item.get("created_at", time.time()))
            )
    conn.commit()
    conn.close()

# Initialize on import
init_db()
