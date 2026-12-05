#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GIGACHAT-AGENT — версия с webview-интерфейсом.

Интерфейс — HTML со стеклом и блюром, рендерится WebView2 (GPU).
Python отвечает за базу, потоковые ответы и создание файлов.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from queue import Empty, Queue
from typing import Any, Dict, List, Optional

from gigachat_agent import (
    BUILTIN_CREDENTIALS,
    AgentError,
    Config,
    GigaChatClient,
    load_config,
    meta_get,
    meta_set,
    open_db,
)

try:
    import webview
except ImportError:
    print("Не установлен pywebview: pip install pywebview")
    raise SystemExit(2)

PATTERNS = [
    ("table", r"таблиц|таблич|xlsx|эксел|сводк"),
    ("slides", r"презентац|слайд|pptx"),
    ("image", r"картинк|изображени|нарису|фото"),
    ("code", r"напиши код|скрипт|программ|код на|файл кода"),
]

TOOL_TITLES = {
    "table": "таблица",
    "slides": "презентация",
    "image": "картинка",
    "code": "код",
}

DEFAULT_DIRS = ("dir_work", "dir_tables", "dir_slides", "dir_images", "dir_code")


def ui_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "ui" / "index.html"


def detect_tool(text: str) -> Optional[str]:
    low = text.lower().strip()
    if low.startswith("/table"):
        return "table"
    if low.startswith("/slides"):
        return "slides"
    if low.startswith("/image"):
        return "image"
    if low.startswith("/code"):
        return "code"
    for kind, pattern in PATTERNS:
        if re.search(pattern, low):
            return kind
    return None


class Api:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.client = GigaChatClient(cfg)
        self.conn = open_db(check_same_thread=False)
        self.current: Optional[int] = None
        self.last_sent: Optional[int] = None
        self.events: Queue = Queue()
        self.busy = False

        rows = self.conn.execute("SELECT id FROM chats ORDER BY updated DESC LIMIT 1").fetchall()
        if rows:
            self.current = rows[0][0]
        else:
            self.current = self._create_chat()

    def _create_chat(self) -> int:
        now = time.time()
        cur = self.conn.execute(
            "INSERT INTO chats(title, created, updated) VALUES(?, ?, ?)",
            ("Новый чат", now, now),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def _chats(self) -> List[Dict[str, Any]]:
        rows = self.conn.execute("SELECT id, title FROM chats ORDER BY updated DESC LIMIT 40").fetchall()
        return [{"id": r[0], "title": r[1]} for r in rows]

    def _messages(self, chat_id: int) -> List[Dict[str, str]]:
        rows = self.conn.execute(
            "SELECT role, content FROM messages WHERE chat_id = ? AND content != '' ORDER BY id",
            (chat_id,),
        ).fetchall()
        return [{"role": r[0], "content": r[1]} for r in rows]

    def get_state(self) -> Dict[str, Any]:
        settings = {key: (meta_get(self.conn, key) or "") for key in DEFAULT_DIRS}
        return {
            "chats": self._chats(),
            "current": self.current,
            "model": self.cfg.model,
            "settings": settings,
        }

    def open_chat(self, chat_id: int) -> Dict[str, Any]:
        if self.busy:
            return {"ok": False}
        self.current = int(chat_id)
        return {"ok": True}

    def new_chat(self) -> Dict[str, Any]:
        if self.busy:
            return {"ok": False}
        self.current = self._create_chat()
        self.last_sent = None
        return {"ok": True}

    def delete_chat(self, chat_id: int) -> Dict[str, Any]:
        if self.busy:
            return {"ok": False}
        chat_id = int(chat_id)
        self.conn.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
        self.conn.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
        self.conn.commit()
        if self.current == chat_id:
            rows = self.conn.execute("SELECT id FROM chats ORDER BY updated DESC LIMIT 1").fetchall()
            self.current = rows[0][0] if rows else self._create_chat()
            self.last_sent = None
        return {"ok": True}

    def save_settings(self, payload: Dict[str, str]) -> Dict[str, Any]:
        for key in DEFAULT_DIRS:
            if key not in payload:
                continue
            value = str(payload.get(key) or "").strip()
            if value:
                meta_set(self.conn, key, value)
            else:
                self.conn.execute("DELETE FROM meta WHERE key = ?", (key,))
        self.conn.commit()
        return {"ok": True}

    def open_path(self, path: str) -> Dict[str, Any]:
        try:
            os.startfile(path)
            return {"ok": True}
        except OSError as exc:
            return {"ok": False, "error": str(exc)}

    def poll(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "delta": "",
            "done": False,
            "error": None,
            "tool": None,
            "chats": self._chats(),
            "current": self.current,
            "model": self.cfg.model,
        }

        while True:
            try:
                kind, value = self.events.get_nowait()
            except Empty:
                break
            if kind == "delta":
                payload["delta"] += value
            elif kind == "done":
                payload["done"] = True
                self.busy = False
            elif kind == "error":
                payload["error"] = value
                payload["done"] = True
                self.busy = False
            elif kind == "tool":
                payload["tool"] = value

        if self.current != self.last_sent:
            payload["loaded"] = self._messages(self.current)
            self.last_sent = self.current
        return payload

    def send(self, text: str) -> Dict[str, Any]:
        text = (text or "").strip()
        if not text or self.busy or not self.current:
            return {"ok": False}

        now = time.time()
        self.conn.execute(
            "INSERT INTO messages(chat_id, role, content, ts) VALUES(?, ?, ?, ?)",
            (self.current, "user", text, now),
        )
        row = self.conn.execute("SELECT title FROM chats WHERE id = ?", (self.current,)).fetchone()
        if row and row[0] == "Новый чат":
            short = " ".join(text.split())[:38]
            self.conn.execute(
                "UPDATE chats SET title = ? WHERE id = ?", (short or "Новый чат", self.current)
            )
        self.conn.execute("UPDATE chats SET updated = ? WHERE id = ?", (now, self.current))
        cur = self.conn.execute(
            "INSERT INTO messages(chat_id, role, content, ts) VALUES(?, ?, ?, ?)",
            (self.current, "assistant", "", now),
        )
        draft_id = int(cur.lastrowid)
        self.conn.commit()

        self.busy = True
        kind = detect_tool(text)
        if kind:
            threading.Thread(
                target=self._run_tool, args=(kind, text, draft_id), daemon=True
            ).start()
        else:
            threading.Thread(
                target=self._run_chat, args=(text, draft_id), daemon=True
            ).start()
        return {"ok": True}

    def _run_chat(self, text: str, draft_id: int) -> None:
        conn = open_db()
        chunks: List[str] = []
        try:
            rows = conn.execute(
                "SELECT role, content FROM messages WHERE chat_id = ? AND content != '' AND id != ? ORDER BY id",
                (self.current, draft_id),
            ).fetchall()
            messages = [{"role": "system", "content": self.cfg.system_prompt}]
            for role, content in rows:
                if role in ("user", "assistant") and content:
                    messages.append({"role": role, "content": content})

            last_save = 0.0

            def on_delta(piece: str) -> None:
                nonlocal last_save
                chunks.append(piece)
                self.events.put(("delta", piece))
                ts = time.time()
                if ts - last_save > 1.0:
                    conn.execute(
                        "UPDATE messages SET content = ? WHERE id = ?",
                        ("".join(chunks), draft_id),
                    )
                    conn.commit()
                    last_save = ts

            answer = self.client.ask(messages, on_delta)
            conn.execute("UPDATE messages SET content = ? WHERE id = ?", (answer, draft_id))
            conn.execute("UPDATE chats SET updated = ? WHERE id = ?", (time.time(), self.current))
            conn.commit()
            self.events.put(("done", None))
        except AgentError as exc:
            if chunks:
                conn.execute("UPDATE messages SET content = ? WHERE id = ?", ("".join(chunks), draft_id))
            else:
                conn.execute("DELETE FROM messages WHERE id = ?", (draft_id,))
            conn.commit()
            self.events.put(("error", str(exc)))
        except Exception as exc:  # noqa: BLE001
            self.events.put(("error", f"{type(exc).__name__}: {exc}"))
        finally:
            conn.close()

    def _run_tool(self, kind: str, text: str, draft_id: int) -> None:
        conn = open_db()
        try:
            from gigachat_tools import ask_code, ask_slides, ask_table, folder, generate_image

            target = folder(conn, kind)
            if kind == "table":
                path = ask_table(self.client, text, target)
            elif kind == "slides":
                path = ask_slides(self.client, text, target)
            elif kind == "code":
                name = re.search(r"([\w\-]+\.(py|js|ts|html|css|json|md|txt|sql|cs|cpp|java))", text)
                filename = name.group(1) if name else time.strftime("%Y%m%d-%H%M%S") + ".py"
                path = ask_code(self.client, text, target / filename)
            else:
                path = generate_image(self.client, text, target)

            conn.execute(
                "UPDATE messages SET content = ? WHERE id = ?", (f"готово: {path}", draft_id)
            )
            conn.execute("UPDATE chats SET updated = ? WHERE id = ?", (time.time(), self.current))
            conn.commit()
            self.events.put(("tool", {"title": TOOL_TITLES.get(kind, kind), "path": str(path)}))
            self.events.put(("done", None))
        except AgentError as exc:
            conn.execute("DELETE FROM messages WHERE id = ?", (draft_id,))
            conn.commit()
            self.events.put(("error", str(exc)))
        except Exception as exc:  # noqa: BLE001
            self.events.put(("error", f"{type(exc).__name__}: {exc}"))
        finally:
            conn.close()


def load_key() -> Optional[Config]:
    if BUILTIN_CREDENTIALS:
        cfg = Config(credentials=BUILTIN_CREDENTIALS)
    else:
        conn = open_db()
        cred = meta_get(conn, "credentials")
        conn.close()
        if cred:
            cfg = Config(credentials=cred)
        else:
            try:
                cfg = load_config(None)
            except AgentError:
                return None
    return cfg


def main() -> int:
    cfg = load_key()
    if not cfg:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("GIGACHAT-AGENT", "Ключ GigaChat не найден.")
        return 2

    api = Api(cfg)
    webview.create_window(
        "GIGACHAT-AGENT",
        url=str(ui_path()),
        js_api=api,
        width=1180,
        height=780,
        min_size=(900, 600),
        background_color="#f7a8cb",
        text_select=True,
    )
    webview.start(gui="edgechromium")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
