"""web_check (пасивна перевірка своїх сайтів ззовні) на записаних відповідях — без мережі.

- домени — лише зі `server_name` конфігів nginx (без `_`, regex, масок, IP, `localhost`, закоментованих);
  тунельні vhost-и (лише `listen 8080`, зокрема через snippets/) позначені;
- кожна перевірка ловить свій зіпсований приклад (bad.example.com), чистий сайт (good.example.com) — без 🔴/🟡;
- прогін по всіх доменах — жодного запиту поза списком (лог запитів), лише GET/HEAD/TLS, не частіше 1 запиту/с;
  редирект на чужий домен не виконується; недоступний домен — 🔴 і без подальших запитів до нього.

Запуск: python tests/check_web_check.py
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "web_check"
spec = importlib.util.spec_from_file_location("web_check", ROOT / "dev/tools/audit/web_check.py")
wc = importlib.util.module_from_spec(spec)
sys.modules["web_check"] = wc
spec.loader.exec_module(wc)

errors: list[str] = []


def expect(ok: bool, message: str) -> None:
    if not ok:
        errors.append(message)


class FakeClient:
    """Відповіді з responses.json; веде власний лог (незалежно від Guard)."""

    def __init__(self, data: dict):
        self.data = data
        self.calls: list[tuple[str, str]] = []

    def fetch(self, method: str, url: str, headers: dict[str, str]):
        self.calls.append((method, url))
        u = urlsplit(url)
        path = "/__404__" if u.path.startswith("/web-check-404-") else u.path
        rec = self.data.get(f"{method} {u.scheme}://{u.hostname}{path}")
        if rec is None:
            return wc.Resp(404)
        return wc.Resp(
            rec["status"],
            [tuple(h) for h in rec.get("headers", [])],
            rec.get("body", "").encode(),
            rec.get("error", ""),
        )

    def cert_days(self, host: str):
        self.calls.append(("TLS", f"https://{host}/"))
        rec = self.data.get(f"TLS {host}", 90)
        return (rec, "") if isinstance(rec, int) else (None, rec)


class FakeClock:
    def __init__(self):
        self.t = 1000.0
        self.slept = 0.0

    def clock(self) -> float:
        self.t += 0.01  # «робота» між запитами — набагато менше секунди
        return self.t

    def sleep(self, s: float) -> None:
        self.slept += s
        self.t += s


def checks(results, domain: str) -> dict[str, str]:
    r = next(x for x in results if x.domain == domain)
    return {f.check: f.level for f in r.findings}


def main() -> int:
    sites = wc.parse_sites(FIX / "conf.d")
    names = {s.domain for s in sites}
    expect(
        names
        == {
            "bad.example.com",
            "down.example.com",
            "snippet.example.com",
            "good.example.com",
            "tunnel.example.com",
            "www.good.example.com",
        },
        f"домени з nginx: {sorted(names)}",
    )
    tunnel = {s.domain for s in sites if s.tunnel}
    expect(tunnel == {"tunnel.example.com", "down.example.com", "snippet.example.com"}, f"тунельні: {sorted(tunnel)}")

    data = json.loads((FIX / "responses.json").read_text(encoding="utf-8"))
    client, clk = FakeClient(data), FakeClock()
    results, g = wc.run(sites, client, clk.clock, clk.sleep)

    # жодного запиту поза списком; лише GET/HEAD/TLS; ≤ 1 запит/с
    hosts = {(urlsplit(u).hostname or "") for _, u in client.calls}
    expect(hosts <= names, f"запити поза списком nginx: {sorted(hosts - names)}")
    expect("evil.example.org" not in hosts, "пішли за редиректом на чужий домен")
    expect({m for m, _ in client.calls} <= {"GET", "HEAD", "TLS"}, f"методи: {sorted({m for m, _ in client.calls})}")
    expect(len(g.log) == len(client.calls), "лог Guard розходиться з фактичними запитами")
    gaps = [b[0] - a[0] for a, b in zip(g.log, g.log[1:], strict=False)]
    expect(all(gap >= wc.MIN_INTERVAL - 1e-9 for gap in gaps), f"запити частіше 1/с: мін. проміжок {min(gaps):.3f} с")
    expect(clk.slept > 0, "Guard не чекав між запитами")
    expect(
        not [u for m, u in client.calls if "down.example.com" in u and not u.endswith("down.example.com/")],
        "до недоступного домену пішли ще запити",
    )

    # кожна перевірка ловить свій зіпсований приклад
    bad = checks(results, "bad.example.com")
    want = {
        "hsts": "🟡", "csp": "🟡", "xcto": "🟡", "referrer": "ℹ️", "permissions": "ℹ️",
        "server-version": "🟡", "powered-by": "🟡", "cookie-secure": "🟡", "cookie-httponly": "🟡",
        "cookie-samesite": "ℹ️", "cors": "🔴", "https-redirect": "🟡", "cert": "🔴", "env": "🔴", "git": "🔴",
        "server-status": "🔴", "admin": "ℹ️", "error-trace": "🔴", "error-version": "🟡",
    }  # fmt: skip
    for check, level in want.items():
        expect(bad.get(check) == level, f"bad: перевірка {check} — очікувано {level}, є {bad.get(check)}")
    tun = checks(results, "tunnel.example.com")
    expect(tun.get("redirect") == "ℹ️", "редирект на чужий домен не позначено")
    expect(tun.get("cert") == "🔴", "сертифікат, що не пройшов перевірку, — не 🔴")
    expect(tun.get("no-404") == "ℹ️", "неіснуюча сторінка з 200 не позначена")
    expect(tun.get("cors") == "ℹ️", f"CORS на редиректі (без тіла) — ℹ️, є {tun.get('cors')}")
    expect("hsts" not in tun and "admin" not in tun, f"редирект: заголовки й /admin → /admin/ не знахідки: {tun}")
    www = checks(results, "www.good.example.com")
    expect(www.get("cors") == "🟡", f"CORS `*` з credentials — 🟡 (браузер відкидає), є {www.get('cors')}")
    expect(www.get("admin") == "ℹ️", "/admin → сторінка входу не позначено")
    expect(checks(results, "down.example.com").get("unreachable") == "🔴", "недоступний домен не 🔴")

    # чистий сайт: без 🔴/🟡, SPA-фолбек /admin і csrftoken без HttpOnly — не знахідки
    good = next(x for x in results if x.domain == "good.example.com")
    noisy = [(f.check, f.detail) for f in good.findings if f.level in ("🔴", "🟡")]
    expect(not noisy, f"good: зайві знахідки {noisy}")
    expect(not any(f.check == "admin" for f in good.findings), "SPA-фолбек /admin узято за адмінку")
    expect(good.https_redirect.startswith("301") and good.cert_days == 80, f"good: {good}")
    expect(("GET", "https://good.example.com/uk/") in client.calls, "редирект у межах свого домену не виконано")

    # Guard: чужий хост і не-GET/HEAD — відмова
    for method, url in (("GET", "https://evil.example.org/"), ("POST", "https://good.example.com/")):
        try:
            g.fetch(method, url)
            errors.append(f"Guard пропустив {method} {url}")
        except wc.OffListError:
            pass

    md = wc.render_md(results, g, "2026-12-17")
    expect("поза списком nginx — жодного" in md, "у звіті нема рядка про запити поза списком")
    expect("| bad.example.com | cors | CORS віддзеркалює чужий Origin з Allow-Credentials: true |" in md, "рядок CORS")

    if errors:
        print("FAIL check_web_check:")
        for e in errors:
            print("  -", e)
        return 1
    print(
        f"OK   check_web_check: доменів {len(sites)}, запитів {len(g.log)} — усі зі списку nginx, ≤ 1/с; "
        f"перевірок на зіпсованому сайті {len(want)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
