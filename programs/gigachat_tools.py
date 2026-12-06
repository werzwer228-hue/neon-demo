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
import random
import re
import ssl
import time
import urllib.parse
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
    '{"title": "Название", "accent": "#e2549b", "slides": [{"title": "Заголовок", "bullets": ["пункт"], "image": "что изобразить на картинке"}]}. '
    "6–8 слайдов, в каждом 3–5 коротких пунктов. "
    "Держись строго заданной темы: никаких посторонних тем, примеров и отступлений."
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
        base = meta_get(conn, "dir_work") or str(Path.home() / "Desktop")
        path = Path(base)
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


def _accent(hex_value: str):
    from pptx.dml.color import RGBColor

    try:
        raw = str(hex_value).lstrip("#")
        return RGBColor(int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
    except (ValueError, IndexError):
        return RGBColor(0xE2, 0x54, 0x9B)


def _cover_picture(slide, path: Path, left: int, top: int, width: int, height: int) -> None:
    from PIL import Image

    with Image.open(path) as img:
        w, h = img.size
    pic = slide.shapes.add_picture(str(path), left, top, width=width, height=height)
    box_ratio = width / height
    img_ratio = w / h
    if img_ratio > box_ratio:
        excess = 1 - box_ratio / img_ratio
        pic.crop_left = excess / 2
        pic.crop_right = excess / 2
    else:
        excess = 1 - img_ratio / box_ratio
        pic.crop_top = excess / 2
        pic.crop_bottom = excess / 2


def _darken(path: Path) -> Path:
    from PIL import Image, ImageEnhance

    out = path.with_name(path.stem + "-dark.jpg")
    with Image.open(path) as img:
        ImageEnhance.Brightness(img.convert("RGB")).enhance(0.5).save(out, "JPEG", quality=88)
    return out


def save_slides(payload: Dict[str, Any], fallback_title: str, target_dir: Path, images: Optional[List[Path]] = None) -> Path:
    slides = payload.get("slides") or []
    if not isinstance(slides, list) or not slides:
        raise AgentError("В ответе модели не оказалось слайдов.")

    title = str(payload.get("title") or fallback_title or "Презентация")
    accent_hex = str(payload.get("accent") or "#e2549b")
    safe = re.sub(r"[^\w\-]+", "_", title.strip())[:40] or "slides"
    target = target_dir / f"{_stamp()}-{safe}.pptx"

    try:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.text import PP_ALIGN
        from pptx.util import Emu, Pt
    except ImportError as exc:
        raise AgentError("Не хватает библиотеки python-pptx для сборки презентации.") from exc

    prs = Presentation()
    prs.slide_width = Emu(12192000)
    prs.slide_height = Emu(6858000)

    bg = RGBColor(0x12, 0x07, 0x10)
    text_color = RGBColor(0xF7, 0xE8, 0xF2)
    accent = _accent(accent_hex)
    W, H = 12192000, 6858000
    images = images or []

    def blank():
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = bg
        return slide

    cover = blank()
    if images and Path(images[0]).is_file():
        try:
            _cover_picture(cover, _darken(Path(images[0])), 0, 0, W, H)
        except Exception:
            pass

    box = cover.shapes.add_textbox(Emu(800000), Emu(2350000), Emu(10600000), Emu(1700000))
    tf = box.text_frame
    tf.word_wrap = True
    run = tf.paragraphs[0].add_run()
    run.text = title
    run.font.size = Pt(46)
    run.font.bold = True
    run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

    line = cover.shapes.add_shape(1, Emu(805000), Emu(4100000), Emu(600000), Emu(45000))
    line.fill.solid()
    line.fill.fore_color.rgb = accent
    line.line.fill.background()

    sub = cover.shapes.add_textbox(Emu(800000), Emu(4300000), Emu(7000000), Emu(600000))
    sp = sub.text_frame.paragraphs[0].add_run()
    sp.text = time.strftime("%d.%m.%Y")
    sp.font.size = Pt(16)
    sp.font.color.rgb = text_color

    for idx, item in enumerate(slides):
        if not isinstance(item, dict):
            continue
        slide = blank()
        half = int(W * 0.46)
        picture = images[idx] if idx < len(images) else None
        if picture and Path(picture).is_file():
            try:
                _cover_picture(slide, Path(picture), W - half, 0, half, H)
            except Exception:
                picture = None
        text_left = Emu(620000)
        text_width = Emu(int(W * 0.5) if picture else int(W * 0.86))

        bar = slide.shapes.add_shape(1, text_left, Emu(700000), Emu(420000), Emu(36000))
        bar.fill.solid()
        bar.fill.fore_color.rgb = accent
        bar.line.fill.background()

        head = slide.shapes.add_textbox(text_left, Emu(820000), text_width, Emu(1100000))
        head.text_frame.word_wrap = True
        hp = head.text_frame.paragraphs[0].add_run()
        hp.text = str(item.get("title") or "Слайд")
        hp.font.size = Pt(30)
        hp.font.bold = True
        hp.font.color.rgb = accent

        body = slide.shapes.add_textbox(text_left, Emu(1950000), text_width, Emu(3900000))
        btf = body.text_frame
        btf.word_wrap = True
        bullets = item.get("bullets") or []
        first = True
        for bullet in bullets[:7]:
            paragraph = btf.paragraphs[0] if first else btf.add_paragraph()
            first = False
            r = paragraph.add_run()
            r.text = "—  " + str(bullet)
            r.font.size = Pt(19)
            r.font.color.rgb = text_color
            paragraph.space_after = Pt(12)

        foot = slide.shapes.add_textbox(Emu(620000), Emu(6350000), Emu(3000000), Emu(300000))
        fp = foot.text_frame.paragraphs[0].add_run()
        fp.text = title[:40]
        fp.font.size = Pt(10)
        fp.font.color.rgb = RGBColor(0x9B, 0x7C, 0x93)

        num = slide.shapes.add_textbox(Emu(W - 1100000), Emu(6350000), Emu(700000), Emu(300000))
        num.text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
        np = num.text_frame.paragraphs[0].add_run()
        np.text = f"{idx + 2:02d}"
        np.font.size = Pt(11)
        np.font.color.rgb = RGBColor(0x9B, 0x7C, 0x93)

    prs.save(target)
    return target


def ask_slides(client: GigaChatClient, description: str, target_dir: Path) -> Path:
    messages = [
        {"role": "system", "content": SLIDES_PROMPT},
        {"role": "user", "content": description},
    ]
    text = client.complete(messages)
    payload = parse_json_block(text)

    images: List[Path] = []
    slides = payload.get("slides") or []
    accent = str(payload.get("accent") or "#e2549b")
    for item in slides[:8]:
        if not isinstance(item, dict):
            continue
        topic = str(item.get("image") or item.get("title") or "")
        prompt = (
            f"Пейзажная иллюстрация к презентации «{description}», слайд «{item.get('title')}». "
            f"Сюжет: {topic}. Акцентный цвет {accent}. "
            "Строго по теме, без посторонних объектов."
        )
        try:
            images.append(smart_image(client, prompt, target_dir, 1280, 720))
        except Exception:
            break

    return save_slides(payload, description, target_dir, images)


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


def _pollinations(prompt: str, target: Path, width: int, height: int) -> Path:
    url = (
        "https://image.pollinations.ai/prompt/"
        + urllib.parse.quote(prompt)
        + f"?width={width}&height={height}&nologo=true&seed={random.randint(1, 999999)}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, context=ctx, timeout=150) as resp:
        data = resp.read()
    if len(data) < 5000:
        raise AgentError("сервис картинок вернул пустой ответ")
    target.write_bytes(data)
    return target


def _local_art(prompt: str, target: Path, width: int, height: int) -> Path:
    """Локальная абстрактная картинка: всегда работает, без сети."""
    import hashlib

    from PIL import Image, ImageDraw, ImageFilter

    seed = int(hashlib.md5(prompt.encode("utf-8")).hexdigest()[:8], 16)
    rnd = random.Random(seed)

    img = Image.new("RGB", (width, height))
    px = img.load()
    top = (255, rnd.randint(150, 200), rnd.randint(190, 225))
    bottom = (rnd.randint(90, 145), rnd.randint(10, 30), rnd.randint(70, 115))
    for y in range(height):
        t = y / max(1, height - 1)
        r = int(top[0] * (1 - t) + bottom[0] * t)
        g = int(top[1] * (1 - t) + bottom[1] * t)
        b = int(top[2] * (1 - t) + bottom[2] * t)
        for x in range(width):
            px[x, y] = (r, g, b)

    draw = ImageDraw.Draw(img, "RGBA")
    for _ in range(11):
        radius = rnd.randint(width // 9, width // 2)
        cx = rnd.randint(0, width)
        cy = rnd.randint(0, height)
        color = (
            rnd.randint(180, 255),
            rnd.randint(70, 170),
            rnd.randint(150, 230),
            rnd.randint(45, 110),
        )
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=color)
    img = img.filter(ImageFilter.GaussianBlur(radius=max(2, width // 90)))

    noise = Image.effect_noise((width, height), 22).convert("RGB")
    img = Image.blend(img, noise, 0.05)

    vignette = Image.new("L", (width, height), 0)
    ImageDraw.Draw(vignette).ellipse(
        [-width * 0.25, -height * 0.25, width * 1.25, height * 1.25], fill=255
    )
    vignette = vignette.filter(ImageFilter.GaussianBlur(width // 10))
    img = Image.composite(img, Image.new("RGB", (width, height), (24, 8, 20)), vignette)

    img.save(target, "JPEG", quality=88)
    return target


def generate_image(client: GigaChatClient, prompt: str, target_dir: Path, width: int = 1024, height: int = 1024) -> Path:
    try:
        return smart_image(client, prompt, target_dir, width, height)
    except Exception:
        pass

    target = target_dir / f"{_stamp()}-image.jpg"
    poll_error = ""
    try:
        return _pollinations(prompt, target, width, height)
    except Exception as exc:  # noqa: BLE001
        poll_error = str(exc)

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

    try:
        return _local_art(prompt, target, width, height)
    except Exception as exc:  # noqa: BLE001
        raise AgentError(
            "Картинку сгенерировать не вышло. "
            f"Сеть: {poll_error}; GigaChat: {last_error}; локально: {exc}"
        ) from exc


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
    payload = parse_json_block(text)

    images: List[Path] = []
    slides = payload.get("slides") or []
    style = "единый стиль для всей презентации: мягкий свет, розово-фиолетовая палитра, современная иллюстрация, без текста и надписей"
    for item in slides[:4]:
        title = item.get("title") if isinstance(item, dict) else ""
        prompt = (
            f"Иллюстрация строго по теме презентации «{description}» "
            f"и конкретно по слайду «{title}». "
            "Не добавляй ничего вне темы: только объекты, места и сюжеты, которые относятся именно к этой теме. "
            f"{style}."
        )
        try:
            images.append(generate_image(client, prompt, target_dir, 1024, 576))
        except Exception:
            break

    return save_slides(payload, description, target_dir, images)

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

SCENE_PROMPT = (
    "Ты художник-пейзажист. Опиши картинку по запросу в JSON без markdown: "
    '{"time": "day|sunset|night", '
    '"palette": ["#sky_top", "#sky_bottom", "#sun", "#land", "#dark"], '
    '"elements": ['
    '{"type": "sun", "x": 0.5, "y": 0.32, "size": 0.1}, '
    '{"type": "clouds", "count": 4}, '
    '{"type": "mountains", "layers": 3, "y": 0.62}, '
    '{"type": "water", "y": 0.72}, '
    '{"type": "trees", "count": 5}, '
    '{"type": "birds", "count": 3}, '
    '{"type": "stars"}]}. '
    "Палитра подбирается под настроение запроса. Используй только эти типы элементов."
)


def _render_scene(scene: dict, target: Path, width: int, height: int) -> Path:
    import math

    from PIL import Image, ImageDraw, ImageFilter

    palette = scene.get("palette") or ["#ffd6e9", "#7a1b49"]
    colors = []
    for item in palette[:4]:
        try:
            value = str(item).lstrip("#")
            colors.append(tuple(int(value[i:i + 2], 16) for i in (0, 2, 4)))
        except (ValueError, IndexError):
            continue
    if not colors:
        colors = [(255, 214, 233), (122, 27, 73)]

    img = Image.new("RGB", (width, height))
    px = img.load()
    top = colors[0]
    bottom = colors[-1]
    for y in range(height):
        t = y / max(1, height - 1)
        px_row = tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        for x in range(width):
            px[x, y] = px_row

    draw = ImageDraw.Draw(img, "RGBA")

    def rgb(hex_value, alpha=255):
        try:
            value = str(hex_value).lstrip("#")
            r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4))
            return (r, g, b, alpha)
        except (ValueError, IndexError):
            return (255, 255, 255, alpha)

    for el in (scene.get("elements") or [])[:10]:
        if not isinstance(el, dict):
            continue
        kind = str(el.get("type") or "circle")
        x = float(el.get("x", 0.5)) * width
        y = float(el.get("y", 0.5)) * height
        size = float(el.get("size", 0.3)) * min(width, height)
        alpha = int(float(el.get("alpha", 0.8)) * 255)
        color = rgb(el.get("color") or "#ffffff", alpha)

        if kind == "sun":
            draw.ellipse([x - size, y - size, x + size, y + size], fill=color)
            glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            ImageDraw.Draw(glow).ellipse(
                [x - size * 1.8, y - size * 1.8, x + size * 1.8, y + size * 1.8],
                fill=(color[0], color[1], color[2], 40),
            )
            img = Image.alpha_composite(img.convert("RGBA"), glow.filter(ImageFilter.GaussianBlur(30))).convert("RGB")
            draw = ImageDraw.Draw(img, "RGBA")
        elif kind == "mountain":
            draw.polygon(
                [(x - size, y + size * 0.7), (x, y - size * 0.8), (x + size, y + size * 0.7)],
                fill=color,
            )
        elif kind == "wave":
            points = []
            for step in range(0, width, 12):
                points.append((step, y + math.sin(step / 60 + x / 100) * size * 0.3))
            points += [(width, height), (0, height)]
            draw.polygon(points, fill=color)
        elif kind == "tree":
            draw.rectangle([x - size * 0.08, y, x + size * 0.08, y + size * 0.5], fill=rgb("#4a2a1a", alpha))
            draw.polygon(
                [(x - size * 0.5, y), (x, y - size * 1.1), (x + size * 0.5, y)],
                fill=color,
            )
        elif kind == "rain":
            for step in range(12):
                rx = x + (step - 6) * size * 0.25
                draw.line([(rx, y), (rx - size * 0.1, y + size * 0.5)], fill=color, width=2)
        else:
            draw.ellipse([x - size, y - size, x + size, y + size], fill=color)

    img = img.filter(ImageFilter.GaussianBlur(radius=max(1, width // 220)))
    noise = Image.effect_noise((width, height), 18).convert("RGB")
    img = Image.blend(img, noise, 0.04)
    img.save(target, "JPEG", quality=90)
    return target


def smart_image(client: GigaChatClient, prompt: str, target_dir: Path, width: int = 1024, height: int = 1024) -> Path:
    """Модель придумывает сцену, локальный рендер рисует картинку."""
    target = target_dir / f"{_stamp()}-image.jpg"
    try:
        raw = client.complete(
            [
                {"role": "system", "content": SCENE_PROMPT},
                {"role": "user", "content": prompt},
            ]
        )
        scene = parse_json_block(raw)
        from scene_render import render as render_scene

        return render_scene(scene, target, width, height)
    except Exception:
        return _local_art(prompt, target, width, height)

CODE_FIX_PROMPT = (
    "Ты исправляешь код по тексту ошибки. Верни ТОЛЬКО полный исправленный файл без markdown "
    "и без пояснений. Не сокращай и не оставляй заглушек."
)


def run_script(path: Path, timeout: int = 90):
    import subprocess as sp
    import sys as _sys

    ext = path.suffix.lower()
    if ext == ".py":
        cmd = [_sys.executable, str(path)]
    elif ext == ".bat" or ext == ".cmd":
        cmd = ["cmd", "/c", str(path)]
    elif ext == ".js":
        cmd = ["node", str(path)]
    else:
        return "", 0

    try:
        proc = sp.run(cmd, capture_output=True, timeout=timeout, cwd=str(path.parent))
    except sp.TimeoutExpired:
        return f"остановлено по таймауту {timeout} c (похоже, программа ждёт ввода или висит)", 124
    except OSError as exc:
        return f"не запустилось: {exc}", 1

    def decode(data: bytes) -> str:
        for enc in ("utf-8", "cp866", "cp1251"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace")

    out = decode(proc.stdout or b"")
    err = decode(proc.stderr or b"")
    text = out.strip()
    if err.strip():
        text += "\n[stderr] " + err.strip()
    return text[:4000], proc.returncode


def code_agent(client, description: str, target_dir: Path, max_fix: int = 3, progress=None):
    """Пишет файл, запускает, при ошибке правит и запускает снова."""
    slug = re.sub(r"[^\w\-]+", "_", description.strip().lower())[:32] or "app"
    path = target_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}.py"

    if progress:
        progress("пишу код…")
    ask_code(client, description, path)

    last_output = ""
    for attempt in range(max_fix + 1):
        code = path.read_text(encoding="utf-8", errors="replace")
        if "tkinter" in code or "input(" in code or "pygame" in code:
            return path, "код сохранён; интерактивную или оконную программу запусти сам", True, attempt

        if progress:
            progress("запускаю…")
        last_output, code_rc = run_script(path)
        if code_rc == 0:
            return path, last_output or "выполнено без вывода", True, attempt

        if attempt >= max_fix:
            break
        if progress:
            progress(f"исправляю ошибку, попытка {attempt + 2}…")
        fix_messages = [
            {"role": "system", "content": CODE_FIX_PROMPT},
            {"role": "user", "content": (
                f"Задача: {description}\n\nТекущий файл:\n{code[:12000]}\n\n"
                f"Ошибка запуска:\n{last_output[:4000]}"
            )},
        ]
        fixed = clean_model_text(client.complete(fix_messages))
        if "END_OF_FILE" in fixed:
            fixed = fixed.replace("END_OF_FILE", "").rstrip()
        if fixed.strip():
            path.write_text(fixed.rstrip() + "\n", encoding="utf-8")

    return path, last_output or "не удалось запустить", False, max_fix

