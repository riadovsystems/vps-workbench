# Contributing

English | [Українська](CONTRIBUTING.uk.md)

## What gets accepted

This is a working environment: the maintainer builds it first of all for their own company and shares it because it may be useful to
others. Pull requests are welcome, but only changes that are useful for that work are merged. A good idea may still be
declined, and there is no promise about when a pull request will be looked at.

For anything bigger than a small fix, open an issue first and describe the idea, so you do not spend time on a change that will
not be merged. If you need something different, fork the repository: the [MIT license](LICENSE) allows it.

## Two kinds of files

- **Generated: `dev/PROJECT_TEMPLATE/` and `dev/tools/claude_setup/`.** They come from a private source and are not edited here
  directly. You can still open a pull request with a change to them: the maintainer moves it to the source, and it comes back
  with the next update.

  The shared rules in the root are copies from that template: the text between the `SKELETON` markers in `CLAUDE.md` and
  `dev/docs/WORKFLOW.md`, and the files listed in `dev/docs/.skeleton.sha256`. Change the template, not the copy.
- **Everything else** lives in this repository. Change it with an ordinary pull request.

Leave the queue, the log and the decisions in `dev/docs/` empty: they are for the owner of a clone.

The rules and templates in `dev/` are in Ukrainian. The scripts look for some of those words, so check the
[list of words that must stay](docs/skeleton-map.md#words-that-must-stay-in-ukrainian) before you change a heading.

## Before a pull request

Install the tools once:

```bash
python -m pip install -r requirements-dev.txt
```

Add your files with `git add`, because `check_layout.py`, `check_deploy.py` and `check_cli.py` copy only files that git already tracks. Then run:

```bash
python -m ruff check .
python -m ruff format --check .
python dev/tools/run_tests.py --all
```

It takes several minutes. `check_cli.py` and `check_deps.py` need the network, and the `uvx` part of the first one needs uv.

If you changed the server, the backup, the notifications or the Django overlay, run the matching `tests/live_*.py` too: it needs Docker. The api and the service bot
have tests of their own, see their `README.md`.

If you changed an overlay, check it too. For Django:

```bash
python -m pip install -r dev/PROJECT_TEMPLATE/stacks/django/requirements/development.txt
python tests/check_deploy.py --stack django
```

For `api-spa`, use its name in both commands. The checks for its browser part are listed in
`dev/PROJECT_TEMPLATE/stacks/api-spa/README.md`.

## The plugin

The [Claude Code plugin](docs/plugin.md) is this repository itself: `.claude-plugin/plugin.json` points at the agents in the
skeleton, and `hooks/hooks.json` at the script in `dev/tools/`. Do not copy them. `check_plugin.py` fails if an agent of the
skeleton is missing from the manifest or has a second copy.

A change to the agents, the skill or the hook reaches users only with a new `version` in `.claude-plugin/plugin.json`. The
maintainer raises it for a release; leave it as it is in a pull request.

## Versions and releases

The package and the plugin have one version: `version` in `pyproject.toml` and in `.claude-plugin/plugin.json`. In a pull request
describe the change under `## Unreleased` in `CHANGELOG.md`, above the releases.

For a release the maintainer raises both versions and turns `## Unreleased` into `## 1.2.3 - 2026-01-31`. The tag `v1.2.3` on
that commit starts `.github/workflows/release.yml`: it compares the tag, both versions and `CHANGELOG.md`, runs all the checks
and only then makes a GitHub Release with the wheel. The same comparison before the tag:

```bash
python tests/check_release.py --tag v1.2.3
```

`.github/workflows/deps.yml` looks once a week for vulnerabilities and newer versions of the pinned dependencies. It changes
nothing by itself. For the Python packages and the GitHub Actions the same can be run by hand: `python tests/check_deps.py`.

## Commits and texts

- Write commit messages in this repository in English. The template advises Ukrainian ones, but that is for the projects
  created from it.
- The README files, this page, the security policy and `docs/` exist in two languages. If you change one version, change the
  other as well, or say in the pull request that it still needs a translation.

## Vulnerabilities

Do not open a public issue. See [Security](SECURITY.md).
