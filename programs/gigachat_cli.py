#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GigaChat-агент для cmd: чат, история и всё в одном окне консоли.

Переписка хранится в той же базе, что у оконной версии:
%APPDATA%\\gigachat-agent\\history.db
Каждое сообщение коммитится сразу, ответ дописывается по ходу генерации.

Запуск: gigachat-agent-cli.exe  (или python gigachat_cli.py)
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import re
import subprocess
import sqlite3
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    from gigachat_agent import (
        BUILTIN_CREDENTIALS,
        AgentError,
        Config,
        GigaChatClient,
        config_dir,
        config_path,
        load_config,
        meta_get,
        meta_set,
        normalize_credentials,
        open_db,
    )
    import files_tool
    from gigachat_tools import (
        ask_code,
        ask_slides,
        ask_table,
        bat_dir,
        code_agent,
        folder,
        generate_image,
        output_dir,
    )
except ImportError as exc:
    print(f"Не найден модуль агента (gigachat_agent.py): {exc}")
    raise SystemExit(2)

MODELS = ["GigaChat-Max", "GigaChat-Pro", "GigaChat-Plus", "GigaChat"]
HELP = """Команды:
  /chats           список чатов
  /open N          открыть чат по номеру
  /new             новый чат
  /del N           удалить чат по номеру
  /model ИМЯ       сменить модель
  /temp ЧИСЛО      температура 0.0–1.5
  /reset           очистить текущий чат
  /save ФАЙЛ       сохранить текущий чат в txt

Работа с компьютером:
  /run КОМАНДА     выполнить в cmd и показать вывод
  /read ПУТЬ       прочитать файл
  /write ПУТЬ ТЕКСТ  записать файл
  /copy ОТКУДА КУДА  скопировать
  /move ОТКУДА КУДА  переместить
  /rm ПУТЬ         удалить файл или папку
  /mkdir ПУТЬ      создать папку
  /start ПУТЬ      открыть файл или папку
  /install ПУТЬ    запустить установщик
  /wallpaper ФАЙЛ  поставить обои рабочего стола
  /confirm on|off  спрашивать перед удалением и запуском

Задачи:
  /plan ЗАДАЧА     составить план по шагам и выполнить с процентами
  /code ОПИСАНИЕ   написать код, запустить, исправить ошибки и запустить снова
  /bat ОПИСАНИЕ    то же, но .bat-файл (папка «залупа»)
  /table ОПИСАНИЕ  таблица xlsx
  /slides ОПИСАНИЕ презентация pptx
  /image ПРОМПТ    картинка (FLUX)

Настройки:
  /rule ТЕКСТ      добавить правило поведения; /rule — показать, /rule clear — стереть
  /files           открыть папку с файлами
  /settings        показать папки
  /setdir ВИД ПУТЬ папка: work, tables, slides, images, code
  /key             заменить ключ доступа
  /help            эта справка
  /exit            выход
Enter — отправить сообщение."""

C = {
    "reset": "\033[0m",
    "dim": "\033[90m",
    "green": "\033[92m",
    "cyan": "\033[96m",
    "pink": "\033[95m",
    "red": "\033[91m",
    "bold": "\033[1m",
}


def _fix_streams() -> None:
    try:
        if not sys.stdout.isatty():
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if not sys.stdin.isatty():
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def enable_ansi() -> bool:
    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except Exception:
        return False


def paint(text: str, color: str, ansi: bool) -> str:
    if not ansi:
        return text
    return C.get(color, "") + text + C["reset"]


def check_key(raw: str) -> Optional[str]:
    """Проверяет, что вставили именно Authorization key, а не случайный текст."""
    cred = normalize_credentials(raw)
    try:
        decoded = base64.b64decode(cred, validate=True).decode("utf-8")
    except Exception:
        return None
    if ":" not in decoded:
        return None
    return cred


def load_client_config(conn: sqlite3.Connection, ansi: bool) -> Optional[Config]:
    override = meta_get(conn, "key_override") == "1"
    db_cred = meta_get(conn, "credentials")

    if override and db_cred:
        cfg = Config(credentials=db_cred)
    elif BUILTIN_CREDENTIALS:
        cfg = Config(credentials=BUILTIN_CREDENTIALS)
    else:
        cred = db_cred
        if cred:
            cfg = Config(credentials=cred)
        else:
            try:
                cfg = load_config(None)
                meta_set(conn, "credentials", cfg.credentials)
                meta_set(conn, "model", cfg.model)
                meta_set(conn, "temperature", str(cfg.temperature))
            except AgentError:
                print(paint("Ключ GigaChat не найден.", "pink", ansi))
                print("Вставь Authorization key из GigaChat Studio (Enter — выход):")
                try:
                    raw = input("> ").strip()
                except (EOFError, KeyboardInterrupt):
                    print()
                    return None
                if not raw:
                    return None
                cfg = Config(credentials=normalize_credentials(raw))
                meta_set(conn, "credentials", cfg.credentials)

    cfg.model = meta_get(conn, "model") or cfg.model
    try:
        cfg.temperature = float(meta_get(conn, "temperature") or cfg.temperature)
    except ValueError:
        pass
    return cfg


class Cli:
    def __init__(self, cfg: Config, conn: sqlite3.Connection, ansi: bool) -> None:
        self.cfg = cfg
        self.conn = conn
        self.ansi = ansi
        self.client = GigaChatClient(cfg)
        self.chat_id: Optional[int] = None
        self.order: List[int] = []
        self.hint_shown = False

    def say(self, text: str, color: str = "reset") -> None:
        print(paint(text, color, self.ansi))

    def refresh(self) -> None:
        rows = self.conn.execute(
            "SELECT id FROM chats ORDER BY updated DESC LIMIT 20"
        ).fetchall()
        self.order = [r[0] for r in rows]

    def chat_title(self, chat_id: int) -> str:
        row = self.conn.execute("SELECT title FROM chats WHERE id = ?", (chat_id,)).fetchone()
        return row[0] if row else "?"

    def create_chat(self) -> int:
        now = time.time()
        cur = self.conn.execute(
            "INSERT INTO chats(title, created, updated) VALUES(?, ?, ?)",
            ("Новый чат", now, now),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def ensure_chat(self) -> None:
        self.refresh()
        self.chat_id = self.order[0] if self.order else self.create_chat()

    def list_chats(self) -> None:
        self.refresh()
        if not self.order:
            self.say("чатов нет", "dim")
            return
        for idx, cid in enumerate(self.order, 1):
            row = self.conn.execute(
                "SELECT title, updated, (SELECT COUNT(*) FROM messages m WHERE m.chat_id = chats.id) "
                "FROM chats WHERE id = ?",
                (cid,),
            ).fetchone()
            title, updated, count = row
            stamp = time.strftime("%d.%m %H:%M", time.localtime(updated))
            mark = "*" if cid == self.chat_id else " "
            print(f"{mark} [{idx}] {title:<40} {stamp}  сообщений: {count}")

    def show_chat(self, limit: int = 8) -> None:
        if not self.chat_id:
            return
        rows = self.conn.execute(
            "SELECT role, content FROM messages WHERE chat_id = ? AND content != '' "
            "ORDER BY id DESC LIMIT ?",
            (self.chat_id, limit),
        ).fetchall()
        rows.reverse()
        self.say(f"чат: {self.chat_title(self.chat_id)}", "dim")
        if not rows:
            self.say("пусто — напиши первое сообщение", "dim")
        for role, content in rows:
            if role == "user":
                print(paint("ты> ", "cyan", self.ansi) + content)
            else:
                print(paint("агент> ", "pink", self.ansi) + content)
        print()

    def open_chat(self, index: int) -> None:
        self.refresh()
        if not (1 <= index <= len(self.order)):
            self.say("нет такого номера, /chats", "red")
            return
        self.chat_id = self.order[index - 1]
        self.show_chat()

    def delete_chat(self, index: int) -> None:
        self.refresh()
        if not (1 <= index <= len(self.order)):
            self.say("нет такого номера, /chats", "red")
            return
        cid = self.order[index - 1]
        self.conn.execute("DELETE FROM messages WHERE chat_id = ?", (cid,))
        self.conn.execute("DELETE FROM chats WHERE id = ?", (cid,))
        self.conn.commit()
        if cid == self.chat_id:
            self.chat_id = None
        self.ensure_chat()
        self.say("удалено", "dim")

    def history(self) -> List[Dict[str, str]]:
        rows = self.conn.execute(
            "SELECT role, content FROM messages WHERE chat_id = ? AND content != '' ORDER BY id",
            (self.chat_id,),
        ).fetchall()
        clean = [(role, content) for role, content in rows if role in ("user", "assistant") and content]

        base = self.cfg.system_prompt
        rules = self._rules_text()
        if rules:
            base += "\n\nПравила пользователя, выполняй строго:\n" + rules

        messages = [{"role": "system", "content": base}]
        total = sum(len(content) for _, content in clean)
        if total <= 120_000:
            messages.extend({"role": role, "content": content} for role, content in clean)
            return messages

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

        summary = meta_get(self.conn, f"cli_summary_{self.chat_id}")
        if not summary and older:
            joined = "\n".join(f"{role}: {content[:600]}" for role, content in older)[:20000]
            try:
                summary = self.client.complete(
                    [
                        {
                            "role": "system",
                            "content": "Сожми переписку в короткое резюме: о чём договорились, что сделано, важные детали и пути. До 200 слов.",
                        },
                        {"role": "user", "content": joined},
                    ]
                ).strip()
            except Exception:  # noqa: BLE001
                summary = ""
            if summary:
                meta_set(self.conn, f"cli_summary_{self.chat_id}", summary)
                self.conn.commit()

        if summary:
            messages.append({"role": "system", "content": "Раньше в этом чате: " + summary})
        messages.extend(tail)
        return messages

    def send(self, text: str) -> None:
        if not self.chat_id:
            self.ensure_chat()

        now = time.time()
        self.conn.execute(
            "INSERT INTO messages(chat_id, role, content, ts) VALUES(?, ?, ?, ?)",
            (self.chat_id, "user", text, now),
        )
        title = self.chat_title(self.chat_id)
        if title == "Новый чат":
            short = " ".join(text.split())[:38]
            self.conn.execute(
                "UPDATE chats SET title = ? WHERE id = ?",
                (short or "Новый чат", self.chat_id),
            )
        self.conn.execute("UPDATE chats SET updated = ? WHERE id = ?", (now, self.chat_id))
        cur = self.conn.execute(
            "INSERT INTO messages(chat_id, role, content, ts) VALUES(?, ?, ?, ?)",
            (self.chat_id, "assistant", "", now),
        )
        draft_id = int(cur.lastrowid)
        self.conn.commit()

        messages = self.history()
        print(paint("агент> ", "pink", self.ansi), end="", flush=True)

        chunks: List[str] = []
        last_save = 0.0

        def on_delta(piece: str) -> None:
            nonlocal last_save
            chunks.append(piece)
            print(piece, end="", flush=True)
            now_ts = time.time()
            if now_ts - last_save > 1.0:
                self.conn.execute(
                    "UPDATE messages SET content = ? WHERE id = ?",
                    ("".join(chunks), draft_id),
                )
                self.conn.commit()
                last_save = now_ts

        try:
            answer = self.client.ask(messages, on_delta)
            self.conn.execute(
                "UPDATE messages SET content = ? WHERE id = ?", (answer, draft_id)
            )
            self.conn.execute(
                "UPDATE chats SET updated = ? WHERE id = ?", (time.time(), self.chat_id)
            )
            self.conn.commit()
            print()
        except AgentError as exc:
            partial = "".join(chunks)
            if partial:
                self.conn.execute(
                    "UPDATE messages SET content = ? WHERE id = ?", (partial, draft_id)
                )
            else:
                self.conn.execute("DELETE FROM messages WHERE id = ?", (draft_id,))
            self.conn.commit()
            print()
            self.say(f"[ошибка] {exc}", "red")
            text = str(exc)
            if ("HTTP 400" in text or "HTTP 401" in text) and not self.hint_shown:
                self.hint_shown = True
                self.say(
                    "Ключ не принят сервером. Введи свой: /key — это Authorization key из GigaChat Studio.",
                    "dim",
                )
        except KeyboardInterrupt:
            print()
            self.say("[прервано]", "dim")


    # ---------- файлы и система

    def _confirm(self, question: str) -> bool:
        if meta_get(self.conn, "cli_confirm") != "1":
            return True
        try:
            answer = input(paint(question + " [y/N] ", "pink", self.ansi)).strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return False
        return answer in ("y", "yes", "д", "да")

    def _set_wallpaper(self, arg: str) -> None:
        target = Path(os.path.expandvars(os.path.expanduser(arg.strip().strip('"'))))
        if not target.exists():
            self.say("файл не найден", "red")
            return
        try:
            ok = ctypes.windll.user32.SystemParametersInfoW(20, 0, str(target), 3)
        except Exception as exc:  # noqa: BLE001
            self.say(f"ошибка: {exc}", "red")
            return
        self.say("обои поставлены" if ok else "не получилось поставить обои", "green" if ok else "red")

    def _rules_text(self) -> str:
        return (meta_get(self.conn, "rules") or "").strip()

    def plan_task(self, task: str) -> None:
        prompt = (
            "Составь план выполнения задачи. Верни ТОЛЬКО JSON без markdown: "
            '{"steps": ["шаг", "шаг"]} — от 3 до 8 конкретных шагов.'
        )
        self.say("составляю план…", "dim")
        try:
            raw = self.client.complete(
                [{"role": "system", "content": prompt}, {"role": "user", "content": task}]
            )
        except Exception as exc:  # noqa: BLE001
            self.say(f"[ошибка] {exc}", "red")
            return

        match = re.search(r"\{.*\}", raw, re.S)
        steps = []
        if match:
            try:
                steps = json.loads(match.group(0)).get("steps", [])
            except Exception:  # noqa: BLE001
                steps = []
        if not steps:
            self.say("план не получился, переформулируй задачу", "red")
            return

        total = len(steps)
        for idx, step in enumerate(steps, 1):
            print(paint(f"  [ ] {idx}. {step}", "dim", self.ansi))

        for idx, step in enumerate(steps, 1):
            percent = int((idx - 1) / total * 100)
            self.say(f"({percent}%) {step}", "cyan")
            try:
                answer = self.client.ask(
                    self.history() + [{"role": "user", "content": step}],
                    lambda piece: None,
                )
            except Exception as exc:  # noqa: BLE001
                self.say(f"[ошибка] {exc}", "red")
                return
            print(answer.strip()[:4000])
            print(paint(f"  [x] {int(idx / total * 100)}%", "green", self.ansi))
        self.say("план выполнен", "green")

    def run_code(self, task: str, ext: str = "") -> None:
        target = bat_dir(self.conn) if (ext == ".bat" or "bat" in task.lower()) else folder(self.conn, "code")
        self.say("пишу код, запускаю и проверяю…", "dim")
        try:
            path, output, ok, attempts = code_agent(
                self.client, task, target, 3, lambda msg: self.say("  " + msg, "dim"), ext=ext
            )
        except Exception as exc:  # noqa: BLE001
            self.say(f"[ошибка] {type(exc).__name__}: {exc}", "red")
            return
        self.say(f"файл: {path}", "green")
        self.say(
            f"попыток: {attempts + 1} · {'работает' if ok else 'есть ошибки'}",
            "green" if ok else "red",
        )
        if output:
            print(output.strip()[:4000])

    def extra_command(self, cmd: str, arg: str):
        """Новые команды. None — не моя, обрабатывай дальше."""
        if cmd in ("read", "cat"):
            if not arg:
                self.say("формат: /read путь", "dim")
                return True
            print(files_tool.read_file(arg))
            return True

        if cmd == "write":
            parts = arg.split(" ", 1)
            if len(parts) != 2:
                self.say("формат: /write путь текст", "dim")
                return True
            if not self._confirm(f"записать в {parts[0]}?"):
                self.say("отменено", "dim")
                return True
            print(files_tool.write_file(parts[0], parts[1]))
            return True

        if cmd in ("copy", "move"):
            parts = arg.split(" ", 1)
            if len(parts) != 2:
                self.say(f"формат: /{cmd} откуда куда", "dim")
                return True
            if cmd == "move" and not self._confirm(f"переместить {parts[0]} → {parts[1]}?"):
                self.say("отменено", "dim")
                return True
            func = files_tool.copy_item if cmd == "copy" else files_tool.move_item
            print(func(parts[0], parts[1]))
            return True

        if cmd == "rm":
            if not arg:
                self.say("формат: /rm путь", "dim")
                return True
            if not self._confirm(f"удалить {arg}?"):
                self.say("отменено", "dim")
                return True
            print(files_tool.delete_item(arg))
            return True

        if cmd == "mkdir":
            print(files_tool.make_dir(arg))
            return True

        if cmd == "start":
            print(files_tool.install(arg))
            return True

        if cmd == "install":
            if not self._confirm(f"запустить установщик {arg}?"):
                self.say("отменено", "dim")
                return True
            print(files_tool.install(arg))
            return True

        if cmd == "run":
            if not arg:
                self.say("формат: /run команда", "dim")
                return True
            if not self._confirm(f"выполнить: {arg}?"):
                self.say("отменено", "dim")
                return True
            print(files_tool.run_shell(arg))
            return True

        if cmd == "wallpaper":
            if not arg:
                self.say("формат: /wallpaper C:\\путь\\картинка.jpg", "dim")
                return True
            self._set_wallpaper(arg)
            return True

        if cmd == "rule":
            if not arg:
                rules = self._rules_text()
                self.say(rules or "правил нет", "dim")
                return True
            if arg.lower() in ("clear", "очистить", "сброс"):
                meta_set(self.conn, "rules", "")
                self.conn.commit()
                self.say("правила стёрты", "dim")
                return True
            rules = (self._rules_text() + "\n" + arg).strip()
            meta_set(self.conn, "rules", rules)
            self.conn.commit()
            self.say("правило добавлено", "green")
            return True

        if cmd == "rules":
            self.say(self._rules_text() or "правил нет", "dim")
            return True

        if cmd == "confirm":
            value = arg.lower()
            on = value not in ("off", "0", "нет", "no", "выкл")
            meta_set(self.conn, "cli_confirm", "1" if on else "0")
            self.conn.commit()
            self.say("спрашивать: да" if on else "спрашивать: нет, выполняю сразу", "green")
            return True

        if cmd == "plan":
            if not arg:
                self.say("формат: /plan задача", "dim")
                return True
            self.plan_task(arg)
            return True

        if cmd in ("code", "bat"):
            if not arg:
                self.say(f"формат: /{cmd} описание", "dim")
                return True
            self.run_code(arg, ".bat" if cmd == "bat" else "")
            return True

        return None

    def command(self, line: str) -> bool:
        cmd, _, arg = line[1:].partition(" ")
        cmd = cmd.lower()
        arg = arg.strip()

        handled = self.extra_command(cmd, arg)
        if handled is not None:
            return handled

        if cmd in ("exit", "quit", "q"):
            return False
        if cmd in ("help", "h", "?"):
            print(HELP)
            return True
        if cmd == "chats":
            self.list_chats()
            return True
        if cmd == "open":
            try:
                self.open_chat(int(arg))
            except ValueError:
                self.say("нужен номер: /open 2", "red")
            return True
        if cmd == "new":
            self.chat_id = self.create_chat()
            self.say("новый чат", "dim")
            return True
        if cmd == "del":
            try:
                self.delete_chat(int(arg))
            except ValueError:
                self.say("нужен номер: /del 2", "red")
            return True
        if cmd == "model":
            if arg not in MODELS:
                self.say("модели: " + ", ".join(MODELS), "dim")
                return True
            self.cfg.model = arg
            meta_set(self.conn, "model", arg)
            self.say(f"модель: {arg}", "green")
            return True
        if cmd == "temp":
            try:
                value = float(arg.replace(",", "."))
            except ValueError:
                self.say("нужно число, например /temp 0.7", "red")
                return True
            self.cfg.temperature = max(0.0, min(1.5, value))
            meta_set(self.conn, "temperature", str(self.cfg.temperature))
            self.say(f"температура: {self.cfg.temperature}", "green")
            return True
        if cmd == "reset":
            if self.chat_id:
                self.conn.execute("DELETE FROM messages WHERE chat_id = ?", (self.chat_id,))
                self.conn.commit()
            self.say("чат очищен", "dim")
            return True
        if cmd == "save":
            name = arg or f"gigachat-{time.strftime('%Y%m%d-%H%M%S')}.txt"
            rows = self.conn.execute(
                "SELECT role, content FROM messages WHERE chat_id = ? ORDER BY id",
                (self.chat_id,),
            ).fetchall()
            lines = [("ты> " if r == "user" else "агент> ") + c for r, c in rows if c]
            try:
                with open(name, "w", encoding="utf-8") as fh:
                    fh.write("\n".join(lines))
                self.say(f"сохранено: {os.path.abspath(name)}", "green")
            except OSError as exc:
                self.say(f"не сохранилось: {exc}", "red")
            return True
        if cmd == "key":
            print("Вставь новый Authorization key из GigaChat Studio (Enter — отмена):")
            raw = input("> ").strip()
            if raw:
                cred = check_key(raw)
                if not cred:
                    self.say(
                        "это не ключ: нужен Authorization key (длинная base64-строка, обычно кончается на =), "
                        "а не текст. В кабинете GigaChat Studio он называется Authorization key.",
                        "red",
                    )
                    return True
                self.cfg.credentials = cred
                meta_set(self.conn, "credentials", cred)
                meta_set(self.conn, "key_override", "1")
                self.client = GigaChatClient(self.cfg)
                self.say("ключ обновлён и сохранён", "green")
            return True

        if cmd == "settings":
            for key, label in (
                ("dir_work", "рабочая"),
                ("dir_tables", "таблицы"),
                ("dir_slides", "презентации"),
                ("dir_images", "картинки"),
                ("dir_code", "код"),
            ):
                value = meta_get(self.conn, key) or "(по умолчанию)"
                print(f"  {label:<12} {value}")
            return True

        if cmd == "setdir":
            parts = arg.split(" ", 1)
            if len(parts) != 2:
                self.say("формат: /setdir tables C:\\путь", "dim")
                return True
            kind, path = parts[0].lower(), parts[1].strip().strip('"')
            keys = {"work": "dir_work", "tables": "dir_tables", "slides": "dir_slides", "images": "dir_images", "code": "dir_code"}
            if kind not in keys:
                self.say("виды: work, tables, slides, images", "dim")
                return True
            try:
                Path(path).mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                self.say(f"не создалось: {exc}", "red")
                return True
            meta_set(self.conn, keys[kind], path)
            self.say(f"{kind}: {path}", "green")
            return True

        if cmd == "code":
            if not arg:
                self.say("формат: /code script.py что должен делать скрипт", "dim")
                return True
            parts = arg.split(" ", 1)
            exts = (".py", ".js", ".ts", ".html", ".css", ".json", ".md", ".txt", ".sql", ".cs", ".cpp", ".java")
            if parts[0].lower().endswith(exts):
                name = Path(parts[0]).name
                desc = parts[1] if len(parts) > 1 else parts[0]
            else:
                name = time.strftime("%Y%m%d-%H%M%S") + ".py"
                desc = arg
            path = folder(self.conn, "code") / name
            self.say("пишу код, может занять минуту…", "dim")
            try:
                created = ask_code(self.client, desc, path)
            except AgentError as exc:
                self.say(f"[ошибка] {exc}", "red")
                return True
            except Exception as exc:  # noqa: BLE001
                self.say(f"[ошибка] {type(exc).__name__}: {exc}", "red")
                return True
            self.say(f"готово: {created}", "green")
            return True

        if cmd in ("table", "slides", "image"):
            if not arg:
                self.say(f"нужно описание: /{cmd} ...", "dim")
                return True
            self.say("работаю, пара секунд…", "dim")
            try:
                if cmd == "table":
                    path = ask_table(self.client, arg, folder(self.conn, "tables"))
                elif cmd == "slides":
                    path = ask_slides(self.client, arg, folder(self.conn, "slides"))
                else:
                    path = generate_image(self.client, arg, folder(self.conn, "images"))
            except AgentError as exc:
                self.say(f"[ошибка] {exc}", "red")
                return True
            except Exception as exc:  # noqa: BLE001
                self.say(f"[ошибка] {type(exc).__name__}: {exc}", "red")
                return True
            self.say(f"готово: {path}", "green")
            return True

        if cmd == "files":
            try:
                os.startfile(str(output_dir()))
            except OSError as exc:
                self.say(f"не открылось: {exc}", "red")
            return True

        self.say("неизвестная команда, /help", "red")
        return True

    def run(self) -> None:
        self.say("GIGACHAT-AGENT // cmd · v3.0", "bold")
        self.say(f"модель: {self.cfg.model} · база: {os.path.basename(str(config_dir()))}", "dim")
        self.say("/chats — история, /help — команды, /exit — выход", "dim")
        print()

        self.ensure_chat()
        self.show_chat()

        while True:
            try:
                line = input(paint("ты> ", "cyan", self.ansi)).strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not line:
                continue
            if line.startswith("/"):
                if not self.command(line):
                    break
                continue
            self.send(line)

        try:
            self.conn.commit()
            self.conn.close()
        except Exception:
            pass
        self.say("до связи", "dim")


def main() -> int:
    _fix_streams()
    ansi = enable_ansi()
    conn = open_db()
    cfg = load_client_config(conn, ansi)
    if not cfg:
        return 2
    Cli(cfg, conn, ansi).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
