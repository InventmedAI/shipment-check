"""Настроить защиту веток и environments. При нехватке прав остановиться."""

from __future__ import annotations

import json
import subprocess
import sys


def run(args: list[str], payload=None) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, input=payload)


def main() -> int:
    repo = sys.argv[1] if len(sys.argv) > 1 else ""
    if not repo:
        print("Укажите репозиторий вида InventmedAI/имя")
        return 1
    view = run(["gh", "repo", "view", repo, "--json", "name"])
    if view.returncode != 0:
        print("Нет доступа к репозиторию. Нужны права admin в организации InventmedAI.")
        print(view.stderr)
        return 1
    for env in ("stage-services", "prod-services"):
        created = run(["gh", "api", f"repos/{repo}/environments/{env}", "-X", "PUT"])
        if created.returncode != 0:
            print(f"Не удалось создать environment {env}. Нужны права admin.")
            print(created.stderr)
            return 1
    protection = {
        "required_status_checks": {"strict": True, "contexts": ["check"]},
        "enforce_admins": True,
        "required_pull_request_reviews": {"required_approving_review_count": 1},
        "restrictions": None,
    }
    for branch in ("dev", "main"):
        protected = run(
            [
                "gh",
                "api",
                f"repos/{repo}/branches/{branch}/protection",
                "-X",
                "PUT",
                "--input",
                "-",
            ], json.dumps(protection)
        )
        if protected.returncode != 0:
            print(f"Не удалось закрыть прямой push в {branch}. Нужны права admin.")
            print(protected.stderr)
            return 1
    print(json.dumps({"repo": repo, "environments": ["stage-services", "prod-services"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
