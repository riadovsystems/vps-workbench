"""Перевірка повноти перекладу: жодна мова профілю не відстає від базової.

Ловить рівно те, що написано в профілі WORKFLOW.md («мови ≠ `—`»): для кожної мови
зі списку ``settings.LANGUAGES``, крім базової (``settings.LANGUAGE_CODE``), каталог
``locale/<lang>/LC_MESSAGES/django.po`` мусить мати:

- ті самі ``msgid``, що й базовий каталог (нічого не загубилось і нічого зайвого);
- жодного порожнього ``msgstr ""`` (крім самого заголовка — запису з порожнім ``msgid``);
- жодного запису, позначеного ``#, fuzzy`` (машинний/непідтверджений переклад).

Це НЕ повноцінний парсер формату `.po` (без множини, без багаторядкових рядків із
екрануванням — для профілю з простими UI-текстами цього достатньо; складніший каталог
перевіряти стандартним інструментом, наприклад ``msgcmp`` з GNU gettext, якщо він є
в середовищі).

Запуск: python dev/check_locale_completeness.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCALE_DIR = ROOT / "locale"

ENTRY_RE = re.compile(
    r'(?P<flags>(?:^#[^\n]*\n)*)^msgid "(?P<msgid>(?:[^"\\]|\\.)*)"\n(?:"(?:[^"\\]|\\.)*"\n)*'
    r'msgstr "(?P<msgstr>(?:[^"\\]|\\.)*)"(?:\n"(?:[^"\\]|\\.)*")*',
    re.MULTILINE,
)


def parse_po(path: Path) -> dict[str, tuple[str, bool]]:
    """{msgid: (msgstr, is_fuzzy)}, msgid == "" (заголовок) пропускається."""
    text = path.read_text(encoding="utf-8")
    entries: dict[str, tuple[str, bool]] = {}
    for match in ENTRY_RE.finditer(text):
        msgid = match.group("msgid")
        if msgid == "":
            continue
        fuzzy = any(line.strip() == "#, fuzzy" for line in match.group("flags").splitlines())
        entries[msgid] = (match.group("msgstr"), fuzzy)
    return entries


def discover_languages() -> tuple[str, list[str]]:
    """Читає LANGUAGE_CODE/LANGUAGES із settings.base без піднятого Django-застосунку."""
    sys.path.insert(0, str(ROOT))
    import os

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webapp.settings.test")
    import django

    django.setup()
    from django.conf import settings

    return settings.LANGUAGE_CODE, [code for code, _ in settings.LANGUAGES]


def main() -> int:
    base_lang, languages = discover_languages()
    base_po = LOCALE_DIR / base_lang / "LC_MESSAGES" / "django.po"
    if not base_po.is_file():
        print(f"FAIL немає базового каталогу перекладу: {base_po.relative_to(ROOT).as_posix()}")
        return 1
    base_entries = parse_po(base_po)
    base_ids = set(base_entries)

    errors: list[str] = []
    for lang in languages:
        if lang == base_lang:
            continue
        po_path = LOCALE_DIR / lang / "LC_MESSAGES" / "django.po"
        if not po_path.is_file():
            errors.append(f"{lang}: немає {po_path.relative_to(ROOT).as_posix()}")
            continue
        entries = parse_po(po_path)
        missing = base_ids - set(entries)
        extra = set(entries) - base_ids
        for msgid in sorted(missing):
            errors.append(f"{lang}: немає перекладу для {msgid!r}")
        for msgid in sorted(extra):
            errors.append(f"{lang}: зайвий рядок, якого немає в {base_lang!r}: {msgid!r}")
        for msgid, (msgstr, fuzzy) in entries.items():
            if msgid in missing:
                continue
            if not msgstr.strip():
                errors.append(f"{lang}: порожній переклад для {msgid!r}")
            if fuzzy:
                errors.append(f"{lang}: fuzzy-переклад для {msgid!r} — підтвердити або переписати")

    if errors:
        for err in errors:
            print(f"FAIL {err}")
        return 1
    print(f"OK   check_locale_completeness: {len(languages) - 1} мов(и) перекладено повністю")
    return 0


if __name__ == "__main__":
    sys.exit(main())
