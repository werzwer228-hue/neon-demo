#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GigaChat desktop agent with persistent chat history.

Одно окно: чат слева, история чатов справа. Вся переписка хранится в SQLite
в папке пользователя и переживает аварийное закрытие процесса: каждое
сообщение коммитится сразу, ответ ассистента дописывается по ходу потока.

Ключи не в коде: при первом запуске спрашиваются один раз и лежат в базе.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import sqlite3
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
API_BASE = "https://gigachat.devices.sberbank.ru/api/v1"

DEFAULT_MODEL = "GigaChat-Max"
FALLBACK_MODEL = "GigaChat"
MODELS = ["GigaChat-Max", "GigaChat-Pro", "GigaChat-Plus", "GigaChat"]

BUILTIN_CREDENTIALS = ""  # заполняется только в персональной сборке, в репозиторий не попадает
TOKEN_TTL = 25 * 60
APP_TITLE = "GigaChat-агент"


class AgentError(RuntimeError):
    """Понятная пользователю ошибка."""


@dataclass
class Config:
    credentials: str = ""
    scope: str = "GIGACHAT_API_PERS"
    model: str = DEFAULT_MODEL
    temperature: float = 0.7
    max_tokens: int = 8192
    system_prompt: str = (
        "Ты полезный ассистент. Отвечай по-русски, кратко и по делу. "
        "Если не уверен в факте — скажи об этом прямо."
    )
    verify_ssl: bool = True
    ca_bundle: str = ""
    api_base: str = API_BASE
    oauth_url: str = OAUTH_URL


def config_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "gigachat-agent"


def config_path() -> Path:
    return config_dir() / "config.json"


def db_path() -> Path:
    return config_dir() / "history.db"


def _b64(text: str) -> str:
    import base64

    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def normalize_credentials(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    if ":" in value:
        return _b64(value)
    return value


def _read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8-sig") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise AgentError(f"Файл {path} должен содержать JSON-объект.")
    return data


def load_config(explicit_path: Optional[str]) -> Config:
    """Файлы и переменные окружения. База проверяется отдельно, в GUI."""
    cfg = Config()
    candidates = []
    if explicit_path:
        candidates.append(Path(explicit_path).expanduser())
    candidates.append(Path(__file__).resolve().parent / "config.json")
    candidates.append(config_path())
    candidates.append(Path.home() / ".gigachat" / "config.json")

    for path in candidates:
        if path.is_file():
            data = _read_json(path)
            if "credentials" in data:
                cfg.credentials = str(data["credentials"]).strip()
            elif data.get("client_id") and data.get("client_secret"):
                cfg.credentials = _b64(f"{data['client_id']}:{data['client_secret']}")
            cfg.scope = str(data.get("scope") or cfg.scope)
            cfg.model = str(data.get("model") or cfg.model)
            cfg.temperature = float(data.get("temperature", cfg.temperature))
            cfg.system_prompt = str(data.get("system_prompt") or cfg.system_prompt)
            cfg.verify_ssl = bool(data.get("verify_ssl", cfg.verify_ssl))
            cfg.ca_bundle = str(data.get("ca_bundle") or cfg.ca_bundle)
            break

    if not cfg.credentials:
        env_cred = os.environ.get("GIGACHAT_CREDENTIALS", "").strip()
        if env_cred:
            cfg.credentials = env_cred
        else:
            env_id = os.environ.get("GIGACHAT_CLIENT_ID", "").strip()
            env_secret = os.environ.get("GIGACHAT_CLIENT_SECRET", "").strip()
            if env_id and env_secret:
                cfg.credentials = _b64(f"{env_id}:{env_secret}")

    cfg.scope = os.environ.get("GIGACHAT_SCOPE", cfg.scope)
    if not cfg.credentials:
        raise AgentError(
            "Не найдены ключи GigaChat.\n\n"
            "Вставь Authorization key из GigaChat Studio в окне первого запуска — "
            "он сохранится на этом компьютере."
        )
    return cfg


def _ca_candidates() -> List[Path]:
    names = ("russian_trusted_root_ca.pem", "russian_trusted_sub_ca.pem")
    roots = [
        Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)),
        Path(__file__).resolve().parent,
        Path(sys.executable).resolve().parent,
    ]
    found: List[Path] = []
    for root in roots:
        for name in names:
            path = root / name
            if path.is_file() and path not in found:
                found.append(path)
    return found


def make_ssl_context(cfg: Config) -> ssl.SSLContext:
    if not cfg.verify_ssl:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    ctx = ssl.create_default_context()
    if cfg.ca_bundle:
        path = Path(cfg.ca_bundle).expanduser()
        if not path.is_file():
            raise AgentError(f"Файл сертификата не найден: {path}")
        ctx.load_verify_locations(cafile=str(path))

    for path in _ca_candidates():
        try:
            ctx.load_verify_locations(cafile=str(path))
        except (ssl.SSLError, OSError):
            pass
    return ctx


class GigaChatClient:
    """Тонкая обёртка над REST API: токен, потоковый ответ."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.ssl_ctx = make_ssl_context(cfg)
        self._token = ""
        self._token_time = 0.0
        self._lock = threading.Lock()

    def _fetch_token(self) -> str:
        body = urllib.parse.urlencode({"scope": self.cfg.scope}).encode("utf-8")
        req = urllib.request.Request(self.cfg.oauth_url, data=body, method="POST")
        req.add_header("Authorization", f"Basic {self.cfg.credentials}")
        req.add_header("RqUID", str(uuid.uuid4()))
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        req.add_header("Accept", "application/json")
        try:
            with urllib.request.urlopen(req, context=self.ssl_ctx, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = _read_error(exc)
            raise AgentError(
                f"Авторизация не прошла (HTTP {exc.code}). {detail}\n"
                "Проверь Authorization key и scope: для физлиц это GIGACHAT_API_PERS."
            ) from exc
        except urllib.error.URLError as exc:
            reason = str(exc.reason)
            if "CERTIFICATE_VERIFY_FAILED" in reason:
                raise AgentError(
                    "Не удалось проверить сертификат сервера GigaChat.\n"
                    "Корневые сертификаты Минцифры уже встроены в приложение, "
                    "поэтому чаще всего мешает антивирус с проверкой HTTPS "
                    "(Kaspersky, ESET, Dr.Web, Avast).\n"
                    "Варианты: добавить корневой сертификат антивируса в ca_bundle, "
                    "отключить проверку HTTPS в антивирусе или выставить "
                    "проверку сертификата в настройках приложения."
                ) from exc
            raise AgentError(
                f"Нет связи с сервером авторизации GigaChat: {reason}\n"
                "Проверь интернет, VPN и файрвол."
            ) from exc
        token = payload.get("access_token")
        if not token:
            raise AgentError("Сервер вернул ответ без access_token.")
        return str(token)

    def token(self, force: bool = False) -> str:
        with self._lock:
            fresh = self._token and (time.time() - self._token_time) < TOKEN_TTL
            if force or not fresh:
                self._token = self._fetch_token()
                self._token_time = time.time()
            return self._token

    def _request(self, messages: List[Dict[str, str]], model: str, stream: bool):
        payload = {
            "model": model,
            "messages": messages,
            "temperature": self.cfg.temperature,
            "max_tokens": self.cfg.max_tokens,
            "stream": stream,
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.cfg.api_base + "/chat/completions", data=data, method="POST")
        req.add_header("Authorization", f"Bearer {self.token()}")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        return urllib.request.urlopen(req, context=self.ssl_ctx, timeout=180)

    def ask(self, messages: List[Dict[str, str]], on_delta: Callable[[str], None]) -> str:
        models = [self.cfg.model] + ([FALLBACK_MODEL] if self.cfg.model != FALLBACK_MODEL else [])
        last_error: Optional[Exception] = None

        for model in models:
            for attempt in (0, 1):
                try:
                    return self._stream_once(messages, model, on_delta)
                except urllib.error.HTTPError as exc:
                    body = _read_error(exc)
                    if exc.code == 401 and attempt == 0:
                        with self._lock:
                            self._token = ""
                        continue
                    if exc.code in (404, 422) and model != FALLBACK_MODEL:
                        last_error = AgentError(
                            f"Модель {model} недоступна на твоём тарифе. Пробую {FALLBACK_MODEL}."
                        )
                        break
                    raise AgentError(f"Ошибка API (HTTP {exc.code}). {body}") from exc
                except urllib.error.URLError as exc:
                    raise AgentError(f"Сеть недоступна: {exc.reason}") from exc
        if last_error:
            raise last_error
        raise AgentError("Не удалось получить ответ.")

    def complete(self, messages: List[Dict[str, str]], model: Optional[str] = None) -> str:
        """Обычный (не потоковый) ответ — для задач, где нужен готовый текст."""
        target = model or self.cfg.model
        for attempt in (0, 1):
            try:
                with self._request(messages, target, False) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                choices = payload.get("choices") or []
                if not choices:
                    raise AgentError("Сервер вернул пустой ответ.")
                message = choices[0].get("message") or {}
                return str(message.get("content") or "")
            except urllib.error.HTTPError as exc:
                if exc.code == 401 and attempt == 0:
                    with self._lock:
                        self._token = ""
                    continue
                body = _read_error(exc)
                raise AgentError(f"Ошибка API (HTTP {exc.code}). {body}") from exc
            except urllib.error.URLError as exc:
                raise AgentError(f"Сеть недоступна: {exc.reason}") from exc
        raise AgentError("Не удалось получить ответ.")

    def _stream_once(self, messages: List[Dict[str, str]], model: str, on_delta: Callable[[str], None]) -> str:
        collected: List[str] = []
        with self._request(messages, model, True) as resp:
            for raw in resp:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line or not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if chunk == "[DONE]":
                    break
                try:
                    obj = json.loads(chunk)
                except json.JSONDecodeError:
                    continue
                choices = obj.get("choices") or []
                if not choices:
                    continue
                piece = (choices[0].get("delta") or {}).get("content") or ""
                if piece:
                    collected.append(piece)
                    on_delta(piece)
        return "".join(collected)


def _read_error(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        if isinstance(data, dict):
            for key in ("message", "error", "detail"):
                if data.get(key):
                    return str(data[key])
        return raw[:300]
    except Exception:
        return exc.reason if isinstance(exc.reason, str) else ""


SCHEMA = """
CREATE TABLE IF NOT EXISTS chats(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL DEFAULT 'Новый чат',
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  chat_id INTEGER NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, id);
CREATE TABLE IF NOT EXISTS meta(
  key TEXT PRIMARY KEY,
  value TEXT
);
CREATE TABLE IF NOT EXISTS plans(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  chat_id INTEGER NOT NULL,
  task TEXT NOT NULL,
  steps TEXT NOT NULL,
  done TEXT NOT NULL DEFAULT '[]',
  created REAL NOT NULL
);
"""


def open_db(check_same_thread: bool = True) -> sqlite3.Connection:
    config_dir().mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path()), timeout=15, check_same_thread=check_same_thread)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def meta_get(conn: sqlite3.Connection, key: str) -> Optional[str]:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()


class ChatApp:
    def __init__(self, root, cfg: Optional[Config]) -> None:
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.db = open_db()
        self.cfg = cfg
        self.client: Optional[GigaChatClient] = None
        self.chat_id: Optional[int] = None
        self.chat_ids: List[int] = []
        self.busy = False
        self.events: queue.Queue = queue.Queue()
        self.draft_id: Optional[int] = None
        self.current_text = ""
        self.last_partial = 0.0

        root.title("GIGACHAT-AGENT // терминал")
        root.geometry("1040x660")
        root.minsize(760, 460)
        root.configure(bg="#050805")
        try:
            root.tk.call("tk", "scaling", 1.15)
        except tk.TclError:
            pass

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background="#050805")
        style.configure("TLabel", background="#050805", foreground="#8ef0a8")
        style.configure("TButton", background="#38f07a", foreground="#04120a", borderwidth=0, padding=6)
        style.map("TButton", background=[("active", "#ff8ec4")])
        style.configure("TCombobox", fieldbackground="#0a120c", background="#0a120c", foreground="#8ef0a8")

        self._build_ui()

        if self.cfg is None:
            self.cfg = self._load_saved_config()
        if self.cfg is None:
            self._show_key_dialog()
        else:
            self._start()

    def _build_ui(self) -> None:
        tk = self.tk

        top = self.tk.Frame(self.root, bg="#050805", padx=10, pady=8)
        top.pack(fill="x")

        tk.Label(top, text="GIGACHAT-AGENT", bg="#050805", fg="#38f07a", font=("Consolas", 11, "bold")).pack(side="left", padx=(0, 18))
        tk.Label(top, text="модель:", bg="#050805", fg="#8ef0a8").pack(side="left")
        self.model_var = tk.StringVar(value=(self.cfg.model if self.cfg else DEFAULT_MODEL))
        self.model_box = self.ttk.Combobox(top, textvariable=self.model_var, values=MODELS, width=14, state="readonly")
        self.model_box.pack(side="left", padx=(6, 16))
        self.model_box.bind("<<ComboboxSelected>>", self._on_model)

        tk.Label(top, text="Температура:", bg="#050805", fg="#8ef0a8").pack(side="left")
        self.temp_var = tk.DoubleVar(value=(self.cfg.temperature if self.cfg else 0.7))
        tk.Scale(
            top, from_=0.0, to=1.5, resolution=0.1, orient="horizontal",
            variable=self.temp_var, length=130, bg="#050805", fg="#8ef0a8",
            highlightthickness=0, troughcolor="#40234a", command=self._on_temp,
        ).pack(side="left", padx=(6, 16))

        for label, handler in (
            ("[ таблица ]", lambda: self.run_tool("table")),
            ("[ презентация ]", lambda: self.run_tool("slides")),
            ("[ картинка ]", lambda: self.run_tool("image")),
            ("[ код ]", lambda: self.run_tool("code")),
            ("[ настройки ]", self.open_settings),
        ):
            tk.Button(
                top, text=label, command=handler,
                bg="#0d1a10", fg="#38f07a", activebackground="#173a20", activeforeground="#38f07a",
                relief="flat", bd=0, padx=8, pady=4, font=("Consolas", 9),
            ).pack(side="left", padx=(0, 6))

        self.status = tk.Label(top, text="", bg="#050805", fg="#4e7a58")
        self.status.pack(side="right")

        body = tk.Frame(self.root, bg="#050805")
        body.pack(fill="both", expand=True)

        left = tk.Frame(body, bg="#050805", padx=10)
        left.pack(side="left", fill="both", expand=True)

        self.chat = tk.Text(
            left, wrap="word", bg="#000000", fg="#c8facc", insertbackground="#ff8ec4",
            relief="flat", padx=14, pady=12, font=("Consolas", 11), spacing1=2, spacing3=6,
        )
        self.chat.pack(fill="both", expand=True)
        self.chat.tag_configure("user", foreground="#7ef29d", font=("Consolas", 11, "bold"))
        self.chat.tag_configure("bot", foreground="#c8facc")
        self.chat.tag_configure("meta", foreground="#4e7a58", font=("Consolas", 9, "italic"))
        self.chat.tag_configure("error", foreground="#ff5f7a", font=("Consolas", 10))
        self.chat.configure(state="disabled")

        bottom = tk.Frame(left, bg="#050805", pady=8)
        bottom.pack(fill="x")

        self.input = tk.Text(
            bottom, height=3, wrap="word", bg="#0a120c", fg="#c8facc", insertbackground="#ff8ec4",
            relief="flat", padx=10, pady=8, font=("Consolas", 11),
        )
        self.input.pack(side="left", fill="both", expand=True)
        self.input.bind("<Return>", self._on_enter)
        self.input.bind("<Shift-Return>", lambda e: None)

        self.send_btn = self.ttk.Button(bottom, text="[ отправить ]", command=self.send)
        self.send_btn.pack(side="left", padx=(8, 0), ipadx=6, ipady=8)

        side = tk.Frame(body, bg="#071008", width=250, padx=10, pady=10)
        side.pack(side="right", fill="y")
        side.pack_propagate(False)

        tk.Label(side, text="ЧАТЫ", bg="#071008", fg="#8ef0a8", font=("Consolas", 10, "bold")).pack(anchor="w", pady=(0, 8))

        self.listbox = tk.Listbox(
            side, bg="#000000", fg="#a8f0bc", selectbackground="#38f07a", selectforeground="#04120a",
            relief="flat", highlightthickness=0, font=("Consolas", 10), activestyle="none",
        )
        self.listbox.pack(fill="both", expand=True)
        self.listbox.bind("<<ListboxSelect>>", self._on_select)

        side_btns = tk.Frame(side, bg="#071008", pady=8)
        side_btns.pack(fill="x")
        self.tk.Button(side_btns, text="[ новый ]", command=self.new_chat, bg="#38f07a", fg="#04120a", relief="flat").pack(side="left", expand=True, fill="x", padx=(0, 4))
        self.tk.Button(side_btns, text="[ удалить ]", command=self.delete_chat, bg="#12331d", fg="#38f07a", relief="flat").pack(side="left", expand=True, fill="x")

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _load_saved_config(self) -> Optional[Config]:
        if BUILTIN_CREDENTIALS:
            cfg = Config(credentials=BUILTIN_CREDENTIALS)
            cfg.model = meta_get(self.db, "model") or cfg.model
            try:
                cfg.temperature = float(meta_get(self.db, "temperature") or cfg.temperature)
            except ValueError:
                pass
            return cfg

        cred = meta_get(self.db, "credentials")
        if not cred:
            try:
                cfg = load_config(None)
            except AgentError:
                return None
            meta_set(self.db, "credentials", cfg.credentials)
            meta_set(self.db, "model", cfg.model)
            meta_set(self.db, "temperature", str(cfg.temperature))
            return cfg

        cfg = Config(credentials=cred)
        cfg.model = meta_get(self.db, "model") or cfg.model
        try:
            cfg.temperature = float(meta_get(self.db, "temperature") or cfg.temperature)
        except ValueError:
            pass
        return cfg

    def _show_key_dialog(self) -> None:
        tk = self.tk
        win = tk.Toplevel(self.root)
        win.title("Первый запуск")
        win.geometry("520x250")
        win.configure(bg="#050805")
        win.transient(self.root)
        win.grab_set()

        tk.Label(win, text="Вставь Authorization key из GigaChat Studio", bg="#050805", fg="#8ef0a8", font=("Consolas", 11, "bold")).pack(pady=(22, 6))
        tk.Label(
            win,
            text="Ключ сохранится в базе на этом компьютере, в сам exe он не попадает.",
            bg="#050805", fg="#b796ab", font=("Consolas", 9),
        ).pack()

        entry = tk.Entry(win, width=58, bg="#0a120c", fg="#c8facc", insertbackground="#ff8ec4", relief="flat")
        entry.pack(pady=16, ipady=7)
        entry.focus_set()

        err = tk.Label(win, text="", bg="#050805", fg="#ff5f7a")
        err.pack()

        def save() -> None:
            raw = normalize_credentials(entry.get())
            if not raw:
                err.configure(text="Поле пустое")
                return
            self.cfg = Config(credentials=raw)
            meta_set(self.db, "credentials", self.cfg.credentials)
            meta_set(self.db, "model", self.cfg.model)
            meta_set(self.db, "temperature", str(self.cfg.temperature))
            win.destroy()
            self.model_var.set(self.cfg.model)
            self.temp_var.set(self.cfg.temperature)
            self._start()

        tk.Button(
            win, text="Сохранить и начать", command=save,
            bg="#38f07a", fg="#04120a", relief="flat", padx=20, pady=7,
            font=("Consolas", 10, "bold"),
        ).pack()
        win.bind("<Return>", lambda _e: save())
        win.protocol("WM_DELETE_WINDOW", self.root.destroy)

    def _start(self) -> None:
        if not self.cfg:
            return
        self.model_var.set(self.cfg.model)
        self.temp_var.set(self.cfg.temperature)
        self.client = GigaChatClient(self.cfg)
        self._load_chats()
        if not self.chat_ids:
            self.new_chat()
        else:
            self.open_chat(self.chat_ids[0])
        self._drain()

    def _on_model(self, _event=None) -> None:
        if self.cfg:
            self.cfg.model = self.model_var.get()
            meta_set(self.db, "model", self.cfg.model)

    def _on_temp(self, value) -> None:
        if self.cfg:
            try:
                self.cfg.temperature = float(value)
                meta_set(self.db, "temperature", str(self.cfg.temperature))
            except (TypeError, ValueError):
                pass

    def _load_chats(self) -> None:
        rows = self.db.execute("SELECT id, title FROM chats ORDER BY updated DESC").fetchall()
        self.chat_ids = [r[0] for r in rows]
        self.listbox.delete(0, "end")
        for idx, (_, title) in enumerate(rows, 1):
            self.listbox.insert("end", f"[{idx}] {title}")

    def _title_for(self, text: str) -> str:
        title = " ".join(text.split())
        return (title[:38] + "…") if len(title) > 38 else (title or "Новый чат")

    def new_chat(self) -> None:
        if self.busy:
            return
        now = time.time()
        cur = self.db.execute("INSERT INTO chats(title, created, updated) VALUES(?, ?, ?)", ("Новый чат", now, now))
        self.db.commit()
        self.chat_id = int(cur.lastrowid)
        self._load_chats()
        self._select_in_list(self.chat_id)
        self._render_chat([])
        self.input.focus_set()
        self.status.configure(text="Новый чат")

    def delete_chat(self) -> None:
        if self.busy or not self.chat_id:
            return
        from tkinter import messagebox

        if not messagebox.askyesno(APP_TITLE, "Удалить этот чат вместе с сообщениями?"):
            return
        self.db.execute("DELETE FROM messages WHERE chat_id = ?", (self.chat_id,))
        self.db.execute("DELETE FROM chats WHERE id = ?", (self.chat_id,))
        self.db.commit()
        self.chat_id = None
        self._load_chats()
        if self.chat_ids:
            self.open_chat(self.chat_ids[0])
        else:
            self.new_chat()

    def _select_in_list(self, chat_id: int) -> None:
        if chat_id in self.chat_ids:
            idx = self.chat_ids.index(chat_id)
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(idx)
            self.listbox.see(idx)

    def _on_select(self, _event=None) -> None:
        if self.busy:
            return
        sel = self.listbox.curselection()
        if not sel:
            return
        idx = int(sel[0])
        if idx < len(self.chat_ids):
            self.open_chat(self.chat_ids[idx])

    def open_chat(self, chat_id: int) -> None:
        if self.busy:
            return
        self.chat_id = chat_id
        rows = self.db.execute(
            "SELECT role, content FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,)
        ).fetchall()
        self._render_chat(rows)
        self._select_in_list(chat_id)

    def _render_chat(self, rows: List[Tuple[str, str]]) -> None:
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        for role, content in rows:
            self._append_message(role, content)
        self.chat.configure(state="disabled")
        self.chat.see("end")

    def _append_message(self, role: str, content: str) -> None:
        self.chat.configure(state="normal")
        if role == "user":
            self.chat.insert("end", f"\nТы: {content}\n", "user")
        elif role == "assistant":
            self.chat.insert("end", f"\nАгент: {content}\n", "bot")
        else:
            self.chat.insert("end", content, "meta")
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _on_enter(self, event):
        if event.state & 0x0001:
            return None
        self.send()
        return "break"

    def _history(self) -> List[Dict[str, str]]:
        if not self.chat_id or not self.cfg:
            return []
        rows = self.db.execute(
            "SELECT role, content FROM messages WHERE chat_id = ? AND content != '' ORDER BY id",
            (self.chat_id,),
        ).fetchall()
        history = [{"role": "system", "content": self.cfg.system_prompt}]
        for role, content in rows:
            if role in ("user", "assistant") and content:
                history.append({"role": role, "content": content})
        return history

    def send(self) -> None:
        if self.busy or not self.chat_id or not self.client:
            return
        text = self.input.get("1.0", "end").strip()
        if not text:
            return

        self.input.delete("1.0", "end")
        self._append_message("user", text)

        now = time.time()
        self.db.execute(
            "INSERT INTO messages(chat_id, role, content, ts) VALUES(?, ?, ?, ?)",
            (self.chat_id, "user", text, now),
        )
        row = self.db.execute("SELECT title FROM chats WHERE id = ?", (self.chat_id,)).fetchone()
        if row and row[0] == "Новый чат":
            self.db.execute("UPDATE chats SET title = ? WHERE id = ?", (self._title_for(text), self.chat_id))
        self.db.execute("UPDATE chats SET updated = ? WHERE id = ?", (now, self.chat_id))
        cur = self.db.execute(
            "INSERT INTO messages(chat_id, role, content, ts) VALUES(?, ?, ?, ?)",
            (self.chat_id, "assistant", "", now),
        )
        self.draft_id = int(cur.lastrowid)
        self.db.commit()

        self._load_chats()
        self._select_in_list(self.chat_id)

        self.current_text = ""
        self.last_partial = 0.0
        self.busy = True
        self.send_btn.configure(state="disabled")
        self.status.configure(text="Думаю…")

        self.chat.configure(state="normal")
        self.chat.insert("end", "\nАгент: ", "bot")
        self.chat.configure(state="disabled")

        messages = self._history()
        threading.Thread(target=self._worker, args=(messages,), daemon=True).start()

    def _worker(self, messages: List[Dict[str, str]]) -> None:
        try:
            answer = self.client.ask(messages, lambda piece: self.events.put(("delta", piece)))
            self.events.put(("done", answer))
        except AgentError as exc:
            self.events.put(("error", str(exc)))
        except Exception as exc:  # noqa: BLE001
            self.events.put(("error", f"{type(exc).__name__}: {exc}"))

    def _drain(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "delta":
                    self.current_text += payload
                    self.chat.configure(state="normal")
                    self.chat.insert("end", payload, "bot")
                    self.chat.see("end")
                    self.chat.configure(state="disabled")
                    now = time.time()
                    if now - self.last_partial > 1.0 and self.draft_id:
                        self._save_partial()
                        self.last_partial = now
                elif kind == "done":
                    self._finish_answer(payload)
                elif kind == "error":
                    self._fail_answer(payload)
                elif kind == "tool_done":
                    self._tool_finished(payload)
                elif kind == "tool_error":
                    from tkinter import messagebox

                    self.busy = False
                    self.send_btn.configure(state="normal")
                    self.status.configure(text="ошибка")
                    messagebox.showerror(APP_TITLE, payload)
        except queue.Empty:
            pass
        if self.root.winfo_exists():
            self.root.after(60, self._drain)

    def _save_partial(self) -> None:
        if not self.draft_id:
            return
        self.db.execute("UPDATE messages SET content = ? WHERE id = ?", (self.current_text, self.draft_id))
        self.db.commit()

    def _finish_answer(self, answer: str) -> None:
        if self.draft_id:
            self.db.execute("UPDATE messages SET content = ? WHERE id = ?", (answer, self.draft_id))
            self.db.execute("UPDATE chats SET updated = ? WHERE id = ?", (time.time(), self.chat_id))
            self.db.commit()
            self.draft_id = None
        self._end_busy("Готов")
        self._load_chats()
        self._select_in_list(self.chat_id)

    def _fail_answer(self, message: str) -> None:
        if self.draft_id:
            if self.current_text:
                self.db.execute("UPDATE messages SET content = ? WHERE id = ?", (self.current_text, self.draft_id))
            else:
                self.db.execute("DELETE FROM messages WHERE id = ?", (self.draft_id,))
            self.db.commit()
            self.draft_id = None
        self.chat.configure(state="normal")
        self.chat.insert("end", f"\n[ошибка] {message}\n", "error")
        self.chat.see("end")
        self.chat.configure(state="disabled")
        self._end_busy("Ошибка")

    def _end_busy(self, status: str) -> None:
        self.busy = False
        self.send_btn.configure(state="normal")
        self.status.configure(text=status)

    def run_tool(self, kind: str) -> None:
        if self.busy or not self.client:
            return
        from tkinter import simpledialog

        prompts = {
            "table": "Что за таблица? Опиши столбцы и строки",
            "slides": "О чём презентация?",
            "image": "Что нарисовать?",
            "code": "Что должен делать код?",
        }
        desc = simpledialog.askstring(APP_TITLE, prompts.get(kind, "Описание"), parent=self.root)
        if not desc:
            return
        from gigachat_tools import folder
        target_dir = folder(self.db, kind)
        self.busy = True
        self.send_btn.configure(state="disabled")
        self.status.configure(text="работаю…")
        threading.Thread(target=self._tool_worker, args=(kind, desc, target_dir), daemon=True).start()

    def _tool_worker(self, kind: str, desc: str, target_dir) -> None:
        try:
            from gigachat_tools import ask_code, ask_slides, ask_table, generate_image

            if kind == "table":
                path = ask_table(self.client, desc, target_dir)
            elif kind == "slides":
                path = ask_slides(self.client, desc, target_dir)
            elif kind == "code":
                target = target_dir / (time.strftime("%Y%m%d-%H%M%S") + ".py")
                path = ask_code(self.client, desc, target)
            else:
                path = generate_image(self.client, desc, target_dir)
            self.events.put(("tool_done", str(path)))
        except Exception as exc:  # noqa: BLE001
            self.events.put(("tool_error", f"{type(exc).__name__}: {exc}"))

    def _tool_finished(self, path: str) -> None:
        from tkinter import messagebox

        self.busy = False
        self.send_btn.configure(state="normal")
        self.status.configure(text="готово")
        if messagebox.askyesno(APP_TITLE, f"Файл создан:\n{path}\n\nОткрыть?"):
            try:
                os.startfile(path)
            except OSError:
                pass

    def open_settings(self) -> None:
        from tkinter import filedialog

        win = self.tk.Toplevel(self.root)
        win.title("Настройки папок")
        win.geometry("660x340")
        win.configure(bg="#050805")
        win.transient(self.root)
        win.grab_set()

        rows = [
            ("dir_work", "рабочая папка"),
            ("dir_tables", "таблицы"),
            ("dir_slides", "презентации"),
            ("dir_images", "картинки"),
            ("dir_code", "код"),
        ]
        entries = {}
        for i, (key, label) in enumerate(rows):
            self.tk.Label(
                win, text=label, bg="#050805", fg="#8ef0a8", font=("Consolas", 10), anchor="w",
            ).grid(row=i, column=0, sticky="w", padx=10, pady=6)
            var = self.tk.StringVar(value=meta_get(self.db, key) or "")
            self.tk.Entry(
                win, textvariable=var, width=48, bg="#0a120c", fg="#c8facc",
                insertbackground="#38f07a", relief="flat",
            ).grid(row=i, column=1, padx=6, pady=6, ipady=4)
            entries[key] = var

            def browse(_e=None, v=var):
                chosen = filedialog.askdirectory(parent=win)
                if chosen:
                    v.set(chosen)

            self.tk.Button(
                win, text="…", command=browse, bg="#0d1a10", fg="#38f07a",
                activebackground="#173a20", relief="flat", width=3,
            ).grid(row=i, column=2, padx=(0, 10))

        def save() -> None:
            for key, var in entries.items():
                value = var.get().strip()
                if value:
                    meta_set(self.db, key, value)
                else:
                    self.db.execute("DELETE FROM meta WHERE key = ?", (key,))
            self.db.commit()
            win.destroy()
            self.status.configure(text="настройки сохранены")

        self.tk.Button(
            win, text="сохранить", command=save,
            bg="#38f07a", fg="#04120a", activebackground="#7dffae", relief="flat", padx=16, pady=6,
        ).grid(row=len(rows), column=0, columnspan=3, pady=12)

    def _on_close(self) -> None:
        try:
            if self.draft_id and self.current_text:
                self._save_partial()
            self.db.commit()
            self.db.close()
        except Exception:
            pass
        self.root.destroy()


def main() -> int:
    parser = argparse.ArgumentParser(description="GigaChat desktop agent")
    parser.add_argument("--config", help="путь к config.json")
    args = parser.parse_args()

    cfg: Optional[Config] = None
    try:
        cfg = load_config(args.config)
    except AgentError:
        cfg = None

    import tkinter as tk

    root = tk.Tk()
    ChatApp(root, cfg)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
