#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AnimeShell Web — панель задач и меню на WebView2. Одно приложение, без лишних сборок."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import webview

APP_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "AnimeShell"
CONFIG = APP_DIR / "config.json"
DOCK_TITLE = "AnimeShellDock"
MENU_TITLE = "AnimeShellMenu"
BAR = 90

USER32 = ctypes.windll.user32


def load_config() -> dict:
    data = {"accent": "#ff5fa2", "accent2": "#b45cff", "opacity": 0.92,
            "blur": True, "height": BAR, "animations": True, "icons": True}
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
    return [{"name": n, "path": p} for n, p in sorted(found.items(), key=lambda x: x[0].lower())]


def tile_windows(columns: int) -> None:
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
        if buf.value in (DOCK_TITLE, MENU_TITLE):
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
    height = USER32.GetSystemMetrics(1) - BAR
    gap = 8
    chosen = items[-columns:]
    if not chosen:
        return
    cell = (width - gap * (len(chosen) + 1)) // len(chosen)
    for index, hwnd in enumerate(chosen):
        x = gap + index * (cell + gap)
        USER32.ShowWindow(hwnd, 9)
        USER32.SetWindowPos(hwnd, 0, x, gap, cell, height - gap * 2, 0x0004 | 0x0040)


def dock_bottom(title: str, height: int, width: int | None = None) -> None:
    for _ in range(80):
        hwnd = USER32.FindWindowW(None, title)
        if hwnd:
            break
        time.sleep(0.35)
    else:
        return
    screen_w = USER32.GetSystemMetrics(0)
    screen_h = USER32.GetSystemMetrics(1)
    w = width or screen_w
    if width is None:
        USER32.SetWindowPos(hwnd, -1, 0, screen_h - height, w, height, 0x0040 | 0x0004)
    else:
        USER32.SetWindowPos(hwnd, -1, 12, screen_h - height - 8, w, height, 0x0040 | 0x0004)


class Api:
    def __init__(self) -> None:
        self.cfg = load_config()
        self.apps_cache = None
        self.dock = None
        self.menu = None

    def apps(self) -> list:
        if self.apps_cache is None:
            self.apps_cache = start_menu_apps()
        return self.apps_cache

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

    def toggle_menu(self) -> bool:
        if self.menu is None:
            return False
        try:
            if self.menu.hidden:
                self.menu.show()
            else:
                self.menu.hide()
        except Exception:
            return False
        return True

    def hide_menu(self) -> bool:
        try:
            self.menu.hide()
            return True
        except Exception:
            return False

    def restart_shell(self) -> bool:
        """Перезапускает саму оболочку."""
        try:
            if getattr(sys, "frozen", False):
                subprocess.Popen([sys.executable], creationflags=0x00000008)
            else:
                subprocess.Popen([sys.executable, str(Path(__file__).resolve())], creationflags=0x00000008)
            time.sleep(0.2)
            os._exit(0)
        except Exception:
            return False
        return True


def ui(name: str) -> str:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return str(base / "shell_ui" / name)


def main() -> int:
    api = Api()
    width = USER32.GetSystemMetrics(0)
    height = USER32.GetSystemMetrics(1)

    api.dock = webview.create_window(
        DOCK_TITLE, url=ui("index.html"), js_api=api,
        width=width, height=BAR, x=0, y=height - BAR,
        frameless=True, easy_drag=False, background_color="#1b0c17",
        on_top=True,
    )
    api.menu = webview.create_window(
        MENU_TITLE, url=ui("menu.html"), js_api=api,
        width=540, height=620, x=12, y=height - BAR - 628,
        frameless=True, easy_drag=False, background_color="#1b0c17",
        hidden=True,
    )

    # окна создаются сразу в нужных координатах; Win32-перестановка не нужна
    webview.start(gui="edgechromium", debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
