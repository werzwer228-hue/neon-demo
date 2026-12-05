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

Корневые сертификаты Минцифры России уже встроены в exe: файлы `russian_trusted_root_ca.pem`
и `russian_trusted_sub_ca.pem` лежат внутри сборки и подхватываются автоматически.

Если TLS всё равно падает с `CERTIFICATE_VERIFY_FAILED`, почти наверняка мешает антивирус
с проверкой HTTPS (Kaspersky, ESET, Dr.Web, Avast): он подменяет сертификат своим.
Тогда либо добавь корневой сертификат антивируса через `ca_bundle`, либо отключи
проверку HTTPS в антивирусе, либо поставь `"verify_ssl": false` в `config.json`.

## Безопасность

- Ключ хранится только у тебя в `%APPDATA%\gigachat-agent\config.json`, в открытом виде — как обычный текстовый файл.
- В публичный репозиторий и в сам exe ключ не попадает.
- Если ключ утёк — перевыпусти его в GigaChat Studio.
