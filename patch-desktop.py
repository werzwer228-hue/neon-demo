import io, os, re

P = r'C:\Users\Лев\Documents\MultiTool\HomeChats\Chat-3\neon-demo\desktop.html'
s = open(P, encoding='utf-8').read()
orig = s

# ---------- 1. меню-бар: логотип вместо ⌘ ----------
old_bar = '<span class="apple" id="appleBtn" title="О системе">⌘</span>'
new_bar = ('<span class="apple" id="appleBtn" title="О системе werz_gerz">'
           '<img src="assets/logo-werz-gerz.svg" alt="werz_gerz"></span>'
           '<span class="item opt" data-act="about">werz_gerz</span>')
assert old_bar in s, "меню-бар не найден"
s = s.replace(old_bar, new_bar)

# ---------- 2. стили логотипа + шрифт ----------
old_css = '.menubar .apple{font-weight:700;font-size:15px;opacity:.95}'
new_css = ('.menubar .apple{display:flex;align-items:center;cursor:pointer;padding:0 2px}\n'
           '.menubar .apple img{height:17px;width:auto;display:block;'
           'filter:drop-shadow(0 1px 3px rgba(0,0,0,.45))}\n'
           '.menubar .brandname{font-weight:700;letter-spacing:-.02em}'
           '@import url("https://fonts.googleapis.com/css2?family=Unbounded:wght@400;600;700;900&display=swap");\n'
           ':root{--werz-font:"Unbounded","Segoe UI Variable Display","Segoe UI",sans-serif}\n'
           'body{font-family:"Segoe UI Variable Display","Segoe UI",Roboto,sans-serif}\n'
           '.win .title,.bigclock,.calc .out,h3{font-family:var(--werz-font);letter-spacing:-.02em}\n'
           '.logo-xl{display:block;width:min(100%,420px);margin:0 auto 6px;'
           'filter:drop-shadow(0 10px 26px rgba(0,0,0,.45)) drop-shadow(0 0 30px rgba(224,90,156,.35))}\n'
           '.art-pre{font:11px/11px "JetBrains Mono","Cascadia Mono",Consolas,monospace;'
           'color:#ff8ac4;text-shadow:0 0 12px rgba(255,110,180,.5);margin:0;overflow:auto;'
           'background:rgba(0,0,0,.35);border-radius:10px;padding:12px;user-select:text;white-space:pre}\n'
           '.spec{display:grid;grid-template-columns:auto 1fr;gap:6px 14px;font-size:12.5px;margin:12px 0}\n'
           '.spec b{color:rgba(255,255,255,.55);font-weight:500}\n'
           '.spec span{text-align:right;font-variant-numeric:tabular-nums}')
assert old_css in s
s = s.replace(old_css, new_css)

# ---------- 3. окно «О системе» ----------
start = s.index('  $("#appleBtn").onclick = () => makeWindow({')
end = s.index('/* ---------- инициализация ---------- */')
new_about = '''  $("#appleBtn").onclick = openAbout;
}

function openAbout(){
  const nav = navigator;
  const mem = performance.memory;
  const rows = [
    ["Название", "werz_gerz"],
    ["Версия", "desktop 2.0"],
    ["Сборка", "web / статическая"],
    ["Платформа", nav.platform || "—"],
    ["Движок", (nav.userAgent.match(/(Chrome|Firefox|Safari|Edg)\\/[\\d.]+/) || ["—"])[0]],
    ["Язык", nav.language || "—"],
    ["Ядра", String(nav.hardwareConcurrency || "—")],
    ["Экран", window.innerWidth + "×" + window.innerHeight + " @" + (window.devicePixelRatio || 1)],
    ["Память JS", mem ? (mem.usedJSHeapSize / 1048576).toFixed(1) + " / " +
      (mem.jsHeapSizeLimit / 1048576).toFixed(0) + " МБ" : "недоступно"],
    ["Часовой пояс", Intl.DateTimeFormat().resolvedOptions().timeZone || "—"],
    ["Сеть", nav.onLine ? "онлайн" : "офлайн"],
    ["Иконок", String($$(".icon").length)],
    ["Хранилище", (() => { let n = 0; try { for (const k in localStorage) if (k.startsWith("werz.")) n++; } catch(e){} return n + " записей"; })()]
  ];
  makeWindow({
    id: "about", title: "О системе", width: 560, height: 520,
    content: `<div style="text-align:center">
        <img class="logo-xl" src="assets/logo-werz-gerz.svg" alt="werz_gerz">
        <p style="color:rgba(255,255,255,.6);font-size:12.5px;margin:0 0 4px">рабочий стол в браузере · папки, заметки, инструменты</p>
      </div>
      <div class="spec">
        ${rows.map(([k, v]) => `<b>${k}</b><span>${v}</span>`).join("")}
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px">
        <button class="btn" id="abArt">Показать арт</button>
        <button class="btn" id="abCopy">Скопировать арт</button>
        <button class="btn" id="abSave">Скачать логотип</button>
      </div>
      <div id="artBox" style="display:none"><pre class="art-pre" id="artPre"></pre></div>`,
    onMount(w){
      const data = window.WERZ_LOGO;
      const artEl = w.querySelector("#artPre");
      if (data) artEl.textContent = data.art;
      w.querySelector("#abArt").onclick = () => {
        const box = w.querySelector("#artBox");
        box.style.display = box.style.display === "none" ? "block" : "none";
      };
      w.querySelector("#abCopy").onclick = async () => {
        try { await navigator.clipboard.writeText(data ? data.art : ""); toast("Арт скопирован"); }
        catch(e){ toast("Не удалось скопировать"); }
      };
      w.querySelector("#abSave").onclick = () => {
        const a = document.createElement("a");
        a.href = "assets/logo-werz-gerz.svg";
        a.download = "werz-gerz-logo.svg";
        a.click();
      };
    }
  });
}

'''
s = s[:start] + new_about + s[end:]

# ---------- 4. подключение данных логотипа ----------
s = s.replace('<script>\nconst $ = s => document.querySelector(s);',
              '<script src="assets/logo-data.js"></script>\n<script>\nconst $ = s => document.querySelector(s);')

# ---------- 5. иконка «О системе» на рабочем столе ----------
s = s.replace('{ id: "settings", label: "Настройки", icon: "settings", act: openSettings },',
              '{ id: "settings", label: "Настройки", icon: "settings", act: openSettings },\n'
              '  { id: "about", label: "О системе", icon: "info", act: openAbout },')
s = s.replace('const MENU = {\n  search: openSearch, notes: openNotes, settings: openSettings, monitor: openMonitor\n};',
              'const MENU = {\n  search: openSearch, notes: openNotes, settings: openSettings,\n  monitor: openMonitor, about: openAbout\n};')

# ---------- 6. title + favicon ----------
s = s.replace('<title>werz desktop</title>', '<title>werz_gerz desktop</title>')
s = s.replace('<meta name="viewport" content="width=device-width,initial-scale=1">',
              '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
              '<link rel="icon" type="image/svg+xml" href="assets/favicon-werz-gerz.svg">')

assert s != orig
open(P, 'w', encoding='utf-8', newline='\n').write(s)
print("desktop.html обновлён, байт:", len(s.encode('utf-8')))
print("openAbout:", s.count("openAbout"))
print("logo-data:", "logo-data.js" in s)
