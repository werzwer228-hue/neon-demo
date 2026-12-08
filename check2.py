import re, sys

P = r'C:\Users\Лев\Documents\MultiTool\HomeChats\Chat-3\neon-demo\desktop.html'
s = open(P, encoding='utf-8').read()
js = "".join(re.findall(r'<script>([\s\S]*?)</script>', s))


def balance(src):
    stack, i, n = [], 0, len(src)
    pairs = {')': '(', ']': '[', '}': '{'}
    state = None
    tpl_depth = 0
    while i < n:
        c = src[i]
        if state in ("'", '"'):
            if c == '\\':
                i += 2; continue
            if c == state:
                state = None
            i += 1; continue
        if state == '`':
            if c == '\\':
                i += 2; continue
            if c == '`' and tpl_depth == 0:
                state = None
            i += 1; continue
        if c == '/' and i + 1 < n and src[i + 1] == '/':
            j = src.find('\n', i)
            i = n if j < 0 else j; continue
        if c == '/' and i + 1 < n and src[i + 1] == '*':
            j = src.find('*/', i + 2)
            i = n if j < 0 else j + 2; continue
        # регулярное выражение: эвристика — после ( , = : [ ! & | ? { }
        if c == '/':
            prev = src[:i].rstrip()[-1:] if i else ''
            if prev in ('', '(', ',', '=', ':', '[', '!', '&', '|', '?', '{', '}', ';', '\n'):
                j = i + 1
                in_cls = False
                while j < n:
                    ch = src[j]
                    if ch == '\\':
                        j += 2; continue
                    if ch == '[':
                        in_cls = True
                    elif ch == ']':
                        in_cls = False
                    elif ch == '/' and not in_cls:
                        break
                    elif ch == '\n':
                        break
                    j += 1
                i = j + 1
                while i < n and src[i].isalpha():
                    i += 1
                continue
        if c in "'\"`":
            state = c; i += 1; continue
        if c in '([{':
            stack.append((c, i))
        elif c in ')]}':
            if not stack or stack[-1][0] != pairs[c]:
                return f"BAD {c} @ {i}: {src[max(0, i-70):i+25]!r}"
            stack.pop()
        i += 1
    if stack:
        c, pos = stack[-1]
        return f"UNCLOSED {c} @ {pos}: {src[max(0, pos-90):pos+30]!r}"
    return "ok"


print("js bytes:", len(js))
print(balance(js))

# шаблонные строки с ${...} внутри — проверим, что их количество нечётное/чётное корректно
print("backticks:", js.count('`'))
