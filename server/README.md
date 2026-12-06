# GigaChat Agent — серверная версия

ИИ-агент работает на сервере: принимает запросы по API, сам собирает файлы (Excel, PowerPoint) на сервере и отдаёт ссылки на скачивание.

## Что умеет

- `POST /api/chat` — чат с GigaChat; если попросить таблицу или презентацию, сервер сгенерирует `.xlsx` / `.pptx` и вернёт ссылку.
- `GET /api/files` — список сделанных файлов.
- `GET /files/<name>` — скачать файл.
- `GET /health` — проверка, что сервис жив.
- `GET /` — веб-чат (тот же интерфейс в браузере).

## Запуск локально

```bash
cd server
pip install -r requirements.txt
python -m uvicorn app:app --port 8000
```

Открой http://127.0.0.1:8000

## Переменные окружения

| Переменная | Значение по умолчанию |
|---|---|
| `GIGACHAT_KEY` | вшитый ключ |
| `GIGACHAT_MODEL` | `GigaChat` |
| `AGENT_FILES` | `/tmp/agent-files` (на сервере — постоянный диск) |

## Где бесплатно запустить 24/7

**Hugging Face Spaces** (без карты, бесплатно):
1. Аккаунт на huggingface.co.
2. New Space → SDK **Docker** → Blank.
3. Загрузите папку `server` в Space (через git или в веб-интерфейсе).
4. В Settings → Variables добавьте `GIGACHAT_MODEL=GigaChat`.
5. Space запустится, ссылка вида `https://<user>-<space>.hf.space`.

Ограничения бесплатного Space: 2 vCPU, 16 ГБ ОЗУ, диск 50 ГБ, засыпает после 48 часов без запросов (потом сам поднимется на первом запросе).

## Пример запроса

```bash
curl -X POST https://<адрес>/api/chat \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"сделай таблицу продаж за ноябрь"}]}'
```

Ответ:

```json
{"reply":"Готово: таблица «Продажи за месяц»...","files":[{"name":"продажи.xlsx","size":6812,"url":"/files/продажи.xlsx"}]}
```
