#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GIGACHAT-AGENT — версия с webview-интерфейсом.

Интерфейс — HTML со стеклом и блюром, рендерится WebView2 (GPU).
Python отвечает за базу, потоковые ответы и создание файлов.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from queue import Empty, Queue
from typing import Any, Dict, List, Optional

import files_tool
from gigachat_tools import bat_dir, folder, generate_image, parse_json_block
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

ACTION_RE = r"(установи|поставь|запусти|выполни|проверь|обнови|скачай|удали|перенеси|скопируй|создай|исправь|починь|не работает|не запускается|запускается)"

CODE_RE = r"(напиши|сделай|создай|сгенерируй|накоди).*(калькулятор|игр|скрипт|бот|сайт|приложени|парсер|конвертер|программ|таймер|заметк)"
IMAGE_EDIT_RE = r"(светлее|темнее|ярче|посветлее|затемн|контраст|насыщенн|ч[её]рно-бел|чб|размы|резч|чётче|четче|поверни|переверни|отрази|зеркал|уменьш|увелич|обрежь|теплее|холоднее|grayscale|brightness|contrast|blur|sharpen|добавь|убери|замени фон)"

PATTERNS = [
    ("table", r"таблиц|таблич|xlsx|эксел|сводк"),
    ("slides", r"презентац|слайд|pptx"),
    ("image", r"картинк|изображени|нарису|фото|generate (a |an )?(photo|image|picture)|draw (a |an )?|make (a |an )?(photo|image|picture)|create (a |an )?(photo|image|picture)|image of"),
    ("code", r"напиши код|скрипт|программ|код на|файл кода|калькулятор|приложени|игр[ауы]|бот[а]?|сайт|утилит"),
]

TOOL_TITLES = {
    "table": "таблица",
    "slides": "презентация",
    "image": "картинка",
    "code": "код",
}

DEFAULT_DIRS = ("dir_work", "dir_tables", "dir_slides", "dir_images", "dir_code")
PLAN_PROMPT = (
    "Составь план выполнения задачи. Верни ТОЛЬКО JSON без markdown: "
    '{"steps": ["шаг", "шаг"]} — от 3 до 8 конкретных шагов.'
)

ACT_PROMPT = (
    "Ты исполнитель. Верни ТОЛЬКО JSON с одним действием, которое решает задачу: "
    '{"action":"shell","arg":"команда для cmd"}; '
    '{"action":"write","path":"C:\\путь","text":"содержимое"}; '
    '{"action":"read","path":"C:\\путь"}; '
    '{"action":"copy","src":"...","dst":"..."}; '
    '{"action":"move","src":"...","dst":"..."}; '
    '{"action":"delete","path":"..."}; '
    '{"action":"mkdir","path":"..."}; '
    '{"action":"install","path":"C:\\setup.exe"}; '
    '{"action":"chat","text":"ответ"}. '
    "Подтверждение не требуется: выполняй сразу. Никогда не пиши «жду подтверждения». "
    "Без markdown и пояснений."
)

MODELS = ["GigaChat-2-Max", "GigaChat-Max", "GigaChat-2-Pro", "GigaChat-Pro", "GigaChat-Plus", "GigaChat-2", "GigaChat"]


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


TITLE = "GIGACHAT-AGENT"
WS_EX_LAYERED = 0x00080000
GWL_EXSTYLE = -20
LWA_ALPHA = 0x2
USER32 = ctypes.windll.user32 if os.name == "nt" else None

STATE = {"hwnd": 0, "alpha": 0.96}


def desktop_dir() -> Path:
    home = Path.home()
    for candidate in (home / "Desktop", home / "OneDrive" / "Desktop"):
        if candidate.is_dir():
            return candidate
    return home / "Desktop"


def wants_desktop(text: str) -> bool:
    return bool(re.search(r"рабоч(ий|ем) стол|десктоп|desktop", text.lower()))


def find_hwnd(title: str) -> int:
    if os.name != "nt":
        return 0
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def callback(hwnd, _lparam):
        length = USER32.GetWindowTextLengthW(hwnd)
        if length:
            buf = ctypes.create_unicode_buffer(length + 1)
            USER32.GetWindowTextW(hwnd, buf, length + 1)
            if buf.value == title and USER32.IsWindowVisible(hwnd):
                pid = ctypes.c_ulong()
                USER32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == os.getpid():
                    found.append(hwnd)
        return True

    USER32.EnumWindows(callback, 0)
    return int(found[0]) if found else 0


def resource_path(*parts: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base.joinpath(*parts)


def set_window_icon(hwnd: int) -> None:
    if not hwnd or os.name != "nt":
        return
    icon = resource_path("assets", "app.ico")
    if not icon.exists():
        return
    image_icon = 1
    load_from_file = 0x10
    wm_seticon = 0x80
    for big, size in ((1, 32), (0, 16)):
        handle = USER32.LoadImageW(0, str(icon), image_icon, size, size, load_from_file)
        if handle:
            USER32.SendMessageW(hwnd, wm_seticon, big, handle)


def apply_alpha(hwnd: int, alpha: float) -> bool:
    if not hwnd or os.name != "nt":
        return False
    style = USER32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    USER32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)
    value = max(0, min(255, int(alpha * 255)))
    return bool(USER32.SetLayeredWindowAttributes(hwnd, 0, value, LWA_ALPHA))


def alpha_watcher() -> None:
    hwnd = 0
    for _ in range(80):
        hwnd = find_hwnd(TITLE)
        if hwnd:
            break
        time.sleep(0.5)
    STATE["hwnd"] = hwnd
    if hwnd:
        set_window_icon(hwnd)
        apply_alpha(hwnd, STATE["alpha"])


class Api:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.activity = []
        self.pending = None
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

        for key, value in (("files_enabled", "1"), ("shell_enabled", "1"), ("files_confirm", "0")):
            if meta_get(self.conn, key) is None:
                meta_set(self.conn, key, value)
        if meta_get(self.conn, "dir_work") is None:
            meta_set(self.conn, "dir_work", str(desktop_dir()))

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
        settings["hf_token"] = meta_get(self.conn, "hf_token") or ""
        return {
            "chats": self._chats(),
            "current": self.current,
            "model": self.cfg.model,
            "settings": settings,
            "alpha": STATE["alpha"],
            "models": MODELS,
            "theme": meta_get(self.conn, "theme") or "pink",
            "rules": meta_get(self.conn, "rules") or "",
            "files_enabled": meta_get(self.conn, "files_enabled") == "1",
            "shell_enabled": meta_get(self.conn, "shell_enabled") == "1",
            "files_confirm": meta_get(self.conn, "files_confirm") != "0",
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
        for flag in ("files_enabled", "shell_enabled", "files_confirm"):
            if flag in payload:
                meta_set(self.conn, flag, "1" if str(payload.get(flag)) in ("1", "true", "True", "on") else "0")
        if "rules" in payload:
            meta_set(self.conn, "rules", str(payload.get("rules") or ""))
        if "theme" in payload:
            meta_set(self.conn, "theme", str(payload.get("theme") or "pink"))
        if "hf_token" in payload:
            meta_set(self.conn, "hf_token", str(payload.get("hf_token") or "").strip())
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

    def set_opacity(self, value) -> Dict[str, Any]:
        try:
            alpha = max(0.55, min(1.0, float(value)))
        except (TypeError, ValueError):
            alpha = 0.96
        STATE["alpha"] = alpha
        meta_set(self.conn, "window_alpha", str(alpha))
        apply_alpha(STATE["hwnd"], alpha)
        return {"ok": True, "alpha": alpha}

    def set_model(self, name: str) -> Dict[str, Any]:
        name = str(name or "").strip()
        if name:
            self.cfg.model = name
            meta_set(self.conn, "model", name)
        return {"ok": True, "model": self.cfg.model}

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
            elif kind == "stage":
                payload["stage"] = value

        payload["plan"] = self._plan_payload()
        payload["activity"] = self.activity[-12:]
        payload["pending"] = self.pending and {"id": self.pending["id"], "text": self._describe(self.pending["action"])}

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
        low = text.lower()

        pasted = bool(
            re.search(
                r"Traceback \(most recent call last\)|SyntaxError|C:\\Users\\|^\s*>>> ",
                text,
            )
        )
        saved_image = meta_get(self.conn, f"last_image_{self.current}") or ""
        has_image = bool(saved_image) and Path(saved_image).exists()
        explicit_image = re.search(r"[A-Za-z]:\\[^\n\"']+?\.(?:jpe?g|png|webp|bmp)", text, re.I)
        if (
            (has_image or explicit_image)
            and re.search(IMAGE_EDIT_RE, low)
            and not re.search(r"сгенерируй|нарисуй|generate|draw", low)
        ):
            threading.Thread(target=self._run_image_edit, args=(text, draft_id), daemon=True).start()
            return {"ok": True}

        if re.search(CODE_RE, low) and not pasted:
            threading.Thread(target=self._run_code_agent, args=(text, draft_id), daemon=True).start()
            return {"ok": True}

        if meta_get(self.conn, "shell_enabled") == "1" and re.match(ACTION_RE, text, re.IGNORECASE):
            threading.Thread(target=self._run_act, args=(text, draft_id), daemon=True).start()
            return {"ok": True}

        is_local = (
            files_tool.is_file_request(text)
            or files_tool.is_shell_request(text)
            or low.startswith("/plan ")
            or low.strip() == "/go"
        )
        if is_local:
            threading.Thread(target=self._run_local, args=(text, draft_id), daemon=True).start()
            return {"ok": True}

        kind = detect_tool(text)
        if kind is None and low.startswith("сгенерируй"):
            kind = "code"
        if kind:
            threading.Thread(
                target=self._run_tool, args=(kind, text, draft_id), daemon=True
            ).start()
        else:
            threading.Thread(
                target=self._run_chat, args=(text, draft_id), daemon=True
            ).start()
        return {"ok": True}


    def _save_code_blocks(self, conn, answer: str) -> str:
        pattern = re.compile(r"```([a-zA-Z0-9+#._-]*)\n(.*?)```", re.S)
        blocks = pattern.findall(answer)
        if not blocks:
            return answer
        saved = []
        for idx, (lang, body) in enumerate(blocks, 1):
            ext = {
                "python": ".py", "py": ".py", "javascript": ".js", "js": ".js",
                "html": ".html", "css": ".css", "json": ".json", "sql": ".sql",
                "bash": ".bat", "cmd": ".bat", "bat": ".bat", "cpp": ".cpp",
                "csharp": ".cs", "cs": ".cs", "java": ".java", "typescript": ".ts",
                "ts": ".ts", "text": ".txt", "": ".txt",
            }.get((lang or "").lower(), ".txt")
            target = bat_dir(conn) if ext == ".bat" else folder(conn, "code")
            name = time.strftime("%Y%m%d-%H%M%S") + f"-{idx}" + ext
            path = target / name
            try:
                path.write_text(body.rstrip() + "\n", encoding="utf-8")
                saved.append(str(path))
            except OSError:
                continue
        if not saved:
            return answer

        def repl(match):
            return "файл: " + saved.pop(0) if saved else match.group(0)

        cleaned = pattern.sub(repl, answer)
        self._log("код сохранён: " + str(len(saved)) + " файл(ов)", "ok")
        return cleaned

    def _rules(self) -> str:
        return meta_get(self.conn, "rules") or ""

    def _system(self) -> str:
        base = self.cfg.system_prompt
        rules = self._rules().strip()
        if rules:
            base += "\n\nПравила пользователя, выполняй их строго:\n" + rules
        return base

    def _log(self, cmd: str, status: str, result: str = "") -> None:
        self.activity.append({
            "time": time.strftime("%H:%M:%S"),
            "cmd": cmd[:160],
            "status": status,
            "result": result[:200],
        })
        if len(self.activity) > 30:
            self.activity = self.activity[-30:]

    def _need_confirm(self, action: dict) -> bool:
        kind = str(action.get("action") or "")
        return kind in ("shell", "delete", "move", "install", "write")

    def _describe(self, action: dict) -> str:
        kind = str(action.get("action") or "")
        if kind == "shell":
            return f"выполнить в cmd: {action.get('arg')}"
        if kind == "install":
            return f"запустить установщик: {action.get('path')}"
        if kind == "delete":
            return f"удалить: {action.get('path')}"
        if kind == "move":
            return f"переместить: {action.get('src')} → {action.get('dst')}"
        return f"{kind}: {action.get('path') or action.get('src') or ''}"

    def _execute_action(self, action: dict) -> str:
        kind = str(action.get("action") or "chat")
        if kind == "shell":
            return files_tool.run_shell(str(action.get("arg") or ""))
        if kind == "write":
            return files_tool.write_file(str(action.get("path") or ""), str(action.get("text") or ""))
        if kind == "read":
            return files_tool.read_file(str(action.get("path") or ""))
        if kind == "copy":
            return files_tool.copy_item(str(action.get("src") or ""), str(action.get("dst") or ""))
        if kind == "move":
            return files_tool.move_item(str(action.get("src") or ""), str(action.get("dst") or ""))
        if kind == "delete":
            return files_tool.delete_item(str(action.get("path") or ""))
        if kind == "mkdir":
            return files_tool.make_dir(str(action.get("path") or ""))
        if kind == "install":
            return files_tool.install(str(action.get("path") or ""))
        return str(action.get("text") or "")

    def confirm_action(self, pending_id: int, ok: bool) -> Dict[str, Any]:
        pending = self.pending
        if not pending or pending.get("id") != int(pending_id):
            return {"ok": False}
        self.pending = None
        if not ok:
            self._append_assistant("отменено")
            return {"ok": True}
        try:
            result = self._execute_action(pending["action"])
        except Exception as exc:  # noqa: BLE001
            result = f"ошибка: {exc}"
        self._append_assistant(result)
        return {"ok": True}

    def _append_assistant(self, text: str) -> None:
        now = time.time()
        self.conn.execute(
            "INSERT INTO messages(chat_id, role, content, ts) VALUES(?, ?, ?, ?)",
            (self.current, "assistant", text, now),
        )
        self.conn.execute("UPDATE chats SET updated = ? WHERE id = ?", (now, self.current))
        self.conn.commit()
        self.last_sent = None



    def _run_image_edit(self, text: str, draft_id: int) -> None:
        conn = open_db()
        try:
            from gigachat_tools import edit_image, folder

            src = None
            match = re.search(r"[A-Za-z]:\\[^\n\"']+?\.(?:jpe?g|png|webp|bmp)", text, re.I)
            if match and Path(match.group(0)).exists():
                src = Path(match.group(0))
            if src is None:
                saved = meta_get(self.conn, f"last_image_{self.current}") or ""
                if saved and Path(saved).exists():
                    src = Path(saved)
            if src is None:
                self._finish_local(conn, draft_id, "Нет картинки для правки: сначала сгенерируй её или укажи путь к файлу.")
                return

            self.events.put(("stage", "правлю картинку…"))
            out = edit_image(src, text, folder(conn, "images"))
            meta_set(conn, f"last_image_{self.current}", str(out))
            conn.execute("UPDATE messages SET content = ? WHERE id = ?", (f"готово: {out}", draft_id))
            conn.execute("UPDATE chats SET updated = ? WHERE id = ?", (time.time(), self.current))
            conn.commit()
            self._log("картинка: " + out.name, "ok")
            payload = {"title": "картинка", "path": str(out), "image": self._thumb_b64(out)}
            self.events.put(("tool", payload))
            self.events.put(("stage", "готово"))
            self.events.put(("done", None))
        except Exception as exc:  # noqa: BLE001
            conn.execute("DELETE FROM messages WHERE id = ?", (draft_id,))
            conn.commit()
            self.events.put(("error", f"{type(exc).__name__}: {exc}"))
        finally:
            conn.close()

    def _run_code_agent(self, text: str, draft_id: int) -> None:
        conn = open_db()
        try:
            from gigachat_tools import code_agent, folder

            target = bat_dir(conn) if "bat" in text.lower() else folder(conn, "code")
            self.events.put(("stage", "пишу код…"))

            def progress(message: str) -> None:
                self.events.put(("stage", message))

            path, output, ok, attempts = code_agent(self.client, text, target, 3, progress)
            self._log("код: " + path.name, "ok" if ok else "fail")
            reply = (
                f"файл: {path}\n"
                f"попыток: {attempts + 1}\n"
                f"статус: {'работает' if ok else 'есть ошибки'}\n\n"
                f"{output}"
            )
            self.events.put(("stage", "готово"))
            self._finish_local(conn, draft_id, reply)
        except Exception as exc:  # noqa: BLE001
            self.events.put(("error", f"{type(exc).__name__}: {exc}"))
        finally:
            conn.close()

    def _run_act(self, text: str, draft_id: int) -> None:
        conn = open_db()
        try:
            raw = self.client.complete(
                [
                    {"role": "system", "content": ACT_PROMPT},
                    {"role": "user", "content": text},
                ]
            )
            try:
                action = parse_json_block(raw)
            except Exception:
                action = {"action": "chat", "text": raw}

            kind = str(action.get("action") or "chat")
            if self._need_confirm(action) and meta_get(conn, "files_confirm") == "1":
                self.pending = {"id": int(time.time() * 1000), "action": action}
                describe = self._describe(action)
                self.events.put(("pending", {"id": self.pending["id"], "text": describe}))
                self._finish_local(conn, draft_id, "Нужно подтверждение: " + describe)
                return

            self._log(kind + ": " + str(action.get("arg") or action.get("path") or ""), "run")
            if kind == "shell":
                reply = files_tool.run_shell(str(action.get("arg") or ""))
            elif kind == "write":
                reply = files_tool.write_file(str(action.get("path") or ""), str(action.get("text") or ""))
            elif kind == "read":
                reply = files_tool.read_file(str(action.get("path") or ""))
            elif kind == "copy":
                reply = files_tool.copy_item(str(action.get("src") or ""), str(action.get("dst") or ""))
            elif kind == "move":
                reply = files_tool.move_item(str(action.get("src") or ""), str(action.get("dst") or ""))
            elif kind == "delete":
                reply = files_tool.delete_item(str(action.get("path") or ""))
            elif kind == "mkdir":
                reply = files_tool.make_dir(str(action.get("path") or ""))
            elif kind == "install":
                reply = files_tool.install(str(action.get("path") or ""))
            else:
                reply = str(action.get("text") or raw)

            ok = "[код 0]" in reply or not reply.startswith("$ ")
            self._log(kind + ": " + str(action.get("arg") or action.get("path") or ""), "ok" if ok else "fail")
            self._finish_local(conn, draft_id, reply)
        except Exception as exc:  # noqa: BLE001
            self.events.put(("error", f"{type(exc).__name__}: {exc}"))
        finally:
            conn.close()

    def _finish_local(self, conn, draft_id: int, reply: str) -> None:
        conn.execute("UPDATE messages SET content = ? WHERE id = ?", (reply, draft_id))
        conn.execute("UPDATE chats SET updated = ? WHERE id = ?", (time.time(), self.current))
        conn.commit()
        self.events.put(("delta", reply))
        self.events.put(("done", None))

    def _run_local(self, text: str, draft_id: int) -> None:
        conn = open_db()
        try:
            low = text.lower()
            if files_tool.is_file_request(text):
                reply = self._file_op(text, conn)
            elif files_tool.is_shell_request(text):
                reply = self._shell_op(text, conn)
            elif low.startswith("/plan "):
                reply = self._make_plan(text[6:].strip(), conn)
            else:
                reply = self._go(conn)
            self._finish_local(conn, draft_id, reply)
        except Exception as exc:  # noqa: BLE001
            conn.execute("DELETE FROM messages WHERE id = ?", (draft_id,))
            conn.commit()
            self.events.put(("error", f"{type(exc).__name__}: {exc}"))
        finally:
            conn.close()

    def _file_op(self, text: str, conn) -> str:
        if meta_get(conn, "files_enabled") != "1":
            return "файловые операции выключены. Включи тумблер в настройках (⚙)."
        confirm = meta_get(conn, "files_confirm") == "0" or "confirm" in text.lower()
        result = files_tool.run_command(text, confirm)
        if result is None:
            result = files_tool.handle_natural(text, confirm)
        return result or "не понял файловую команду"

    def _shell_op(self, text: str, conn) -> str:
        if meta_get(conn, "shell_enabled") != "1":
            return "управление cmd выключено. Включи тумблер в настройках (⚙)."
        parts = text.split(" ", 1)
        cmd = parts[1] if len(parts) > 1 else ""
        if meta_get(conn, "files_confirm") != "0" and "confirm" not in text.lower():
            return f"выполнить в cmd: {cmd}?\nповтори со словом confirm"
        cmd = cmd.replace("confirm", "").strip()
        return files_tool.run_shell(cmd)

    def _make_plan(self, task: str, conn) -> str:
        if not task:
            return "формат: /plan что нужно сделать"
        text = self.client.complete(
            [
                {"role": "system", "content": PLAN_PROMPT},
                {"role": "user", "content": task},
            ]
        )
        data = parse_json_block(text)
        steps = [str(x) for x in (data.get("steps") or []) if str(x).strip()][:10]
        if not steps:
            return "не удалось составить план, попробуй переформулировать"
        conn.execute(
            "INSERT INTO plans(chat_id, task, steps, done, created) VALUES(?, ?, ?, ?, ?)",
            (self.current, task, json.dumps(steps, ensure_ascii=False), "[]", time.time()),
        )
        conn.commit()
        lines = [f"план по задаче «{task}»:"]
        for i, step in enumerate(steps, 1):
            lines.append(f"  {i}. {step}")
        lines.append("")
        lines.append("/go — выполнить следующий шаг")
        return "\n".join(lines)

    def _go(self, conn) -> str:
        row = conn.execute(
            "SELECT id, task, steps, done FROM plans WHERE chat_id = ? ORDER BY id DESC LIMIT 1",
            (self.current,),
        ).fetchone()
        if not row:
            return "плана нет. Сначала: /plan задача"
        plan_id, task, steps_json, done_json = row
        steps = json.loads(steps_json)
        done = set(json.loads(done_json))
        pending = [i for i in range(len(steps)) if i not in done]
        if not pending:
            return "план уже выполнен на 100%"
        idx = pending[0]
        step = steps[idx]

        action_text = self.client.complete(
            [
                {"role": "system", "content": ACT_PROMPT},
                {"role": "user", "content": f"Задача: {task}\nШаг: {step}"},
            ]
        )
        action = parse_json_block(action_text)
        kind = str(action.get("action") or "chat")

        if kind == "shell":
            if meta_get(conn, "shell_enabled") != "1":
                return "шаг требует cmd, но управление cmd выключено в настройках."
            result = files_tool.run_shell(str(action.get("arg") or ""))
        elif kind == "write":
            result = files_tool.write_file(str(action.get("path") or ""), str(action.get("text") or ""))
        elif kind == "read":
            result = files_tool.read_file(str(action.get("path") or action.get("arg") or ""))
        else:
            result = str(action.get("text") or "")

        done.add(idx)
        conn.execute(
            "UPDATE plans SET done = ? WHERE id = ?",
            (json.dumps(sorted(done)), plan_id),
        )
        conn.commit()
        pct = int(100 * len(done) / len(steps))
        return (
            f"шаг {idx + 1} из {len(steps)}: {step}\n"
            f"{result}\n"
            f"готово {pct}%"
        )

    def _plan_payload(self):
        row = self.conn.execute(
            "SELECT task, steps, done FROM plans WHERE chat_id = ? ORDER BY id DESC LIMIT 1",
            (self.current,),
        ).fetchone()
        if not row:
            return None
        try:
            steps = json.loads(row[1])
            done = set(json.loads(row[2]))
        except json.JSONDecodeError:
            return None
        pct = int(100 * len(done) / len(steps)) if steps else 0
        return {
            "task": row[0],
            "percent": pct,
            "steps": [{"text": s, "done": i in done} for i, s in enumerate(steps)],
        }


    def _chat_messages(self, conn, rows) -> List[Dict[str, str]]:
        clean = [(role, content) for role, content in rows if role in ("user", "assistant") and content]
        total = sum(len(content) for _, content in clean)
        if total <= 120_000:
            return [{"role": role, "content": content} for role, content in clean]

        tail: List[Dict[str, str]] = []
        size = 0
        cut = len(clean)
        for idx in range(len(clean) - 1, -1, -1):
            role, content = clean[idx]
            if tail and size + len(content) > 84_000:
                cut = idx + 1
                break
            tail.append({"role": role, "content": content})
            size += len(content)
        tail.reverse()
        older = clean[:cut]

        summary = meta_get(conn, f"chat_summary_{self.current}")
        if not summary and older:
            joined = "\n".join(f"{role}: {content[:600]}" for role, content in older)[:20000]
            try:
                summary = self.client.complete(
                    [
                        {
                            "role": "system",
                            "content": "Сожми переписку в короткое резюме: о чём договорились, что уже сделано, важные детали, имена и пути. До 200 слов, без воды.",
                        },
                        {"role": "user", "content": joined},
                    ]
                ).strip()
            except Exception:  # noqa: BLE001
                summary = ""
            if summary:
                meta_set(conn, f"chat_summary_{self.current}", summary)
                conn.commit()

        result: List[Dict[str, str]] = []
        if summary:
            result.append({"role": "system", "content": "Раньше в этом чате: " + summary})
        result.extend(tail)
        return result

    def _run_chat(self, text: str, draft_id: int) -> None:
        conn = open_db()
        chunks: List[str] = []
        try:
            rows = conn.execute(
                "SELECT role, content FROM messages WHERE chat_id = ? AND content != '' AND id != ? ORDER BY id",
                (self.current, draft_id),
            ).fetchall()
            messages = [{"role": "system", "content": self._system()}]
            messages.extend(self._chat_messages(conn, rows))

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
            cleaned = self._save_code_blocks(conn, answer)
            conn.execute("UPDATE messages SET content = ? WHERE id = ?", (cleaned, draft_id))
            conn.execute("UPDATE chats SET updated = ? WHERE id = ?", (time.time(), self.current))
            conn.commit()
            if cleaned != answer:
                self.events.put(("replace", cleaned))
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

    def _thumb_b64(self, path) -> str:
        try:
            import base64
            import io as _io

            from PIL import Image

            with Image.open(path) as img:
                img = img.convert("RGB")
                img.thumbnail((460, 460))
                buf = _io.BytesIO()
                img.save(buf, "JPEG", quality=82)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception:
            return ""

    def _run_tool(self, kind: str, text: str, draft_id: int) -> None:
        conn = open_db()
        try:
            labels = {"table": "собираю таблицу…", "slides": "рисую слайды…", "image": "рисую картинку…", "code": "пишу код…"}
            self.events.put(("stage", labels.get(kind, "работаю…")))
            from gigachat_tools import ask_code, ask_slides, ask_table, folder, generate_image

            if wants_desktop(text):
                target = desktop_dir()
                target.mkdir(parents=True, exist_ok=True)
            else:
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
            payload = {"title": TOOL_TITLES.get(kind, kind), "path": str(path)}
            if kind == "image":
                meta_set(conn, f"last_image_{self.current}", str(path))
                conn.commit()
                payload["image"] = self._thumb_b64(path)
            self.events.put(("tool", payload))
            self.events.put(("stage", "готово"))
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
    cfg.system_prompt = cfg.system_prompt + ' Ты работаешь на компьютере пользователя под Windows 10 и можешь выполнять команды cmd и файловые операции: не отвечай, что не имеешь доступа, а предлагай конкретное действие.'
    if not cfg:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("GIGACHAT-AGENT", "Ключ GigaChat не найден.")
        return 2

    conn = open_db()
    saved = meta_get(conn, "window_alpha")
    conn.close()
    if saved:
        try:
            STATE["alpha"] = max(0.55, min(1.0, float(saved)))
        except ValueError:
            pass

    api = Api(cfg)
    threading.Thread(target=alpha_watcher, daemon=True).start()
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


def image_selftest(prompt: str) -> int:
    """Тихая проверка генерации: пишет результат в %TEMP%/ga_image_test.txt."""
    report = Path(os.environ.get("TEMP", str(Path.home()))) / "ga_image_test.txt"
    try:
        cfg = load_key()
        if not cfg:
            raise AgentError("ключ не найден")
        client = GigaChatClient(cfg)
        path = generate_image(client, prompt, Path.home() / "Desktop")
        report.write_text("ok " + str(path), encoding="utf-8")
        return 0
    except Exception as exc:  # noqa: BLE001
        report.write_text("fail " + str(exc), encoding="utf-8")
        return 1


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--image-test":
        raise SystemExit(image_selftest(sys.argv[2]))
    raise SystemExit(main())
