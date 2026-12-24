# Server

English | [Українська](server.uk.md)

From a clean VPS to a working site, and what is behind it. You need a server with Ubuntu 24.04 or newer, a domain and an SSH key.
To try it on your own computer first, go to [On a laptop](#on-a-laptop).

## What starts

| Service | What for | When |
|---------|----------|------|
| `nginx` | receives all visitors, gives out static files, passes the rest on | always |
| `postgres` | PostgreSQL | always |
| `redis` | cache, queues, state of bots | always |
| `apache`, `php` | sites in PHP, with `.htaccess` | profile `php` |
| `mysql` | MySQL | profile `mysql` |
| `phpmyadmin` | MySQL in the browser; starts `mysql` too | profile `phpmyadmin` |
| `pgadmin` | PostgreSQL in the browser | profile `pgadmin` |
| `cloudflared` | sites without open ports, through Cloudflare | profile `tunnel` |
| `fail2ban` | blocks those who guess passwords; Linux server only | profile `fail2ban` |
| `api`, `service_bot` | [notifications](notifications.md) to your Telegram | profile `notify` |
| `service_bot_monitor` | tells you when a service does not answer | profile `notify` |
| `certbot` | gets certificates of Let's Encrypt; runs and exits | by command |
| `backup` | makes [encrypted copies](backup.md) and puts them back; runs and exits | by command, and every night |

The project templates need the three that are always on. The others wait for you to name their profile in the line
`COMPOSE_PROFILES` in `docker/.env`, for example `COMPOSE_PROFILES=php,mysql`, and to run `stack.py up`. The first start with `php` takes several minutes:
the image with the extensions is built on your server.

## A new server, step by step

### 1. Prepare Ubuntu

Log in as the provider tells you, usually as `root`, and get the stack:

```bash
sudo apt-get update && sudo apt-get install -y git
sudo git clone https://github.com/riadovsystems/vps-workbench /opt/stack
sudo bash /opt/stack/scripts/setup-ubuntu.sh
```

The script installs Docker, turns on security updates, creates the user `stack` with your SSH key and closes every port except SSH,
80 and 443. Logging in with a password still works after it.

If it says that the user has no key, add one as it tells you.

### 2. Check the key, then turn passwords off

Do not close the first window. In a new one:

```bash
ssh stack@YOUR_SERVER
```

If you are in, run there:

```bash
sudo bash /opt/stack/scripts/setup-ubuntu.sh --lock-ssh
```

From now on SSH accepts only keys. The script refuses to do it until it finds in the log that you have logged in with this key.

### 3. Start the stack

As the user `stack`:

```bash
sudo chown -R stack:stack /opt/stack
cd /opt/stack
python3 scripts/stack.py init --with fail2ban
sudo bash scripts/setup-host.sh
python3 scripts/stack.py up
```

- `init` makes `docker/.env` with random passwords. Only you can read the file; it is not in git and not on the screen. If the
  file is already there, `init` does not change it.
- `setup-host.sh` sets up what Docker cannot do: logs older than 30 days are deleted, certificates are renewed and a backup is made
  every night, and the load of every container is recorded.
- Leave out `--with fail2ban` if you do not want it. If you do, run `setup-host.sh` before `up`: without the log files
  fail2ban does not start.

### 4. Add a site

Point the domain at the address of the server (an `A` record at your registrar), then:

```bash
python3 scripts/stack.py site my_shop shop.example.com
python3 scripts/stack.py cert my_shop --email you@example.com
```

The first command makes the settings and a first page, `sites/my_shop/public/index.html`. The second gets a certificate and moves
the site to https. Not sure that the domain already works? Add `--dry-run` to `cert`: Let's Encrypt limits the number of failed attempts.

## Kinds of sites

| What | Command | Settings are made from |
|------|---------|------------------------|
| static files | `stack.py site my_shop shop.example.com` | `docker/nginx/examples/static.conf` |
| PHP | `stack.py site my_shop shop.example.com --type php` | `php.conf` and `docker/apache/examples/site.conf` |
| an application in its own container | `stack.py site my_shop shop.example.com --type proxy --to http://my_shop-app:8000` | `proxy.conf` |
| any of them behind a Cloudflare Tunnel | the same with `--tunnel` | the same |

The result is `docker/nginx/conf.d/my_shop.conf`. It is yours: edit it, then run `stack.py up`, which checks the settings and applies
them without a stop. If there is a mistake, nginx keeps working with the old ones.
Only when `docker/nginx/nginx.conf` itself has changed, for example after `git pull`, `up` restarts nginx: the sites stop for a second or two.

- **A second name.** Add it to `server_name` before you run `cert`: `server_name example.com www.example.com;`.
- **PHP** runs as the user with the number 82. A directory for uploads has to belong to it: `sudo chown -R 82:82 sites/my_shop/public/uploads`.
  A site sees only its own directory. All PHP sites share one container, so give a large or untrusted one a container of its own.
- **Static files and uploads of an application.** nginx sees only `sites/`. For files that a project keeps in `data/`, uncomment the lines
  in the volumes of `nginx` in `docker/compose.yml` and `location` in the settings of the site, put the name of the project there and
  run `stack.py up`.

A name that no site has gets no answer: the connection is closed.

## A database for a project

```bash
python3 scripts/stack.py db my_shop postgres --env sites/my_shop/.env
```

Instead of `postgres` you can write `mysql` or `redis`. The command creates a database and a user that sees nothing else, and writes the
address, name and password to the `.env` of the project as `MY_SHOP_POSTGRES_HOST` and so on. The password is not shown on the screen.

In Redis a project may use only keys that start with its name, `my_shop:`, in database 1. This is a rule of the server, not a promise:
a foreign key returns an error.

A new password: the same command with `--new-password`, then restart the project.

The container of a project joins the network `shared_net` and finds the services by name: `postgres`, `mysql`, `redis`. The templates
in `dev/PROJECT_TEMPLATE/` are already set up this way.

## Open a database or a panel from your computer

Databases and panels listen only on `127.0.0.1` of the server, so they cannot be reached from outside. Go through SSH. For pgAdmin:

```bash
ssh -L 5050:127.0.0.1:5050 stack@YOUR_SERVER
```

While this window is open, pgAdmin is at `http://localhost:5050` on your computer. phpMyAdmin is on 8081, PostgreSQL on 5432, MySQL on
3306, Redis on 6379. The passwords are in `docker/.env` on the server.

Do not change `127.0.0.1` in `compose.yml` to open a port: Docker goes past the firewall `ufw`, and the port would be open to the
whole Internet. If you want a panel at an address of its own, put a login page in front of it: [What it is built for](built-for.md).

## Behind a Cloudflare Tunnel

1. In the Cloudflare panel create a tunnel and copy its token to `CLOUDFLARE_TUNNEL_TOKEN` in `docker/.env`.
2. Add `tunnel` to `COMPOSE_PROFILES` and run `stack.py up`.
3. `stack.py site my_shop shop.example.com --tunnel`. No certificate is needed, Cloudflare has its own.
4. In the panel send this hostname to `http://nginx:8080`.

A site added with `--tunnel` cannot be opened past Cloudflare. fail2ban does not protect it, because all connections come from
Cloudflare: use the rules in the panel.

## Every day

| What | Command |
|------|---------|
| what is running | `docker compose -f docker/compose.yml ps` |
| the log of a service | `docker compose -f docker/compose.yml logs --tail 50 nginx` |
| who came to the sites | `logs/nginx/access.log`, `logs/nginx/error.log` |
| stop everything; the data stays | `python3 scripts/stack.py down` |
| apply a change of settings | `python3 scripts/stack.py up` |
| new settings after `git pull` | `python3 scripts/stack.py init --add-missing`, then `up` |
| who loaded the server at 14:20 | `sudo loadwatch 14:20 14:25` |
| the worst moments of the last 12 hours | `sudo loadwatch peaks --hours 12` |
| whom fail2ban has blocked | `docker compose -f docker/compose.yml exec fail2ban fail2ban-client status nginx-refused` |
| let an address in again | the same with `fail2ban-client unban ADDRESS` |

A profile that you remove from `COMPOSE_PROFILES` does not stop what is already running: `docker compose -f docker/compose.yml stop mysql`.

The versions of the images are written exactly in `compose.yml`. To update, change the number and run `stack.py up`. **A new major version
of PostgreSQL** (19 to 20) does not read the old files: make a dump first and load it into the new one.

**Backups** wait for your key: until you give it, nothing is copied. Turn them on right after the first site: [Backup and restore](backup.md).

## Why there is no healthcheck

Docker can start a check inside each container every few seconds. On a small server with many containers these starts take a noticeable
part of the processor and make short peaks. The result is also of little use: Docker marks a container as unhealthy but does not
restart it.

Instead:

- `restart: unless-stopped` brings back a service that has stopped, also after a reboot of the server;
- each application has a cheap page `/health`, and one monitor opens all of them once a minute and
  writes to your Telegram: [Notifications](notifications.md#the-monitor);
- `loadwatch` shows what was happening at the moment of a failure.

## On a laptop

Windows, macOS or Linux with Docker Desktop. On Windows write `python` instead of `python3`:

```bash
git clone https://github.com/riadovsystems/vps-workbench
cd vps-workbench
python3 scripts/stack.py init --local
python3 scripts/stack.py up
python3 scripts/stack.py site demo demo.localhost
```

Open `http://demo.localhost:8080`. Browsers send names that end with `.localhost` to your own computer. With `--local` the web server is
seen only from it. `setup-ubuntu.sh`, `setup-host.sh`, fail2ban and certificates are for a server.

If a port is taken, change its number in `docker/.env`. On Windows and macOS the databases live in volumes of Docker, not in
`data/`. **`docker compose down --volumes` deletes them**; `stack.py down` does not.

## What has been checked

On 2026-12-24, on Windows 11 with Docker Desktop, from a clean copy, by `python tests/live_stack.py`: logging in to every
database with a right and a wrong password, the limits of the projects, a static and a PHP site, an unknown name, the panels,
https, a restart with the data in place. CI has a job with the same script on Linux.

The scripts for the server were run the same day in Ubuntu 24.04 and 26.04, in containers with systemd:

- `--lock-ssh` refuses before a login with the key, and works after it; then a login without a key is refused, with the key it works;
- every script can be run again without harm;
- on Ubuntu 24.04 `setup-host.sh` and the stack: rotation of logs, the record of the load, databases in `data/`;
- from another address outside: only ports 22, 80 and 443 are open; fail2ban blocks the address after wrong domains, a search for `.php`
  files and failed logins, and a ban for the web leaves SSH open.

The certificate came from Pebble, a test authority of Let's Encrypt.

**Not checked:** a real VPS with its own images of Ubuntu; Let's Encrypt itself and a renewal after two months; a real Cloudflare Tunnel
and Cloudflare Access; a hardware key; macOS; ARM servers. The check passed in GitHub Actions on 2026-12-24.
