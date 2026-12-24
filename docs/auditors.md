# Auditors

English | [Українська](auditors.uk.md)

Five Claude Code agents that look for problems and write a report. They change nothing: what to fix or delete is your decision,
and the work itself is a separate item of a plan.

| Agent | When to call it | What you say, for example | Report |
|-------|-----------------|---------------------------|--------|
| `cleanup-auditor` | the disk is filling up; once a month | «Знайди старі бекапи й сміття на сервері my-server» | `cleanup_<date>.md` |
| `deps-auditor` | every week or two; a compromised package is in the news | «Перевір залежності, є вразливості?» | `deps_<date>.md` |
| `docs-auditor` | before a release; after a pause in the work | «Звір документацію з кодом і з сервером my-server» | `docs_<date>.md` |
| `query-auditor` | pages or a bot are slow; the database is busy | «Перевір запити до бази в sites/my_shop» | `queries_<date>.md` |
| `security-auditor` | before the first launch; after changes to the login, payments or webhooks | «Зроби аудит безпеки, сайти ззовні теж» | `security_<date>.md` |

The phrases in English: "find old backups and rubbish on the server", "check the dependencies, are there vulnerabilities?", "compare
the documents with the code and the server", "check the database queries in sites/my_shop", "do a security audit, the sites from
outside too". You can also name the agent: "run `deps-auditor`". The agents, their rules and the reports are in Ukrainian.

## Where the report is

In `dev/maintenance/reports/`, on your computer. Git ignores the reports: they name the weak places of your server and projects. Do
not publish them. At the end of each one there are questions to you: what to delete, what to update first.

## What they need

- **A clone of the stack.** Open Claude Code in its root. The auditors take the projects from the directories `bots/`, `sites/` and
  `libs/`; there is no list to fill in. The [plugin](plugin.md) has them too, but their rules and scripts read a clone: anywhere else an
  auditor stops and tells you that it needs one.
- **Python** as the command `python`. If yours is `python3` or `py`, the agent uses that name.
- **Access to the server**, if you want it checked: an alias in `~/.ssh/config`, for example `my-server`. Name it in the request.
  Without a server the auditors check what is on your computer and say in the report what they left out; only `cleanup-auditor` has
  nothing to do then.

```text
Host my-server
    HostName YOUR_SERVER
    User stack
```

## What each one uses

| Agent | Scripts | Goes to the network |
|-------|---------|---------------------|
| `cleanup-auditor` | `dev/tools/audit/cleanup_scan.py` | the server |
| `deps-auditor` | `dev/tools/audit/deps_audit.py` | PyPI, npm, Docker Hub, OSV.dev: only names and versions of packages; the server |
| `docs-auditor` | `dev/tools/audit/docs_drift.py` | `git fetch` of your repositories; the server |
| `query-auditor` | `dev/tools/audit/query_audit.py`, `dev/tools/audit/db_stats.py` | the server |
| `security-auditor` | `dev/tools/audit/security_scan.py`, `dev/tools/audit/web_check.py` | your sites from `docker/nginx/conf.d/`, at most one request a second |

You can run the scripts without an agent too; each explains itself at the top of the file. What to look for and how to judge it is in
`dev/maintenance/rules/`; how an auditor works on the server is in `dev/maintenance/rules/SERVER.md`. Change the rules to suit you.

`security_scan.py` needs semgrep and gitleaks. It installs them once, outside the repository:

```bash
python dev/tools/audit/security_scan.py install
```

If a finding is not a defect, write it down in `dev/maintenance/security_allow.json` with the reason, and it will be listed separately.

## What is not forced

An auditor has no tool for editing a file, but it can write files and run commands: a report cannot be made without them. That it
changes nothing else is an instruction, not a lock. The scripts that go to the server only read; they are short, look through one before
the first run. On a server where that is not enough, give the alias a user without `sudo`: the report will then be incomplete.

## What has been checked

The scripts have tests that need neither a server nor the network: `python tests/check_auditors.py` runs them on a small made-up stack.
Not checked: the agents of this repository with a live model, on a real server.
