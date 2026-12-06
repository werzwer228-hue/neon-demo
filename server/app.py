import io
import json
import os
import re
import time
import uuid
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

APP_DIR = Path(__file__).parent
FILES = Path(os.getenv("AGENT_FILES", "/tmp/agent-files"))
FILES.mkdir(parents=True, exist_ok=True)

KEY = os.getenv(
    "GIGACHAT_KEY",
    "MDFhMTliZGMtNWExOC03OWIwLTlkMTktNTBhOTdjNzkzMzkwOmY0MGYyZTc0LTNmZGQtNDgyYi04Njc1LTY0YWJmY2Y2OTZiYg==",
)
MODEL = os.getenv("GIGACHAT_MODEL", "GigaChat")
OAUTH = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
CHAT = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"

app = FastAPI(title="GigaChat Agent API")

_token = {"value": None, "until": 0}


class Message(BaseModel):
    role: str
    content: str


class ChatIn(BaseModel):
    messages: list[Message]
    mode: str = "normal"


async def get_token() -> str:
    if _token["value"] and time.time() < _token["until"] - 60:
        return _token["value"]
    async with httpx.AsyncClient(timeout=30, verify=_ssl_ctx()) as c:
        r = await c.post(
            OAUTH,
            headers={
                "Authorization": f"Basic {KEY}",
                "RqUID": str(uuid.uuid4()),
                "Accept": "application/json",
            },
            data={"scope": "GIGACHAT_API_PERS"},
        )
        if r.status_code != 200:
            raise HTTPException(502, f"Авторизация GigaChat: HTTP {r.status_code} {r.text[:200]}")
        data = r.json()
        _token["value"] = data["access_token"]
        _token["until"] = data.get("expires_at", int((time.time() + 1500) * 1000)) / 1000
        return _token["value"]


def _ssl_ctx():
    import ssl

    cafile = APP_DIR / "russian_trusted_root_ca.pem"
    if cafile.exists():
        try:
            ctx = ssl.create_default_context()
            ctx.load_verify_locations(cafile=str(cafile))
            return ctx
        except Exception:
            return True
    return True


async def llm(messages, temperature=0.6, max_tokens=3000) -> str:
    token = await get_token()
    async with httpx.AsyncClient(timeout=180, verify=_ssl_ctx()) as c:
        r = await c.post(
            CHAT,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            json={
                "model": MODEL,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
        )
        if r.status_code != 200:
            raise HTTPException(502, f"GigaChat: HTTP {r.status_code} {r.text[:300]}")
        return r.json()["choices"][0]["message"]["content"]


def json_from(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.M)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("модель вернула не JSON")
    return json.loads(text[start : end + 1])


def make_xlsx(spec: dict) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = str(spec.get("sheet", "Лист"))[:31]
    headers = [str(h) for h in spec.get("headers", [])]
    rows = spec.get("rows", [])

    if headers:
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFFFF")
            cell.fill = PatternFill("solid", fgColor="FF5FAE")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for row in rows:
        ws.append(["" if v is None else v for v in row])

    for i, h in enumerate(headers or (rows[0] if rows else []), start=1):
        width = max(len(str(h)) + 4, 12)
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(width, 48)

    if spec.get("title"):
        ws.insert_rows(1)
        ws["A1"] = str(spec["title"])
        ws["A1"].font = Font(bold=True, size=14)
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(len(headers), 1))
        ws["A1"].alignment = Alignment(horizontal="center")

    name = f"{safe(spec.get('filename') or 'таблица')}.xlsx"
    path = FILES / name
    wb.save(path)
    return path


def make_pptx(spec: dict) -> Path:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    def style(run, size, bold=False, color=RGBColor(0xFF, 0xFF, 0xFF)):
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.color.rgb = color

    title_slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = title_slide.shapes.add_textbox(0, 0, prs.slide_width, prs.slide_height)
    tf = bg.text_frame
    tf.text = str(spec.get("title", "Презентация"))
    style(tf.paragraphs[0].runs[0], 44, True)
    if spec.get("subtitle"):
        p = tf.add_paragraph()
        p.text = str(spec["subtitle"])
        style(p.runs[0], 22, False)

    for slide in spec.get("slides", []):
        s = prs.slides.add_slide(prs.slide_layouts[6])
        box = s.shapes.add_textbox(Inches(0.8), Inches(0.6), Inches(11.7), Inches(6.2))
        tf = box.text_frame
        tf.word_wrap = True
        tf.text = str(slide.get("title", ""))[:120]
        style(tf.paragraphs[0].runs[0], 30, True, RGBColor(0xFF, 0x8F, 0xD2))
        for bullet in slide.get("bullets", [])[:8]:
            p = tf.add_paragraph()
            p.text = "• " + str(bullet)[:300]
            p.space_before = Pt(8)
            style(p.runs[0], 20)

    name = f"{safe(spec.get('filename') or 'презентация')}.pptx"
    path = FILES / name
    prs.save(path)
    return path


def safe(name: str) -> str:
    name = re.sub(r"[\\/:*?\"<>|]+", "_", str(name)).strip() or "файл"
    return name[:60]


SYSTEM = (
    "Ты ИИ-агент на сервере. Отвечай по-русски, кратко и по делу. "
    "Ты умеешь создавать таблицы Excel и презентации PowerPoint — их собирает сервер по твоему плану. "
    "Для этого верни ТОЛЬКО JSON, без текста и без markdown, в одном из двух форматов.\n"
    'Таблица: {"kind":"xlsx","filename":"продажи","title":"Продажи за месяц","headers":["Товар","Кол-во","Сумма"],"rows":[["A",1,100]]}\n'
    'Презентация: {"kind":"pptx","filename":"космос","title":"Космос","subtitle":"кратко о главном","slides":[{"title":"Заголовок","bullets":["пункт","пункт"]}]}\n'
    "Числа пиши числами. В таблице 10–30 строк, в презентации 6–12 слайдов."
)


def wants(messages, words) -> bool:
    last = ""
    for m in reversed(messages):
        if m.role == "user":
            last = m.content.lower()
            break
    return any(w in last for w in words)


@app.post("/api/chat")
async def chat(body: ChatIn):
    msgs = [{"role": m.role, "content": m.content} for m in body.messages][-20:]
    if not msgs:
        raise HTTPException(400, "пустой запрос")
    last = msgs[-1]["content"].lower()

    if wants(body.messages, ["таблиц", "xlsx", "excel", "эксель", "csv"]):
        spec = json_from(await llm([{"role": "system", "content": SYSTEM}] + msgs))
        if spec.get("kind") != "xlsx":
            spec = {"kind": "xlsx", **spec}
        path = make_xlsx(spec)
        return {
            "reply": f"Готово: таблица «{spec.get('title') or path.stem}». Скачай файл ниже.",
            "files": [file_info(path)],
        }

    if wants(body.messages, ["презентац", "слайд", "pptx", "powerpoint"]):
        spec = json_from(await llm([{"role": "system", "content": SYSTEM}] + msgs))
        if spec.get("kind") != "pptx":
            spec = {"kind": "pptx", **spec}
        path = make_pptx(spec)
        return {
            "reply": f"Готово: презентация «{spec.get('title') or path.stem}» на {len(spec.get('slides', [])) + 1} слайдов. Скачай файл ниже.",
            "files": [file_info(path)],
        }

    if wants(body.messages, ["нарисуй", "картинк", "изображени"]):
        prompt = last
        try:
            en = await llm(
                [
                    {"role": "system", "content": "Переведи описание в один короткий английский промпт для генератора. Только промпт."},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.3,
                max_tokens=120,
            )
            en = en.strip().replace("\n", " ")[:200]
        except Exception:
            en = prompt
        from urllib.parse import quote

        url = "https://image.pollinations.ai/prompt/" + quote(en) + "?width=1024&height=1024&nologo=true"
        return {"reply": "Картинка:", "image": url, "files": []}

    hint = "" if body.mode == "cheat" else ""
    reply = await llm(
        [
            {
                "role": "system",
                "content": (
                    "Ты отвечаешь так, чтобы можно было быстро переписать: 2–5 строк, только суть."
                    if body.mode == "cheat"
                    else "Ты ИИ-агент на сервере. Отвечай по-русски, по делу, без воды."
                    + " Если просят таблицу или презентацию — скажи, что сейчас соберёшь файл."
                ),
            }
        ]
        + msgs
    )
    return {"reply": reply + hint, "files": []}


def file_info(path: Path) -> dict:
    return {
        "name": path.name,
        "size": path.stat().st_size,
        "url": f"/files/{path.name}",
    }


@app.get("/api/files")
async def list_files():
    items = sorted(FILES.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
    return {"files": [file_info(p) for p in items if p.is_file()]}


@app.get("/files/{name}")
async def get_file(name: str):
    path = (FILES / name).resolve()
    if not str(path).startswith(str(FILES.resolve())) or not path.exists():
        raise HTTPException(404, "нет файла")
    return FileResponse(path, filename=path.name)


@app.get("/health")
async def health():
    return {"ok": True, "model": MODEL}


@app.get("/", response_class=HTMLResponse)
async def index():
    html = (APP_DIR / "static" / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html)
