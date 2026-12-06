#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Панель запуска AnimeShell: протестировать, заменить оболочку, вернуть Windows."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

BG = "#140710"
PANEL = "#24101d"
PANEL2 = "#301526"
INK = "#f9eaf3"
MUTED = "#c79ab4"
ACCENT = "#ff5fa2"
ACCENT2 = "#b45cff"

HERE = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
SHELL_EXE = HERE / "AnimeShell.exe"
STATE = HERE / "shell-state.json"
WINLOGON = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon"


def run_elevated(command: str) -> None:
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        creationflags=0x08000000,
    )


def read_shell() -> str:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, WINLOGON) as key:
            value, _ = winreg.QueryValueEx(key, "Shell")
            return value
    except OSError:
        return "explorer.exe"


def set_shell(value: str) -> bool:
    """Меняет оболочку Winlogon с правами администратора."""
    command = (
        f"Set-ItemProperty -Path 'HKLM:\\{WINLOGON}' -Name Shell -Value '{value}' -Force; "
        f"'текущая оболочка: ' + (Get-ItemProperty 'HKLM:\\{WINLOGON}').Shell"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile','-Command',\"{command}\" -Wait"],
        creationflags=0x08000000,
    )
    return result.returncode == 0


class Launcher(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("AnimeShell — установка оболочки")
        self.geometry("560x420")
        self.configure(bg=BG)
        self.resizable(False, False)
        self._build()

    def card(self, text: str, sub: str) -> tk.Frame:
        frame = tk.Frame(self, bg=PANEL, highlightthickness=1,
                         highlightbackground="#3a1a30")
        frame.pack(fill="x", padx=22, pady=6)
        tk.Label(frame, text=text, bg=PANEL, fg=ACCENT, font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=14, pady=(10, 0))
        tk.Label(frame, text=sub, bg=PANEL, fg=MUTED, font=("Segoe UI", 9), wraplength=470, justify="left").pack(anchor="w", padx=14, pady=(2, 8))
        return frame

    def button(self, parent, text: str, command, primary: bool = False) -> tk.Button:
        btn = tk.Button(
            parent, text=text, command=command,
            bg=ACCENT if primary else PANEL2, fg="#1a0713" if primary else INK,
            activebackground="#ff8dbd" if primary else ACCENT,
            activeforeground="#1a0713", relief="flat", bd=0,
            font=("Segoe UI", 10, "bold"), padx=14, pady=8, cursor="hand2",
        )
        btn.pack(side="left", padx=(0, 8))
        return btn

    def _build(self) -> None:
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", padx=22, pady=(18, 4))
        tk.Label(header, text="AnimeShell", bg=BG, fg=INK, font=("Segoe UI", 20, "bold")).pack(anchor="w")
        tk.Label(header, text="своя оболочка Windows: панель задач, меню и аниме-оформление",
                 bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")

        test = self.card("1. Протестить", "Запускает оболочку поверх Windows. Explorer и панель задач остаются — можно посмотреть и закрыть.")
        self.button(test, "Протестить", self.test, primary=True)

        install = self.card("2. Заменить оболочку", "Прописывает AnimeShell в Winlogon вместо explorer.exe. Старое значение сохраняется — вернуть можно кнопкой ниже.")
        self.button(install, "Заменить", self.install)

        restore = self.card("3. Вернуть Windows", "Возвращает explorer.exe и запускает стандартную оболочку.")
        self.button(restore, "Вернуть Windows", self.restore)

        advanced = self.card("4. Заменить explorer.exe файлом", "Агрессивно: переименовывает C:\\Windows\\explorer.exe в explorer_backup.exe и кладёт наш. Требует прав и может не сработать из-за защиты системы.")
        self.button(advanced, "Заменить файл", self.swap_file)

        self.status = tk.Label(self, text=f"сейчас оболочка: {read_shell()}", bg=BG, fg=MUTED, font=("Consolas", 9))
        self.status.pack(anchor="w", padx=22, pady=(8, 0))

    def _shell_path(self) -> Path:
        if SHELL_EXE.exists():
            return SHELL_EXE
        bundled = Path(getattr(sys, "_MEIPASS", HERE)) / "AnimeShell.exe"
        if bundled.exists():
            try:
                import shutil as _sh

                _sh.copy2(bundled, SHELL_EXE)
                return SHELL_EXE
            except Exception:
                return bundled
        alt = HERE / "AnimeShell" / "AnimeShell.exe"
        return alt if alt.exists() else SHELL_EXE

    def test(self) -> None:
        exe = self._shell_path()
        if not exe.exists():
            messagebox.showerror("AnimeShell", "Не найден AnimeShell.exe рядом с этой панелью.")
            return
        subprocess.Popen([str(exe)])

    def install(self) -> None:
        exe = self._shell_path()
        if not exe.exists():
            messagebox.showerror("AnimeShell", "Не найден AnimeShell.exe.")
            return
        current = read_shell()
        try:
            STATE.write_text(json.dumps({"previous_shell": current}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        if set_shell(str(exe)):
            self.status.configure(text=f"оболочка заменена. Перезагрузись. Вернуть: {current}")
            messagebox.showinfo("AnimeShell", f"Готово.\n\nОболочка: {exe}\nВернуть можно кнопкой «Вернуть Windows».\n\nПерезагрузи компьютер.")
        else:
            self.status.configure(text="не удалось изменить оболочку (нужен администратор)")

    def restore(self) -> None:
        previous = "explorer.exe"
        try:
            data = json.loads(STATE.read_text(encoding="utf-8"))
            previous = data.get("previous_shell") or "explorer.exe"
        except Exception:
            pass
        if set_shell("explorer.exe"):
            subprocess.Popen(["explorer.exe"], creationflags=0x08000000)
            self.status.configure(text="возвращено: explorer.exe")
            messagebox.showinfo("AnimeShell", "Стандартная оболочка возвращена.")
        else:
            self.status.configure(text=f"не удалось вернуть (сохранено: {previous})")

    def swap_file(self) -> None:
        exe = self._shell_path()
        if not exe.exists():
            messagebox.showerror("AnimeShell", "Не найден AnimeShell.exe.")
            return
        if not messagebox.askyesno(
            "Опасно",
            "Это переименует системный explorer.exe и подменит его.\n"
            "Если что-то пойдёт не так, панель задач исчезнет до восстановления.\n\nПродолжить?",
        ):
            return
        cmd = (
            f"$sys = Join-Path $env:WINDIR 'explorer.exe'; "
            f"$bak = Join-Path $env:WINDIR 'explorer_backup.exe'; "
            f"if (-not (Test-Path $bak)) {{ Copy-Item $sys $bak -Force }}; "
            f"Copy-Item '{exe}' $sys -Force; "
            "'explorer.exe заменён, перезагрузись'"
        )
        escaped = cmd.replace('"', '`"')
        subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile','-Command',\"{escaped}\" -Wait"],
            creationflags=0x08000000,
        )
        self.status.configure(text="файл explorer.exe заменён (если сработало). Перезагрузись.")


def main() -> int:
    Launcher().mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
