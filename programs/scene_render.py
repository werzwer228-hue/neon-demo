#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Отрисовка сцены, придуманной моделью: небо, солнце, горы, вода, лес, птицы."""

from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any, Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFilter


def _rgb(value: str, fallback: Tuple[int, int, int] = (255, 255, 255)) -> Tuple[int, int, int]:
    try:
        raw = str(value).lstrip("#")
        return tuple(int(raw[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except (ValueError, IndexError):
        return fallback


def _mix(a: Tuple[int, int, int], b: Tuple[int, int, int], t: float) -> Tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] * (1 - t) + b[i] * t) for i in range(3))  # type: ignore[return-value]


def _shade(color: Tuple[int, int, int], k: float) -> Tuple[int, int, int]:
    return tuple(max(0, min(255, int(c * k))) for c in color)  # type: ignore[return-value]


def _ridge(width: int, height: int, base_y: float, amp: float, seed: int) -> List[Tuple[int, int]]:
    rnd = random.Random(seed)
    points = []
    phase = rnd.random() * 6.28
    freq = 0.004 + rnd.random() * 0.004
    for x in range(0, width + 8, 8):
        y = base_y - amp * (0.55 + 0.45 * math.sin(x * freq + phase)) - rnd.uniform(0, amp * 0.25)
        points.append((x, int(y)))
    points += [(width, height), (0, height)]
    return points


def render(scene: Dict[str, Any], target: Path, width: int, height: int) -> Path:
    palette = scene.get("palette") or ["#ffd6e9", "#ff9ecb", "#ffe0a8", "#7a1b49", "#2a0d1c"]
    colors = [_rgb(c) for c in palette[:5]]
    while len(colors) < 5:
        colors.append(_shade(colors[-1], 0.7))

    sky_top, sky_bottom, sun_color, land_color, dark_color = colors[:5]
    night = str(scene.get("time") or "").lower() == "night"

    img = Image.new("RGB", (width, height))
    px = img.load()
    for y in range(height):
        t = y / max(1, height - 1)
        color = _mix(sky_top, sky_bottom, t)
        for x in range(width):
            px[x, y] = color

    draw = ImageDraw.Draw(img, "RGBA")

    elements = scene.get("elements") or []
    kinds = [str(e.get("type") or "").lower() for e in elements if isinstance(e, dict)]

    if night or "stars" in kinds:
        rnd = random.Random(7)
        for _ in range(int(width * height / 9000)):
            sx = rnd.randint(0, width)
            sy = rnd.randint(0, int(height * 0.6))
            r = rnd.choice([1, 1, 1, 2])
            draw.ellipse([sx, sy, sx + r, sy + r], fill=(255, 255, 255, rnd.randint(90, 190)))

    sun = next((e for e in elements if isinstance(e, dict) and str(e.get("type")).lower() in ("sun", "moon")), None)
    if sun is not None or "sun" in kinds:
        sun = sun or {"x": 0.5, "y": 0.32, "size": 0.1}
        cx = float(sun.get("x", 0.5)) * width
        cy = float(sun.get("y", 0.32)) * height
        r = float(sun.get("size", 0.1)) * min(width, height)
        glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        for step, alpha in ((2.6, 26), (1.9, 40), (1.4, 60)):
            gd.ellipse([cx - r * step, cy - r * step, cx + r * step, cy + r * step],
                       fill=(sun_color[0], sun_color[1], sun_color[2], alpha))
        glow = glow.filter(ImageFilter.GaussianBlur(max(6, width // 60)))
        img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
        draw = ImageDraw.Draw(img, "RGBA")
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=sun_color + (255,))

        rays = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        rd = ImageDraw.Draw(rays)
        for i in range(7):
            ang = math.radians(200 + i * 24)
            far = max(width, height)
            rd.polygon(
                [(cx, cy),
                 (cx + math.cos(ang - 0.05) * far, cy + math.sin(ang - 0.05) * far),
                 (cx + math.cos(ang + 0.05) * far, cy + math.sin(ang + 0.05) * far)],
                fill=(sun_color[0], sun_color[1], sun_color[2], 22),
            )
        img = Image.alpha_composite(img.convert("RGBA"), rays.filter(ImageFilter.GaussianBlur(8))).convert("RGB")
        draw = ImageDraw.Draw(img, "RGBA")

    if "clouds" in kinds:
        rnd = random.Random(21)
        cloud_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cd = ImageDraw.Draw(cloud_layer)
        count = max(1, min(8, int(next((e.get("count", 4) for e in elements if isinstance(e, dict) and str(e.get("type")).lower() == "clouds"), 4))))
        for _ in range(count):
            cx = rnd.randint(-50, width + 50)
            cy = rnd.randint(int(height * 0.08), int(height * 0.45))
            cw = rnd.randint(width // 10, width // 4)
            alpha = rnd.randint(40, 90)
            for k in range(4):
                ox = cx + rnd.randint(-cw // 2, cw // 2)
                oy = cy + rnd.randint(-cw // 8, cw // 8)
                rr = rnd.randint(cw // 3, cw // 2)
                cd.ellipse([ox - rr, oy - rr // 2, ox + rr, oy + rr // 2],
                           fill=(255, 255, 255, alpha))
        cloud_layer = cloud_layer.filter(ImageFilter.GaussianBlur(max(3, width // 160)))
        img = Image.alpha_composite(img.convert("RGBA"), cloud_layer).convert("RGB")
        draw = ImageDraw.Draw(img, "RGBA")

    mountain_elements = [e for e in elements if isinstance(e, dict) and str(e.get("type")).lower() == "mountains"]
    layers = 3
    if mountain_elements:
        try:
            layers = max(1, min(4, int(mountain_elements[0].get("layers", 3))))
        except (TypeError, ValueError):
            layers = 3
    if mountain_elements or "mountains" in kinds:
        horizon = float((mountain_elements[0] if mountain_elements else {}).get("y", 0.62)) * height
        for layer in range(layers):
            depth = (layer + 1) / layers
            base = horizon * (0.82 + 0.22 * depth)
            amp = height * (0.10 + 0.06 * (1 - depth))
            color = _mix(land_color, sky_bottom, 0.55 - 0.35 * depth)
            color = _shade(color, 0.85 + 0.2 * depth)
            draw.polygon(_ridge(width, height, base, amp, seed=11 + layer), fill=color + (255,))
            ridge = _ridge(width, height, base, amp, seed=11 + layer)
            if layer == layers - 1:
                draw.polygon(ridge, fill=_shade(color, 1.08) + (255,))
                peaks = []
                prev = ridge[0]
                for point in ridge[1:]:
                    if point[1] < prev[1]:
                        prev = point
                        continue
                    if prev[1] < base - amp * 0.55:
                        peaks.append(prev)
                    prev = point
                for px_, py_ in peaks[:12]:
                    cap = amp * 0.18
                    draw.polygon(
                        [(px_ - cap * 0.9, py_ + cap), (px_, py_), (px_ + cap * 0.9, py_ + cap)],
                        fill=(255, 255, 255, 230),
                    )

    water = next((e for e in elements if isinstance(e, dict) and str(e.get("type")).lower() == "water"), None)
    if water is not None or "water" in kinds:
        top = float((water or {}).get("y", 0.72)) * height
        water_color = _mix(land_color, dark_color, 0.55)
        draw.rectangle([0, top, width, height], fill=water_color + (235,))
        rnd = random.Random(31)
        for i in range(26):
            y = top + (height - top) * (i / 26) ** 1.4
            alpha = int(70 * (1 - i / 26))
            draw.line([(0, y), (width, y)], fill=(255, 255, 255, alpha), width=1)
        if sun is not None:
            cx = float(sun.get("x", 0.5)) * width
            for i in range(18):
                y = top + (height - top) * (i / 18)
                w = max(6, width // 14 * (1 - i / 22))
                draw.line([(cx - w, y), (cx + w, y)], fill=(sun_color[0], sun_color[1], sun_color[2], 45), width=3)

    if "trees" in kinds:
        rnd = random.Random(41)
        count = max(1, min(12, int(next((e.get("count", 5) for e in elements if isinstance(e, dict) and str(e.get("type")).lower() == "trees"), 5))))
        base_y = height * 0.86
        for _ in range(count):
            x = rnd.randint(0, width)
            scale = rnd.uniform(0.6, 1.4)
            tree_h = height * 0.12 * scale
            trunk = (60, 38, 28, 255)
            draw.rectangle([x - 2 * scale, base_y - tree_h * 0.25, x + 2 * scale, base_y], fill=trunk)
            for layer in range(3):
                top = base_y - tree_h + layer * tree_h * 0.25
                spread = tree_h * (0.45 - layer * 0.09)
                draw.polygon([(x - spread, top + tree_h * 0.35), (x, top - tree_h * 0.1), (x + spread, top + tree_h * 0.35)],
                             fill=_shade(land_color, 0.55) + (255,))

    if "birds" in kinds:
        rnd = random.Random(51)
        count = max(1, min(9, int(next((e.get("count", 3) for e in elements if isinstance(e, dict) and str(e.get("type")).lower() == "birds"), 3))))
        for _ in range(count):
            bx = rnd.randint(int(width * 0.1), int(width * 0.9))
            by = rnd.randint(int(height * 0.12), int(height * 0.4))
            s = rnd.randint(4, 9)
            draw.arc([bx - s, by - s // 2, bx, by + s // 2], 200, 340, fill=(30, 20, 25, 200), width=2)
            draw.arc([bx, by - s // 2, bx + s, by + s // 2], 200, 340, fill=(30, 20, 25, 200), width=2)

    fog = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fog)
    fd.rectangle([0, int(height * 0.55), width, int(height * 0.72)], fill=(255, 255, 255, 26))
    img = Image.alpha_composite(img.convert("RGBA"), fog.filter(ImageFilter.GaussianBlur(width // 40))).convert("RGB")

    img = img.filter(ImageFilter.GaussianBlur(radius=max(1, width // 400)))

    vignette = Image.new("L", (width, height), 0)
    ImageDraw.Draw(vignette).ellipse(
        [-width * 0.2, -height * 0.2, width * 1.2, height * 1.2], fill=255
    )
    vignette = vignette.filter(ImageFilter.GaussianBlur(width // 9))
    img = Image.composite(img, Image.new("RGB", (width, height), _shade(dark_color, 0.6)), vignette)

    noise = Image.effect_noise((width, height), 16).convert("RGB")
    img = Image.blend(img, noise, 0.035)

    img.save(target, "JPEG", quality=91)
    return target
