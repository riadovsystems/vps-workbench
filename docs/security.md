# How the stack is protected

English | [Українська](security.uk.md)

What is protected from the start, what you turn on, and what the stack does not do. Found a vulnerability? See [Security](../SECURITY.md).

## In short

| Level | What is done | Who turns it on |
|-------|--------------|-----------------|
| Login to the server | SSH only with a key | you: `setup-ubuntu.sh --lock-ssh` |
| Network | only SSH, 80 and 443 are open; databases and admin panels cannot be seen from outside | `setup-ubuntu.sh` and the stack |
| Updates of Ubuntu | security fixes install themselves | `setup-ubuntu.sh` |
| Password guessing and scanners | fail2ban blocks the address for a day or a week | you: the profile `fail2ban` |
| Passwords | long, random, different for every service and project | `stack.py init` and `stack.py db` |
| Projects from each other | each one sees only its own database | `stack.py db` |
| Backup | encrypted; the key that opens it is not on the server | you: `stack.py backup-key` |
| Address of the server | hidden, no open ports for the sites | you: [Cloudflare Tunnel](server.md#behind-a-cloudflare-tunnel) |

## Server

- **SSH.** After `--lock-ssh` nobody can log in with a password, and `root` only with a key. The script refuses to turn passwords off until you
  have logged in with the key at least once.
- **Firewall.** `ufw` closes everything incoming except the port of SSH, 80 and 443. Docker opens ports past `ufw`, so databases and admin panels are bound
  to `127.0.0.1`: they can be reached only [through SSH](server.md#open-a-database-or-a-panel-from-your-computer).
- **fail2ban.** Five failed SSH logins in 10 minutes, and the address is blocked for a day. There are separate rules for those who scan the sites: they
  close only 80 and 443, so you cannot cut yourself off from SSH this way.
- **Containers** cannot get more rights than they started with (`no-new-privileges`). Applications from the templates do not run as `root`, and every
  project has its own user number. The exception is pgAdmin: its start script needs `sudo`.
- **Sites.** Files such as `.env` and `.git` do not open, an unknown name gets no answer, a PHP site reads only its own directory.

The user `stack` can do everything `root` can: it controls Docker and has `sudo` without a password. Its key is the key to the whole server.

## What is encrypted and what is not

| Where | State |
|-------|-------|
| Visitor to site | TLS 1.2 or 1.3 after `stack.py cert`; before that, plain http |
| You to server | SSH; databases and admin panels go through it too |
| Backup | [age](https://github.com/FiloSottile/age), before anything is written to disk. Names of databases and of files in `backups/mirror/` stay readable |
| Passwords of projects in the databases | not stored themselves, only hashes |
| Passwords in `.env` files | **readable**. Only its owner can read `docker/.env`; no `.env` gets into git |
| Databases and files on the disk of the server | **not encrypted**. Anyone with `root` or with access to the disk at the provider sees them |
| Traffic between containers | **not encrypted**, but it does not leave the server |
| Through Cloudflare | Cloudflare **sees the traffic in the clear**: it decrypts it on its side and passes it on |

## Cloudflare

Optional. Two ways work with the stack as it is:

- **DNS only**, the grey cloud in the panel. Visitors go straight to the server, the certificate is from Let's Encrypt, fail2ban works.
- **Tunnel.** The address of the server is hidden, and nobody outside needs ports 80 and 443. A site with `--tunnel` cannot be opened around Cloudflare.
  fail2ban does not help here: block with the rules in the panel.

The stack is not set up for the orange cloud in front of open ports: nginx would see the addresses of Cloudflare instead of the visitors, and fail2ban
might block Cloudflare itself. Use the tunnel instead.

Close an admin panel in the browser with [Cloudflare Access](built-for.md#a-domain-for-admin-panels-with-a-login-by-email): it asks for a code from your email before the login page.

Whoever gets into your Cloudflare account can point the domain anywhere. Turn on two-factor login there and at the registrar of the domain.

## A hardware key, for example YubiKey

Optional: the stack works without it. A file with an SSH key can be copied without a trace. A hardware key cannot: it never gives the secret away, and
every login waits for a PIN and a touch.

You need **two** keys, one for work and one in reserve, otherwise losing one locks you out. A YubiKey needs firmware 5.2.3 or newer; Yubico
Authenticator shows it, and it cannot be updated.

1. Set a PIN on each key: Yubico Authenticator, the section Passkeys.
2. On your computer make an SSH key for each of them in turn; for the reserve one write `2` instead of `1`. On Windows, instead of `~` use
   `$env:USERPROFILE`:

   ```bash
   ssh-keygen -t ed25519-sk -O resident -O verify-required -O application=ssh:my-server-1 -f ~/.ssh/id_my_server_1
   ```

3. Add the contents of both `.pub` files as separate lines to `~/.ssh/authorized_keys` on the server. Do not close the current window.
4. In another window log in with each: `ssh -i ~/.ssh/id_my_server_1 stack@SERVER_ADDRESS`.
5. Only now remove the old key from `authorized_keys` of the user `stack` **and of the user `root`**. While it is there, the hardware key protects nothing.

The price: every connection needs a touch, so an agent or a script cannot get to the server without you.

Protect your login to GitHub, Cloudflare, the server provider and your email with the same keys: there they are added as a passkey or a security key. Keep the
recovery codes on paper. The key of the backup is a separate file, and a YubiKey does not replace it: [Backup](backup.md).

## Claude Code agents

| Agent | What it can do | What it is told not to do |
|-------|----------------|---------------------------|
| `executor` | edit files, run commands, commit | push, deploy, delete production data without your yes |
| `texts` | edit files; does not run commands | publish |
| the five [auditors](auditors.md) | read, run commands, write a report | change code, the server or data |

**The middle column is a limit, the right one is only a request.** An agent that runs commands can technically do everything you can do in the same terminal.
The real limit is up to you:

- do not turn off the permission prompts of Claude Code, and read a command before you agree;
- work on your laptop, not on the server: then the agent does not see production databases and passwords;
- give the auditors a separate user without `sudo` and the group `docker`; the report will be incomplete, but such a user cannot break the stack;
- protect the branch `main` on GitHub, so that a push cannot go past the checks;
- do not paste passwords and tokens into the chat: everything an agent reads goes to Anthropic.

Text from a website, an email or someone else's code may contain instructions for the agent. The rules of this repository do not
stop that: check what the agent is about to do after it has read something from others.

To check the stack, use `security-auditor` (code, secrets, the sites from outside) and `deps-auditor` (known vulnerabilities in dependencies and images).

## Notifications

Only the bot knows the Telegram token. Every service has its own token and cannot sign as another one. The bot answers only you, by your id. Messages go
through Telegram, so do not write passwords or personal data in them.

## What the stack does not do

- It does not encrypt the disk of the server.
- It does not add security headers such as HSTS and CSP to the sites: they depend on the site. The Django template has some of them.
- It has no two-factor login for your applications and does not protect from mistakes in their code.
- It does not separate projects by network: all of them are in `shared_net`. A hacked project can reach its neighbour, but cannot open its database without the password.
- It does not update Docker images by itself: the versions are exact, and you change them.

## Check yourself

1. From another computer, without the key: `ssh -o PubkeyAuthentication=no stack@SERVER_ADDRESS` must refuse and not ask for a password.
2. The secret key of the backup is in two places, and neither is on the server.
3. There is a copy of the backup outside the server, and you have opened it at least once.
4. Two-factor login is on at GitHub, Cloudflare, the registrar, the server provider and your email.
5. You know where the console is in the panel of the provider: it works when SSH does not let you in.

## What has been checked

Login with a key, open ports, bans of fail2ban, the limits of the databases and the backup: [Server](server.md#what-has-been-checked) and [Backup](backup.md#what-has-been-checked).

**Not checked:** a hardware key (the steps follow the documentation of OpenSSH and Yubico), the real Cloudflare, agents with a live model. There has been no
outside security audit.
