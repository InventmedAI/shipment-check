# Комплект заказчика InventMed AI

**Сотруднику InventMed:** [скачать учебный ZIP](https://github.com/InventmedAI/shipment-check/archive/refs/heads/employee-training.zip), распаковать и открыть **00-start.html**. [Результаты испытаний](https://github.com/InventmedAI/shipment-check/blob/employee-training/docs/pilot-results.md). Дальнейший материал этой ветки предназначен исполнителю и оператору.

## Архитектура основной платформы InventMed AI

![Архитектура ядра InventMed AI](inventmed-core.svg)

[Открыть схему отдельно](inventmed-core.svg)

[Архитектурная схема комплекса (PDF)](InventMed_Architecture.pdf) · [Проектный справочник разработчика](developer-reference.md). Справочник содержит проектные примеры. Действующий порядок выпуска приведён в operator.md.

| Кто работает | С чего начать | Результат |
|---|---|---|
| Руководитель или аналитик | [Основная система](platform.md) | Понимание источников, результата подбора и границ пилота |
| Автор сервиса | [Первый сервис](first-service.md), [архитектура](architecture.md), [начальный промпт](../INIT_PROMPT.md) | Отдельный репозиторий с экраном и проверяемым примером |
| Разработчик интеграции | [Контракт платформы](platform-openapi.yaml), [SDK](../packages/inventmed/client.py), [контракт сервиса](../contracts/openapi.yaml) | Сервис обращается к платформе по разрешённым операциям |
| Администратор | [Доступ](access.md), [подготовка хоста](servers.md), [выпуск и восстановление](operator.md) | Управление средами, ролями и версиями |
| Ответственный за приёмку | [Проверка передачи](acceptance.md), [руководство пользователя](user-guide.md) | Воспроизводимый сценарий и протокол результата |

[Все Markdown-файлы трёх репозиториев](github-index.md)
