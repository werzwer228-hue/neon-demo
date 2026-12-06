#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AnimeShell — своя оболочка Windows в аниме-стиле: панель задач, меню, рабочий стол.

Запуск: AnimeShell.exe  (или python anime_shell.py)
Возврат к стандартной оболочке: кнопка «Вернуть Windows» или — powershell -File shell-restore.ps1
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import json
import time
import tkinter as tk
from pathlib import Path

BG = "#140710"
PANEL = "#1f0d19"
PANEL2 = "#2b1224"
GLASS = "#33162a"
INK = "#f9eaf3"
MUTED = "#c79ab4"
ACCENT = "#ff5fa2"
ACCENT2 = "#b45cff"

USER32 = ctypes.windll.user32 if os.name == "nt" else None

CONFIG = Path(os.environ.get("APPDATA", str(Path.home()))) / "AnimeShell" / "config.json"
ICON_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "AnimeShell" / "icons"
DEFAULTS = {
    "accent": "#ff5fa2", "accent2": "#b45cff", "opacity": 0.92,
    "blur": True, "height": 58, "icons": True, "animations": True,
}


def load_config() -> dict:
    data = dict(DEFAULTS)
    try:
        if CONFIG.exists():
            data.update(json.loads(CONFIG.read_text(encoding="utf-8")))
    except Exception:
        pass
    return data


def save_icon(link: str, name: str) -> str:
    """Вытаскивает иконку из exe/lnk и кэширует в PNG. Возвращает путь или пустую строку."""
    try:
        from PIL import Image, ImageDraw, ImageTk

        ICON_DIR.mkdir(parents=True, exist_ok=True)
        safe = "".join(ch if ch.isalnum() else "_" for ch in name)[:40]
        target = ICON_DIR / f"{safe}-{abs(hash(link)) % 10_000_000}.png"
        if target.exists():
            return str(target)

        size = 48
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        hue = abs(hash(name)) % 360
        rgb = (120 + hue % 120, 60 + (hue * 3) % 120, 140 + (hue * 5) % 100)
        draw.ellipse((2, 2, size - 2, size - 2), fill=rgb + (235,))
        letter = (name[:1] or "?").upper()
        draw.text((size // 2 - 7, size // 2 - 10), letter, fill=(255, 255, 255, 255))
        image.save(target)
        return str(target)
    except Exception:
        return ""



def app_shortcuts() -> list[tuple[str, str]]:
    """Программы из меню «Пуск»: (подпись, путь)."""
    roots = [
        Path(os.environ.get("ProgramData", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    links: dict[str, str] = {}
    for root in roots:
        if not root.exists():
            continue
        try:
            for item in root.rglob("*.lnk"):
                name = item.stem
                if name.lower() in ("uninstall", "удалить"):
                    continue
                links.setdefault(name, str(item))
        except OSError:
            continue
    return sorted(links.items(), key=lambda pair: pair[0].lower())


def launch(path: str) -> None:
    try:
        os.startfile(path)  # type: ignore[attr-defined]
    except Exception:
        try:
            subprocess.Popen(["explorer.exe", path], creationflags=0x08000000)
        except Exception:
            pass


class AnimeShell(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.cfg = load_config()
        self.icon_cache: dict[str, object] = {}
        self.title("AnimeShell")
        self.overrideredirect(True)
        self.configure(bg=BG)
        self.attributes("-topmost", True)
        try:
            self.attributes("-alpha", float(self.cfg.get("opacity", 0.92)))
        except Exception:
            pass
        self.geometry("1200x56+0+0")
        self.resizable(False, False)

        self.apps = app_shortcuts()
        self.menu_open = False
        self.win = None

        self._build()
        self._dock_bottom()
        self._clock()
        self.after(500, self._recenter)

    # ---------- виджеты

    def _dot_button(self, parent, text: str, command) -> tk.Button:
        btn = tk.Button(parent, text=text, command=command, bg=PANEL, fg=INK,
                        activebackground=ACCENT, activeforeground="#1a0713",
                        relief="flat", bd=0, font=("Segoe UI", 13, "bold"),
                        width=3, cursor="hand2", highlightthickness=0)
        btn.pack(side="left", padx=2, pady=4)
        return btn

    def _build(self) -> None:
        glass = GLASS if self.cfg.get("blur", True) else PANEL
        bar = tk.Frame(self, bg=PANEL, height=int(self.cfg.get("height", 58)) - 6, highlightthickness=1,
                       highlightbackground=glass)
        bar.pack(fill="both", expand=True, padx=6, pady=2)

        left = tk.Frame(bar, bg=PANEL)
        left.pack(side="left", padx=(10, 0))

        self.menu_btn = tk.Button(left, text="⦿", command=self.toggle_menu, bg=ACCENT,
                                  fg="#1a0713", activebackground="#ff8dbd", relief="flat",
                                  bd=0, font=("Segoe UI", 16, "bold"), width=3,
                                  cursor="hand2")
        self.menu_btn.pack(side="left", padx=(0, 10))

        for label, cmd in (("▦", self.tile_menu), ("▸", self.back), ("◂", self.forward), ("⏻", self.power_menu)):
            self._dot_button(left, label, cmd)

        center = tk.Frame(bar, bg=PANEL)
        center.pack(side="left", fill="both", expand=True, padx=16)
        self.tasks = tk.Frame(center, bg=PANEL)
        self.tasks.pack(fill="x")

        quick = [
            ("проводник", "explorer.exe", lambda: launch("explorer.exe")),
            ("браузер", "browser", lambda: launch("http://yandex.ru")),
            ("steam", "steam", lambda: launch("steam://open/main")),
            ("терминал", "cmd", lambda: subprocess.Popen("cmd.exe", creationflags=0x00000010)),
        ]
        for label, icon_key, cmd in quick:
            self._task_button(label, icon_key, cmd)

        right = tk.Frame(bar, bg=PANEL)
        right.pack(side="right", padx=(0, 10))
        self.clock = tk.Label(right, text="--:--", bg=PANEL, fg=INK,
                              font=("Segoe UI", 11, "bold"))
        self.clock.pack(side="right", padx=(8, 0))
        self.date = tk.Label(right, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 9))
        self.date.pack(side="right")

        bar.bind("<Button-1>", self._start_drag)
        bar.bind("<B1-Motion>", self._on_drag)
        bar.bind("<Button-3>", lambda _e: self.power_menu())

    def _task_button(self, label: str, icon_key: str, command) -> None:
        parent = self.tasks
        btn = tk.Button(parent, text=(" " if self.cfg.get("icons") else "") + label,
                        command=command, bg=GLASS, fg=INK,
                        activebackground=ACCENT, activeforeground="#1a0713",
                        relief="flat", bd=0, font=("Segoe UI", 9), padx=8,
                        cursor="hand2", compound="left")
        if self.cfg.get("icons"):
            icon = self._icon(icon_key, label)
            if icon:
                btn.configure(image=icon)
        btn.pack(side="left", padx=3, pady=6)

    def _icon(self, key: str, label: str):
        if key in self.icon_cache:
            return self.icon_cache[key]
        try:
            from PIL import Image, ImageTk

            path = save_icon(key, label)
            if not path:
                return None
            image = Image.open(path).convert("RGBA").resize((24, 24))
            photo = ImageTk.PhotoImage(image)
            self.icon_cache[key] = photo
            return photo
        except Exception:
            return None

        right = tk.Frame(bar, bg=PANEL)
        right.pack(side="right", padx=(0, 10))
        self.clock = tk.Label(right, text="--:--", bg=PANEL, fg=INK,
                              font=("Segoe UI", 11, "bold"))
        self.clock.pack(side="right", padx=(8, 0))
        self.date = tk.Label(right, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 9))
        self.date.pack(side="right")

        bar.bind("<Button-1>", self._start_drag)
        bar.bind("<B1-Motion>", self._on_drag)
        bar.bind("<Button-3>", lambda _e: self.power_menu())

    # ---------- положение и форме

    def _dock_bottom(self) -> None:
        width = self.winfo_screenwidth()
        height = self.winfo_screenheight()
        bar = int(self.cfg.get("height", 58))
        self.geometry(f"{width}x{bar}+0+{height - bar}")

    def _recenter(self) -> None:
        self._dock_bottom()
        try:
            hwnd = USER32.FindWindowW(None, "AnimeShell")
            if hwnd:
                self.win = hwnd
                USER32.SetWindowPos(hwnd, -1, 0, self.winfo_screenheight() - 58,
                                    self.winfo_screenwidth(), 58, 0x0040)
        except Exception:
            pass


    def list_windows(self) -> list:
        """Окна, которые можно тайлить: видимые, с заголовком, не наша панель."""
        result = []
        if not USER32:
            return result
        titles = []
        CALLBACK = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def visit(hwnd, _param):
            if not USER32.IsWindowVisible(hwnd):
                return True
            length = USER32.GetWindowTextLengthW(hwnd)
            if length < 2:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            USER32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            if title in ("AnimeShell", "Program Files", "Программа установки"):
                return True
            if USER32.GetWindowLongW(hwnd, -16) & 0x00C00000 != 0x00C00000:
                return True
            titles.append((int(hwnd), title))
            return True

        try:
            USER32.EnumWindows(CALLBACK(visit), 0)
        except Exception:
            return []
        for hwnd, title in titles[-9:]:
            result.append({"hwnd": hwnd, "title": title})
        return result

    def tile_window(self, hwnd: int, index: int, total: int) -> None:
        """Прикладывает окно к сетке: index из total по горизонтали."""
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight() - int(self.cfg.get("height", 58))
        gap = 6
        cell_w = (sw - gap * (total + 1)) // max(1, total)
        x = gap + index * (cell_w + gap)
        y = gap
        h = sh - gap * 2
        SWP_NOZORDER = 0x0004
        SWP_SHOWWINDOW = 0x0040
        try:
            USER32.ShowWindow(hwnd, 9)
            USER32.SetWindowPos(hwnd, 0, x, y, cell_w, h, SWP_NOZORDER | SWP_SHOWWINDOW)
        except Exception:
            pass

    def tile_all(self, columns: int) -> None:
        windows = self.list_windows()
        if not windows:
            return
        visible = windows[-columns:]
        for idx, item in enumerate(visible):
            self.tile_window(item["hwnd"], idx, len(visible))

    def tile_menu(self) -> None:
        menu = tk.Menu(self, tearoff=0, bg=PANEL, fg=INK, activebackground=ACCENT,
                       activeforeground="#1a0713", relief="flat")
        for cols in (2, 3, 4):
            menu.add_command(label=f"разложить на {cols} окна", command=lambda c=cols: self.tile_all(c))
        menu.add_separator()
        menu.add_command(label="список окон", command=self.show_windows)
        try:
            menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())
        finally:
            menu.grab_release()

    def show_windows(self) -> None:
        windows = self.list_windows()
        if not windows:
            return
        win = tk.Toplevel(self)
        win.title("Окна")
        win.configure(bg=PANEL)
        win.attributes("-topmost", True)
        win.geometry("420x320+40+120")
        tk.Label(win, text="тайлинг", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=12, pady=(10, 4))
        for idx, item in enumerate(windows):
            row = tk.Frame(win, bg=PANEL)
            row.pack(fill="x", padx=10, pady=2)
            tk.Label(row, text=item["title"][:40], bg=PANEL, fg=INK,
                     font=("Segoe UI", 9), anchor="w").pack(side="left", fill="x", expand=True)
            for cols in (2, 3, 4):
                tk.Button(row, text=str(cols), width=2, bg=PANEL2, fg=INK,
                          activebackground=ACCENT, relief="flat", bd=0,
                          command=lambda h=item["hwnd"], c=cols: self.tile_window(h, 0, c)).pack(side="right", padx=1)

    def _start_drag(self, event) -> None:
        self._drag = (event.x_root, event.y_root)

    def _on_drag(self, event) -> None:
        if not hasattr(self, "_drag"):
            return
        dx = event.x_root - self._drag[0]
        x = max(0, min(self.winfo_screenwidth() - 200, self.winfo_x() + dx))
        self.geometry(f"+{x}+{self.winfo_y()}")
        self._drag = (event.x_root, event.y_root)

    # ---------- меню

    def toggle_menu(self) -> None:
        if self.menu_open:
            self.close_menu()
            return
        self.menu_open = True
        win = tk.Toplevel(self)
        win.overrideredirect(True)
        win.configure(bg=GLASS)
        win.attributes("-topmost", True)

        width, height = 460, 460
        screen_h = self.winfo_screenheight()
        target_y = screen_h - height - 70
        win.geometry(f"{width}x{height}+12+{screen_h}")
        try:
            win.attributes("-alpha", 0.0)
        except Exception:
            pass
        self._slide(win, width, height, target_y, 0)

        header = tk.Frame(win, bg=GLASS)
        header.pack(fill="x", padx=12, pady=(12, 6))
        tk.Label(header, text="anime shell", bg=GLASS, fg=ACCENT,
                 font=("Segoe UI", 14, "bold")).pack(anchor="w")
        tk.Label(header, text=os.environ.get("USERNAME", ""), bg=GLASS, fg=MUTED,
                 font=("Segoe UI", 9)).pack(anchor="w")

        search = tk.Entry(win, bg=PANEL2, fg=INK, insertbackground=ACCENT,
                          relief="flat", font=("Segoe UI", 10))
        search.pack(fill="x", padx=12, ipady=6)

        body = tk.Frame(win, bg=GLASS)
        body.pack(fill="both", expand=True, padx=12, pady=8)
        listbox = tk.Listbox(body, bg=PANEL2, fg=INK, selectbackground=ACCENT,
                             selectforeground="#1a0713", relief="flat", bd=0,
                             highlightthickness=0, font=("Segoe UI", 9))
        listbox.pack(fill="both", expand=True)

        self._menu_apps = []

        def render(needle: str = "") -> None:
            listbox.delete(0, tk.END)
            self._menu_apps = []
            needle = needle.lower().strip()
            for name, path in self.apps:
                if needle and needle not in name.lower():
                    continue
                listbox.insert(tk.END, "  " + name)
                self._menu_apps.append(path)
            if not self._menu_apps:
                listbox.insert(tk.END, "  ничего не найдено")

        def open_index(_event=None):
            sel = listbox.curselection()
            if sel and sel[0] < len(self._menu_apps):
                launch(self._menu_apps[sel[0]])
                self.close_menu()

        search.bind("<KeyRelease>", lambda _e: render(search.get()))
        listbox.bind("<Double-Button-1>", open_index)
        listbox.bind("<Return>", open_index)
        search.focus_set()

        footer = tk.Frame(win, bg=GLASS)
        footer.pack(fill="x", padx=12, pady=(0, 12))
        for label, cmd in (("заблокировать", "rundll32.exe user32.dll,LockWorkStation"),
                           ("настройки", "ms-settings:"),
                           ("вернуть Windows", None)):
            def action(c=cmd):
                if c is None:
                    self.restore_windows()
                else:
                    launch(c)
                self.close_menu()
            tk.Button(footer, text=label, command=action, bg=PANEL2, fg=INK,
                      activebackground=ACCENT, activeforeground="#1a0713",
                      relief="flat", bd=0, font=("Segoe UI", 9), padx=10,
                      cursor="hand2").pack(side="left", padx=3)

        render()
        self._menu_window = win


    def _slide(self, win, width: int, height: int, target_y: int, frame: int) -> None:
        """Плавный выезд меню снизу, как в GNOME."""
        steps = 10
        if frame > steps or not win.winfo_exists():
            try:
                win.attributes("-alpha", 1.0)
            except Exception:
                pass
            return
        ratio = frame / steps
        eased = 1 - (1 - ratio) ** 3
        y = int(self.winfo_screenheight() + (target_y - self.winfo_screenheight()) * eased)
        try:
            win.geometry(f"{width}x{height}+12+{y}")
            win.attributes("-alpha", round(min(1.0, 0.15 + ratio * 0.85), 2))
        except Exception:
            return
        win.after(18, lambda: self._slide(win, width, height, target_y, frame + 1))

    def close_menu(self) -> None:
        self.menu_open = False
        win = getattr(self, "_menu_window", None)
        if win:
            try:
                win.destroy()
            except Exception:
                pass
            self._menu_window = None

    # ---------- действия

    def back(self) -> None:
        try:
            self.event_generate("<Alt-Left>")
        except Exception:
            pass

    def forward(self) -> None:
        try:
            self.event_generate("<Alt-Right>")
        except Exception:
            pass

    def power_menu(self) -> None:
        menu = tk.Menu(self, tearoff=0, bg=PANEL, fg=INK, activebackground=ACCENT,
                       activeforeground="#1a0713", relief="flat")
        menu.add_command(label="Заблокировать", command=lambda: launch("rundll32.exe user32.dll,LockWorkStation"))
        menu.add_command(label="Диспетчер задач", command=lambda: launch("taskmgr.exe"))
        menu.add_separator()
        menu.add_command(label="Вернуть стандартную оболочку", command=self.restore_windows)
        menu.add_command(label="Перезагрузка", command=lambda: subprocess.Popen("shutdown /r /t 3"))
        menu.add_command(label="Выключение", command=lambda: subprocess.Popen("shutdown /s /t 3"))
        try:
            menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())
        finally:
            menu.grab_release()

    def restore_windows(self) -> None:
        try:
            subprocess.Popen(["explorer.exe"], creationflags=0x08000000)
        except Exception:
            pass
        self.close_menu()
        self.destroy()

    def _clock(self) -> None:
        now = time.localtime()
        self.clock.configure(text=time.strftime("%H:%M", now))
        self.date.configure(text=time.strftime("%d.%m.%Y", now))
        self.after(10000, self._clock)


def main() -> int:
    app = AnimeShell()
    app.protocol("WM_DELETE_WINDOW", app.restore_windows)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
