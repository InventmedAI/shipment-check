from django.urls import path

from app import views
from config import oidc

urlpatterns = [
    path("", views.home, name="home"),
    path("run", views.run, name="run"),
    path("export", views.export, name="export"),
    path("status", views.status_page, name="status"),
    path("health", views.health, name="health"),
    path("ready", views.ready, name="ready"),
    path("auth/login", oidc.login_view, name="auth-login"),
    path("auth/callback", oidc.callback_view, name="auth-callback"),
    path("auth/logout", oidc.logout_view, name="auth-logout"),
]
