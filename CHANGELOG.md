# Changelog

Notable changes, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

- First public version: the project skeleton, the Django and FastAPI + Vue overlays, the working rules, the tools and
  the `executor` and `texts` agents.
- The directories of a server stack, each with an explanation of what goes there, and working documents for the stack itself.
- Search Console, GA4 and page speed for your sites (`dev/tools/seo/`), with read-only access to Google.
- Five auditors: cleanup, dependencies, documents, database queries, security. They read and write a report, nothing else.
- Claude Code plugin 0.1.0: the agents, the `start-project` skill and the context guard hook.
- Command line 0.1.0: `init` creates a project, `sync --check` and `sync --write` keep its shared rules up to date.
