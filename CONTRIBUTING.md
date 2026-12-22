# Contributing

English | [Українська](CONTRIBUTING.uk.md)

## Two kinds of files

- **Everything outside `dev/`** (the README files, `docs/`, `tests/`, CI) lives in this repository. Change it with an ordinary
  pull request.
- **`dev/`** (the template, the rules, the tools) is generated from a private source and is not edited here directly. You can
  still open a pull request with a change to `dev/`: the maintainer moves it to the source, and it comes back with the next
  update.

The rules and templates in `dev/` are in Ukrainian. The scripts look for some of those words, so check the
[list of words that must stay](docs/skeleton-map.md#words-that-must-stay-in-ukrainian) before you change a heading.

## Before a pull request

Install the tools once:

```bash
python -m pip install -r requirements-dev.txt
```

Add your files with `git add`, because `check_deploy.py` copies only files that git already tracks. Then run:

```bash
python -m ruff check .
python -m ruff format --check .
python tests/check_deploy.py
```

If you changed an overlay, check it too. For Django:

```bash
python -m pip install -r dev/PROJECT_TEMPLATE/stacks/django/requirements/development.txt
python tests/check_deploy.py --stack django
```

For `api-spa`, use its name in both commands. The checks for its browser part are listed in
`dev/PROJECT_TEMPLATE/stacks/api-spa/README.md`.

## Commits and texts

- Write commit messages in this repository in English. The template advises Ukrainian ones, but that is for the projects
  created from it.
- The README files, this page, the security policy and `docs/` exist in two languages. If you change one version, change the
  other as well, or say in the pull request that it still needs a translation.

## Vulnerabilities

Do not open a public issue. See [Security](SECURITY.md).
