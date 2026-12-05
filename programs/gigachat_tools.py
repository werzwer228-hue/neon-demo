#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Инструменты агента для Windows: таблицы, презентации, картинки.

Всё складывается в %USERPROFILE%\\Documents\\GigaChat.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from gigachat_agent import AgentError, GigaChatClient, meta_get

TABLE_PROMPT = (
    "Сделай таблицу по описанию пользователя. Верни ТОЛЬКО CSV: разделитель — точка с запятой, "
    "первая строка — заголовки, без пояснений, без markdown, без кодовых блоков. "
    "Числа — без пробелов и без знака валюты."
)

CODE_PROMPT = (
    "Ты пишешь код. Верни ТОЛЬКО код без markdown, без пояснений и без примеров запуска. "
    "Соблюдай отступы и синтаксис. Если файл большой — пиши его последовательными частями."
)

SLIDES_PROMPT = (
    "Сделай структуру презентации по описанию. Верни ТОЛЬКО JSON без markdown и пояснений: "
    '{"title": "Название", "slides": [{"title": "Заголовок слайда", "bullets": ["пункт", "пункт"]}]}. '
    "6–8 слайдов, в каждом 3–5 коротких пунктов."
)


def output_dir() -> Path:
    path = Path.home() / "Documents" / "GigaChat"
    path.mkdir(parents=True, exist_ok=True)
    return path


def folder(conn, kind: str) -> Path:
    """Папка под файлы: из настроек, иначе Documents/GigaChat/<kind>."""
    keys = {"tables": "dir_tables", "slides": "dir_slides", "images": "dir_images", "code": "dir_code"}
    raw = meta_get(conn, keys.get(kind, "")) if kind in keys else None
    if raw:
        path = Path(raw)
    else:
        base = meta_get(conn, "dir_work") or str(output_dir())
        path = Path(base) / kind
    path.mkdir(parents=True, exist_ok=True)
    return path


def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def clean_model_text(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def parse_json_block(text: str) -> Dict[str, Any]:
    body = clean_model_text(text)
    start = body.find("{")
    end = body.rfind("}")
    if start < 0 or end <= start:
        raise AgentError("Модель вернула не JSON — попробуй переформулировать описание.")
    try:
        data = json.loads(body[start : end + 1])
    except json.JSONDecodeError as exc:
        raise AgentError(f"Не разобрал JSON от модели: {exc}") from exc
    if not isinstance(data, dict):
        raise AgentError("Модель вернула JSON не того вида.")
    return data


def save_table(csv_text: str, title: str, target_dir: Path) -> Path:
    """Строит xlsx (если есть openpyxl), иначе кладёт csv с BOM для Excel."""
    body = clean_model_text(csv_text)
    rows: List[List[str]] = []
    try:
        reader = csv.reader(io.StringIO(body), delimiter=";")
        rows = [row for row in reader if any(cell.strip() for cell in row)]
    except csv.Error:
        rows = []

    if not rows:
        raise AgentError("В ответе модели не оказалось таблицы.")

    safe = re.sub(r"[^\w\-]+", "_", title.strip())[:40] or "table"
    target = target_dir / f"{_stamp()}-{safe}.xlsx"

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        csv_path = target.with_suffix(".csv")
        with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh, delimiter=";")
            writer.writerows(rows)
        return csv_path

    wb = Workbook()
    ws = wb.active
    ws.title = (title.strip() or "Таблица")[:31]

    header_fill = PatternFill("solid", fgColor="E2549B")
    header_font = Font(bold=True, color="FFFFFF")

    for r_idx, row in enumerate(rows, 1):
        for c_idx, value in enumerate(row, 1):
            cell = ws.cell(row=r_idx, column=c_idx, value=value.strip())
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if r_idx == 1:
                cell.fill = header_fill
                cell.font = header_font

    widths: Dict[int, int] = {}
    for row in rows:
        for idx, value in enumerate(row, 1):
            widths[idx] = max(widths.get(idx, 8), min(48, len(str(value)) + 2))
    for idx, width in widths.items():
        ws.column_dimensions[get_column_letter(idx)].width = width
    ws.freeze_panes = "A2"
    if rows and len(rows[0]) > 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(rows[0]))}{len(rows)}"

    wb.save(target)
    return target


def save_slides(payload: Dict[str, Any], fallback_title: str, target_dir: Path) -> Path:
    slides = payload.get("slides") or []
    if not isinstance(slides, list) or not slides:
        raise AgentError("В ответе модели не оказалось слайдов.")

    title = str(payload.get("title") or fallback_title or "Презентация")
    safe = re.sub(r"[^\w\-]+", "_", title.strip())[:40] or "slides"
    target = target_dir / f"{_stamp()}-{safe}.pptx"

    try:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.util import Pt
    except ImportError as exc:
        raise AgentError("Не хватает библиотеки python-pptx для сборки презентации.") from exc

    prs = Presentation()
    prs.slide_width = 12192000
    prs.slide_height = 6858000

    bg = RGBColor(0x14, 0x08, 0x12)
    accent = RGBColor(0xFF, 0x8E, 0xC4)
    text_color = RGBColor(0xF7, 0xE8, 0xF2)

    def paint(slide) -> None:
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = bg

    title_slide = prs.slides.add_slide(prs.slide_layouts[6])
    paint(title_slide)
    box = title_slide.shapes.add_textbox(914400, 2286000, 10363200, 1600200)
    tf = box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    run = p.add_run()
    run.text = title
    run.font.size = Pt(44)
    run.font.bold = True
    run.font.color.rgb = accent

    sub = title_slide.shapes.add_textbox(914400, 3886200, 10363200, 800000)
    sp = sub.text_frame.paragraphs[0].add_run()
    sp.text = time.strftime("%d.%m.%Y")
    sp.font.size = Pt(18)
    sp.font.color.rgb = text_color

    for item in slides:
        if not isinstance(item, dict):
            continue
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        paint(slide)

        head = slide.shapes.add_textbox(685800, 457200, 10820400, 1100000)
        hp = head.text_frame.paragraphs[0].add_run()
        hp.text = str(item.get("title") or "Слайд")
        hp.font.size = Pt(30)
        hp.font.bold = True
        hp.font.color.rgb = accent

        body_box = slide.shapes.add_textbox(914400, 1600200, 10363200, 4200000)
        body_tf = body_box.text_frame
        body_tf.word_wrap = True
        bullets = item.get("bullets") or []
        first = True
        for bullet in bullets[:8]:
            paragraph = body_tf.paragraphs[0] if first else body_tf.add_paragraph()
            first = False
            run = paragraph.add_run()
            run.text = "•  " + str(bullet)
            run.font.size = Pt(20)
            run.font.color.rgb = text_color
            paragraph.space_after = Pt(10)

    prs.save(target)
    return target


def _image_from_response(raw: bytes, content_type: str) -> Optional[bytes]:
    if content_type.startswith("image/"):
        return raw
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return None

    if isinstance(data, dict):
        image = data.get("image")
        if isinstance(image, str) and len(image) > 100:
            return base64.b64decode(image)
        choices = data.get("choices") or []
        if choices:
            message = choices[0].get("message") or {}
            image = message.get("image")
            if isinstance(image, str) and len(image) > 100:
                return base64.b64decode(image)
        items = data.get("data") or []
        if items and isinstance(items[0], dict):
            b64 = items[0].get("b64_json")
            if b64:
                return base64.b64decode(b64)
    return None


def generate_image(client: GigaChatClient, prompt: str, target_dir: Path) -> Path:
    cfg = client.cfg
    token = client.token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json, image/*",
    }

    attempts = [
        (cfg.api_base + "/images", {"model": "GigaChat-Image", "prompt": prompt}),
        (
            cfg.api_base + "/chat/completions",
            {
                "model": "GigaChat-Image",
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
            },
        ),
    ]

    last_error = ""
    for url, body in attempts:
        req = urllib.request.Request(
            url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST"
        )
        for key, value in headers.items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, context=client.ssl_ctx, timeout=180) as resp:
                raw = resp.read()
                ctype = resp.headers.get("Content-Type", "")
            image = _image_from_response(raw, ctype)
            if not image:
                last_error = "сервер ответил без картинки"
                continue
            target = target_dir / f"{_stamp()}-image.jpg"
            target.write_bytes(image)
            return target
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:200]
            last_error = f"HTTP {exc.code}: {detail}"
        except urllib.error.URLError as exc:
            last_error = str(exc.reason)

    raise AgentError(
        "Картинку сгенерировать не вышло. "
        f"Ответ сервера: {last_error}. "
        "Модель GigaChat-Image доступна не на всех тарифах."
    )


def ask_table(client: GigaChatClient, description: str, target_dir: Path) -> Path:
    messages = [
        {"role": "system", "content": TABLE_PROMPT},
        {"role": "user", "content": description},
    ]
    text = client.complete(messages)
    return save_table(text, description, target_dir)


def ask_slides(client: GigaChatClient, description: str, target_dir: Path) -> Path:
    messages = [
        {"role": "system", "content": SLIDES_PROMPT},
        {"role": "user", "content": description},
    ]
    text = client.complete(messages)
    return save_slides(parse_json_block(text), description, target_dir)

def ask_code(client: GigaChatClient, description: str, target: Path, max_parts: int = 40) -> Path:
    """Пишет файл кода частями, дописывая на диск после каждой части."""
    messages = [
        {"role": "system", "content": CODE_PROMPT},
        {"role": "user", "content": description},
    ]
    written = 0
    with open(target, "w", encoding="utf-8", newline="\n") as fh:
        for _ in range(max_parts):
            text = clean_model_text(client.complete(messages))
            if not text:
                break
            if "END_OF_FILE" in text:
                text = text.replace("END_OF_FILE", "").rstrip()
            if text:
                if written and text[:200] and text[:200] in messages[-1].get("content", ""):
                    break
                fh.write(text + "\n")
                fh.flush()
                written += len(text)
            if len(text) < 400:
                break
            messages = [
                {"role": "system", "content": CODE_PROMPT},
                {"role": "user", "content": description},
                {"role": "assistant", "content": text[-4000:]},
                {"role": "user", "content": "Продолжи файл ровно с места обрыва: без повторов, без пояснений. Если файл завершён — ответь END_OF_FILE."},
            ]
    if written == 0:
        raise AgentError("Модель не вернула код.")
    return target