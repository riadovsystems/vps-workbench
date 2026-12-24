"""Search Console, GA4 і швидкість сторінок ваших сайтів. Доступ до Google — лише на читання.

Як отримати доступ і перший звіт: docs/seo.uk.md (docs/seo.md).

  auth                          вхід у браузері → токен
  sites                         які ресурси Search Console бачить токен
  export [--site домен …] [--days 90]   запити, сторінки, країни, пристрої → CSV
  inspect [url …]               чи проіндексована сторінка (без адрес — головні сторінки сайтів зі списку)
  sitemaps [--site домен …]     карти сайту, які знає Google, і їхні помилки
  pagespeed [url …] [--sitemap URL]     PageSpeed Insights; ключ PSI_KEY необов'язковий
  lab [url …] [--runs 3]        замір у локальному Chromium з профілями PSI (без Google)
  ga4 properties                властивості GA4 і їхні потоки
  ga4 report [--host домен] [--days 28] [--property N]   сесії, канали, сторінки, події, країни
  ga4 key-events list (--property N | --host домен)      ключові події властивості

Без --site, --host чи адрес команда бере сайти з `sites.txt` поруч (приклад — `sites.example.txt`).

Змінні: `SEO_CLIENT` і `SEO_TOKEN` (типово `client.json` і `token.json` у `~/.config/vps-workbench/seo/`),
`SEO_SITES` (типово `sites.txt` поруч), `SEO_DATA` (типово `data/seo/` у корені репо), `PSI_KEY` (змінна або `.env`
поруч), `PSI_QPM` (запитів PageSpeed за хвилину).
"""

import argparse
import csv
import json
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCOPE_GSC = "https://www.googleapis.com/auth/webmasters.readonly"
SCOPE_GA4 = "https://www.googleapis.com/auth/analytics.readonly"
SCOPES = [SCOPE_GSC, SCOPE_GA4]  # обидва лише читають; інших інструмент не просить
CONFIG = Path.home() / ".config" / "vps-workbench" / "seo"
CLIENT = Path(os.environ.get("SEO_CLIENT") or CONFIG / "client.json")
TOKEN = Path(os.environ.get("SEO_TOKEN") or CONFIG / "token.json")
SITES = Path(os.environ.get("SEO_SITES") or HERE / "sites.txt")
DATA = Path(os.environ.get("SEO_DATA") or ROOT / "data" / "seo")
ENV_FILE = HERE / ".env"
GUIDE = "docs/seo.uk.md (docs/seo.md)"
PREFIX = "sc-domain:"
# Виміри вивантаження: поодинці й пари «яка сторінка на який запит і де».
DIMENSION_SETS = (
    ("query",),
    ("page",),
    ("country",),
    ("device",),
    ("query", "page"),
    ("query", "country"),
)
ROW_LIMIT = 25000  # максимум API на запит; далі — startRow
LAG_DAYS = 3  # дані Search Console запізнюються: кінець періоду — 3 дні тому


def shown(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


# --- список сайтів і вибір ресурсу (без мережі) ---


def load_sites() -> list[str]:
    """Домени зі списку: по одному в рядку, `#` — коментар."""
    example = HERE / "sites.example.txt"
    if not SITES.is_file():
        sys.exit(
            f"Немає списку сайтів {SITES}. Скопіюйте {shown(example)} у {shown(SITES)} і впишіть свої домени "
            "(або задайте сайт аргументом команди)."
        )
    lines = (line.split("#", 1)[0].strip() for line in SITES.read_text(encoding="utf-8-sig").splitlines())
    sites = [line for line in lines if line]
    if not sites:
        sys.exit(f"Список сайтів {SITES} порожній: впишіть домени, по одному в рядку.")
    return sites


def host_of(value: str) -> str:
    """Хост з адреси чи голого домену: `https://Blog.example.com/x` → `blog.example.com`."""
    parts = urlsplit(value if "//" in value else f"//{value}")
    return (parts.hostname or "").lower()


def home_url(site: str) -> str:
    return site if "//" in site else f"https://{site}/"


def pick_property(value: str, properties: list[str]) -> str | None:
    """Ресурс Search Console для адреси: найдовший `sc-domain:` її хоста, інакше найдовший ресурс-префікс адреси."""
    host = host_of(value)
    domains = [p for p in properties if p.startswith(PREFIX)]
    matching = [p for p in domains if host == p[len(PREFIX) :] or host.endswith("." + p[len(PREFIX) :])]
    if matching:
        return max(matching, key=len)
    url = home_url(value)
    prefixes = [p for p in properties if not p.startswith(PREFIX) and url.startswith(p)]
    if not prefixes and "//" not in value:  # голий домен: http чи https ресурсу-префікса невідомо
        prefixes = [p for p in properties if not p.startswith(PREFIX) and host_of(p) == host]
    return max(prefixes, key=len) if prefixes else None


def folder_of(prop: str) -> str:
    """Назва теки даних ресурсу."""
    name = prop.removeprefix(PREFIX).split("//", 1)[-1].strip("/")
    return "".join(c if c.isalnum() or c in ".-" else "_" for c in name)


def resolve(value: str, properties: list[str]) -> str:
    prop = pick_property(value, properties)
    if prop is None:
        have = ", ".join(properties) or "жодного: додайте акаунт, яким входили, у ресурс Search Console"
        sys.exit(f"Немає ресурсу Search Console для {value}. Токен бачить: {have}. Як дати доступ — {GUIDE}.")
    return prop


# --- запис результатів ---


def out_dir(name: str, today: date | None = None) -> Path:
    return DATA / name / (today or date.today()).isoformat()


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def write_csv(path: Path, dims: tuple[str, ...], rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow([*dims, "clicks", "impressions", "ctr", "position"])
        for r in rows:
            w.writerow([*r["keys"], r["clicks"], r["impressions"], round(r["ctr"], 4), round(r["position"], 1)])


def inspect_row(url: str, res: dict) -> dict:
    idx = res.get("indexStatusResult", {})
    return {
        "url": url,
        "verdict": idx.get("verdict"),
        "coverage": idx.get("coverageState"),
        "google_canonical": idx.get("googleCanonical"),
        "user_canonical": idx.get("userCanonical"),
        "last_crawl": idx.get("lastCrawlTime"),
        "robots": idx.get("robotsTxtState"),
        "indexing": idx.get("indexingState"),
        "fetch": idx.get("pageFetchState"),
    }


# --- доступ ---


def read_json(path: Path, what: str, fix: str) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError:
        data = None
    if not isinstance(data, dict):
        sys.exit(f"{what} {path} — не JSON. {fix}")
    return data


def saved_token() -> dict:
    """Вміст токена; без нього чи з зіпсованим — підказка, що зробити."""
    fix = "Увійдіть: `python dev/tools/seo/seo.py auth`."
    if not TOKEN.is_file():
        sys.exit(f"Немає токена {TOKEN}. {fix} Перед першим входом потрібен OAuth-клієнт — {GUIDE}.")
    data = read_json(TOKEN, "Токен", fix)
    if not data.get("refresh_token"):
        sys.exit(f"У токені {TOKEN} немає refresh_token. {fix}")
    return data


def write_private(path: Path, text: str) -> None:
    """Файл, який читає лише власник (на Windows права задає профіль користувача)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(text)
    path.chmod(0o600)


def login() -> None:
    """Вхід у браузері. Попередній токен замінюється лише після успішного входу."""
    fix = f"Створіть OAuth-клієнт типу «Desktop app», завантажте JSON і покладіть у {CLIENT} — {GUIDE}."
    if not CLIENT.is_file():
        sys.exit(f"Немає OAuth-клієнта {CLIENT}. {fix}")
    config = read_json(CLIENT, "OAuth-клієнт", fix)
    if "installed" not in config:
        sys.exit(f"{CLIENT} — клієнт не того типу. {fix}")
    from google_auth_oauthlib.flow import InstalledAppFlow

    # Знята галочка на екрані згоди — не виняток, а попередження нижче.
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"  # noqa: S105 — це не пароль
    flow = InstalledAppFlow.from_client_config(config, SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    token = json.loads(creds.to_json())
    token["scopes"] = list(creds.granted_scopes or SCOPES)  # лише те, що справді дозволено
    write_private(TOKEN, json.dumps(token))
    print(f"Токен збережено: {TOKEN}")
    for scope in SCOPES:
        if scope not in token["scopes"]:
            print(f"увага: доступ {scope} не дозволено; повторіть `auth` і позначте обидва", file=sys.stderr)


def credentials(need: str = SCOPE_GSC):
    """Токен читається без переліку scope: refresh не просить ширших прав, ніж видано."""
    granted = saved_token().get("scopes") or []
    if need not in granted:
        sys.exit(f"Токен {TOKEN} не має доступу {need}: повторіть `auth` і позначте цей доступ на екрані згоди.")
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = Credentials.from_authorized_user_file(str(TOKEN))
    if not creds.valid:
        creds.refresh(Request())
        token = json.loads(creds.to_json())
        token["scopes"] = granted
        write_private(TOKEN, json.dumps(token))
    return creds


def google_service(api: str, version: str, need: str):
    creds = credentials(need)  # перевірки токена — до імпорту клієнтської бібліотеки
    from googleapiclient.discovery import build

    return build(api, version, credentials=creds, cache_discovery=False)


def service():
    return google_service("searchconsole", "v1", SCOPE_GSC)


def ga4_service(api: str):
    """`analyticsadmin` або `analyticsdata`."""
    return google_service(api, "v1beta", SCOPE_GA4)


def list_properties(svc) -> list[str]:
    """Ресурси, дані яких токен може читати (непідтверджені пропускаються)."""
    entries = svc.sites().list().execute().get("siteEntry", [])
    return [s["siteUrl"] for s in entries if s.get("permissionLevel") != "siteUnverifiedUser"]


def chosen_properties(svc, sites: list[str] | None) -> list[str]:
    props = list_properties(svc)
    return list(dict.fromkeys(resolve(s, props) for s in sites or load_sites()))


# --- команди Search Console ---


def cmd_auth(args) -> None:
    login()
    cmd_sites(args)


def cmd_sites(_args) -> None:
    entries = service().sites().list().execute().get("siteEntry", [])
    for s in entries:
        print(f"{s['siteUrl']}\t{s['permissionLevel']}")
    if not entries:
        print(f"Акаунт не має жодного ресурсу Search Console — {GUIDE}.")


def query_all(svc, prop: str, body: dict) -> list[dict]:
    rows, start = [], 0
    while True:
        page = (
            svc.searchanalytics()
            .query(siteUrl=prop, body={**body, "rowLimit": ROW_LIMIT, "startRow": start})
            .execute()
            .get("rows", [])
        )
        rows += page
        if len(page) < ROW_LIMIT:
            return rows
        start += ROW_LIMIT


def cmd_export(args) -> None:
    svc = service()
    end = date.today() - timedelta(days=LAG_DAYS)
    begin = end - timedelta(days=args.days - 1)
    for prop in chosen_properties(svc, args.sites):
        out = out_dir(folder_of(prop))
        out.mkdir(parents=True, exist_ok=True)
        for dims in DIMENSION_SETS:
            body = {"startDate": begin.isoformat(), "endDate": end.isoformat(), "dimensions": list(dims)}
            rows = query_all(svc, prop, body)
            path = out / f"{'+'.join(dims)}.csv"
            write_csv(path, dims, rows)
            print(f"{shown(path)}\t{len(rows)} рядків")
        save_json(out / "period.json", {"start": begin.isoformat(), "end": end.isoformat(), "days": args.days})


def cmd_inspect(args) -> None:
    urls = args.urls or [home_url(s) for s in load_sites()]
    svc = service()
    props = list_properties(svc)
    by_site: dict[str, list[dict]] = {}
    for url in urls:
        prop = resolve(url, props)
        res = (
            svc.urlInspection()
            .index()
            .inspect(body={"inspectionUrl": url, "siteUrl": prop, "languageCode": "uk"})
            .execute()
            .get("inspectionResult", {})
        )
        row = inspect_row(url, res)
        by_site.setdefault(folder_of(prop), []).append({**row, "raw": res})
        mark = "" if row["google_canonical"] in (None, row["user_canonical"]) else "  ≠ canonical"
        print(f"{row['verdict']}\t{row['coverage']}\t{url}{mark}")
    for name, results in by_site.items():
        path = out_dir(name) / "inspect.json"
        save_json(path, results)
        print(f"{shown(path)}\t{len(results)} адрес")


def cmd_sitemaps(args) -> None:
    svc = service()
    for prop in chosen_properties(svc, args.sites):
        found = svc.sitemaps().list(siteUrl=prop).execute().get("sitemap", [])
        for s in found:
            content = ", ".join(f"{c.get('type')} {c.get('submitted')}" for c in s.get("contents", []))
            print(
                f"{prop}\t{s['path']}\tостанній обхід {s.get('lastDownloaded', '—')}\t"
                f"помилок {s.get('errors', 0)}, попереджень {s.get('warnings', 0)}\t{content}"
            )
        if not found:
            print(f"{prop}\tкарт сайту не подано")


# --- GA4: Admin API (властивості, потоки, ключові події) і Data API (звіт за hostName) ---

# Секції звіту: (назва, виміри, метрики, сортування за метрикою, ліміт рядків). Імена — Data API v1beta.
GA4_METRICS = ("sessions", "totalUsers", "newUsers", "keyEvents")
GA4_SECTIONS = (
    ("total", (), GA4_METRICS, "sessions", 1),
    ("channel", ("sessionDefaultChannelGroup",), GA4_METRICS, "sessions", 25),
    ("source_medium", ("sessionSourceMedium",), GA4_METRICS, "sessions", 25),
    ("landing_page", ("landingPage",), GA4_METRICS, "sessions", 50),
    ("key_events", ("eventName",), ("keyEvents",), "keyEvents", 50),
    ("country", ("country",), GA4_METRICS, "sessions", 50),
)


def ga4_stream_rows(summaries: list[dict], streams: dict[str, list[dict]]) -> list[dict]:
    """Плоский список «властивість → потік»: property, name, stream (measurementId, defaultUri)."""
    rows = []
    for acc in summaries:
        for ps in acc.get("propertySummaries", []):
            found = streams.get(ps["property"], [])
            for s in found or [{}]:
                web = s.get("webStreamData", {})
                rows.append(
                    {
                        "property": ps["property"],
                        "name": ps.get("displayName", ""),
                        "stream": s.get("displayName", ""),
                        "measurement_id": web.get("measurementId", ""),
                        "uri": web.get("defaultUri", ""),
                    }
                )
    return rows


def bare_host(value: str) -> str:
    return host_of(value).removeprefix("www.")


def pick_ga4_property(site: str, rows: list[dict]) -> dict | None:
    """Потік для сайту: той самий домен (`www.` не рахується), інакше найдовший домен-предок."""
    host = bare_host(site)
    streams = [r for r in rows if r["uri"]]
    for r in streams:
        if bare_host(r["uri"]) == host:
            return r
    parents = [r for r in streams if host.endswith("." + bare_host(r["uri"]))]
    return max(parents, key=lambda r: len(bare_host(r["uri"]))) if parents else None


def ga4_body(host: str, begin: date, end: date, dims, metrics, order: str, limit: int) -> dict:
    """Тіло `properties.runReport`: період, виміри, метрики, фільтр hostName (домен із `www.` і без)."""
    bare = host.removeprefix("www.")
    return {
        "dateRanges": [{"startDate": begin.isoformat(), "endDate": end.isoformat()}],
        "dimensions": [{"name": d} for d in dims],
        "metrics": [{"name": m} for m in metrics],
        "dimensionFilter": {"filter": {"fieldName": "hostName", "inListFilter": {"values": [bare, f"www.{bare}"]}}},
        "orderBys": [{"metric": {"metricName": order}, "desc": True}],
        "limit": str(limit),
    }


def ga4_parse(resp: dict) -> list[dict]:
    """Відповідь runReport → список {вимір: значення, метрика: число}; рядки з усіма нулями відкидаються."""
    dims = [h["name"] for h in resp.get("dimensionHeaders", [])]
    mets = [h["name"] for h in resp.get("metricHeaders", [])]
    out = []
    for row in resp.get("rows", []):
        item = {n: v["value"] for n, v in zip(dims, row.get("dimensionValues", []), strict=False)}
        for n, v in zip(mets, row.get("metricValues", []), strict=False):
            num = float(v["value"])
            item[n] = int(num) if num == int(num) else round(num, 2)
        if any(item[m] for m in mets):
            out.append(item)
    return out


def paged(request, key: str, **kwargs) -> list[dict]:
    out, token = [], None
    while True:
        r = request(**kwargs, pageSize=200, **({"pageToken": token} if token else {})).execute()
        out += r.get(key, [])
        token = r.get("nextPageToken")
        if not token:
            return out


def ga4_rows(admin) -> list[dict]:
    summaries = paged(admin.accountSummaries().list, "accountSummaries")
    streams = {}
    for acc in summaries:
        for ps in acc.get("propertySummaries", []):
            streams[ps["property"]] = paged(admin.properties().dataStreams().list, "dataStreams", parent=ps["property"])
    rows = ga4_stream_rows(summaries, streams)
    if not rows:
        sys.exit(f"Акаунт токена не бачить жодної властивості GA4: дайте йому роль Viewer — {GUIDE}.")
    return rows


def ga4_target(rows: list[dict] | None, host: str, property_arg: str | None) -> tuple[str, str]:
    """Властивість GA4: з `--property` або за потоком хоста; повертає (id, примітка)."""
    if property_arg:
        return f"properties/{property_arg.removeprefix('properties/')}", "задано --property"
    row = pick_ga4_property(host, rows)
    if row is None:
        sys.exit(f"Немає потоку GA4 для {host}: див. `ga4 properties` або задайте --property.")
    return row["property"], f"потік {row['measurement_id']} {row['uri']}"


def cmd_ga4_properties(_args) -> None:
    for r in ga4_rows(ga4_service("analyticsadmin")):
        print("\t".join((r["property"], r["name"], r["stream"], r["measurement_id"], r["uri"])))


def cmd_ga4_key_events(args) -> None:
    admin = ga4_service("analyticsadmin")
    host = host_of(args.host) if args.host else ""
    prop, note = ga4_target(None if args.property else ga4_rows(admin), host, args.property)
    events = paged(admin.properties().keyEvents().list, "keyEvents", parent=prop)
    print(f"# {host or args.property}: {prop} ({note})")
    for e in events:
        print(f"{e['eventName']}\t{e.get('countingMethod', '')}\t{e.get('createTime', '')}")
    if not events:
        print("(ключових подій немає)")


def cmd_ga4_report(args) -> None:
    if args.property and not args.host:
        sys.exit("ga4 report: разом із --property задайте --host (звіт фільтрується за доменом).")
    hosts = [host_of(h) for h in ([args.host] if args.host else load_sites())]
    rows = None if args.property else ga4_rows(ga4_service("analyticsadmin"))
    data = ga4_service("analyticsdata")
    end = date.today()
    begin = end - timedelta(days=args.days - 1)
    for host in hosts:
        prop, note = ga4_target(rows, host, args.property)
        print(f"# {host}: {prop} ({note}), {begin} — {end}")
        result = {"host": host, "property": prop, "start": begin.isoformat(), "end": end.isoformat()}
        for name, dims, mets, order, limit in GA4_SECTIONS:
            body = ga4_body(host, begin, end, dims, mets, order, limit)
            found = ga4_parse(data.properties().runReport(property=prop, body=body).execute())
            result[name] = found
            print(f"\n## {name}")
            for r in found:
                print("\t".join(str(v) for v in r.values()))
            if not found:
                print("(порожньо)")
        path = out_dir(host) / "ga4.json"
        save_json(path, result)
        print(f"\n{shown(path)}")


# --- швидкість: PageSpeed Insights API і локальний замір (Playwright) ---

PSI_URL = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
# Профілі як у Lighthouse: телефон — 4× сповільнений CPU, 150 мс RTT, 1,6 Мбіт/с; ПК — 40 мс RTT, 10 Мбіт/с.
LAB_PROFILES = {
    "mobile": {"viewport": (412, 823), "mobile": True, "cpu": 4, "latency": 150, "down": 1.6e6, "up": 7.5e5},
    "desktop": {"viewport": (1350, 940), "mobile": False, "cpu": 1, "latency": 40, "down": 1e7, "up": 1e7},
}
LAB_JS = """
window.__lcp = 0; window.__cls = 0;
new PerformanceObserver(l => { for (const e of l.getEntries()) window.__lcp = e.startTime; })
  .observe({type: 'largest-contentful-paint', buffered: true});
new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls += e.value; })
  .observe({type: 'layout-shift', buffered: true});
"""
LAB_READ = """() => {
  const n = performance.getEntriesByType('navigation')[0];
  const fcp = performance.getEntriesByName('first-contentful-paint')[0];
  const res = performance.getEntriesByType('resource');
  return {ttfb: n.responseStart, fcp: fcp ? fcp.startTime : null, lcp: window.__lcp, cls: window.__cls,
          load: n.loadEventEnd, requests: res.length + 1,
          kb: Math.round((n.transferSize + res.reduce((s, r) => s + r.transferSize, 0)) / 1024)};
}"""
PSI_ATTEMPTS, PSI_BACKOFF = 5, 30  # спроб на замір; пауза перед n-ю повторною — n × 30 с
PSI_QPM = 50  # запитів за хвилину на всі потоки; із запасом до квоти «Queries per minute» проєкту


def psi_key(env_file: Path | None = None) -> str | None:
    """`PSI_KEY` зі змінної середовища, інакше з `.env` поруч."""
    if key := os.environ.get("PSI_KEY"):
        return key
    env_file = env_file or ENV_FILE
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.partition("=")
            if sep and name.strip() == "PSI_KEY":
                return value.strip().strip("'\"") or None
    return None


class RateLimiter:
    """Не частіше `per_minute` викликів `wait()` за хвилину на всі потоки: кожен бере наступний вільний слот."""

    def __init__(self, per_minute: float, clock=time.monotonic, sleep=time.sleep) -> None:
        import threading

        self.interval = 60 / per_minute
        self.clock, self.sleep = clock, sleep
        self.next = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            now = self.clock()
            slot = max(now, self.next)
            self.next = slot + self.interval
        if slot > now:
            self.sleep(slot - now)


PSI_METRICS = (
    ("fcp", "first-contentful-paint"),
    ("lcp", "largest-contentful-paint"),
    ("tbt", "total-blocking-time"),
    ("cls", "cumulative-layout-shift"),
    ("si", "speed-index"),
)


def sitemap_urls(sitemap: str) -> list[str]:
    """Усі `<loc>` карти сайту (індекс карт розкривається), без повторів, у порядку появи."""
    import re
    from html import unescape
    from urllib.request import Request, urlopen

    if not sitemap.startswith(("https://", "http://")):
        sys.exit(f"--sitemap: потрібна адреса http(s), а не {sitemap}")
    req = Request(sitemap, headers={"User-Agent": "vps-workbench-seo"})  # noqa: S310 — схему перевірено
    with urlopen(req, timeout=60) as r:  # noqa: S310
        xml = r.read().decode("utf-8")
    locs = [unescape(u.strip()) for u in re.findall(r"<loc>([^<]+)</loc>", xml)]
    if "<sitemapindex" in xml:
        return list(dict.fromkeys(u for sm in locs for u in sitemap_urls(sm)))
    return list(dict.fromkeys(locs))


def psi_row(url: str, strategy: str, data: dict) -> dict:
    """Рядок результату PSI: оцінка, метрики, польові дані й до трьох найвагоміших порад (економія, мс)."""
    lh, au = data["lighthouseResult"], data["lighthouseResult"]["audits"]
    tips = sorted(
        (
            (a.get("metricSavings", {}).get("LCP", 0) or a.get("details", {}).get("overallSavingsMs", 0) or 0, k)
            for k, a in au.items()
            if a.get("score") is not None
            and a["score"] < 0.9
            and a.get("scoreDisplayMode") in ("metricSavings", "numeric")
        ),
        reverse=True,
    )
    return {
        "url": url,
        "strategy": strategy,
        "score": round(lh["categories"]["performance"]["score"] * 100),
        **{k: au[a].get("displayValue") for k, a in PSI_METRICS},
        "lcp_ms": round(au["largest-contentful-paint"].get("numericValue", 0)),
        "field": data.get("loadingExperience", {}).get("overall_category"),
        "tips": [k for ms, k in tips[:3] if ms],
    }


def speed_file(name: str) -> Path:
    return DATA / "_speed" / date.today().isoformat() / f"{name}.json"


def cmd_pagespeed(args) -> None:
    """PSI API. Паралельні запити (`--workers`), але не більше `--qpm` за хвилину; збій однієї сторінки
    записується як `error` і не зупиняє решту."""
    from concurrent.futures import ThreadPoolExecutor
    from urllib.error import HTTPError, URLError
    from urllib.parse import urlencode
    from urllib.request import urlopen

    urls = [*args.urls, *(u for sm in args.sitemap or [] for u in sitemap_urls(sm))]
    if not args.urls and not args.sitemap:
        urls = [home_url(s) for s in load_sites()]
    urls = list(dict.fromkeys(urls))
    if not urls:
        sys.exit("pagespeed: у карті сайту немає жодної адреси.")
    key = psi_key()
    no_key = f"Ключ PSI_KEY (необов'язковий) знімає спільну квоту — {GUIDE}."
    if not key and len(urls) > 1:
        print(f"увага: без PSI_KEY спільна квота швидко дає 429. {no_key}", file=sys.stderr)
    qpm = args.qpm or float(os.environ.get("PSI_QPM") or PSI_QPM)
    limiter = RateLimiter(qpm)
    jobs = [(u, s) for u in urls for s in ("mobile", "desktop")]
    print(f"{len(jobs)} замірів, ≤ {qpm:g} запитів/хв", file=sys.stderr)

    def one(job: tuple[str, str]) -> dict:
        url, strategy = job
        q = {"url": url, "strategy": strategy, "category": "PERFORMANCE", **({"key": key} if key else {})}
        row = {"url": url, "strategy": strategy, "error": None}
        for attempt in range(PSI_ATTEMPTS):  # 429, 5xx і обриви — повтор із паузою; інші 4xx — ні
            if attempt:
                time.sleep(PSI_BACKOFF * attempt)
            limiter.wait()
            try:
                with urlopen(f"{PSI_URL}?{urlencode(q)}", timeout=180) as r:  # noqa: S310 — https, адреса стала
                    row = psi_row(url, strategy, json.load(r))
                break
            except HTTPError as e:
                msg = e.read().decode("utf-8", "replace")
                row["error"] = (
                    f"PSI {e.code}: {json.loads(msg).get('error', {}).get('message', '')[:160]}"
                    if msg.startswith("{")
                    else f"PSI {e.code}"
                )
                if e.code < 500 and e.code != 429:
                    break
            except (URLError, TimeoutError, KeyError, ValueError) as e:
                row["error"] = f"{type(e).__name__}: {e}"
        print("\t".join(str(v) for v in row.values()), flush=True)
        return row

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        results = list(pool.map(one, jobs))
    path = speed_file(args.out or "pagespeed")
    save_json(path, results)
    failed = sum(1 for r in results if "error" in r)
    print(f"записано {len(results)} замірів ({failed} помилок) у {shown(path)}", file=sys.stderr)
    if failed == len(results):
        sys.exit("pagespeed: жоден замір не вдався." + ("" if key else f" {no_key}"))


def cmd_lab(args) -> None:
    """Замір у Chromium (Playwright) з профілями PSI: медіана з `--runs` завантажень без кешу."""
    from statistics import median

    urls = args.urls or [home_url(s) for s in load_sites()]
    from playwright.sync_api import sync_playwright

    results = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for url in urls:
            for name, prof in LAB_PROFILES.items():
                runs = []
                for _ in range(args.runs):
                    w, h = prof["viewport"]
                    ctx = browser.new_context(viewport={"width": w, "height": h}, is_mobile=prof["mobile"])
                    page = ctx.new_page()
                    page.add_init_script(LAB_JS)
                    cdp = ctx.new_cdp_session(page)
                    cdp.send("Network.enable")
                    cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})
                    cdp.send(
                        "Network.emulateNetworkConditions",
                        {
                            "offline": False,
                            "latency": prof["latency"],
                            "downloadThroughput": prof["down"] / 8,
                            "uploadThroughput": prof["up"] / 8,
                        },
                    )
                    cdp.send("Emulation.setCPUThrottlingRate", {"rate": prof["cpu"]})
                    page.goto(url, wait_until="load", timeout=120000)
                    page.wait_for_timeout(2500)  # LCP і зсуви після load
                    runs.append(page.evaluate(LAB_READ))
                    ctx.close()
                row = {"url": url, "profile": name, "runs": len(runs)}
                for k in ("ttfb", "fcp", "lcp", "load", "cls", "requests", "kb"):
                    vals = [r[k] for r in runs if r[k] is not None]
                    v = median(vals) if vals else None
                    row[k] = round(v, 3) if k == "cls" and v is not None else (round(v) if v is not None else None)
                results.append(row)
                print("\t".join(f"{k}={v}" for k, v in row.items()))
        browser.close()
    save_json(speed_file("lab"), results)


# --- запуск ---


def explain(error: Exception) -> str | None:
    """Підказка замість трасування для збоїв поза кодом: бібліотеки, доступ, мережа. Інше — None."""
    name, module = type(error).__name__, type(error).__module__
    if isinstance(error, ModuleNotFoundError) and (error.name or "").startswith(("google", "playwright")):
        return f"Немає бібліотеки {error.name}: `python -m pip install -r dev/tools/seo/requirements.txt` — {GUIDE}."
    if name == "RefreshError":
        return (
            f"Google не прийняв токен {TOKEN} (відкликаний чи прострочений): повторіть `auth`. Якщо це стається "
            f"щотижня, застосунок лишився в стані Testing — {GUIDE}. ({error})"
        )
    if name == "HttpError":
        status = getattr(getattr(error, "resp", None), "status", None)
        reason = getattr(error, "reason", None) or str(error)
        if status == 401:
            return f"Google відхилив доступ (401): повторіть `auth`. {reason}"
        if status == 403 and ("has not been used" in reason or "is disabled" in reason):
            return f"API не ввімкнено в проєкті Google Cloud (403): увімкніть його — {GUIDE}. {reason}"
        if status == 403:
            return f"Акаунт токена не має доступу (403): перевірте права в Search Console чи GA4 — {GUIDE}. {reason}"
        return f"Google API {status}: {reason}"
    if module.startswith("playwright") and "Executable doesn't exist" in str(error):
        return "Немає браузера: `python -m playwright install chromium`."
    if module.startswith(("google", "oauthlib", "httplib2", "playwright")) or isinstance(error, OSError):
        return f"{name}: {error}"
    return None


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="seo.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth", help="вхід у браузері").set_defaults(fn=cmd_auth)
    sub.add_parser("sites", help="ресурси Search Console").set_defaults(fn=cmd_sites)
    p = sub.add_parser("export", help="запити й сторінки у CSV")
    p.add_argument(
        "--site", dest="sites", action="append", help="домен чи адреса; можна кілька; без нього — зі списку сайтів"
    )
    p.add_argument("--days", type=int, default=90)
    p.set_defaults(fn=cmd_export)
    p = sub.add_parser("inspect", help="чи проіндексована сторінка")
    p.add_argument("urls", nargs="*")
    p.set_defaults(fn=cmd_inspect)
    p = sub.add_parser("sitemaps", help="карти сайту")
    p.add_argument("--site", dest="sites", action="append")
    p.set_defaults(fn=cmd_sitemaps)
    p = sub.add_parser("pagespeed", help="PageSpeed Insights")
    p.add_argument("urls", nargs="*")
    p.add_argument("--sitemap", action="append", help="адреса sitemap.xml; усі її сторінки (можна кілька разів)")
    p.add_argument("--workers", type=int, default=4, help="паралельних запитів до PSI")
    p.add_argument("--qpm", type=float, help=f"стеля запитів за хвилину (типово PSI_QPM або {PSI_QPM})")
    p.add_argument("--out", help="ім'я файла в _speed/<дата>/ без .json (типово pagespeed)")
    p.set_defaults(fn=cmd_pagespeed)
    p = sub.add_parser("lab", help="замір у локальному Chromium")
    p.add_argument("urls", nargs="*")
    p.add_argument("--runs", type=int, default=3)
    p.set_defaults(fn=cmd_lab)
    ga = sub.add_parser("ga4", help="Google Analytics 4").add_subparsers(dest="ga4_cmd", required=True)
    ga.add_parser("properties").set_defaults(fn=cmd_ga4_properties)
    p = ga.add_parser("report")
    p.add_argument("--host", help="домен чи адреса; без нього — усі сайти зі списку")
    p.add_argument("--days", type=int, default=28)
    p.add_argument("--property", help="номер властивості GA4 (без нього — за потоком домену)")
    p.set_defaults(fn=cmd_ga4_report)
    ke = ga.add_parser("key-events").add_subparsers(dest="ke_cmd", required=True)
    p = ke.add_parser("list")
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--property", help="номер властивості GA4")
    target.add_argument("--host", help="домен чи адреса: властивість за потоком")
    p.set_defaults(fn=cmd_ga4_key_events)
    return ap


def main(argv: list[str] | None = None) -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as error:
        hint = explain(error)
        if hint is None:
            raise
        sys.exit(hint)


if __name__ == "__main__":
    main()
