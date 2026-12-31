# Передача конструктора

**Сотруднику InventMed:** [скачать учебный ZIP](https://github.com/InventmedAI/shipment-check/archive/refs/heads/employee-training.zip), распаковать и открыть **00-start.html**. [Результаты испытаний](https://github.com/InventmedAI/shipment-check/blob/employee-training/docs/pilot-results.md). Дальнейший материал этой ветки предназначен исполнителю и оператору.

## Пилот

1. `shipment-check` собран из шаблона: паспорт, экран проверки отгрузки, `make check`.
2. `bid-check` собран как второй сервис: проверка заявки по номеру извещения ЕИС.
3. Локальный экран шаблона проверен в браузере: пустой запрос, таблица, фильтр, выгрузка, `/status`.
4. Имитация платформы на stage отвечает теми же путями `/v1/...` и кодом `401` без ключа.

## Что ещё нужно для живого контура

- DNS `id.medtech.incetro.ru`, `stage-services.medtech.incetro.ru`, `services.medtech.incetro.ru`
- Адреса и доступы серверов `stage-services` и `prod-services`
- Секреты Keycloak, ключи выкладки GitHub, сервисные ключи платформы
- Учётка администратора InventMed ID
- Права администратора организации InventmedAI, если создание репозитория или защита веток недоступны участнику
