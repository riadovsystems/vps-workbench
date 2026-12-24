#!/usr/bin/env python3
"""Settings of the notifications: your bot, and who may send through it.

    python3 bots/service_bot/manage.py setup                                      connect your bot
    python3 bots/service_bot/manage.py add-source my_shop --env sites/my_shop/.env    let a service send logs
    python3 bots/service_bot/manage.py add-source backup --kind backup --env backups/.env --on-host
    python3 bots/service_bot/manage.py sources                                    who may send
    python3 bots/service_bot/manage.py remove-source my_shop
    python3 bots/service_bot/manage.py leads on my_shop                           accept leads from the form of a site

Every command changes only .env files, so after it run: python3 scripts/stack.py up
Needs Python 3.12 and nothing else. Secrets are never printed and never put on a command line; the files that have them
are readable only by you. More: docs/notifications.md.
"""

from __future__ import annotations

import argparse
import getpass
import http.client
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "scripts")]

import stack  # noqa: E402  # how .env files are written is decided there, once
from bot import texts  # noqa: E402
from bot.config import TELEGRAM, TOKEN  # noqa: E402
from stack import Problem, put_variables, rel, write_private  # noqa: E402

BOT_ENV = HERE / ".env"
API_ENV = ROOT / "api/.env"
PROFILE = "notify"
KINDS = {"log": None, "backup": "NOTIFY_BACKUP_SOURCES", "claude": "NOTIFY_CLAUDE_SOURCES"}
SOURCE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,39}")
WAIT_SECONDS = 600


# === .env files ===


def read(path: Path) -> str:
    """The file, or, while there is none, the example next to it."""
    example = path.with_name(".env.example")
    source = path if path.is_file() or not example.is_file() else example
    return source.read_text(encoding="utf-8") if source.is_file() else ""


def values(path: Path) -> dict[str, str]:
    return {match[1]: match[2].strip() for line in read(path).splitlines() if (match := stack.VARIABLE.match(line))}


def save(path: Path, **changed: str) -> None:
    write_private(path, put_variables(read(path), changed))


def names(text: str) -> list[str]:
    return [name.strip() for name in text.split(",") if name.strip()]


def source_tokens() -> dict[str, str]:
    pairs = names(values(API_ENV).get("NOTIFY_SOURCE_TOKENS", ""))
    return {name: token for name, _, token in (pair.partition("=") for pair in pairs)}


# === Telegram ===


def call(token: str, method: str, *, wait: float = 20, **params: object) -> object:
    """An error never has the address of the request in it: the token is a part of the address."""
    base = os.environ.get("TELEGRAM_API_URL") or values(BOT_ENV).get("TELEGRAM_API_URL") or TELEGRAM
    data = json.dumps(params).encode()
    headers = {"Content-Type": "application/json"}
    request = urllib.request.Request(f"{base.rstrip('/')}/bot{token}/{method}", data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=wait) as answer:
            return json.load(answer)["result"]
    except urllib.error.HTTPError as error:
        try:
            reason = json.load(error)["description"]
        except (OSError, ValueError, KeyError, TypeError):
            reason = "no explanation"
        raise Refused(error.code, str(reason)) from None
    except (OSError, http.client.HTTPException, ValueError, KeyError) as error:
        raise Problem(f"Telegram is not available ({type(error).__name__}). Try again later") from None


class Refused(Problem):
    def __init__(self, code: int, reason: str) -> None:
        super().__init__(f"Telegram refused: {reason} ({code})")
        self.code = code


def ask_token() -> str:
    """Nothing is shown while it is pasted. If the input is not a terminal, the first line of it is the token."""
    if sys.stdin.isatty():
        token = getpass.getpass("Token of your bot (it stays invisible, press Enter after pasting): ")
    else:
        token = sys.stdin.readline()
    token = token.strip()
    if not TOKEN.fullmatch(token):
        raise Problem("this is not a token of @BotFather: it looks like 123456789:letters-and-digits")
    return token


def turn_topics_on(token: str) -> None:
    if call(token, "getMe").get("has_topics_enabled"):
        return
    try:
        call(token, "setMySettings", has_topics_enabled=True)
        print("Topics in the chat with the bot: turned on")
    except Refused:
        print(
            "Topics are off, and Telegram did not let this script turn them on. In @BotFather: /mybots, your bot,\n"
            "Bot Settings, topics (threads) in private chats. Until then everything comes to one chat without topics."
        )


def find_owner(token: str, username: str) -> int:
    """Whoever opens the link is the owner. The code in it keeps a stranger who found the bot from becoming one."""
    code = secrets.token_hex(8)
    print(
        f"\nOpen this link with your Telegram account and press Start:\n\n    https://t.me/{username}?start={code}\n\n"
        f"Or send this to the bot yourself: /start {code}\nWaiting..."
    )
    offset, until = 0, time.monotonic() + WAIT_SECONDS
    while time.monotonic() < until:
        try:
            updates = call(token, "getUpdates", wait=40, offset=offset, timeout=20, allowed_updates=["message"])
        except Refused as error:
            if error.code != 409:
                raise
            raise Problem(
                "another program is already reading the messages of this bot. If it is this bot, stop it: docker "
                "compose -f docker/compose.yml stop service_bot. If the bot is busy with something else, make a new one"
            ) from None
        for update in updates:
            offset = update["update_id"] + 1
            message = update.get("message", {})
            if message.get("chat", {}).get("type") == "private" and message.get("text") == f"/start {code}":
                call(token, "getUpdates", offset=offset, timeout=0)  # the bot itself does not need this message
                return message["from"]["id"]
    raise Problem("nobody opened the link in 10 minutes. Run the command again")


# === Commands ===


def cmd_setup(args: argparse.Namespace) -> None:
    saved = values(BOT_ENV)
    token = saved.get("SERVICE_BOT_TOKEN", "")
    if token and saved.get("SERVICE_BOT_OWNER_ID") and not args.new_token and not args.language:
        print("The bot is already set up, nothing changed. Another bot or a new token: setup --new-token")
        return
    fresh = not token or args.new_token
    if fresh:
        token = ask_token()
    try:
        bot = call(token, "getMe")
    except Refused as error:
        if error.code in (401, 404):
            raise Problem("Telegram does not know this token. Copy it from @BotFather again") from None
        raise
    print(f"The bot: @{bot['username']}")
    if not (API_ENV.is_file() and values(API_ENV).get("SERVICE_BOT_INTERNAL_TOKEN")):
        save(API_ENV, SERVICE_BOT_INTERNAL_TOKEN=secrets.token_hex(32))
    language = args.language or saved.get("SERVICE_BOT_LANGUAGE") or "en"
    settings = {
        "SERVICE_BOT_TOKEN": token,
        "SERVICE_BOT_INTERNAL_TOKEN": values(API_ENV)["SERVICE_BOT_INTERNAL_TOKEN"],
        "SERVICE_BOT_LANGUAGE": language,
    }
    if os.environ.get("TELEGRAM_API_URL"):
        settings["TELEGRAM_API_URL"] = os.environ["TELEGRAM_API_URL"]
    save(BOT_ENV, **settings)
    owner = saved.get("SERVICE_BOT_OWNER_ID", "")
    if not owner or fresh:
        turn_topics_on(token)
        owner = str(find_owner(token, bot["username"]))
        save(BOT_ENV, SERVICE_BOT_OWNER_ID=owner)
        texts.use(language)
        call(token, "sendMessage", chat_id=int(owner), text=f"✅ {texts.t('setup.done')}")
        print("Got it: the bot writes to this account and answers only it")
    turn_profile_on()
    print(f"{rel(BOT_ENV)} and {rel(API_ENV)} are ready. Next: python3 scripts/stack.py up")


def turn_profile_on() -> None:
    if not stack.ENV_FILE.is_file():
        print(f"The stack is not set up yet. First: python3 scripts/stack.py init --with {PROFILE}")
        return
    profiles = names(values(stack.ENV_FILE).get("COMPOSE_PROFILES", ""))
    if PROFILE not in profiles:
        save(stack.ENV_FILE, COMPOSE_PROFILES=",".join([*profiles, PROFILE]))
        print(f"{rel(stack.ENV_FILE)}: {PROFILE} is added to COMPOSE_PROFILES")


def need_api() -> None:
    if not API_ENV.is_file():
        raise Problem("the bot is not set up yet. First: python3 bots/service_bot/manage.py setup")


def cmd_add_source(args: argparse.Namespace) -> None:
    need_api()
    path = Path(args.env).resolve()
    if path.name != ".env" or not path.parent.is_dir():
        raise Problem("--env is the .env file of the service, in a directory that exists: git ignores that name")
    if path in (API_ENV, BOT_ENV):
        raise Problem("give the .env of the service that sends, not of the api or the bot")
    tokens = source_tokens()
    there = values(path) if path.is_file() else {}
    if not args.new_token:
        if args.name in tokens:
            raise Problem(f"{args.name} is already there. A new token for it: the same command with --new-token")
        if there.get("NOTIFY_TOKEN"):
            raise Problem(f"{path} already has NOTIFY_TOKEN. To replace it: the same command with --new-token")
    settings = values(API_ENV)
    port = values(stack.ENV_FILE).get("API_PORT") or "8010"
    tokens[args.name] = secrets.token_hex(32)
    changed = {"NOTIFY_SOURCE_TOKENS": ",".join(f"{name}={token}" for name, token in tokens.items())}
    for variable in filter(None, KINDS.values()):
        allowed = [name for name in names(settings.get(variable, "")) if name != args.name]
        changed[variable] = ",".join([*allowed, args.name] if variable == KINDS[args.kind] else allowed)
    # The service first: if that file cannot be written, the api does not learn a token that nobody has
    url = f"http://127.0.0.1:{port}" if args.on_host else "http://api:8000"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    write_private(path, put_variables(text, {"NOTIFY_URL": url, "NOTIFY_TOKEN": tokens[args.name]}))
    save(API_ENV, **changed)
    print(f"{args.name} may send. NOTIFY_URL and NOTIFY_TOKEN are in {rel(path)}")
    print("Next: python3 scripts/stack.py up, so that the api learns about it, and restart the service itself")


def cmd_remove_source(args: argparse.Namespace) -> None:
    need_api()
    tokens = source_tokens()
    if args.name not in tokens:
        raise Problem(f"there is no source {args.name}")
    del tokens[args.name]
    settings = values(API_ENV)
    changed = {"NOTIFY_SOURCE_TOKENS": ",".join(f"{name}={token}" for name, token in tokens.items())}
    for variable in filter(None, KINDS.values()):
        changed[variable] = ",".join(name for name in names(settings.get(variable, "")) if name != args.name)
    save(API_ENV, **changed)
    print(f"{args.name} may not send any more. Next: python3 scripts/stack.py up")


def cmd_sources(_args: argparse.Namespace) -> None:
    need_api()
    settings = values(API_ENV)
    for name in sorted(source_tokens()):
        more = [kind for kind, variable in KINDS.items() if variable and name in names(settings.get(variable, ""))]
        print(f"{name}: {', '.join(['log', *more])}")
    print(f"leads: {settings.get('NOTIFY_LEAD_SITES') or 'off'}")


def cmd_leads(args: argparse.Namespace) -> None:
    need_api()
    sites = names(values(API_ENV).get("NOTIFY_LEAD_SITES", ""))
    if args.state == "on":
        if not args.source:
            raise Problem("name the site: leads on my_shop")
        sites = [*(site for site in sites if site != args.source), args.source]
        print(f"The form of {args.source} may send leads. How to connect it: docs/notifications.md")
    else:
        sites = [site for site in sites if args.source and site != args.source]
        print(f"Leads: {', '.join(sites) or 'off'}")
    save(API_ENV, NOTIFY_LEAD_SITES=",".join(sites))
    print("Next: python3 scripts/stack.py up")


def parser() -> argparse.ArgumentParser:
    name = stack.matching(SOURCE, "a name: small Latin letters, digits, _ . and -, up to 40 characters")
    main = argparse.ArgumentParser(prog="manage.py", description=__doc__.split("\n")[0])
    commands = main.add_subparsers(required=True, metavar="COMMAND")

    def add(command: str, func, text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(command, help=text, description=text)
        sub.set_defaults(func=func)
        return sub

    setup = add("setup", cmd_setup, "connect your bot: asks for its token and finds your account")
    setup.add_argument("--new-token", action="store_true", help="another bot, or a new token of the same one")
    setup.add_argument("--language", choices=sorted(texts.LANGUAGES), help="the language of the messages")
    source = add("add-source", cmd_add_source, "let a service send; its token goes to its .env")
    source.add_argument("name", type=name, help="you see it in every message")
    source.add_argument("--kind", choices=tuple(KINDS), default="log", help="where it may write besides Logs")
    source.add_argument("--env", required=True, metavar="FILE", help="for example sites/my_shop/.env")
    source.add_argument("--on-host", action="store_true", help="it runs on the server itself, not in a container")
    source.add_argument("--new-token", action="store_true", help="replace the token; the old one stops working")
    add("remove-source", cmd_remove_source, "the token of a service stops working").add_argument("name", type=name)
    add("sources", cmd_sources, "who may send")
    leads = add("leads", cmd_leads, "leads from the forms of sites, off by default")
    leads.add_argument("state", choices=("on", "off"))
    leads.add_argument("source", metavar="site", nargs="?", type=name, help="off without a site turns off all of them")
    return main


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    args = parser().parse_args(argv)
    try:
        args.func(args)
    except Problem as problem:
        print(f"ERROR: {problem}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
