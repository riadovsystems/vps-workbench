"""The legal templates and dev/tools/legal_docs.py: both languages match, empty fields are found."""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dev/tools"))

import legal_docs  # noqa: E402

TEMPLATES = ("CLIENTS", "COMPANY", "DATA_REGISTER", "DPA", "PRIVACY_POLICY", "TERMS")
ARTICLE = re.compile(r"\b(?:Art\.|Articles|[Сс]т\.|статтями) ?(\d+(?:\(\d+\))*(?:\([a-h]\))?)")
# What GDPR Art. 28 requires of a contract with a processor
REQUIRED = [f"28(3)({letter})" for letter in "abcdefgh"] + ["28(2)", "28(4)", "28(9)", "33(2)"]


def template(name: str, language: str) -> str:
    return (ROOT / legal_docs.LEGAL / f"{name}{legal_docs.SUFFIX[language]}").read_text(encoding="utf-8")


@pytest.fixture
def stack(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / legal_docs.LEGAL, tmp_path / legal_docs.LEGAL, ignore=shutil.ignore_patterns("own"))
    return tmp_path


def fill(path: Path) -> None:
    path.write_text(re.sub(r"\[FILL:[^\]]*\]", "done", path.read_text(encoding="utf-8")), encoding="utf-8")


def test_every_template_is_known() -> None:
    files = {path.name for path in (ROOT / legal_docs.LEGAL).glob("*.md")} - {"README.md"}
    assert files == {f"{name}{suffix}" for name in TEMPLATES for suffix in legal_docs.SUFFIX.values()}
    assert {name.lower() for name in TEMPLATES} == {*legal_docs.FOR_THE_STACK, *legal_docs.FOR_ONE}


@pytest.mark.parametrize("name", TEMPLATES)
def test_both_languages_have_the_same_shape(name: str) -> None:
    def shape(text: str) -> list[tuple[str, int]]:
        """Headings, table rows and list items in order, each with the number of its fields."""
        rows = []
        for line in text.splitlines():
            kind = re.match(r"#+ |\||- |\d+\. ", line)
            if kind:
                rows.append((kind.group(), len(legal_docs.empty_fields(line))))
        return rows

    english, ukrainian = template(name, "en"), template(name, "uk")
    assert shape(english) == shape(ukrainian)
    assert len(legal_docs.empty_fields(english)) == len(legal_docs.empty_fields(ukrainian)) > 0
    assert set(ARTICLE.findall(english)) == set(ARTICLE.findall(ukrainian))


@pytest.mark.parametrize("name", TEMPLATES)
@pytest.mark.parametrize(
    ("language", "warning", "lawyer"),
    [("en", "**Draft, not legal advice.**", "lawyer"), ("uk", "**Заготовка, а не юридична порада.**", "юрист")],
)
def test_the_warning_is_on_top(name: str, language: str, warning: str, lawyer: str) -> None:
    top = "\n".join(template(name, language).splitlines()[1:6])
    assert warning in top
    assert lawyer in top


@pytest.mark.parametrize("name", TEMPLATES)
@pytest.mark.parametrize("language", ["en", "uk"])
def test_every_field_is_well_formed(name: str, language: str) -> None:
    text = legal_docs.CODE.sub("", template(name, language))
    assert len(re.findall(r"\[FILL: [^\[\]]+\]", text)) == len(legal_docs.FIELD.findall(text))


@pytest.mark.parametrize("language", ["en", "uk"])
def test_the_agreement_names_everything_article_28_requires(language: str) -> None:
    text = template("DPA", language)
    assert [part for part in REQUIRED if part not in text] == []


def test_a_fresh_clone_is_not_an_error(stack: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert legal_docs.main(["check"], stack) == 0
    assert "Nothing has been started" in capsys.readouterr().out


@pytest.mark.parametrize("language", ["en", "uk"])
def test_new_check_fill_check(stack: Path, capsys: pytest.CaptureFixture[str], language: str) -> None:
    assert legal_docs.main(["new", "--lang", language], stack) == 0
    assert legal_docs.main(["new", "dpa", "--for", "my_client", "--lang", language], stack) == 0
    own = stack / legal_docs.OWN
    suffix = legal_docs.SUFFIX[language]
    names = ("CLIENTS", "COMPANY", "DATA_REGISTER", "DPA_my_client")
    assert sorted(path.name for path in own.iterdir()) == [f"{name}{suffix}" for name in names]
    assert legal_docs.main(["check"], stack) == 1
    assert "NOT READY" in capsys.readouterr().out

    for path in own.iterdir():
        fill(path)
    assert legal_docs.main(["check"], stack) == 0
    assert "show them to a lawyer" in capsys.readouterr().out

    card = own / f"COMPANY{suffix}"
    card.write_text("one\n[FILL a broken field]\n", encoding="utf-8")
    assert legal_docs.main(["check"], stack) == 1
    assert f"COMPANY{suffix}: 1, lines 2" in capsys.readouterr().out


def test_a_copy_is_never_overwritten(stack: Path) -> None:
    legal_docs.main(["new"], stack)
    card = stack / legal_docs.OWN / "COMPANY.md"
    card.write_text("mine\n", encoding="utf-8")
    assert legal_docs.main(["new"], stack) == 0
    assert card.read_text(encoding="utf-8") == "mine\n"


@pytest.mark.parametrize(
    "arguments", [["dpa"], ["dpa", "--for", "../out"], ["company", "--for", "me"], ["--for", "me"]]
)
def test_wrong_arguments_create_nothing(stack: Path, arguments: list[str]) -> None:
    assert legal_docs.main(["new", *arguments], stack) == 2
    assert not (stack / legal_docs.OWN).exists()


def test_fields_of_a_project_count_too(stack: Path, capsys: pytest.CaptureFixture[str]) -> None:
    page = stack / "sites/my_shop" / legal_docs.REQUESTS
    page.parent.mkdir(parents=True)
    page.write_text("`[FILL: example]`\n- Who answers: [FILL: name]\n", encoding="utf-8")
    assert legal_docs.main(["check"], stack) == 1
    assert f"sites/my_shop/{legal_docs.REQUESTS}: 1, lines 2" in capsys.readouterr().out


if __name__ == "__main__":
    sys.exit(pytest.main(["-q", __file__]))
