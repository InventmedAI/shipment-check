# inventmed-toolkit

**Сотруднику InventMed:** [скачать учебный ZIP](https://github.com/InventmedAI/shipment-check/archive/refs/heads/employee-training.zip), распаковать и открыть **00-start.html**. [Результаты испытаний](https://github.com/InventmedAI/shipment-check/blob/employee-training/docs/pilot-results.md). Дальнейший материал этой ветки предназначен исполнителю и оператору.

Шаблон Django-сервиса InventMed, Python SDK, общие rules и skills.

Сотрудник создаёт репозиторий из этого шаблона в организации InventmedAI,
открывает его в Cursor и вставляет текст из `INIT_PROMPT.md`.

Платформа остаётся на `https://medtech.incetro.ru`. Сервис ходит туда
только с ключом своей среды. Внутренние порты реестров сервису недоступны.

Локально: `make demo`. Проверки: `make check`. Выкладка: только через CI.

[Комплект документации заказчика](docs/README.md)
