"""security_scan (semgrep + gitleaks) на заглушках обох інструментів — без мережі, Docker і справжніх сканерів.

- зведення в один формат: проєкт, файл:рядок, правило, рівень; теки без git — «поза скануванням»;
- повний секрет не потрапляє ні в Markdown, ні в JSON (лише тип і перші 4 символи; короткий — без символів),
  навіть якщо сканер вставив його в повідомлення чи опис; автор і пошта коміту не потрапляють;
- однаковий секрет у кількох комітах — один рядок із лічильником; «у дереві» / «лише в історії» / «незакомічене»;
- сирий JSON-звіт gitleaks видаляється після розбору;
- allowlist: збіг правило + місце → виняток із причиною; запис без причини не діє; запис без збігу — у звіті;
- збій semgrep (як нативний запуск, що не стартує) — рядок помилки, не падіння; без інструментів — рядки стану.

Запуск: python tests/check_security_scan.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "security_scan"
spec = importlib.util.spec_from_file_location("security_scan", ROOT / "dev/tools/audit/security_scan.py")
ss = importlib.util.module_from_spec(spec)
sys.modules["security_scan"] = ss
spec.loader.exec_module(ss)
sys.path.insert(0, str(FIX))
from fake_secrets import FIXTURE, OLD, SHORT, TOKEN  # noqa: E402

errors: list[str] = []


def expect(ok: bool, message: str) -> None:
    if not ok:
        errors.append(message)


def make_root(base: Path) -> Path:
    root = base / "stack"
    for rel in ("", "sites/demo", "libs/kit"):
        (root / rel / ".git").mkdir(parents=True)
    (root / "sites" / "nogit").mkdir(parents=True)
    app = root / "sites" / "demo" / "app"
    app.mkdir()
    (app / "settings.py").write_text(
        f"DEBUG = False\n\nAPI_KEY = '{TOKEN}'\ncursor.execute(f'select {{x}}')\n", encoding="utf-8"
    )
    (app / "local.py").write_text(f"password = '{SHORT}'\n", encoding="utf-8")
    return root


def write_allow(path: Path) -> None:
    data = {
        "_doc": "тест",
        "allow": [
            {"rule": "generic-api-key", "place": "sites/demo/tests/fixtures/*", "reason": "фейковий ключ фікстури"},
            {"rule": "python.*", "place": "stack/nowhere/*", "reason": "застарілий виняток"},
            {"rule": "password", "place": "sites/demo/*"},  # без причини — не діє
        ],
    }
    path.write_text(json.dumps(data), encoding="utf-8")


def main() -> int:
    py = sys.executable
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root = make_root(base)
        allow = base / "allow.json"
        write_allow(allow)
        log = base / "gitleaks_reports.txt"
        os.environ["FAKE_GITLEAKS_LOG"] = str(log)
        os.environ.pop("FAKE_SEMGREP_FAIL", None)

        tools = ss.Tools(
            semgrep=[py, str(FIX / "fake_semgrep.py")],
            rules=[base / "rules" / "python.yml"],
            secret_rules={"generic.secrets.security.detected-generic-api-key.detected-generic-api-key"},
            gitleaks=[py, str(FIX / "fake_gitleaks.py")],
            notes=["заглушки"],
        )
        res = ss.scan(root, ["sites/demo", "sites/nogit"], tools, allow, docker_fallback=False)
        md, js = ss.render_md(res), ss.to_json(res)

        # секрет не витікає
        for name, secret in (("TOKEN", TOKEN), ("OLD", OLD), ("FIXTURE", FIXTURE), ("SHORT", SHORT)):
            expect(secret not in md, f"повний секрет {name} у Markdown")
            expect(secret not in js, f"повний секрет {name} у JSON")
        for leak in (TOKEN[4:12], OLD[4:12], "someone@example.com", "Someone", "key = '"):
            expect(leak not in md + js, f"у звіті є «{leak}» (частина секрету чи автор коміту)")
        expect(f"{TOKEN[:4]}…" in md, "у звіті нема перших 4 символів TOKEN")
        expect("…(5 симв.)" in md, "короткий секрет не замінено довжиною")

        fs = res["findings"]
        expect(res["projects"] == ["sites/demo"], f"проєкти: {res['projects']}")
        expect(res["skipped"] == ["sites/nogit"], f"поза скануванням: {res['skipped']}")
        sg = [f for f in fs if f.tool == "semgrep"]
        expect(len(sg) == 3, f"semgrep: очікувано 3 знахідки (дубль правила склеєно), є {len(sg)}")
        expect(
            all(not f.rule.startswith(("C.", "rules.")) and "rules." not in f.rule for f in sg), "префікс шляху в ID"
        )
        csrf = [f for f in sg if "csrf" in f.rule]
        expect(len(csrf) == 1 and csrf[0].level == "WARNING", f"django-no-csrf-token — не секрет і без дубля: {csrf}")
        sec = [f for f in sg if f.level == "SECRET"]
        expect(len(sec) == 1 and sec[0].line == 3 and sec[0].file == "app/settings.py", f"semgrep-секрет: {sec}")
        sql = [f for f in sg if f.level == "WARNING"]
        sql = [f for f in sql if "sql" in f.rule]
        expect(bool(sql) and sql[0].file == "app/settings.py" and sql[0].line == 4, f"semgrep SQL: {sql}")
        expect(bool(sql) and "SQL з f-рядком" in sql[0].message, "повідомлення semgrep загублено")
        expect(any("не розібрав файлів — 1" in e for e in res["errors"]), "помилки розбору semgrep не враховано")

        gl = [f for f in fs if f.tool == "gitleaks"]
        tok = [f for f in gl if f.file == "app/settings.py"]
        expect(len(tok) == 1, f"однаковий секрет у 2 комітах має бути одним рядком, є {len(tok)}")
        expect(bool(tok) and tok[0].commits == 2 and tok[0].commit == "a1" * 4, f"коміти: {tok}")
        expect(bool(tok) and tok[0].where == "у дереві", f"TOKEN мав бути «у дереві»: {tok}")
        old = [f for f in gl if f.file == "app/old.py"]
        expect(bool(old) and old[0].where == "лише в історії", f"OLD мав бути «лише в історії»: {old}")
        unc = [f for f in gl if f.file == "app/local.py"]
        expect(bool(unc) and unc[0].where == "незакомічене", f"незакомічене: {unc}")
        expect("| SECRET | sites/demo | app/settings.py:3 |" in md, "рядок знахідки не в єдиному форматі")
        expect("|---|---|---|---|---|---|" in md and "|---||" not in md, "розділювач таблиці Markdown зіпсований")
        # файл є на диску, але не в HEAD репо (вкладене чуже репо) — «лише в історії»
        hist = ss.parse_gitleaks(
            [{"RuleID": "r", "File": "app/settings.py", "Secret": TOKEN, "Commit": "abc"}],
            "stack",
            root / "sites" / "demo",
            "history",
            tracked={"other.py"},
        )
        expect(hist[0].where == "лише в історії", f"файл поза HEAD позначено як «{hist[0].where}»")

        # allowlist
        fixture = [f for f in gl if f.file == "tests/fixtures/keys.txt"]
        expect(bool(fixture) and fixture[0].allowed == "фейковий ключ фікстури", f"виняток не застосовано: {fixture}")
        expect(bool(unc) and not unc[0].allowed, "виняток без причини спрацював")
        expect(any("без rule/place/reason" in e for e in res["errors"]), "запис без причини не названо")
        expect("застарілий виняток" in md, "виняток без збігу не показано")

        # сирий звіт gitleaks видалено
        reports = [Path(p) for p in log.read_text(encoding="utf-8").split()]
        expect(len(reports) == 3, f"gitleaks мав запуститись 3 рази (історія, pre-commit, staged), було {len(reports)}")
        expect(all(not p.exists() for p in reports), "сирий JSON gitleaks лишився на диску")

        # збій semgrep — рядок, не падіння
        os.environ["FAKE_SEMGREP_FAIL"] = "1"
        res2 = ss.scan(root, ["sites/demo"], tools, allow, docker_fallback=False)
        os.environ.pop("FAKE_SEMGREP_FAIL")
        expect(any("semgrep — код 2" in e for e in res2["errors"]), f"збій semgrep не записано: {res2['errors']}")
        expect(all(f.tool == "gitleaks" for f in res2["findings"]), "після збою semgrep знахідки semgrep")

        # без --only: сам стек, bots/, sites/, libs/
        names, nogit = ss.list_projects(root, None)
        expect([n for n, _ in names] == ["stack", "libs/kit", "sites/demo"], f"проєкти: {names}")
        expect(nogit == ["sites/nogit"], f"без git: {nogit}")

        # без інструментів: рядки стану, скан не падає
        empty = ss.detect_tools(base / "no-tools", "auto")
        expect(empty.semgrep is None and empty.gitleaks is None, "у порожній теці знайдено інструменти")
        notes = " ".join(empty.notes)
        expect("немає офлайн-кешу правил" in notes and "gitleaks: немає" in notes, f"стан: {notes}")
        res3 = ss.scan(root, ["sites/demo"], empty, allow)
        expect(not res3["findings"], "без інструментів є знахідки")
        expect("немає офлайн-кешу правил" in ss.render_md(res3), "стан інструментів не в звіті")

    # версія gitleaks одна: у сканера й у CI
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    expect(f"GITLEAKS_VERSION: {ss.GITLEAKS_VERSION}" in ci, "версія gitleaks не та, що в ci.yml")
    # маска
    expect(ss.mask_secret("x" * 3 + "y" * 20) == "xxxy…", "mask_secret: не 4 символи")
    expect(ss.mask_secret("abc") == "…(3 симв.)", "mask_secret: короткий секрет")
    expect(not ss.is_secret_rule("python.django.security.django-no-csrf-token.django-no-csrf-token"), "csrf = секрет")
    expect(
        ss.is_secret_rule("javascript.jose.security.jwt-hardcode.hardcoded-jwt-secret"), "hardcoded-secret не секрет"
    )
    expect(ss.rules_prefix([Path("/rules/python.yml")], docker=True) == "rules.", "префікс Docker")
    expect(TOKEN not in ss.scrub(f"value {TOKEN} here", []), "scrub не ловить токеноподібний рядок")
    expect("formatted-sql-query" in ss.scrub("formatted-sql-query", []), "scrub зіпсував звичайний ID правила")
    # пін gitleaks: SHA256 для поточної платформи є
    expect(ss._platform_asset() in ss.GITLEAKS_SHA256, f"немає SHA256 для {ss._platform_asset()}")

    if errors:
        print("FAIL check_security_scan:")
        for e in errors:
            print("  -", e)
        return 1
    print("OK   check_security_scan: заглушки semgrep і gitleaks, маска секретів, allowlist, збої інструментів")
    return 0


if __name__ == "__main__":
    sys.exit(main())
