"""`dev/tools/seo/seo.py` without the network and without Google libraries: made-up answers shaped like the APIs.

- every command without a token, a client or a list of sites ends with a hint, not with a traceback;
- export, inspect, sitemaps, the GA4 report and PageSpeed write what the answers contain;
- the access asked from Google is read only, and the files with sites and access stay out of git.

    python tests/check_seo.py

Exit code: 0 or 1.
"""

from __future__ import annotations

import contextlib
import csv
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "dev" / "tools" / "seo"
spec = importlib.util.spec_from_file_location("seo", TOOL / "seo.py")
seo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seo)

errors: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


def stops(call) -> str:
    """Message of the expected `sys.exit`, or an empty string."""
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            call()
    except SystemExit as exc:
        return str(exc.code)
    return ""


def printed(*argv: str) -> str:
    args = seo.build_parser().parse_args(argv)
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        args.fn(args)
    return out.getvalue()


class Call:
    """A chain of a Google client (`svc.sites().list().execute()`) that answers from a table."""

    def __init__(self, answers: dict, log: list, path: str = "") -> None:
        self.answers, self.log, self.path, self.kwargs = answers, log, path, {}

    def __getattr__(self, name: str):
        def method(**kwargs):
            step = Call(self.answers, self.log, f"{self.path}.{name}".lstrip("."))
            step.kwargs = kwargs or self.kwargs
            return step

        return method

    def execute(self):
        path = self.path.removesuffix(".execute")
        self.log.append((path, self.kwargs))
        answer = self.answers[path]
        return answer(self.kwargs) if callable(answer) else answer


GSC = {
    "sites.list": {
        "siteEntry": [
            {"siteUrl": "sc-domain:example.com", "permissionLevel": "siteOwner"},
            {"siteUrl": "https://example.org/", "permissionLevel": "siteFullUser"},
            {"siteUrl": "sc-domain:not-mine.example", "permissionLevel": "siteUnverifiedUser"},
        ]
    },
    "searchanalytics.query": lambda kw: {
        "rows": [
            {
                "keys": ["value"] * len(kw["body"]["dimensions"]),
                "clicks": 2,
                "impressions": 10,
                "ctr": 0.2,
                "position": 3.456,
            }
        ]
    },
    "urlInspection.index.inspect": {
        "inspectionResult": {"indexStatusResult": {"verdict": "PASS", "coverageState": "Submitted and indexed"}}
    },
    "sitemaps.list": lambda kw: (
        {"sitemap": [{"path": "https://example.com/sitemap.xml", "errors": "0"}]}
        if kw["siteUrl"] == "sc-domain:example.com"
        else {}
    ),
}
ADMIN = {
    "accountSummaries.list": {
        "accountSummaries": [{"propertySummaries": [{"property": "properties/111", "displayName": "Shop"}]}]
    },
    "properties.dataStreams.list": {
        "dataStreams": [
            {
                "displayName": "web",
                "webStreamData": {"measurementId": "G-TEST", "defaultUri": "https://www.example.com"},
            }
        ]
    },
    "properties.keyEvents.list": lambda kw: (
        {"keyEvents": [{"eventName": "second"}]}
        if kw.get("pageToken")
        else {"keyEvents": [{"eventName": "first"}], "nextPageToken": "2"}
    ),
}
DATA_API = {
    "properties.runReport": {
        "metricHeaders": [{"name": "sessions"}],
        "rows": [{"metricValues": [{"value": "12"}]}],
    }
}


def check_properties() -> None:
    props = ["sc-domain:example.com", "sc-domain:blog.example.com", "https://example.org/", "https://example.org/shop/"]
    check(seo.pick_property("https://blog.example.com/a", props) == "sc-domain:blog.example.com", "longest domain")
    check(seo.pick_property("www.example.com", props) == "sc-domain:example.com", "subdomain")
    check(seo.pick_property("https://example.org/shop/item", props) == "https://example.org/shop/", "longest prefix")
    check(seo.pick_property("example.org", props) == "https://example.org/", "bare domain, URL-prefix property")
    check(seo.pick_property("notexample.test", ["sc-domain:example.test"]) is None, "a suffix without a dot")
    check("other.test" in stops(lambda: seo.resolve("other.test", props)), "the message names the address")
    check(seo.folder_of("sc-domain:example.com") == "example.com", "folder of a domain")
    check(seo.folder_of("https://example.org/shop/") == "example.org_shop", "folder of a prefix")


def check_read_only() -> None:
    check(all(scope.endswith(".readonly") for scope in seo.SCOPES), f"read-only scopes: {seo.SCOPES}")
    source = (TOOL / "seo.py").read_text(encoding="utf-8")
    for write in ('auth/webmasters"', "analytics.edit", ".submit(", ".create(", ".delete(", ".patch("):
        check(write not in source, f"a write access or call in seo.py: {write}")


def check_search_console(data: Path) -> None:
    log: list = []
    seo.service = lambda: Call(GSC, log)
    listed = ["# comment", "example.com  # shop", "", "example.org"]
    seo.SITES.write_text("\n".join(listed), encoding="utf-8")
    check(seo.load_sites() == ["example.com", "example.org"], "sites file")

    printed("export", "--days", "28")
    folder = next((data / "example.com").iterdir())
    with (folder / "query+page.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.reader(file))
    check(rows[0] == ["query", "page", "clicks", "impressions", "ctr", "position"], f"CSV header: {rows[0]}")
    check(rows[1] == ["value", "value", "2", "10", "0.2", "3.5"], f"CSV row: {rows[1]}")
    check(len(list(folder.glob("*.csv"))) == len(seo.DIMENSION_SETS), "a CSV per set of dimensions")
    check((data / "example.org").is_dir(), "the URL-prefix site is exported too")

    out = printed("inspect")
    check("PASS\tSubmitted and indexed\thttps://example.com/" in out, f"inspect: {out}")
    asked = [kw["body"]["siteUrl"] for path, kw in log if path == "urlInspection.index.inspect"]
    check(asked == ["sc-domain:example.com", "https://example.org/"], f"inspect asks the right property: {asked}")

    out = printed("sitemaps")
    check("sitemap.xml" in out and "https://example.org/\tкарт сайту не подано" in out, f"sitemaps: {out}")
    check("siteOwner" in printed("sites"), "sites")

    seo.SITES.write_text("# nothing\n", encoding="utf-8")
    check("порожній" in stops(lambda: printed("export")), "empty list of sites")


def check_ga4(data: Path) -> None:
    log: list = []
    seo.ga4_service = lambda api: Call(ADMIN if api == "analyticsadmin" else DATA_API, log)
    seo.SITES.write_text("example.com", encoding="utf-8")

    check("G-TEST" in printed("ga4", "properties"), "ga4 properties")
    out = printed("ga4", "report", "--days", "7")
    check("properties/111" in out and "12" in out, f"ga4 report: {out}")
    saved = json.loads(next(data.glob("example.com/*/ga4.json")).read_text(encoding="utf-8"))
    check(saved["total"] == [{"sessions": 12}], f"ga4.json: {saved['total']}")
    body = next(kw["body"] for path, kw in log if path == "properties.runReport")
    hosts = body["dimensionFilter"]["filter"]["inListFilter"]["values"]
    check(hosts == ["example.com", "www.example.com"], f"hostName filter: {hosts}")

    out = printed("ga4", "key-events", "list", "--property", "111")
    check("first" in out and "second" in out, f"key events, both pages: {out}")
    check("--property" in stops(lambda: printed("ga4", "report", "--host", "other.test")), "no stream for a site")
    check("--host" in stops(lambda: printed("ga4", "report", "--property", "1")), "--property needs --host")

    check(seo.ga4_parse({}) == [], "empty answer")
    zero = {"metricHeaders": [{"name": "sessions"}], "rows": [{"metricValues": [{"value": "0"}]}]}
    check(seo.ga4_parse(zero) == [], "rows of zeros are dropped")


def check_speed(data: Path) -> None:
    audits = {a: {"displayValue": "1 s", "numericValue": 1234.4, "score": 1} for _, a in seo.PSI_METRICS}
    audits["unused-javascript"] = {"score": 0.5, "scoreDisplayMode": "metricSavings", "metricSavings": {"LCP": 900}}
    answer = {"lighthouseResult": {"categories": {"performance": {"score": 0.874}}, "audits": audits}}
    asked: list[str] = []

    def fake_urlopen(url, timeout=None):
        asked.append(url)
        return io.BytesIO(json.dumps(answer).encode())

    real, urllib.request.urlopen = urllib.request.urlopen, fake_urlopen
    try:
        printed("pagespeed", "--qpm", "100000")
    finally:
        urllib.request.urlopen = real
    rows = json.loads(next(data.glob("_speed/*/pagespeed.json")).read_text(encoding="utf-8"))
    check([r["score"] for r in rows] == [87, 87], f"pagespeed, phone and computer: {rows}")
    check(rows[0]["lcp_ms"] == 1234 and rows[0]["tips"] == ["unused-javascript"], f"pagespeed row: {rows[0]}")
    check(all("key=" not in url for url in asked), "without PSI_KEY no key is sent")

    env = data / ".env"
    env.write_text("# c\nPSI_KEY='abc123'\n", encoding="utf-8")
    check(seo.psi_key(env) == "abc123", "PSI_KEY from .env")
    env.write_text("PSI_KEY=\n", encoding="utf-8")
    check(seo.psi_key(env) is None, "empty PSI_KEY")
    check("http" in stops(lambda: seo.sitemap_urls("file:///etc/passwd")), "only http(s) sitemaps")

    slept: list[float] = []
    now = [100.0]
    limiter = seo.RateLimiter(
        60, clock=lambda: now[0], sleep=lambda s: (slept.append(s), now.__setitem__(0, now[0] + s))
    )
    for _ in range(3):
        limiter.wait()
    check(slept == [1.0, 1.0], f"rate limiter: {slept}")


def check_errors() -> None:
    def error(name: str, module: str, **attrs) -> Exception:
        made = type(name, (Exception,), {"__module__": module})("text")
        made.__dict__.update(attrs)
        return made

    check("auth" in seo.explain(error("RefreshError", "google.auth.exceptions")), "revoked token")
    resp = type("Resp", (), {"status": 403})()
    disabled = error("HttpError", "googleapiclient.errors", resp=resp, reason="API has not been used in project 1")
    check("увімкніть" in seo.explain(disabled), "API is not enabled")
    denied = error("HttpError", "googleapiclient.errors", resp=resp, reason="User does not have sufficient permission")
    check("права" in seo.explain(denied), "no access")
    check("requirements.txt" in seo.explain(ModuleNotFoundError("no", name="googleapiclient")), "no library")
    check(seo.explain(OSError("offline")) is not None, "network")
    check(seo.explain(KeyError("bug")) is None, "a bug keeps its traceback")


def check_commands(folder: Path) -> None:
    """The real script, as a person runs it on a fresh clone."""
    env = {
        **os.environ,
        "SEO_TOKEN": str(folder / "none" / "token.json"),
        "SEO_CLIENT": str(folder / "none" / "client.json"),
        "SEO_SITES": str(folder / "none" / "sites.txt"),
        "SEO_DATA": str(folder / "none" / "data"),
    }
    commands = {
        ("auth",): "OAuth-клієнта",
        ("sites",): "Немає токена",
        ("export",): "Немає токена",
        ("inspect",): "sites.example.txt",
        ("inspect", "https://example.com/"): "Немає токена",
        ("sitemaps",): "Немає токена",
        ("pagespeed",): "sites.example.txt",
        ("lab",): "sites.example.txt",
        ("ga4", "properties"): "Немає токена",
        ("ga4", "report"): "sites.example.txt",
        ("ga4", "report", "--host", "example.com"): "Немає токена",
        ("ga4", "key-events", "list", "--property", "1"): "Немає токена",
    }

    def run(argv) -> tuple[int, str]:
        command = [sys.executable, str(TOOL / "seo.py"), *argv]
        done = subprocess.run(command, capture_output=True, env=env, timeout=60)
        return done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace")

    for argv, hint in commands.items():
        code, text = run(argv)
        check(code == 1 and hint in text and "Traceback" not in text, f"{' '.join(argv)}: {code} {text[-300:]}")

    token = folder / "token.json"
    env["SEO_TOKEN"] = str(token)
    for text_of_token, hint in (("not json", "не JSON"), ('{"a": 1}', "refresh_token")):
        token.write_text(text_of_token, encoding="utf-8")
        code, text = run(["sites"])
        check(code == 1 and hint in text and "Traceback" not in text, f"broken token: {text[-300:]}")
    token.write_text(json.dumps({"refresh_token": "made-up", "scopes": [seo.SCOPE_GSC]}), encoding="utf-8")
    code, text = run(["ga4", "properties"])
    check(code == 1 and "analytics.readonly" in text and "Traceback" not in text, f"a scope not granted: {text[-300:]}")
    env["SEO_CLIENT"] = str(token)
    code, text = run(["auth"])
    check(code == 1 and "Desktop app" in text and "Traceback" not in text, f"wrong kind of client: {text[-300:]}")


def check_ignored() -> None:
    names = ["sites.txt", "client.json", "client_secret_1.json", "token.json", ".env"]
    command = ["git", "-C", str(ROOT), "check-ignore", "--no-index", *(f"dev/tools/seo/{n}" for n in names)]
    found = subprocess.run(command, capture_output=True, text=True).stdout.split()
    check(len(found) == len(names), f"not ignored by git: {found}")
    for name in ("sites.example.txt", ".env.example"):
        proc = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "--no-index", f"dev/tools/seo/{name}"])
        check(proc.returncode == 1, f"{name} must be committed")
    example = (TOOL / "sites.example.txt").read_text(encoding="utf-8")
    listed = [row for row in (line.split("#")[0].strip() for line in example.splitlines()) if row]
    check(listed == ["example.com"], f"the example lists only example.com: {listed}")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    os.environ.pop("PSI_KEY", None)
    check_properties()
    check_read_only()
    check_errors()
    check_ignored()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        check_commands(folder)
        seo.DATA, seo.SITES, seo.ENV_FILE = folder / "data", folder / "sites.txt", folder / "no.env"
        check_search_console(seo.DATA)
        check_ga4(seo.DATA)
        check_speed(seo.DATA)
    for problem in errors:
        print(f"FAIL {problem}")
    print(f"{'FAIL' if errors else 'OK'}: dev/tools/seo/seo.py without the network")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
