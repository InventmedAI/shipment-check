STATUSES = {
    "checked": "проверено",
    "review": "нужна проверка",
    "missing": "не найдено",
    "nodata": "нет данных",
    "skipped": "не обработано",
}

def rows_from_search(payload: dict) -> list[dict]:
    rows = []
    for item in payload.get("candidates") or []:
        rows.append(
            {
                "name": item.get("name") or item.get("stable_id") or "",
                "stable_id": item.get("stable_id") or "",
                "status": item.get("status") or "review",
                "status_label": STATUSES.get(item.get("status") or "review", "нужна проверка"),
                "source": item.get("source_url") or "",
            }
        )
    return rows
