import re, os, json, subprocess, sys

P = r'C:\Users\Лев\Documents\MultiTool\HomeChats\Chat-3\neon-demo\desktop.html'
s = open(P, encoding='utf-8').read()

js = "".join(re.findall(r'<script>([\s\S]*?)</script>', s))
out = r'C:\Users\A04D~1\AppData\Local\Temp\gigatool\d.js'
open(out, 'w', encoding='utf-8').write(js)
print("js length", len(js))

# грубая проверка парности скобок вне строк/комментариев
def balance(src):
    stack = []
    i = 0
    n = len(src)
    pairs = {')': '(', ']': '[', '}': '{'}
    state = None
    tpl = 0
    while i < n:
        c = src[i]
        if state == "'" or state == '"':
            if c == '\\':
                i += 2; continue
            if c == state:
                state = None
            i += 1; continue
        if state == '`':
            if c == '\\':
                i += 2; continue
            if c == '`':
                state = None
            i += 1; continue
        if c == '/' and i + 1 < n and src[i+1] == '/':
            j = src.find('\n', i)
            i = n if j < 0 else j
            continue
        if c == '/' and i + 1 < n and src[i+1] == '*':
            j = src.find('*/', i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in "'\"`":
            state = c; i += 1; continue
        if c in '([{':
            stack.append((c, i))
        elif c in ')]}':
            if not stack or stack[-1][0] != pairs[c]:
                return f"несбалансированная скобка {c} на позиции {i}: {src[max(0,i-60):i+20]!r}"
            stack.pop()
        i += 1
    if stack:
        c, pos = stack[-1]
        return f"не закрыта {c} на позиции {pos}: {src[max(0,pos-80):pos+40]!r}"
    return "ok"

print(balance(js))

# ключевые проверки
checks = {
    "openAbout определён": "function openAbout()" in js,
    "appleBtn → openAbout": "$(\"#appleBtn\").onclick = openAbout" in js,
    "WERZ_LOGO используется": "window.WERZ_LOGO" in js,
    "иконка От системе": 'id: "about", label: "О системе"' in js,
    "меню about": "about: openAbout" in js,
    "logo-data подключён": 'src="assets/logo-data.js"' in s,
    "логотип в баре": 'logo-werz-gerz.svg' in s,
    "шрифт Unbounded": "Unbounded" in s,
}
for k, v in checks.items():
    print(("OK  " if v else "FAIL"), k)
