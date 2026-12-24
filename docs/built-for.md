# What it is built for

English | [Українська](built-for.uk.md)

The stack grew around one way of working: one person, one server, several sites and bots. This page says what it expects around it,
why, and what to take instead. Only the first table is needed to start; the rest is by choice.

## Needed

| What | Made for | Instead |
|------|----------|---------|
| Server | a VPS with Ubuntu 24.04 or newer | Another Linux: install Docker, a user and a firewall yourself instead of `setup-ubuntu.sh`; the rest does not depend on Ubuntu |
| Domain | any registrar | For a try, `demo.localhost` on your own computer |
| Login to the server | an SSH key | There is no good replacement: passwords are guessed all the time |

## Where you work

| Way | Suits | Mind |
|-----|-------|------|
| **On a laptop, the server only runs things** | Claude Code and the code are with you, changes go to the server through git | This is what the stack is made for |
| **On the server itself, over SSH** | a weak laptop, or work that goes on when it is closed | The agent sees the real databases and passwords. Give it a separate server or at least a separate user without the group `docker` |

## The SSH key

| Where the key is | For | Against |
|------------------|-----|---------|
| **A file with a passphrase**, loaded into `ssh-agent` | nothing to buy, works everywhere; the passphrase is asked once | whoever steals the file and the passphrase can log in |
| **A hardware key**, for example YubiKey: `ssh-keygen -t ed25519-sk` | cannot be copied, every login needs a touch | costs money; you need a second one in reserve, otherwise a lost key locks you out |
| A file without a passphrase | nothing to type | a copy of the file is enough to log in. Only for scripts, and with limited rights |

Whichever you choose, keep a second key on the server, and know how to open the console in the panel of your provider: it works even
when SSH does not.

## Cloudflare

| What for | Instead |
|----------|---------|
| **DNS and protection from attacks**, free plan | The DNS of your registrar. The stack does not need Cloudflare |
| **Tunnel**: a site works without open ports, and the address of the server is not visible | Open ports 80 and 443 and a certificate of Let's Encrypt. This is what the stack does by default |

With the tunnel Cloudflare sees the traffic of your visitors unencrypted. If you process personal data, mention it in your privacy policy.

## A domain for admin panels, with a login by email

By default panels are opened through SSH, and nothing has to be set up. If you need them in a browser from anywhere:

1. Turn on the [tunnel](server.md#behind-a-cloudflare-tunnel).
2. In Cloudflare open Zero Trust, Access, and make an application for `pgadmin.example.com` that lets in only your address. At
   login Cloudflare sends a code to it. **Do this before the next step**, otherwise the panel will be open to everyone.
3. Add the address:

```bash
python3 scripts/stack.py site pgadmin pgadmin.example.com --type proxy --to http://pgadmin:80 --tunnel
```

For phpMyAdmin it is `--to http://phpmyadmin:80`, and `PMA_URL=https://pma.example.com/` in `docker/.env`.

Instead of Cloudflare Access: a VPN such as WireGuard or Tailscale, or an SSH tunnel, as by default.

## Mail and documents

The stack does not send or receive mail. The addresses `you@example.com` in the commands are for letters from Let's Encrypt and for
Cloudflare Access; any mailbox will do.

| Made for | Instead |
|----------|---------|
| Google Workspace: mail on your own domain, and Google Drive for copies | Any mail service with your domain. For copies, any storage outside this server |

Do not run a mail server on the same VPS: letters from new addresses often land in spam, and it needs constant care.

## Claude Code

The rules, plans and agents of this repository are made for Claude Code. The server does not depend on it: `docker/` and `scripts/` work
without any agent.

| Made for | Instead |
|----------|---------|
| At most two agents at once: this suits the $100 Claude plan with two or three conversations open at a time | Another number, for your limit: the paragraph «Ліміт» in `dev/docs/rules/ORCHESTRATOR.md`. Change it [in the template](getting-started.md#changing-a-rule-in-all-projects-of-a-clone), not in a project |
| `/loop` and parallel branches | One item per conversation, and you close each one yourself |
| The [plugin](plugin.md) | Nothing: the rules and scripts work without it |

**Another agent.** The rules, plans and scripts are plain Markdown and Python, so they should work with other agents too, but this has not been tested.

- Rename `CLAUDE.md` to the file your agent reads, for example `AGENTS.md`.
- `sync_skeleton.py` and `check_docs_process.py` expect the name `CLAUDE.md`, so they need a change after the renaming. That change has not
  been tested either.
- Subagents, `/loop`, hooks, skills and plugins are for Claude Code only. This repository uses all of them.
