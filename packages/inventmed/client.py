from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx

from inventmed.errors import (
    AccessDenied,
    InventMedError,
    NotFound,
    SchemaError,
    Timeout,
    Unavailable,
)

INTERNAL_MARKERS = (":8101", ":8102", ":8103", ":8104", ":8105", ":8106")


class SelectionAPI:
    def __init__(self, client: "InventMed"):
        self.client = client

    def search(self, *, query_text: str, **extra) -> dict[str, Any]:
        payload = {"query_text": query_text, **extra}
        return self.client.request("POST", "/v1/selection/search", json=payload, retry=False)

    def get(self, request_id: str) -> dict[str, Any]:
        return self.client.request("GET", f"/v1/selection/{request_id}")


class RuAPI:
    def __init__(self, client: "InventMed"):
        self.client = client

    def certificates(self, **params) -> dict[str, Any]:
        return self.client.request("GET", "/v1/ru/certificates", params=params)

    def certificate(self, source_uid: str) -> dict[str, Any]:
        return self.client.request("GET", f"/v1/ru/certificates/{source_uid}")

    def item(self, stable_id: str) -> dict[str, Any]:
        return self.client.request("GET", f"/v1/items/{stable_id}")

    def characteristics(self, stable_ids: list[str]) -> dict[str, Any]:
        return self.client.request(
            "POST",
            "/v1/ru/characteristics/lookup",
            json={"stable_ids": stable_ids},
            retry=False,
        )


class EisAPI:
    def __init__(self, client: "InventMed"):
        self.client = client

    def notices(self, **params) -> dict[str, Any]:
        return self.client.request("GET", "/v1/eis/notices", params=params)

    def notice(self, reestr_number: str) -> dict[str, Any]:
        return self.client.request("GET", f"/v1/eis/notices/{reestr_number}")


class KtruAPI:
    def __init__(self, client: "InventMed"):
        self.client = client

    def get(self, code: str) -> dict[str, Any]:
        return self.client.request("GET", f"/v1/ktru/{code}")


class CatalogAPI:
    def __init__(self, client: "InventMed"):
        self.client = client

    def services(self) -> dict[str, Any]:
        return self.client.request("GET", "/v1/catalog/services")


class InventMed:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str = "",
        fixture_mode: bool = False,
        timeout: float = 20.0,
        fixtures_dir: Path | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.fixture_mode = fixture_mode
        self.timeout = timeout
        self.fixtures_dir = fixtures_dir or Path(__file__).resolve().parents[2] / "contracts" / "fixtures" / "platform"
        self.selection = SelectionAPI(self)
        self.ru = RuAPI(self)
        self.eis = EisAPI(self)
        self.ktru = KtruAPI(self)
        self.catalog = CatalogAPI(self)
        self.last_request_id = ""

    @classmethod
    def from_env(cls) -> "InventMed":
        fixtures = os.environ.get("INVENTMED_FIXTURES", "").lower() in {"1", "true", "yes"}
        base_url = os.environ.get("PLATFORM_BASE_URL", "").rstrip("/")
        if not base_url:
            fixtures = True
            base_url = "http://fixture.local"
        for marker in INTERNAL_MARKERS:
            if marker in base_url:
                raise InventMedError("Адрес платформы должен быть внешним фасадом")
        return cls(
            base_url=base_url,
            api_key=os.environ.get("PLATFORM_API_KEY", ""),
            fixture_mode=fixtures,
            timeout=float(os.environ.get("INVENTMED_TIMEOUT_SEC", "20")),
        )

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: dict | None = None,
        retry: bool = True,
    ) -> dict[str, Any]:
        if self.fixture_mode:
            return self._fixture(method, path, params=params, payload=json)
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        attempts = 1 if method.upper() == "POST" or not retry else 2
        last_error: Exception | None = None
        for _ in range(attempts):
            try:
                response = httpx.request(
                    method,
                    f"{self.base_url}{path}",
                    params=params,
                    json=json,
                    headers=headers,
                    timeout=self.timeout,
                )
                return self._parse(response)
            except httpx.TimeoutException as exc:
                last_error = Timeout("Платформа не ответила вовремя", code="timeout")
                if method.upper() == "POST":
                    raise last_error from exc
            except httpx.HTTPError as exc:
                last_error = Unavailable("Источник временно недоступен", code="unavailable")
                if method.upper() == "POST":
                    raise last_error from exc
        raise last_error or Unavailable("Источник временно недоступен")

    def _parse(self, response: httpx.Response) -> dict[str, Any]:
        if response.status_code == 401:
            raise AccessDenied("Требуется ключ доступа", code="unauthorized", status_code=401)
        if response.status_code == 403:
            raise AccessDenied("Недостаточно прав", code="forbidden", status_code=403)
        if response.status_code == 404:
            raise NotFound("Не найдено", code="not_found", status_code=404)
        if response.status_code == 503:
            raise Unavailable("Источник временно недоступен", code="unavailable", status_code=503)
        if response.status_code >= 400:
            raise InventMedError("Платформа вернула ошибку", status_code=response.status_code)
        try:
            payload = response.json()
        except ValueError as exc:
            raise SchemaError("Ответ платформы не JSON") from exc
        if not isinstance(payload, dict):
            raise SchemaError("Ответ платформы не объект")
        self.last_request_id = str(payload.get("request_id") or "")
        return payload

    def _load(self, name: str) -> dict[str, Any]:
        return json.loads((self.fixtures_dir / name).read_text(encoding="utf-8"))

    def _fixture(self, method: str, path: str, *, params, payload) -> dict[str, Any]:
        if path == "/v1/selection/search":
            query = str((payload or {}).get("query_text") or "")
            if not query:
                return {"request_id": "demo-empty", "candidates": []}
            return {
                "request_id": "demo-search-1",
                "query_text": query,
                "candidates": [
                    {
                        "stable_id": "ru:DEMO-RU-001:model-001",
                        "name": "Шприц 5 мл",
                        "status": "checked",
                    }
                ],
            }
        if path.startswith("/v1/selection/"):
            return {"request_id": path.rsplit("/", 1)[-1], "candidates": []}
        if path == "/v1/ru/certificates":
            return self._load("ru_certificates.json")
        if path.startswith("/v1/ru/certificates/"):
            return self._load("ru_certificate.json")
        if path.startswith("/v1/items/"):
            return self._load("item.json")
        if path == "/v1/ru/characteristics/lookup":
            return self._load("ru_characteristics.json")
        if path == "/v1/eis/notices":
            data = self._load("eis_notices.json")
            q = str((params or {}).get("q") or "")
            if q == "нет-такого-извещения":
                return {"count": 0, "results": []}
            return data
        if path.startswith("/v1/eis/notices/"):
            number = path.rsplit("/", 1)[-1]
            if number == "__unavailable__":
                raise Unavailable("Источник временно недоступен", code="unavailable", status_code=503)
            notice = self._load("eis_notice.json")
            if number != notice.get("reestr_number"):
                raise NotFound("Не найдено", code="not_found", status_code=404)
            return notice
        if path.startswith("/v1/ktru/"):
            return self._load("ktru.json")
        if path == "/v1/catalog/services":
            return self._load("catalog.json")
        raise NotFound("Не найдено", code="not_found", status_code=404)
