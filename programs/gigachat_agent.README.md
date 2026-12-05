# GigaChat-агент

Десктопный чат-клиент для GigaChat API на Python. Одно окно, потоковый ответ, выбор модели, сохранение переписки.

Зависимостей нет — только стандартная библиотека Python 3.9+ (tkinter входит в установщик с python.org).

## Установка

1. Поставь Python 3.10+ с python.org, при установке отметь **Add python.exe to PATH**.
2. Скачай `gigachat_agent.py` в любую папку.
3. Создай рядом файл `config.json`:

```json
{
  "credentials": "твой Authorization key из личного кабинета GigaChat API",
  "scope": "GIGACHAT_API_PERS",
  "model": "GigaChat-Max",
  "temperature": 0.7,
  "system_prompt": "Ты полезный ассистент. Отвечай по-русски, кратко и по делу."
}
```

`credentials` — это строка, которую GigaChat Studio выдаёт как **Authorization key** (внутри она уже является base64 от `client_id:client_secret`). Если у тебя отдельно id и секрет, можно записать так:

```json
{
  "client_id": "01a19bdc-...",
  "client_secret": "5066fb81-...",
  "scope": "GIGACHAT_API_PERS"
}
```

4. Запусти:

```
python gigachat_agent.py
```

## Модели

`GigaChat-Max`, `GigaChat-Pro`, `GigaChat-Plus`, `GigaChat`. Если Max недоступен на тарифе, агент сам переключится на базовую `GigaChat` и напишет об этом в чате.

## Сертификат Минцифры

Если Python ругается на проверку TLS (`CERTIFICATE_VERIFY_FAILED`), скачай корневой сертификат
`russian_trusted_root_ca.pem` с сайта Минцифры и укажи путь:

```json
{ "ca_bundle": "C:\\certs\\russian_trusted_root_ca.pem" }
```

Крайний вариант — `"verify_ssl": false`, но так соединение не проверяется, лучше не оставлять это навсегда.

## Безопасность

- Ключи не в коде: только `config.json` или переменные окружения `GIGACHAT_CLIENT_ID` / `GIGACHAT_CLIENT_SECRET` / `GIGACHAT_CREDENTIALS`.
- `config.json` не выкладывай в публичный репозиторий и не отправляй в чаты: ключ даёт доступ к твоему лимиту запросов.
- Если ключ куда-то утёк — перевыпусти его в кабинете GigaChat Studio.
