"""Хук `UserPromptSubmit` Claude Code: попередження перед дорогим ходом.

Читає JSON хука зі stdin (поля за https://code.claude.com/docs/en/hooks.md: `session_id`, `transcript_path`,
`hook_event_name`, `prompt`, у субагенті — `agent_id`). З транскрипту бере контекст останнього ходу асистента
(вхід + запис кешу + читання кешу) і час від нього до зараз.

Блокує (`{"decision": "block", "reason": …}`, exit 0), якщо:
- контекст понад 300 тис. токенів (раз на сесію), або
- пауза понад 60 хв при контексті понад 100 тис. (кеш прострочений — хід запише весь контекст наново).

Повторна відправка проходить: стан за `session_id` у тимчасовій теці ОС (не в репо). Поки після попередження не було
нового ходу асистента, наступний промпт не блокується.

Не блокує (документація каже, що UserPromptSubmit спрацьовує й на ітераціях `/loop`, задачах за розкладом, звітах
фонових субагентів і повідомленнях інших сесій, а поля, що позначає джерело, у вводі хука немає — тому розпізнаємо
за текстом промпту й транскриптом):
- субагентів (`agent_id` у вводі або тека `subagents` у шляху транскрипту);
- slash-команди (промпт починається з `/`, у т. ч. `/loop`, `/compact`) — документація: хук отримує рядок як набраний;
- службові повідомлення, що починаються з тегу (`<task-notification>`, `<system-reminder>`, `<command-…>`) або
  з «Another Claude session sent» (так у транскриптах записано повідомлення інших сесій);
- сесії з розкладом: у транскрипті є виклик `ScheduleWakeup` чи `CronCreate` (ними `/loop` і задачі ставлять
  наступний запуск), або промпт збігається з промптом такого виклику;
- останній записаний промпт із тим самим текстом має нелюдське походження (`origin.kind` ≠ `human`,
  `turnOrigin` = scheduled / task_notification / peer, `promptSource` = system);
- сесії, де в транскрипті є промпти з полем походження, але жодного людського (headless/SDK-запуски).

Будь-яка помилка (немає файлу, битий JSON, права) — пропуск: exit 0 без виводу. На UserPromptSubmit простий текст
у stdout додається в контекст моделі, тому при пропуску скрипт нічого не друкує.

Пороги через змінні оточення: CONTEXT_GUARD_MAX_CTX (300000), CONTEXT_GUARD_PAUSE_MIN (60),
CONTEXT_GUARD_PAUSE_CTX (100000); CONTEXT_GUARD_OFF=1 вимикає; CONTEXT_GUARD_STATE_DIR — тека стану.

Запуск (як хук): python dev/tools/claude_setup/context_guard.py < hook_input.json
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

MAX_CTX = 300_000
PAUSE_MIN = 60
PAUSE_CTX = 100_000
STATE_TTL_DAYS = 7
SCHEDULE_TOOLS = ("ScheduleWakeup", "CronCreate")
NON_HUMAN_TURN = {"scheduled", "task_notification", "peer"}
SERVICE_PREFIXES = ("/", "<", "Another Claude session sent")
# Рядки, які варто розбирати; решту (результати інструментів) пропускаємо без json.loads.
MARKERS = (b'"usage"', b'"origin"', b'"turnOrigin"', b'"promptSource"', b"ScheduleWakeup", b"CronCreate")


def _env_int(env: dict, name: str, default: int) -> int:
    try:
        return int(env.get(name, default))
    except (TypeError, ValueError):
        return default


def _parse_ts(ts) -> dt.datetime | None:
    if not isinstance(ts, str) or not ts:
        return None
    try:
        d = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=dt.UTC)


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def scan_transcript(path: Path) -> dict:
    """Останній хід асистента, промпти розкладу й походження промптів. Текст нікуди не пишеться."""
    info = dict(
        last_id=None,
        last_ts=None,
        last_ctx=0,
        schedule=False,
        schedule_prompts=set(),
        prompt_meta=False,
        human=False,
        last_prompt=None,
    )
    with path.open("rb") as fh:
        for raw in fh:
            if not any(m in raw for m in MARKERS):
                continue
            try:
                r = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(r, dict) or r.get("isSidechain"):
                continue
            kind = r.get("type")
            msg = r.get("message") if isinstance(r.get("message"), dict) else {}
            if kind == "assistant":
                u = msg.get("usage")
                if isinstance(u, dict):
                    c = sum(
                        int(u.get(k) or 0)
                        for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
                    )
                    if c > 0:
                        # стрімінг пише кілька рядків з одним id — беремо максимум
                        mid = msg.get("id") or r.get("uuid")
                        info["last_ctx"] = max(c, info["last_ctx"]) if mid == info["last_id"] else c
                        info["last_id"] = mid
                        info["last_ts"] = _parse_ts(r.get("timestamp")) or info["last_ts"]
                content = msg.get("content")
                for b in content if isinstance(content, list) else []:
                    if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in SCHEDULE_TOOLS:
                        p = (b.get("input") or {}).get("prompt")
                        if isinstance(p, str) and p.strip():
                            info["schedule"] = True
                            info["schedule_prompts"].add(p.strip())
            elif kind == "user" and r.get("toolUseResult") is None:
                origin = r.get("origin") if isinstance(r.get("origin"), dict) else {}
                has_meta = bool(origin) or "turnOrigin" in r or "promptSource" in r
                if not has_meta:
                    continue
                info["prompt_meta"] = True
                okind = origin.get("kind")
                if okind == "human":
                    info["human"] = True
                info["last_prompt"] = dict(
                    text=_text(msg.get("content")).strip(),
                    human=okind == "human"
                    and r.get("turnOrigin") not in NON_HUMAN_TURN
                    and r.get("promptSource") != "system",
                )
    return info


def _state_path(state_dir: Path, session_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id)[:120]
    return state_dir / f"{safe}.json"


def _load_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _cleanup(state_dir: Path, now: float) -> None:
    try:
        for p in state_dir.glob("*.json"):
            if now - p.stat().st_mtime > STATE_TTL_DAYS * 86400:
                p.unlink(missing_ok=True)
    except OSError:
        pass


def _k(n: int) -> str:
    return f"{round(n / 1000)} тис."


def build_reason(ctx: int, pause_min: float | None, size: bool, pause: bool, max_ctx: int, prompt: str) -> str:
    lines = []
    if size:
        lines.append(
            f"Контекст сесії ~{_k(ctx)} токенів (поріг {_k(max_ctx)}). Кожен хід перечитує весь контекст: "
            "правка тут коштує 216–280 тис. одиниць проти ~108 тис. у новому діалозі (аудит 2026-11-04)."
        )
    if pause:
        lines.append(
            f"Пауза {round(pause_min)} хв при контексті ~{_k(ctx)} токенів: кеш уже прострочений, цей хід запише "
            f"весь контекст наново (~{_k(round(ctx * 1.25))} одиниць лише на запис кешу)."
        )
    lines.append(
        "Порада: нова задача — новий діалог з коротким підсумком; продовження тут — спершу /compact, "
        "кілька правок — одним повідомленням."
    )
    lines.append("Щоб усе одно надіслати — надішліть ще раз: у цій сесії повторна відправка пройде.")
    lines.append("Ваш текст (скопіюйте для нового діалогу):")
    lines.append(prompt)
    return "\n".join(lines)


def decide(payload: dict, now: float | None = None, env: dict | None = None) -> dict | None:
    """None — пропустити промпт; dict — JSON-відповідь хука з блокуванням."""
    env = os.environ if env is None else env
    now = time.time() if now is None else now
    if env.get("CONTEXT_GUARD_OFF") == "1":
        return None
    if payload.get("hook_event_name") not in (None, "UserPromptSubmit"):
        return None
    if payload.get("agent_id"):
        return None
    prompt = payload.get("prompt")
    session_id = payload.get("session_id")
    tp = payload.get("transcript_path")
    if not isinstance(prompt, str) or not prompt.strip() or not session_id or not tp:
        return None
    p = prompt.strip()
    if p.startswith(SERVICE_PREFIXES):
        return None
    path = Path(tp)
    if "subagents" in path.parts or not path.is_file():
        return None

    info = scan_transcript(path)
    if not info["last_id"]:
        return None
    if info["schedule"] or p in info["schedule_prompts"]:
        return None
    lp = info["last_prompt"]
    if lp and lp["text"] == p and not lp["human"]:
        return None
    if info["prompt_meta"] and not info["human"]:
        return None

    max_ctx = _env_int(env, "CONTEXT_GUARD_MAX_CTX", MAX_CTX)
    pause_limit = _env_int(env, "CONTEXT_GUARD_PAUSE_MIN", PAUSE_MIN)
    pause_ctx = _env_int(env, "CONTEXT_GUARD_PAUSE_CTX", PAUSE_CTX)
    ctx = info["last_ctx"]
    pause_min = (now - info["last_ts"].timestamp()) / 60 if info["last_ts"] else None

    state_dir = Path(env.get("CONTEXT_GUARD_STATE_DIR") or Path(tempfile.gettempdir()) / "claude_context_guard")
    sp = _state_path(state_dir, str(session_id))
    state = _load_state(sp)
    if state.get("warned_turn") == info["last_id"]:
        return None  # повторна відправка після попередження: нового ходу ще не було

    size = ctx > max_ctx and not state.get("size_warned")
    pause = pause_min is not None and pause_min > pause_limit and ctx > pause_ctx
    if not (size or pause):
        return None

    state_dir.mkdir(parents=True, exist_ok=True)
    _cleanup(state_dir, now)
    state.update(warned_turn=info["last_id"], size_warned=bool(state.get("size_warned") or size), warned_at=now)
    sp.write_text(json.dumps(state), encoding="utf-8")
    return {
        "decision": "block",
        "reason": build_reason(ctx, pause_min, size, pause, max_ctx, prompt),
        # Текст промпту вже є в reason; без цього блок-повідомлення продублювало б його після «Original prompt:».
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "suppressOriginalPrompt": True},
    }


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        out = decide(payload) if isinstance(payload, dict) else None
    except Exception:  # noqa: BLE001 — зупинка оркестратора гірша за економію: будь-яка помилка = пропуск
        return 0
    if out:
        sys.stdout.buffer.write(json.dumps(out, ensure_ascii=True).encode("ascii"))
        sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
