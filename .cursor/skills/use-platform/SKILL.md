---
name: use-platform
description: Вызвать платформу через SDK
---

```python
from inventmed import InventMed
med = InventMed.from_env()
result = med.selection.search(query_text="Шприц одноразовый 5 мл")
```

- Только внешний фасад.
- `POST /v1/selection/search` не повторяй автоматически.
- Пустой список — нормальный ответ.
