# Первый сервис

**Сотруднику InventMed:** [скачать учебный ZIP](https://github.com/InventmedAI/shipment-check/archive/refs/heads/employee-training.zip), распаковать и открыть **00-start.html**. [Результаты испытаний](https://github.com/InventmedAI/shipment-check/blob/employee-training/docs/pilot-results.md). Дальнейший материал этой ветки предназначен исполнителю и оператору.

1. В InventmedAI откройте inventmed-toolkit и выберите **Use this template → Create a new repository**. Создайте копию под задачу и откройте её в Cursor.
2. Передайте агенту [начальный промпт](../INIT_PROMPT.md). Согласуйте владельца, вход, ожидаемый результат, пустой ответ, права на данные и пример приёмки. Запишите их в SERVICE.md и service.yaml. Поле name — уникальное имя для пути и контейнера, например shipment-check.
3. Подготовьте Python 3.12, виртуальное окружение и зависимости из requirements.txt. Выполните `make check`. Для демонстрации установите INVENTMED_FIXTURES=1, выполните `python manage.py migrate` и `python manage.py runserver`. Откройте http://127.0.0.1:8000/.
4. Проверьте пример из examples/input, пустой запрос и экспорт. В новом чате попросите агента прочитать паспорт и изменить один критерий. Повторите тесты и сравните экран с ожидаемым результатом.
5. Создайте ветки dev и main, откройте PR в dev. Для публикации администратор готовит среды по [инструкции](servers.md). Образцы самостоятельных сервисов — [shipment-check](https://github.com/InventmedAI/shipment-check) и [bid-check](https://github.com/InventmedAI/bid-check).
