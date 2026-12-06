#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Установщик GigaChat Agent: копирует приложение, делает ярлыки и запись удаления."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import winreg
from pathlib import Path

import tkinter as tk
from tkinter import messagebox

APP_NAME = "GigaChat Agent"
APP_ID = "GigaChatAgent"
VERSION = "4.3"
PUBLISHER = "MultiTool"

LOCAL = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
DEST = LOCAL / "Programs" / APP_ID
SOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
SOURCE_EXE = SOURCE_DIR / "gigachat-agent-web.exe"

BG = "#150a12"
CARD = "#221018"
INK = "#f7e7f0"
MUTED = "#c79ab4"
ACCENT = "#ff5fa2"


def shortcut_script(target: Path, exe: Path) -> str:
    return (
        "$ws = New-Object -ComObject WScript.Shell\n"
        f"$s = $ws.CreateShortcut('{target}')\n"
        f"$s.TargetPath = '{exe}'\n"
        f"$s.WorkingDirectory = '{exe.parent}'\n"
        f"$s.IconLocation = '{exe},0'\n"
        "$s.Save()\n"
    )


def make_shortcut(path: Path, exe: Path) -> None:
    script = shortcut_script(path, exe)
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def write_uninstaller(exe: Path) -> Path:
    bat = DEST / "uninstall.bat"
    desktop = Path.home() / "Desktop" / f"{APP_NAME}.lnk"
    menu = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / f"{APP_NAME}.lnk"
    content = (
        "@echo off\r\n"
        "timeout /t 2 /nobreak >nul\r\n"
        f'del "{desktop}" >nul 2>&1\r\n'
        f'del "{menu}" >nul 2>&1\r\n'
        'reg delete "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\GigaChatAgent" /f >nul 2>&1\r\n'
        f'rmdir /s /q "{DEST}"\r\n'
    )
    bat.write_text(content, encoding="utf-8")
    return bat


def register_uninstall(bat: Path, exe: Path) -> None:
    key = winreg.CreateKey(
        winreg.HKEY_CURRENT_USER,
        rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_ID}",
    )
    values = {
        "DisplayName": APP_NAME,
        "DisplayVersion": VERSION,
        "Publisher": PUBLISHER,
        "InstallLocation": str(DEST),
        "DisplayIcon": str(exe),
        "UninstallString": f'"{bat}"',
        "NoModify": 1,
        "NoRepair": 1,
    }
    for name, value in values.items():
        kind = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
        winreg.SetValueEx(key, name, 0, kind, value)
    winreg.CloseKey(key)


class Setup(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"Установка {APP_NAME}")
        self.geometry("600x500")
        self.resizable(False, True)
        self.configure(bg=BG)
        self.install_button = None
        self.launch_var = tk.BooleanVar(value=True)
        self._build()

    def _build(self) -> None:
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", padx=30, pady=(28, 6))

        icon = SOURCE_DIR / "assets" / "app.png"
        if icon.exists():
            try:
                self.photo = tk.PhotoImage(file=str(icon)).subsample(2, 2)
                tk.Label(header, image=self.photo, bg=BG).pack(side="left", padx=(0, 16))
            except tk.TclError:
                pass

        titles = tk.Frame(header, bg=BG)
        titles.pack(side="left", anchor="w")
        tk.Label(titles, text=APP_NAME, bg=BG, fg=INK, font=("Segoe UI", 18, "bold")).pack(anchor="w")
        tk.Label(titles, text=f"версия {VERSION} · ИИ-ассистент для Windows 10", bg=BG, fg=MUTED, font=("Segoe UI", 10)).pack(anchor="w")

        tk.Label(
            self,
            text="Установит приложение в профиль пользователя, создаст ярлыки\nна рабочем столе и в меню «Пуск». Права администратора не нужны.",
            bg=BG,
            fg=MUTED,
            justify="left",
            font=("Segoe UI", 10),
        ).pack(anchor="w", padx=30, pady=(14, 4))

        self.path_label = tk.Label(self, text=f"Куда: {DEST}", bg=BG, fg="#9a6d86", font=("Consolas", 9))
        self.path_label.pack(anchor="w", padx=30)

        self.status = tk.Label(self, text="Готов к установке", bg=BG, fg=INK, font=("Segoe UI", 10))
        self.status.pack(anchor="w", padx=30, pady=(18, 6))

        self.progress = tk.Frame(self, bg=CARD, height=8)
        self.progress.pack(fill="x", padx=30)
        self.bar = tk.Frame(self.progress, bg=ACCENT, height=8, width=0)
        self.bar.place(x=0, y=0, relheight=1, width=0)
        self.progress.update_idletasks()
        self.progress_width = self.progress.winfo_width() or 500

        self.launch_box = tk.Checkbutton(
            self,
            text="Запустить после установки",
            variable=self.launch_var,
            bg=BG,
            fg=MUTED,
            activebackground=BG,
            activeforeground=INK,
            selectcolor=CARD,
            font=("Segoe UI", 10),
            bd=0,
            highlightthickness=0,
        )
        self.launch_box.pack(side="bottom", anchor="w", padx=30, pady=(8, 0))

        footer = tk.Frame(self, bg=BG)
        footer.pack(side="bottom", fill="x", padx=30, pady=(10, 22))

        self.install_button = tk.Button(
            footer,
            text="Установить",
            command=self.start,
            bg=ACCENT,
            fg="#1a0713",
            activebackground="#ff8dbd",
            activeforeground="#1a0713",
            relief="flat",
            bd=0,
            font=("Segoe UI", 12, "bold"),
            padx=28,
            pady=10,
            cursor="hand2",
        )
        self.install_button.pack(side="left")

        tk.Button(
            footer,
            text="Папка установки",
            command=lambda: os.startfile(str(DEST)) if DEST.exists() else None,
            bg=CARD,
            fg=INK,
            activebackground="#33202b",
            activeforeground=INK,
            relief="flat",
            bd=0,
            font=("Segoe UI", 10),
            padx=14,
            pady=10,
            cursor="hand2",
        ).pack(side="right")

    def set_progress(self, value: float, text: str) -> None:
        width = max(0, min(1.0, value)) * self.progress.winfo_width()
        self.bar.place(x=0, y=0, relheight=1, width=int(width))
        self.status.configure(text=text)

    def start(self) -> None:
        if not SOURCE_EXE.exists():
            messagebox.showerror(APP_NAME, "В установщике нет файла приложения.")
            return
        if self.install_button:
            self.install_button.configure(state="disabled", text="Устанавливаю…")
        threading.Thread(target=self.install, daemon=True).start()

    def install(self) -> None:
        try:
            self.after(0, self.set_progress, 0.1, "Создаю папку…")
            DEST.mkdir(parents=True, exist_ok=True)

            self.after(0, self.set_progress, 0.3, "Копирую приложение…")
            target = DEST / SOURCE_EXE.name
            shutil.copy2(SOURCE_EXE, target)

            self.after(0, self.set_progress, 0.6, "Делаю ярлыки…")
            make_shortcut(Path.home() / "Desktop" / f"{APP_NAME}.lnk", target)
            menu_dir = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            menu_dir.mkdir(parents=True, exist_ok=True)
            make_shortcut(menu_dir / f"{APP_NAME}.lnk", target)

            self.after(0, self.set_progress, 0.85, "Регистрирую удаление…")
            bat = write_uninstaller(target)
            register_uninstall(bat, target)

            self.after(0, self.set_progress, 1.0, "Готово — установлено")
            self.after(0, self.finish, target)
        except Exception as exc:  # noqa: BLE001
            self.after(0, lambda: messagebox.showerror(APP_NAME, f"Ошибка установки:\n{exc}"))
            self.after(0, lambda: self.install_button.configure(state="normal", text="Установить"))

    def finish(self, target: Path) -> None:
        if self.install_button:
            self.install_button.configure(text="Установлено", state="disabled")
        if self.launch_var.get():
            try:
                os.startfile(str(target))
            except OSError:
                pass
        messagebox.showinfo(APP_NAME, "Готово. Ярлык на рабочем столе и в меню «Пуск».")


if __name__ == "__main__":
    Setup().mainloop()
