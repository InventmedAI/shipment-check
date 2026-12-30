# Подготовка среды

На каждом выделенном Linux-хосте установите Docker Engine, bash, curl, python3, flock и Caddy. Предоставьте пользователю выкладки доступ к Docker. Для закрытого пакета GHCR выполните docker login ghcr.io на каждом хосте от имени пользователя выкладки с правом чтения пакета. Для Actions разрешите запись пакета в репозитории.

Создайте /srv/inventmed/ИМЯ для пользователя выкладки. Запишите в файл port свободный уникальный порт (например 18101). Создайте service.env по .env.stage.example или .env.prod.example, задайте режим среды, DJANGO_SECRET_KEY, ключ API и значения OIDC. Установите права 0600. Создайте клиента InventMed ID, назначьте роль и зарегистрируйте точный HTTPS callback /ИМЯ/auth/callback. Внешний прокси должен быть единственной точкой входа. На stage укажите доступный из контейнера URL имитации платформы и её ключ. На prod используйте https://medtech.incetro.ru.

Запустите Caddy на хосте. Для каждого сервиса добавьте маршрут в существующий блок домена stage-services.medtech.incetro.ru или services.medtech.incetro.ru, подставив реальное имя и порт. Сохраните остальные маршруты. Пример:

```caddy
redir /shipment-check /shipment-check/
handle_path /shipment-check/* {
    reverse_proxy 127.0.0.1:18101
}
```

Проверьте конфигурацию Caddy и перезагрузите её. Для stage обеспечьте отдельный доступ к platform-mock из сети контейнера. TLS и DNS настраивает владелец домена.

Создайте GitHub Environments stage-services и prod-services. В каждом задайте DEPLOY_HOST, DEPLOY_USER, DEPLOY_SSH_KEY и DEPLOY_KNOWN_HOSTS (строка known_hosts, отпечаток проверяет администратор). Ограничьте ветки среды и назначьте согласующего production. Защитите dev и main обязательным PR и проверкой check. Для rollback дайте защищённой main право запускать workflow в выбранной среде. Не выдавайте эти секреты PR из внешних репозиториев.
