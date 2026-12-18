# PriceDiff Service

Небольшой веб-сервис для сверки прайс-листов поставщиков (CSV): сравнивает старую и новую выгрузки, находит изменения цен и остатков, подсвечивает резкий рост, сохраняет историю в SQLite и позволяет выгрузить отчёт в CSV.

Собран как учебный/демонстрационный внутренний инструмент: локальный запуск, без внешних API и авторизации.

## Возможности

- Загрузка двух CSV-файлов (кодировки `UTF-8`, `UTF-8 BOM`, `CP1251`; разделители `,` и `;`).
- Поддержка русских и английских заголовков (`sku/артикул`, `name/название`, `price/цена`, опционально `stock/остаток`).
- Валидация пустых файлов, обязательных колонок, дублей артикулов, отрицательных чисел и лимита размера (`HTTP 400 / 413`).
- Точные расчёты без `float`: парсинг через `Decimal`, хранение цен в копейках (`INTEGER`).
- Статусы позиций: `increased`, `decreased`, `added`, `removed`, `stock_changed`, `unchanged`.
- Алерт при росте цены выше заданного порога (или при росте с `0`).
- История сверок в SQLite (`suppliers`, `comparisons`, `diff_items`) с `FOREIGN KEY`, каскадным удалением и пошаговыми миграциями (`schema_migrations`).
- Фильтрация (статус, только изменения, только алерты, поиск по кириллице), сортировка, отметка «Проверено» и комментарии к строкам (`PATCH`).
- Экспорт текущей выборки в CSV (`;`, UTF-8 BOM, экранирование формул `=`, `+`, `-`, `@`).
- Минималистичный интерфейс на чистом HTML/CSS/JS (`textContent`, без `innerHTML`) и автодокументация Swagger по адресу `/docs`.

## Стек

- Python 3.11+ (CI проверяет 3.12)
- FastAPI + Uvicorn + Pydantic
- SQLite (`sqlite3`, чистый SQL без ORM)
- HTML5 / CSS3 / Vanilla JS
- Pytest + HTTPX + Ruff + GitHub Actions

## Структура проекта

~~~text
price_diff_service/
├── app/
│   ├── __init__.py       # Название и версия
│   ├── config.py         # Чтение .env и переменных окружения
│   ├── database.py       # SQLite, PRAGMA foreign_keys и миграции
│   ├── csv_parser.py     # Разбор и валидация CSV
│   ├── diff_engine.py    # Логика сравнения двух прайс-листов
│   ├── schemas.py        # Pydantic-схемы API
│   ├── repository.py     # SQL-запросы (JOIN, GROUP BY, фильтры, CRUD)
│   └── main.py           # FastAPI-эндпоинты и раздача статики
├── static/               # Минимальный веб-интерфейс (index.html, styles.css, app.js)
├── demo_data/            # Пример двух прайс-листов (denim_old.csv, denim_new.csv)
├── tests/                # Юнит- и интеграционные тесты (pytest)
├── .github/workflows/    # CI: ruff + pytest
├── .env.example          # Шаблон настроек (без секретов)
├── seed_demo.py          # Скрипт добавления одной демо-сверки в БД
├── pyproject.toml        # Конфигурация Ruff и Pytest
├── requirements.txt      # Основные зависимости
└── requirements-dev.txt  # Зависимости для разработки и тестов
~~~

## Быстрый старт (Windows / PowerShell)

~~~powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
~~~

При необходимости скопируйте `.env.example` в `.env` (по умолчанию работают безопасные значения).

Загрузить демо-данные (необязательно):

~~~powershell
python seed_demo.py
~~~

Запустить сервер:

~~~powershell
python -m uvicorn app.main:app --reload
~~~

Открыть в браузере:
- Интерфейс: `http://127.0.0.1:8000`
- Документация API (Swagger): `http://127.0.0.1:8000/docs`

## Основные эндпоинты

- `GET /api/health` — проверка состояния сервиса
- `GET /api/config` — публичные лимиты и порог по умолчанию
- `POST /api/comparisons` — загрузка двух CSV и создание сверки (`multipart/form-data`)
- `GET /api/comparisons` — список сверок со статистикой (`JOIN` + `GROUP BY`)
- `GET /api/comparisons/{id}` — сводка по одной сверке
- `GET /api/comparisons/{id}/items` — позиции с фильтрацией и сортировкой
- `GET /api/comparisons/{id}/export` — выгрузка выборки в CSV
- `PATCH /api/items/{id}` — обновление флага `reviewed` и комментария
- `DELETE /api/comparisons/{id}` — удаление сверки и связанных строк

## Проверка качества

~~~powershell
python -m ruff check .
python -m pytest -v
~~~

## Ограничения

- Нет пользователей, авторизации и разграничения прав — рассчитано на локальный запуск (`127.0.0.1`).
- Поддерживается только CSV (без `.xlsx`).
- Нет интеграции с внешними API или LLM.

## Лицензия

MIT
