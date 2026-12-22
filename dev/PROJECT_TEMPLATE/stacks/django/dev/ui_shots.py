"""Знімки головної сторінки на кожній ширині, у кожній темі й мові профілю.

Доводить візуальну зміну заміром на справжньому рушії (`dev/docs/rules/BUGFIX.md`, «Доказ правки…»),
а не лише зеленими юніт-тестами. Вміст
сторінок скрипт не перевіряє — лише матриця ширин × тем × мов.

Вимагає піднятий сервер (``manage.py runserver``) і встановлений Playwright з
браузером Chromium (``pip install playwright && playwright install chromium``) —
обидва кроки нічого не роблять мовчки: відсутній Playwright або браузер валить
скрипт з виразною помилкою, а не пропускає знімки.

Запуск (сервер уже піднятий на 127.0.0.1:8000):
    python dev/ui_shots.py --base-url http://127.0.0.1:8000/ --out dev/ui_shots
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Приклад значень — замінити на реальний профіль проєкту (WORKFLOW.md, «Профіль
# проєкту») кроком 4 README.md оверлею: мови, теми й ширини для перевірки UI.
LANGUAGES = ["uk", "en"]
THEMES = ["light", "dark"]
WIDTHS = [390, 820, 1440]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/")
    parser.add_argument("--out", default="dev/ui_shots")
    args = parser.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(
            "FAIL Playwright не встановлений: pip install playwright && playwright install chromium",
            file=sys.stderr,
        )
        return 1

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    overflow_warnings: list[str] = []

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as exc:  # браузер не встановлений — не ковтати мовчки
            print(f"FAIL не вдалося запустити Chromium: {exc}", file=sys.stderr)
            return 1

        for width in WIDTHS:
            for lang in LANGUAGES:
                for theme in THEMES:
                    page = browser.new_page(viewport={"width": width, "height": 900})
                    page.context.add_cookies(
                        [
                            {
                                "name": "django_language",
                                "value": lang,
                                "url": args.base_url,
                            }
                        ]
                    )
                    page.goto(args.base_url, wait_until="networkidle")
                    page.evaluate(
                        "(t) => { document.documentElement.setAttribute('data-theme', t); "
                        "try { localStorage.setItem('theme', t); } catch (e) {} }",
                        theme,
                    )
                    page.reload(wait_until="networkidle")
                    overflow = page.evaluate(
                        "document.documentElement.scrollWidth - document.documentElement.clientWidth"
                    )
                    if overflow > 0:
                        overflow_warnings.append(f"{width}px {lang}/{theme}: горизонтальне переповнення {overflow}px")
                    shot_path = out_dir / f"home-{width}-{lang}-{theme}.png"
                    page.screenshot(path=str(shot_path), full_page=True)
                    print(f"OK   {shot_path}")
                    page.close()

        browser.close()

    if overflow_warnings:
        for warning in overflow_warnings:
            print(f"WARN {warning}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
