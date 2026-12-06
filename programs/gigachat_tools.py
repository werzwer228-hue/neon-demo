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
import subprocess
import sys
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


def _english_prompt(client: GigaChatClient, prompt: str) -> str:
    """Превращает русскую просьбу в подробный английский промпт для FLUX."""
    try:
        text = client.complete(
            [
                {
                    "role": "system",
                    "content": (
                        "Ты промпт-инженер для генератора изображений FLUX. "
                        "Из запроса пользователя сделай один подробный английский промпт: "
                        "главный объект, все предметы и их взаимодействие, окружение, время суток, свет, ракурс, стиль. "
                        "Без кавычек, без пояснений, не больше 60 слов."
                    ),
                },
                {"role": "user", "content": prompt},
            ]
        ).strip()
    except Exception:  # noqa: BLE001
        return prompt
    line = next((item.strip() for item in text.splitlines() if item.strip()), "")
    line = line.strip('"').strip("'")
    return line or prompt


def _save_image(data: bytes, target: Path) -> Path:
    """Сохраняет картинку как JPEG, конвертируя webp/png при необходимости."""
    from PIL import Image

    image = Image.open(io.BytesIO(data)).convert("RGB")
    image.save(target, "JPEG", quality=92)
    return target


def _hf_token() -> str:
    """Бесплатный токен Hugging Face из настроек, если пользователь его вставил."""
    try:
        from gigachat_agent import meta_get, open_db

        conn = open_db()
        try:
            return (meta_get(conn, "hf_token") or "").strip()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return ""


def _flux_space(prompt: str, target: Path, width: int, height: int) -> Path:
    """FLUX.1-schnell на Hugging Face Spaces — без ключа и регистрации."""
    from gradio_client import Client

    width = max(256, min(1024, int(width) // 16 * 16))
    height = max(256, min(1024, int(height) // 16 * 16))
    token = _hf_token()
    client = Client("black-forest-labs/FLUX.1-schnell", verbose=False, hf_token=token or None)
    result = client.predict(
        prompt=prompt,
        seed=random.randint(1, 2**31 - 1),
        randomize_seed=True,
        width=width,
        height=height,
        num_inference_steps=4,
        api_name="/infer",
    )
    path = result[0] if isinstance(result, (list, tuple)) else result
    data = Path(str(path)).read_bytes()
    if len(data) < 5000:
        raise AgentError("FLUX вернул пустую картинку")
    return _save_image(data, target)


def _pollinations(prompt: str, target: Path, width: int, height: int) -> Path:
    """Бесплатный сервис pollinations: работает без ключа, если указать referrer."""
    from PIL import Image

    last_error = ""
    models = ("", "flux", "sana")
    for model in models:
        for attempt in range(2):
            suffix = f"&model={model}" if model else ""
            url = (
                "https://image.pollinations.ai/prompt/"
                + urllib.parse.quote(prompt)
                + f"?width={width}&height={height}&nologo=true&referrer=multitool"
                + f"&seed={random.randint(1, 999999)}{suffix}"
            )
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            try:
                with urllib.request.urlopen(req, context=ssl.create_default_context(), timeout=150) as resp:
                    data = resp.read()
            except Exception as exc:  # noqa: BLE001
                last_error = str(exc)
                time.sleep(6)
                continue
            if len(data) < 5000:
                last_error = "сервис вернул пустой ответ"
                continue
            image = Image.open(io.BytesIO(data)).convert("RGB")
            w, h = image.size
            image = image.crop((0, 0, w, max(64, h - 46)))
            image.save(target, "JPEG", quality=92)
            return target

    raise AgentError(f"сеть: {last_error}")


def smart_image(
    client: GigaChatClient,
    prompt: str,
    target_dir: Path,
    width: int = 1024,
    height: int = 1024,
) -> Path:
    """Картинка по запросу: FLUX, затем pollinations. Без пятен-заглушек."""
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{_stamp()}-image.jpg"
    english = _english_prompt(client, prompt)

    errors = []
    try:
        return _flux_space(english, target, width, height)
    except Exception as exc:  # noqa: BLE001
        text = str(exc)
        if "ZeroGPU" in text or "quota" in text.lower():
            text = (
                "бесплатная квота FLUX на этот час исчерпана. "
                "Вставь бесплатный токен Hugging Face в настройках ⚙ (поле «токен HF») — квота станет больше"
            )
        errors.append(f"FLUX: {text}")
    try:
        return _pollinations(english, target, width, height)
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))

    raise AgentError(
        "Генератор картинок сейчас недоступен: "
        + " | ".join(errors)
        + ". Попробуй ещё раз через минуту."
    )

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


def edit_image(src: Path, instruction: str, target_dir: Path) -> Path:
    """Правит готовую картинку по текстовой просьбе: свет, контраст, поворот и т.д."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    src = Path(src)
    if not src.exists():
        raise AgentError(f"нет файла {src}")

    low = instruction.lower()
    strong = any(word in low for word in ("сильнее", "намного", "сильно", "очень", "ещё", "еще"))
    k = 1.6 if strong else 1.3

    def has(*words) -> bool:
        return any(word in low for word in words)

    img = Image.open(src).convert("RGB")
    changed = False

    if has("светлее", "ярче", "посветлее", "осветл", "lighten", "brighter"):
        img = ImageEnhance.Brightness(img).enhance(k)
        changed = True
    if has("темнее", "затемн", "темней", "darken", "darker"):
        img = ImageEnhance.Brightness(img).enhance(1 / k)
        changed = True
    if has("контрастнее", "контраст", "contrast"):
        img = ImageEnhance.Contrast(img).enhance(k)
        changed = True
    if has("насыщенн", "цветастее", "saturat"):
        img = ImageEnhance.Color(img).enhance(k)
        changed = True
    if has("блёкл", "блекл", "тускл"):
        img = ImageEnhance.Color(img).enhance(0.6)
        changed = True
    if has("чёрно-бел", "черно-бел", "чб", "ч/б", "grayscale", "монохром"):
        img = ImageOps.grayscale(img).convert("RGB")
        changed = True
    if has("размыт", "размой", "блюр", "мягче", "blur"):
        img = img.filter(ImageFilter.GaussianBlur(2.5))
        changed = True
    if has("резче", "резкость", "чётче", "четче", "sharpen"):
        img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=180, threshold=2))
        changed = True
    if has("теплее", "тёплый", "теплый", "warm"):
        r, g, b = img.split()
        img = Image.merge(
            "RGB",
            (
                r.point(lambda v: min(255, int(v * 1.12))),
                g,
                b.point(lambda v: int(v * 0.9)),
            ),
        )
        changed = True
    if has("холоднее", "холодный", "cool"):
        r, g, b = img.split()
        img = Image.merge(
            "RGB",
            (
                r.point(lambda v: int(v * 0.92)),
                g,
                b.point(lambda v: min(255, int(v * 1.12))),
            ),
        )
        changed = True

    if has("поверни", "повернуть", "rotate"):
        if has("180") or has("переверни"):
            img = img.rotate(180)
        elif has("влево", "-90", "против"):
            img = img.rotate(90, expand=True)
        else:
            img = img.rotate(-90, expand=True)
        changed = True
    elif has("переверни", "отрази", "зеркал", "flip"):
        img = ImageOps.mirror(img)
        changed = True

    if has("уменьш", "shrink"):
        img.thumbnail((max(64, img.width * 7 // 10), max(64, img.height * 7 // 10)))
        changed = True
    if has("увелич", "крупнее", "zoom"):
        img = img.resize(
            (min(2400, img.width * 2), min(2400, img.height * 2)),
            Image.LANCZOS,
        )
        changed = True

    if not changed:
        raise AgentError(
            "Пока умею править так: светлее/темнее, контраст, насыщенность, чёрно-белое, "
            "размытие, резкость, теплее/холоднее, поворот, отражение, уменьшить/увеличить."
        )

    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    base = f"{_stamp()}-{src.stem}-edit"
    out = target_dir / f"{base}.jpg"
    index = 2
    while out.exists():
        out = target_dir / f"{base}-{index}.jpg"
        index += 1
    img.save(out, "JPEG", quality=92)
    return out


def generate_image(client: GigaChatClient, prompt: str, target_dir: Path, width: int = 1024, height: int = 1024) -> Path:
    return smart_image(client, prompt, target_dir, width, height)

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


CODE_START = re.compile(r"^(import |from |def |class |#|@|if |print\(|for |while |try:|async def |return |raise |yield |assert |with |del |global |await |x = |[A-Za-z_][\w\.]*\s*=)")


PROSE_RE = re.compile(r"[А-Яа-яЁё]{3,}")
CODE_TOKEN_RE = re.compile(r"[=()\[\]{};]|->|::")


def _is_prose(line: str) -> bool:
    """Похоже ли на человеческий текст, а не на строку кода."""
    text = line.strip()
    if not text or CODE_START.match(text):
        return False
    if not PROSE_RE.search(text):
        return False
    return not CODE_TOKEN_RE.search(text)


def _trim_to_compilable(lines: list, limit: int = 80) -> list:
    """Срезает вступительные строки, пока файл не станет компилироваться."""
    lines = list(lines)
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and _is_prose(lines[0]) and limit > 0:
        lines.pop(0)
        while lines and not lines[0].strip():
            lines.pop(0)
        limit -= 1

    for _ in range(limit):
        if not lines:
            return lines
        code = "\n".join(lines)
        try:
            compile(code, "<generated>", "exec")
            return lines
        except SyntaxError as exc:
            idx = (exc.lineno or 1) - 1
            if 0 <= idx < len(lines) and _is_prose(lines[idx]):
                del lines[idx]
                continue
            if idx == 0 and len(lines) > 1:
                lines.pop(0)
                continue
            break
    return lines


MARKUP_START = re.compile(
    r"^(<|\{|//|/\*|import |const |let |var |function |class |package |#include|def |from |#|<!--)",
)


def _trim_prose(lines: list, limit: int = 40) -> list:
    """Срезает вступление у html/css/js/bat: оставляет строки от первого кода."""
    lines = list(lines)
    while lines and not lines[0].strip():
        lines.pop(0)
    for _ in range(limit):
        if not lines:
            return lines
        first = lines[0].strip()
        if MARKUP_START.match(first) or re.search(r"[=({;<>@]", first) or not _is_prose(lines[0]):
            return lines
        lines.pop(0)
    return lines


def sanitize_code(text: str, suffix: str = ".py") -> str:
    """Оставляет в ответе модели только код, выкидывая вступление и markdown."""
    body = clean_model_text(text or "")
    fence = re.search(r"```[a-zA-Z0-9+#._-]*[ \t]*\r?\n(.*?)(?:```|\Z)", body, re.S)
    if fence and fence.group(1).strip():
        body = fence.group(1)
    else:
        body = body.replace("```", "")

    lines = body.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)

    if suffix.lower() == ".py":
        lines = _trim_to_compilable(lines)
    else:
        lines = _trim_prose(lines)

    code = "\n".join(lines).strip("\n")
    return code + "\n" if code.strip() else ""


def extract_code(text: str, suffix: str = ".py") -> str:
    """Совместимость: раньше извлечение кода называлось так."""
    return sanitize_code(text, suffix)


def run_script(path: Path, timeout: int = 180) -> tuple:
    """Запускает файл и возвращает (вывод, код возврата)."""
    suffix = path.suffix.lower()
    if suffix == ".py":
        cmd = [sys.executable, str(path)]
    elif suffix == ".bat":
        cmd = ["cmd", "/c", str(path)]
    elif suffix == ".js":
        cmd = ["node", str(path)]
    else:
        return "", 0

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(path.parent),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError:
        return f"Не найдена программа для запуска {suffix}", 1
    except subprocess.TimeoutExpired:
        return f"Программа не завершилась за {timeout} секунд", 1

    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if err:
        out = (out + "\n" + err).strip()
    return out, proc.returncode


def _code_name(description: str) -> str:
    """Читаемое имя файла по смыслу запроса."""
    low = description.lower()
    pairs = [
        ("игр", "game"), ("game", "game"),
        ("калькул", "calculator"), ("calculator", "calculator"),
        ("бот", "bot"), ("bot", "bot"),
        ("сайт", "site"), ("site", "site"),
        ("парсер", "parser"), ("parser", "parser"),
        ("конвертер", "converter"),
        ("таймер", "timer"), ("заметк", "notes"),
        ("скрипт", "script"), ("script", "script"),
        ("программ", "app"), ("приложени", "app"), ("app", "app"),
    ]
    for key, name in pairs:
        if key in low:
            return name
    words = re.findall(r"[A-Za-z]{3,}", description)
    return words[0].lower() if words else "app"


def bat_dir(conn) -> Path:
    """Папка для .bat: «залупа» на диске, иначе домашняя или рабочий стол."""
    raw = meta_get(conn, "dir_bat")
    candidates = [Path(raw)] if raw else []
    candidates.append(Path("C:/залупа"))
    candidates.append(Path.home() / "залупа")
    candidates.append(Path.home() / "Desktop" / "залупа")
    for path in candidates:
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / ".probe"
            probe.write_text("x", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return path
        except OSError:
            continue
    return folder(conn, "code")


def code_agent(
    client: GigaChatClient,
    description: str,
    target_dir: Path,
    max_fix: int = 3,
    progress=None,
    ext: str = "",
) -> tuple:
    """Пишет код, запускает его и исправляет ошибки по тексту вывода."""
    notify = progress or (lambda message: None)
    low = description.lower()
    if ext:
        suffix = ext if ext.startswith(".") else "." + ext
    elif "html" in low or "сайт" in low or "страниц" in low:
        suffix = ".html"
    elif "javascript" in low or "js" in low.split():
        suffix = ".js"
    elif "bat" in low or "bat-файл" in low:
        suffix = ".bat"
    else:
        suffix = ".py"

    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{_stamp()}-{_code_name(description)}{suffix}"

    if suffix == ".bat":
        description = "Создай рабочий .bat-файл для Windows: только команды cmd, без Python. " + description
    notify("пишу код…")
    ask_code(client, description, path)

    if suffix == ".bat":
        current = path.read_text(encoding="utf-8", errors="replace")
        looks_python = ("#!/usr/bin/env python" in current) or current.lstrip().startswith(("import ", "from ", "print("))
        has_cmd = re.search(r"@echo|\becho\b|\bset\b|\bif\b|\bgoto\b|\bstart\b|\bcall\b", current, re.I)
        if looks_python or not has_cmd:
            fixed = client.complete(
                [
                    {"role": "system", "content": "Пиши только командные .bat-файлы для Windows. Никакого Python, никаких пояснений."},
                    {"role": "user", "content": description},
                ]
            )
            batch = sanitize_code(clean_model_text(fixed), ".bat")
            if batch.strip():
                path.write_text(batch, encoding="utf-8")

    attempts = 0
    output = ""
    ok = True
    if suffix in (".py", ".js", ".bat"):
        for attempts in range(max_fix + 1):
            notify("запускаю…" if attempts == 0 else f"исправляю ошибку, попытка {attempts + 1}…")
            output, code = run_script(path)
            if code == 0:
                break
            if attempts == max_fix:
                ok = False
                break
            current = path.read_text(encoding="utf-8", errors="replace")
            fixed = client.complete(
                [
                    {"role": "system", "content": CODE_FIX_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            f"Файл {path.name} не работает.\n\n"
                            f"Ошибка:\n{output[:3000]}\n\n"
                            f"Код:\n{current[:12000]}\n\n"
                            "Верни исправленный код целиком, без пояснений."
                        ),
                    },
                ]
            )
            new_code = sanitize_code(clean_model_text(fixed), suffix)
            if not new_code.strip():
                ok = False
                break
            path.write_text(new_code, encoding="utf-8")

    return path, output, ok, attempts

def ask_code(client: GigaChatClient, description: str, target: Path, max_parts: int = 40) -> Path:
    messages = [
        {"role": "system", "content": CODE_PROMPT},
        {"role": "user", "content": description},
    ]
    buffer = ""
    for _ in range(max_parts):
        text = clean_model_text(client.complete(messages))
        if not text:
            break
        if "END_OF_FILE" in text:
            text = text.replace("END_OF_FILE", "").rstrip()
        if text:
            buffer += ("\n" if buffer else "") + text
        if len(text) < 400:
            break
        messages = [
            {"role": "system", "content": CODE_PROMPT},
            {"role": "user", "content": description},
            {"role": "assistant", "content": text[-4000:]},
            {"role": "user", "content": "Продолжи файл ровно с места обрыва: без повторов, без пояснений. Если файл завершён — ответь END_OF_FILE."},
        ]

    code = extract_code(buffer, target.suffix)
    if not code.strip():
        strict = client.complete(
            [
                {"role": "system", "content": "Ты пишешь готовый к запуску код. Ответь ТОЛЬКО кодом: без вступлений, пояснений и markdown."},
                {"role": "user", "content": description},
            ]
        )
        code = sanitize_code(clean_model_text(strict), target.suffix)
    if not code.strip():
        raise AgentError("Модель не вернула код — попробуй переформулировать запрос.")

    prepared = sanitize_code(code, target.suffix)
    if prepared.strip():
        code = prepared

    if target.suffix == ".py":
        try:
            compile(code, str(target), "exec")
        except SyntaxError as exc:
            fixed = client.complete(
                [
                    {"role": "system", "content": CODE_FIX_PROMPT},
                    {"role": "user", "content": f"Верни только код без пояснений.\n\n{code[:14000]}\n\nОшибка: {exc}"},
                ]
            )
            repaired = sanitize_code(clean_model_text(fixed), target.suffix)
            if repaired.strip():
                code = repaired
            try:
                compile(code, str(target), "exec")
            except SyntaxError as second:
                raise AgentError(f"Не удалось собрать код: {second}") from second

    target.write_text(code.rstrip() + "\n", encoding="utf-8")
    return target
