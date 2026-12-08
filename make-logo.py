import os, json

HERE = os.path.dirname(os.path.abspath(__file__))
MASK = os.path.join(HERE, "art-mask.txt")
rows = open(MASK, encoding="ascii").read().strip().split("\n")
W, H = map(int, rows[0].split("x"))
grid = rows[1:]
assert len(grid) == H and all(len(r) == W for r in grid), "маска битая"

# viewBox на пикселях ASCII
VB = f"0 0 {W} {H}"

# === 1. Монолитный логотип (один path) ===
def solid_path():
    d = []
    for y in range(H):
        x = 0
        while x < W:
            if grid[y][x] == "1":
                x0 = x
                while x < W and grid[y][x] == "1":
                    x += 1
                d.append(f"M{x0} {y}h{x-x0}v1h-{x-x0}z")
            else:
                x += 1
    return " ".join(d)

# === 2. Печатный арт (моноширинный текст) ===
def art_text(seed="¶"):
    out = []
    for y in range(H):
        line = "".join(seed if c == "1" else " " for c in grid[y]).rstrip()
        out.append(line)
    return "\n".join(out)

# === 3. Цветной SVG с градиентом и помехами (скан-линии) ===
def gradient_svg(size=512, colors=("#ff6fb4", "#7b5cff", "#e05a9c"), bg="none"):
    stops = "".join(
        f'<stop offset="{i/(len(colors)-1):.2f}" stop-color="{c}"/>' for i, c in enumerate(colors)
    )
    lines = []
    for y in range(H):
        for x in range(W):
            if grid[y][x] == "1":
                op = 0.55 + (0.45 if (x + y) % 3 else 0.2)  # скан-линии
                lines.append(f'<rect x="{x}" y="{y}" width="1" height="1" fill="url(#g)" opacity="{op:.2f}"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{VB}" width="{size}" height="{int(size*H/W)}" '
        f'shape-rendering="crispEdges">'
        f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">{stops}</linearGradient></defs>'
        f'<rect width="{W}" height="{H}" fill="{bg}" opacity="0"/>'
        + "".join(lines)
        + "</svg>"
    )

# === 4. Монохром SVG (для фавикона/на светлом) ===
def mono_svg(color="#ffffff"):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{VB}" width="512" height="{int(512*H/W)}" '
        f'shape-rendering="crispEdges"><path fill="{color}" d="{solid_path()}"/></svg>'
    )

os.makedirs(os.path.join(HERE, "assets"), exist_ok=True)

open(os.path.join(HERE, "assets", "logo-werz-gerz.svg"), "w", encoding="utf-8").write(gradient_svg())
open(os.path.join(HERE, "assets", "logo-werz-gerz-mono.svg"), "w", encoding="utf-8").write(mono_svg())
open(os.path.join(HERE, "assets", "logo-werz-gerz-dark.svg"), "w", encoding="utf-8").write(mono_svg("#2a1220"))

# фавикон 32x32 (квадрат с центровкой)
pad = max(W, H)
fx = (pad - W) // 2
fy = (pad - H) // 2
ico = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="'
    f'{-fx} {-fy} {pad} {pad}" width="64" height="64" shape-rendering="crispEdges">'
    '<rect x="' + str(-fx) + '" y="' + str(-fy) + '" width="' + str(pad) + '" height="' + str(pad) + '" rx="6" fill="#1a0e22"/>'
    f'<g transform="translate(0,0)"><path fill="#ff8ac4" d="{solid_path()}"/></g></svg>'
)
open(os.path.join(HERE, "assets", "favicon-werz-gerz.svg"), "w", encoding="utf-8").write(ico)

# === 5. JSON с данными для встраивания без fetch ===
data = {
    "w": W,
    "h": H,
    "viewBox": VB,
    "rows": grid,
    "path": solid_path(),
    "art": art_text("¶"),
    "artAlt": art_text("1"),
}
open(os.path.join(HERE, "assets", "logo-data.js"), "w", encoding="utf-8").write(
    "window.WERZ_LOGO = " + json.dumps(data, ensure_ascii=False) + ";\n"
)

print("OK", W, "x", H, "path len", len(solid_path()))
print(data["art"])
