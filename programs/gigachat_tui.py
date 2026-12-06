#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Полноэкранный терминальный интерфейс агента: чаты слева, диалог в центре, действия справа."""

from __future__ import annotations

import ctypes
import msvcrt
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional

from gigachat_agent import (
    AgentError,
    Config,
    GigaChatClient,
    config_dir,
    load_config,
    meta_get,
    meta_set,
    open_db,
)
from gigachat_tools import (
    ask_slides,
    ask_table,
    bat_dir,
    code_agent,
    folder,
    generate_image,
)

ESC = "\x1b["
RESET = ESC + "0m"
BOLD = ESC + "1m"
DIM = ESC + "2m"
CYAN = ESC + "36m"
PINK = ESC + "95m"
GREEN = ESC + "92m"
RED = ESC + "91m"
YELLOW = ESC + "93m"


def enable_ansi() -> None:
    if os.name != "nt":
        return
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.GetStdHandle(-11)
    mode = ctypes.c_uint32()
    if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    kernel32.SetConsoleOutputCP(65001)
    kernel32.SetConsoleCP(65001)


def safe(text: str) -> str:
    """Убирает управляющие символы, из-за которых conhost может падать."""
    out = []
    for ch in text:
        code = ord(ch)
        if ch in "\n\t" or code >= 32:
            out.append(ch)
    return "".join(out).replace("\x1b", "")


def fit(text: str, width: int) -> str:
    text = safe(text)
    if width <= 0:
        return ""
    if len(text) <= width:
        return text + " " * (width - len(text))
    return text[: max(0, width - 1)] + "…"


def wrap(text: str, width: int) -> List[str]:
    if width <= 2:
        return [text]
    lines: List[str] = []
    for raw in safe(text).splitlines() or [""]:
        while len(raw) > width:
            cut = raw.rfind(" ", 0, width + 1)
            if cut <= 0:
                cut = width
            lines.append(raw[:cut])
            raw = raw[cut:].lstrip()
        lines.append(raw)
    return lines


class COORD(ctypes.Structure):
    _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]


class KEY_EVENT_RECORD(ctypes.Structure):
    _fields_ = [
        ("bKeyDown", ctypes.c_int),
        ("wRepeatCount", ctypes.c_ushort),
        ("wVirtualKeyCode", ctypes.c_ushort),
        ("wVirtualScanCode", ctypes.c_ushort),
        ("uChar", ctypes.c_wchar),
        ("dwControlKeyState", ctypes.c_uint),
    ]


class MOUSE_EVENT_RECORD(ctypes.Structure):
    _fields_ = [
        ("dwMousePosition", COORD),
        ("dwButtonState", ctypes.c_uint),
        ("dwControlKeyState", ctypes.c_uint),
        ("dwEventFlags", ctypes.c_uint),
    ]


class EVENT_UNION(ctypes.Union):
    _fields_ = [
        ("KeyEvent", KEY_EVENT_RECORD),
        ("MouseEvent", MOUSE_EVENT_RECORD),
        ("_pad", ctypes.c_byte * 32),
    ]


class INPUT_RECORD(ctypes.Structure):
    _fields_ = [("EventType", ctypes.c_ushort), ("Event", EVENT_UNION)]


STD_INPUT_HANDLE = -10
ENABLE_MOUSE_INPUT = 0x0010
ENABLE_EXTENDED_FLAGS = 0x0080
ENABLE_QUICK_EDIT_MODE = 0x0040
KEY_EVENT = 0x0001
MOUSE_EVENT = 0x0002
WINDOW_BUFFER_SIZE_EVENT = 0x0004
FROM_LEFT_1ST_BUTTON_PRESSED = 0x0001


class ConsoleInput:
    """Читает клавиши и клики мыши напрямую из консоли Windows."""

    def __init__(self) -> None:
        self.kernel32 = ctypes.windll.kernel32
        self.handle = self.kernel32.GetStdHandle(STD_INPUT_HANDLE)
        self.saved_mode = ctypes.c_uint32()
        self.mode_ok = bool(self.kernel32.GetConsoleMode(self.handle, ctypes.byref(self.saved_mode)))
        if self.mode_ok:
            mode = self.saved_mode.value
            mode |= ENABLE_MOUSE_INPUT | ENABLE_EXTENDED_FLAGS
            mode &= ~ENABLE_QUICK_EDIT_MODE
            self.kernel32.SetConsoleMode(self.handle, mode)

    def close(self) -> None:
        if self.mode_ok:
            self.kernel32.SetConsoleMode(self.handle, self.saved_mode.value)

    def poll(self):
        count = ctypes.c_uint32()
        if not self.kernel32.GetNumberOfConsoleInputEvents(self.handle, ctypes.byref(count)):
            return []
        if not count.value:
            return []
        records = (INPUT_RECORD * count.value)()
        read = ctypes.c_uint32()
        if not self.kernel32.ReadConsoleInputW(
            self.handle, records, count.value, ctypes.byref(read)
        ):
            return []

        events = []
        for idx in range(read.value):
            record = records[idx]
            if record.EventType == KEY_EVENT:
                key = record.Event.KeyEvent
                if not key.bKeyDown:
                    continue
                events.append(
                    {
                        "kind": "key",
                        "vk": key.wVirtualKeyCode,
                        "ch": key.uChar,
                        "ctrl": bool(key.dwControlKeyState & 0x0008),
                    }
                )
            elif record.EventType == MOUSE_EVENT:
                mouse = record.Event.MouseEvent
                if mouse.dwEventFlags == 0 and mouse.dwButtonState & FROM_LEFT_1ST_BUTTON_PRESSED:
                    events.append(
                        {"kind": "mouse", "x": mouse.dwMousePosition.X, "y": mouse.dwMousePosition.Y}
                    )
            elif record.EventType == WINDOW_BUFFER_SIZE_EVENT:
                events.append({"kind": "resize"})
        return events


class Tui:
    def __init__(self) -> None:
        self.conn = open_db()
        self.cfg = load_config(None)
        self.client = GigaChatClient(self.cfg)
        self.lock = threading.RLock()
        self.chats: List[Dict[str, object]] = []
        self.selected = 0
        self.chat_id: Optional[int] = None
        self.messages: List[Dict[str, str]] = []
        self.activity: List[str] = []
        self.input = ""
        self.busy = False
        self.drafts = ""
        self.dirty = True
        self.running = True
        self.spinner = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        self.spin_idx = 0
        self.scroll = 0
        self.console: Optional[ConsoleInput] = None
        self._load_chats()
        if self.chats:
            self._open(0)

    # ---------- данные

    def _load_chats(self) -> None:
        rows = self.conn.execute(
            "SELECT id, title FROM chats ORDER BY updated DESC LIMIT 40"
        ).fetchall()
        self.chats = [{"id": r[0], "title": r[1]} for r in rows]

    def _open(self, index: int) -> None:
        if not (0 <= index < len(self.chats)):
            return
        self.selected = index
        self.chat_id = int(self.chats[index]["id"])
        rows = self.conn.execute(
            "SELECT role, content FROM messages WHERE chat_id = ? AND content != '' ORDER BY id",
            (self.chat_id,),
        ).fetchall()
        self.messages = [{"role": r[0], "content": r[1]} for r in rows]
        self.scroll = 0
        self.dirty = True

    def _new_chat(self) -> None:
        now = time.time()
        cur = self.conn.execute(
            "INSERT INTO chats(title, created, updated) VALUES(?, ?, ?)",
            ("Новый чат", now, now),
        )
        self.conn.commit()
        self._load_chats()
        for idx, item in enumerate(self.chats):
            if int(item["id"]) == int(cur.lastrowid):
                self._open(idx)
                break
        self._note("создан новый чат")

    def _delete_current(self) -> None:
        if not self.chat_id:
            return
        self.conn.execute("DELETE FROM messages WHERE chat_id = ?", (self.chat_id,))
        self.conn.execute("DELETE FROM chats WHERE id = ?", (self.chat_id,))
        self.conn.commit()
        self._load_chats()
        if self.chats:
            self._open(0)
        else:
            self.chat_id = None
            self.messages = []
            self.dirty = True

    def _note(self, text: str) -> None:
        with self.lock:
            stamp = time.strftime("%H:%M:%S")
            self.activity.append(f"{stamp} {text}")
            self.activity = self.activity[-200:]
            self.dirty = True

    def _rules(self) -> str:
        return (meta_get(self.conn, "rules") or "").strip()

    def _system(self) -> str:
        base = self.cfg.system_prompt
        rules = self._rules()
        if rules:
            base += "\n\nПравила пользователя, выполняй строго:\n" + rules
        return base

    def _history(self) -> List[Dict[str, str]]:
        data = [{"role": "system", "content": self._system()}]
        total = 0
        keep: List[Dict[str, str]] = []
        for item in reversed(self.messages):
            if total + len(item["content"]) > 120_000 and keep:
                break
            keep.append(item)
            total += len(item["content"])
        keep.reverse()
        data.extend(keep)
        return data

    # ---------- отправка

    def _submit(self) -> None:
        text = self.input.strip()
        if not text or self.busy:
            return
        self.input = ""
        if text.startswith("/"):
            self._command(text)
            return
        if not self.chat_id:
            self._new_chat()
        now = time.time()
        self.conn.execute(
            "INSERT INTO messages(chat_id, role, content, ts) VALUES(?, ?, ?, ?)",
            (self.chat_id, "user", text, now),
        )
        title = self.conn.execute(
            "SELECT title FROM chats WHERE id = ?", (self.chat_id,)
        ).fetchone()[0]
        if title == "Новый чат":
            self.conn.execute(
                "UPDATE chats SET title = ? WHERE id = ?",
                (" ".join(text.split())[:38], self.chat_id),
            )
        self.conn.execute(
            "UPDATE chats SET updated = ? WHERE id = ?", (now, self.chat_id)
        )
        cur = self.conn.execute(
            "INSERT INTO messages(chat_id, role, content, ts) VALUES(?, ?, ?, ?)",
            (self.chat_id, "assistant", "", now),
        )
        draft = int(cur.lastrowid)
        self.conn.commit()

        self.messages.append({"role": "user", "content": text})
        self.messages.append({"role": "assistant", "content": ""})
        self.drafts = ""
        self.scroll = 0
        self.busy = True
        self._note("думаю…")
        self._load_chats_titles()

        thread = threading.Thread(target=self._answer, args=(draft,), daemon=True)
        thread.start()

    def _load_chats_titles(self) -> None:
        current = self.chat_id
        self._load_chats()
        for idx, item in enumerate(self.chats):
            if int(item["id"]) == current:
                self.selected = idx
                break
        self.dirty = True

    def _answer(self, draft: int) -> None:
        chunks: List[str] = []
        try:
            def on_delta(piece: str) -> None:
                chunks.append(piece)
                with self.lock:
                    self.drafts = "".join(chunks)
                    self.dirty = True

            answer = self.client.ask(self._history(), on_delta)
            cleaned = answer
            self.conn.execute(
                "UPDATE messages SET content = ? WHERE id = ?", (cleaned, draft)
            )
            self.conn.execute(
                "UPDATE chats SET updated = ? WHERE id = ?", (time.time(), self.chat_id)
            )
            self.conn.commit()
            self.messages[-1]["content"] = cleaned
            self._note("ответ готов")
        except AgentError as exc:
            self.conn.execute("DELETE FROM messages WHERE id = ?", (draft,))
            self.conn.commit()
            if self.messages and self.messages[-1]["role"] == "assistant":
                self.messages[-1]["content"] = f"[ошибка] {exc}"
            self._note(f"ошибка: {exc}")
        except Exception as exc:  # noqa: BLE001
            self._note(f"сбой: {type(exc).__name__}: {exc}")
        finally:
            self.busy = False
            self.drafts = ""
            self.dirty = True

    # ---------- команды

    def _command(self, line: str) -> None:
        cmd, _, arg = line[1:].partition(" ")
        cmd = cmd.lower()
        arg = arg.strip()

        if cmd in ("exit", "quit", "q"):
            self.running = False
        elif cmd == "help":
            self._note("/new /del /run /code /bat /plan /table /slides /image /model /rule /exit")
        elif cmd == "new":
            self._new_chat()
        elif cmd == "del":
            self._delete_current()
        elif cmd == "model":
            self.cfg.model = arg or self.cfg.model
            self._note(f"модель: {self.cfg.model}")
        elif cmd == "rule":
            rules = (self._rules() + "\n" + arg).strip() if arg else ""
            meta_set(self.conn, "rules", rules)
            self.conn.commit()
            self._note("правила обновлены" if arg else "правила очищены")
        elif cmd == "run":
            self._job("cmd: " + arg, lambda: self._run_shell(arg))
        elif cmd == "code":
            self._job("код: " + arg, lambda: self._do_code(arg, ""))
        elif cmd == "bat":
            self._job("bat: " + arg, lambda: self._do_code(arg, ".bat"))
        elif cmd == "image":
            self._job("картинка: " + arg, lambda: self._do_image(arg))
        elif cmd == "table":
            self._job("таблица: " + arg, lambda: self._do_table(arg))
        elif cmd == "slides":
            self._job("слайды: " + arg, lambda: self._do_slides(arg))
        elif cmd == "plan":
            self._job("план: " + arg, lambda: self._do_plan(arg))
        else:
            self._note(f"неизвестная команда /{cmd}")

    def _job(self, title: str, func) -> None:
        if self.busy:
            self._note("сначала дождись текущей задачи")
            return
        self.busy = True
        self._note(title)
        self.dirty = True

        def runner() -> None:
            try:
                func()
            except Exception as exc:  # noqa: BLE001
                self._note(f"ошибка: {type(exc).__name__}: {exc}")
            finally:
                self.busy = False
                self.dirty = True

        threading.Thread(target=runner, daemon=True).start()

    def _run_shell(self, arg: str) -> None:
        import files_tool

        if not arg:
            self._note("формат: /run команда")
            return
        self._note("выполняю: " + arg)
        out = files_tool.run_shell(arg)
        for line in out.splitlines()[-8:]:
            self._note(line[:120])

    def _do_code(self, arg: str, ext: str) -> None:
        if not arg:
            self._note("нужно описание")
            return
        target = bat_dir(self.conn) if ext == ".bat" else folder(self.conn, "code")
        path, out, ok, attempts = code_agent(
            self.client,
            arg,
            target,
            3,
            lambda msg: self._note(msg),
            ext=ext,
        )
        self._note(f"файл: {path}")
        self._note(f"попыток: {attempts + 1} · {'работает' if ok else 'ошибки'}")
        for line in (out or "").splitlines()[-6:]:
            self._note(line[:120])

    def _do_image(self, arg: str) -> None:
        path = generate_image(self.client, arg, folder(self.conn, "images"))
        self._note(f"готово: {path}")

    def _do_table(self, arg: str) -> None:
        path = ask_table(self.client, arg, folder(self.conn, "tables"))
        self._note(f"готово: {path}")

    def _do_slides(self, arg: str) -> None:
        path = ask_slides(self.client, arg, folder(self.conn, "slides"))
        self._note(f"готово: {path}")

    def _do_plan(self, arg: str) -> None:
        import json
        import re

        raw = self.client.complete(
            [
                {"role": "system", "content": 'Верни JSON: {"steps": ["шаг", "шаг"]} — 3-8 шагов.'},
                {"role": "user", "content": arg},
            ]
        )
        match = re.search(r"\{.*\}", raw, re.S)
        steps = []
        if match:
            try:
                steps = json.loads(match.group(0)).get("steps", [])
            except Exception:  # noqa: BLE001
                steps = []
        if not steps:
            self._note("план не получился")
            return
        total = len(steps)
        for idx, step in enumerate(steps, 1):
            self._note(f"{int((idx - 1) / total * 100)}% {step}")
            answer = self.client.ask(
                self._history() + [{"role": "user", "content": step}],
                lambda piece: None,
            )
            self._note(f"готово {int(idx / total * 100)}%: " + answer.strip()[:80])

    # ---------- ввод

    def _handle_event(self, event: dict) -> None:
        kind = event.get("kind")
        if kind == "resize":
            self.dirty = True
            return
        if kind == "mouse":
            x = int(event.get("x", 0))
            y = int(event.get("y", 0))
            if x <= 26 and y >= 1 and y - 1 < len(self.chats):
                self._open(y - 1)
            return
        if kind != "key":
            return

        vk = int(event.get("vk", 0))
        ch = str(event.get("ch") or "")
        ctrl = bool(event.get("ctrl"))

        if ctrl and (ch.lower() == "c" or vk == 0x43):
            self.running = False
            return
        if vk == 0x26:  # вверх
            if self.input == "":
                self._open(max(0, self.selected - 1))
            self.dirty = True
            return
        if vk == 0x28:  # вниз
            if self.input == "":
                self._open(min(len(self.chats) - 1, self.selected + 1))
            self.dirty = True
            return
        if vk == 0x0D:  # Enter
            self._submit()
            return
        if vk == 0x08:  # Backspace
            self.input = self.input[:-1]
            self.dirty = True
            return
        if vk == 0x1B:  # Esc
            return
        if ch and ch >= " ":
            self.input += ch
            self.dirty = True

    # ---------- отрисовка

    def _draw(self) -> None:
        size = shutil.get_terminal_size((100, 30))
        cols = min(240, max(80, size.columns))
        rows = min(60, max(20, size.lines))
        left = 26
        right = 30
        center = cols - left - right - 4
        top = rows - 4

        out = [ESC + "H" + ESC + "2J"]

        def border(char_left: str, char_mid: str, char_right: str) -> str:
            return char_left + "─" * left + char_mid + "─" * center + char_mid + "─" * right + char_right

        out.append(border("┌", "┬", "┐") + "\r\n")

        chat_lines = []
        for idx, item in enumerate(self.chats[: top - 2]):
            mark = "›" if idx == self.selected else " "
            chat_lines.append(fit(f"{mark} {item['title']}", left))
        while len(chat_lines) < top - 1:
            chat_lines.append(" " * left)

        wrapped: List[str] = []
        for item in self.messages:
            prefix = "ты> " if item["role"] == "user" else "агент> "
            color = CYAN if item["role"] == "user" else PINK
            for line in wrap(prefix + item["content"], center)[:400]:
                wrapped.append(color + fit(line, center) + RESET)
        if self.busy and self.drafts:
            for line in wrap("агент> " + self.drafts, center)[-40:]:
                wrapped.append(PINK + fit(line, center) + RESET)

        visible = wrapped[-self._center_rows(top):]

        body = top - 1
        act_lines = [fit(line, right) for line in self.activity[-body:]]
        while len(act_lines) < body:
            act_lines.insert(0, " " * right)

        for idx in range(body):
            left_text = chat_lines[idx]
            center_text = visible[idx] if idx < len(visible) else " " * center
            right_text = act_lines[idx]
            out.append("│" + left_text + "│" + center_text + "│" + right_text + "│")
            out.append("\r\n")

        out.append(border("└", "┴", "┘") + "\r\n")

        status = f" {self.cfg.model} "
        if self.busy:
            status += self.spinner[self.spin_idx % len(self.spinner)] + " работает "
        else:
            status += "· готов "
        status += f"· чатов: {len(self.chats)} "
        out.append(DIM + fit(status, cols - 1) + RESET + "\r\n")
        prompt = "ты> " + self.input
        out.append(CYAN + prompt + RESET + ESC + "K")

        try:
            sys.stdout.write("".join(out))
            sys.stdout.flush()
        except Exception:
            pass

    def _center_rows(self, top: int) -> int:
        return max(3, top - 2)

    def _right_rows(self, top: int) -> int:
        return max(3, top - 2)

    # ---------- цикл

    def run(self) -> int:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
        enable_ansi()
        try:
            sys.stdout.write(ESC + "?25h" + ESC + "2J" + ESC + "H")
            sys.stdout.flush()
        except Exception:
            pass
        try:
            self.console = ConsoleInput()
            while self.running:
                if self.dirty:
                    self._draw()
                    self.dirty = False
                self.spin_idx += 1
                if self.console:
                    for event in self.console.poll():
                        self._handle_event(event)
                time.sleep(0.03)
        finally:
            if self.console:
                self.console.close()
            try:
                sys.stdout.write(ESC + "2J" + ESC + "H")
                sys.stdout.flush()
            except Exception:
                pass
            try:
                self.conn.commit()
                self.conn.close()
            except Exception:  # noqa: BLE001
                pass
        return 0


def main() -> int:
    return Tui().run()


def check() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    app = Tui()
    app.chats = [{"id": 1, "title": "Проверка интерфейса"}, {"id": 2, "title": "Второй чат"}]
    app.selected = 0
    app.messages = [
        {"role": "user", "content": "сделай калькулятор"},
        {"role": "assistant", "content": "пишу код, запускаю и проверяю"},
    ]
    app.activity = ["12:00 пишу код…", "12:01 запускаю…", "12:02 работает"]
    app.input = "проверка"
    app._draw()
    print()
    return 0


if __name__ == "__main__":
    if "--check" in sys.argv:
        raise SystemExit(check())
    raise SystemExit(main())
