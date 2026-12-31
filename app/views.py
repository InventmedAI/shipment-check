from __future__ import annotations

import csv
from io import StringIO

from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST
from inventmed import InventMed
from inventmed.errors import InventMedError

from app.domain import rows_from_search


def health(request):
    return JsonResponse({"status": "ok"})


def ready(request):
    return JsonResponse({"status": "ready"})


def status_page(request):
    med = InventMed.from_env()
    return render(
        request,
        "status.html",
        {"health": "ok", "ready": "ready", "demo": med.fixture_mode},
    )


@require_GET
def home(request):
    return render(request, "home.html", {"rows": [], "state": "idle", "query": ""})


@require_POST
def run(request):
    request.session.pop("last_rows", None)
    query = (request.POST.get("query") or "").strip()
    uploaded = request.FILES.get("file")
    if uploaded and not query:
        query = uploaded.read().decode("utf-8", errors="replace").strip()
    if not query:
        return render(
            request,
            "home.html",
            {"rows": [], "state": "empty", "query": "", "message": "Введите запрос или загрузите файл"},
        )
    med = InventMed.from_env()
    try:
        payload = med.selection.search(query_text=query)
    except InventMedError as exc:
        return render(
            request,
            "home.html",
            {"rows": [], "state": "error", "query": query, "message": str(exc)},
        )
    rows = rows_from_search(payload)
    state = "empty" if not rows else "ok"
    request.session["last_rows"] = rows
    return render(
        request,
        "home.html",
        {
            "rows": rows,
            "state": state,
            "query": query,
            "request_id": payload.get("request_id") or "",
            "demo": med.fixture_mode,
        },
    )


@require_GET
def export(request):
    rows = request.session.get("last_rows") or []
    buffer = StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["name", "stable_id", "status"])
    for row in rows:
        writer.writerow([row.get("name"), row.get("stable_id"), row.get("status")])
    response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="result.csv"'
    return response
