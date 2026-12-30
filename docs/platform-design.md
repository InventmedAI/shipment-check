# MED — архитектура: registry-сервисы, orchestrator, контракты и ИИ

Документ фиксирует **целевую техническую архитектуру** системы подбора медизделий: разделение реестров, orchestrated pipeline, контракты API, ИИ-компоненты (разбор запроса, смысловой индекс), mock-контур для тестов.

**Связанные документы:**

- `roadmap.md` — текущий прогресс, аудит реализации, порядок работ;
- `med-system-overview.md` — бизнес-слои, стек, хранилища;
- `total/Концепция и этапы реализации системы подбора медизделий.md` — предметная область, релизы, критерии качества;
- `смета/Смета MED - Работы.csv` — декомпозиция работ.

**Что это:** платформа локальных реестров + **selection-orchestrator** + детерминированное обогащение (ПП №1875, ГИСП).  
**Что это не:** единая PostgreSQL-схема `registry` и линейный pipeline `search → rules` в одном компоненте.

---

## 1. Архитектурные принципы

1. **Внешние реестры не вызываются в runtime** — только локальные копии, обновляемые по расписанию.
2. **Ядро подбора стабильно** — контракт `SelectionRequest` → `SelectionResult` не меняется при добавлении слоёв (NLP, Bitrix, коммерция).
3. **Реестры — разные домены** — у каждого паттерна данных свой registry-сервис и **своё** storage (выбор — по бенчмаркам, не «всё в PG» по умолчанию).
4. **Orchestrated pipeline** — parallel retrievers, merge, batch enrichment, rank; не одна линия exact→FTS→rules.
5. **Expert enrichments не затираются** — upsert по `stable_id` обновляет только поля источника.
6. **Объяснимость и версии** — каждый ответ несёт `source_versions`, `as_of`, основания правил.
7. **Mock-first integration** — orchestrator обращается к registry через интерфейс **`RegistryClient`** (in-process, HTTP или fixtures); mock и live взаимозаменяемы без смены pipeline.
8. **Один monorepo** — контракты, libs, Django-сервисы, mocks и docs в одном git-репозитории; multi-container — режим деплоя, не повод дробить кодовую базу.
9. **ИИ не принимает решение** — LLM только извлекает поля запроса (с проверкой кодов по классификатору) и офлайн готовит смысловой индекс. Кандидатов, статусы и правила определяют поиск и детерминированная логика по фактам реестров.

---

## 2. Как система принимает решение

### 2.1. Linear vs orchestrated

**Linear (отвергаем как целевую модель):**

```
Запрос → [единый search: exact→FTS→fuzzy→vector] → [единый rules] → ответ
```

Не учитывает разные типы условий, смешивает search и enrichment, привязывает всё к одному storage.

**Orchestrated (целевая модель):**

```
SelectionRequest
    → QueryPlanner           # какие ветки активны
    → RetrieverCalls[]       # parallel HTTP к registry-сервисам
    → CandidateMerger        # dedupe по stable_id
    → EnrichmentBatch        # PP1875 + GISP per candidate
    → Ranker + Explainer
    → SelectionResult
```

### 2.2. Роли компонентов

| Компонент | Роль |
|-----------|------|
| **core-api** | Единственная **внешняя** HTTP-точка: auth, history, export, meta |
| **selection-orchestrator** | Координация pipeline; **не хранит** реестры |
| **registry-сервисы** | Свои данные, sync, storage; отдают lookup/search/evaluate API |
| **scheduler + etl-worker** | Запуск sync per registry-сервис |

На первом этапе orchestrator — **Python-пакет** `libs/med_orchestrator`, вызываемый из Django (core). Registry — через **`RegistryClient`**: на старте in-process или HTTP к mocks; в multi-container — HTTP к live-сервисам.

### 2.3. Диаграмма pipeline

```mermaid
flowchart TB
    REQ["SelectionRequest"]
    PLAN["QueryPlanner"]
    subgraph Retrievers["Parallel retrievers"]
        CLS["classifier-service"]
        RU["ru-service"]
        KTRU["ktru-service"]
    end
    MERGE["CandidateMerger + dedupe"]
    subgraph Enrichment["Batch enrichment"]
        COMP["compliance-service\nPP №1875"]
        ORIG["origin-service\nGISP/РРПП"]
    end
    RANK["Ranker + Explainer"]
    RES["SelectionResult"]

    REQ --> PLAN
    PLAN --> CLS & RU & KTRU
    CLS & RU & KTRU --> MERGE
    MERGE --> COMP & ORIG
    COMP & ORIG --> RANK
    RANK --> RES
```

---

## 3. Registry-сервисы

Реестры группируются **по паттерну доступа**, не обязательно 1:1 с CSV-источником.

### 3.1. Состав сервисов

| Сервис | Источники | Паттерн данных | Runtime-операции |
|--------|-----------|----------------|------------------|
| **classifier-service** | НКМИ, ОКПД2, ОКП, маппинг ОКП→ОКПД2 | Иерархия, prefix lookup, эквиваленты НКМИ | resolve code, ancestors/descendants, equivalents |
| **ru-service** | Реестр РУ, декомпозиция на модели | Тяжёлый full-text, exact ID, длинные тексты | search candidates, get item card |
| **ktru-service** | КТРУ | Связи + характеристики (JSON) | expand KTRU → коды/атрибуты |
| **compliance-service** | ПП №1875 | Версионируемые правила, иерархия кодов | evaluate PP1875 (batch) |
| **origin-service** | ГИСП/РРПП | Entity matching, org/product | match GISP (batch) |

**MinIO** — общее хранилище **сырых дампов** всех сервисов: `/raw/{source}/{version}/`.

### 3.2. Storage (решено)

**PostgreSQL 16 для всех сервисов, своя БД на сервис** в одном инстансе (`med_core`, `med_classifier`, `med_ru`, `med_ktru`, `med_compliance`, `med_origin`), своя роль с доступом только к своей БД. Сервисы не читают чужие БД — только HTTP.

| Сервис | Хранилище и индексы | Полнотекст | Триграммы | Векторы (`pgvector`) |
|--------|---------------------|-----------|-----------|----------------------|
| classifier-service | коды + путь в иерархии, индекс по префиксу пути; связи кодов | — | названия НКМИ (с AI-1) | эквиваленты НКМИ |
| ru-service | сертификаты и модели, коды `text[]` + GIN | да | название, производитель | модели РУ |
| ktru-service | позиции + характеристики `jsonb` | название (после полного импорта) | — | по результату AI-2 |
| compliance-service | правила, кэш в памяти после загрузки | — | — | — |
| origin-service | продукция и организации, токены модели / ТУ `text[]` + GIN | — | организация | — |

Сырые строки источников — отдельные таблицы `*_raw` (читает только карточка), полные дампы — MinIO. Эмбеддинги — отдельные таблицы с HNSW-индексом, не колонка поисковой таблицы.

**Почему без отдельных движков:** на объёмах реестров (81k РУ, 864k ГИСП, ~102k кодов) поиск в Postgres занимает десятки миллисекунд при индексах, используемых по назначению; OpenSearch / Meilisearch / отдельная векторная БД добавили бы второй контур синхронизации без выигрыша по SLA. Пересматриваем, только если бенчмарк на golden set покажет упор в Postgres.

План перехода с текущей общей схемы `public` и замеры — `roadmap.md` §3.2 и фаза G «Модернизация БД».

### 3.3. Методика бенчмарка

1. Реальная выгрузка (RU — приоритет).
2. 20–50 эталонных запросов (из AN-04).
3. Метрики: p50/p95 latency, Precision@K / Recall@K, не только RPS.
4. Меняется storage **только внутри** проблемного registry-сервиса; контракт API — тот же.

---

## 4. Сервисы платформы

### 4.1. core-api (внешний фасад, Django)

Реализация: **`services/core`** — Django-проект + **Django REST Framework (DRF)**.

| Зона ответственности | Входит | Не входит |
|---------------------|--------|-----------|
| HTTP API для UI и интеграций | `/v1/selection/*`, `/v1/meta/*`, `/health` | Парсинг PDF/DOCX, Bitrix, ETL |
| Auth (stub → реальный) | Session / token | — |
| History | Django models + ORM | — |
| Admin | Django Admin: экспертиза НКМИ/ГИСП, синонимы, audit (AD-03…06) | — |
| Orchestrator | Вызов `libs/med_orchestrator` | Прямой доступ к storage реестров |

**api-gateway на старте не нужен** — Django core и есть внешняя граница.

Views — thin: валидация DRF serializer → orchestrator → serializer ответа. Контракты aligned с `contracts/openapi.yaml`.

### 4.2. selection-orchestrator

| Этап | Описание |
|------|----------|
| QueryParser (до ядра) | Свободный текст → `SelectionRequest` через `llm-gateway`; вызывается из `/v1/selection/parse` или при `raw_text` в `/search` (§4.5) |
| QueryPlanner | По полям `SelectionRequest` строит `ExecutionPlan`: активные ветки, порядок, фильтры |
| RegistryClients | Абстракция `RegistryClient`: `InProcessClient` (monolith) или `HttpClient` (multi-container / mocks) |
| Retrievers | exact РУ, коды (после раскрытия classifier / КТРУ), FTS, fuzzy, **semantic** (векторная ветка ru-service) |
| CandidateMerger | Объединение, dedupe по `stable_id`, сохранение `match_reasons` |
| EnrichmentCoordinator | Batch-вызовы compliance + origin (параллельно) |
| Ranker | Веса: exact ID > codes > manufacturer > name > semantic. Словарь типов `match_reasons` — общий для всех сервисов |
| Explainer | Сбор `explanation` из ответов registry и rules |

Метаданные ответа (`timing_ms` по этапам, `source_versions` из `/version` каждого сервиса) собираются по факту выполнения, а не из фикстур.

Debug-endpoint: `POST /v1/selection/search/preview-plan` — только `ExecutionPlan`, без retriever calls.

### 4.3. scheduler + etl-worker

- Общий scheduler ставит jobs в Redis.
- **Отдельный worker на registry-сервис** (или модуль внутри сервиса): sync → MinIO raw → normalize → upsert → publish `source_version`.
- Enrichments (`confirmed` NKMI links, expert GISP matches) **не перезаписываются** при upsert.

### 4.4. Слои 2–4 (без изменения ядра)

| Слой | Меняется | Контракт ядра |
|------|----------|---------------|
| 2. Документы | document-service → позиции → query-parser → `SelectionRequest` | тот же |
| 3. Bitrix | deal-orchestrator → слой 2 → core-api | тот же |
| 4. Коммерция | Модули поверх `SelectionResult` | ядро не трогают |

### 4.5. ИИ-компоненты

Две независимые задачи с разными моделями и режимами работы. Конкретные модели и провайдеры не зафиксированы — выбираются на spike (§14).

| Компонент | Задача | Модель | Когда работает | Где живёт |
|-----------|--------|--------|----------------|-----------|
| **query-parser** + **llm-gateway** (AI-1) | Свободный текст любого формата → `SelectionRequest` + уверенность по полям + чего не хватает | Большая LLM через внешнее API, оплата по токенам | На каждый свободный запрос | Модуль рядом с core-api; `llm-gateway` — общий клиент LLM |
| **semantic-index** (AI-2) | Находить изделия, названные в реестре иначе; эквиваленты НКМИ | Локальная LLM (описания) + локальная embedding-модель | LLM — офлайн при импорте; embedding — на запрос (только текст запроса) | Конвейер в импорте ru-service / classifier; `pgvector` в их хранилище |

**query-parser:**

- выход строго по схеме `SelectionRequest`; каждый код проверяется classifier-сервисом, несуществующий отбрасывается с предупреждением;
- по полю — уверенность и исходный фрагмент; при нехватке данных — список недостающего, не домысел;
- `llm-gateway` скрывает провайдера, считает токены и стоимость, кэширует одинаковые запросы, логирует вызовы.

**semantic-index:**

1. При импорте локальная LLM строит для записи нормализованное описание (тип изделия, назначение, синонимы, ключевые характеристики) — хранится как обогащение, сырые поля не меняются.
2. Embedding-модель превращает описание в вектор → `pgvector`.
3. В runtime ветка `ru_search_semantic` считает эмбеддинг запроса и ищет ближайшие записи; LLM на запрос не вызывается.
4. При обновлении реестра пересчёт только изменившихся записей (по хэшу исходных полей).
5. Эквиваленты НКМИ: близость в индексе + взаимозаменяемость из РУ (`interchangeable_raw`) + подтверждение экспертом в админке.

---

## 5. Внешний API (core-api)

Base path: `/v1`. Формат: JSON. OpenAPI — источник истины в `contracts/openapi.yaml` (целевая структура репозитория).

### 5.1. Системные

| Method | Path | Описание |
|--------|------|----------|
| `GET` | `/health` | Процесс жив |
| `GET` | `/ready` | Orchestrator + доступность registry (mock/live) |
| `GET` | `/v1/meta/version` | Версия API, `mode`: `mock` \| `live`, git sha |

### 5.2. Подбор

| Method | Path | Описание |
|--------|------|----------|
| `POST` | `/v1/selection/search` | Основной: `SelectionRequest` → `SelectionResult` |
| `POST` | `/v1/selection/search/preview-plan` | Debug: `SelectionRequest` → `ExecutionPlan` |
| `GET` | `/v1/selection/{request_id}` | Повторный просмотр |
| `GET` | `/v1/selection/history` | Список запросов (pagination) |
| `GET` | `/v1/items/{stable_id}` | Карточка позиции (proxy в ru-service) |

### 5.3. Мета и ops

| Method | Path | Описание |
|--------|------|----------|
| `GET` | `/v1/meta/sources` | Статус реестров: version, `as_of`, `status`, `mode` |
| `POST` | `/v1/admin/sources/{source}/sync` | Очередь Redis → registry `POST /sync` |
| UI | `/sources` | Доступы, инструкции, ручное обновление |

### 5.4. Зарезервировано (stub / позже)

| Method | Path | Статус |
|--------|------|--------|
| `POST` | `/v1/selection/export` | Stub 501 |

---

## 6. Контракты данных

### 6.1. SelectionRequest

```json
{
  "query_text": "механический стетоскоп",
  "ru_number": null,
  "model": null,
  "manufacturer": null,
  "nkmi_codes": ["124550"],
  "okpd2_codes": [],
  "okp_codes": [],
  "ktru_codes": [],
  "logic": "AND",
  "filters": {
    "only_with_origin_docs": false,
    "only_active_ru": true,
    "as_of_date": "2026-08-31"
  },
  "limits": {
    "top_k": 10,
    "include_probable": true
  }
}
```

| Поле | Тип | Описание |
|------|-----|----------|
| `query_text` | string \| null | Свободный текст / название |
| `ru_number` | string \| null | Точный номер РУ |
| `model`, `manufacturer` | string \| null | Ограничения |
| `nkmi_codes`, `okpd2_codes`, `okp_codes`, `ktru_codes` | string[] | Классификаторы |
| `logic` | `"AND"` \| `"OR"` | Объединение явных условий (default `AND`) |
| `filters.only_with_origin_docs` | boolean | Только с подтверждённым происхождением в выдачу |
| `filters.only_active_ru` | boolean | Только действующие РУ |
| `filters.as_of_date` | date | Дата актуальности правил и источников |
| `limits.top_k` | int | Размер короткого списка (default 10) |

### 6.2. ExecutionPlan (preview-plan, debug)

```json
{
  "branches": [
    { "id": "classifier_resolve", "service": "classifier-service", "reason": "nkmi_codes present" },
    { "id": "ru_search_by_nkmi", "service": "ru-service", "reason": "expanded nkmi codes" },
    { "id": "ru_search_by_text", "service": "ru-service", "reason": "query_text present" }
  ],
  "enrichment": ["compliance-service", "origin-service"],
  "warnings": []
}
```

### 6.3. SelectionResult

```json
{
  "request_id": "550e8400-e29b-41d4-a716-446655440000",
  "plan": {
    "branches": ["classifier_resolve", "ru_search_by_nkmi", "ru_search_by_text"]
  },
  "candidates": [
    {
      "stable_id": "ru:ФСЗ-2010-12345:model-001",
      "rank": 1,
      "confidence": "confirmed",
      "needs_review": false,
      "item": {
        "ru_number": "ФСЗ 2010/12345",
        "name": "Стетоскоп механический ...",
        "manufacturer": "ООО ...",
        "holder": "ООО ...",
        "nkmi": ["124550"],
        "okpd2": ["32.50.50.110"]
      },
      "match_reasons": [
        { "type": "nkmi_exact", "detail": "124550" },
        { "type": "name_ft", "detail": "score=0.82" }
      ],
      "national_regime": {
        "status": "restriction",
        "confidence": "confirmed",
        "rule_ref": { "list": "restrictions", "position": "123", "version": "2026-07" },
        "explanation": "ОКПД2 32.50.50.110 в перечне ограничений, поз. 123"
      },
      "origin": {
        "status": "not_found",
        "confidence": "low",
        "explanation": "ИНН не установлен; совпадение в ГИСП не подтверждено"
      }
    }
  ],
  "source_versions": {
    "ru": { "version_id": "ru-2026-08-28", "as_of": "2026-08-28" },
    "classifier": { "version_id": "cls-2026-08-28", "as_of": "2026-08-28" },
    "pp1875": { "version_id": "pp1875-2026-07", "as_of": "2026-07-01" },
    "gisp": { "version_id": "gisp-2026-08-28", "as_of": "2026-08-28" }
  },
  "timing_ms": {
    "total": 145,
    "planning": 2,
    "retrieval": 48,
    "enrichment": 72,
    "ranking": 23
  }
}
```

### 6.4. Confidence и статусы

**confidence** (кандидат / match): `confirmed` | `probable` | `disputed` | `not_found`

**national_regime.status**: `advantage` | `restriction` | `prohibition` | `needs_review`

**origin.status**: `confirmed` | `probable` | `not_found` | `needs_review`

Пустой результат origin **не** трактуется как «нет в ГИСП», если не установлен надёжный идентификатор (ИНН и т.д.).

---

## 7. Внутренние API registry-сервисов

Orchestrator знает только эти контракты. Storage внутри сервиса — opaque.

### 7.1. Общие для всех registry

| Method | Path | Описание |
|--------|------|----------|
| `GET` | `/health` | — |
| `GET` | `/version` | `{ "source": "ru", "version_id": "...", "as_of": "..." }` |
| `POST` | `/sync` | Internal: trigger ETL (scheduler) |

### 7.2. classifier-service (:8101)

| Method | Path | Body / Response |
|--------|------|-----------------|
| `GET` | `/codes/{type}/{code}` | node + ancestors + descendants |
| `POST` | `/codes/resolve` | `{ "okp": "..." }` → `{ "okpd2": "...", "confidence": "..." }` |
| `POST` | `/nkmi/equivalents` | `{ "nkmi": "..." }` → `{ "confirmed": [], "candidates": [] }` |

### 7.3. ru-service (:8102)

| Method | Path | Body / Response |
|--------|------|-----------------|
| `POST` | `/search` | `RuSearchRequest` → `{ "candidates": [...] }` |
| `GET` | `/items/{stable_id}` | полная карточка |

**RuSearchRequest** (фрагмент):

```json
{
  "ru_number": null,
  "nkmi_codes": ["124550", "124551"],
  "okpd2_codes": ["32.50.50"],
  "query_text": "стетоскоп",
  "manufacturer": null,
  "model": null,
  "search_mode": ["exact", "fts", "fuzzy"],
  "limit": 50
}
```

### 7.4. ktru-service (:8103)

| Method | Path | Описание |
|--------|------|----------|
| `GET` | `/ktru/{code}` | KTRU node + linked NKMI/OKPD2 |
| `POST` | `/ktru/expand` | batch expand для orchestrator |

### 7.5. compliance-service (:8104)

| Method | Path | Body / Response |
|--------|------|-----------------|
| `POST` | `/evaluate/pp1875` | `{ "items": [RuCandidateAttrs] }` → `{ "results": [Pp1875Outcome] }` |

### 7.6. origin-service (:8104 → :8105)

| Method | Path | Body / Response |
|--------|------|-----------------|
| `POST` | `/match/gisp` | `{ "items": [RuCandidateAttrs] }` → `{ "results": [GispMatchOutcome] }` |

---

## 8. Mock-контур

Цель: **внешнее взаимодействие** с системой до появления реальных registry и storage.

**Статус:** все пять реестров работают live. Mock-контур остаётся для contract tests, CI и разработки без многогигабайтных дампов; фикстуры S01–S06 не используются на live-пути и не являются эталонами качества.

### 8.1. Принципы

1. **core-api** (Django) — единственная внешняя точка (`:8000`).
2. **Orchestrator** вызывает registry только через **`RegistryClient`** — тот же код для monolith, mocks и live.
3. **live-реестрам** — отдельные процессы (или `FixtureClient` in-process на самом раннем этапе).
4. Ответы mock — из `contracts/fixtures/`; `REGISTRY_BACKEND=fixture|http`, `REGISTRY_MODE=mock|live`.
5. Contract tests: `SelectionRequest` fixture → snapshot `SelectionResult` (schema + key fields).

### 8.2. Схема mock-контура

```mermaid
flowchart TB
    subgraph External["Внешние клиенты"]
        UI["web-ui / Postman / CI"]
    end

    subgraph Core["core-api :8000"]
        API["REST handlers"]
        ORCH["selection-orchestrator"]
        HIST[("history\nin-memory или PG")]
    end

    subgraph Mocks["live-реестрам"]
        CLS["classifier :8101"]
        RU["ru :8102"]
        KTRU["ktru :8103"]
        COMP["compliance :8104"]
        ORIG["origin :8105"]
    end

    subgraph Contracts["contracts/"]
        OAS["openapi.yaml"]
        FIX["fixtures/*.json"]
    end

    UI --> API
    API --> ORCH
    API --> HIST
    ORCH --> CLS & RU & KTRU & COMP & ORIG
    OAS -.-> API & ORCH
    FIX -.-> Mocks
```

### 8.3. Docker Compose (mock-фаза)

```yaml
# docker-compose.dev.yml — целевая структура
services:
  core-api:
    ports: ["8000:8000"]
    environment:
      REGISTRY_MODE: mock
      CLASSIFIER_URL: http://classifier:8101
      RU_URL: http://ru:8102
      KTRU_URL: http://ktru:8103
      COMPLIANCE_URL: http://compliance:8104
      ORIGIN_URL: http://origin:8105

  classifier:
    ports: ["8101:8101"]
  ru:
    ports: ["8102:8102"]
  ktru:
    ports: ["8103:8103"]
  compliance:
    ports: ["8104:8104"]
  origin:
    ports: ["8105:8105"]
```

PostgreSQL, Redis, MinIO — **подключаются при переходе к live registry**, не обязательны для первого mock-increment.

### 8.4. Monorepo: один git-репозиторий

Весь продукт (контракты, backend, mocks, ETL, docs, смета) — **в одном репозитории**. Отдельные git-репо для registry имеют смысл только при независимых командах и релиз-циклах; для MED это не требуется.

```mermaid
flowchart TB
    subgraph Repo["Один git-репозиторий"]
        CON["contracts/"]
        LIB["libs/\nmed_contracts, med_orchestrator"]
        CORE["services/core\nDjango + DRF"]
        REG["services/classifier … origin"]
        MOCK["services/"]
        DOC["docs/, смета/, tools/"]
    end

    subgraph DeployA["Режим A: modular monolith"]
        C1["core :8000\nвсе registry = Django apps"]
    end

    subgraph DeployB["Режим B: multi-container"]
        C2["core :8000"]
        R2["registry x5\n:8101-8105"]
    end

    CON & LIB --> CORE & REG & MOCK
    CORE --> C1 & C2
    REG --> R2
```

### 8.5. Структура каталогов (код)

```
med/                                        # корень monorepo
├── README.md
├── pyproject.toml                          # или requirements/
├── docker-compose.yml                      # live / monolith
├── docker-compose.dev.yml
│
├── docs/
│   ├── med-system-overview.md
│   └── med-system-architecture.md
│
├── contracts/                              # источник истины API
│   ├── openapi.yaml                        # внешний API (DRF)
│   ├── registry/
│   │   ├── classifier.yaml
│   │   ├── ru.yaml
│   │   ├── ktru.yaml
│   │   ├── compliance.yaml
│   │   └── origin.yaml
│   └── fixtures/
│       ├── scenarios/                      # S01…S06
│       └── registry/                       # ответы mock-сервисов
│
├── libs/                                   # общий Python без Django
│   ├── med_contracts/                      # SelectionRequest, SelectionResult, DTO
│   ├── med_orchestrator/                   # planner, merger, ranker, RegistryClient
│   └── med_common/                         # http, logging, tracing
│
├── services/
│   ├── core/                               # Django project — внешняя точка
│   │   ├── manage.py
│   │   ├── config/                         # settings, urls, wsgi/asgi
│   │   └── apps/
│   │       ├── selection/                  # API /v1/selection/*
│   │       ├── history/                    # модели запросов/ответов
│   │       ├── meta/                       # /health, /meta/*
│   │       └── admin_panel/                # AD-*; или встроенный Django Admin
│   │
│   ├── classifier/                         # registry: classifier-service
│   │   ├── manage.py                       # если отдельный процесс
│   │   └── apps/registry/
│   ├── ru/
│   ├── ktru/
│   ├── compliance/
│   └── origin/
│
├── services/                                  # live-реестрам (DRF или лёгкий ASGI)
│   ├── classifier_mock/
│   ├── ru_mock/
│   └── ...
│
├── workers/                                # ETL: Celery / django-q / management commands
│   └── etl/
│
├── tests/
│   ├── contract/
│   └── integration/
│
├── tools/                                  # generate_estimate_artifacts.py
└── смета/
```

**Правило слоёв:** бизнес-логика и DTO — в `libs/`; Django — HTTP, ORM, Admin; registry ORM **не** импортируется напрямую из core (только через `RegistryClient`).

### 8.6. Django: mapping сервисов на apps

| Логический сервис | Django-пакет | Назначение |
|-------------------|--------------|------------|
| core-api | `services/core` + apps `selection`, `history`, `meta`, `admin_panel` | Внешний API, history, admin |
| classifier-service | `services/classifier` или app `registry_classifier` в monolith | НКМИ, ОКПД2, ОКП |
| ru-service | `services/ru` | РУ, модели, search |
| ktru-service | `services/ktru` | КТРУ |
| compliance-service | `services/compliance` | ПП №1875 |
| origin-service | `services/origin` | ГИСП/РРПП |
| selection-orchestrator | `libs/med_orchestrator` | Без Django-зависимостей |

### 8.7. Два режима деплоя (один репозиторий)

#### Режим A — modular monolith (старт)

Один контейнер `core`, registry — **Django apps** в том же процессе. Orchestrator использует **`InProcessRegistryClient`**.

```yaml
# docker-compose.yml (monolith)
services:
  core:
    ports: ["8000:8000"]
    environment:
      REGISTRY_BACKEND: inprocess
  postgres:
  redis:
  minio:
```

БД: один инстанс PostgreSQL, **своя БД на сервис** (§3.2).

#### Режим B — multi-container (целевой)

Тот же код; каждый `services/*` — отдельный процесс. Orchestrator — **`HttpRegistryClient`**.

```yaml
# docker-compose.live.yml
services:
  core:
    ports: ["8000:8000"]
    environment:
      REGISTRY_BACKEND: http
      CLASSIFIER_URL: http://classifier:8101
      RU_URL: http://ru:8102
      # ...
  classifier:
    ports: ["8101:8101"]
  ru:
    ports: ["8102:8102"]
  # ktru, compliance, origin
  postgres:
  redis:
  minio:
```

Переход A → B: меняется compose и `REGISTRY_BACKEND`, **не** контракты и не orchestrator pipeline.

### 8.8. RegistryClient (абстракция)

```python
# libs/med_orchestrator/clients/base.py — целевой интерфейс
class RegistryClient(Protocol):
    async def classifier_resolve(self, req: ResolveRequest) -> ResolveResponse: ...
    async def ru_search(self, req: RuSearchRequest) -> RuSearchResponse: ...
    async def evaluate_pp1875(self, items: list[CandidateAttrs]) -> list[Pp1875Outcome]: ...
    async def match_gisp(self, items: list[CandidateAttrs]) -> list[GispMatchOutcome]: ...
```

| Реализация | Когда |
|------------|-------|
| `FixtureRegistryClient` | Локальная разработка без docker |
| `InProcessRegistryClient` | Monolith: вызов Python-сервисов/registry apps |
| `HttpRegistryClient` | Multi-container и live-реестрам |

---

## 9. Fixture-сценарии (mock)

| ID | Запрос (кратко) | Проверяет |
|----|-----------------|-----------|
| S01 | Точный номер РУ | ru exact lookup |
| S02 | НКМИ + query_text | classifier + ru merge |
| S03 | Старый ОКП | classifier resolve → ОКПД2 |
| S04 | Кандидат в перечне PP1875 | compliance restriction |
| S05 | GISP: ИНН unknown | origin not_found, не «отказ» |
| S06 | Неоднозначное правило PP1875 | needs_review=true |

Каждый fixture содержит: `request`, `expected_plan`, `expected_candidates_min`, `must_include_stable_ids` (опционально).

---

## 10. Схемы взаимодействия

### 10.1. Слои продукта вокруг ядра

```mermaid
flowchart LR
    L2["Слой 2\nтекст / документы"]
    L3["Слой 3\nBitrix"]
    CORE["Ядро\nDjango core-api + orchestrator\nSelectionRequest → SelectionResult"]
    L4["Слой 4\nкоммерция"]
    UI["UI форма"]

    UI --> CORE
    L2 --> CORE
    L3 --> L2
    CORE --> L4
```

### 10.2. Целевая карта (registry-centric)

```mermaid
flowchart TB
    subgraph Clients["Клиенты"]
        WEB["web-ui / admin-ui"]
    end

    subgraph Core["Django core-api"]
        API["REST"]
        ORCH["selection-orchestrator"]
    end

    subgraph Registry["Registry services"]
        CLS["classifier-service"]
        RU["ru-service"]
        KTRU["ktru-service"]
        COMP["compliance-service"]
        ORIG["origin-service"]
    end

    subgraph Storage["Storage per service"]
        S_CLS[("PG ltree / cache")]
        S_RU[("PG FTS / search engine")]
        S_KTRU[("PG JSONB")]
        S_COMP[("PG rules")]
        S_ORIG[("PG fuzzy")]
        S3[("MinIO raw")]
    end

    subgraph Ops["Ops"]
        SCH["scheduler"]
        REDIS[("Redis jobs")]
    end

    WEB --> API
    API --> ORCH
    ORCH --> CLS & RU & KTRU & COMP & ORIG
    CLS --> S_CLS
    RU --> S_RU
    KTRU --> S_KTRU
    COMP --> S_COMP
    ORIG --> S_ORIG
    SCH --> REDIS
    REDIS --> CLS & RU & KTRU & COMP & ORIG
    CLS & RU & KTRU & COMP & ORIG --> S3
```

### 10.3. Sequence: POST /v1/selection/search (mock/live)

```mermaid
sequenceDiagram
    participant C as Client
    participant API as core-api
    participant O as selection-orchestrator
    participant CLS as classifier-service
    participant RU as ru-service
    participant COMP as compliance-service
    participant ORIG as origin-service

    C->>API: POST /v1/selection/search
    API->>O: SelectionRequest
    O->>O: QueryPlanner → ExecutionPlan

    par Retrievers
        O->>CLS: resolve / equivalents
        O->>RU: POST /search (branches)
    end

    CLS-->>O: expanded codes
    RU-->>O: candidates[]

    O->>O: merge + dedupe

    par Enrichment
        O->>COMP: POST /evaluate/pp1875 (batch)
        O->>ORIG: POST /match/gisp (batch)
    end

    COMP-->>O: regime outcomes
    ORIG-->>O: origin outcomes

    O->>O: rank + explain
    O-->>API: SelectionResult
    API->>API: save history
    API-->>C: 200 SelectionResult
```

### 10.4. Sequence: ночной sync registry

```mermaid
sequenceDiagram
    participant SCH as scheduler
    participant Q as Redis
    participant ETL as etl-worker (per service)
    participant SRC as внешний реестр
    participant SVC as registry-service
    participant S3 as MinIO

    SCH->>Q: sync job (ru | classifier | ...)
    Q->>ETL: run
    ETL->>SRC: download
    ETL->>S3: /raw/{source}/{version}/
    ETL->>SVC: upsert normalized data
    Note over SVC: enrichments не затираются
    SVC->>SVC: bump source_version
```

---

## 11. Стек

| Компонент | Выбор | Примечание |
|-----------|-------|------------|
| Язык | Python 3.12 | API, ETL, orchestrator |
| Внешний API | **Django 5 + DRF** | core-api, admin, history; OpenAPI через drf-spectacular или ручная sync с `contracts/` |
| Orchestrator | `libs/med_orchestrator` | Без Django; httpx для HttpRegistryClient |
| ORM / миграции | Django ORM + migrations | У каждого сервиса свои миграции в своей БД |
| Очереди | Redis + **Celery** (или django-q) | ETL, позже batch/documents |
| Файлы | MinIO | Raw dumps |
| Storage registry | **PostgreSQL 16, БД на сервис** | FTS + `pg_trgm` + `pgvector` по назначению, см. §3.2 |
| Frontend | веб-приложение | потребляет `/v1/selection/*` |
| Репозиторий | **один monorepo** | см. §8.4–8.7 |
| Запуск | Docker Compose | monolith → mock multi → live multi |

Kafka на старте **не нужна**. Audit: модели в `services/core/apps/history` или схема `ops` в PostgreSQL.

**Примечание:** в `med-system-overview.md` указан FastAPI — для MED принят **Django + DRF** как основной фреймворк фасада; registry-сервисы могут оставаться Django-проектами в том же monorepo.

---

## 12. Порядок реализации (технический)

Архитектура и контракты — сразу. Код — от mock к live **по одному registry-сервису**. Статусы и детализация — `roadmap.md`.

| Фаза | Deliverable | Критерий готовности | Статус |
|------|-------------|---------------------|--------|
| **A. Contracts** | `contracts/openapi.yaml`, registry/*.yaml, fixtures S01–S06 | Schema валидируется; fixtures покрывают основные ветки | почти готово (нет CI) |
| **B. Mock stack** | core (Django) + `med_orchestrator` + mocks + compose | `POST /search` → 200, валидный `SelectionResult`; `preview-plan` работает | готово |
| **C. History** | persistence запросов в PG | `GET /selection/{id}`, `/history` | готово |
| **D. Live classifier** | classifier-service | resolve кодов на реальных данных | почти готово (эквиваленты — AI-2) |
| **E. Live RU** | ru-service | search в бюджете 15 сек на golden set | почти готово |
| **F. Compliance + origin + KTRU** | compliance, origin, ktru live | Batch enrichment на эталонах AN-07/AN-08 | почти готово (КТРУ — seed) |
| **S. Стабилизация ядра** | единые `match_reasons`, реальные `timing_ms` / `source_versions`, параллельный enrichment, golden set | Метрики качества и p95 измеряются одной командой | новое |
| **G. ETL + ops (хранилище)** | DB-1…5, DB-7 готовы на стенде; деплой — `deploy-db-fresh` | Снос тома + import на прод, когда SSH есть; MinIO/scheduler — дальше |
| **AI-2. Смысловой индекс** | офлайн-обогащение, `pgvector`, ветка `semantic`, эквиваленты НКМИ | Recall@K на golden set выше, чем без вектора; p95 ≤ 15 с | новое |
| **AI-1. Разбор запроса** | `llm-gateway`, `query-parser`, `/v1/selection/parse` | Точность извлечения полей на реальных запросах; ноль выдуманных кодов | новое |
| **H. UI** | web-ui: свободный запрос + форма, список, карточка, экспорт | Полный сценарий запрос → список → карточка → экспорт | не начато |

Зависимости: S → G, AI-1, AI-2; G → AI-2 (пересчёт векторов при импорте); AI-1, AI-2, G → H. AI-1 от реестров не зависит и может идти параллельно.

---

## 13. Отличия от med-system-overview.md

| Тема | med-system-overview | Этот документ |
|------|---------------------|---------------|
| Фреймворк API | FastAPI + Pydantic | **Django 5 + DRF** (monorepo) |
| Репозиторий | Не зафиксирован | **Один monorepo**, `services/` + `libs/` |
| Storage реестров | Единая PG `registry` | Registry-сервисы / apps, storage per pattern |
| Pipeline | Linear search → rules | Orchestrated: planner → retrievers → enrich |
| selection-engine | Модуль + локальная БД | `med_orchestrator` + `RegistryClient` |
| Деплой | Один compose | **Monolith → multi-container**, тот же код |
| pgvector | В core search path | В БД ru-service и classifier, отдельные таблицы эмбеддингов |
| api-gateway | Тонкий proxy | Не нужен на старте; Django core = edge |
| Первый increment | PG migrations + manual RU load | contracts + Django skeleton + mock `/search` |

Оба документа согласуются по: `SelectionRequest`/`SelectionResult`, слоям 2–4, принципу «не ходить во внешние реестры в runtime», enrichments, SLA 15 сек.

---

## 14. Открытые архитектурные решения

1. ~~**NLP в R1 vs слой 2**~~ — **решено:** разбор свободного запроса (AI-1) входит в слой 1; документы остаются в слое 2.
2. ~~**ktru-service**~~ — **решено:** отдельный контейнер `:8103`.
3. ~~**ru-service storage**~~ — **решено:** PostgreSQL FTS + `pg_trgm` + `pgvector`.
4. **ЕРПТ, СТ-1** — вне scope registry-сервисов R1; отдельное решение с экспертом заказчика.
5. **Batch orchestrator** (R2) — `batch-orchestrator` рядом с core-api, не внутри document-service.
6. **LLM для разбора запроса** — провайдер и модель; можно ли отправлять текст заявок во внешний API (иначе — локальная модель).
7. **Модели смыслового индекса** — LLM для офлайн-обогащения и embedding-модель; нужен ли GPU для первичного прохода по каталогу.
8. ~~**Векторное хранилище**~~ — **решено:** `pgvector` в БД ru и classifier.
9. ~~**Разделение хранилищ**~~ — **решено:** БД на сервис в одном инстансе Postgres.

---

## 15. Итог

Целевая архитектура MED:

- **один monorepo** — контракты, `libs/`, Django-сервисы, mocks, docs, смета;
- **core-api** (`services/core`, Django + DRF) — внешний фасад, admin, history;
- **selection-orchestrator** (`libs/med_orchestrator`) — orchestrated pipeline без собственного storage;
- **registry-сервисы** — Django apps (monolith) или отдельные контейнеры (multi) с индивидуальным storage;
- **RegistryClient** — единая абстракция: in-process, HTTP mocks или live;
- **mock-контур** — тот же HTTP API, fixtures; сейчас для тестов и CI;
- **ИИ** — LLM по API разбирает свободный запрос, локальные модели офлайн строят смысловой индекс; решение остаётся за поиском и правилами;
- **контракты** — источник истины для интеграции.

Ключевой сдвиг от упрощённой схемы: **реестры — не таблицы в одной БД, а сервисы с own storage и own sync**, а подбор — **не один search**, а **оркестрация веток и enrichment**. Деплой эволюционирует **modular monolith → multi-container** без смены контрактов и pipeline.
