# Серверы сервисов

- Stage: `https://stage-services.medtech.incetro.ru/<имя>`
- Production: `https://services.medtech.incetro.ru/<имя>`

На каждом сервере: Docker, reverse proxy, TLS, изоляция контейнеров, лимиты,
секреты вне Git, маршрут `/<имя-сервиса>/`.

Исходящие соединения сервиса — только к API своей среды и к InventMed ID.
На stage дополнительно работает имитация платформы. Боевой `medtech.incetro.ru`
со stage не вызывается.

Env-файлы серверов пока пустые: адреса и ключи появятся позже.
