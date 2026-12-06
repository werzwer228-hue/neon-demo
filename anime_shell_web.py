#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AnimeShell Web — оболочка на WebView2: настоящее стекло, плавные анимации.

Запуск: AnimeShell.exe (или python anime_shell_web.py)
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import webview

BG = "#140710"
APP_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "AnimeShell"
CONFIG = APP_DIR / "config.json"
TITLE = "AnimeShell"

USER32 = ctypes.windll.user32


def load_config() -> dict:
    data = {
        "accent": "#ff5fa2",
        "accent2": "#b45cff",
        "opacity": 0.92,
        "height": 60,
        "blur": True,
        "animations": True,
        "icons": True,
    }
    try:
        if CONFIG.exists():
            data.update(json.loads(CONFIG.read_text(encoding="utf-8")))
    except Exception:
        pass
    return data


def start_menu_apps(limit: int = 2000) -> list:
    roots = [
        Path(os.environ.get("ProgramData", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    found: dict[str, str] = {}
    for root in roots:
        if not root.exists():
            continue
        try:
            for item in root.rglob("*.lnk"):
                if item.stem.lower() in ("uninstall", "удалить"):
                    continue
                found.setdefault(item.stem, str(item))
                if len(found) >= limit:
                    break
        except OSError:
            continue
    return [{"name": name, "path": path} for name, path in sorted(found.items(), key=lambda p: p[0].lower())]


def tile_windows(columns: int) -> None:
    """Раскладывает видимые окна по колонкам."""
    from ctypes import wintypes

    CALLBACK = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    items: list[int] = []

    def visit(hwnd, _param):
        if not USER32.IsWindowVisible(hwnd):
            return True
        length = USER32.GetWindowTextLengthW(hwnd)
        if length < 2:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        USER32.GetWindowTextW(hwnd, buf, length + 1)
        if buf.value == TITLE:
            return True
        if USER32.GetWindowLongW(hwnd, -16) & 0x00C00000 != 0x00C00000:
            return True
        items.append(int(hwnd))
        return True

    try:
        USER32.EnumWindows(CALLBACK(visit), 0)
    except Exception:
        return

    width = USER32.GetSystemMetrics(0)
    height = USER32.GetSystemMetrics(1) - 60
    gap = 8
    chosen = items[-columns:]
    if not chosen:
        return
    cell = (width - gap * (len(chosen) + 1)) // len(chosen)
    for index, hwnd in enumerate(chosen):
        x = gap + index * (cell + gap)
        USER32.ShowWindow(hwnd, 9)
        USER32.SetWindowPos(hwnd, 0, x, gap, cell, height - gap * 2, 0x0004 | 0x0040)


class Api:
    def __init__(self) -> None:
        self.cfg = load_config()

    def apps(self) -> list:
        cached = memory_cache.get("apps")
        if cached is None:
            cached = start_menu_apps()
            memory_cache["apps"] = cached
        return cached

    def settings(self) -> dict:
        return self.cfg

    def launch(self, target: str) -> bool:
        try:
            os.startfile(target)  # type: ignore[attr-defined]
            return True
        except Exception:
            try:
                subprocess.Popen(["explorer.exe", target], creationflags=0x08000000)
                return True
            except Exception:
                return False

    def shell(self, command: str) -> bool:
        table = {
            "restart": "shutdown /r /t 3",
            "shutdown": "shutdown /s /t 3",
            "lock": "rundll32.exe user32.dll,LockWorkStation",
            "taskmgr": "taskmgr.exe",
            "settings": "ms-settings:",
            "explorer": "explorer.exe",
        }
        cmd = table.get(command)
        if not cmd:
            return False
        try:
            subprocess.Popen(cmd, shell=True, creationflags=0x00000008)
            return True
        except Exception:
            return False

    def tile(self, columns: int) -> bool:
        try:
            tile_windows(max(1, min(4, int(columns))))
            return True
        except Exception:
            return False

    def close_menu(self) -> None:
        pass

    def save(self, data: dict) -> bool:
        try:
            self.cfg.update(data)
            CONFIG.parent.mkdir(parents=True, exist_ok=True)
            CONFIG.write_text(json.dumps(self.cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            return True
        except Exception:
            return False


memory_cache: dict = {}


def ui_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "shell_ui" / "index.html"


def place_bottom() -> None:
    """Панель внизу, поверх всего, без рамки."""
    for _ in range(60):
        hwnd = USER32.FindWindowW(None, TITLE)
        if hwnd:
            break
        time.sleep(0.4)
    else:
        return
    width = USER32.GetSystemMetrics(0)
    height = USER32.GetSystemMetrics(1)
    bar = 60
    GWL_STYLE = -16
    WS_POPUP = 0x80000000
    style = USER32.GetWindowLongW(hwnd, GWL_STYLE)
    USER32.SetWindowLongW(hwnd, GWL_STYLE, (style & ~0x00CF0000) | WS_POPUP)
    USER32.SetWindowPos(hwnd, -1, 0, height - bar, width, bar, 0x0040 | 0x0004)


def main() -> int:
    api = Api()
    webview.create_window(
        TITLE,
        url=str(ui_path()),
        js_api=api,
        width=1920,
        height=60,
        frameless=True,
        easy_drag=False,
        background_color=BG,
        transparent=True,
        on_top=True,
    )
    import threading

    threading.Thread(target=place_bottom, daemon=True).start()
    webview.start(gui="edgechromium", debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
