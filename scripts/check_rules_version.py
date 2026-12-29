from pathlib import Path
import sys
import yaml

root = Path(__file__).resolve().parents[1]
data = yaml.safe_load((root / "service.yaml").read_text(encoding="utf-8"))
version = str(data.get("rules_version") or "")
marker = root / ".cursor" / "rules" / "VERSION"
if not version or not marker.exists() or marker.read_text(encoding="utf-8").strip() != version:
    print("Версия rules в service.yaml не совпадает с .cursor/rules/VERSION")
    sys.exit(1)
print(version)
