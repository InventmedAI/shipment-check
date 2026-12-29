from django.conf import settings

LABELS = {
    "local": "локально",
    "stage": "пробная версия",
    "prod": "рабочая",
}

def env_label(request):
    env = getattr(settings, "SERVICE_ENV", "local")
    return {
        "service_env": env,
        "service_env_label": LABELS.get(env, env),
        "demo_mode": True if env == "local" else False,
    }
