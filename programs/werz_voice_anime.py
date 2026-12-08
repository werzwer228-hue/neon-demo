"""werz_voice_anime — полноэкранный голосовой ассистент с аниме-анимацией.

Запуск: werz_voice_anime.py (или собранный exe).
Голос: Edge TTS ru-RU-SvetlanaNeural с приподнятым тоном (милый аниме-тембр).
Ввод: голос (Google Speech через SpeechRecognition) либо текст внизу окна.

Управление:
  клик по экрану / пробел — начать или прервать разговор
  Ctrl+T                  — переключить голосовой/текстовый ввод
  Esc                     — закрыть
"""

from __future__ import annotations

import asyncio
import json
import os
import queue
import random
import struct
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import edge_tts
import pygame
import tkinter as tk

try:
    import speech_recognition as sr
    HAS_SR = True
except Exception:
    sr = None
    HAS_SR = False


def _ca_path() -> Path:
    """Ищет сертификат рядом с exe, в _MEIPASS или рядом со скриптом."""
    candidates = []
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidates.append(Path(base) / "russian_trusted_root_ca.pem")
    exe_dir = Path(sys.executable).parent
    candidates.append(exe_dir / "russian_trusted_root_ca.pem")
    candidates.append(Path(__file__).with_name("russian_trusted_root_ca.pem"))
    candidates.append(Path(__file__).resolve().parent / "russian_trusted_root_ca.pem")
    for c in candidates:
        if c.exists():
            return c
    return candidates[-1]


OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
CHAT_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"
CREDENTIALS = (
    "MDFhMTliZGMtNWExOC03OWIwLTlkMTktNTBhOTdjNzkzMzkwOmY0MGYyZTc0LTNmZGQtNDgyYi04Njc1LTY0YWJmY2Y2OTZiYg=="
)
VOICE = "ru-RU-SvetlanaNeural"
RATE = "-14%"
PITCH = "+28Hz"

PERSONA = (
    "Ты милая аниме-девушка-ассистент. Отвечай по-русски, тепло и живо, "
    "максимум три-четыре короткие фразы. Без markdown, без списков, без кода, "
    "без эмодзи. Только обычная речь, которую можно прочитать голосом вслух."
)

C_BG = "#0a0614"
C_BG2 = "#1a0a2a"
C_PINK = "#ff9ad5"
C_LILAC = "#b48cff"
C_ICE = "#9ad8ff"


@dataclass
class Convo:
    messages: list = field(default_factory=list)

    def add(self, role: str, text: str) -> None:
        self.messages.append({"role": role, "content": text})
        if len(self.messages) > 16:
            del self.messages[: len(self.messages) - 16]


# ----------------------------------------------------------------- GigaChat
_token_cache = {"value": "", "until": 0.0}


def gigachat_token() -> str:
    now = time.time()
    if _token_cache["value"] and now < _token_cache["until"] - 60:
        return _token_cache["value"]
    import ssl

    ctx = ssl.create_default_context()
    ca = _ca_path()
    if ca.exists():
        try:
            ctx.load_verify_locations(cafile=str(ca))
        except Exception:
            pass

    body = "scope=GIGACHAT_API_PERS".encode()
    req = urllib.request.Request(
        OAUTH_URL,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Basic {CREDENTIALS}",
            "RqUID": str(uuid.uuid4()),
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
        data = json.loads(resp.read().decode())
    _token_cache["value"] = data["access_token"]
    _token_cache["until"] = data.get("expires_at", (now + 1500) * 1000) / 1000
    return _token_cache["value"]


def gigachat_answer(convo: Convo) -> str:
    import ssl

    ctx = ssl.create_default_context()
    ca = _ca_path()
    if ca.exists():
        try:
            ctx.load_verify_locations(cafile=str(ca))
        except Exception:
            pass

    payload = {
        "model": "GigaChat",
        "messages": [{"role": "system", "content": PERSONA}, *convo.messages],
        "temperature": 0.75,
        "max_tokens": 600,
    }
    req = urllib.request.Request(
        CHAT_URL,
        data=json.dumps(payload).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {gigachat_token()}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=90, context=ctx) as resp:
        data = json.loads(resp.read().decode())
    return data["choices"][0]["message"]["content"].strip()


# ----------------------------------------------------------------- Edge TTS
async def _synth(text: str, path: str) -> None:
    communicate = edge_tts.Communicate(text, VOICE, rate=RATE, pitch=PITCH)
    await communicate.save(path)


def synthesize(text: str) -> Optional[str]:
    path = os.path.join(tempfile.gettempdir(), f"werz_voice_{int(time.time() * 1000)}.mp3")
    try:
        asyncio.run(_synth(text, path))
        return path if os.path.getsize(path) > 500 else None
    except Exception:
        traceback.print_exc()
        return None


# ----------------------------------------------------------------- UI
class AnimeVoiceApp:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("werz voice")
        self.root.attributes("-fullscreen", True)
        self.root.configure(bg=C_BG)
        self.root.attributes("-topmost", True)

        self.W = self.root.winfo_screenwidth()
        self.H = self.root.winfo_screenheight()

        self.canvas = tk.Canvas(
            self.root, width=self.W, height=self.H, bg=C_BG, highlightthickness=0
        )
        self.canvas.pack(fill="both", expand=True)

        pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=512)
        pygame.mixer.music.set_volume(1.0)

        self.convo = Convo()
        self.busy = False
        self.listening = False
        self.speaking = False
        self.voice_mode = True

        self.phase = 0.0
        self.blink = 0.0
        self.next_blink = 2.0
        self.amplitude = 0.0
        self.target_amp = 0.0
        self.rings = []  # [(radius, alpha)]

        self.status = tk.StringVar(value="нажми, чтобы начать")
        self.caption = ""

        self.voice_queue: queue.Queue = queue.Queue()
        threading.Thread(target=self._voice_worker, daemon=True).start()

        self.canvas.bind("<Button-1>", lambda e: self.on_click())
        self.root.bind("<space>", lambda e: self.on_click())
        self.root.bind("<Escape>", lambda e: self.root.destroy())
        self.root.bind("<Control-t>", self.toggle_input)

        self._build_text_input()
        self._animate()

    # ---------- текстовый ввод ----------
    def _build_text_input(self) -> None:
        self.entry_frame = tk.Frame(self.root, bg=C_BG2, bd=0)
        self.entry = tk.Entry(
            self.entry_frame,
            font=("Segoe UI", 18),
            bg=C_BG2,
            fg="#ffffff",
            insertbackground=C_PINK,
            relief="flat",
            bd=0,
        )
        self.entry.pack(fill="x", padx=24, pady=12)
        self.entry.bind("<Return>", self.on_text_submit)
        self.entry_frame.place_forget()

    def toggle_input(self, _event=None) -> None:
        self.voice_mode = not self.voice_mode
        if self.voice_mode:
            self.entry_frame.place_forget()
            self.status.set("голосовой ввод")
        else:
            self.entry_frame.place(relx=0.1, rely=0.86, relwidth=0.8, height=60)
            self.entry.focus_set()
            self.status.set("текстовый ввод — Ctrl+T обратно")

    # ---------- анимация ----------
    def _animate(self) -> None:
        self.phase += 0.028
        self.amplitude += (self.target_amp - self.amplitude) * 0.18
        self.target_amp *= 0.94
        self.blink += 0.028

        if self.blink > self.next_blink:
            self.blink = 0.0
            self.next_blink = random.uniform(2.4, 5.6)

        if self.speaking and pygame.mixer.music.get_busy():
            self.target_amp = max(self.target_amp, 0.5 + random.random() * 0.5)
            if random.random() < 0.25:
                self.rings.append([10.0, 0.9])

        self.rings = [[r + 4.2, a - 0.02] for r, a in self.rings if a > 0.02 and r < self.W * 0.9]

        self._draw()
        self.root.after(33, self._animate)

    def _draw(self) -> None:
        c = self.canvas
        c.delete("all")
        W, H = self.W, self.H
        cx, cy = W / 2, H * 0.44

        # фон-градиент
        for i in range(26):
            t = i / 26.0
            color = self._mix(C_BG, C_BG2, t)
            r = int(min(W, H) * (0.18 + t * 0.9))
            drift = int(10 * __import__("math").sin(self.phase * 0.6 + i * 0.4))
            c.create_oval(
                cx - r + drift, cy - r * 0.8, cx + r + drift, cy + r * 0.8,
                fill=color, outline="",
            )

        # кольца
        for r, a in self.rings:
            col = self._mix(C_PINK, C_BG2, 1 - a)
            c.create_oval(
                cx - r, cy - r * 0.55, cx + r, cy + r * 0.55,
                outline=col, width=max(1, int(a * 4)),
            )

        # сердце/свет
        glow = 26 + int(self.amplitude * 54)
        for i in range(6, 0, -1):
            rr = glow * i // 2
            color = self._mix(C_LILAC, C_PINK, i / 6.0)
            c.create_oval(
                cx - rr, cy - rr, cx + rr, cy + rr,
                fill=self._mix(color, C_BG, 0.78),
                outline="",
            )

        # лицо
        face_r = int(min(W, H) * 0.13)
        c.create_oval(cx - face_r, cy - face_r, cx + face_r, cy + face_r,
                      fill="#ffe6f2", outline=self._mix(C_PINK, C_BG, 0.3), width=3)

        # волосы
        hair = int(face_r * 1.35)
        c.create_arc(cx - hair, cy - hair, cx + hair, cy + hair,
                     start=140, extent=260, style=tk.ARC, outline=C_PINK, width=8)
        for s in (-1, 1):
            wave = int(6 * __import__("math").sin(self.phase * 1.7 + s))
            c.create_line(
                cx + s * hair * 0.82 + wave, cy - hair * 0.4,
                cx + s * hair * 1.05 + wave, cy + hair * 0.9,
                smooth=True, width=7, fill=C_LILAC,
            )

        # глаза
        eye_y = cy - face_r * 0.18
        eye_dx = face_r * 0.45
        closed = self.blink > 0 and self.blink < 0.18
        for s in (-1, 1):
            ex = cx + s * eye_dx
            if closed:
                c.create_line(ex - 14, eye_y, ex + 14, eye_y, width=4, fill=C_LILAC)
            else:
                c.create_oval(ex - 13, eye_y - 17, ex + 13, eye_y + 17,
                              fill="#2b0a3e", outline=C_PINK, width=2)
                c.create_oval(ex - 5, eye_y - 9, ex + 5, eye_y + 6, fill="#9ad8ff", outline="")
                c.create_oval(ex - 2, eye_y - 6, ex + 2, eye_y - 1, fill="#ffffff", outline="")

        # рот (амплитуда речи)
        mouth_w = face_r * (0.18 + self.amplitude * 0.16)
        mouth_h = 4 + self.amplitude * 14
        c.create_oval(cx - mouth_w, cy + face_r * 0.42 - mouth_h,
                      cx + mouth_w, cy + face_r * 0.42 + mouth_h,
                      fill=C_PINK, outline="")

        # подпись
        if self.caption:
            self._wrap_text(cx, H * 0.74, W * 0.7, self.caption)

        c.create_text(W / 2, H * 0.9, text=self.status.get(),
                      fill=self._mix(C_ICE, C_BG2, 0.25), font=("Segoe UI", 17))

    def _wrap_text(self, cx: float, y: float, max_w: float, text: str) -> None:
        words = text.split()
        lines = []
        cur = ""
        for w in words:
            probe = (cur + " " + w).strip()
            if len(probe) * 12 > max_w:
                lines.append(cur)
                cur = w
            else:
                cur = probe
        if cur:
            lines.append(cur)
        for i, line in enumerate(lines[-3:]):
            self.canvas.create_text(
                cx, y + i * 34, text=line, fill="#ffe6f2",
                font=("Segoe UI", 20), width=max_w,
            )

    @staticmethod

    def _mix(a: str, b: str, t: float) -> str:
        a = a.lstrip("#")
        b = b.lstrip("#")
        ar, ag, ab = int(a[0:2], 16), int(a[2:4], 16), int(a[4:6], 16)
        br, bg, bb = int(b[0:2], 16), int(b[2:4], 16), int(b[4:6], 16)
        r = int(ar + (br - ar) * t)
        g = int(ag + (bg - ag) * t)
        bl = int(ab + (bb - ab) * t)
        return f"#{r:02x}{g:02x}{bl:02x}"

    # ---------- сценарии ----------
    def on_click(self) -> None:
        if self.busy:
            return
        if not self.voice_mode:
            return
        if not HAS_SR:
            self.caption = "Распознавание речи недоступно, включи Ctrl+T для ввода текстом."
            return
        self.start_listen()

    def on_text_submit(self, _event=None) -> None:
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        self.handle_user_text(text)

    def start_listen(self) -> None:
        self.busy = True
        self.listening = True
        self.status.set("слушаю…")

        def work() -> None:
            try:
                text = self._record_once()
            except Exception:
                text = ""
            self.voice_queue.put(text)

        threading.Thread(target=work, daemon=True).start()

    def _record_once(self) -> str:
        recognizer = sr.Recognizer()
        recognizer.dynamic_energy_threshold = True
        recognizer.pause_threshold = 0.9
        with sr.Microphone() as mic:
            recognizer.adjust_for_ambient_noise(mic, duration=0.4)
            audio = recognizer.listen(mic, timeout=8, phrase_time_limit=12)
        try:
            return recognizer.recognize_google(audio, language="ru-RU")
        except Exception:
            return ""

    def _voice_worker(self) -> None:
        while True:
            text = self.voice_queue.get()
            if not text:
                self.root.after(0, self._listen_failed)
                continue
            self.root.after(0, lambda t=text: self.handle_user_text(t))

    def _listen_failed(self) -> None:
        self.listening = False
        self.busy = False
        self.status.set("не разобрала — попробуй ещё раз")
        self.caption = ""

    def handle_user_text(self, text: str) -> None:
        self.listening = False
        self.busy = True
        self.caption = text
        self.status.set("думаю…")
        self.convo.add("user", text)

        def work() -> None:
            try:
                answer = gigachat_answer(self.convo)
            except Exception as exc:
                answer = f"Не получилось ответить: {exc}"
            self.convo.add("assistant", answer)
            self.root.after(0, lambda a=answer: self.say(a))

        threading.Thread(target=work, daemon=True).start()

    def say(self, text: str) -> None:
        self.caption = text
        self.status.set("говорю…")
        path = synthesize(text)
        if not path:
            self.status.set("голос недоступен, включи Ctrl+T для текста")
            self.busy = False
            return
        try:
            pygame.mixer.music.load(path)
            pygame.mixer.music.play()
            self.speaking = True
            duration = max(1.0, pygame.mixer.Sound(path).get_length())
        except Exception:
            self.speaking = False
            self.busy = False
            return

        def finish() -> None:
            self.speaking = False
            self.busy = False
            self.status.set("нажми, чтобы продолжить")
            try:
                os.remove(path)
            except OSError:
                pass

        self.root.after(int(duration * 1000) + 160, finish)

    def run(self) -> None:
        # диагностический режим: WERZ_SMOKE=1 закрывает окно само через 2 секунды
        if os.environ.get("WERZ_SMOKE") == "1":
            self.root.after(2000, self.root.destroy)
        self.root.mainloop()


if __name__ == "__main__":
    try:
        AnimeVoiceApp().run()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
