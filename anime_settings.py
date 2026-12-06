#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Настройки AnimeShell: акцент, прозрачность/стекло, панель, анимации."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, messagebox

BG = "#140710"
PANEL = "#24101d"
PANEL2 = "#301526"
INK = "#f9eaf3"
MUTED = "#c79ab4"
ACCENT = "#ff5fa2"

CONFIG = Path(os.environ.get("APPDATA", str(Path.home()))) / "AnimeShell" / "config.json"
DEFAULTS = {
    "accent": "#ff5fa2",
    "accent2": "#b45cff",
    "opacity": 0.92,
    "blur": True,
    "height": 58,
    "icons": True,
    "animations": True,
}


def load() -> dict:
    data = dict(DEFAULTS)
    try:
        if CONFIG.exists():
            data.update(json.loads(CONFIG.read_text(encoding="utf-8")))
    except Exception:
        pass
    return data


def save(data: dict) -> None:
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


class Settings(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Настройки AnimeShell")
        self.geometry("540x620")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.data = load()
        self._build()

    def _label(self, parent, text: str) -> None:
        tk.Label(parent, text=text, bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", padx=14, pady=(10, 2))

    def _slider(self, parent, key: str, lo: float, hi: float, step: float = 0.01) -> None:
        var = tk.DoubleVar(value=float(self.data.get(key, lo)))
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", padx=14)
        tk.Scale(row, from_=lo, to=hi, resolution=step, orient="horizontal",
                 variable=var, bg=PANEL, fg=INK, troughcolor=PANEL2, highlightthickness=0,
                 activebackground=ACCENT, showvalue=True, length=380).pack(side="left")

        def apply(_=None):
            self.data[key] = round(var.get(), 2) if step < 1 else int(var.get())
        var.trace_add("write", apply)

    def _check(self, parent, key: str, text: str) -> None:
        var = tk.BooleanVar(value=bool(self.data.get(key, True)))
        tk.Checkbutton(parent, text=text, variable=var, bg=PANEL, fg=INK,
                       selectcolor=PANEL2, activebackground=PANEL,
                       activeforeground=ACCENT, font=("Segoe UI", 9),
                       command=lambda: self.data.__setitem__(key, bool(var.get()))).pack(anchor="w", padx=14, pady=2)

    def _color_row(self, parent, key: str, title: str) -> None:
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", padx=14, pady=4)
        swatch = tk.Label(row, text="  ", bg=self.data.get(key, ACCENT), width=4, relief="flat")
        swatch.pack(side="left", padx=(0, 10))
        tk.Label(row, text=title, bg=PANEL, fg=INK, font=("Segoe UI", 9)).pack(side="left")

        def pick():
            color = colorchooser.askcolor(color=self.data.get(key), parent=self)[1]
            if color:
                self.data[key] = color
                swatch.configure(bg=color)
        tk.Button(row, text="выбрать", command=pick, bg=PANEL2, fg=INK,
                  activebackground=ACCENT, activeforeground="#1a0713",
                  relief="flat", bd=0, font=("Segoe UI", 8), padx=10).pack(side="right")

    def _build(self) -> None:
        tk.Label(self, text="Настройки оболочки", bg=BG, fg=INK,
                 font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=20, pady=(16, 2))
        tk.Label(self, text="Применяются к AnimeShell после перезапуска",
                 bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", padx=20)

        body = tk.Frame(self, bg=PANEL, highlightthickness=1, highlightbackground="#3a1a30")
        body.pack(fill="both", expand=True, padx=20, pady=12)

        self._label(body, "акцент оболочки")
        self._color_row(body, "accent", "основной цвет")
        self._color_row(body, "accent2", "второй цвет")

        self._label(body, "прозрачность панели")
        self._slider(body, "opacity", 0.6, 1.0, 0.01)

        self._label(body, "высота панели")
        self._slider(body, "height", 44, 80, 1)

        self._label(body, "эффекты")
        self._check(body, "blur", "стекло (acrylic blur) — как на сайте")
        self._check(body, "animations", "анимации меню (выезд и затухание)")
        self._check(body, "icons", "показывать иконки программ")

        buttons = tk.Frame(self, bg=BG)
        buttons.pack(fill="x", padx=20, pady=(0, 16))
        for text, cmd, primary in (
            ("сохранить", self.save_config, True),
            ("протестить", self.test, False),
            ("сбросить", self.reset, False),
        ):
            tk.Button(buttons, text=text, command=cmd,
                      bg=ACCENT if primary else PANEL2, fg="#1a0713" if primary else INK,
                      activebackground="#ff8dbd" if primary else ACCENT,
                      activeforeground="#1a0713", relief="flat", bd=0,
                      font=("Segoe UI", 10, "bold"), padx=16, pady=8,
                      cursor="hand2").pack(side="left", padx=(0, 8))

        self.status = tk.Label(self, text=f"конфиг: {CONFIG}", bg=BG, fg=MUTED, font=("Consolas", 8))
        self.status.pack(anchor="w", padx=20, pady=(0, 10))

    def save_config(self) -> None:
        save(self.data)
        self.status.configure(text="сохранено · перезапусти оболочку")

    def test(self) -> None:
        save(self.data)
        exe = Path(sys.executable).parent / "AnimeShell.exe"
        if not exe.exists():
            exe = Path(__file__).resolve().parent / "AnimeShell.exe"
        if exe.exists():
            subprocess.Popen([str(exe)])
        else:
            messagebox.showwarning("AnimeShell", "AnimeShell.exe не найден рядом с настройками")

    def reset(self) -> None:
        self.data = dict(DEFAULTS)
        save(self.data)
        messagebox.showinfo("AnimeShell", "Настройки сброшены. Перезапусти окно настроек.")


def main() -> int:
    Settings().mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
