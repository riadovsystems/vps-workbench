"""Documents about personal data and your business: copies of the templates to fill in, and what is still empty in them.

    python dev/tools/legal_docs.py new                          # company card, register of data, clients
    python dev/tools/legal_docs.py new dpa --for my_client      # an agreement with one client
    python dev/tools/legal_docs.py new privacy_policy --for my_shop
    python dev/tools/legal_docs.py new terms --for my_shop --lang uk
    python dev/tools/legal_docs.py check                        # every field that nobody has filled in yet

The templates are in dev/docs/legal/. The copies go to dev/docs/legal/own/, which git does not see. An existing copy is
never overwritten. `check` also reads dev/docs/PRIVACY_REQUESTS.md of every project in bots/ and sites/.

An empty field looks like [FILL: what goes here]. `check` finds only those: it cannot tell whether what you wrote is
true or enough by the law of your country. That is for a lawyer.

Exit code of `check`: 0 - nothing is empty, or nothing has been started; 1 - there are empty fields.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEGAL = "dev/docs/legal"
OWN = f"{LEGAL}/own"
REQUESTS = "dev/docs/PRIVACY_REQUESTS.md"
FOR_THE_STACK = ("company", "data_register", "clients")
FOR_ONE = ("dpa", "privacy_policy", "terms")
SUFFIX = {"en": ".md", "uk": ".uk.md"}

# An example in backticks is not a field. A field with a broken bracket or colon still is one.
CODE = re.compile(r"`[^`\n]*`")
FIELD = re.compile(r"\bFILL\b")
NAME = re.compile(r"[\w-]+")


def empty_fields(text: str) -> list[int]:
    """The line of every field that is not filled in; a line with two fields comes twice."""
    lines = enumerate(text.splitlines(), 1)
    return [number for number, line in lines for _ in FIELD.findall(CODE.sub("", line))]


def new(root: Path, document: str | None, owner: str | None, language: str) -> int:
    if document in FOR_ONE and not owner:
        print(f"ERROR: say who it is for: new {document} --for my_{'client' if document == 'dpa' else 'shop'}")
        return 2
    if owner and (document not in FOR_ONE or not NAME.fullmatch(owner)):
        print(f"ERROR: --for goes with {', '.join(FOR_ONE)}; the name is letters, digits, - and _")
        return 2
    (root / OWN).mkdir(parents=True, exist_ok=True)
    for name in [document] if document else FOR_THE_STACK:
        template = root / LEGAL / f"{name.upper()}{SUFFIX[language]}"
        copy = root / OWN / f"{name.upper()}{f'_{owner}' if owner else ''}{SUFFIX[language]}"
        try:
            with copy.open("x", encoding="utf-8", newline="\n") as file:
                file.write(template.read_text(encoding="utf-8"))
        except FileExistsError:
            print(f"kept   {copy.relative_to(root).as_posix()}: it is already there")
        else:
            print(f"new    {copy.relative_to(root).as_posix()}")
    print("Fill in every [FILL: ...], then: python dev/tools/legal_docs.py check")
    return 0


def check(root: Path) -> int:
    files = sorted((root / OWN).glob("*.md"))
    files += sorted(path for group in ("bots", "sites") for path in (root / group).glob(f"*/{REQUESTS}"))
    if not files:
        print("Nothing has been started. The first step: python dev/tools/legal_docs.py new")
        return 0
    total = 0
    for path in files:
        rows = empty_fields(path.read_text(encoding="utf-8-sig"))
        total += len(rows)
        name = path.relative_to(root).as_posix()
        if rows:
            print(f"EMPTY  {name}: {len(rows)}, lines {', '.join(str(row) for row in dict.fromkeys(rows))}")
        else:
            print(f"filled {name}")
    if total:
        print(f"NOT READY: empty fields - {total}. Do not sign or publish these documents.")
        return 1
    print("No empty fields. This does not mean that the documents are correct: show them to a lawyer in your country.")
    return 0


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Copies of the legal templates and the fields still empty in them.")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("new", help="copy templates to dev/docs/legal/own/")
    make.add_argument("document", nargs="?", choices=FOR_THE_STACK + FOR_ONE, help="default: the three for the stack")
    make.add_argument("--for", dest="owner", metavar="NAME", help="a client or a project")
    make.add_argument("--lang", choices=tuple(SUFFIX), default="en")
    commands.add_parser("check", help="list the fields that are still empty")
    args = parser.parse_args(argv)
    return new(root, args.document, args.owner, args.lang) if args.command == "new" else check(root)


if __name__ == "__main__":
    sys.exit(main())
