"""werz_drive client — приложение для ПК: вход, загрузка файлов на сервер, скачивание, удаление.

Запуск:  werz_drive.exe
Сервер задаётся галочкой «Свой сервер» или переменной WERZ_SERVER.
"""
import base64
import json
import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from urllib import error, parse, request
import http.cookiejar

APP = "werz_drive"
DEFAULT_SERVER = os.getenv("WERZ_SERVER", "http://127.0.0.1:7860").rstrip("/")
BG = "#0c0a12"
CARD = "#16131f"
ACC = "#8f7bff"
ACC2 = "#4ab8ff"
TXT = "#f2eef5"
DIM = "#a89fb8"


class Api:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = request.build_opener(request.HTTPCookieProcessor(self.jar), NoRedirect())
        self.base = DEFAULT_SERVER
        self.user = None

    def _url(self, path):
        return self.base + path

    def _open(self, path, data=None, headers=None, timeout=120):
        req = request.Request(self._url(path), data=data, headers=headers or {})
        try:
            resp = self.opener.open(req, timeout=timeout)
            return resp.getcode(), resp.read()
        except error.HTTPError as e:
            return e.code, e.read()

    def login(self, login, password):
        body = parse.urlencode({"login": login, "password": password}).encode()
        code, data = self._open("/login", body, {"Content-Type": "application/x-www-form-urlencoded"})
        if code in (302, 303):
            self.user = login
            return True, ""
        return False, extract_error(data) or f"HTTP {code}"

    def register(self, login, password, password2):
        body = parse.urlencode({"login": login, "password": password, "password2": password2}).encode()
        code, data = self._open("/register", body, {"Content-Type": "application/x-www-form-urlencoded"})
        if code in (302, 303):
            self.user = login
            return True, ""
        return False, extract_error(data) or f"HTTP {code}"

    def quota(self):
        code, data = self._open("/api/state")
        if code != 200:
            return None
        return json.loads(data.decode("utf-8"))

    def upload(self, paths, on_file=None):
        result = {"ok": [], "err": []}
        for path in paths:
            name = os.path.basename(path)
            try:
                size = os.path.getsize(path)
                boundary = "----werz" + base64.b16encode(os.urandom(8)).decode()
                head = (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
                    f"Content-Type: application/octet-stream\r\n\r\n"
                ).encode("utf-8")
                tail = f"\r\n--{boundary}--\r\n".encode()
                with open(path, "rb") as f:
                    chunk = f.read(size)
                body = head + chunk + tail
                code, data = self._open(
                    "/upload",
                    body,
                    {"Content-Type": f"multipart/form-data; boundary={boundary}"},
                    timeout=3600,
                )
                if code in (302, 303, 200):
                    result["ok"].append(name)
                    if on_file:
                        on_file(name, True, "")
                else:
                    msg = f"HTTP {code}"
                    result["err"].append(f"{name}: {msg}")
                    if on_file:
                        on_file(name, False, msg)
            except Exception as e:  # noqa: BLE001
                result["err"].append(f"{name}: {e}")
                if on_file:
                    on_file(name, False, str(e))
        return result

    def download(self, fid, name, dest_dir=None):
        code, data = self._open("/f/" + fid, timeout=3600)
        if code != 200:
            raise RuntimeError(f"HTTP {code}")
        target = os.path.join(dest_dir or os.path.expanduser("~/Downloads"), name)
        base, ext = os.path.splitext(target)
        i = 1
        while os.path.exists(target):
            target = f"{base} ({i}){ext}"
            i += 1
        with open(target, "wb") as f:
            f.write(data)
        return target

    def delete(self, fid):
        self._open("/delete/" + fid, b"")


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def extract_error(html: bytes) -> str:
    text = html.decode("utf-8", "replace")
    marker = 'class="err">'
    i = text.find(marker)
    if i < 0:
        return ""
    j = text.find("</div>", i)
    return text[i + len(marker):j].strip() if j > 0 else ""


class App:
    def __init__(self, root):
        self.root = root
        self.api = Api()
        self.files = []
        root.title("werz_drive")
        root.geometry("900x620")
        root.minsize(760, 520)
        root.configure(bg=BG)
        self.style = ttk.Style()
        self.style.theme_use("clam")
        self.style.configure("TFrame", background=CARD)
        self.style.configure("TLabel", background=CARD, foreground=TXT, font=("Segoe UI", 10))
        self.style.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=TXT, rowheight=30, borderwidth=0)
        self.style.configure("Treeview.Heading", background="#231f33", foreground=TXT, borderwidth=0)
        self.style.map("Treeview", background=[("selected", ACC2)], foreground=[("selected", "#0c0a12")])
        self.show_login()

    # ---------- экран входа ----------
    def clear(self):
        for w in self.root.winfo_children():
            w.destroy()

    def show_login(self):
        self.clear()
        box = tk.Frame(self.root, bg=CARD)
        box.place(relx=0.5, rely=0.5, anchor="center", width=380)
        tk.Frame(box, bg=ACC, height=4).pack(fill="x")
        inner = tk.Frame(box, bg=CARD, padx=28, pady=24)
        inner.pack(fill="both", expand=True)
        tk.Label(inner, text="werz_drive", font=("Segoe UI", 20, "bold"), bg=CARD, fg=TXT).pack(anchor="w")
        tk.Label(inner, text="облако · 5 ГБ бесплатно", font=("Segoe UI", 9), bg=CARD, fg=DIM).pack(anchor="w", pady=(0, 16))

        self.mode = tk.StringVar(value="login")
        tabs = tk.Frame(inner, bg=CARD)
        tabs.pack(fill="x", pady=(0, 12))
        for value, label in (("login", "Вход"), ("register", "Регистрация")):
            b = tk.Radiobutton(
                tabs, text=label, variable=self.mode, value=value, bg=CARD, fg=TXT,
                selectcolor="#231f33", activebackground=CARD, activeforeground=ACC2,
                font=("Segoe UI", 10), command=self.toggle_mode, indicatoron=False,
                padx=14, pady=5, relief="flat", bd=0,
            )
            b.pack(side="left", padx=(0, 6))

        self.e_login = tk.Entry(inner, bg="#0c0a12", fg=TXT, insertbackground=TXT, relief="flat", font=("Segoe UI", 11))
        self.e_login.pack(fill="x", ipady=7, pady=(0, 8))
        self.e_pass = tk.Entry(inner, bg="#0c0a12", fg=TXT, insertbackground=TXT, relief="flat", show="•", font=("Segoe UI", 11))
        self.e_pass.pack(fill="x", ipady=7, pady=(0, 8))
        self.e_pass2 = tk.Entry(inner, bg="#0c0a12", fg=TXT, insertbackground=TXT, relief="flat", show="•", font=("Segoe UI", 11))

        self.server = tk.StringVar(value=self.api.base)
        sv = tk.Frame(inner, bg=CARD)
        sv.pack(fill="x", pady=(4, 6))
        tk.Label(sv, text="Сервер:", bg=CARD, fg=DIM, font=("Segoe UI", 9)).pack(side="left")
        tk.Entry(sv, textvariable=self.server, bg="#0c0a12", fg=TXT, insertbackground=TXT, relief="flat",
                 font=("Segoe UI", 9)).pack(side="left", fill="x", expand=True, ipady=3, padx=(6, 0))

        self.err = tk.Label(inner, text="", bg=CARD, fg="#ff9a9a", font=("Segoe UI", 9), wraplength=320, justify="left")
        self.err.pack(fill="x", pady=(4, 8))

        self.btn = tk.Button(inner, text="Войти", bg=ACC, fg="#0c0a12", relief="flat", font=("Segoe UI", 11, "bold"),
                             command=self.do_auth)
        self.btn.pack(fill="x", ipady=7)
        self.e_pass.bind("<Return>", lambda e: self.do_auth())
        self.e_login.focus_set()
        self.toggle_mode()

    def toggle_mode(self):
        if self.mode.get() == "register":
            self.e_pass2.pack(fill="x", ipady=7, pady=(0, 8), before=self.e_pass2.master.winfo_children()[-3])
            self.btn.config(text="Создать аккаунт")
        else:
            self.e_pass2.pack_forget()
            self.btn.config(text="Войти")

    def do_auth(self):
        login = self.e_login.get().strip()
        pw = self.e_pass.get()
        self.api.base = (self.server.get() or DEFAULT_SERVER).rstrip("/")
        if self.mode.get() == "register":
            ok, err = self.api.register(login, pw, self.e_pass2.get())
        else:
            ok, err = self.api.login(login, pw)
        if ok:
            self.show_files()
        else:
            self.err.config(text=err)

    # ---------- экран файлов ----------
    def show_files(self):
        self.clear()
        top = tk.Frame(self.root, bg=BG, padx=18, pady=14)
        top.pack(fill="x")
        tk.Label(top, text="werz_drive", font=("Segoe UI", 16, "bold"), bg=BG, fg=TXT).pack(side="left")
        tk.Label(top, text=f"{self.api.user}  ·  {self.api.base}", font=("Segoe UI", 9), bg=BG, fg=DIM).pack(side="left", padx=12)
        tk.Button(top, text="Выйти", bg=BG, fg=DIM, relief="flat", command=self.logout).pack(side="right")

        bar = tk.Frame(self.root, bg=BG, padx=18)
        bar.pack(fill="x", pady=(0, 10))
        tk.Button(bar, text="Загрузить файлы", bg=ACC, fg="#0c0a12", relief="flat",
                  font=("Segoe UI", 10, "bold"), command=self.pick_files).pack(side="left", ipady=4, padx=(0, 8))
        tk.Button(bar, text="Скачать", bg="#231f33", fg=TXT, relief="flat",
                  command=self.download_selected).pack(side="left", ipady=4, padx=(0, 8))
        tk.Button(bar, text="Удалить", bg="#231f33", fg=TXT, relief="flat",
                  command=self.delete_selected).pack(side="left", ipady=4, padx=(0, 8))
        tk.Button(bar, text="Обновить", bg="#231f33", fg=TXT, relief="flat",
                  command=self.reload).pack(side="left", ipady=4)

        self.usage = tk.Label(bar, text="", bg=BG, fg=DIM, font=("Segoe UI", 9))
        self.usage.pack(side="right")

        frame = tk.Frame(self.root, bg=CARD)
        frame.pack(fill="both", expand=True, padx=18, pady=(0, 12))
        cols = ("name", "size", "date")
        self.tree = ttk.Treeview(frame, columns=cols, show="headings", selectmode="extended")
        self.tree.heading("name", text="Имя")
        self.tree.heading("size", text="Размер")
        self.tree.heading("date", text="Загружен")
        self.tree.column("name", width=460, anchor="w")
        self.tree.column("size", width=120, anchor="e")
        self.tree.column("date", width=160, anchor="w")
        self.tree.pack(fill="both", expand=True, side="left")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        sb.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<Double-1>", lambda e: self.download_selected())

        self.status = tk.Label(self.root, text="", bg=BG, fg=DIM, font=("Segoe UI", 9), anchor="w", padx=18, pady=6)
        self.status.pack(fill="x")

        self.reload()

    def logout(self):
        try:
            self.api._open("/logout")
        except Exception:  # noqa: BLE001
            pass
        self.api = Api()
        self.api.base = self.server.get().rstrip("/")
        self.show_login()

    def reload(self):
        try:
            st = self.api.quota()
        except Exception as e:  # noqa: BLE001
            self.set_status(f"Сервер недоступен: {e}")
            return
        if not st:
            self.set_status("Не удалось получить состояние — возможно, сессия истекла")
            return
        self.files = st.get("files", [])
        for i in self.tree.get_children():
            self.tree.delete(i)
        for f in self.files:
            self.tree.insert("", "end", iid=f["id"], values=(f["name"], f["pretty"], f["created"]))
        self.usage.config(text=f"занято {st['used']} из {st['total']}  ·  свободно {st['free']}")
        self.set_status(f"файлов: {len(self.files)}")

    def set_status(self, text):
        if hasattr(self, "status"):
            self.status.config(text=text)

    def pick_files(self):
        paths = filedialog.askopenfilenames(title="Что загрузить на сервер")
        if paths:
            self.upload(paths)

    def upload(self, paths):
        self.set_status(f"загружаю {len(paths)} файл(ов)…")

        def work():
            def progress(name, ok, err):
                self.root.after(0, lambda: self.set_status(("✓ " if ok else "✗ ") + name + ("" if ok else f": {err}")))
            res = self.api.upload(paths, progress)
            self.root.after(0, lambda: (self.reload(), self.set_status(
                f"готово: {len(res['ok'])} · ошибок: {len(res['err'])}" + (" | " + "; ".join(res['err'][:3]) if res['err'] else ""))))

        threading.Thread(target=work, daemon=True).start()

    def download_selected(self):
        sel = self.tree.selection()
        if not sel:
            self.set_status("выбери файл в списке")
            return
        dest = filedialog.askdirectory(title="Куда сохранить")
        if not dest:
            return
        items = [f for f in self.files if f["id"] in sel]

        def work():
            for f in items:
                try:
                    path = self.api.download(f["id"], f["name"], dest)
                    self.root.after(0, lambda p=path: self.set_status("сохранено: " + p))
                except Exception as e:  # noqa: BLE001
                    self.root.after(0, lambda e=e: self.set_status(f"ошибка: {e}"))

        threading.Thread(target=work, daemon=True).start()

    def delete_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        if not messagebox.askyesno("Удалить", f"Удалить {len(sel)} файл(ов) из облака?"):
            return
        for fid in sel:
            self.api.delete(fid)
        self.reload()


def main():
    root = tk.Tk()
    app = App(root)
    root.app = app
    root.mainloop()


if __name__ == "__main__":
    main()
