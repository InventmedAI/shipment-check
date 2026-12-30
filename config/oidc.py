from __future__ import annotations

import secrets
from urllib.parse import urlencode

import httpx
from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect


OPEN_PREFIXES = ("/health", "/ready", "/auth/", "/static/")


def enabled() -> bool:
    return bool(getattr(settings, "KEYCLOAK_ENABLED", False))


def issuer() -> str:
    base = str(getattr(settings, "KEYCLOAK_URL", "")).rstrip("/")
    realm = getattr(settings, "KEYCLOAK_REALM", "inventmed")
    return f"{base}/realms/{realm}"


class InventMedIdMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not enabled():
            return self.get_response(request)
        if any(request.path_info.startswith(prefix) for prefix in OPEN_PREFIXES):
            return self.get_response(request)
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            roles = request.session.get("inventmed_roles") or []
            role = getattr(settings, "KEYCLOAK_ROLE", "")
            if role and role in roles:
                return self.get_response(request)
            return HttpResponse("Недостаточно прав InventMed ID", status=403)
        return redirect((settings.FORCE_SCRIPT_NAME or "") + "/auth/login?" + urlencode({"next": request.path}))


def login_view(request):
    if not enabled():
        return HttpResponse("InventMed ID выключен", status=404)
    state = secrets.token_urlsafe(16)
    request.session["oidc_state"] = state
    request.session["oidc_next"] = request.GET.get("next") or "/"
    query = urlencode(
        {
            "client_id": settings.KEYCLOAK_CLIENT_ID,
            "response_type": "code",
            "scope": "openid profile email",
            "redirect_uri": request.build_absolute_uri((settings.FORCE_SCRIPT_NAME or "") + "/auth/callback"),
            "state": state,
        }
    )
    return HttpResponseRedirect(f"{issuer()}/protocol/openid-connect/auth?{query}")


def callback_view(request):
    if request.GET.get("state") != request.session.get("oidc_state"):
        return HttpResponse("Некорректный вход", status=400)
    code = request.GET.get("code") or ""
    try:
        token = httpx.post(
            f"{issuer()}/protocol/openid-connect/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": settings.KEYCLOAK_CLIENT_ID,
                "client_secret": settings.KEYCLOAK_CLIENT_SECRET,
                "redirect_uri": request.build_absolute_uri((settings.FORCE_SCRIPT_NAME or "") + "/auth/callback"),
            },
            timeout=15,
        )
        info = httpx.get(
            f"{issuer()}/protocol/openid-connect/userinfo",
            headers={"Authorization": f"Bearer {token.json().get('access_token', '')}"},
            timeout=15,
        )
    except httpx.HTTPError:
        return HttpResponse("InventMed ID недоступен", status=503)
    if token.status_code >= 400 or info.status_code >= 400:
        return HttpResponse("InventMed ID отклонил вход", status=401)
    profile = info.json()
    email = profile.get("email") or profile.get("preferred_username") or "user"
    roles = ((profile.get("realm_access") or {}).get("roles")) or []
    User = get_user_model()
    user, _created = User.objects.get_or_create(username=email, defaults={"email": email})
    login(request, user)
    request.session["inventmed_roles"] = list(roles)
    return redirect(request.session.pop("oidc_next", "/") or "/")


def logout_view(request):
    logout(request)
    return redirect((settings.FORCE_SCRIPT_NAME or "") + "/")
