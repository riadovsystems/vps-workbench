"""scripts/stack.py without Docker: settings with passwords, sites, https, variables of the projects."""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import stack  # noqa: E402

GENERATED = ("POSTGRES_PASSWORD", "MYSQL_ROOT_PASSWORD", "REDIS_ADMIN_PASSWORD", "PGADMIN_PASSWORD")


@pytest.fixture
def copy(tmp_path, monkeypatch):
    """A copy of docker/ without the settings of this machine; `docker` is only recorded."""
    shutil.copytree(ROOT / "docker", tmp_path / "docker", ignore=shutil.ignore_patterns(".env"))
    for path in [*tmp_path.glob("docker/nginx/conf.d/*.conf"), *tmp_path.glob("docker/apache/sites/*.conf")]:
        if path.name != "000-default.conf":  # a site of this clone
            path.unlink()
    (tmp_path / "sites").mkdir()
    for name, value in {
        "ROOT": tmp_path,
        "DOCKER": tmp_path / "docker",
        "ENV_FILE": tmp_path / "docker/.env",
        "VHOSTS": tmp_path / "docker/nginx/conf.d",
        "APACHE_SITES": tmp_path / "docker/apache/sites",
    }.items():
        monkeypatch.setattr(stack, name, value)
    return tmp_path


@pytest.fixture
def docker(monkeypatch):
    """Answers instead of Docker; `calls` has every command with its input."""
    calls = []

    def run(command, input=None, **_kwargs):  # noqa: A002  # the name in subprocess.run
        input = input.decode() if input else ""  # noqa: A001
        calls.append((command, input))
        text = " ".join(command)
        out = "nginx\napache\npostgres\nmysql\nredis\n" if "ps --services" in text else ""
        if input and "ACL SETUSER" in input:
            out = "OK\nOK\n"
        return subprocess.CompletedProcess(command, run.code(text), out.encode(), run.error.encode())

    run.code, run.error = lambda text: 0, ""
    run.calls = calls
    monkeypatch.setattr(stack.subprocess, "run", run)
    return run


def values(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if stack.VARIABLE.match(line))


def test_init_makes_strong_passwords_and_does_not_print_them(copy, capsys):
    assert stack.main(["init", "--with", "php,mysql", "--local"]) == 0
    env = values(copy / "docker/.env")
    secrets = [env[name] for name in GENERATED]
    assert all(len(secret) == 64 for secret in secrets) and len(set(secrets)) == 4
    assert env["COMPOSE_PROFILES"] == "php,mysql"
    assert env["HTTP_PORT"] == "127.0.0.1:8080"
    assert env["CLOUDFLARE_TUNNEL_TOKEN"] == ""
    printed = "".join(capsys.readouterr())
    assert not any(secret in printed for secret in secrets)
    if os.name == "posix":
        assert (copy / "docker/.env").stat().st_mode & 0o777 == 0o600


def test_init_leaves_a_file_that_is_there(copy, capsys):
    path = copy / "docker/.env"
    path.write_text("TZ=Europe/Kyiv\nPOSTGRES_PASSWORD=mine\n", encoding="utf-8")
    before = path.read_bytes()
    assert stack.main(["init"]) == 0
    assert path.read_bytes() == before
    assert "REDIS_ADMIN_PASSWORD" in capsys.readouterr().out

    assert stack.main(["init", "--add-missing"]) == 0
    env = values(path)
    assert (env["TZ"], env["POSTGRES_PASSWORD"]) == ("Europe/Kyiv", "mine")
    assert len(env["REDIS_ADMIN_PASSWORD"]) == 64


def test_init_refuses_an_unknown_profile(copy):
    assert stack.main(["init", "--with", "php,oracle"]) == 1
    assert not (copy / "docker/.env").exists()


@pytest.mark.parametrize(
    ("system", "root", "native"),
    [
        ("linux", "/opt/stack", True),
        ("linux", "/mnt/c/stack", False),
        ("win32", "/stack", False),
        ("darwin", "/s", False),
    ],
)
def test_databases_are_in_volumes_where_a_directory_does_not_suit(monkeypatch, system, root, native):
    monkeypatch.setattr(stack.sys, "platform", system)
    monkeypatch.setattr(stack, "ROOT", root)
    assert stack.bind_mounts_are_native() is native


def test_up_without_settings_says_what_to_do(copy, capsys):
    assert stack.main(["up"]) == 1
    assert "stack.py init" in capsys.readouterr().err


@pytest.mark.parametrize("kind", ["static", "php", "proxy"])
def test_site_has_no_placeholders_left(copy, kind):
    to = ["--to", "http://my_shop-web:9000"] if kind == "proxy" else []
    assert stack.main(["site", "my_shop", "shop.example.org", "--type", kind, *to]) == 0
    made = [copy / "docker/nginx/conf.d/my_shop.conf"]
    if kind == "php":
        made.append(copy / "docker/apache/sites/my_shop.conf")
    text = "".join(path.read_text(encoding="utf-8") for path in made)
    assert "shop.example.org" in text
    assert "example.com" not in text and "my_site" not in text
    assert ("http://my_shop-web:9000" in text) == (kind == "proxy")
    page = {"static": "index.html", "php": "index.php"}.get(kind)
    assert (copy / "sites/my_shop").exists() == bool(page)
    if page:
        assert (copy / "sites/my_shop/public" / page).is_file()


def test_site_does_not_touch_what_is_there(copy):
    page = copy / "sites/my_shop/public/index.html"
    page.parent.mkdir(parents=True)
    page.write_text("mine", encoding="utf-8")
    assert stack.main(["site", "my_shop", "shop.example.org"]) == 0
    assert page.read_text(encoding="utf-8") == "mine"
    vhost = copy / "docker/nginx/conf.d/my_shop.conf"
    before = vhost.read_text(encoding="utf-8")
    assert stack.main(["site", "my_shop", "other.example.org"]) == 1
    assert vhost.read_text(encoding="utf-8") == before


def test_site_through_a_tunnel_is_not_on_the_public_port(copy):
    assert stack.main(["site", "my_shop", "shop.example.org", "--tunnel"]) == 0
    text = (copy / "docker/nginx/conf.d/my_shop.conf").read_text(encoding="utf-8")
    assert "include snippets/tunnel.conf;" in text and "listen 80;" not in text


def test_site_is_removed_when_nginx_does_not_accept_it(copy, docker, capsys):
    (copy / "docker/.env").touch()
    docker.code = lambda text: int(text.endswith("nginx -t"))
    docker.error = "nginx: [emerg] something is wrong"
    assert stack.main(["site", "my_shop", "shop.example.org"]) == 1
    assert not (copy / "docker/nginx/conf.d/my_shop.conf").exists()
    assert "something is wrong" in capsys.readouterr().err
    assert not any("reload" in command for command, _ in docker.calls)


@pytest.mark.parametrize(
    "args",
    [
        ["../etc", "example.org"],
        ["Shop", "example.org"],
        ["my_shop", "example.org;"],
        ["my_shop", "localhost"],
        ["my_shop", "-x.example.org"],
        ["a" * 29, "example.org"],
    ],
)
def test_names_that_could_break_the_settings_are_refused(copy, args):
    with pytest.raises(SystemExit):
        stack.main(["site", *args])


def test_an_address_with_a_path_is_refused(copy):
    assert stack.main(["site", "my_shop", "example.org", "--type", "proxy", "--to", "http://app:80/; x"]) == 1
    assert stack.main(["site", "my_shop", "example.org", "--type", "proxy"]) == 1


def test_certificate_switches_the_site_to_https(copy, docker):
    (copy / "docker/.env").touch()
    stack.main(["site", "my_shop", "shop.example.org"])
    vhost = copy / "docker/nginx/conf.d/my_shop.conf"
    plain = vhost.read_text(encoding="utf-8")
    assert stack.main(["cert", "my_shop", "--email", "me@example.org", "--dry-run"]) == 0
    assert vhost.read_text(encoding="utf-8") == plain

    assert stack.main(["cert", "my_shop", "--email", "me@example.org"]) == 0
    text = vhost.read_text(encoding="utf-8")
    site, redirect = text.rsplit("server {", 1)
    assert "/etc/letsencrypt/live/my_shop/fullchain.pem" in site and "listen 80;" not in site
    assert "listen 80;" in redirect and "return 301 https://" in redirect and "snippets/common.conf" in redirect
    issued = next(command for command, _ in docker.calls if "certonly" in command and "--dry-run" not in command)
    assert issued[-2:] == ["-d", "shop.example.org"]
    assert stack.main(["cert", "my_shop", "--email", "me@example.org"]) == 1  # https is on already


def test_scram_is_the_hash_of_rfc_7677():
    # The example of the RFC: user "user", password "pencil"
    salt = base64.b64decode("W22ZaJ0SNY7soEsUEjb6gQ==")
    kind, middle, keys = stack.scram("pencil", salt).split("$")
    assert (kind, middle) == ("SCRAM-SHA-256", "4096:W22ZaJ0SNY7soEsUEjb6gQ==")
    stored, server = keys.split(":")
    assert stored == "WG5d8oPm3OtcPnkdi4Uo7BkeZkBFzpcXkuLmtbsT4qY="
    assert server == "wfPLwcE6nTWhTAmQ7tl2KeoiWGPlZqQxSrmfPwDl2dU="


@pytest.mark.parametrize("engine", ["postgres", "mysql", "redis"])
def test_database_password_goes_only_to_the_env_of_the_project(copy, docker, capsys, engine):
    (copy / "docker/.env").touch()
    env = copy / "sites/my-shop/.env"
    env.parent.mkdir()
    env.write_text("# keep\nLOG_LEVEL=INFO\n", encoding="utf-8")
    assert stack.main(["db", "my-shop", engine, "--env", str(env)]) == 0
    text, made = env.read_text(encoding="utf-8"), values(env)
    assert text.startswith("# keep\nLOG_LEVEL=INFO\n")
    prefix = f"MY_SHOP_{engine.upper()}_"
    password = made[prefix + ("PASS" if engine == "redis" else "PASSWORD")]
    assert len(password) == 64
    assert password not in "".join(capsys.readouterr())
    assert not any(password in " ".join(command) for command, _ in docker.calls)
    sent = "".join(data or "" for _, data in docker.calls)
    assert (password in sent) == (engine == "mysql")  # the others get only a hash
    if engine == "mysql":
        assert "`my\\_shop`.*" in sent
    if engine == "redis":
        assert "~my_shop:* &my_shop:*" in sent and "ACL SAVE" in sent
    assert stack.main(["db", "my-shop", engine, "--env", str(env)]) == 1  # there is a password already


def test_new_password_replaces_only_its_line():
    text = "# a\nX_DB=x\nX_PASSWORD=old\nY=1\n"
    assert stack.put_variables(text, {"X_PASSWORD": "new", "Z": "2"}) == "# a\nX_DB=x\nX_PASSWORD=new\nY=1\nZ=2\n"


def test_database_password_is_not_written_where_git_sees_it(copy, docker):
    (copy / "docker/.env").touch()
    for wrong in (copy / "sites/env.txt", copy / "docker/.env"):
        assert stack.main(["db", "my_shop", "postgres", "--env", str(wrong)]) == 1


@pytest.mark.parametrize("name", ["admin", "default"])
def test_users_of_redis_itself_are_not_for_projects(copy, docker, name):
    (copy / "docker/.env").touch()
    assert stack.main(["db", name, "redis", "--env", str(copy / ".env")]) == 1


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
