#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Anime Explorer — кастомный проводник в аниме-стиле (замена не системному explorer.exe, а отдельное приложение)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

BG = "#160812"
PANEL = "#24101d"
PANEL2 = "#2e1426"
INK = "#f8e9f2"
MUTED = "#c79ab4"
ACCENT = "#ff5fa2"
ACCENT2 = "#b45cff"


def human(size: int) -> str:
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if size < 1024 or unit == "ТБ":
            return f"{size:.0f} {unit}" if unit == "Б" else f"{size:.1f} {unit}"
        size /= 1024
    return str(size)


class AnimeExplorer(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Anime Explorer")
        self.geometry("1080x680")
        self.minsize(820, 520)
        self.configure(bg=BG)
        self.history: list[Path] = []
        self.pos = -1
        self.current = Path.home()
        self.filter = ""

        self._style()
        self._build()
        self.navigate(Path.home())

    # ---------- оформление

    def _style(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=INK,
                        rowheight=26, borderwidth=0, font=("Segoe UI", 10))
        style.configure("Treeview.Heading", background=PANEL2, foreground=MUTED,
                        relief="flat", font=("Segoe UI", 9, "bold"))
        style.map("Treeview", background=[("selected", ACCENT)], foreground=[("selected", "#1a0713")])
        style.configure("TScrollbar", background=PANEL2, troughcolor=BG, bordercolor=BG, arrowcolor=MUTED)

    def _button(self, parent, text: str, command, width: int = 3) -> tk.Button:
        btn = tk.Button(parent, text=text, command=command, bg=PANEL2, fg=INK,
                        activebackground=ACCENT, activeforeground="#1a0713",
                        relief="flat", bd=0, width=width, cursor="hand2",
                        font=("Segoe UI", 10, "bold"))
        btn.pack(side="left", padx=3, pady=4)
        return btn

    def _build(self) -> None:
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=10, pady=(10, 4))

        self._button(top, "◀", self.back)
        self._button(top, "▶", self.forward)
        self._button(top, "▲", self.up)

        self.path_var = tk.StringVar(value=str(self.current))
        entry = tk.Entry(top, textvariable=self.path_var, bg=PANEL, fg=INK,
                         insertbackground=ACCENT, relief="flat", font=("Consolas", 10))
        entry.pack(side="left", fill="x", expand=True, padx=8, ipady=6)
        entry.bind("<Return>", lambda _e: self.navigate(Path(self.path_var.get())))

        self._button(top, "⟳", lambda: self.navigate(self.current), width=3)
        self._button(top, "＋", self.new_folder, width=3)

        search_row = tk.Frame(self, bg=BG)
        search_row.pack(fill="x", padx=10, pady=(0, 6))
        tk.Label(search_row, text="поиск:", bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh())
        search = tk.Entry(search_row, textvariable=self.search_var, bg=PANEL, fg=INK,
                          insertbackground=ACCENT, relief="flat", font=("Segoe UI", 10))
        search.pack(side="left", fill="x", expand=True, padx=8, ipady=4)

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=10)

        side = tk.Frame(body, bg=PANEL, width=210)
        side.pack(side="left", fill="y", padx=(0, 8))
        side.pack_propagate(False)
        tk.Label(side, text="МЕСТА", bg=PANEL, fg=MUTED, font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=12, pady=(12, 6))
        for label, path in self.places():
            btn = tk.Button(side, text=label, anchor="w", bg=PANEL, fg=INK, activebackground=PANEL2,
                            activeforeground=ACCENT, relief="flat", bd=0, cursor="hand2",
                            font=("Segoe UI", 10), padx=12, pady=5,
                            command=lambda p=path: self.navigate(p))
            btn.pack(fill="x")

        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True)

        columns = ("name", "size", "modified")
        self.tree = ttk.Treeview(right, columns=columns, show="headings", selectmode="extended")
        self.tree.heading("name", text="Имя")
        self.tree.heading("size", text="Размер")
        self.tree.heading("modified", text="Изменён")
        self.tree.column("name", width=520, anchor="w")
        self.tree.column("size", width=110, anchor="e")
        self.tree.column("modified", width=160, anchor="w")
        scroll = ttk.Scrollbar(right, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.tree.tag_configure("dir", foreground=ACCENT)
        self.tree.bind("<Double-1>", self.open_selected)
        self.tree.bind("<Return>", self.open_selected)
        self.tree.bind("<Button-3>", self.context_menu)

        self.menu = tk.Menu(self, tearoff=0, bg=PANEL, fg=INK, activebackground=ACCENT,
                            activeforeground="#1a0713", relief="flat")
        self.menu.add_command(label="Открыть", command=self.open_selected)
        self.menu.add_command(label="Открыть с программой по умолчанию", command=self.open_default)
        self.menu.add_separator()
        self.menu.add_command(label="Переименовать", command=self.rename_selected)
        self.menu.add_command(label="Копировать путь", command=self.copy_path)
        self.menu.add_separator()
        self.menu.add_command(label="Удалить…", command=self.delete_selected)

        status = tk.Frame(self, bg=BG)
        status.pack(fill="x", padx=12, pady=(4, 8))
        self.status = tk.Label(status, text="", bg=BG, fg=MUTED, anchor="w", font=("Segoe UI", 9))
        self.status.pack(fill="x")

    def places(self):
        home = Path.home()
        items = [("Рабочий стол", home / "Desktop"), ("Загрузки", home / "Downloads"),
                 ("Документы", home / "Documents"), ("Музыка", home / "Music"),
                 ("Картинки", home / "Pictures"), ("Видео", home / "Videos"), ("Домашняя", home)]
        return [(name, path) for name, path in items if path.exists()]

    # ---------- навигация

    def navigate(self, path: Path) -> None:
        try:
            path = Path(path).expanduser().resolve()
            if not path.is_dir():
                messagebox.showerror("Anime Explorer", f"Не папка: {path}")
                return
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Anime Explorer", f"Не открыть: {exc}")
            return
        if self.pos < len(self.history) - 1:
            self.history = self.history[: self.pos + 1]
        self.history.append(path)
        self.pos = len(self.history) - 1
        self.current = path
        self.path_var.set(str(path))
        self.refresh()

    def back(self) -> None:
        if self.pos > 0:
            self.pos -= 1
            self.current = self.history[self.pos]
            self.path_var.set(str(self.current))
            self.refresh()

    def forward(self) -> None:
        if self.pos < len(self.history) - 1:
            self.pos += 1
            self.current = self.history[self.pos]
            self.path_var.set(str(self.current))
            self.refresh()

    def up(self) -> None:
        if self.current.parent != self.current:
            self.navigate(self.current.parent)

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        needle = self.search_var.get().strip().lower() if hasattr(self, "search_var") else ""
        try:
            entries = sorted(self.current.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError as exc:
            self.status.configure(text=f"Ошибка: {exc}")
            return
        count = 0
        for entry in entries:
            if needle and needle not in entry.name.lower():
                continue
            try:
                size = "—" if entry.is_dir() else human(entry.stat().st_size)
                modified = time.strftime("%d.%m.%Y %H:%M", time.localtime(entry.stat().st_mtime))
            except OSError:
                size, modified = "—", "—"
            tag = "dir" if entry.is_dir() else "file"
            self.tree.insert("", "end", iid=str(entry), values=(entry.name, size, modified), tags=(tag,))
            count += 1
        self.status.configure(text=f"{self.current}  ·  элементов: {count}")

    # ---------- действия

    def selected_path(self) -> Path | None:
        selection = self.tree.selection()
        if not selection:
            return None
        return Path(selection[0])

    def open_selected(self, _event=None) -> None:
        path = self.selected_path()
        if not path:
            return
        if path.is_dir():
            self.navigate(path)
        else:
            self.open_default()

    def open_default(self) -> None:
        path = self.selected_path()
        if not path:
            return
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except OSError as exc:
            messagebox.showerror("Anime Explorer", f"Не открыть: {exc}")

    def copy_path(self) -> None:
        path = self.selected_path()
        if not path:
            return
        self.clipboard_clear()
        self.clipboard_append(str(path))
        self.status.configure(text=f"путь скопирован: {path}")

    def rename_selected(self) -> None:
        path = self.selected_path()
        if not path:
            return
        new_name = simpledialog.askstring("Переименовать", "Новое имя:", initialvalue=path.name, parent=self)
        if not new_name:
            return
        try:
            path.rename(path.with_name(new_name))
            self.refresh()
        except OSError as exc:
            messagebox.showerror("Anime Explorer", f"Не переименовать: {exc}")

    def new_folder(self) -> None:
        name = simpledialog.askstring("Новая папка", "Имя папки:", parent=self)
        if not name:
            return
        try:
            (self.current / name).mkdir()
            self.refresh()
        except OSError as exc:
            messagebox.showerror("Anime Explorer", f"Не создать: {exc}")

    def delete_selected(self) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        if not messagebox.askyesno("Удалить", f"Удалить {len(selection)} объект(ов) безвозвратно?"):
            return
        for item in selection:
            path = Path(item)
            try:
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            except OSError as exc:
                messagebox.showerror("Anime Explorer", f"{path.name}: {exc}")
        self.refresh()

    def context_menu(self, event) -> None:
        row = self.tree.identify_row(event.y)
        if row and row not in self.tree.selection():
            self.tree.selection_set(row)
        self.menu.tk_popup(event.x_root, event.y_root)


def main() -> int:
    app = AnimeExplorer()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
