"""Обгортка над dev/check_locale_completeness.py в pytest, щоб перевірка повноти
перекладу падала в тому самому прогоні, що й решта тестів, а не лише окремою командою.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_locale_completeness_script_passes():
    result = subprocess.run(
        [sys.executable, str(ROOT / "dev" / "check_locale_completeness.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
