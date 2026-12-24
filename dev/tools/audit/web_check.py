"""Пасивна перевірка своїх сайтів ззовні: заголовки, cookies, https, сертифікат, службові шляхи, сторінки помилок, CORS.

Порядок роботи й тлумачення звіту — dev/maintenance/rules/SECURITY_AUDIT.md (шар «Живі сайти»).

Що робить (лише GET/HEAD і TLS-рукостискання, ≤ 1 запит/с, без пейлоадів):
  1. Бере домени зі `server_name` у docker/nginx/conf.d/*.conf (без `_`, масок, regex і IP) — лише свої.
     Тунельні vhost-и (лише `listen 8080`, зокрема через snippets/tunnel.conf) позначає: TLS у них завершує Cloudflare.
  2. На кожен домен: GET / (з `Origin: https://example.org` для CORS; редиректи — лише в межах списку),
     HEAD http:// (редирект на https), строк сертифіката, GET /.env, /.git/HEAD, /server-status, /admin
     і неіснуючої сторінки (404 без трасування й версій).
  3. Будь-який запит поза списком доменів скрипт відмовляється робити (`Guard`), лог запитів — у звіті.

Запуск із кореня стека:
    python dev/tools/audit/web_check.py --list
    python dev/tools/audit/web_check.py --md dev/maintenance/reports/security_<дата>_web.md
    python dev/tools/audit/web_check.py --only example.com

Мережа: лише домени зі списку nginx; User-Agent `stack-web-check/1.0`.
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import secrets
import socket
import ssl
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[3]
CONF_DIR = ROOT / "docker" / "nginx" / "conf.d"
UA = "stack-web-check/1.0 (+passive; owner's own sites)"
FOREIGN_ORIGIN = "https://example.org"
MIN_INTERVAL = 1.0  # секунд між запитами — не частіше 1 запиту/с
TIMEOUT = 15
BODY_MAX = 65536
MAX_REDIRECTS = 3
SERVICE_PATHS = ("/.env", "/.git/HEAD", "/server-status", "/admin")

# заголовок → (рівень, назва)
SECURITY_HEADERS = {
    "strict-transport-security": ("🟡", "hsts"),
    "content-security-policy": ("🟡", "csp"),
    "x-content-type-options": ("🟡", "xcto"),
    "referrer-policy": ("ℹ️", "referrer"),
    "permissions-policy": ("ℹ️", "permissions"),
}
TRACE_RE = re.compile(
    rb"Traceback \(most recent call last\)|Exception Value:|Django Version:|Werkzeug Debugger|"
    rb"Stack trace:|Whoops!|DEBUG\s*=\s*True|at [\w$.]+\([\w]+\.java:\d+\)|Fatal error</b>",
)
VERSION_RE = re.compile(rb"\b(nginx|Apache|PHP|Python|Werkzeug|gunicorn|uvicorn|OpenSSL|Express)/\d")
SESSION_COOKIE_RE = re.compile(r"sess|sid|auth|token|jwt|login", re.I)
ENV_RE = re.compile(rb"(?m)^[A-Z][A-Z0-9_]{2,}=")
GIT_HEAD_RE = re.compile(rb"^(ref: refs/|[0-9a-f]{40}\s*$)")
LOGIN_RE = re.compile(r"login|signin|sign-in|auth", re.I)
STATUS_RE = re.compile(rb"Server Status|Active connections:|Server uptime")


# ---------------------------------------------------------------- моделі


@dataclass
class Resp:
    status: int  # 0 — з'єднання не вдалось
    headers: list[tuple[str, str]] = field(default_factory=list)
    body: bytes = b""
    error: str = ""

    def header(self, name: str) -> str | None:
        name = name.lower()
        for k, v in self.headers:
            if k.lower() == name:
                return v
        return None

    def all(self, name: str) -> list[str]:
        return [v for k, v in self.headers if k.lower() == name.lower()]


@dataclass
class Site:
    domain: str
    tunnel: bool  # лише listen 8080: TLS і редирект — у Cloudflare
    conf: str


@dataclass
class Finding:
    domain: str
    check: str
    level: str  # 🔴 | 🟡 | ℹ️
    detail: str


@dataclass
class SiteResult:
    domain: str
    tunnel: bool
    status: int = 0
    cert_days: int | None = None
    https_redirect: str = ""
    findings: list[Finding] = field(default_factory=list)


# ---------------------------------------------------------------- домени з nginx


def _strip_comments(text: str) -> str:
    return "\n".join(line.split("#", 1)[0] for line in text.splitlines())


def _includes(text: str, nginx_dir: Path) -> str:
    """Підставити `include snippets/….conf;`: там бувають `listen` (https.conf, tunnel.conf)."""

    def body(m: re.Match) -> str:
        file = nginx_dir / m.group(1)
        return _strip_comments(file.read_text(encoding="utf-8", errors="replace")) if file.is_file() else ""

    return re.sub(r"\binclude\s+(snippets/[\w.-]+\.conf)\s*;", body, text)


def _server_blocks(text: str) -> list[str]:
    blocks, i = [], 0
    for m in re.finditer(r"\bserver\s*\{", text):
        if m.start() < i:
            continue
        depth, j = 0, m.end() - 1
        while j < len(text):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        blocks.append(text[m.end() : j])
        i = j
    return blocks


def _is_domain(name: str) -> bool:
    return (
        "." in name
        and not name.startswith(("~", "*", "."))
        and "*" not in name
        and not re.fullmatch(r"[\d.:]+", name)
        and name != "localhost"
    )


def parse_sites(conf_dir: Path) -> list[Site]:
    """Домени зі `server_name` усіх server-блоків; tunnel — якщо в усіх блоках домену лише `listen 8080`."""
    seen: dict[str, Site] = {}
    for conf in sorted(conf_dir.glob("*.conf")):
        text = _includes(_strip_comments(conf.read_text(encoding="utf-8", errors="replace")), conf_dir.parent)
        for block in _server_blocks(text):
            # лише директиви самого блоку server, не вкладених location
            top = block
            while (stripped := re.sub(r"\{[^{}]*\}", "", top)) != top:
                top = stripped
            ports = {m.group(1) for m in re.finditer(r"^\s*listen\s+(?:[\w.\[\]:]*:)?(\d+)", top, re.M)}
            tunnel = ports == {"8080"}
            for m in re.finditer(r"^\s*server_name\s+([^;]+);", top, re.M):
                for name in m.group(1).split():
                    name = name.lower().rstrip(".")
                    if not _is_domain(name):
                        continue
                    if name in seen:
                        seen[name].tunnel = seen[name].tunnel and tunnel
                    else:
                        seen[name] = Site(name, tunnel, conf.name)
    return sorted(seen.values(), key=lambda s: s.domain)


# ---------------------------------------------------------------- мережа


class Client:
    """Справжні запити: http.client без авторедиректів, тіло — не більше BODY_MAX."""

    def fetch(self, method: str, url: str, headers: dict[str, str]) -> Resp:
        u = urlsplit(url)
        cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        kw = {"context": ssl.create_default_context()} if u.scheme == "https" else {}
        conn = cls(u.hostname, u.port, timeout=TIMEOUT, **kw)
        try:
            conn.request(
                method, (u.path or "/") + (f"?{u.query}" if u.query else ""), headers={"User-Agent": UA, **headers}
            )
            r = conn.getresponse()
            body = r.read(BODY_MAX) if method != "HEAD" else b""
            return Resp(r.status, list(r.getheaders()), body)
        except (OSError, http.client.HTTPException) as exc:
            return Resp(0, error=f"{type(exc).__name__}: {exc}"[:200])
        finally:
            conn.close()

    def cert_days(self, host: str) -> tuple[int | None, str]:
        ctx = ssl.create_default_context()
        try:
            with (
                socket.create_connection((host, 443), timeout=TIMEOUT) as raw,
                ctx.wrap_socket(raw, server_hostname=host) as tls,
            ):
                cert = tls.getpeercert()
        except (OSError, ssl.SSLError) as exc:
            return None, f"{type(exc).__name__}: {exc}"[:200]
        left = ssl.cert_time_to_seconds(cert["notAfter"]) - time.time()
        return int(left // 86400), ""


class OffListError(RuntimeError):
    pass


class Guard:
    """Пропускає лише хости зі списку й не частіше MIN_INTERVAL; веде лог усіх запитів."""

    def __init__(
        self,
        client,
        hosts: set[str],
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.client, self.hosts, self.clock, self.sleep = client, hosts, clock, sleep
        self.log: list[tuple[float, str, str]] = []  # (час, метод, url)
        self._last: float | None = None

    def _wait(self, method: str, url: str) -> None:
        host = (urlsplit(url).hostname or "").lower()
        if host not in self.hosts:
            raise OffListError(f"{method} {url}: хост не зі списку nginx")
        if self._last is not None:
            gap = self.clock() - self._last
            if gap < MIN_INTERVAL:
                self.sleep(MIN_INTERVAL - gap)
        self._last = self.clock()
        self.log.append((self._last, method, url))

    def fetch(self, method: str, url: str, headers: dict[str, str] | None = None) -> Resp:
        if method not in ("GET", "HEAD"):
            raise OffListError(f"{method}: лише GET/HEAD")
        self._wait(method, url)
        return self.client.fetch(method, url, headers or {})

    def cert_days(self, host: str) -> tuple[int | None, str]:
        self._wait("TLS", f"https://{host}/")
        return self.client.cert_days(host)


# ---------------------------------------------------------------- перевірки


def _cookie_findings(domain: str, cookies: list[str]) -> list[Finding]:
    out = []
    for raw in cookies:
        name = raw.split("=", 1)[0].strip()
        attrs = {a.strip().split("=", 1)[0].lower() for a in raw.split(";")[1:]}
        if "secure" not in attrs:
            out.append(Finding(domain, "cookie-secure", "🟡", f"cookie `{name}` без Secure"))
        if "httponly" not in attrs and SESSION_COOKIE_RE.search(name) and "csrf" not in name.lower():
            out.append(Finding(domain, "cookie-httponly", "🟡", f"сесійна cookie `{name}` без HttpOnly"))
        if "samesite" not in attrs:
            out.append(Finding(domain, "cookie-samesite", "ℹ️", f"cookie `{name}` без SameSite"))
    return out


def _header_findings(domain: str, r: Resp) -> list[Finding]:
    """Заголовки безпеки — лише на документі (не на редиректі: його віддає, напр., Cloudflare Access)."""
    out = []
    redirect = 300 <= r.status < 400
    for name, (level, check) in SECURITY_HEADERS.items():
        if not redirect and not r.header(name):
            out.append(Finding(domain, check, level, f"немає заголовка `{name}`"))
    server = r.header("server") or ""
    if re.search(r"\d", server):
        out.append(Finding(domain, "server-version", "🟡", f"версія в `Server: {server[:60]}`"))
    powered = r.header("x-powered-by")
    if powered:
        out.append(Finding(domain, "powered-by", "🟡", f"`X-Powered-By: {powered[:60]}`"))
    acao, acac = r.header("access-control-allow-origin"), (r.header("access-control-allow-credentials") or "")
    creds = acac.strip().lower() == "true"
    reflect = (acao or "").strip() == FOREIGN_ORIGIN
    if acao and (reflect or acao.strip() == "*"):
        # 🔴 — лише віддзеркалення з cookies на відповіді з тілом; `*` з credentials браузер відкидає (хибний конфіг);
        # на редиректі тіла нема — читати нічого.
        if redirect:
            level = "ℹ️"
        elif reflect:
            level = "🔴" if creds else "🟡"
        else:
            level = "🟡" if creds else "ℹ️"
        kind = "віддзеркалює чужий Origin" if reflect else "`*`"
        tail = (" з Allow-Credentials: true" if creds else "") + (f" (на редиректі {r.status})" if redirect else "")
        out.append(Finding(domain, "cors", level, f"CORS {kind}{tail}"))
    return out + _cookie_findings(domain, r.all("set-cookie"))


def _error_page(domain: str, where: str, r: Resp) -> list[Finding]:
    out = []
    if TRACE_RE.search(r.body):
        out.append(Finding(domain, "error-trace", "🔴", f"{where}: трасування чи DEBUG у тілі відповіді ({r.status})"))
    m = VERSION_RE.search(r.body)
    if m:
        out.append(Finding(domain, "error-version", "🟡", f"{where}: версія ПЗ у сторінці ({m.group(1).decode()})"))
    return out


def _get_root(g: Guard, res: SiteResult, url: str) -> Resp | None:
    """GET / з Origin; редиректи — лише в межах списку доменів, до MAX_REDIRECTS."""
    for _ in range(MAX_REDIRECTS + 1):
        r = g.fetch("GET", url, {"Origin": FOREIGN_ORIGIN})
        loc = r.header("location")
        if r.status in (301, 302, 303, 307, 308) and loc:
            nxt = urljoin(url, loc)
            host = (urlsplit(nxt).hostname or "").lower()
            if host not in g.hosts or not nxt.startswith("https://"):
                res.findings.append(Finding(res.domain, "redirect", "ℹ️", f"/ → {nxt[:80]} (не своє — не ходили)"))
                return r
            url = nxt
            continue
        return r
    return r


def check_site(site: Site, g: Guard) -> SiteResult:
    d = site.domain
    res = SiteResult(d, site.tunnel)
    root = _get_root(g, res, f"https://{d}/")
    res.status = root.status if root else 0
    if not root or root.status == 0:
        res.findings.append(
            Finding(d, "unreachable", "🔴", f"https://{d}/ не відповідає: {root.error if root else ''}")
        )
        return res
    res.findings += _header_findings(d, root)
    res.findings += _error_page(d, "/", root) if root.status >= 500 else []

    plain = g.fetch("HEAD", f"http://{d}/")
    loc = plain.header("location") or ""
    if plain.status in (301, 302, 307, 308) and loc.startswith("https://"):
        res.https_redirect = f"{plain.status} → https"
    elif plain.status == 0:
        res.https_redirect = "порт 80 закритий"
    else:
        res.https_redirect = f"{plain.status} без https"
        res.findings.append(
            Finding(d, "https-redirect", "🟡", f"http:// віддає {plain.status}, а не редирект на https")
        )

    days, err = g.cert_days(d)
    res.cert_days = days
    if days is None:
        res.findings.append(Finding(d, "cert", "🔴", f"сертифікат не пройшов перевірку: {err}"))
    elif days < 14:
        res.findings.append(Finding(d, "cert", "🔴", f"сертифікат спливає через {days} дн."))
    elif days < 30:
        res.findings.append(Finding(d, "cert", "🟡", f"сертифікат спливає через {days} дн."))

    for path in SERVICE_PATHS:
        r = g.fetch("GET", f"https://{d}{path}")
        fallback = r.status == 200 and r.body == root.body  # SPA віддає index.html на будь-який шлях
        if path == "/.env" and r.status == 200 and ENV_RE.search(r.body):
            res.findings.append(Finding(d, "env", "🔴", "/.env віддається (рядки KEY=…)"))
        elif path == "/.git/HEAD" and r.status == 200 and GIT_HEAD_RE.match(r.body):
            res.findings.append(Finding(d, "git", "🔴", "/.git/HEAD віддається — репо можна вивантажити"))
        elif path == "/server-status" and r.status == 200 and STATUS_RE.search(r.body):
            res.findings.append(Finding(d, "server-status", "🔴", "/server-status відкритий"))
        elif path == "/admin" and not fallback and (r.status == 200 or LOGIN_RE.search(r.header("location") or "")):
            # 30x без входу (/admin → /admin/, www → apex, мова) — не адмінка; 401/403 — шар входу вже є
            res.findings.append(Finding(d, "admin", "ℹ️", f"/admin доступний ззовні ({r.status}) — чи є другий шар?"))
        res.findings += _error_page(d, path, r) if r.status >= 400 else []

    probe = f"/web-check-404-{secrets.token_hex(4)}"
    r = g.fetch("GET", f"https://{d}{probe}")
    if r.status == 200:
        res.findings.append(Finding(d, "no-404", "ℹ️", "неіснуюча сторінка віддає 200 (SPA?)"))
    res.findings += _error_page(d, "404", r)
    return res


def run(sites: list[Site], client, clock=time.monotonic, sleep=time.sleep) -> tuple[list[SiteResult], Guard]:
    g = Guard(client, {s.domain for s in sites}, clock, sleep)
    return [check_site(s, g) for s in sites], g


# ---------------------------------------------------------------- звіт

LEVELS = ("🔴", "🟡", "ℹ️")


def render_md(results: list[SiteResult], g: Guard, day: str) -> str:
    out = [f"# Перевірка сайтів ззовні (web_check) — {day}", ""]
    hosts = {(urlsplit(u).hostname or "") for _, _, u in g.log}
    off = sorted(hosts - g.hosts)
    out.append(
        f"Доменів {len(results)}, запитів {len(g.log)} (GET/HEAD/TLS, ≤ 1/с); поза списком nginx — "
        + (", ".join(off) if off else "жодного")
        + "."
    )
    out += [
        "",
        "## Підсумок",
        "",
        "| Домен | Тунель | / | http→https | Сертифікат, дн. | 🔴 | 🟡 | ℹ️ |",
        "|" + "---|" * 8,
    ]
    for r in results:
        cnt = [sum(1 for f in r.findings if f.level == lv) for lv in LEVELS]
        out.append(
            f"| {r.domain} | {'так' if r.tunnel else ''} | {r.status or '—'} | {r.https_redirect or '—'} | "
            f"{'—' if r.cert_days is None else r.cert_days} | " + " | ".join(map(str, cnt)) + " |"
        )
    allf = [f for r in results for f in r.findings]
    for lv in LEVELS:
        mine = [f for f in allf if f.level == lv]
        out += ["", f"## {lv} ({len(mine)})", ""]
        if not mine:
            out.append("Немає.")
            continue
        out += ["| Домен | Перевірка | Що |", "|---|---|---|"]
        out += [f"| {f.domain} | {f.check} | {f.detail.replace('|', '/')} |" for f in mine]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Пасивна перевірка своїх сайтів ззовні (лише GET/HEAD, ≤ 1 запит/с)")
    ap.add_argument("--conf-dir", type=Path, default=CONF_DIR)
    ap.add_argument("--only", nargs="*", help="лише ці домени (з тих, що є в nginx)")
    ap.add_argument("--list", action="store_true", help="лише показати домени, без запитів")
    ap.add_argument("--md", type=Path)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args(argv)
    sites = parse_sites(a.conf_dir)
    if a.only:
        unknown = sorted(set(a.only) - {s.domain for s in sites})
        if unknown:
            print(f"failed: не з nginx conf.d — {', '.join(unknown)}")
            return 2
        sites = [s for s in sites if s.domain in a.only]
    if a.list:
        print("\n".join(f"{s.domain}{'  (тунель)' if s.tunnel else ''}  ← {s.conf}" for s in sites))
        return 0
    results, g = run(sites, Client())
    md = render_md(results, g, date.today().isoformat())
    if a.md:
        a.md.write_text(md, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(md)
    if a.json:
        data = {"results": [asdict(r) for r in results], "requests": [[m, u] for _, m, u in g.log]}
        a.json.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    allf = [f for r in results for f in r.findings]
    print(
        f"OK web_check: доменів {len(results)}, запитів {len(g.log)}, "
        + ", ".join(f"{lv} {sum(1 for f in allf if f.level == lv)}" for lv in LEVELS)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
