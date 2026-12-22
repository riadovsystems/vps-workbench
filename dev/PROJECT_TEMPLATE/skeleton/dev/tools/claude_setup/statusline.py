"""Рядок стану Claude Code: розмір контексту поточної сесії.

Claude Code запускає команду `statusLine` на кожну зміну розмови, дає JSON сесії в stdin і показує те, що скрипт
надрукував у stdout. За документацією (https://code.claude.com/docs/en/statusline.md) рядок стану виконується локально
й **не витрачає токенів**.

Поля вводу (звірено з документацією 2026-11-05):
- `model.display_name`;
- `context_window.total_input_tokens` — токени в контексті з останньої відповіді API (вхід + запис і читання кешу);
- `context_window.context_window_size` — розмір вікна моделі (200000 або 1000000);
- `context_window.used_percentage` — готовий відсоток від вікна моделі; на початку сесії може бути `null`.

Вивід — один рядок, лише ASCII (консоль Windows у cp1251 ламає інше):

    [Opus 5.5] ctx 312k/400k 78% (31% of 1000k) !300k

- `312k/400k 78%` — контекст відносно порога автостиснення (`autoCompactWindow`, не більше вікна моделі);
- `(31% of 1000k)` — відсоток від вікна моделі, як рахує сам Claude Code;
- `!300k` — контекст понад 300 тис.: дорогий хід, краще новий діалог (поріг як у `context_guard.py`).

Поріг автостиснення: змінна `CLAUDE_CODE_AUTO_COMPACT_WINDOW`, інакше ключ `autoCompactWindow` у
`<CLAUDE_CONFIG_DIR або ~/.claude>/settings.json`; немає — показується лише відсоток від вікна моделі.
Порогову позначку змінює `STATUSLINE_WARN_CTX` (300000). Будь-яка помилка — короткий рядок без падіння.

Установка (`~/.claude/settings.json`, шлях з прямими скісними — команду на Windows запускає Git Bash):

    "statusLine": {"type": "command", "command": "python C:/Users/<user>/.claude/statusline.py"}

Перевірка руками: echo '{"model":{"display_name":"Opus"},"context_window":{"total_input_tokens":312000,
"context_window_size":1000000,"used_percentage":31}}' | python dev/tools/claude_setup/statusline.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

WARN_CTX = 300_000


def _int(value: object) -> int | None:
    try:
        return int(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _k(tokens: int) -> str:
    return f"{round(tokens / 1000)}k"


def compact_window(env: dict[str, str]) -> int | None:
    """Поріг автостиснення зі змінної оточення або з користувацького settings.json."""
    value = _int(env.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW"))
    if value:
        return value
    config_dir = Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    try:
        settings = json.loads((config_dir / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return _int(settings.get("autoCompactWindow")) if isinstance(settings, dict) else None


def render(data: dict, env: dict[str, str]) -> str:
    model = (data.get("model") or {}).get("display_name") or "?"
    ctx = data.get("context_window") or {}
    tokens = _int(ctx.get("total_input_tokens"))
    if tokens is None:
        usage = ctx.get("current_usage") or {}
        parts = [_int(usage.get(k)) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]
        tokens = sum(p for p in parts if p) if any(parts) else None
    size = _int(ctx.get("context_window_size"))
    pct = _int(ctx.get("used_percentage"))
    if not tokens:
        return f"[{model}] ctx --"

    line = f"[{model}] ctx {_k(tokens)}"
    window = compact_window(env)
    if window and size:
        window = min(window, size)
    if window:
        line += f"/{_k(window)} {round(tokens * 100 / window)}%"
        if pct is not None and size:
            line += f" ({pct}% of {_k(size)})"
    elif pct is not None:
        line += f" {pct}%" + (f" of {_k(size)}" if size else "")
    warn = _int(env.get("STATUSLINE_WARN_CTX")) or WARN_CTX
    if tokens > warn:
        line += f" !{_k(warn)}"
    return line


def main() -> int:
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
        line = render(data if isinstance(data, dict) else {}, dict(os.environ))
    except Exception:  # noqa: BLE001 — рядок стану не має падати
        line = "ctx ?"
    sys.stdout.buffer.write(line.encode("ascii", "replace") + b"\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
