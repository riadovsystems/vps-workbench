"""deps_audit (аудит залежностей) на фікстурах, без мережі.

- образ, що переїхав (IMAGE_MOVES), звіряється з новим репозиторієм і має примітку «образ переїхав»;
- глибокий тег лінії (1.30.x-alpine) знаходиться через фільтр `?name=<лінія>`, а не лише 4 сторінки за датою;
- node: лінія = мажор (24.21.0 → бачимо 24.22.x); python: мажор.мінор;
- образ, якого не вдалося звірити (не Docker Hub, не версія, немає тегів), дає явний рядок «не звірено»;
- прогін на вигаданому стеку: проєкти беруться з bots/, sites/, libs/; вразлива версія, порушений пін і знімок
  контейнера є у звіті, тека без git і маніфестів — лише рядок «Поза аудитом».

Запуск: python tests/check_deps_audit.py
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("deps_audit", ROOT / "dev/tools/audit/deps_audit.py")
da = importlib.util.module_from_spec(spec)
spec.loader.exec_module(da)

# «Docker Hub»: (репозиторій, фільтр) → теги. Без фільтра — «свіжі» теги, де 1.30.x-alpine немає.
HUB = {
    ("nginx/nginx-unprivileged", None): ["1.31.0-alpine", "1.31.0", "mainline"],
    ("nginx/nginx-unprivileged", "1.30"): ["1.30.8-alpine", "1.30.8", "1.30.7-alpine", "1.30.5-alpine"],
    ("nginxinc/nginx-unprivileged", None): ["1.30.6-alpine"],
    ("nginxinc/nginx-unprivileged", "1.30"): ["1.30.6-alpine"],
    ("library/node", None): ["25.1.0-alpine", "24.22.1-alpine", "24.22.1"],
    ("library/node", "24"): ["24.22.1-alpine", "24.22.0-alpine", "24.21.0-alpine"],
    ("library/python", None): ["3.15.0-slim", "3.14.11-slim"],
    ("library/python", "3.14"): ["3.14.11-slim", "3.14.10-slim"],
}


def fake_tags(repo, name_filter, pages=4):
    yield from HUB.get((repo, name_filter), [])


da._hub_tags = fake_tags
errors: list[str] = []


def expect(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


latest, note = da.docker_check("nginxinc/nginx-unprivileged", "1.30.5-alpine")
expect(latest == "1.30.8-alpine", f"nginx: mainline 1.31 пропускається, найновіша stable 1.30.8, є {latest!r}")
expect("образ переїхав" in note and "nginx/nginx-unprivileged" in note, f"nginx: примітка {note!r}")

latest, note = da.docker_check("nginx/nginx-unprivileged", "1.30.8-alpine")
expect(latest == "1.30.8-alpine" and "переїхав" not in note, f"новий репозиторій: {latest!r} / {note!r}")

latest, _ = da.docker_check("node", "24.21.0-alpine")
expect(latest is not None and "24.22.1-alpine" in latest, f"node: лінія має бути мажором, є {latest!r}")

latest, _ = da.docker_check("python", "3.14.10-slim")
expect(latest is not None and "3.15.0-slim" in latest and "3.14.11-slim" in latest, f"python: {latest!r}")

for image, tag, word in (
    ("ghcr.io/x/y", "1.0.0", "не звірено"),
    ("redis", "latest", "не звірено"),
    ("nosuch", "1.0.0", "не звірено"),
):
    latest, note = da.docker_check(image, tag)
    expect(latest is None and word in note, f"{image}:{tag} має давати «{word}», є {latest!r} / {note!r}")

# Статус у звіті: не звірений образ не зникає, переїхавший помічений
moved = da.Dep("p", "Web.Dockerfile", "docker", "nginxinc/nginx-unprivileged", "1.30.5-alpine", "1.30.5-alpine")
moved.latest, moved.note = da.docker_check(moved.name, moved.spec)
st = da.docker_status(moved)
expect("образ переїхав" in st and "оновлення" in st, f"статус moved: {st!r}")
unk = da.Dep("p", "compose.yml", "docker", "ghcr.io/x/y", "1.0.0", "1.0.0")
unk.latest, unk.note = da.docker_check(unk.name, unk.spec)
expect("не звірено" in da.docker_status(unk), "статус unknown без «не звірено»")
md = da.render_md([moved, unk], {})
expect("nginxinc/nginx-unprivileged" in md and "ghcr.io/x/y" in md, "образи зникли зі звіту")

expect(da.manifest_kind("docker/Web.Dockerfile") == "dockerfile", "Web.Dockerfile не розпізнано як Dockerfile")


def fake_json(url: str, data: dict | None = None, timeout: int = 30):
    if "querybatch" in url:
        return {
            "results": [
                {"vulns": [{"id": "GHSA-test"}]}
                if q["package"]["name"] == "leftpad" and q["version"] == "1.0.0"
                else {}
                for q in data["queries"]
            ]
        }
    if "/vulns/" in url:
        fixed = [{"package": {"name": "leftpad"}, "ranges": [{"events": [{"fixed": "1.0.1"}]}]}]
        return {"summary": "test hole", "database_specific": {"severity": "HIGH"}, "affected": fixed}
    if "pypi.org" in url:
        return {"info": {"version": "1.1.0"}, "releases": {"1.1.0": [{}], "2.0.0rc1": [{}]}}
    return {"dist-tags": {"latest": "3.0.0"}}


da.get_json = fake_json
with tempfile.TemporaryDirectory() as folder:
    root = Path(folder).resolve()
    files = {
        "requirements.txt": "ruff==1.1.0\n",
        "bots/news_bot/requirements.txt": "leftpad==1.0.0\nloose>=2\n",
        "sites/shop/package.json": '{"dependencies": {"vue": "2.0.0"}}',
        "sites/shop/docker/Dockerfile": "FROM python:3.14.10-slim\n",
        "libs/kit/pyproject.toml": '[project]\nname = "kit"\ndependencies = ["leftpad==1.1.0"]\n',
        "sites/notes/idea.txt": "x",
        "bots/README.md": "x",
        "freeze/stack-news-1.pip.txt": "leftpad==1.0.0\n",
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = da.main(["--root", folder, "--freeze-dir", str(root / "freeze"), "--md", str(root / "deps.md")])
        bad = da.main(["--root", folder, "--only", "bots/nothing"])
    report = (root / "deps.md").read_text(encoding="utf-8")
expect(code == 0 and bad == 2, f"коди виходу {code}, {bad}")
expect("проєктів 4," in out.getvalue(), f"проєкти: {out.getvalue()}")
expect("Поза аудитом: sites/notes" in out.getvalue(), "тека без маніфестів не названа")
for part in (
    "| HIGH | leftpad (PyPI) | 1.0.0 | 1.0.1 | 1 | [prod] stack-news-1*, bots/news_bot |",
    "| bots/news_bot | requirements.txt | loose | `>=2` |",
    "| sites/shop | package.json | vue | 2.0.0 | 3.0.0 | major |",
    "| sites/shop | docker/Dockerfile | python | 3.14.10-slim |",
    "| libs/kit |",
):
    expect(part in report, f"у звіті нема: {part}")

for e in errors:
    print("ПОМИЛКА:", e)
print("OK" if not errors else f"{len(errors)} помилок")
sys.exit(1 if errors else 0)
