# GigaChat-агент

Десктопный чат-агент для GigaChat: потоковые ответы, выбор модели, сохранение переписки.
Собирается в один `gigachat-agent.exe` — Python на компьютере не нужен.

## Быстрый старт (exe)

1. Скачай `gigachat-agent.exe`.
2. Запусти. При первом запуске откроется окно, куда нужно вставить **Authorization key** из GigaChat Studio.
3. Ключ сохранится в `%APPDATA%\gigachat-agent\config.json`, и агент сразу откроется.

Ничего вручную создавать не надо. Ключ в exe не вшит: файл можно передавать кому угодно, у каждого будет свой ключ.

## Запуск из исходника

```
python gigachat_agent.py
```

Нужен Python 3.10+ (tkinter входит в установщик с python.org). При первом запуске — то же окно с ключом.

Ключ можно задать и заранее, если так удобнее — `config.json` рядом со скриптом:

```json
{
  "credentials": "Authorization key из личного кабинета",
  "scope": "GIGACHAT_API_PERS",
  "model": "GigaChat-Max",
  "temperature": 0.7
}
```

Либо отдельными полями `client_id` и `client_secret` — агент сам соберёт из них нужную строку.
Переменные окружения тоже работают: `GIGACHAT_CREDENTIALS` или `GIGACHAT_CLIENT_ID` + `GIGACHAT_CLIENT_SECRET`.

## Модели

`GigaChat-Max`, `GigaChat-Pro`, `GigaChat-Plus`, `GigaChat`. Если Max недоступен на тарифе, агент сам переключится на базовую `GigaChat` и напишет об этом.

## Сертификат Минцифры

Если TLS не проходит (`CERTIFICATE_VERIFY_FAILED`), скачай `russian_trusted_root_ca.pem` с сайта Минцифры и добавь в конфиг:

```json
{ "ca_bundle": "C:\\certs\\russian_trusted_root_ca.pem" }
```

Крайний вариант — `"verify_ssl": false`, но это отключает проверку сертификата.

## Безопасность

- Ключ хранится только у тебя в `%APPDATA%\gigachat-agent\config.json`, в открытом виде — как обычный текстовый файл.
- В публичный репозиторий и в сам exe ключ не попадает.
- Если ключ утёк — перевыпусти его в GigaChat Studio.
