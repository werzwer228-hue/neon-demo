"""werz_drive — маленькое облако: регистрация, вход по логину и паролю, 5 ГБ на пользователя."""
import hashlib
import hmac
import mimetypes
import os
import secrets
import shutil
import sqlite3
import time
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

APP_DIR = Path(__file__).parent
DATA = Path(os.getenv("WERZ_DATA", APP_DIR / "data"))
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / "drive.db"
QUOTA = 5 * 1024**3  # 5 ГБ на пользователя
CHUNK = 1024 * 1024

app = FastAPI(title="werz_drive")
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))
app.mount("/static", StaticFiles(directory=str(APP_DIR / "static")), name="static")


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with db() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                login TEXT UNIQUE NOT NULL,
                pw_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                created REAL NOT NULL,
                used INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS sessions(
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                expires REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS files(
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                size INTEGER NOT NULL,
                mime TEXT,
                created REAL NOT NULL
            );
            """
        )


def hash_pw(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()


def user_root(user_id: int) -> Path:
    p = DATA / "users" / str(user_id)
    p.mkdir(parents=True, exist_ok=True)
    return p


def fmt_size(n: int) -> str:
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if n < 1024 or unit == "ГБ":
            return f"{n:.0f} {unit}" if unit == "Б" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} ГБ"


def current_user(request: Request):
    token = request.cookies.get("werz_sid")
    if not token:
        return None
    with db() as c:
        row = c.execute(
            "SELECT u.id, u.login, u.used FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>?",
            (token, time.time()),
        ).fetchone()
    return dict(row) if row else None


def require_user(request: Request):
    u = current_user(request)
    if not u:
        raise HTTPException(307, detail="login", headers={"Location": "/login"})
    return u


def make_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    with db() as c:
        c.execute(
            "INSERT INTO sessions(token,user_id,expires) VALUES(?,?,?)",
            (token, user_id, time.time() + 30 * 24 * 3600),
        )
    return token


def set_cookie(resp, token: str):
    resp.set_cookie("werz_sid", token, max_age=30 * 24 * 3600, httponly=True, samesite="lax")


@app.on_event("startup")
def _startup():
    init_db()


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    u = current_user(request)
    if not u:
        return RedirectResponse("/login", status_code=307)
    with db() as c:
        files = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM files WHERE user_id=? ORDER BY created DESC", (u["id"],)
            ).fetchall()
        ]
    for f in files:
        f["pretty"] = fmt_size(f["size"])
        f["created"] = time.strftime("%d.%m.%Y %H:%M", time.localtime(f["created"]))
        f["url"] = "/f/" + f["id"]
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "request": request,
            "user": u,
            "files": files,
            "used": fmt_size(u["used"]),
            "total": fmt_size(QUOTA),
            "percent": min(100, round(u["used"] / QUOTA * 100, 2)),
            "free": fmt_size(QUOTA - u["used"]),
        },
    )


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html", {"request": request, "error": None, "reg": False})


@app.get("/register", response_class=HTMLResponse)
def register_page(request: Request):
    return templates.TemplateResponse(request, "login.html", {"request": request, "error": None, "reg": True})


@app.post("/register")
def do_register(request: Request, login: str = Form(...), password: str = Form(...), password2: str = Form(...)):
    login = login.strip()
    err = None
    if len(login) < 3 or not all(ch.isalnum() or ch in "._-" for ch in login):
        err = "Логин: от 3 символов, латиница, цифры, . _ -"
    elif len(password) < 6:
        err = "Пароль — минимум 6 символов"
    elif password != password2:
        err = "Пароли не совпадают"
    if not err:
        salt = secrets.token_hex(16)
        try:
            with db() as c:
                c.execute(
                    "INSERT INTO users(login,pw_hash,salt,created) VALUES(?,?,?,?)",
                    (login, hash_pw(password, salt), salt, time.time()),
                )
        except sqlite3.IntegrityError:
            err = "Этот логин уже занят"
    if err:
        if request.query_params.get("format") == "json":
            return JSONResponse({"ok": False, "error": err}, status_code=400)
        return templates.TemplateResponse(
            request, "login.html", {"request": request, "error": err, "reg": True, "login": login}
        )
    with db() as c:
        row = c.execute("SELECT id FROM users WHERE login=?", (login,)).fetchone()
    if request.query_params.get("format") == "json":
        resp = JSONResponse({"ok": True, "login": login})
        set_cookie(resp, make_session(row["id"]))
        return resp
    resp = RedirectResponse("/", status_code=303)
    set_cookie(resp, make_session(row["id"]))
    return resp


@app.post("/login")
def do_login(request: Request, login: str = Form(...), password: str = Form(...)):
    with db() as c:
        row = c.execute("SELECT * FROM users WHERE login=?", (login.strip(),)).fetchone()
    wants_json = request.query_params.get("format") == "json"
    if not row or not hmac.compare_digest(row["pw_hash"], hash_pw(password, row["salt"])):
        if wants_json:
            return JSONResponse({"ok": False, "error": "Неверный логин или пароль"}, status_code=401)
        return templates.TemplateResponse(
            request,
            "login.html",
            {"request": request, "error": "Неверный логин или пароль", "reg": False, "login": login},
            status_code=401,
        )
    if request.query_params.get("format") == "json":
        resp = JSONResponse({"ok": True, "login": row["login"]})
        set_cookie(resp, make_session(row["id"]))
        return resp
    resp = RedirectResponse("/", status_code=303)
    set_cookie(resp, make_session(row["id"]))
    return resp


@app.get("/logout")
def logout(request: Request):
    token = request.cookies.get("werz_sid")
    if token:
        with db() as c:
            c.execute("DELETE FROM sessions WHERE token=?", (token,))
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie("werz_sid")
    return resp


@app.post("/upload")
async def upload(request: Request, file: list[UploadFile] = File(...)):
    u = current_user(request)
    if not u:
        return RedirectResponse("/login", status_code=303)
    root = user_root(u["id"])
    with db() as c:
        row = c.execute("SELECT used FROM users WHERE id=?", (u["id"],)).fetchone()
        used = row["used"]
    saved, errors = 0, []
    for f in file:
        name = os.path.basename(f.filename or "file")
        if not name:
            continue
        fid = secrets.token_hex(12)
        dest = root / fid
        written = 0
        with dest.open("wb") as out:
            while True:
                chunk = await f.read(CHUNK)
                if not chunk:
                    break
                if used + written + len(chunk) > QUOTA:
                    errors.append(f"{name}: нет места (лимит 5 ГБ)")
                    break
                out.write(chunk)
                written += len(chunk)
        if written == 0:
            dest.unlink(missing_ok=True)
            continue
        used += written
        with db() as c:
            c.execute(
                "INSERT INTO files(id,user_id,name,size,mime,created) VALUES(?,?,?,?,?,?)",
                (fid, u["id"], name, written, f.content_type or mimetypes.guess_type(name)[0] or "application/octet-stream", time.time()),
            )
            c.execute("UPDATE users SET used=? WHERE id=?", (used, u["id"]))
        saved += 1
    if request.query_params.get("format") == "json":
        return JSONResponse({"ok": not errors, "saved": saved, "errors": errors})
    return RedirectResponse("/" + ("?err=" + quote("; ".join(errors)) if errors else ""), status_code=303)


@app.get("/f/{fid}")
def download(fid: str, request: Request):
    u = current_user(request)
    if not u:
        return RedirectResponse("/login", status_code=303)
    with db() as c:
        row = c.execute("SELECT * FROM files WHERE id=? AND user_id=?", (fid, u["id"])).fetchone()
    if not row:
        raise HTTPException(404, "нет такого файла")
    path = user_root(u["id"]) / fid
    if not path.exists():
        raise HTTPException(404, "файл потерян")
    return FileResponse(path, filename=row["name"], media_type=row["mime"])


@app.post("/delete/{fid}")
def delete(fid: str, request: Request):
    u = current_user(request)
    if not u:
        return RedirectResponse("/login", status_code=303)
    with db() as c:
        row = c.execute("SELECT * FROM files WHERE id=? AND user_id=?", (fid, u["id"])).fetchone()
        if row:
            (user_root(u["id"]) / fid).unlink(missing_ok=True)
            c.execute("DELETE FROM files WHERE id=?", (fid,))
            c.execute("UPDATE users SET used=MAX(0,used-?) WHERE id=?", (row["size"], u["id"]))
    if request.query_params.get("format") == "json":
        return JSONResponse({"ok": True})
    return RedirectResponse("/", status_code=303)

@app.get("/health")
def health():
    return {"ok": True, "service": "werz_drive"}

@app.get("/api/state")
def api_state(request: Request):
    u = current_user(request)
    if not u:
        raise HTTPException(401, "login")
    with db() as c:
        rows = c.execute(
            "SELECT id, name, size, created FROM files WHERE user_id=? ORDER BY created DESC",
            (u["id"],),
        ).fetchall()
    files = [
        {
            "id": r["id"],
            "name": r["name"],
            "size": r["size"],
            "pretty": fmt_size(r["size"]),
            "created": time.strftime("%d.%m.%Y %H:%M", time.localtime(r["created"])),
        }
        for r in rows
    ]
    return {
        "login": u["login"],
        "used": fmt_size(u["used"]),
        "total": fmt_size(QUOTA),
        "free": fmt_size(QUOTA - u["used"]),
        "used_bytes": u["used"],
        "quota_bytes": QUOTA,
        "files": files,
    }
