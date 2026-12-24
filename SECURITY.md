# Security

English | [Українська](SECURITY.uk.md)

## Reporting a vulnerability

Please do not open a public issue or pull request. Send a private report through GitHub:
[report a vulnerability](https://github.com/riadovsystems/vps-workbench/security/advisories/new).

No GitHub account? Write to [support@riadov.systems](mailto:support@riadov.systems) or on Telegram to
[@Riadov_Systems](https://t.me/Riadov_Systems). On Telegram just say that you have found a vulnerability, and send the details by email.

It helps if the report says:

- which file or script is affected, and in which commit;
- how to reproduce the problem;
- what an attacker could do with it.

Do not include real passwords, tokens or personal data, even in a private report.

Confirmed vulnerabilities get fixed, but there are no promised deadlines for a reply or a fix.

There are no numbered versions yet, so please check the problem against the latest commit on `main`.

## What to report here

- the template and the overlays: code or settings that make a project created from them vulnerable;
- the settings of the server in `docker/`, the scripts in `scripts/` and the backups in `backups/`;
- the api for notifications in `api/` and the service bot in `bots/service_bot/`;
- the command line in `src/`, the scripts in `dev/` and `tests/`;
- the GitHub Actions workflows;
- a secret or personal data that got into the repository or its history.

## What the repository already does

How the server, the data and the work of the agents are protected: [How the stack is protected](docs/security.md). The repository itself:

- The workflows can only read the repository (`contents: read`). The one exception is the last job of the release, which creates
  the GitHub Release after all the checks.
- Once a week the pinned dependencies are checked for known vulnerabilities.
- GitHub Actions are pinned to full commit hashes, and the checkout step does not keep the access token.
- gitleaks scans the whole history for secrets, not only the last commit. Its download is verified by SHA-256.
