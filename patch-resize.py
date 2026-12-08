import os

P = r'C:\Users\Лев\Documents\MultiTool\HomeChats\Chat-3\neon-demo\desktop.html'
s = open(P, encoding='utf-8').read()
orig = s

# ---------- 1. CSS для ручек ресайза ----------
old = '.win .body{flex:1;overflow:auto;padding:14px}'
new = ('.win .body{flex:1;overflow:auto;padding:14px}\n'
       '/* ручки масштабирования за углы и края */\n'
       '.win .grip{position:absolute;z-index:5;touch-action:none}\n'
       '.win .grip.nw{left:-4px;top:-4px;width:14px;height:14px;cursor:nwse-resize}\n'
       '.win .grip.ne{right:-4px;top:-4px;width:14px;height:14px;cursor:nesw-resize}\n'
       '.win .grip.sw{left:-4px;bottom:-4px;width:14px;height:14px;cursor:nesw-resize}\n'
       '.win .grip.se{right:-4px;bottom:-4px;width:14px;height:14px;cursor:nwse-resize}\n'
       '.win .grip.n{left:14px;right:14px;top:-3px;height:7px;cursor:ns-resize}\n'
       '.win .grip.s{left:14px;right:14px;bottom:-3px;height:7px;cursor:ns-resize}\n'
       '.win .grip.w{left:-3px;top:14px;bottom:14px;width:7px;cursor:ew-resize}\n'
       '.win .grip.e{right:-3px;top:14px;bottom:14px;width:7px;cursor:ew-resize}\n'
       '.win .grip.corner::after{content:"";position:absolute;right:3px;bottom:3px;width:7px;height:7px;\n'
       '  border-right:2px solid rgba(255,255,255,.45);border-bottom:2px solid rgba(255,255,255,.45);\n'
       '  border-radius:0 0 3px 0;opacity:0;transition:opacity .15s}\n'
       '.win:hover .grip.se::after{opacity:1}\n'
       '.win.resizing{transition:none!important;user-select:none}\n'
       '.win.resizing .body{pointer-events:none}')
assert old in s
s = s.replace(old, new, 1)

# ---------- 2. вставка ручек в разметку окна ----------
old_html = '''    <div class="body"></div>`;
  w.querySelector(".body").innerHTML = content || "";'''
new_html = '''    <div class="body"></div>
    <span class="grip nw corner" data-r="nw"></span>
    <span class="grip n" data-r="n"></span>
    <span class="grip ne corner" data-r="ne"></span>
    <span class="grip e" data-r="e"></span>
    <span class="grip se corner" data-r="se"></span>
    <span class="grip s" data-r="s"></span>
    <span class="grip sw corner" data-r="sw"></span>
    <span class="grip w" data-r="w"></span>`;
  w.querySelector(".body").innerHTML = content || "";'''
assert old_html in s, "разметка окна не найдена"
s = s.replace(old_html, new_html, 1)

# ---------- 3. логика ресайза ----------
anchor = '  if (onMount) onMount(w);\n  return w;\n}'
resize_code = '''  /* ---------- масштабирование за углы и края ---------- */
  const MIN_W = 260, MIN_H = 160;
  w.querySelectorAll(".grip").forEach(g => {
    g.addEventListener("pointerdown", e => {
      e.preventDefault(); e.stopPropagation();
      if (w.dataset.max === "1") {           // если развёрнуто — снимаем максимум
        Object.assign(w.style, w._prev || {});
        w.dataset.max = "0";
      }
      const dir = g.dataset.r;
      const start = {
        x: e.clientX, y: e.clientY,
        left: w.offsetLeft, top: w.offsetTop,
        w: w.offsetWidth, h: w.offsetHeight
      };
      w.classList.add("resizing");
      g.setPointerCapture(e.pointerId);
      focusWin(w);

      const move = ev => {
        const dx = ev.clientX - start.x, dy = ev.clientY - start.y;
        let nw = start.w, nh = start.h, nl = start.left, nt = start.top;

        if (dir.includes("e")) nw = Math.max(MIN_W, start.w + dx);
        if (dir.includes("s")) nh = Math.max(MIN_H, start.h + dy);
        if (dir.includes("w")) {
          nw = Math.max(MIN_W, start.w - dx);
          nl = start.left + (start.w - nw);
          if (nl < -nw + 80) { const fix = (-nw + 80) - nl; nl += fix; nw += fix; }
        }
        if (dir.includes("n")) {
          nh = Math.max(MIN_H, start.h - dy);
          nt = start.top + (start.h - nh);
          if (nt < 30) { const fix = 30 - nt; nt += fix; nh += fix; }
        }
        nw = Math.min(nw, window.innerWidth * 1.4);
        nh = Math.min(nh, window.innerHeight * 1.4);

        w.style.width = nw + "px";
        w.style.height = nh + "px";
        w.style.left = nl + "px";
        w.style.top = nt + "px";
        w.dispatchEvent(new Event("winresize"));
      };
      const up = () => {
        w.classList.remove("resizing");
        g.removeEventListener("pointermove", move);
        g.removeEventListener("pointerup", up);
        g.removeEventListener("pointercancel", up);
        try { w.releasePointerCapture(e.pointerId); } catch(err){}
        w.dispatchEvent(new Event("winresize"));
      };
      g.addEventListener("pointermove", move);
      g.addEventListener("pointerup", up);
      g.addEventListener("pointercancel", up);
    });
  });

'''
assert anchor in s
s = s.replace(anchor, resize_code + anchor, 1)

# ---------- 4. клавиши: сброс размера + бонус ----------
old_kb = '''    if (e.key === "Escape") $$(".win").forEach(w => { if (w.dataset.front === "1") w.remove(); });'''
new_kb = '''    if (e.key === "Escape") {
      const top = $$(".win").filter(w => w.style.display !== "none")
        .sort((a, b) => (+b.style.zIndex || 0) - (+a.style.zIndex || 0))[0];
      if (top) { top.remove(); markRunning(top.id.replace("win-", ""), false); }
    }'''
if old_kb in s:
    s = s.replace(old_kb, new_kb, 1)

# ---------- 5. двойной клик по нижнему углу — сброс к исходному размеру ----------
anchor2 = '  /* ---------- масштабирование за углы и края ---------- */'
reset_code = '''  /* двойной клик по правому нижнему углу — вернуть исходный размер */
  const seGrip = w.querySelector('.grip[data-r="se"]');
  if (seGrip) seGrip.addEventListener("dblclick", e => {
    e.stopPropagation();
    w.style.width = width + "px";
    w.style.height = height + "px";
    w.style.left = Math.max(12, (window.innerWidth - width) / 2) + "px";
    w.style.top = Math.max(40, (window.innerHeight - height) / 2) + "px";
    w.dataset.max = "0";
    w.dispatchEvent(new Event("winresize"));
  });

'''
s = s.replace(anchor2, reset_code + anchor2, 1)

# ---------- 6. ползунок размера в настройках — «все окна» ----------
old_set = '''      <div class="set-row">
        <div><b>Показывать документы</b><small>Открытые окна в доке</small></div>'''
new_set = '''      <div class="set-row">
        <div><b>Масштаб окон</b><small>Тяни за любой угол или край окна</small></div>
        <div class="seg" id="fitAll">
          <button data-fit="1">по размеру</button>
          <button data-fit="2">шире ×1.2</button>
          <button data-fit="3">выше ×1.2</button>
        </div>
      </div>
      <div class="set-row">
        <div><b>Показывать документы</b><small>Открытые окна в доке</small></div>'''
assert old_set in s
s = s.replace(old_set, new_set, 1)

s = s.replace('''      w.querySelectorAll("[data-dr]").forEach(b => b.onclick = () => {''',
'''      w.querySelectorAll("[data-fit]").forEach(b => b.onclick = () => {
        const k = +b.dataset.fit;
        $$(".win").filter(x => x.id !== "win-settings").forEach(x => {
          if (k === 1) {                       // по содержимому
            x.style.width = ""; x.style.height = "";
            x.style.width = Math.max(260, x.scrollWidth + 2) + "px";
            x.style.height = Math.max(160, x.querySelector(".body").scrollHeight + 38) + "px";
          }
          if (k === 2) x.style.width = Math.min(window.innerWidth - 24, x.offsetWidth * 1.2) + "px";
          if (k === 3) x.style.height = Math.min(window.innerHeight - 100, x.offsetHeight * 1.2) + "px";
          x.dataset.max = "0";
          x.dispatchEvent(new Event("winresize"));
        });
        toast("Окна подогнаны");
      });
      w.querySelectorAll("[data-dr]").forEach(b => b.onclick = () => {''', 1)

# ---------- 7. заставляем canvas/редакторы перерисовываться при ресайзе ----------
s = s.replace('''      let draw = false;
      const pos = e => {''',
'''      w.addEventListener("winresize", () => { fit(); });
      let draw = false;
      const pos = e => {''', 1)

open(P, 'w', encoding='utf-8', newline='\n').write(s)
print("ok, байт:", len(s.encode('utf-8')))
for k in ['class="grip nw', 'pointerdown', 'winresize', 'data-fit', 'seGrip']:
    print(k, '→', s.count(k))
