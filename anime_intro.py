#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Первое знакомство с AnimeShell: полноэкранные картинки, инструкция, 30 секунд без выхода."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageTk

BG = "#140710"
INK = "#f9eaf3"
MUTED = "#c79ab4"
ACCENT = "#ff5fa2"
ACCENT2 = "#b45cff"

DESK = Path.home() / "Desktop"
IMAGES_DIR = DESK / "картинки о канцепте"
BUNDLED_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "shell_ui" / "concept"
AUDIO_NAME = "обучение.mp3"
STATE = Path(os.environ.get("APPDATA", str(Path.home()))) / "AnimeShell" / "intro.json"
SECONDS = int(os.environ.get("INTRO_SECONDS", "60"))

USER32 = ctypes.windll.user32
KERNEL32 = ctypes.windll.kernel32


class TaskManager(tk.Toplevel):
    """Свой диспетчер задач в аниме-стиле."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master)
        self.title("Anime Task Manager")
        self.geometry("760x520")
        self.configure(bg=BG)
        self.attributes("-topmost", True)

        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=14, pady=(12, 6))
        tk.Label(top, text="процессы", bg=BG, fg=ACCENT,
                 font=("Segoe UI", 15, "bold")).pack(side="left")
        tk.Button(top, text="обновить", command=self.refresh, bg="#2b1224", fg=INK,
                  relief="flat", bd=0, font=("Segoe UI", 9), padx=12, pady=6,
                  activebackground=ACCENT, cursor="hand2").pack(side="right")
        tk.Button(top, text="завершить", command=self.kill_selected, bg="#3a1a30", fg=INK,
                  relief="flat", bd=0, font=("Segoe UI", 9), padx=12, pady=6,
                  activebackground="#ff5f5f", cursor="hand2").pack(side="right", padx=6)

        columns = ("name", "pid", "mem")
        self.tree = ttk.Treeview(self, columns=columns, show="headings")
        self.tree.heading("name", text="имя")
        self.tree.heading("pid", text="PID")
        self.tree.heading("mem", text="память")
        self.tree.column("name", width=420)
        self.tree.column("pid", width=100, anchor="e")
        self.tree.column("mem", width=120, anchor="e")
        self.tree.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        self.tree.tag_configure("heavy", foreground=ACCENT)
        self.refresh()

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        try:
            out = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, encoding="cp866", errors="replace",
                creationflags=0x08000000,
            ).stdout
        except Exception:
            return
        for line in out.splitlines():
            parts = [p.strip('"') for p in line.split('","')]
            if len(parts) < 5:
                continue
            name, pid, mem = parts[0], parts[1], parts[4]
            try:
                mb = int(mem.replace(" ", "").replace("КБ", "").replace("K", "")) // 1024
            except ValueError:
                mb = 0
            tag = ("heavy",) if mb > 300 else ()
            self.tree.insert("", "end", values=(name, pid, f"{mb} МБ"), tags=tag)

    def kill_selected(self) -> None:
        for item in self.tree.selection():
            pid = self.tree.item(item, "values")[1]
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], creationflags=0x08000000,
                           capture_output=True)
        self.refresh()


class Intro(tk.Tk):
    def __init__(self, seconds: int = 30) -> None:
        super().__init__()
        self.seconds = seconds
        self.left = seconds
        self.images: list[Image.Image] = []
        self.idx = 0
        self.hook = None
        self.proc = None

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=BG)
        self.geometry(f"{self.winfo_screenwidth()}x{self.winfo_screenheight()}+0+0")
        self.protocol("WM_DELETE_WINDOW", lambda: None)
        self.bind("<Alt-F4>", lambda e: "break")
        self.bind("<Control-Shift-Escape>", lambda e: self.open_taskmgr())
        self._load_images()
        self._build()
        self._play_audio()
        self._hook_keyboard()
        self._watch_taskmgr()
        self.after(1000, self._tick)
        self.after(120, self._next_image)

    # ---------- картинки

    def _load_images(self) -> None:
        files: list[Path] = []
        sources = [IMAGES_DIR, BUNDLED_DIR]
        for folder in sources:
            if folder.exists():
                files = sorted([p for p in folder.iterdir()
                                if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")])
                if files:
                    break
        width, height = self.winfo_screenwidth(), self.winfo_screenheight()
        for path in files:
            try:
                image = Image.open(path).convert("RGB")
                ratio = max(width / image.width, height / image.height)
                image = image.resize((int(image.width * ratio), int(image.height * ratio)))
                left = (image.width - width) // 2
                top_ = (image.height - height) // 2
                self.images.append(image.crop((left, top_, left + width, top_ + height)))
            except Exception:
                continue
        if not self.images:
            self.images.append(Image.new("RGB", (width, height), "#1b0c17"))

    def _next_image(self) -> None:
        try:
            photo = ImageTk.PhotoImage(self.images[self.idx % len(self.images)])
            self.bg.configure(image=photo)
            self.bg.image = photo
            self.idx += 1
        except Exception:
            pass
        self.after(5000, self._next_image)

    # ---------- интерфейс

    def _build(self) -> None:
        self.bg = tk.Label(self, bg=BG)
        self.bg.place(relwidth=1, relheight=1)

        overlay = tk.Frame(self, bg="#140710")
        overlay.place(relx=0.5, rely=0.5, anchor="center", width=760)
        overlay.configure(highlightthickness=1, highlightbackground="#ff5fa2")

        tk.Label(overlay, text="anime shell", bg="#140710", fg=ACCENT,
                 font=("Segoe UI", 26, "bold")).pack(pady=(22, 4))
        tk.Label(overlay, text="первое знакомство · инструкция", bg="#140710", fg=MUTED,
                 font=("Segoe UI", 10)).pack(pady=(0, 14))

        text = (
            "• меню — кнопка ⦿ слева на панели: поиск программ, блокировка, перезапуск оболочки, ПК и выключение;\n"
            "• тайлинг — кнопка ▦ раскладывает окна на 2, 3 или 4 колонки;\n"
            "• проводник, браузер, Steam и диспетчер — быстрые кнопки рядом;\n"
            "• диспетчер задач — Ctrl+Shift+Esc открывает свой, системный на время скрыт;\n"
            "• вернуть Windows — ярлык «Вернуть Windows.bat» на рабочем столе."
        )
        tk.Label(overlay, text=text, bg="#140710", fg=INK, justify="left",
                 font=("Segoe UI", 11), wraplength=700).pack(padx=26, anchor="w")

        self.counter = tk.Label(self, text="", bg="#140710", fg=ACCENT2,
                                font=("Segoe UI", 13, "bold"))
        self.counter.place(x=36, rely=1.0, anchor="sw", y=-34)

        self.continue_btn = tk.Button(
            self, text="продолжить", command=self.finish,
            state="disabled", bg="#2b1224", fg=MUTED, relief="flat", bd=0,
            font=("Segoe UI", 12, "bold"), padx=34, pady=14, cursor="hand2",
        )
        self.continue_btn.place(x=34, rely=1.0, anchor="sw", y=-74)
        self._update_counter()

    def _update_counter(self) -> None:
        self.counter.configure(text=f"доступно через {self.left} с" if self.left else "готово")

    def _tick(self) -> None:
        self.left -= 1
        if self.left <= 0:
            self.left = 0
            self._update_counter()
            self.continue_btn.configure(state="normal", bg=ACCENT, fg="#1a0713")
            self.after(1500, self.finish)
            return
        self._update_counter()
        self.after(1000, self._tick)

    # ---------- блокировки

    def _hook_keyboard(self) -> None:
        try:
            WH_KEYBOARD_LL = 13
            WM_KEYDOWN = 0x0100
            WM_SYSKEYDOWN = 0x0104
            VK_F4, VK_ESCAPE = 0x73, 0x1B

            class KBDLLHOOKSTRUCT(ctypes.Structure):
                _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                            ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                            ("dwExtraInfo", ctypes.c_void_p)]

            def callback(n_code, w_param, l_param):
                if n_code == 0 and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    alt = USER32.GetAsyncKeyState(0x12) & 0x8000
                    ctrl = USER32.GetAsyncKeyState(0x11) & 0x8000
                    shift = USER32.GetAsyncKeyState(0x10) & 0x8000
                    if info.vkCode == VK_F4 and alt:
                        return 1
                    if info.vkCode == VK_ESCAPE and ctrl and shift:
                        self.after(0, self.open_taskmgr)
                        return 1
                return USER32.CallNextHookEx(0, n_code, w_param, l_param)

            self._proc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)(callback)
            self.hook = USER32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, 0, 0)
        except Exception:
            self.hook = None


    def _play_audio(self) -> None:
        """Красивый голос рассказывает про оболочку — на всех аудиоустройствах ПК."""
        try:
            path = None
            for folder in (IMAGES_DIR, BUNDLED_DIR):
                candidate = folder / AUDIO_NAME
                if candidate.exists():
                    path = candidate
                    break
            if not path:
                return
            winmm = ctypes.windll.winmm
            self._winmm = winmm
            self._aliases = []

            # устройство по умолчанию
            winmm.mciSendStringW(f'open "{path}" type mpegvideo alias introsnd', None, 0, 0)
            winmm.mciSendStringW("setaudio introsnd volume to 850", None, 0, 0)
            winmm.mciSendStringW("play introsnd", None, 0, 0)
            self._aliases.append("introsnd")

            # остальные устройства вывода — через WMI/PowerShell
            for index in range(1, 9):
                alias = f"introsnd{index}"
                command = (
                    f'open "{path}" type mpegvideo alias {alias} '
                    f'notify device {index}'
                )
                winmm.mciSendStringW(command, None, 0, 0)
                winmm.mciSendStringW(f"setaudio {alias} volume to 850", None, 0, 0)
                result = winmm.mciSendStringW(f"play {alias}", None, 0, 0)
                if result == 0:
                    self._aliases.append(alias)
        except Exception:
            self._winmm = None

    def _stop_audio(self) -> None:
        try:
            winmm = getattr(self, "_winmm", None)
            if winmm:
                for alias in getattr(self, "_aliases", ["introsnd"]):
                    winmm.mciSendStringW(f"stop {alias}", None, 0, 0)
                    winmm.mciSendStringW(f"close {alias}", None, 0, 0)
        except Exception:
            pass

    def _unhook(self) -> None:
        try:
            if self.hook:
                USER32.UnhookWindowsHookEx(self.hook)
        except Exception:
            pass

    def _watch_taskmgr(self) -> None:
        def loop() -> None:
            while True:
                try:
                    out = subprocess.run(
                        ["tasklist", "/FI", "IMAGENAME eq taskmgr.exe", "/NH"],
                        capture_output=True, text=True, encoding="cp866", errors="replace",
                        creationflags=0x08000000,
                    ).stdout
                    if "taskmgr.exe" in out.lower():
                        subprocess.run(["taskkill", "/IM", "taskmgr.exe", "/F"],
                                       creationflags=0x08000000, capture_output=True)
                except Exception:
                    pass
                time.sleep(1)

        threading.Thread(target=loop, daemon=True).start()

    def open_taskmgr(self) -> None:
        try:
            TaskManager(self)
        except Exception:
            pass

    # ---------- завершение

    def finish(self) -> None:
        self._stop_audio()
        self._unhook()
        try:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps({"shown": True, "at": time.time()}, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass


def should_show() -> bool:
    if "--intro" in sys.argv:
        return True
    try:
        if STATE.exists():
            data = json.loads(STATE.read_text(encoding="utf-8"))
            return not data.get("shown")
    except Exception:
        pass
    return True


def main() -> int:
    if not should_show():
        return 0
    Intro(SECONDS).mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
