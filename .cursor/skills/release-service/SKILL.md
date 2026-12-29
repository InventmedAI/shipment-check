---
name: release-service
description: Выпустить версию через stage и production
---

1. PR из `feature/*` в `dev`, дождись `make check`.
2. После слияния в `dev` проверь stage в браузере.
3. PR из `dev` в `main` выкладывает тот же образ по digest.
4. После выкладки проверь `/health`, `/ready` и smoke.
5. При сбое откати на предыдущий образ.
