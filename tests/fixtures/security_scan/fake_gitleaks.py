"""Заглушка gitleaks для tests/check_security_scan.py: пише JSON-звіт у --report-path, як `gitleaks git`.

FAKE_GITLEAKS_LOG — файл, куди дописати шлях звіту (тест перевіряє, що сирий звіт видалено після розбору).
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_secrets import FIXTURE, OLD, SHORT, TOKEN  # noqa: E402

args = sys.argv[1:]
assert args[0] == "git", args
report = Path(args[args.index("--report-path") + 1])
if os.environ.get("FAKE_GITLEAKS_LOG"):
    with open(os.environ["FAKE_GITLEAKS_LOG"], "a", encoding="utf-8") as fh:
        fh.write(str(report) + "\n")


def leak(file, secret, commit, rule="generic-api-key", line=3):
    return {
        "RuleID": rule,
        "Description": f"Detected a Generic API Key, potentially exposing access ({secret})",
        "File": file,
        "StartLine": line,
        "Match": f"key = '{secret}'",
        "Secret": secret,
        "Commit": commit,
        "Author": "Someone",
        "Email": "someone@example.com",
    }


if "--staged" in args:
    leaks = []
elif "--pre-commit" in args:
    leaks = [leak("app/local.py", SHORT, "", rule="password")]
else:
    leaks = [
        leak("app/settings.py", TOKEN, "a1" * 6),
        leak("app/settings.py", TOKEN, "0f" * 6),
        leak("app/old.py", OLD, "11" * 8),
        leak("tests/fixtures/keys.txt", FIXTURE, "99" * 6),
    ]
report.write_text(json.dumps(leaks), encoding="utf-8")
