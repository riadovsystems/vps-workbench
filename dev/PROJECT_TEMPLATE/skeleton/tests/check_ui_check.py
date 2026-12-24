"""Перевірка `dev/tools/ui_check.py` на локальному сервері з двома сторінками.

Сторінка з навмисними дефектами кожного типу дає всі типи в JSON (з потрібним селектором), чиста — один рядок
`OK` і код 0; за замовчуванням не пишеться жодного PNG; `--crop` і `--defect-crops` пишуть рівно стільки кропів,
скільки просили; невідома сторінка в `--pages` — код 2; ширини без `widths` у конфігу беруться з профілю.
Збій стенду (сервер обриває з'єднання на ресурсі) — повтор комбінації, а не `console-error`; стабільний збій — `errors`.

Без Playwright і Chromium перевірка друкує SKIP і не падає: у проєктах без вебінтерфейсу їх немає.

Запуск: python tests/check_ui_check.py
"""

# ruff: noqa: S603  # тест запускає скрипт ui_check тим самим інтерпретатором

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "dev" / "tools" / "ui_check.py"
TYPES = (
    "h-scroll",
    "off-screen",
    "parent-overflow",
    "text-clipped",
    "overlap",
    "text-overlap",
    "blank-page",
    "head-align",
    "small-target",
    "spacing-token",
    "contrast",
    "untranslated",
    "console-error",
    "broken-image",
    "word-split",
    "label-wrap",
    "column-overflow",
    "double-divider",
    "card-padding",
    "collapsed-box",
    "loose-text",
    "rule",
)

HEAD = """<!doctype html><html lang="en"><head><meta charset="utf-8"><link rel="icon" href="data:,">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root { --space-1: 8px; --space-2: 16px; }
* { margin: 0; padding: 0; box-sizing: border-box; }
body { font: 16px/1.5 sans-serif; color: #111; background: #fff; }
.row { display: flex; gap: var(--space-1); }
.big { width: 48px; height: 48px; }
</style></head><body>
"""
DEFECTS = (
    HEAD
    + """
<div id="wide" style="width: 600px; height: 20px; background: #eee"></div>
<div id="box" style="width: 200px; height: 40px"><div id="tall" style="height: 80px"></div></div>
<p id="clip" style="width: 100px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">
This text is much longer than one hundred pixels</p>
<div class="row"><button id="a" class="big">A</button>
<button id="b" class="big" style="margin-left: -30px">B</button></div>
<button id="tiny" style="width: 20px; height: 20px">x</button>
<div id="odd" style="padding: 13px">odd</div>
<p id="pale" style="color: #bbb">pale text</p>
<p id="key">nav.home_title</p>
<p id="cyr">Привіт</p>
<p id="data" translate="no">Дані користувача</p>
<p translate="no"><span id="data-title" title="Власне ім'я">Name</span></p>
<img id="broken" src="/missing.png" width="50" height="50" alt="broken">
<div style="width: 44px"><b id="split" style="overflow-wrap: anywhere">Ownership</b></div>
<button id="wrapbtn" style="width: 48px; min-height: 48px">Save all</button>
<div id="flat" style="border: 1px solid #888; width: 200px; height: 10px"></div>
<div id="flat2" style="border: 1px solid #888; width: 200px; height: 10px"></div>
<span id="dot" class="adm-dot" style="display: inline-block; width: 8px; height: 8px; background: #808"></span>
<a id="priv" href="/private/1/" style="display: inline-block; padding: var(--space-2)">private</a>
<div id="pad" style="display: flex; justify-content: space-between; width: 300px; border: 1px solid #888;
  border-radius: 8px; padding: var(--space-1) 40px var(--space-1) var(--space-1)"><span>Name</span>
  <button class="big">X</button></div>
<div style="position: relative; width: 300px; height: 48px"><b id="code">execution_latency_seconds</b>
  <span id="state" style="position: absolute; left: 150px; top: 0">Confirmed</span></div>
<div style="position: relative; width: 200px; height: 48px"><b id="between" style="position: absolute; top: 12px">Petro
</b><p style="position: absolute; top: 0; line-height: 19px; font-size: 14px">Access of the owner is over, write to
us</p></div>
<a id="spill" href="#spill" style="display: flex; align-items: center; width: 120px; height: 48px; background: #ddd;
  white-space: nowrap; margin-left: 32px">Add a delivery check setting</a>
<a id="tight" href="#tight" style="display: flex; align-items: center; width: 120px; height: 48px; background: #ddd;
  padding: 0 var(--space-2); white-space: nowrap; margin-left: 32px">Add new setting</a>
<a href="#glyph" style="display: inline-flex; justify-content: center; align-items: center; width: 100px; height: 48px;
  background: #ddd; margin-left: 32px"><i id="glyph" style="flex: none; width: 140px; height: 8px"></i></a>
<div id="tabs" style="display: flex; gap: var(--space-2); width: 200px; overflow-x: auto; scrollbar-width: none">
  <a href="#t1" class="big" style="flex: none; width: auto">Accounts</a>
  <a id="cuttab" href="#t2" class="big" style="flex: none; width: auto">Quotas and access terms</a></div>
<h2 style="width: 110px; font-size: 16px"><span id="shy">Multi&shy;functional&shy;ness</span></h2>
<p style="width: 60px"><b id="shyname">ab&shy;cd&shy;ef&shy;gh&shy;ij&shy;kl&shy;mn&shy;op</b></p>
<pre id="json">{"status": "ok"}</pre>
<textarea id="jsonfield" style="width: 200px; height: 48px">[]</textarea>
<p class="skip-rule">{"skipped": 1}</p>
<main style="width: 360px">
  <div style="display: flex; justify-content: space-between"><h1 style="font-size: 24px">Change user</h1>
  <button id="headbtn" class="big">Go</button></div>
  <p>Lead text</p>
  <p id="meta">created today, owner admin</p>
  <div style="max-width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2)">
    <div style="border-bottom: 1px solid #888">Last row</div>
    <div id="pager" style="border-top: 1px solid #888; margin-top: var(--space-2)">Shown 1-9 of 9</div>
    <div style="position: sticky; top: 0; border-bottom: 1px solid #888">Pinned bar</div>
    <div id="under" style="border-top: 1px solid #888; margin-top: var(--space-2)">Row under the pinned bar</div>
  </div>
</main>
<script>console.error("boom")</script>
</body></html>
"""
)
CLEAN = (
    HEAD
    + """
<a href="#x" style="display: inline-block; padding: var(--space-2)">Link</a>
<a class="skip" href="#main" style="position: absolute; left: -9999px">Skip to content</a>
<h1 style="font-size: 24px; margin-bottom: var(--space-2)">Title</h1>
<p style="padding: var(--space-1)">Clean text</p>
<div style="width: 40px">
<span class="material-symbols-outlined" style="overflow-wrap: anywhere">notifications</span></div>
<textarea style="width: 200px; height: 48px">Hello {{first_name}}</textarea>
<label style="display: block; width: 120px">From <input style="width: 110px; height: 44px" value="11.12.2026"></label>
<p style="width: 150px">Read <a href="#1">the first long link text</a> and <a href="#2">the second link</a> here.</p>
<div class="row"><button class="big">A</button><button class="big">B</button></div>
<div style="position: fixed; top: 0; left: 0"><button class="big">OK</button></div>
<div id="centered" style="position: fixed; inset: 0; margin: auto; width: 120px; height: 90px"></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2)">
  <div style="display: flex; gap: var(--space-1)"><span aria-hidden="true" style="display: inline-block; width: 24px;
  height: 24px; background: #ccc"></span><b>Head</b></div><p style="margin-left: 12px">Body under the head</p></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px">
  <a href="#y" style="display: block; padding: var(--space-2)"><span>Open the group</span></a>
  <p style="padding: 0 var(--space-2) var(--space-2)">Body text of the group</p></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2)">
  <div style="display: inline-flex; border: 1px solid #888; padding: var(--space-1)"><a href="#s1"
  style="display: inline-flex; align-items: center; min-height: 44px; padding: 0 var(--space-2)">All</a><a href="#s2"
  style="display: inline-flex; align-items: center; min-height: 44px; padding: 0 var(--space-2)">Mine</a></div>
  <p>Rows under the segment</p></div>
<p style="width: 60px">ab&shy;cd&shy;ef&shy;gh&shy;ij&shy;kl&shy;mn is one of six more words here</p>
<h2 style="width: 300px; font-size: 16px">Multi&shy;functional</h2>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: 0 var(--space-2); display: flex">
  <input type="checkbox" aria-label="Row" style="appearance: none; box-sizing: content-box; width: 16px; height: 16px;
  border: 14px solid transparent; background: #ccc; background-clip: padding-box; margin-left: -14px"><p style="padding:
  var(--space-2) 0">Row name<br>Row value</p></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: 0 var(--space-2)"><div
  style="display: flex; justify-content: space-between; align-items: center"><b>Row name</b><span
  class="material-symbols-outlined" tabindex="0" style="display: flex; align-items: center; justify-content: center;
  width: 44px; height: 44px; margin-right: -14px;
  font-size: 16px; overflow: hidden">m</span></div><p style="padding-bottom: var(--space-2)">Row value</p></div>
<div style="display: flex; width: 210px; border: 1px solid #888; border-radius: 8px">
  <a href="#p1" style="display: flex; align-items: center; justify-content: center; width: 50px; height: 44px;
  background: #ddd">10</a><a href="#p2" style="display: flex; align-items: center; justify-content: center; width: 50px;
  height: 44px">25</a><a href="#p3" style="display: flex; align-items: center; justify-content: center; width: 100px;
  height: 44px">100</a></div>
<div style="display: flex; height: 44px"><a href="#sort" aria-label="Sort" style="display: flex; width: 44px"><span
  class="material-symbols-outlined"
  style="display: block; font-size: 44px; line-height: 1; width: 44px">m</span></a></div>
<div style="line-height: 1; font-size: 16px"><b style="display: block">Dense line one</b><b style="display: block">Dense
line two</b></div>
<div style="display: flex; gap: var(--space-2); width: 200px; overflow-x: auto; scrollbar-width: none;
  mask-image: linear-gradient(to right, #000 80%, transparent)"><a href="#t1" class="big" style="flex: none;
  width: auto">Accounts</a><a href="#t2" class="big" style="flex: none; width: auto">Quotas and access terms</a></div>
<div style="width: 200px; overflow-x: auto"><table><tr><td style="white-space: nowrap">A wide table cell with its own
visible scrollbar</td></tr></table></div>
<span style="display: inline-flex; width: 28px; height: 28px; margin: var(--space-2)"><button aria-label="Info"
  style="flex: none; width: 44px; height: 44px; margin: -8px; border: 0; padding: 0; background: none"><svg width="24"
  height="24" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#888"/></svg></button></span>
<a href="#ok" style="display: inline-flex; align-items: center; height: 48px; padding: 0 var(--space-2);
  background: #ddd; white-space: nowrap">Add setting</a>
<div style="display: flex; align-items: center; gap: var(--space-1); width: 300px; border: 1px solid #888;
  border-radius: 8px; padding: var(--space-2)"><span aria-hidden="true" style="display: inline-block; width: 24px;
  height: 24px; background: #ccc"></span><span>Stat</span><button class="big" style="margin-left: auto">X</button></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2)">
  <div style="display: flex; justify-content: center"><button class="big" style="width: 200px">Shown</button></div>
  <div style="display: flex; justify-content: center; margin-top: var(--space-1)"><button class="big"
  style="width: 190px">Per page</button></div></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2)">
  <p style="margin: 0">Filter above the table</p>
  <table style="margin: var(--space-1) calc(-1 * var(--space-2)) 0; border-collapse: collapse"><tr><td
  style="padding: 0 var(--space-1)">Cell text</td></tr></table></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2); display: flex;
  justify-content: space-between; align-items: flex-start"><p style="margin: 0">Tile title<br>Tile hint</p><span
  style="margin: calc(-1 * var(--space-2)) calc(-1 * var(--space-2)) 0 0"><button aria-label="Info" style="width: 56px;
  height: 56px; padding: 0; border: 0; background: none"><svg width="24" height="24" viewBox="0 0 24 24"><circle
  cx="12" cy="12" r="10" fill="#888"/></svg></button><span style="position: fixed; width: 0; height: 0;
  overflow: hidden"></span></span></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2)">
  <p style="margin: 0 0 var(--space-1)">Title</p><div data-label="State" style="display: flex"><span
  style="flex: 0 0 45%">State</span><span style="display: inline-block; background: #eee; border-radius: 8px;
  padding: 0 var(--space-1)">Pending</span></div></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2)">
  <p style="margin: 0">Waiting for a free account: 8 <span><button aria-label="Info" style="width: 44px;
  height: 44px; padding: 0; border: 0; background: none; vertical-align: middle"><svg width="24" height="24"
  viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#888"/></svg></button></span></p></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2); display: grid;
  grid-template-columns: 2fr 1fr"><p style="margin: 0">Owner name</p><div data-label="State"><span
  style="display: inline-block; background: #eee; border-radius: 8px; padding: 0 var(--space-1)">Draft</span></div>
  <p style="margin: 0">Limit 50</p></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2); display: grid;
  gap: var(--space-1)"><p style="margin: 0">QR heading</p><div style="justify-self: center; width: 250px;
  height: 60px; border: 1px solid #888"></div><p style="margin: 0">Text under the code</p></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2)">
  <p style="margin: 0">Key heading</p><div style="margin: var(--space-1) auto 0; width: 250px; height: 60px;
  background: #eee; border-radius: 8px"></div></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2)">
  <p style="margin: 0 0 var(--space-1)">Check</p><div style="display: flex; align-items: center; gap: var(--space-1)">
  <span style="display: inline-block; background: #eee; border-radius: 8px; padding: 0 var(--space-1)">Live</span>
  <span style="position: relative; display: inline-block; width: 24px; height: 24px"><button aria-label="Info"
  style="position: absolute; top: -10px; left: -10px; width: 44px; height: 44px; padding: 0; border: 0;
  background: none; display: grid; place-items: center"><svg width="24" height="24" viewBox="0 0 24 24"><circle
  cx="12" cy="12" r="10" fill="#888"/></svg></button></span></div></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2)">
  <p style="margin: 0">Run of the task</p><p style="margin: 0 0 0 auto; width: 260px; text-align: right">action
  failed, see the account journal for details</p></div>
<div style="width: 300px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2)">
  <a href="#acc" style="display: flex; align-items: center; gap: var(--space-1); width: 200px; min-height: 44px"><span
  aria-hidden="true" style="display: flex; align-items: center; justify-content: center; width: 32px; height: 32px;
  border-radius: 16px; background: #ddd; font-size: 12px">MS</span><span>max_shop</span></a>
  <span style="display: inline-block; background: #eee; border-radius: 8px; padding: 0 var(--space-1)">Works</span>
  <p style="margin: 0">Owner: Maksym</p></div>
<div style="max-width: 620px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2)">
  <h2 style="margin: 0">Period</h2>
  <form style="display: flex; flex-wrap: wrap; gap: var(--space-1); align-items: flex-end"><input
  style="width: 150px; height: 44px" aria-label="From"><input style="width: 150px; height: 44px" aria-label="To"><button
  style="width: 120px; height: 44px">Show</button></form></div>
<div style="max-width: 360px; border: 1px solid #888; border-radius: 8px; padding: var(--space-2); display: grid;
  gap: var(--space-1)">
  <p style="margin: 0; justify-self: end; background: #eee; white-space: nowrap">Sent: the order is confirmed</p>
  <p style="margin: 0; justify-self: end; background: #eee; white-space: nowrap">Sent: the order is confirmed!!</p>
</div>
<main style="width: 360px">
  <div style="display: flex; justify-content: space-between"><h1 style="font-size: 24px">Accounts</h1>
  <button class="big">Go</button></div>
  <p>Lead text right under the title</p>
  <div style="display: flex; gap: var(--space-1)"><div style="flex: 1; min-width: 0">
  <div style="display: flex; justify-content: space-between; align-items: center; border: 1px solid #888;
    border-radius: 8px; padding: var(--space-2)"><span>Name</span><button class="big">X</button></div>
  <div style="border: 1px solid #888; border-radius: 8px; padding: var(--space-2); margin-top: var(--space-2)">
    <div style="border-bottom: 1px solid #888">Row</div>
    <div style="padding-top: var(--space-1)"><span style="display: inline-block; background: #eee;
      border-radius: 8px; padding: 0 var(--space-1)">Works</span> Shown 1-9 of 9</div>
  </div>
  </div><div style="width: 120px; flex: none; border: 1px solid #888; border-radius: 8px; padding: var(--space-2)">
  Side</div></div>
</main>
<script>fetch("/api/ping").then((r) => { if (!r.ok) console.error("ping " + r.status); });</script>
</body></html>
"""
)
# Очікувані селектори дефектів; console-error — без селектора елемента.
EXPECTED = {
    "off-screen": "#wide",
    "parent-overflow": "#tall",
    "text-clipped": "#clip",
    "text-overlap": "#code",
    "overlap": "#a",
    "small-target": "#tiny",
    "spacing-token": "#odd",
    "contrast": "#pale",
    "broken-image": "#broken",
    "word-split": "#split",
    "label-wrap": "#wrapbtn",
    "column-overflow": "#headbtn",
    "double-divider": "#pager",
    "card-padding": "#pad",
    "collapsed-box": "#flat",
    "loose-text": "#meta",
}
# Другі приклади того самого типу: текст поза рамкою кнопки, на її внутрішньому відступі, значок поза `inline-flex`,
# обрізана вкладка без ознаки прокрутки, м'який дефіс у заголовку й у короткій назві.
ALSO = (
    ("parent-overflow", "#spill"),
    ("parent-overflow", "#tight"),
    ("parent-overflow", "#glyph"),
    ("text-overlap", "#between"),
    ("text-clipped", "#cuttab"),
    ("word-split", "#shy"),
    ("word-split", "#shyname"),
    ("rule", "#json"),
    ("rule", "#jsonfield"),
)
# Заголовок сторінки: `align-items: flex-end` у колонці зсуває вузький `h1` праворуч (`head`), решта — ні.
HEAD_PAGE = (
    HEAD
    + """
<main><div style="display: flex; flex-direction: column; align-items: ALIGN"><h1 style="font-size: 24px">Log</h1></div>
<p>Body text on the left edge</p></main></body></html>
"""
)

errors: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


def has_browser() -> bool:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    try:
        with sync_playwright() as pw:
            pw.chromium.launch().close()
    except Exception:  # браузер не встановлений
        return False
    return True


# Скільки разів сервер уже обірвав з'єднання на ресурсі: `flaky.css` — лише перший раз, `down.css` — завжди.
DROPS: dict[str, int] = {}
# Порядок запитів сторінок (`--jobs` з кількома мовами): мова за мовою, а не впереміш між процесами.
HITS: list[str] = []
# (User-Agent, Cookie) запитів `headok.html`: на телефонній ширині — мобільний браузер із куками `phone.cookies`.
PHONE: list[tuple[str, str]] = []


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:  # без шуму запитів у виводі перевірки
        pass

    def do_GET(self) -> None:
        # Збій стенду: з'єднання закрито без відповіді (у браузері — net::ERR_EMPTY_RESPONSE), як під перевантаженням.
        name = self.path.split("?")[0]
        if name.endswith("/lang-a.html") or name.endswith("/lang-b.html"):
            if name == "/lang-b.html":
                time.sleep(1.5)  # друга сторінка en повільна: без черги мов перший процес тим часом уже в uk
            HITS.append(name)  # момент відповіді, а не запиту
        if name == "/login/owner/":  # вхід стенду: переадресація на сторінку з іншим шляхом
            self.send_response(302)
            self.send_header("Location", "/headok.html")
            self.end_headers()
            return
        if name == "/headok.html":
            PHONE.append((self.headers.get("User-Agent", ""), self.headers.get("Cookie", "")))
        if name == "/down.css" or (name == "/flaky.css" and not DROPS.get(name)):
            DROPS[name] = DROPS.get(name, 0) + 1
            self.close_connection = True
            return
        super().do_GET()


def pngs(base: Path) -> list[Path]:
    return sorted(base.rglob("*.png"))


def main() -> int:
    if not has_browser():
        print("SKIP check_ui_check: немає Playwright чи Chromium (pip install playwright; playwright install chromium)")
        return 0
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        site = tmp / "site"
        site.mkdir()
        (site / "defects.html").write_text(DEFECTS, encoding="utf-8")
        (site / "clean.html").write_text(CLEAN, encoding="utf-8")
        (site / "flaky.css").write_text("body { margin: 0 }", encoding="utf-8")
        (site / "blank.html").write_text(HEAD + "</body></html>", encoding="utf-8")
        (site / "fragment.html").write_text("<ul><li>Nothing matched</li></ul>", encoding="utf-8")
        (site / "plain.txt").write_text("plain text", encoding="utf-8")
        (site / "head.html").write_text(HEAD_PAGE.replace("ALIGN", "flex-end"), encoding="utf-8")
        (site / "headok.html").write_text(HEAD_PAGE.replace("ALIGN", "stretch"), encoding="utf-8")
        for name in ("flaky", "down"):
            page = CLEAN.replace("</head>", f'<link rel="stylesheet" href="/{name}.css"></head>', 1)
            (site / f"{name}.html").write_text(page, encoding="utf-8")
        (site / "uk").mkdir()
        for folder in (site, site / "uk"):
            for name in ("lang-a", "lang-b"):
                (folder / f"{name}.html").write_text(CLEAN, encoding="utf-8")
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(site)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            proj = tmp / "proj"
            (proj / "dev" / "tools").mkdir(parents=True)
            (proj / "dev" / "docs").mkdir(parents=True)
            (proj / "dev" / "docs" / "WORKFLOW.md").write_text(
                "### Профіль проєкту\n\n- Ширини для перевірки UI: 390 / 1440 (телефон ≤ 639, ПК ≥ 1024)\n",
                encoding="utf-8",
            )
            config = {
                "base_url": f"http://127.0.0.1:{server.server_address[1]}",
                "pages": {
                    "defects": "{lang}/defects.html",
                    "clean": "{lang}/clean.html",
                    "flaky": "{lang}/flaky.html",
                    "down": "{lang}/down.html",
                    "blank": "{lang}/blank.html",
                    "fragment": "{lang}/fragment.html",
                    "plain": "{lang}/plain.txt",
                    "head": "{lang}/head.html",
                    "headok": "{lang}/login/owner/?next=/headok.html",
                },
                "phone": {"cookies": {"vp": "s"}},
                "languages": ["en"],
                "lang": {"path": {"en": ""}},
                "themes": ["light", "dark"],
                "theme": {"storage": "app-theme", "attribute": "data-theme"},
                "spacing": {"prefix": "--space-"},
                # чиста сторінка ходить в API, якого на статичному сервері немає: без підміни — console-error
                "mock": [{"url": "**/api/ping", "status": 200, "json": {"ok": True}}],
                "rules": [
                    {"pages": "^defects$", "absent": ".adm-dot", "why": "dot"},
                    {"pages": ["defects"], "links_not_to": "^/private/", "why": "boundary"},
                    {"pages": ".*", "text_absent": "Change user", "why": "case"},
                    {
                        "pages": "^(defects|clean)$",
                        "own_text_absent": '^\\[\\]$|\\{\\s*"[A-Z]+"\\s*:',
                        "flags": "i",
                        "fields": True,
                        "except": ".skip-rule",
                        "why": "raw json",
                    },
                ],
                "states": {"empty": "^clean$"},
                "allow": [{"id": "flat2-ok", "types": ["collapsed-box"], "selector": "^#flat2$", "why": "test"}],
            }
            (proj / "dev" / "tools" / "ui_check.json").write_text(json.dumps(config), encoding="utf-8")

            def ui(*extra: str) -> tuple[int, str]:
                cmd = [sys.executable, str(SCRIPT), "--root", str(proj), *extra]
                proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
                return proc.returncode, (proc.stdout or "") + (proc.stderr or "")

            code, out = ui("--pages", "defects")
            check(code == 1, f"сторінка з дефектами: код {code}, вивід {out[:500]}")
            try:
                report = json.loads(out)
            except ValueError:
                report = {"defects": []}
                check(False, f"вивід із дефектами — не JSON: {out[:500]}")
            warnings = report.get("warnings", [])
            check(all(w["type"] == "loose-text" for w in warnings), f"у warnings не лише попередження: {warnings[:3]}")
            check(not any(d["type"] == "loose-text" for d in report.get("defects", [])), "loose-text — не дефект")
            defects = report.get("defects", []) + warnings
            types = {d["type"] for d in defects}
            # Окремі сторінки: порожня, уривок HTML, не HTML і заголовок не на лівому краї.
            code, out = ui("--pages", "blank,fragment,plain,head", "--themes", "light")
            extra = json.loads(out)["defects"] if out.startswith("{") else []
            blank = {d["page"] for d in extra if d["type"] == "blank-page"}
            check(code == 1 and blank == {"blank", "fragment", "plain"}, f"blank-page: {blank}, {out[:400]}")
            check(
                {(d["page"], d["width"], d["selector"]) for d in extra if d["type"] == "head-align"}
                == {("head", 390, "h1")},
                f"head-align — лише зсунутий h1 і лише на телефоні: {out[:600]}",
            )
            types |= {d["type"] for d in extra}
            check(not any(d["selector"] == "p.skip-rule" for d in defects), "except правила own_text_absent")
            check(not any(d["selector"] == "#under" for d in defects), "лінія під закріпленою шапкою — не подвійна")
            check(
                types == set(TYPES), f"бракує типів: {sorted(set(TYPES) - types)}; зайві: {sorted(types - set(TYPES))}"
            )
            for d in defects:
                missing = {"type", "page", "lang", "theme", "width", "selector", "value"} - set(d)
                check(not missing, f"у записі бракує полів {missing}: {d}")
            for kind, selector in (*EXPECTED.items(), *ALSO):
                check(
                    any(d["type"] == kind and d["selector"] == selector for d in defects),
                    f"{kind}: немає запису з селектором {selector}",
                )
            untranslated = [d["value"] for d in defects if d["type"] == "untranslated"]
            check(any("nav.home_title" in v for v in untranslated), f"ключ перекладу не знайдено: {untranslated}")
            check(any("Привіт" in v for v in untranslated), f"кирилицю на en не знайдено: {untranslated}")
            rules = {d["selector"] for d in defects if d["type"] == "rule"}
            check({"#dot", "#priv"} <= rules, f"правила absent/links_not_to не спрацювали: {rules}")
            check(any(d["type"] == "rule" and "Change user" in d["value"] for d in defects), "правило text_absent")
            check(
                not any("Дані користувача" in v or "Власне" in v for v in untranslated),
                f'кирилицю в translate="no" не можна рахувати: {untranslated}',
            )
            check(
                any("boom" in d["value"] for d in defects if d["type"] == "console-error"), "console.error не знайдено"
            )
            small = {d["width"] for d in defects if d["type"] == "small-target"}
            check(small == {390}, f"small-target має бути лише на телефоні (390), а є на {small}")
            check({d["width"] for d in defects} == {390, 1440}, "ширини не взято з профілю (390 / 1440)")
            check({d["theme"] for d in defects} == {"light", "dark"}, "не всі теми пройдено")
            check(pngs(tmp) == [], f"без --crop записано PNG: {pngs(tmp)}")
            check(not any(d["selector"] == "#flat2" for d in defects), "виняток allow не спрацював (#flat2)")
            check(report.get("allowed", {}).get("flat2-ok", 0) > 0, f"лічильник allowed: {report.get('allowed')}")
            check({d.get("state") for d in defects} == {"filled"}, "стан даних не записано в запис (filled)")
            check(report.get("by_state", {}).get("filled") == report.get("count"), "by_state не збігається з count")

            code, out = ui("--pages", "clean")
            lines = out.strip().splitlines()
            check(
                code == 0 and len(lines) == 1 and lines[0].startswith("OK"),
                f"чиста сторінка: код {code}, вивід {out[:800]}",
            )
            check(pngs(tmp) == [], "чиста сторінка записала PNG")

            code, out = ui("--pages", "flaky", "--themes", "light", "--widths", "390")
            check(
                code == 0 and out.startswith("OK") and "повтор 1/" in out and DROPS.get("/flaky.css") == 1,
                f"збій стенду на ресурсі — повтор комбінації і чисто: код {code}, {out[:500]}",
            )

            code, out = ui("--pages", "down", "--themes", "light", "--widths", "390")
            try:
                down = json.JSONDecoder().raw_decode(out[out.index("{") :])[0]
            except ValueError:
                down = {}
            check(
                code == 2 and not down.get("defects") and any("стенд не віддав" in e for e in down.get("errors", [])),
                f"стабільний збій стенду — errors, а не дефекти сторінки: код {code}, {out[-600:]}",
            )

            # `--jobs` і дві мови: процеси йдуть мова за мовою (стенд із мовою в профілі ролі не перемикає сусіда).
            two = {
                **config,
                "pages": {"lang-a": "{lang}/lang-a.html", "lang-b": "{lang}/lang-b.html"},
                "languages": ["en", "uk"],
                "lang": {"path": {"en": "", "uk": "/uk"}},
                "states": {},
                "rules": [],
                "allow": [],
            }
            two_cfg = proj / "dev" / "tools" / "ui_check_langs.json"
            two_cfg.write_text(json.dumps(two), encoding="utf-8")
            HITS.clear()
            code, out = ui("--config", str(two_cfg), "--jobs", "2", "--themes", "light", "--widths", "390")
            first_uk = next((i for i, h in enumerate(HITS) if h.startswith("/uk/")), len(HITS))
            check(
                code == 0
                and out.startswith("OK")
                and len(HITS) == 4
                and all(not h.startswith("/uk/") for h in HITS[:first_uk])
                and all(h.startswith("/uk/") for h in HITS[first_uk:]),
                f"--jobs 2 з двома мовами — мова за мовою: код {code}, запити {HITS}, {out[:300]}",
            )

            PHONE.clear()
            code, out = ui("--pages", "headok", "--themes", "light")
            check(code == 0 and out.startswith("OK"), f"h1 на лівому краї — не дефект: код {code}, {out[:400]}")
            check(
                [("Mobile" in ua, "vp=s" in cookie) for ua, cookie in PHONE] == [(True, True), (False, False)],
                f"телефон (User-Agent і кука) — лише на ≤ phone_max: {PHONE}",
            )

            code, out = ui("--states", "empty")
            check(code == 0 and out.startswith("OK") and "1 стор." in out, f"--states empty: код {code}, {out[:300]}")

            code, out = ui("--pages", "nope")
            check(code == 2 and "nope" in out, f"невідома сторінка: код {code}, вивід {out}")

            code, out = ui("--pages", "clean", "--themes", "light", "--widths", "390", "--crop", "h1")
            shots = pngs(tmp)
            check(code == 0 and len(shots) == 1 and "PNG: 1" in out, f"--crop: код {code}, PNG {shots}, вивід {out}")
            for shot in shots:
                shot.unlink()

            code, out = ui("--pages", "defects", "--themes", "light", "--widths", "390", "--defect-crops", "2")
            shots = pngs(tmp)
            check(code == 1 and len(shots) == 2, f"--defect-crops 2: код {code}, PNG {shots}")
        finally:
            server.shutdown()
            server.server_close()

    if errors:
        print("FAIL check_ui_check:")
        for e in errors:
            print(f"  - {e}")
        return 1
    print("OK check_ui_check: 22 типи на сторінці з дефектами, чиста — один рядок, PNG на запит, стани й винятки")
    return 0


if __name__ == "__main__":
    sys.exit(main())
