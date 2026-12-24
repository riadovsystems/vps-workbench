"""Розсилка в Telegram за стандартом (розділ 13 `dev/docs/PRIVACY_STANDARD.md`).

Розкладається з кістяка `stack` цілим файлом і руками в проєкті не правиться. Перевіряє еталонний код
`dev/docs/privacy_kit.py` проєкту — лише стандартна бібліотека, без мережі, з фейковим годинником і фейковим Bot API:

- темп `BroadcastThrottle`: не більше 25 повідомлень за будь-яку секунду, рівномірно; той самий приватний чат — не
  частіше 1 на 1 с, та сама група — 1 на 3 с (не більше 20 на хвилину); темп понад межу Telegram — відмова;
- `TelegramSender.deliver`: 429 з `parameters.retry_after` (і заголовок `Retry-After`), 403 → `blocked`, 400 → `failed`,
  5xx і мережа → `error`; токен і текст не потрапляють у лог;
- `broadcast`: 429 — пауза не менше `retry_after` і той самий адресат ще раз; 403 — одна спроба, `blocked`; кожному
  — рівно одне успішне повідомлення; зупинка посеред пачки повертає незроблене в `pending`, повторний запуск
  продовжує без дублів; `sending` після падіння (`unknown`) не надсилається; у лог — лише лічильники.

Запуск: `python tests/check_privacy_broadcast.py` (код 0 — усе гаразд, 1 — ні).
"""

from __future__ import annotations

import importlib.util
import io
import json
import logging
import sys
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "dev" / "docs" / "privacy_kit.py"
BOT_TOKEN = "123456:SECRET-token-value"


def load_kit():
    spec = importlib.util.spec_from_file_location("broadcast_privacy_kit", KIT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Clock:
    """Фейковий час: `sleep` лише пересуває годинник."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        assert seconds >= 0, seconds
        self.now += seconds
        self.slept += seconds


class Response:
    def __init__(self, body: bytes) -> None:
        self.body = body

    def read(self) -> bytes:
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None


def http_error(code: int, body: dict | None, headers: dict | None = None) -> urllib.error.HTTPError:
    raw = json.dumps(body).encode() if body is not None else b""
    return urllib.error.HTTPError("https://api.telegram.org/x", code, "err", headers or {}, io.BytesIO(raw))


class FakeApi:
    """Фейковий `urlopen`: `plan` — chat_id → список відповідей по черзі (останню повторює); решта — успіх."""

    def __init__(self, clock: Clock, plan: dict[str, list] | None = None) -> None:
        self.clock = clock
        self.plan = plan or {}
        self.calls: list[tuple[float, str, dict]] = []

    def __call__(self, request, timeout=None):
        body = json.loads(request.data.decode("utf-8"))
        chat = str(body["chat_id"])
        self.calls.append((self.clock(), chat, body))
        answers = self.plan.get(chat)
        answer = (answers.pop(0) if len(answers) > 1 else answers[0]) if answers else "ok"
        if isinstance(answer, Exception):
            raise answer
        if answer == "ok":
            return Response(b'{"ok": true, "result": {"message_id": 1}}')
        return Response(answer)


class Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


class Store:
    """«БД» розсилки в пам'яті: рядок на адресата зі статусом, як у проєкті."""

    def __init__(self, kit, chats: list[str]) -> None:
        self.kit = kit
        self.rows = {index: {"chat": chat, "status": "pending", "code": None} for index, chat in enumerate(chats)}
        self.marks: list[tuple[int, str]] = []

    def claim(self, limit: int):
        picked = [key for key, row in self.rows.items() if row["status"] == "pending"][:limit]
        for key in picked:
            self.rows[key]["status"] = "sending"
        return [
            self.kit.Recipient(key, self.rows[key]["chat"], f"текст для {self.rows[key]['chat']}") for key in picked
        ]

    def mark(self, key, status: str, code) -> None:
        self.rows[key].update(status=status, code=code)
        self.marks.append((key, status))

    def recover(self) -> None:
        for row in self.rows.values():
            if row["status"] == "sending":
                row["status"] = self.kit.BROADCAST_INTERRUPTED


def main() -> int:
    errors: list[str] = []

    def check(cond: bool, message: str) -> None:
        if not cond:
            errors.append(message)

    if not KIT.is_file():
        print(f"FAIL check_privacy_broadcast: немає {KIT}")
        return 1
    kit = load_kit()
    for name in ("BroadcastThrottle", "SendResult", "Recipient", "broadcast", "is_group_chat"):
        if not hasattr(kit, name):
            print(f"FAIL check_privacy_broadcast: у privacy_kit.py немає {name} — розкласти кіт із кістяка stack")
            return 1
    capture = Capture()
    kit_log = logging.getLogger("privacy_kit")
    kit_log.addHandler(capture)
    kit_log.setLevel(logging.DEBUG)

    # ── Темп: ≤ 25 за будь-яку секунду, рівномірно ──
    clock = Clock()
    throttle = kit.BroadcastThrottle(clock=clock, sleep=clock.sleep)
    times = []
    for index in range(200):
        throttle.wait(10_000 + index)
        times.append(clock())
    gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
    check(min(gaps) >= 1 / 25 - 1e-9, f"інтервал між повідомленнями {min(gaps):.4f} с < 40 мс")
    # Вікно [t, t + 1 с); 1e-6 — похибка плаваючої коми на межі (26-те рівно через 1,000 с — уже наступна секунда).
    window = max(sum(1 for t in times if start <= t < start + 1 - 1e-6) for start in times)
    check(window <= 25, f"за секунду {window} повідомлень > 25")
    check(window <= kit.TELEGRAM_BULK_PER_SEC, "темп вище межі Telegram ~30/с")

    # ── Той самий приватний чат — 1 на 1 с; група — 1 на 3 с (≤ 20 на хвилину) ──
    clock = Clock()
    throttle = kit.BroadcastThrottle(clock=clock, sleep=clock.sleep)
    private = []
    for _ in range(5):
        throttle.wait(42)
        private.append(clock())
    check(
        all(b - a >= 1.0 - 1e-9 for a, b in zip(private, private[1:], strict=False)),
        f"той самий чат частіше 1/с: {private}",
    )
    group = []
    for _ in range(25):
        throttle.wait(-100500)
        group.append(clock())
    check(
        all(b - a >= 3.0 - 1e-9 for a, b in zip(group, group[1:], strict=False)),
        "та сама група частіше 1 на 3 с",
    )
    per_minute = max(sum(1 for t in group if start <= t < start + 60) for start in group)
    check(per_minute <= 20, f"у групу {per_minute} повідомлень за хвилину > 20")
    check(kit.is_group_chat("@channel") and kit.is_group_chat(-1) and not kit.is_group_chat(7), "is_group_chat")
    for bad in ({"rate_per_sec": 31}, {"rate_per_sec": 0}, {"chat_interval": 0.5}, {"group_interval": 1.0}):
        try:
            kit.BroadcastThrottle(**bad)
            check(False, f"BroadcastThrottle({bad}) прийнято — ширше за межу Telegram")
        except ValueError:
            pass

    # ── deliver: класифікація відповідей Bot API, без винятків ──
    clock = Clock()
    cases = {
        "429": (http_error(429, {"ok": False, "error_code": 429, "parameters": {"retry_after": 7}}), "flood", 7.0),
        "429h": (http_error(429, None, {"Retry-After": "4"}), "flood", 4.0),
        "403": (
            http_error(403, {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked"}),
            "blocked",
            None,
        ),
        "400": (http_error(400, {"ok": False, "error_code": 400}), "failed", None),
        "502": (http_error(502, None), "error", None),
        "net": (urllib.error.URLError("down"), "error", None),
        "okfalse": (b'{"ok": false, "error_code": 429, "parameters": {"retry_after": 3}}', "flood", 3.0),
    }
    for label, (answer, status, retry) in cases.items():
        api = FakeApi(clock, {"5": [answer]})
        sender = kit.TelegramSender(BOT_TOKEN, urlopen=api)
        try:
            result = sender.deliver(5, "секретний текст 987654321", parse_mode="HTML")
        except Exception as exc:  # noqa: BLE001 — саме це й перевіряємо
            check(False, f"deliver {label}: виняток {type(exc).__name__}")
            continue
        check(result.status == status, f"deliver {label}: {result.status} ≠ {status}")
        check(result.retry_after == retry, f"deliver {label}: retry_after {result.retry_after} ≠ {retry}")
        check(api.calls[-1][2].get("parse_mode") == "HTML", f"deliver {label}: parse_mode не передано")
    sender = kit.TelegramSender(BOT_TOKEN, urlopen=FakeApi(clock))
    check(sender.deliver(5, "x").ok and sender.send(5, "x") is True, "deliver/send: успіх не розпізнано")
    capture.messages.clear()
    check(
        kit.TelegramSender(BOT_TOKEN, urlopen=FakeApi(clock, {"5": [http_error(403, None)]})).send(5, "987654321")
        is False,
        "send: 403 показано як успіх",
    )
    logged = " ".join(capture.messages)
    check(BOT_TOKEN not in logged and "987654321" not in logged, f"send: токен чи текст у лозі: {logged}")

    # ── broadcast: 429 — пауза й повтор, 403 — без повтору, кожному рівно раз ──
    clock = Clock()
    chats = [str(1000 + index) for index in range(60)]
    flood = http_error(429, {"ok": False, "error_code": 429, "parameters": {"retry_after": 7}})
    api = FakeApi(clock, {"1010": [flood, "ok"], "1020": [http_error(403, None)], "1030": [http_error(400, None)]})
    store = Store(kit, chats)
    capture.messages.clear()
    stats = kit.broadcast(
        kit.TelegramSender(BOT_TOKEN, urlopen=api),
        store.claim,
        store.mark,
        name="edition_terms",
        throttle=kit.BroadcastThrottle(clock=clock, sleep=clock.sleep),
        batch_size=25,
    )
    statuses = {row["chat"]: row["status"] for row in store.rows.values()}
    check(statuses["1020"] == "blocked", f"403 → {statuses['1020']}, а не blocked")
    check(statuses["1030"] == "failed", f"400 → {statuses['1030']}, а не failed")
    check(sum(1 for call in api.calls if call[1] == "1020") == 1, "403 повторено")
    check(statuses["1010"] == "sent", f"після 429 → {statuses['1010']}, а не sent")
    flood_calls = [call[0] for call in api.calls if call[1] == "1010"]
    check(
        len(flood_calls) == 2 and flood_calls[1] - flood_calls[0] >= 7.0,
        f"429: повтор раніше retry_after (7 с): {flood_calls}",
    )
    after_flood = [call[0] for call in api.calls if call[0] > flood_calls[0]]
    check(after_flood and after_flood[0] - flood_calls[0] >= 7.0, "429: розсилка не стала на паузу")
    sent_calls = {}
    for _, chat, _ in api.calls:
        sent_calls[chat] = sent_calls.get(chat, 0) + 1
    check(
        all(sent_calls.get(chat) == 1 for chat in chats if chat not in ("1010",)),
        "комусь надіслано не рівно одне повідомлення",
    )
    check(
        (stats.sent, stats.blocked, stats.failed, stats.flood_waits, stats.batches) == (58, 1, 1, 1, 3),
        f"лічильники: {stats}",
    )
    logged = " ".join(capture.messages)
    check("надіслано 58" in logged and "заблоковано 1" in logged, f"у лозі немає лічильників: {logged}")
    check(
        not any(chat in logged for chat in chats) and "текст для" not in logged and BOT_TOKEN not in logged,
        f"у лозі Telegram ID, текст чи токен: {logged}",
    )

    # ── Повторні 429 понад межу спроб — failed, не нескінченний цикл ──
    clock = Clock()
    store = Store(kit, ["77"])
    stats = kit.broadcast(
        kit.TelegramSender(BOT_TOKEN, urlopen=FakeApi(clock, {"77": [flood]})),
        store.claim,
        store.mark,
        throttle=kit.BroadcastThrottle(clock=clock, sleep=clock.sleep),
    )
    check(
        store.rows[0]["status"] == "failed" and stats.flood_waits == kit.BROADCAST_MAX_ATTEMPTS,
        f"429 без кінця: {stats}",
    )

    # ── Зупинка посеред пачки й продовження після перезапуску — без дублів ──
    clock = Clock()
    chats = [str(2000 + index) for index in range(30)]
    api = FakeApi(clock)
    store = Store(kit, chats)
    sender = kit.TelegramSender(BOT_TOKEN, urlopen=api)
    stop_after = {"left": 12}

    def stop() -> bool:
        return len(api.calls) >= stop_after["left"]

    first = kit.broadcast(
        sender,
        store.claim,
        store.mark,
        throttle=kit.BroadcastThrottle(clock=clock, sleep=clock.sleep),
        should_stop=stop,
    )
    check(first.stopped and first.sent == 12, f"зупинка: {first}")
    check(
        not any(row["status"] == "sending" for row in store.rows.values()),
        "після зупинки лишились рядки sending — незроблене не повернуто в pending",
    )
    # Падіння процесу: один рядок застряг у `sending` (Telegram прийняв, mark не встиг).
    stuck = next(key for key, row in store.rows.items() if row["status"] == "pending")
    store.rows[stuck]["status"] = "sending"
    store.recover()
    check(store.rows[stuck]["status"] == "unknown", "recover: sending не став unknown")
    second = kit.broadcast(
        sender, store.claim, store.mark, throttle=kit.BroadcastThrottle(clock=clock, sleep=clock.sleep)
    )
    counts = {}
    for _, chat, _ in api.calls:
        counts[chat] = counts.get(chat, 0) + 1
    check(all(value == 1 for value in counts.values()), f"дублі після перезапуску: {counts}")
    check(store.rows[stuck]["chat"] not in counts, "unknown надіслано повторно")
    check(first.sent + second.sent == 29, f"після перезапуску надіслано {first.sent + second.sent} з 29")

    kit_log.removeHandler(capture)
    if errors:
        for err in errors:
            print(f"FAIL {err}")
        return 1
    print(
        "OK   check_privacy_broadcast: ≤ 25/с рівномірно, 1 с на чат, 3 с на групу, 429 — пауза retry_after і повтор,"
        " 403 — без повтору, продовження після перезапуску без дублів, у лозі лише лічильники"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
