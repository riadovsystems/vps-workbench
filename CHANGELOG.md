# Changelog

Notable changes, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

The first public version.

- Project template: the skeleton, the Django and FastAPI + Vue overlays, the working rules, the tools and
  the `executor` and `texts` agents.
- The directories of a server stack, each with an explanation of what goes there, and working documents for the stack itself.
- The server: shared services in Docker with a small default set and profiles, scripts that prepare Ubuntu, make passwords,
  add sites, certificates and databases, and a record of the load of every container.
- Notifications: an api that takes logs, results of backups and messages from Claude, a service bot that brings them to topics in
  your Telegram, and a monitor of services. The bot is yours: one command connects it.
- Backups: every night an encrypted copy of the databases, files and settings; one database, the files or the whole server can be put
  back with one command. A copy in the cloud is optional.
- Personal data: rules and a check in every new project; templates of a company card, a register of data, an agreement with a client
  (GDPR Art. 28), a privacy policy and terms, in English and Ukrainian, and a script that lists what is not filled in. They are drafts, not
  legal advice.
- Search Console, GA4 and page speed for your sites (`dev/tools/seo/`), with read-only access to Google.
- Five auditors: cleanup, dependencies, documents, database queries, security. They read and write a report, nothing else.
- Claude Code plugin 0.1.0: the agents, the `start-project` skill and the context guard hook.
- Command line 0.1.0: `init` creates a project, with starter code if you want, `sync --check` and `sync --write` keep its shared rules up to date.
