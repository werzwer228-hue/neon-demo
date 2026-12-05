#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GigaChat desktop agent.

Минимальный чат-клиент для GigaChat API с потоковым ответом.
Зависимостей нет: только стандартная библиотека Python 3.9+.

Ключи не хранятся в коде: скрипт читает config.json рядом с собой
или переменные окружения GIGACHAT_CREDENTIALS / GIGACHAT_CLIENT_ID +
GIGACHAT_CLIENT_SECRET.

Запуск:
    python gigachat_agent.py
    python gigachat_agent.py --config C:\\путь\\config.json
"""

from __future__ import annotations

import argparse
import json
import os
import queue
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
from typing import Callable, Dict, List, Optional

OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
API_BASE = "https://gigachat.devices.sberbank.ru/api/v1"

DEFAULT_MODEL = "GigaChat-Max"
FALLBACK_MODEL = "GigaChat"
MODELS = ["GigaChat-Max", "GigaChat-Pro", "GigaChat-Plus", "GigaChat"]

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
    system_prompt: str = (
        "Ты полезный ассистент. Отвечай по-русски, кратко и по делу. "
        "Если не уверен в факте — скажи об этом прямо."
    )
    verify_ssl: bool = True
    ca_bundle: str = ""
    api_base: str = API_BASE
    oauth_url: str = OAUTH_URL


def _read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8-sig") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise AgentError(f"Файл {path} должен содержать JSON-объект.")
    return data


def config_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "gigachat-agent"


def config_path() -> Path:
    return config_dir() / "config.json"


def normalize_credentials(value: str) -> str:
    """Принимает либо готовый Authorization key, либо пару client_id:client_secret."""
    value = value.strip()
    if not value:
        return ""
    if ":" in value:
        return _b64(value)
    return value


def load_config(explicit_path: Optional[str]) -> Config:
    """Ищет конфиг: аргумент, папка скрипта, AppData, домашняя папка, переменные окружения."""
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
                raw = f"{data['client_id']}:{data['client_secret']}"
                cfg.credentials = _b64(raw)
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
            "Создай рядом со скриптом файл config.json:\n"
            '{\n  "credentials": "<Authorization key из личного кабинета>",\n'
            f'  "scope": "{cfg.scope}",\n  "model": "{DEFAULT_MODEL}"\n}}\n\n'
            "Либо задай переменные окружения GIGACHAT_CLIENT_ID и GIGACHAT_CLIENT_SECRET."
        )
    return cfg


def _b64(text: str) -> str:
    import base64

    return base64.b64encode(text.encode("utf-8")).decode("ascii")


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
    """Тонкая обёртка над REST API: токен, обычный и потоковый ответ."""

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
                    "\"verify_ssl\": false в config.json."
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
            "stream": stream,
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.cfg.api_base + "/chat/completions", data=data, method="POST")
        req.add_header("Authorization", f"Bearer {self.token()}")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        return urllib.request.urlopen(req, context=self.ssl_ctx, timeout=180)

    def ask(self, messages: List[Dict[str, str]], on_delta: Callable[[str], None]) -> str:
        """Стримит ответ. Возвращает полный текст. При недоступной модели падает на базовую."""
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


class ChatApp:
    def __init__(self, root, cfg: Config) -> None:
        import tkinter as tk
        from tkinter import ttk
        self.cfg = cfg
        self.client = GigaChatClient(cfg)
        self.history: List[Dict[str, str]] = [{"role": "system", "content": cfg.system_prompt}]
        self.events: "queue.Queue[tuple]" = queue.Queue()
        self.busy = False

        root.title(APP_TITLE)
        root.geometry("760x620")
        root.minsize(560, 420)
        root.configure(bg="#1b1020")

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background="#1b1020")
        style.configure("TLabel", background="#1b1020", foreground="#f3d7ea")
        style.configure("TButton", background="#e2549b", foreground="#2a0d1c", borderwidth=0, padding=6)
        style.map("TButton", background=[("active", "#ff8ec4")])
        style.configure("TCombobox", fieldbackground="#2a1730", background="#2a1730", foreground="#f3d7ea")

        top = ttk.Frame(root, padding=(10, 8))
        top.pack(fill="x")

        ttk.Label(top, text="Модель:").pack(side="left")
        self.model_var = tk.StringVar(value=cfg.model)
        self.model_box = ttk.Combobox(top, textvariable=self.model_var, values=MODELS, width=14, state="readonly")
        self.model_box.pack(side="left", padx=(6, 14))

        ttk.Label(top, text="Температура:").pack(side="left")
        self.temp_var = tk.DoubleVar(value=cfg.temperature)
        self.temp_scale = tk.Scale(
            top, from_=0.0, to=1.5, resolution=0.1, orient="horizontal",
            variable=self.temp_var, length=130, bg="#1b1020", fg="#f3d7ea",
            highlightthickness=0, troughcolor="#40234a",
        )
        self.temp_scale.pack(side="left", padx=(6, 14))

        ttk.Button(top, text="Новый чат", command=self.reset).pack(side="left")
        ttk.Button(top, text="Сохранить", command=self.save).pack(side="left", padx=6)

        self.chat = tk.Text(
            root, wrap="word", bg="#241329", fg="#f7e8f2", insertbackground="#ff8ec4",
            relief="flat", padx=14, pady=12, font=("Segoe UI", 11), spacing1=2, spacing3=6,
        )
        self.chat.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        self.chat.tag_configure("user", foreground="#ffb3d9", font=("Segoe UI", 11, "bold"))
        self.chat.tag_configure("bot", foreground="#f7e8f2")
        self.chat.tag_configure("meta", foreground="#9b7c93", font=("Segoe UI", 9, "italic"))
        self.chat.configure(state="disabled")

        bottom = ttk.Frame(root, padding=(10, 0, 10, 10))
        bottom.pack(fill="x")

        self.input = tk.Text(
            bottom, height=3, wrap="word", bg="#2a1730", fg="#f7e8f2", insertbackground="#ff8ec4",
            relief="flat", padx=10, pady=8, font=("Segoe UI", 11),
        )
        self.input.pack(side="left", fill="both", expand=True)
        self.input.bind("<Return>", self._on_enter)
        self.input.bind("<Shift-Return>", lambda e: None)

        self.send_btn = ttk.Button(bottom, text="Отправить", command=self.send)
        self.send_btn.pack(side="left", padx=(8, 0), ipadx=6, ipady=8)

        self.status = ttk.Label(root, text="Готов", padding=(12, 2, 12, 8))
        self.status.pack(fill="x")

        self.append("meta", "Ключи берутся из config.json или переменных окружения. В коде их нет.\n")
        self._drain()

    def append(self, tag: str, text: str) -> None:
        self.chat.configure(state="normal")
        self.chat.insert("end", text, tag)
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def reset(self) -> None:
        if self.busy:
            return
        self.history = [{"role": "system", "content": self.cfg.system_prompt}]
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        self.status.configure(text="Новый чат")

    def save(self) -> None:
        from tkinter import filedialog

        text = self.chat.get("1.0", "end").strip()
        if not text:
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".txt",
            filetypes=[("Текст", "*.txt"), ("Все файлы", "*.*")],
            initialfile="gigachat-chat.txt",
        )
        if path:
            Path(path).write_text(text, encoding="utf-8")
            self.status.configure(text=f"Сохранено: {path}")

    def _on_enter(self, event):
        if event.state & 0x0001:
            return None
        self.send()
        return "break"

    def send(self) -> None:
        if self.busy:
            return
        text = self.input.get("1.0", "end").strip()
        if not text:
            return
        self.input.delete("1.0", "end")
        self.append("user", f"\nТы: {text}\n")
        self.history.append({"role": "user", "content": text})
        self.busy = True
        self.send_btn.configure(state="disabled")
        self.status.configure(text="Думаю…")
        self.chat.configure(state="normal")
        self.chat.insert("end", "\nАгент: ", "bot")
        self.chat.configure(state="disabled")

        self.cfg.temperature = float(self.temp_var.get())
        self.cfg.model = self.model_var.get()

        threading.Thread(target=self._worker, args=(list(self.history),), daemon=True).start()

    def _worker(self, messages: List[Dict[str, str]]) -> None:
        try:
            answer = self.client.ask(messages, lambda piece: self.events.put(("delta", piece)))
            self.events.put(("done", answer))
        except AgentError as exc:
            self.events.put(("error", str(exc)))
        except Exception as exc:  # noqa: BLE001 — показываем текст любой ошибки
            self.events.put(("error", f"{type(exc).__name__}: {exc}"))

    def _drain(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "delta":
                    self.chat.configure(state="normal")
                    self.chat.insert("end", payload, "bot")
                    self.chat.see("end")
                    self.chat.configure(state="disabled")
                elif kind == "done":
                    self.chat.configure(state="normal")
                    self.chat.insert("end", "\n")
                    self.chat.configure(state="disabled")
                    self.history.append({"role": "assistant", "content": payload})
                    self._finish("Готов")
                elif kind == "error":
                    self.chat.configure(state="normal")
                    self.chat.insert("end", f"\n[ошибка] {payload}\n", "meta")
                    self.chat.see("end")
                    self.chat.configure(state="disabled")
                    self._finish("Ошибка")
        except queue.Empty:
            pass
        self.chat.after(60, self._drain)

    def _finish(self, status: str) -> None:
        self.busy = False
        self.send_btn.configure(state="normal")
        self.status.configure(text=status)


def prompt_for_credentials() -> Optional[Config]:
    """Окно первого запуска: вставить ключ и сохранить его локально."""
    try:
        import tkinter as tk
        from tkinter import messagebox
    except Exception:
        return None

    root = tk.Tk()
    root.title("GigaChat-агент — первый запуск")
    root.geometry("520x280")
    root.configure(bg="#1b1020")
    root.resizable(False, False)

    tk.Label(
        root, text="Вставь Authorization key из GigaChat Studio",
        bg="#1b1020", fg="#f3d7ea", font=("Segoe UI", 11, "bold"),
    ).pack(pady=(22, 6))
    tk.Label(
        root,
        text="Ключ сохранится только на этом компьютере, в папке пользователя.\n"
             "В сам exe он не вшит — файл можно передавать кому угодно.",
        bg="#1b1020", fg="#b796ab", font=("Segoe UI", 9), justify="center",
    ).pack()

    entry = tk.Entry(root, width=58, bg="#2a1730", fg="#f7e8f2", insertbackground="#ff8ec4", relief="flat")
    entry.pack(pady=16, ipady=7)
    entry.focus_set()

    result: Dict[str, Optional[Config]] = {"cfg": None}

    def save() -> None:
        raw = normalize_credentials(entry.get())
        if not raw:
            messagebox.showwarning(APP_TITLE, "Поле пустое: вставь ключ.")
            return
        cfg = Config(credentials=raw)
        try:
            config_dir().mkdir(parents=True, exist_ok=True)
            config_path().write_text(
                json.dumps(
                    {
                        "credentials": cfg.credentials,
                        "scope": cfg.scope,
                        "model": cfg.model,
                        "temperature": cfg.temperature,
                        "system_prompt": cfg.system_prompt,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except OSError as exc:
            messagebox.showerror(APP_TITLE, f"Не удалось сохранить ключ: {exc}")
            return
        result["cfg"] = cfg
        root.destroy()

    tk.Button(
        root, text="Сохранить и запустить", command=save,
        bg="#e2549b", fg="#2a0d1c", relief="flat", padx=20, pady=7,
        activebackground="#ff8ec4", font=("Segoe UI", 10, "bold"),
    ).pack()
    root.bind("<Return>", lambda _event: save())
    root.mainloop()
    return result["cfg"]


def main() -> int:
    parser = argparse.ArgumentParser(description="GigaChat desktop agent")
    parser.add_argument("--config", help="путь к config.json")
    args = parser.parse_args()

    try:
        cfg = load_config(args.config)
    except AgentError as exc:
        cfg = prompt_for_credentials()
        if not cfg:
            print(exc, file=sys.stderr)
            try:
                import tkinter as tk
                from tkinter import messagebox

                root = tk.Tk()
                root.withdraw()
                messagebox.showerror(APP_TITLE, str(exc))
                root.destroy()
            except Exception:
                pass
            return 2

    import tkinter as tk

    root = tk.Tk()
    app = ChatApp(root, cfg)
    app.append("meta", f"Модель: {cfg.model}. Scope: {cfg.scope}.\n")
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
