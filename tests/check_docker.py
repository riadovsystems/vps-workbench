"""The settings of the shared services are safe and fit together. Nothing is started and Docker is not needed.

- only nginx is published for everyone; every other port is on 127.0.0.1; port 8080 of nginx is not published;
- exact image versions; no healthcheck; logs are limited; every service restarts and cannot gain privileges, except
  for the exceptions listed here;
- everything a service mounts from the repository exists; fail2ban can reach the host and reads mounted logs;
- .env.example has every variable of compose.yml and no secrets; without a password Compose refuses to start;
- unknown names get no answer; hidden files do not open; a vhost does not name a container directly in proxy_pass;
- the scripts for the server have no syntax errors, and passwords of SSH are turned off only after a login with a key;
- the profiles in compose.yml, .env.example and stack.py are the same, and docs/server.md explains every service.

If Docker is installed, `docker compose config` also has to accept the file.

    python tests/check_docker.py      # needs requirements-dev.txt

Exit code: 0 or 1.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from configparser import RawConfigParser
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import stack  # noqa: E402

DOCKER = ROOT / "docker"
ALWAYS = {"nginx", "postgres", "redis"}
NO_PRIVILEGE_LOCK = {"pgadmin"}  # its start script needs sudo
NOT_A_SERVICE = {"certbot", "backup"}  # run and exit
SEES_EVERYTHING = {"backup"}  # it has to copy everything; it listens to nothing
BUILT_IN_HEALTHCHECK = {"fail2ban"}  # the image has one, it must be turned off
VERSION = re.compile(r"(?=.*\d+\.\d+)(?!.*(latest|edge|alpha|beta|rc\d))[\w.-]+")
SECRET = re.compile(r"PASSWORD|TOKEN|SECRET|KEY")
PLACEHOLDER = re.compile(r"\$\{([A-Z_]+)(?:(:[-?])([^}]*))?\}")


def without_comments(path: Path) -> str:
    return re.sub(r"(?m)^\s*#.*$", "", path.read_text(encoding="utf-8"))


def check_services(services: dict, volumes: dict) -> list[str]:
    problems = []
    for name, service in services.items():

        def bad(text: str, name: str = name) -> None:
            problems.append(f"compose.yml, {name}: {text}")

        image = service.get("image")
        if image:
            if not VERSION.fullmatch(image.partition(":")[2]):
                bad(f"the image {image} has no exact version")
        elif not (DOCKER / service["build"] / "Dockerfile").is_file():
            bad("no Dockerfile")
        for port in service.get("ports", []):
            if name != "nginx" and not port.startswith("127.0.0.1:"):
                bad(f"the port {port} is open to everyone")
            if name == "nginx" and port.endswith(":8080"):
                bad("the port of the tunnel must not be published")
        check = service.get("healthcheck")
        if check and check != {"disable": True}:
            bad("there must be no healthcheck, see docs/server.md")
        if name in BUILT_IN_HEALTHCHECK and not check:
            bad("the healthcheck of the image is not turned off")
        if "container_name" in service:
            bad("container_name does not let a second copy of the stack start")
        if service.get("privileged") or any("docker.sock" in volume for volume in service.get("volumes", [])):
            bad("must not control the host")
        if service.get("logging", {}).get("options", {}).get("max-size") is None:
            bad("the size of its log has no limit")
        if name not in NOT_A_SERVICE and service.get("restart") != "unless-stopped":
            bad("does not start again after a reboot")
        if name not in NO_PRIVILEGE_LOCK and "no-new-privileges:true" not in service.get("security_opt", []):
            bad("no no-new-privileges")
        if (name in ALWAYS) == ("profiles" in service):
            bad(f"always on must be exactly {sorted(ALWAYS)}")
        for volume in service.get("volumes", []):
            source = PLACEHOLDER.sub(lambda match: match[3] or "", volume).split(":")[0]
            if source.startswith("./") and not (DOCKER / source).exists():
                bad(f"mounts {source}, which is not in the repository")
            if not source.startswith((".", "/")) and source not in volumes:
                bad(f"the volume {source} is not declared")
            if name not in SEES_EVERYTHING and re.fullmatch(r"(\.\.|\.\./data|\.\./)/?", source):
                bad(f"mounts {source}: the passwords and the databases are there")
    for engine in ("postgres", "mysql"):
        version = services[engine]["image"].removesuffix("-alpine")
        if not re.search(
            rf"(?m)^FROM {re.escape(version)}\b", (ROOT / "backups/Dockerfile").read_text(encoding="utf-8")
        ):
            problems.append(f"backups/Dockerfile: the programs must be of the same version as the server, {version}")
    if services["backup"].get("ports"):
        problems.append("compose.yml, backup: it sees every password and must not listen to anything")
    return problems


def check_env(text: str, services: dict) -> list[str]:
    problems = []
    example = (DOCKER / ".env.example").read_text(encoding="utf-8")
    names = stack.names_in(example)
    values = dict(line.split("=", 1) for line in example.splitlines() if stack.VARIABLE.match(line))
    used = {match[1]: match for match in PLACEHOLDER.finditer(text)}
    problems += [f".env.example: no {name}" for name in sorted(set(used) - set(names) - {"STACK_NETWORK"})]
    problems += [
        f".env.example: {name} is not used" for name in names if name not in used and name != "COMPOSE_PROFILES"
    ]
    problems += [f".env.example: {name} has a value" for name, value in values.items() if SECRET.search(name) and value]
    for name, match in used.items():
        if name.endswith("PASSWORD") and match[2] != ":?":
            problems.append(f"compose.yml: without {name} the stack would start with an empty password")
    filled = dict(line.split("=", 1) for line in stack.fill_example(example, {}).splitlines() if "=" in line[:40])
    problems += [
        f".env.example: init does not generate {name}" for name in values if "PASSWORD" in name and not filled[name]
    ]
    profiles = {profile for service in services.values() for profile in service.get("profiles", [])} - NOT_A_SERVICE
    if profiles != set(stack.PROFILES):
        problems.append(f"the profiles of stack.py differ from compose.yml: {sorted(profiles ^ set(stack.PROFILES))}")
    problems += [f".env.example: does not name the profile {name}" for name in profiles if name not in example]
    return problems


def check_nginx() -> list[str]:
    problems = []
    default = without_comments(DOCKER / "nginx/conf.d/000-default.conf")
    for port in ("80", "8080"):
        if f"listen {port} default_server;" not in default:
            problems.append(f"nginx: nobody answers for unknown names on port {port}")
    if default.count("return 444;") != 1 or "listen 443 ssl default_server;" not in default:
        problems.append("nginx: unknown names must be refused")
    if "ssl_reject_handshake on;" not in default:
        problems.append("nginx: an unknown name over https must be refused without a certificate")
    if sorted((DOCKER / "nginx/conf.d").glob("*.conf"))[0].name != "000-default.conf":
        problems.append("nginx: 000-default.conf must be the first")
    for path in sorted((DOCKER / "nginx").rglob("*.conf")):
        text = without_comments(path)
        if re.search(r"proxy_pass\s+https?://", text):
            problems.append(f"{stack.rel(path)}: put the address into $upstream, or one stopped container stops nginx")
        for snippet in re.findall(r"include (snippets/\S+);", text):
            if not (DOCKER / "nginx" / snippet).is_file():
                problems.append(f"{stack.rel(path)}: no {snippet}")
        if "server {" in text and path.parent.name == "examples":
            if "include snippets/common.conf;" not in text:
                problems.append(f"{stack.rel(path)}: without common.conf hidden files open")
            if "example.com" not in text or stack.HTTP_LINE not in text:
                problems.append(f"{stack.rel(path)}: stack.py looks for example.com and `listen 80;`")
    return problems


def check_fail2ban(service: dict) -> list[str]:
    problems = []
    if service.get("network_mode") != "host" or not {"NET_ADMIN", "NET_RAW"} <= set(service.get("cap_add", [])):
        problems.append("fail2ban: without the network of the host it blocks nobody")
    if service["environment"].get("IPTABLES_MODE") != "nft":
        problems.append("fail2ban: IPTABLES_MODE must be nft")
    mounted = [volume.split(":")[1] for volume in service["volumes"]]
    filters = {path.stem for path in (DOCKER / "fail2ban/filter.d").glob("*.conf")}
    jails = RawConfigParser()
    jails.read(sorted((DOCKER / "fail2ban/jail.d").glob("*.conf")), encoding="utf-8")
    for name in jails.sections():
        jail = jails[name]
        if name != "sshd" and name not in filters:
            problems.append(f"fail2ban, {name}: no such filter")
        if not any(jail.get("logpath", "").startswith(f"{path}/") for path in mounted):
            problems.append(f"fail2ban, {name}: its log is not mounted")
        if name == "sshd" and jail.get("chain") != "INPUT":
            problems.append("fail2ban, sshd: SSH is on the host, the chain is INPUT")
        if name != "sshd" and (jail.get("chain"), jail.get("port")) != ("DOCKER-USER", "http,https"):
            problems.append(f"fail2ban, {name}: chain must be DOCKER-USER and port http,https")
        if len(name) > 24:
            problems.append(f"fail2ban, {name}: the name is too long for iptables")
    return problems


def check_host_scripts() -> list[str]:
    problems = []
    setup = without_comments(ROOT / "scripts/setup-ubuntu.sh")
    if not 0 < setup.find("Accepted publickey for") < setup.find("PasswordAuthentication no"):
        problems.append("setup-ubuntu.sh: passwords may be turned off only after a login with a key was found")
    if not 0 < setup.find("for port in $ssh_ports") < setup.find("ufw --force enable"):
        problems.append("setup-ubuntu.sh: the port of SSH must be open before the firewall starts")
    if os.name == "posix":  # on Windows `bash` may be another system
        for path in sorted((ROOT / "scripts").glob("*.sh")):
            proc = subprocess.run(["bash", "-n", str(path)], capture_output=True, encoding="utf-8")
            problems += [f"{stack.rel(path)}: {proc.stderr}"] if proc.returncode else []
    return problems


def check_compose_accepts() -> list[str]:
    if not shutil.which("docker"):
        return []
    names = ("POSTGRES_PASSWORD", "MYSQL_ROOT_PASSWORD", "REDIS_ADMIN_PASSWORD", "PGADMIN_PASSWORD")
    env = {**os.environ, **dict.fromkeys(names, "x")}
    command = ["docker", "compose", "-f", str(DOCKER / "compose.yml"), "--profile", "*", "config", "--quiet"]
    proc = subprocess.run(command, env=env, capture_output=True, encoding="utf-8", errors="replace")
    return [f"docker compose config: {proc.stderr.strip()}"] if proc.returncode else []


def main() -> int:
    text = (DOCKER / "compose.yml").read_text(encoding="utf-8")
    config = yaml.safe_load(text)
    services = config["services"]
    problems = check_services(services, config["volumes"]) + check_env(text, services) + check_nginx()
    problems += check_fail2ban(services["fail2ban"]) + check_host_scripts()
    problems += check_compose_accepts()
    if config["networks"]["default"]["name"] != "${STACK_NETWORK:-shared_net}":
        problems.append("compose.yml: the projects of the template join the network shared_net")
    for rel in ("docs/server.md", "docs/server.uk.md"):
        page = (ROOT / rel).read_text(encoding="utf-8").lower()
        problems += [f"{rel}: does not explain {name}" for name in services if name not in page]
    for problem in problems:
        print(f"FAIL {problem}")
    print(f"{'FAIL' if problems else 'OK'}: settings of the shared services, {len(services)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
