"""Заглушка semgrep для tests/check_security_scan.py: друкує JSON у форматі `semgrep scan --json`.

FAKE_SEMGREP_FAIL=1 — імітує збій (як semgrep, що не стартує на Windows): код 2, без JSON.
"""

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_secrets import TOKEN  # noqa: E402

if os.environ.get("FAKE_SEMGREP_FAIL"):
    sys.stderr.write("semgrep-core: fatal error\n")
    sys.exit(2)

assert "--metrics=off" in sys.argv, "semgrep без --metrics=off"
# Як справжній semgrep: до ID правила дописується шлях теки конфігу крапками (D.x.rules.python).
conf = Path(sys.argv[sys.argv.index("--config") + 1])
prefix = re.sub(r"[\\/:]+", ".", str(conf.parent)).strip(".") + "."
src = Path("app/settings.py").read_bytes()
a = src.index(TOKEN.encode())
b = a + len(TOKEN)
line = src[:a].count(b"\n") + 1
sql = src.index(b"cursor.execute")
results = [
    {
        "check_id": prefix + "generic.secrets.security.detected-generic-api-key.detected-generic-api-key",
        "path": "app/settings.py",
        "start": {"line": line, "col": 1, "offset": a},
        "end": {"line": line, "col": 1, "offset": b},
        "extra": {"message": f"Generic API key {TOKEN} detected", "severity": "ERROR", "lines": src.decode()},
    },
    {
        "check_id": prefix + "python.lang.security.audit.formatted-sql-query.formatted-sql-query",
        "path": "./app/settings.py",
        "start": {"line": src[:sql].count(b"\n") + 1, "col": 1, "offset": sql},
        "end": {"line": src[:sql].count(b"\n") + 1, "col": 1, "offset": sql + 14},
        "extra": {"message": f"SQL з f-рядком | key={TOKEN}", "severity": "WARNING", "lines": "x"},
    },
]
# те саме правило з двох наборів (p/python і p/django) — має лишитись один рядок; csrf-token — не секрет
csrf = {
    "check_id": prefix + "python.django.security.django-no-csrf-token.django-no-csrf-token",
    "path": "app/settings.py",
    "start": {"line": 1, "col": 1, "offset": 0},
    "end": {"line": 1, "col": 1, "offset": 5},
    "extra": {
        "message": "Manually-created forms in django templates should specify a csrf_token",
        "severity": "WARNING",
    },
}
results += [csrf, dict(csrf)]
print(json.dumps({"version": "fake", "results": results, "errors": [{"type": "Syntax error"}]}))
