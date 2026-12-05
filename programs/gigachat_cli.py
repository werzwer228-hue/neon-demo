#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GigaChat-агент для командной строки (cmd / PowerShell).

Одно окно консоли: печатаешь сообщение — получаешь потоковый ответ.
Ключ спрашивается один раз при первом запуске и хранится локально.

Запуск:
    gigachat-agent-cli.exe
    python gigachat_cli.py
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

try:
    from gigachat_agent import (
        AgentError,
        Config,
        GigaChatClient,
        config_dir,
        config_path,
        load_config,
        normalize_credentials,
    )
except ImportError as exc:  # запуск из другой папки без исходников
    print(f"Не найден модуль агента (gigachat_agent.py): {exc}")
    raise SystemExit(2)

MODELS = ["GigaChat-Max", "GigaChat-Pro", "GigaChat-Plus", "GigaChat"]
HELP = """Команды:
  /help            эта справка
  /model ИМЯ       сменить модель (GigaChat-Max, GigaChat-Pro, GigaChat-Plus, GigaChat)
  /temp ЧИСЛО      температура 0.0–1.5
  /reset           очистить историю
  /save ФАЙЛ       сохранить переписку в txt
  /key             заменить ключ доступа
  /exit            выйти
Enter — отправить сообщение."""

C = {
    "reset": "\033[0m",
    "dim": "\033[90m",
    "cyan": "\033[96m",
    "green": "\033[92m",
    "pink": "\033[95m",
    "red": "\033[91m",
    "bold": "\033[1m",
}


def _fix_streams() -> None:
    """При перенаправлении вывода пишем UTF-8, в консоли Windows работает WriteConsoleW."""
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


def save_config(cfg: Config) -> None:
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


def ask_key(ansi: bool) -> Optional[Config]:
    print(paint("Ключ GigaChat не найден.", "pink", ansi))
    print("Вставь Authorization key из GigaChat Studio (Enter — отмена):")
    try:
        raw = input("> ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    if not raw:
        return None
    cfg = Config(credentials=normalize_credentials(raw))
    try:
        save_config(cfg)
    except OSError as exc:
        print(paint(f"Не удалось сохранить ключ: {exc}", "red", ansi))
        return None
    print(paint(f"Ключ сохранён: {config_path()}", "dim", ansi))
    return cfg


def banner(cfg: Config, ansi: bool) -> None:
    print(paint("GigaChat-агент · консоль", "bold", ansi))
    print(paint(f"модель: {cfg.model}   scope: {cfg.scope}", "dim", ansi))
    print(paint("пиши сообщение и жми Enter. /help — команды, /exit — выход.", "dim", ansi))
    print()


def main() -> int:
    _fix_streams()
    ansi = enable_ansi()

    try:
        cfg = load_config(None)
    except AgentError:
        cfg = ask_key(ansi)
        if not cfg:
            return 2

    client = GigaChatClient(cfg)
    history: List[Dict[str, str]] = [{"role": "system", "content": cfg.system_prompt}]
    transcript: List[str] = []

    banner(cfg, ansi)

    while True:
        try:
            line = input(paint("ты> ", "cyan", ansi)).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not line:
            continue

        if line.startswith("/"):
            cmd, _, arg = line[1:].partition(" ")
            cmd = cmd.lower()
            arg = arg.strip()

            if cmd in ("exit", "quit", "q"):
                break
            if cmd in ("help", "h", "?"):
                print(HELP)
                continue
            if cmd == "reset":
                history = [{"role": "system", "content": cfg.system_prompt}]
                transcript.clear()
                print(paint("история очищена", "dim", ansi))
                continue
            if cmd == "model":
                if arg not in MODELS:
                    print(paint("модели: " + ", ".join(MODELS), "dim", ansi))
                    continue
                cfg.model = arg
                print(paint(f"модель: {arg}", "green", ansi))
                continue
            if cmd == "temp":
                try:
                    value = float(arg.replace(",", "."))
                except ValueError:
                    print(paint("нужно число, например /temp 0.7", "red", ansi))
                    continue
                cfg.temperature = max(0.0, min(1.5, value))
                print(paint(f"температура: {cfg.temperature}", "green", ansi))
                continue
            if cmd == "save":
                name = arg or f"gigachat-{time.strftime('%Y%m%d-%H%M%S')}.txt"
                path = Path(name).expanduser()
                try:
                    path.write_text("\n".join(transcript), encoding="utf-8")
                    print(paint(f"сохранено: {path.resolve()}", "green", ansi))
                except OSError as exc:
                    print(paint(f"не сохранилось: {exc}", "red", ansi))
                continue
            if cmd == "key":
                new_cfg = ask_key(ansi)
                if new_cfg:
                    cfg.credentials = new_cfg.credentials
                    client = GigaChatClient(cfg)
                continue
            print(paint("неизвестная команда, /help", "red", ansi))
            continue

        history.append({"role": "user", "content": line})
        transcript.append(f"ты> {line}")
        print(paint("агент> ", "pink", ansi), end="", flush=True)

        chunks: List[str] = []

        def on_delta(piece: str) -> None:
            chunks.append(piece)
            print(piece, end="", flush=True)

        try:
            answer = client.ask(history, on_delta)
            print()
            history.append({"role": "assistant", "content": answer})
            transcript.append(f"агент> {answer}")
        except AgentError as exc:
            print()
            print(paint(f"[ошибка] {exc}", "red", ansi))
            history.pop()
        except KeyboardInterrupt:
            print()
            print(paint("[прервано]", "dim", ansi))
            history.pop()

    print(paint("до связи", "dim", ansi))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
