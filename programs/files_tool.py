#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Файловые операции агента: чтение, запись, копирование, перенос, удаление, установка."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional, Tuple

MAX_READ = 200_000

BLOCKED_ROOTS = {
    Path("C:/"),
    Path("C:/Windows"),
    Path("C:/Program Files"),
    Path("C:/Program Files (x86)"),
}


def desktop_dir() -> Path:
    home = Path.home()
    for candidate in (home / "Desktop", home / "OneDrive" / "Desktop"):
        if candidate.is_dir():
            return candidate
    return home / "Desktop"


def expand(raw: str) -> Path:
    return Path(os.path.expandvars(str(raw).strip().strip('"'))).expanduser()


def human_size(size: int) -> str:
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if size < 1024 or unit == "ГБ":
            return f"{size:.0f} {unit}" if unit == "Б" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} ГБ"


def list_dir(raw: str) -> str:
    path = expand(raw)
    if not path.exists():
        return f"нет такого пути: {path}"
    if not path.is_dir():
        return f"это файл: {path} ({human_size(path.stat().st_size)})"
    items = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    lines = [f"{path} — {len(items)} объектов"]
    for item in items[:300]:
        if item.is_dir():
            lines.append(f"  [папка] {item.name}")
        else:
            try:
                size = human_size(item.stat().st_size)
            except OSError:
                size = "?"
            lines.append(f"  {item.name}  {size}")
    if len(items) > 300:
        lines.append(f"  … и ещё {len(items) - 300}")
    return "\n".join(lines)


def read_file(raw: str, limit: int = MAX_READ) -> str:
    path = expand(raw)
    if not path.is_file():
        return f"файл не найден: {path}"
    try:
        data = path.read_bytes()[:limit]
    except OSError as exc:
        return f"не прочиталось: {exc}"
    for encoding in ("utf-8", "cp1251"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        return f"бинарный файл, {human_size(path.stat().st_size)} — показывать нечего"
    if len(data) >= limit:
        text += f"\n… (первые {human_size(limit)})"
    return f"{path}:\n{text}"


def write_file(raw: str, text: str) -> str:
    path = expand(raw)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as exc:
        return f"не записалось: {exc}"
    return f"записано: {path} ({human_size(path.stat().st_size)})"


def copy_item(src_raw: str, dst_raw: str) -> str:
    src, dst = expand(src_raw), expand(dst_raw)
    if not src.exists():
        return f"нет такого пути: {src}"
    try:
        if src.is_dir():
            target = dst / src.name if dst.is_dir() else dst
            shutil.copytree(src, target, dirs_exist_ok=True)
        else:
            if dst.is_dir():
                dst = dst / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    except OSError as exc:
        return f"не скопировалось: {exc}"
    return f"скопировано: {src} → {dst}"


def move_item(src_raw: str, dst_raw: str) -> str:
    src, dst = expand(src_raw), expand(dst_raw)
    if not src.exists():
        return f"нет такого пути: {src}"
    try:
        target = dst / src.name if dst.is_dir() else dst
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(target))
    except OSError as exc:
        return f"не переместилось: {exc}"
    return f"перемещено: {src} → {target}"


def preview_delete(raw: str) -> Tuple[bool, str]:
    path = expand(raw)
    if not path.exists():
        return False, f"нет такого пути: {path}"
    if path in BLOCKED_ROOTS or str(path).lower().startswith("c:\\windows"):
        return False, f"не буду трогать системный путь: {path}"
    if path.is_file():
        return True, f"удалить файл {path} ({human_size(path.stat().st_size)})?"
    files = dirs = 0
    for root, dirnames, filenames in os.walk(path):
        dirs += len(dirnames)
        files += len(filenames)
    return True, f"удалить папку {path}? внутри {files} файлов и {dirs} папок."


def delete_item(raw: str) -> str:
    ok, message = preview_delete(raw)
    if not ok:
        return message
    path = expand(raw)
    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    except OSError as exc:
        return f"не удалилось: {exc}"
    return f"удалено: {path}"


def make_dir(raw: str) -> str:
    path = expand(raw)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return f"не создалось: {exc}"
    return f"папка готова: {path}"


def install(raw: str) -> str:
    path = expand(raw)
    if not path.is_file():
        return f"установщик не найден: {path}"
    try:
        if path.suffix.lower() == ".msi":
            subprocess.Popen(["msiexec", "/i", str(path)])
        else:
            os.startfile(str(path))
    except OSError as exc:
        return f"не запустилось: {exc}"
    return f"запущен установщик: {path} — дальше мастер установки."


def run_command(line: str, confirm: bool) -> Optional[str]:
    """Разбирает /команду. Возвращает текст ответа или None, если это не файловая команда."""
    body = line.strip()
    if not body.startswith("/"):
        return None
    parts = body[1:].split(" ", 1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in ("ls", "dir"):
        return list_dir(arg or str(Path.home()))
    if cmd in ("read", "cat"):
        return read_file(arg) if arg else "формат: /read путь"
    if cmd == "write":
        if "|" not in arg:
            return "формат: /write путь| текст файла"
        path, text = arg.split("|", 1)
        return write_file(path.strip(), text.strip())
    if cmd == "copy":
        pieces = [p for p in arg.split("|") if p.strip()]
        return copy_item(pieces[0], pieces[1]) if len(pieces) == 2 else "формат: /copy путь| куда"
    if cmd == "move":
        pieces = [p for p in arg.split("|") if p.strip()]
        if len(pieces) != 2:
            return "формат: /move путь| куда"
        if not confirm:
            return f"переместить {pieces[0]} → {pieces[1]}? повтори с confirm в конце"
        return move_item(pieces[0], pieces[1])
    if cmd in ("del", "rm"):
        target = arg.replace("confirm", "").strip()
        if not target:
            return "формат: /del путь confirm"
        if not confirm:
            ok, message = preview_delete(target)
            return message + "\nесли точно — повтори команду со словом confirm"
        return delete_item(target)
    if cmd == "mkdir":
        return make_dir(arg) if arg else "формат: /mkdir путь"
    if cmd == "install":
        if not confirm:
            return f"запустить установщик {arg}? повтори с confirm в конце"
        return install(arg)
    return None


def handle_natural(text: str, confirm: bool) -> Optional[str]:
    """Простые фразы вида: скопируй "a" в "b"."""
    import re

    low = text.lower()
    match = re.search(
        r'(скопируй|перемести|удали|прочитай|создай папку|установи)\s+"([^"]+)"(?:\s+(?:в|куда)\s+"([^"]+)")?',
        text,
        re.IGNORECASE,
    )
    if not match:
        return None
    verb, first, second = match.group(1).lower(), match.group(2), match.group(3)
    if verb == "скопируй" and second:
        return copy_item(first, second)
    if verb == "перемести" and second:
        if not confirm:
            return f"переместить {first} → {second}? повтори со словом confirm"
        return move_item(first, second)
    if verb == "прочитай":
        return read_file(first)
    if verb == "создай папку":
        return make_dir(first)
    if verb == "удали":
        if not confirm:
            ok, message = preview_delete(first)
            return message + "\nесли точно — повтори со словом confirm"
        return delete_item(first)
    if verb == "установи":
        if not confirm:
            return f"запустить установщик {first}? повтори со словом confirm"
        return install(first)
    return None

FILE_COMMANDS = {"ls", "dir", "read", "cat", "write", "copy", "move", "del", "rm", "mkdir", "install"}
NATURAL_RE = r'(скопируй|перемести|удали|прочитай|создай папку|установи)\s+"[^"]+"'


def is_file_request(text: str) -> bool:
    import re

    body = (text or "").strip()
    if body.startswith("/"):
        cmd = body[1:].split(" ", 1)[0].lower()
        return cmd in FILE_COMMANDS
    return bool(re.search(NATURAL_RE, body, re.IGNORECASE))

def run_shell(cmd: str, cwd: Optional[str] = None, timeout: int = 300) -> str:
    """Выполняет команду cmd через cmd.exe и возвращает вывод."""
    cmd = cmd.strip()
    if not cmd:
        return "пустая команда"
    try:
        proc = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            timeout=timeout,
            cwd=cwd or None,
        )
    except subprocess.TimeoutExpired:
        return f"$ {cmd}\n[остановлено по таймауту {timeout} c]"
    except OSError as exc:
        return f"не выполнилось: {exc}"

    def decode(data: bytes) -> str:
        for enc in ("utf-8", "cp866", "cp1251"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace")

    out = decode(proc.stdout or b"")
    err = decode(proc.stderr or b"")
    text = out.strip()
    if err.strip():
        text += ("\n[stderr] " + err.strip())
    if len(text) > 6000:
        text = text[:6000] + "\n… (обрезано)"
    return f"$ {cmd}\n{text}\n[код {proc.returncode}]"


def is_shell_request(text: str) -> bool:
    body = (text or "").strip()
    return body.startswith("/run ") or body.startswith("/cmd ")

