"""Перевірка UI без картинок: матриця сторінки × мови × теми × ширини, дефекти — у JSON.

Знімок усієї матриці коштує токенів, а кнопку за межами екрана чи обрізаний текст агент на ньому часто не бачить.
Цей скрипт міряє геометрію й тексти в справжньому браузері (Playwright, Chromium) і друкує лише дефекти:

- `h-scroll` — сторінка прокручується вбік;
- `off-screen` — елемент виходить за лівий чи правий край екрана;
- `parent-overflow` — елемент вилазить за межі батьківського блока (батько не обрізає й не прокручує), зокрема з
  `inline-flex` кнопки; текст вилазить за рамку власного елемента чи заходить на внутрішній відступ кнопки, бейджа;
- `text-clipped` — текст обрізаний (`overflow: hidden`, три крапки, `line-clamp`) або краєм горизонтально прокручуваного
  контейнера, у якого немає ознаки прокрутки (смугу прокрутки сховано, немає ні `mask-image`, ні градієнта на краю);
- `overlap` — інтерактивні елементи накладаються один на одного;
- `text-overlap` — текст (чи бейдж із текстом) одного елемента лежить поверх тексту іншого більш ніж на 2 px;
- `blank-page` — сторінки немає: відповідь не HTML, уривок без `<!doctype>` або жодного видимого тексту, поля чи
  картинки; інші перевірки такої сторінки не виконуються;
- `head-align` — на телефоні рядок заголовка `h1` не на лівому краї вмісту (крім `text-align: center`);
- `small-target` — кнопка чи посилання менші за 44 px на телефоні (ширина ≤ `phone_max`); посилання в рядку тексту
  не рахуються;
- `spacing-token` — відступ (padding, margin зверху й знизу, gap) не дорівнює жодному токену теми; лише коли токени
  задані в конфігу й знайдені на сторінці;
- `contrast` — контраст тексту до фону нижчий за 4,5 (великий текст — 3); фон із картинкою чи градієнтом не міряється;
- `untranslated` — ключ перекладу замість тексту (`nav.home_title`), незаповнений заповнювач (`{name}`, `%(n)s`,
  `{{ x }}`) або кирилиця на сторінці мови з іншою абеткою (крім елементів зі своїм атрибутом `lang` і
  вмісту `[translate="no"]` — дані користувача: імена, введений текст; і в тексті, і в атрибутах);
- `console-error` — помилка в консолі чи виняток JavaScript;
- `broken-image` — картинка не завантажилась (тег `img` або відповідь ≥ 400 на запит картинки).

Композиція (класи, які проходили всі попередні перевірки, бо дивились лише «елемент і його батько»):

- `word-split` — слово розбите між рядками («ВЛАСНИ / К»: `overflow-wrap: anywhere` у вузькій колонці); перенос на
  м'якому дефісі (`&shy;`) законний лише в прозі понад 6 слів, а в заголовку, назві-посиланні, кнопці, бейджі, підписі
  колонки чи короткому тексті — дефект («Бага-/тофункціональний»);
- `label-wrap` — короткий підпис (заголовок колонки, кнопка, бейдж, чіп, `label`; ≤ 3 слів і ≤ 32 знаків) у два
  й більше рядків;
- `column-overflow` — у зоні шапки (від рядка `h1` до першої картки тіла) елемент виходить за лівий чи правий край
  карток тіла сторінки (картки верхнього рівня завширшки ≥ половини контейнера `content` і бічні картки поруч);
- `double-divider` — дві горизонтальні лінії-роздільники (рамка зверху чи знизу, `hr`) ближче за `divider_gap`
  (24 px) одна до одної без вмісту між ними — «зайва лінія над підсумком»; лінія закріпленого (`fixed`, `sticky`)
  шару й лінія вмісту під ним — не пара;
- `card-padding` — у картці (рамка з чотирьох боків або власний фон, заокруглення ≥ 4 px): відступ ліворуч ≠ праворуч,
  коли праворуч контрол; зверху ≠ знизу (крім розтягнутих сіткою); кутовий контрол має різний відступ збоку й по
  вертикалі; перші елементи рядків «майже» на одній лінії (3–16 px різниці). Поріг: різниця > max(8 px, 50 % меншого);
  значок (`aria-hidden` гліф чи svg до 64 px) — теж вміст картки (у відступах, але не в «майже на одній лінії»);
- `collapsed-box` — порожня рамка заввишки ≤ 20 px (поле лише для читання без значення);
- `loose-text` — **попередження**: текст без підкладки між `h1` (крім підзаголовка одразу під ним) і першою карткою;
  друкується в `warnings` і не міняє код виходу;
- `rule` — правило проєкту з конфігу `rules`: `absent` (елемента не має бути), `links_not_to` (посилань на ці шляхи не
  має бути; межа меню адмін/клієнт), `text_absent` (тексту не має бути в `within`, за замовчуванням `h1`),
  `own_text_absent` (тексту не має бути у власному тексті жодного видимого елемента сторінки чи
  `within`: сирий JSON, чужий формат дати).

PNG за замовчуванням не пишуться. Лише на запит: `--crop <селектор>` — кроп елемента в кожній комбінації матриці
(звузити — `--langs/--themes/--widths`); `--defect-crops N` — кропи перших N знайдених дефектів.

Конфіг — `dev/tools/ui_check.json` проєкту (значення — з «Профілю проєкту» `dev/docs/WORKFLOW.md`):

    {
      "base_url": "http://127.0.0.1:8000",
      "pages": {"home": "{lang}/", "terms": "{lang}/terms"},
      "languages": ["uk", "en"],
      "lang": {"path": {"uk": "/uk", "en": ""}, "cookie": "django_language", "storage": "app.lang"},
      "themes": ["light", "dark"],
      "theme": {"storage": "app-theme", "attribute": "data-theme"},
      "widths": [390, 820, 1440],
      "phone_max": 639,
      "spacing": {"prefix": "--space-", "extra": [1, 2]},
      "ignore": [".cookie-banner"],
      "mock": [{"url": "**/api/v1/session", "status": 200, "json": {"authenticated": false}}]
    }

Обов'язкові лише `base_url` і `pages`. `{lang}` у шляху замінюється на `lang.path[мова]` (немає мапи — на код мови);
мова ставиться ще й кукою чи `localStorage`, якщо їх задано. Тема — `color_scheme` браузера (назва з `dark` → темна),
ключ `localStorage` і атрибут на `<html>`, якщо задано. `widths` не задано — беруться з рядка профілю «Ширини для
перевірки UI» (`dev/docs/WORKFLOW.md`). `spacing.prefix` або `spacing.tokens` (список імен змінних) — токени
відступів; `extra` — дозволені значення в px поза токенами. `ignore` — селектори, усередині яких не перевіряється
нічого. `mock` — підміна відповідей (глоб Playwright), коли сторінці потрібен API, якого локально немає.
`phone` — емуляція телефона на ширинах ≤ `phone_max`: мобільний `User-Agent` ставиться завжди (`user_agent` — замінити),
`cookies` — куки, за якими сервер упізнає телефон (`{"gs_vp": "s"}`).
`content` — селектор контейнера сторінки без бічного меню (за замовчуванням `main, [role=main]`). `divider_gap` — поріг
`double-divider` у px. `rules` — список `{"pages": "<регулярний вираз>" | [назви], "absent" | "links_not_to" |
"text_absent" | "own_text_absent": "…", "within": "<селектор>", "except": "<селектор>", "id": "…", "why": "…"}`.
`except` — елементи (з нащадками), де правило не діє; для `own_text_absent` ще `fields: true` — перевіряти й значення
полів (`textarea`, `input`, обраний пункт `select`) і `flags` — прапорці регулярного виразу (`i`). `within` для
`own_text_absent` — весь документ, якщо не задано; межі кириличних слів — перегляд
назад і вперед на літеру Юнікоду, бо межа слова в JS знає лише латиницю.

`states` — стани даних як вимір матриці: `{"empty": "<регулярний вираз за назвою ключа>", "many": "…", "error": "…"}`;
ключ без збігу — `default_state` (за замовчуванням `filled`). Порожня сторінка (жодного запису), типова й переповнена
(кілька сторінок пагінації, довгі назви) — різні сторінки: кожна — окремий ключ (свій демо-користувач стенду), стан
пишеться в кожен запис (`state`), зведення — `by_state`, звузити прогін — `--states empty,many`.

`allow` — винятки для **підтвердженого очима** задуманого дизайну: `{"id": "…", "types": [..], "pages": "<regex>",
"selector": "<regex>", "value": "<regex>", "why": "що на кропі і чому це не дефект (шлях кропу)"}`; усі задані поля
мають збігтися. Такі записи не друкуються, лише лічильник `allowed` за id. Виняток не замінює виправлення: якщо дефект
справжній — пункт плану, а не `allow`.

Не текст інтерфейсу (не рахуються в `word-split`, `label-wrap`, `loose-text`, `untranslated`): назви іконок-лігатур
(Material Symbols / Icons: «notifications», «filter_list»), значення `textarea` (введене користувачем); `label`, що
обгортає поле, — не «короткий підпис у два рядки»; контрол у клітинці таблиці — не «контрол у куті картки».

Сторінка, що не відкрилась (HTTP ≥ 400), — запис у `errors` і код 2, але прогін інших сторінок триває.

Збій стенду — не дефект сторінки: якщо сервер `base_url` не віддав сторінку чи її ресурс на рівні з'єднання
(`ERR_CONNECTION_REFUSED`, `ERR_ADDRESS_IN_USE`, `ERR_CONNECTION_RESET`, `ERR_EMPTY_RESPONSE` …: черга з'єднань
`runserver` переповнена під `--jobs`), комбінація проганяється ще раз (до `STAND_RETRIES` разів із паузою);
не вийшло й так — запис у `errors` («стенд не віддав …»), а не `console-error` / `h-scroll` сторінки без стилів.

Запуск (сервер проєкту вже піднятий):

    python dev/tools/ui_check.py                          # уся матриця
    python dev/tools/ui_check.py --pages home,terms       # лише зачеплені сторінки
    python dev/tools/ui_check.py --widths 375,1280,1920 --themes dark --langs uk --jobs 6   # повний прогін плану
    python dev/tools/ui_check.py --match '@admin$' --types word-split,rule                 # група сторінок, типи
    python dev/tools/ui_check.py --pages home --widths 390 --themes dark --crop ".hero .cta"

Вихід: без дефектів — один рядок `OK ...`; інакше JSON: `defects` — записи `type`, `page`, `lang`, `theme`,
`width`, `selector`, `value`; `omitted` — скільки записів понад `--limit` на тип і комбінацію відкинуто;
`png` — записані кропи; `warnings` — попередження; `errors` — сторінки, що не відкрились. Коди виходу: 0 — дефектів
немає (попередження не рахуються); 1 — є дефекти; 2 — помилка конфігу, сервера, браузера чи сторінки.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CONFIG = Path("dev/tools/ui_check.json")
PROFILE = Path("dev/docs/WORKFLOW.md")
PROFILE_WIDTHS = "- Ширини для перевірки UI:"
DEFAULT_HEIGHT = 900
DEFAULT_PHONE_MAX = 639
MIN_TARGET = 44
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
# Попередження: друкуються окремим списком `warnings` і не міняють код виходу (судження, а не геометрія).
WARN_TYPES = ("loose-text",)
DIVIDER_GAP = 24
# Телефон для сервера, який обирає вигляд за `User-Agent` (розмір сторінки списку тощо).
PHONE_USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 "
    "Mobile Safari/537.36"
)

# Усі перевірки геометрії й текстів — один прохід у сторінці. Повертає [{type, selector, value}].
CHECKS_JS = r"""
(opts) => {
  const out = [];
  const doc = document.documentElement;
  const vw = doc.clientWidth;
  const ignoreSel = opts.ignore.length ? opts.ignore.join(',') : null;
  const SKIP_TAGS = new Set(['script', 'style', 'noscript', 'template', 'br', 'wbr', 'head', 'meta', 'link',
    'title', 'option', 'optgroup', 'datalist', 'source', 'track', 'param', 'area', 'map']);
  const add = (type, el, value) => out.push({type, selector: typeof el === 'string' ? el : sel(el), value});

  function sel(el) {
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && node !== doc) {
      if (node.id) { parts.unshift('#' + CSS.escape(node.id)); break; }
      let part = node.localName;
      const cls = [...node.classList].slice(0, 2);
      if (cls.length) part += '.' + cls.map((c) => CSS.escape(c)).join('.');
      const parent = node.parentElement;
      if (parent) {
        const same = [...parent.children].filter((c) => c.localName === node.localName);
        if (same.length > 1) part += ':nth-of-type(' + (same.indexOf(node) + 1) + ')';
      }
      parts.unshift(part);
      try { if (document.querySelectorAll(parts.join(' > ')).length === 1) return parts.join(' > '); } catch (e) {}
      node = parent;
    }
    return parts.join(' > ');
  }
  const px = (v) => Math.round(v);
  function ignored(el) {
    if (el.closest('[aria-hidden="true"],[inert]')) return true;
    return ignoreSel ? !!el.closest(ignoreSel) : false;
  }
  function visible(el) {
    const r = el.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1) return false;
    if (el.checkVisibility && !el.checkVisibility({opacityProperty: true, visibilityProperty: true})) return false;
    if (getComputedStyle(el).visibility !== 'visible') return false;
    // Цілком за краєм екрана й позиціонований (skip-посилання `left: -9999px`, закрите бічне меню) — сховано
    // навмисно; частковий вихід за край лишається дефектом `off-screen`.
    if (r.right <= 0 || r.left >= vw) {
      for (let n = el; n && n !== doc; n = n.parentElement) {
        const pos = getComputedStyle(n).position;
        if (pos === 'absolute' || pos === 'fixed') return false;
      }
    }
    return true;
  }
  function ownText(el) {
    for (const n of el.childNodes) if (n.nodeType === 3 && n.textContent.trim()) return true;
    return false;
  }
  // Іконка-лігатура (Material Symbols / Icons): її текст — назва гліфа («notifications», «filter_list»), а не
  // підпис. До завантаження шрифту вона ще й рветься на рядки — рахувати її текстом не можна.
  const ICON_SEL = '[class*="material-symbols"],[class*="material-icons"],.material-icons';
  const iconText = (el) => !!el && (!!el.closest(ICON_SEL)
    || /Material (Symbols|Icons)/i.test(getComputedStyle(el).fontFamily));

  // Полотно 1×1: будь-який запис кольору CSS → RGBA (`rgba` нижче).
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 1;
  const ctx = canvas.getContext('2d', {willReadFrequently: true});
  const cache = new Map();

  const all = [...document.body.querySelectorAll('*')].filter((el) => {
    if (SKIP_TAGS.has(el.localName)) return false;
    if (el.closest('svg') && el.localName !== 'svg') return false;
    return !ignored(el) && visible(el);
  });

  // 0. Сторінки немає: уривок HTML (відповідь для вставки скриптом) або нічого видимого.
  const seen0 = all.some((el) => ownText(el) || /^(img|svg|canvas|video|input|select|textarea|button|iframe)$/
    .test(el.localName) || getComputedStyle(el).backgroundImage !== 'none');
  if (!seen0 || !document.doctype) {
    add('blank-page', 'html', seen0 ? 'уривок HTML без <!doctype>, а не сторінка'
      : 'на сторінці немає видимого тексту, поля чи картинки');
    return out;
  }

  // 1. Горизонтальна прокрутка сторінки.
  const hs = Math.max(doc.scrollWidth, document.body.scrollWidth) - vw;
  if (hs > 0) add('h-scroll', 'html', 'scrollWidth на ' + hs + ' px більше за ширину ' + vw);

  // Предки, що обрізають чи прокручують (крім html/body: їхній overflow-x ховає дефект, а не лікує).
  function clipper(el, axis) {
    for (let p = el.parentElement; p && p !== document.body && p !== doc; p = p.parentElement) {
      const cs = getComputedStyle(p);
      const ov = axis === 'x' ? cs.overflowX : cs.overflowY;
      if (ov !== 'visible') return p;
    }
    return null;
  }

  const INTERACTIVE = 'a[href],button,input:not([type="hidden"]),select,textarea,summary,[role="button"],' +
    '[role="link"],[role="tab"],[role="checkbox"],[role="switch"],[tabindex]:not([tabindex="-1"])';

  // 2. Вихід за край екрана (лише найзовнішній елемент).
  const offscreen = [];
  for (const el of all) {
    if (offscreen.some((o) => o.contains(el))) continue;
    const r = el.getBoundingClientRect();
    const right = r.right - vw, left = -r.left;
    if ((right > 1 || left > 1) && !clipper(el, 'x')) {
      offscreen.push(el);
      add('off-screen', el, right > 1 ? 'правий край за екраном на ' + px(right) + ' px'
        : 'лівий край за екраном на ' + px(left) + ' px');
    }
  }

  // 3. Вихід за батьківський блок, який не обрізає й не прокручує.
  const outside = [];
  for (const el of all) {
    if (offscreen.some((o) => o.contains(el)) || outside.some((o) => o.contains(el))) continue;
    const cs = getComputedStyle(el);
    if (cs.position === 'absolute' || cs.position === 'fixed' || cs.position === 'sticky') continue;
    const p = el.parentElement;
    if (!p || p === document.body || p === doc) continue;
    const ps = getComputedStyle(p);
    // Рядковий батько (`inline`) не має своєї рамки; `inline-flex` / `inline-block` — має (значок кнопки поза кнопкою).
    if (ps.display === 'contents' || ps.display === 'inline') continue;
    // Кнопка-значок без рамки й фону з розширеною зоною натиску (ⓘ 24 px у зоні 44 px) — видно лише значок.
    const zone = el.matches(INTERACTIVE) && (!ownText(el) || iconText(el))
      && sides(cs).length < 4 && rgba(cs.backgroundColor)[3] <= 0.05
      && el.getBoundingClientRect().width <= 64;
    const r = zone ? (iconText(el) ? glyphRect(el) : union(deepRects(el)))
      : el.getBoundingClientRect();
    const pr = p.getBoundingClientRect();
    const over = [];
    if (ps.overflowX === 'visible') {
      if (r.right - pr.right > 1) over.push('праворуч ' + px(r.right - pr.right) + ' px');
      if (pr.left - r.left > 1) over.push('ліворуч ' + px(pr.left - r.left) + ' px');
    }
    if (ps.overflowY === 'visible' && r.bottom - pr.bottom > 1) over.push('знизу ' + px(r.bottom - pr.bottom) + ' px');
    if (over.length) { outside.push(el); add('parent-overflow', el, 'за батьком ' + sel(p) + ': ' + over.join(', ')); }
  }

  // 3а. Текст за рамкою власного елемента: текстовий вузол не елемент, тож вихід підпису з `nowrap`-кнопки не бачила
  // жодна перевірка вище. У кнопки, бейджа й іншої плашки — ще й захід на внутрішній відступ.
  for (const el of all) {
    if (!ownText(el) || iconText(el) || outside.some((o) => o.contains(el))) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'inline' || cs.display === 'contents' || cs.overflowX !== 'visible') continue;
    const r = el.getBoundingClientRect(), t = union(textRects(el));
    if (t.right <= t.left) continue;
    if (!clipper(el, 'x') && !offscreen.some((o) => o.contains(el)) && (t.right - vw > 1 || t.left < -1)) {
      offscreen.push(el);
      add('off-screen', el, 'текст за екраном на ' + px(Math.max(t.right - vw, -t.left)) + ' px');
    }
    const right = t.right - r.right, left = r.left - t.left;
    // Без рамки й фону вихід на кілька px не видно, а зіткнення з сусідом ловить `text-overlap`.
    const plated = sides(cs).length === 4 || rgba(cs.backgroundColor)[3] > 0.05;
    if (Math.max(right, left) > (plated ? 1 : 4)) {
      outside.push(el);
      add('parent-overflow', el, 'текст за рамкою свого елемента: ' + [right > 1 ? 'праворуч ' + px(right) + ' px' : '',
        left > 1 ? 'ліворуч ' + px(left) + ' px' : ''].filter(Boolean).join(', '));
      continue;
    }
    if (!plated) continue;
    const padR = t.right - (r.right - parseFloat(cs.borderRightWidth) - parseFloat(cs.paddingRight));
    const padL = r.left + parseFloat(cs.borderLeftWidth) + parseFloat(cs.paddingLeft) - t.left;
    if (Math.max(padR, padL) > 2) {
      outside.push(el);
      add('parent-overflow', el, 'текст заходить на внутрішній відступ: ' + (padR > 2 ? 'праворуч ' + px(padR)
        : 'ліворуч ' + px(padL)) + ' px');
    }
  }

  // 4. Обрізаний текст.
  for (const el of all) {
    if (!ownText(el)) continue;
    const cs = getComputedStyle(el);
    const clipX = cs.overflowX === 'hidden' || cs.overflowX === 'clip';
    const clipY = cs.overflowY === 'hidden' || cs.overflowY === 'clip';
    const clamp = cs.webkitLineClamp && cs.webkitLineClamp !== 'none';
    const wide = el.scrollWidth - el.clientWidth > 1, tall = el.scrollHeight - el.clientHeight > 1;
    if ((clipX && wide) || ((clipY || clamp) && tall)) {
      const mode = cs.textOverflow === 'ellipsis' && wide ? 'три крапки' : clamp ? 'line-clamp' : 'overflow ' +
        (wide ? cs.overflowX : cs.overflowY);
      add('text-clipped', el, mode + ': текст ' + el.scrollWidth + 'x' + el.scrollHeight + ', видно ' +
        el.clientWidth + 'x' + el.clientHeight);
    }
  }
  // 4а. Текст, обрізаний краєм прокручуваного вбік контейнера (рядок вкладок «Журнал к»), коли ніщо не показує, що далі
  // є ще: смугу прокрутки сховано стилем, немає ні згасання (`mask-image`), ні градієнта псевдоелемента на краю.
  function scrollHint(box) {
    const cs = getComputedStyle(box);
    const bar = getComputedStyle(box, '::-webkit-scrollbar');
    const hidden = cs.scrollbarWidth === 'none' || bar.display === 'none' || bar.height === '0px';
    if (!hidden) return true;
    return [box, box.parentElement].some((n) => {
      if (!n || n === document.body) return false;
      const ns = getComputedStyle(n);
      if ((ns.maskImage || ns.webkitMaskImage || 'none') !== 'none') return true;
      return ['::before', '::after'].some((p) => { const s = getComputedStyle(n, p);
        return s.content !== 'none' && /gradient/.test(s.backgroundImage); });
    });
  }
  const cutEls = [];
  for (const el of all) {
    if (!ownText(el) || iconText(el)) continue;
    const box = clipper(el, 'x');
    if (!box || !/(auto|scroll)/.test(getComputedStyle(box).overflowX)) continue;
    if (box.scrollWidth - box.clientWidth <= 1) continue;
    const b = box.getBoundingClientRect();
    for (const t of textRects(el)) {
      if (t.right <= b.left + 2 || t.left >= b.right - 2) continue;  // цілком за краєм — ще не прокручено
      const cut = Math.max(t.right - b.right, b.left - t.left);
      if (cut <= 2 || scrollHint(box)) continue;
      cutEls.push(el);
      add('text-clipped', el, 'край прокручуваного ' + sel(box) + ' ріже текст на ' + px(cut) +
        ' px, ознаки прокрутки немає');
      break;
    }
  }

  // 5–6. Інтерактивні елементи: накладання й малі цілі на телефоні.
  const targets = all.filter((el) => el.matches(INTERACTIVE) && getComputedStyle(el).pointerEvents !== 'none');
  // Рядкове посилання на два рядки — два прямокутники, а не обгортка на обидва рядки.
  const boxes = (el) => getComputedStyle(el).display === 'inline'
    ? [...el.getClientRects()].filter((r) => r.width > 1 && r.height > 1) : [el.getBoundingClientRect()];
  // Шар — найближчий fixed/sticky предок: банер поверх вмісту — інший шар, не зіткнення.
  const layer = (el) => { for (let n = el; n && n !== doc; n = n.parentElement) {
    const pos = getComputedStyle(n).position; if (pos === 'fixed' || pos === 'sticky') return n; } return null; };
  const meta = targets.map((el) => ({el, rects: boxes(el), layer: layer(el)}));
  for (let i = 0; i < meta.length; i++) {
    const a = meta[i];
    for (let j = i + 1; j < meta.length; j++) {
      const b = meta[j];
      if (a.layer !== b.layer || a.el.contains(b.el) || b.el.contains(a.el)) continue;
      let hit = null;
      for (const ra of a.rects) for (const rb of b.rects) {
        const w = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
        const h = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
        if (w > 1 && h > 1 && !hit) hit = [w, h];
      }
      if (hit) add('overlap', a.el, 'накладається на ' + sel(b.el) + ' на ' + px(hit[0]) + 'x' + px(hit[1]) + ' px');
    }
  }
  // 5а. Текст поверх тексту: рядки тексту двох різних елементів перетинаються. Прямокутник рядка — висота шрифту, а не
  // літер, тож зверху й знизу зрізається по 15 % (щільні рядки `line-height: 1` не «перетинаються»). Бейдж — своєю
  // плашкою. Частини, схованої предком, що обрізає, немає.
  const pieces = [];
  for (const el of all) {
    if (!ownText(el) || iconText(el) || el.closest('option,select,textarea')) continue;
    const cs = getComputedStyle(el);
    const plate = !el.matches(INTERACTIVE) && cs.display !== 'inline' && rgba(cs.backgroundColor)[3] > 0.05
      && el.getBoundingClientRect().height <= 40 && !el.childElementCount;
    let x1 = -Infinity, x2 = Infinity, y1 = -Infinity, y2 = Infinity;
    for (let n = el; n && n !== document.body && n !== doc; n = n.parentElement) {
      const ns = n === el ? cs : getComputedStyle(n);
      const nr = n.getBoundingClientRect();
      if (ns.overflowX !== 'visible') { x1 = Math.max(x1, nr.left); x2 = Math.min(x2, nr.right); }
      if (ns.overflowY !== 'visible') { y1 = Math.max(y1, nr.top); y2 = Math.min(y2, nr.bottom); }
      if (ns.position === 'fixed') break;
    }
    const lay = layer(el);
    for (const q of plate ? [el.getBoundingClientRect()] : textRects(el)) {
      const cut = plate ? 0 : (q.bottom - q.top) * 0.15;
      const box = {left: Math.max(q.left, x1), right: Math.min(q.right, x2),
        top: Math.max(q.top + cut, y1), bottom: Math.min(q.bottom - cut, y2)};
      if (box.right - box.left > 2 && box.bottom - box.top > 2) pieces.push({el, box, lay});
    }
  }
  pieces.sort((a, b) => a.box.top - b.box.top);
  const textHits = new Map();
  for (let i = 0; i < pieces.length; i++) for (let j = i + 1; j < pieces.length; j++) {
    const a = pieces[i], b = pieces[j];
    if (b.box.top >= a.box.bottom - 2) break;
    if (a.el === b.el || a.lay !== b.lay || a.el.contains(b.el) || b.el.contains(a.el)) continue;
    const w = Math.min(a.box.right, b.box.right) - Math.max(a.box.left, b.box.left);
    const h = Math.min(a.box.bottom, b.box.bottom) - Math.max(a.box.top, b.box.top);
    if (w <= 2 || h <= 2) continue;
    const first = a.el.compareDocumentPosition(b.el) & 4 ? a.el : b.el, second = first === a.el ? b.el : a.el;
    if (!textHits.has(first)) textHits.set(first, new Set());
    if (textHits.get(first).has(second)) continue;
    textHits.get(first).add(second);
    const short = (e) => e.textContent.trim().replace(/\s+/g, ' ').slice(0, 40);
    add('text-overlap', first, '«' + short(first) + '» і «' + short(second) + '» (' + sel(second) + ') накладаються на '
      + px(w) + 'x' + px(h) + ' px');
  }
  if (vw <= opts.phoneMax) {
    for (const el of targets) {
      if (el.disabled || el.getAttribute('aria-disabled') === 'true') continue;
      const cs = getComputedStyle(el);
      if (el.localName === 'a' && cs.display === 'inline' && el.parentElement &&
          el.parentElement.textContent.trim().length > el.textContent.trim().length) continue;
      let box = el;
      const label = el.closest('label');
      if (el.localName === 'input' && /^(checkbox|radio)$/.test(el.type) && label) box = label;
      const r = box.getBoundingClientRect();
      if (r.width < opts.minTarget || r.height < opts.minTarget)
        add('small-target', el, px(r.width) + 'x' + px(r.height) + ' px (мінімум ' + opts.minTarget + ')');
    }
  }

  // 7. Відступи поза токенами теми.
  const probe = document.createElement('div');
  probe.style.cssText = 'position:absolute;visibility:hidden;';
  document.body.appendChild(probe);
  const tokenPx = (name) => {
    probe.style.paddingLeft = 'var(' + name + ')';
    return parseFloat(getComputedStyle(probe).paddingLeft);
  };
  let names = [...(opts.spacing.tokens || [])];
  if (opts.spacing.prefix) {
    for (const sheet of document.styleSheets) {
      let rules;
      try { rules = sheet.cssRules; } catch (e) { continue; }
      const walk = (list) => { for (const rule of list) {
        if (rule.style) for (const prop of rule.style) if (prop.startsWith(opts.spacing.prefix)) names.push(prop);
        if (rule.cssRules) walk(rule.cssRules);
      } };
      walk(rules);
    }
  }
  const allowed = [...new Set(names)].map(tokenPx).filter((v) => !Number.isNaN(v) && v > 0);
  probe.remove();
  if (allowed.length) {
    const ok = [0, ...allowed, ...allowed.map((v) => -v), ...(opts.spacing.extra || [])];
    const fits = (v) => ok.some((t) => Math.abs(Math.abs(v) - Math.abs(t)) <= 0.5);
    const PROPS = ['padding-top', 'padding-right', 'padding-bottom', 'padding-left', 'margin-top', 'margin-bottom'];
    for (const el of all) {
      const cs = getComputedStyle(el);
      const bad = [];
      // Центрування `position: fixed|absolute; inset: 0; margin: auto` дає обчислений margin — це не відступ дизайну.
      const centered = (cs.position === 'fixed' || cs.position === 'absolute')
        && ['top', 'right', 'bottom', 'left'].every((s) => parseFloat(cs.getPropertyValue(s)) === 0);
      for (const prop of PROPS) {
        if (centered && prop.startsWith('margin')) continue;
        const v = parseFloat(cs.getPropertyValue(prop));
        if (!Number.isNaN(v) && !fits(v)) bad.push(prop + ' ' + +v.toFixed(2) + 'px');
      }
      if (/(flex|grid)/.test(cs.display)) for (const prop of ['row-gap', 'column-gap']) {
        const v = parseFloat(cs.getPropertyValue(prop));
        if (!Number.isNaN(v) && !fits(v)) bad.push(prop + ' ' + +v.toFixed(2) + 'px');
      }
      if (bad.length) add('spacing-token', el, bad.join(', ') + ' (токени: ' + allowed.join('/') + ' px)');
    }
  }

  // 8. Контраст тексту до фону (WCAG 2.x).
  function rgba(color) {
    if (cache.has(color)) return cache.get(color);
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = '#000';
    ctx.fillStyle = color;
    ctx.fillRect(0, 0, 1, 1);
    const d = ctx.getImageData(0, 0, 1, 1).data;
    const res = [d[0], d[1], d[2], d[3] / 255];
    cache.set(color, res);
    return res;
  }
  const blend = (top, under) => [0, 1, 2].map((i) => top[i] * top[3] + under[i] * (1 - top[3]));
  const channel = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  const lum = (c) => { const [r, g, b] = c.map(channel); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const hex = (c) => '#' + c.map((v) => Math.round(v).toString(16).padStart(2, '0')).join('');
  function background(el) {
    const layers = [];
    for (let n = el; n; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (cs.backgroundImage !== 'none') return null;
      const c = rgba(cs.backgroundColor);
      if (c[3] > 0) { layers.push(c); if (c[3] >= 1) break; }
    }
    let bg = [255, 255, 255];
    for (const layer of layers.reverse()) bg = blend(layer, bg);
    return bg;
  }
  for (const el of all) {
    if (!ownText(el) || el.closest(':disabled,[aria-disabled="true"]')) continue;
    const cs = getComputedStyle(el);
    const bg = background(el);
    if (!bg) continue;
    const fg = blend(rgba(cs.color), bg);
    const l1 = lum(fg), l2 = lum(bg);
    const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    const size = parseFloat(cs.fontSize), bold = parseInt(cs.fontWeight, 10) >= 700;
    const need = size >= 24 || (bold && size >= 18.66) ? 3 : 4.5;
    if (ratio < need) add('contrast', el, ratio.toFixed(2) + ' < ' + need + ' (' + hex(fg) + ' на ' + hex(bg) + ')');
  }

  // 9. Неперекладене: ключі, заповнювачі, чужа абетка.
  const TLD = new Set(['com', 'net', 'org', 'app', 'io', 'dev', 'ai', 'pl', 'ua', 'eu', 'de', 'cz', 'uk', 'us',
    'systems', 'info', 'biz', 'me', 'co', 'html', 'pdf', 'png', 'jpg', 'jpeg', 'svg', 'webp', 'gif', 'js', 'css',
    'json', 'txt', 'csv', 'xlsx', 'docx', 'zip', 'mp4']);
  const CYR_LANGS = new Set(['uk', 'ru', 'be', 'bg', 'kk', 'mk', 'sr', 'mn', 'ky', 'tg']);
  const pageLang = (opts.lang || doc.lang || '').toLowerCase().split('-')[0];
  const foreignCyr = pageLang && !CYR_LANGS.has(pageLang);
  function untranslated(text, el) {
    const t = text.trim();
    if (!t) return null;
    if (/^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$/.test(t)) {
      const parts = t.split('.');
      if (t.includes('_') || !TLD.has(parts[parts.length - 1])) return 'ключ: ' + t;
    }
    const ph = t.match(/\{\{[^}]*\}\}|%\(\w+\)[sd]|\{[a-zA-Z_]\w*\}/);
    if (ph) return 'заповнювач: ' + ph[0];
    if (foreignCyr && /[Ѐ-ӿ]/.test(t)) {
      const own = el.closest('[lang]');
      const lang = own ? own.lang.toLowerCase().split('-')[0] : pageLang;
      if (lang === pageLang) return 'кирилиця на сторінці ' + pageLang + ': ' + t.slice(0, 60);
    }
    return null;
  }
  const seen = new Set();
  const report = (el, what) => {
    const key = el && what && sel(el) + what;
    if (key && !seen.has(key)) { seen.add(key); add('untranslated', el, what); }
  };
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const el = n.parentElement;
    // `textarea` — значення поля (введене користувачем: `{{first_name}}` у шаблоні повідомлення), а не текст UI.
    if (!el || el.closest('script,style,noscript,template,code,pre,kbd,samp,textarea,[translate="no"]')) continue;
    if (ignored(el) || !visible(el) || iconText(el)) continue;
    report(el, untranslated(n.textContent, el));
  }
  for (const el of all) for (const attr of ['placeholder', 'title', 'aria-label', 'alt']) {
    const v = el.getAttribute(attr);
    if (!v || el.closest('[translate="no"]')) continue;  // дані користувача не рахуємо
    const what = untranslated(v, el);
    if (what) report(el, attr + ' — ' + what);
  }

  // 11. Биті картинки (тег img; відповіді ≥ 400 ловить Python).
  for (const img of document.images) {
    if (ignored(img)) continue;
    const src = img.currentSrc || img.src;
    if (src && img.complete && img.naturalWidth === 0) add('broken-image', img, src);
  }

  // --- Композиція: класи дефектів, які пропускала геометрія «елемент і батько». ---
  const MEDIA = new Set(['img', 'svg', 'canvas', 'video', 'picture']);
  function textRects(el) {
    const rects = [];
    for (const n of el.childNodes) {
      if (n.nodeType !== 3 || !n.textContent.trim()) continue;
      const range = document.createRange();
      range.selectNodeContents(n);
      for (const r of range.getClientRects()) if (r.width > 0.5 && r.height > 0.5) rects.push(r);
    }
    return rects;
  }
  // Текст елемента разом із нащадками, без назв іконок-лігатур.
  const textRects2 = (el) => [el, ...el.querySelectorAll('*')].filter((e) => !iconText(e) && visible(e))
    .flatMap(textRects);
  // Видимий вміст елемента: прямокутники тексту нащадків і їхніх картинок / svg / значків; нічого — блок елемента.
  function deepRects(el) {
    const rects = [];
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!n.textContent.trim() || !n.parentElement || !visible(n.parentElement)) continue;
      if (iconText(n.parentElement)) { rects.push(glyphRect(n.parentElement)); continue; }
      const range = document.createRange();
      range.selectNodeContents(n);
      for (const r of range.getClientRects()) if (r.width > 0.5 && r.height > 0.5) rects.push(r);
    }
    for (const m of el.querySelectorAll('img,svg,canvas,video,picture')) {
      const r = m.getBoundingClientRect();
      if (r.width > 1 && r.height > 1) rects.push(r);
    }
    // Вкладена плашка з власним фоном чи рамкою (кружок аватара з ініціалами, бейдж) — видима своїм краєм, а не
    // текстом усередині: ініціали «MS» стоять на 3–4 px правіше за край кружка.
    for (const m of el.querySelectorAll('*')) {
      if (!visible(m)) continue;
      const mcs = getComputedStyle(m);
      if (rgba(mcs.backgroundColor)[3] <= 0.05 && sides(mcs).length < 4) continue;
      const r = m.getBoundingClientRect();
      if (r.width > 1 && r.height > 1) rects.push(r);
    }
    return rects.length ? rects : [el.getBoundingClientRect()];
  }
  // Рядки тексту: прямокутники з різним верхом (допуск — пів рядка).
  const lineCount = (rects) => {
    const tops = [];
    for (const r of [...rects].sort((a, b) => a.top - b.top))
      if (!tops.length || r.top - tops[tops.length - 1] > r.height / 2) tops.push(r.top);
    return tops.length;
  };
  function union(rects) {
    return rects.reduce((u, r) => ({left: Math.min(u.left, r.left), right: Math.max(u.right, r.right),
      top: Math.min(u.top, r.top), bottom: Math.max(u.bottom, r.bottom)}),
      {left: Infinity, right: -Infinity, top: Infinity, bottom: -Infinity});
  }
  function sides(cs) {
    return ['Top', 'Right', 'Bottom', 'Left'].filter((s) => parseFloat(cs['border' + s + 'Width']) >= 0.5
      && !['none', 'hidden'].includes(cs['border' + s + 'Style']) && rgba(cs['border' + s + 'Color'])[3] > 0.05);
  }
  const isLeaf = (el) => ownText(el) || el.matches(INTERACTIVE) || MEDIA.has(el.localName);

  // 12. Слово розбите між рядками (`overflow-wrap: anywhere`, вузька колонка): «ВЛАСНИ / К».
  const splitEls = new Set();
  // Дефіс — законне місце переносу («2026-12-08», «Mac-пристрої»): частини через дефіс — окремі слова.
  const WORD = /[\p{L}\p{N}][\p{L}\p{N}'’ʼ]*/gu;
  // Слово з м'якими дефісами — одне слово там, де перенос посеред нього читається як помилка: заголовок,
  // назва-посилання, кнопка, бейдж, підпис колонки, короткий текст. У прозі понад 6 слів — типографіка.
  const SOFT_WORD = /[\p{L}\p{N}][\p{L}\p{N}'’ʼ\u00ad]*/gu;
  const NAMES = 'h1,h2,h3,h4,h5,h6,[role="heading"],th,dt,summary,legend,button,[role="button"],[role="tab"],' +
    '[class*="badge"],[class*="chip"],[class*="pill"]';
  const wordCount = (t) => t.trim().split(/\s+/).length;
  function softProse(el) {
    if (el.closest(NAMES)) return false;
    let block = el;
    while (block.parentElement && block !== document.body && getComputedStyle(block).display === 'inline')
      block = block.parentElement;
    const link = el.closest('a[href]');
    if (link && wordCount(link.textContent) >= wordCount(block.textContent)) return false;  // назва-посилання
    return wordCount(block.textContent) > 6;
  }
  const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = tw.nextNode(); n; n = tw.nextNode()) {
    const el = n.parentElement;
    if (!el || splitEls.has(el) || el.closest('script,style,noscript,template,code,pre,textarea')) continue;
    if (ignored(el) || !visible(el) || iconText(el)) continue;
    const text = n.textContent;
    const words = text.trim().split(/\s+/).length;
    // Перенос зі знаком у довгій прозі (`hyphens: auto`) — типографіка, а не дефект.
    if (getComputedStyle(el).hyphens === 'auto' && words > 6) continue;
    const soft = text.includes('\u00ad') && !softProse(el);
    for (const m of text.matchAll(soft ? SOFT_WORD : WORD)) {
      if (m[0].length < 2) continue;
      const range = document.createRange();
      range.setStart(n, m.index);
      range.setEnd(n, m.index + m[0].length);
      let rects = [...range.getClientRects()].filter((r) => r.width > 0.5);
      // Перенос на м'якому дефісі (`&shy;`) у прозі — законний: Chrome віддає намальований дефіс (≈ 0,3 em) першим
      // прямокутником наступної частини слова — на попередньому рядку; це не розрив частини.
      if (text[m.index - 1] === '\u00ad' && rects.length > 1) {
        const em = parseFloat(getComputedStyle(el).fontSize) || 16;
        if (rects[0].width < em * 0.6 && rects[0].top < rects[1].top - rects[1].height / 2) rects = rects.slice(1);
      }
      if (rects.length > 1 && lineCount(rects) > 1) {
        splitEls.add(el);
        const word = m[0].replaceAll('\u00ad', '');
        add('word-split', el, 'слово «' + word + '» розбите на ' + lineCount(rects) + ' рядки (ширина ' +
          px(el.getBoundingClientRect().width) + ' px)');
        break;
      }
    }
  }

  // 13. Короткий підпис (заголовок колонки, кнопка, бейдж, label) у два й більше рядків.
  const LABELS = 'th,button,label,summary,legend,dt,[role="button"],[role="tab"],[class*="badge"],[class*="chip"],' +
    '[class*="pill"]';
  for (const el of all) {
    if (splitEls.has(el) || !ownText(el)) continue;
    const cs = getComputedStyle(el);
    const boxy = /^inline-(block|flex|grid)$/.test(cs.display)
      && (sides(cs).length === 4 || rgba(cs.backgroundColor)[3] > 0.05);
    if (!el.matches(LABELS) && !boxy) continue;
    if (iconText(el)) continue;
    // `label`, що обгортає поле («З» над полем дати), — підпис і контрол у два рядки за задумом, а не перенос.
    if (el.localName === 'label' && el.querySelector('input,select,textarea,button,[role="button"]')) continue;
    // Текст підпису без назв іконок-лігатур («З 11.12.2026 calendar_month» — це «З 11.12.2026» і значок).
    const parts = [];
    const tw2 = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let t = tw2.nextNode(); t; t = tw2.nextNode())
      if (t.textContent.trim() && !iconText(t.parentElement)) parts.push(t);
    const text = parts.map((t) => t.textContent).join(' ').trim().replace(/\s+/g, ' ');
    if (!text || text.length > 32 || text.split(' ').length > 3) continue;
    const rects = [];
    for (const t of parts) {
      const range = document.createRange();
      range.selectNodeContents(t);
      for (const r of range.getClientRects()) if (r.width > 0.5) rects.push(r);
    }
    const lines = lineCount(rects);
    if (lines > 1) add('label-wrap', el, '«' + text + '» у ' + lines + ' рядки (ширина ' +
      px(el.getBoundingClientRect().width) + ' px)');
  }

  // Картка: рамка з чотирьох боків або власний фон, відмінний від фону під нею; заокруглена, не контрол.
  // Рядок таблиці картка лише тоді, коли на телефоні він перестав бути рядком (`display: grid|block|flex`).
  const NOT_CARD = new Set(['button', 'input', 'select', 'textarea', 'a', 'label', 'html', 'body', 'summary',
    'option']);
  const cardMemo = new Map();
  function isCard(el) {
    if (cardMemo.has(el)) return cardMemo.get(el);
    let res = false;
    const cs = getComputedStyle(el);
    if (!NOT_CARD.has(el.localName) && !cs.display.startsWith('table') && !cs.display.startsWith('inline')) {
      const r = el.getBoundingClientRect();
      if (r.width >= 120 && r.height >= 40 && r.width < vw * 0.98 && parseFloat(cs.borderTopLeftRadius) >= 4) {
        if (sides(cs).length === 4) res = true;
        else if (rgba(cs.backgroundColor)[3] > 0.05 && cs.backgroundImage === 'none') {
          const under = el.parentElement ? background(el.parentElement) : null;
          const mine = background(el);
          res = !!(under && mine) && mine.reduce((s, v, i) => s + Math.abs(v - under[i]), 0) > 6;
        }
      }
    }
    cardMemo.set(el, res);
    return res;
  }
  const cardOf = (el) => { for (let p = el.parentElement; p && p !== document.body; p = p.parentElement)
    if (isCard(p)) return p; return null; };
  const contentRoot = (opts.content && document.querySelector(opts.content))
    || document.querySelector('main,[role="main"]') || document.body;

  // 13а. Рядок заголовка сторінки на телефоні — на лівому краї вмісту, як решта сторінки (`align-items: flex-end` у
  // колонці зсуває вузький `h1` праворуч). Рядок — `h1` разом зі значком чи аватаркою поруч.
  const headEl = vw <= opts.phoneMax
    && [...contentRoot.querySelectorAll('h1')].find((h) => visible(h) && !ignored(h) && !iconText(h));
  if (headEl && textRects2(headEl).length && getComputedStyle(headEl).textAlign !== 'center') {
    const card = cardOf(headEl);
    const scope = card || contentRoot;
    const t = union(textRects2(headEl));
    const ref = Math.min(...all.filter((el) => scope.contains(el) && el !== headEl && !headEl.contains(el)
      && (isLeaf(el) || (!card && isCard(el))) && !iconText(el) && !clipper(el, 'x'))
      .map((el) => (ownText(el) && !el.matches(INTERACTIVE) ? union(textRects(el)).left
        : el.getBoundingClientRect().left)).filter((v) => v >= scope.getBoundingClientRect().left - 1));
    let row = headEl;
    while (row.parentElement && row.parentElement !== scope && scope.contains(row.parentElement)
      && row.getBoundingClientRect().width < scope.getBoundingClientRect().width * 0.8) row = row.parentElement;
    const left = Math.min(t.left, ...[...row.querySelectorAll('*')]
      .filter((e) => visible(e) && (isLeaf(e) || iconText(e)))
      .map((e) => e.getBoundingClientRect()).filter((b) => b.top < t.bottom && b.bottom > t.top).map((b) => b.left));
    if (Number.isFinite(ref) && left - ref > 12)
      add('head-align', headEl, 'рядок заголовка на ' + px(left - ref) + ' px правіше за лівий край вмісту');
  }

  // Видима рамка контролу: прозора рамка з `background-clip: padding-box` (чекбокс 16 px у зоні натиску 44 px) — зона,
  // а не вигляд. Гліф іконки-лігатури — квадрат розміру шрифту по центру своєї зони, а не рядок заввишки з шрифт.
  function seenRect(el) {
    const cs = getComputedStyle(el), r = el.getBoundingClientRect();
    if (cs.backgroundClip !== 'padding-box' || rgba(cs.borderTopColor)[3] > 0.05) return r;
    return {left: r.left + parseFloat(cs.borderLeftWidth), right: r.right - parseFloat(cs.borderRightWidth),
      top: r.top + parseFloat(cs.borderTopWidth), bottom: r.bottom - parseFloat(cs.borderBottomWidth)};
  }
  function glyphRect(el) {
    const r = el.getBoundingClientRect(), half = parseFloat(getComputedStyle(el).fontSize) / 2;
    const x = (r.left + r.right) / 2, y = (r.top + r.bottom) / 2;
    return {left: Math.max(r.left, x - half), right: Math.min(r.right, x + half), top: Math.max(r.top, y - half),
      bottom: Math.min(r.bottom, y + half)};
  }

  // 14. Невідповідність внутрішніх відступів картки й лівих країв її рядків.
  const leavesByCard = new Map();
  for (const el of all) {
    if (!isLeaf(el)) continue;
    const card = cardOf(el);
    if (!card) continue;
    if (el.closest('svg') && el.localName !== 'svg') continue;
    // Лист усередині іншого листа (іконка в кнопці) — рахуємо зовнішній.
    let outer = false;
    for (let p = el.parentElement; p && p !== card; p = p.parentElement)
      if (isLeaf(p) && p.matches(INTERACTIVE)) outer = true;
    if (outer) continue;
    // Видима межа листа: текст без власної рамки чи фону (і посилання-текст) — за чорнилом гліфів, а не за блоком,
    // що може бути вищим за текст (`min-height: 44px` у посилання-назви); кнопка з рамкою — за рамкою.
    const cs = getComputedStyle(el);
    const inked = ownText(el) && !MEDIA.has(el.localName) && sides(cs).length < 4
      && rgba(cs.backgroundColor)[3] <= 0.05;
    // Контрол без власної рамки й фону, текст якого — у вкладених елементах (рядок-`summary` групи на всю ширину
    // картки, посилання-рядок з `span`), — за вмістом: його блок із полями не видно, видно текст і значки.
    // Кнопка-значок (до 64 px, «⋯») — за своєю зоною натиску: її край і ставлять на відступ картки.
    const bare = !ownText(el) && !MEDIA.has(el.localName) && el.matches(INTERACTIVE) && sides(cs).length < 4
      && rgba(cs.backgroundColor)[3] <= 0.05 && el.getBoundingClientRect().width > 64;
    // Кнопка-значок, чию зону натиску розширено від'ємним полем (ⓘ 24 px у зоні 44 px на телефоні; поле — у самої
    // кнопки чи в обгортки, де вона єдина видима — поруч лише схована бульбашка), — за видимим значком:
    // зона виходить за відступ картки навмисно, а край, який бачить людина, — кружок значка.
    const grown = !ownText(el) && !MEDIA.has(el.localName) && el.matches(INTERACTIVE) && sides(cs).length < 4
      && rgba(cs.backgroundColor)[3] <= 0.05
      && [el, el.parentElement].some((m) => m && m !== card
        && (m === el || [...m.children].filter((k) => k.getBoundingClientRect().width > 0).length === 1)
        && (['Top', 'Right', 'Bottom', 'Left'].some((k) => parseFloat(getComputedStyle(m)['margin' + k]) < 0)
          // або вийнятою з потоку зоною з від'ємним відступом (`position: absolute; inset: -10px` — ⓘ біля бейджа в
          // рядку-картці телефона): зона заходить у поле картки, видно лише кружок значка.
          || (getComputedStyle(m).position === 'absolute'
            && ['top', 'right', 'bottom', 'left'].some((k) => parseFloat(getComputedStyle(m)[k]) < 0))));
    // Кнопка-значок у рядку тексту (ⓘ після заголовка картки чи підпису «Чекають на акаунт: 8 ⓘ») — частина рядка, як
    // посилання в абзаці: її зона натиску вища за рядок, а місце задає текст, а не кут картки.
    const iconOnly = !ownText(el) && !MEDIA.has(el.localName) && el.matches(INTERACTIVE) && sides(cs).length < 4
      && rgba(cs.backgroundColor)[3] <= 0.05 && el.getBoundingClientRect().width <= 64;
    let inLine = false;
    if (iconOnly) for (let p = el.parentElement, i = 0; p && p !== card && i < 3; p = p.parentElement, i++)
      if (ownText(p)) { inLine = true; break; }
    // Пігулка сегмента без фону поруч з активною (та сама зона, видна лише в обраної) — за своєю зоною: рамка групи
    // симетрична, хоч текст крайньої пігулки й далі від краю.
    const pill = inked && el.matches(INTERACTIVE) && [...el.parentElement.children].some((k) => k !== el
      && k.localName === el.localName && rgba(getComputedStyle(k).backgroundColor)[3] > 0.05);
    const rects = pill ? [el.getBoundingClientRect()] : inked ? (iconText(el) ? [glyphRect(el)] : textRects(el))
      : (bare || grown || inLine) ? deepRects(el) : [seenRect(el)];
    if (!rects.length) continue;
    const box = union(rects);
    // Посилання в рядку тексту не «прибите» до краю — кінець абзацу, а не контрол.
    const anchored = cs.display !== 'inline' && !inLine && (el.matches(INTERACTIVE) || MEDIA.has(el.localName)
      || rgba(cs.backgroundColor)[3] > 0.05 || sides(cs).length === 4);
    if (!leavesByCard.has(card)) leavesByCard.set(card, []);
    leavesByCard.get(card).push({el, box, anchored});
  }
  // Значок — видима частина картки, хоч і схований від читачів екрана (`aria-hidden` гліф Material, svg, плашка з
  // іконкою до 64 px): без нього лівий край рахувався від тексту після значка («ліворуч 48, праворуч 12» у плитці з
  // іконкою, порожній стан з гліфом над текстом). Значок у кнопці чи посиланні — частина контролу, рахується контрол.
  for (const el of document.body.querySelectorAll('[aria-hidden="true"]')) {
    if (SKIP_TAGS.has(el.localName) || (el.parentElement && el.parentElement.closest('[aria-hidden="true"],[inert]')))
      continue;
    if ((ignoreSel && el.closest(ignoreSel)) || !visible(el)) continue;
    const box = el.getBoundingClientRect();
    if (box.width > 64 || box.height > 64) continue;
    const card = cardOf(el);
    if (!card) continue;
    let control = false;
    for (let p = el.parentElement; p && p !== card; p = p.parentElement) if (p.matches(INTERACTIVE)) control = true;
    if (control) continue;
    if (!leavesByCard.has(card)) leavesByCard.set(card, []);
    leavesByCard.get(card).push({el, box, anchored: false, glyph: true});
  }
  // Вкладена картка — теж вміст батьківської (інакше низ списку карток рахується порожнім відступом). Так само
  // рамка всередині картки (спільна рамка пігулок сегмента, обведена група): видимий край вмісту — її рамка.
  for (const el of all) {
    if (!isCard(el) && !(sides(getComputedStyle(el)).length === 4 && !el.matches(INTERACTIVE) && !isLeaf(el)
      && visible(el) && !(ignoreSel && el.closest(ignoreSel)))) continue;
    const card = cardOf(el);
    if (!card) continue;
    if (!leavesByCard.has(card)) leavesByCard.set(card, []);
    leavesByCard.get(card).push({el, box: el.getBoundingClientRect(), anchored: false});
  }
  for (const [card, leaves] of leavesByCard) {
    if (leaves.length < 2) continue;
    const r = card.getBoundingClientRect();
    const cs = getComputedStyle(card);
    const inL = r.left + parseFloat(cs.borderLeftWidth), inR = r.right - parseFloat(cs.borderRightWidth);
    const inT = r.top + parseFloat(cs.borderTopWidth), inB = r.bottom - parseFloat(cs.borderBottomWidth);
    const u = union(leaves.map((l) => l.box));
    const gL = u.left - inL, gR = inR - u.right, gT = u.top - inT, gB = inB - u.bottom;
    if (Math.min(gL, gR, gT, gB) < -1) continue;  // вміст за межами картки — це parent-overflow
    const uneven = (a, b) => Math.abs(a - b) > Math.max(8, 0.5 * Math.min(a, b));
    const notes = [];
    const rightmost = leaves.reduce((m, l) => (l.box.right > m.box.right ? l : m));
    // Контрол у клітинці таблиці стоїть там, де його колонка (ширину задає таблиця), а не «в куті картки».
    const inColumn = (el) => { const c = el.closest('td,th'); return !!c && card.contains(c)
      && getComputedStyle(c).display === 'table-cell'; };
    // Значення пари «підпис — значення» рядка-картки (`[data-label]`: бейдж стану на лівому краї значень) стоїть там,
    // де колонка значень, а не в куті картки.
    const inPair = (el) => { const c = el.closest('[data-label]'); return !!c && card.contains(c) && c !== card; };
    // Контрол у ряду, що тече зліва (flex без justify-content і margin-left: auto, з вільним місцем праворуч), стоїть
    // там, де скінчились сусіди (кнопка «Показати» після полів фільтра), а не в куті картки.
    const inFlow = (el) => {
      for (let e = el; e && e !== card; e = e.parentElement) {
        const p = e.parentElement;
        if (!p || p === card) return false;
        const pc = getComputedStyle(p);
        if (!/flex/.test(pc.display) || /column/.test(pc.flexDirection)) continue;
        if (!/^(normal|flex-start|start|left)$/.test(pc.justifyContent) || getComputedStyle(e).marginLeft === 'auto')
          return false;
        return p.getBoundingClientRect().right - e.getBoundingClientRect().right > 8;
      }
      return false;
    };
    if (rightmost.anchored && !inColumn(rightmost.el) && !inPair(rightmost.el) && !inFlow(rightmost.el)
      && rightmost.box.left > r.left + r.width / 2 && uneven(gL, gR))
      notes.push('ліворуч ' + px(gL) + ' px, праворуч ' + px(gR) + ' px (' + sel(rightmost.el) + ')');
    // Картка, розтягнута сіткою до висоти сусідки, має законно більший низ — по вертикалі не міряємо.
    const parent = card.parentElement;
    const pcs = parent ? getComputedStyle(parent) : null;
    const stretched = pcs && /(flex|grid)/.test(pcs.display) && [...parent.children].some((s) => s !== card
      && Math.abs(s.getBoundingClientRect().top - r.top) < 2);
    if (!stretched && uneven(gT, gB)) notes.push('зверху ' + px(gT) + ' px, знизу ' + px(gB) + ' px');
    // Кутовий елемент (чекбокс угорі ліворуч, хрестик унизу праворуч) має однаковий відступ від обох країв.
    const corner = (pickX, pickY, gx, gy, name) => {
      const lx = leaves.reduce((m, l) => (pickX(l.box) < pickX(m.box) ? l : m));
      const ly = leaves.reduce((m, l) => (pickY(l.box) < pickY(m.box) ? l : m));
      const mid = (lx.box.left + lx.box.right) / 2;
      const inHalf = name.endsWith('ліворуч') ? mid < r.left + r.width / 2 : mid > r.left + r.width / 2;
      if (lx === ly && lx.anchored && inHalf && !inPair(lx.el) && uneven(gx, gy))
        notes.push(name + ' ' + sel(lx.el) + ': збоку ' + px(gx) + ' px, по вертикалі ' + px(gy) + ' px');
    };
    corner((b) => b.left, (b) => b.top, gL, gT, 'кут угорі ліворуч');
    if (!stretched) corner((b) => -b.right, (b) => -b.bottom, gR, gB, 'кут унизу праворуч');
    // Перші елементи рядків «майже» на одній лінії (3–16 px різниці) — промах вирівнювання; більший зсув —
    // свідомий відступ (текст під назвою після аватарки).
    const rows = [];
    // Значок не міряється на «майже одну лінію»: квадрат значка шапки стоїть на краю відступу, а текст рядків таблиці
    // під ним — із полем клітинки; це різні сітки, а не промах вирівнювання.
    for (const l of leaves.filter((x) => !x.glyph).sort((a, b) => a.box.top - b.box.top)) {
      const row = rows.find((rw) => l.box.top < rw.bottom - 2 && l.box.bottom > rw.top + 2);
      if (row) { row.items.push(l); row.bottom = Math.max(row.bottom, l.box.bottom); }
      else rows.push({top: l.box.top, bottom: l.box.bottom, items: [l]});
    }
    // Рядок, вирівняний по центру (пейджер на телефоні: «Показано …» і «На сторінці» — кожен по центру), не має лівого
    // краю: його початок залежить від довжини тексту, а не від сітки картки. Так само блок, поставлений по центру
    // самим собою (QR-код: `justify-self: center` у сітці картки, `margin: 0 auto`, `align-self: center` у колонці
    // flex), — його лівий край задає ширина блока, а не відступ картки.
    const autoMargin = (p, side) => { try { return String(p.computedStyleMap().get('margin-' + side)) === 'auto'; }
      catch (e) { return false; } };
    const centered = (el) => { for (let p = el; p && p !== card; p = p.parentElement) {
      const pc = getComputedStyle(p);
      if (/flex/.test(pc.display) && pc.flexDirection.startsWith('row') && pc.justifyContent === 'center') return true;
      if (pc.textAlign === 'center' && !/(flex|grid)/.test(pc.display)) return true;
      // Текст, вирівняний праворуч (причина під бейджем у куті рядка-картки), так само не має лівого краю.
      if (/^(right|end)$/.test(pc.textAlign) && !/(flex|grid)/.test(pc.display) && pc.direction === 'ltr')
        return true;
      const up = p.parentElement ? getComputedStyle(p.parentElement) : null;
      if (up && /grid/.test(up.display) && pc.justifySelf === 'center') return true;
      // Блок, притиснутий праворуч (вихідне повідомлення чату, `justify-self: end`), — лівий край за довжиною тексту.
      if (up && /grid/.test(up.display) && /^(end|flex-end|right|self-end)$/.test(pc.justifySelf)
        && pc.direction === 'ltr') return true;
      if (up && /flex/.test(up.display) && up.flexDirection.startsWith('column')
        && (pc.alignSelf === 'center' || (/^(auto|normal)$/.test(pc.alignSelf) && up.alignItems === 'center')))
        return true;
      if (!/^inline/.test(pc.display) && autoMargin(p, 'left') && autoMargin(p, 'right')) return true;
    } return false; };
    const firsts = rows.map((rw) => rw.items.reduce((m, l) => (l.box.left < m.box.left ? l : m)))
      .filter((l) => l.box.left < r.left + r.width / 2 && !centered(l.el));
    near: for (let i = 0; i < firsts.length; i++) for (let j = i + 1; j < firsts.length; j++) {
      // Клітинка таблиці стоїть на сітці колонок таблиці (поле клітинки), а смуга над нею (сегмент, пошук, пейджер) —
      // на відступі картки: це дві сітки, як значок шапки й рядки під ним, а не промах вирівнювання одного стовпця.
      if (inColumn(firsts[i].el) !== inColumn(firsts[j].el)) continue;
      const d = Math.abs(firsts[i].box.left - firsts[j].box.left);
      if (d > 3 && d <= 16) {
        notes.push('лівий край ' + sel(firsts[j].el) + ' (' + px(firsts[j].box.left - inL) + ' px) майже, але не ' +
          'збігається з ' + sel(firsts[i].el) + ' (' + px(firsts[i].box.left - inL) + ' px)');
        break near;
      }
    }
    if (notes.length) add('card-padding', card, notes.join('; '));
  }

  // 15. Вихід за колонку вмісту: шапка, дія чи плашка поза краями тіла сторінки (карток верхнього рівня
  // завширшки ≥ половини контейнера `content`). Ловить «перемикач у шапці правіше за картки» на широкому екрані.
  const rootR = contentRoot.getBoundingClientRect();
  const h1el = [...contentRoot.querySelectorAll('h1')].find((h) => visible(h) && !ignored(h));
  const bodyTop = h1el ? h1el.getBoundingClientRect().bottom : rootR.top;
  const bodyCards = all.filter((el) => contentRoot.contains(el) && isCard(el) && !cardOf(el)
    && el.getBoundingClientRect().top >= bodyTop && el.getBoundingClientRect().width >= rootR.width * 0.5
    && getComputedStyle(el).position !== 'fixed' && getComputedStyle(el).position !== 'absolute');
  if (bodyCards.length) {
    // Зона шапки: від рядка заголовка (верхня панель із дзвіночком вище — не рахується) до першої картки тіла.
    const headTop = h1el ? h1el.getBoundingClientRect().top - 8 : rootR.top;
    const headBottom = Math.min(...bodyCards.map((c) => c.getBoundingClientRect().top));
    // Колонка тіла — широкі картки й бічні картки поруч із ними (права колонка «Що означає оцінка»): вузька бічна
    // картка нижче шапки теж задає край тіла, інакше дія шапки над нею — «за краєм».
    const sideCards = all.filter((el) => contentRoot.contains(el) && isCard(el) && !cardOf(el)
      && el.getBoundingClientRect().top >= headBottom - 1
      && getComputedStyle(el).position !== 'fixed' && getComputedStyle(el).position !== 'absolute');
    const colCards = [...bodyCards, ...sideCards];
    const colL = Math.min(...colCards.map((c) => c.getBoundingClientRect().left));
    const colR = Math.max(...colCards.map((c) => c.getBoundingClientRect().right));
    const outsideCol = [];
    for (const el of all) {
      if (!contentRoot.contains(el) || cardOf(el) || isCard(el) || bodyCards.some((c) => el.contains(c))) continue;
      const er = el.getBoundingClientRect();
      if (er.bottom < headTop || er.top >= headBottom || clipper(el, 'x')) continue;
      if (outsideCol.some((o) => o.contains(el))) continue;
      if (el.closest('nav,[role="navigation"],[role="tablist"],dialog')) continue;
      let floating = false;
      for (let n = el; n && n !== contentRoot; n = n.parentElement) {
        const pos = getComputedStyle(n).position;
        if (pos === 'fixed' || pos === 'absolute') { floating = true; break; }
      }
      if (floating) continue;
      const cs = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      const boxed = sides(cs).length === 4 || rgba(cs.backgroundColor)[3] > 0.05;
      if (!(isLeaf(el) || (boxed && r.width < rootR.width * 0.9))) continue;
      const box = ownText(el) && !el.matches(INTERACTIVE) && !boxed ? union(textRects(el)) : r;
      const over = box.right - colR, under = colL - box.left;
      if (over > 2 || under > 2) {
        outsideCol.push(el);
        add('column-overflow', el, (over > 2 ? 'праворуч ' + px(over) : 'ліворуч ' + px(under)) +
          ' px за краєм карток тіла сторінки (' + px(colL - rootR.left) + '…' + px(colR - rootR.left) + ' px)');
      }
    }
  }

  // 16. Дві горизонтальні лінії поспіль без вмісту між ними (рамка рядка + рамка підсумку).
  const lines = [];
  for (const el of all) {
    const cs = getComputedStyle(el);
    const s = sides(cs);
    const r = el.getBoundingClientRect();
    if (el.localName === 'hr') { lines.push({el, y: (r.top + r.bottom) / 2, x1: r.left, x2: r.right}); continue; }
    if (s.includes('Left') && s.includes('Right')) continue;  // коробка (картка, поле), а не роздільник
    if (s.includes('Top')) lines.push({el, y: r.top, x1: r.left, x2: r.right});
    if (s.includes('Bottom')) lines.push({el, y: r.bottom, x1: r.left, x2: r.right});
  }
  const contentLeaves = all.filter(isLeaf).map((el) => (ownText(el) && !el.matches(INTERACTIVE)
    ? union(textRects(el)) : el.getBoundingClientRect())).filter((b) => b.right > b.left);
  const pairs = new Set();
  for (let i = 0; i < lines.length; i++) for (let j = 0; j < lines.length; j++) {
    const a = lines[i], b = lines[j];
    if (i === j || a.el === b.el || b.y <= a.y) continue;
    const gap = b.y - a.y;
    if (gap <= 1.5 || gap > opts.dividerGap) continue;
    const x1 = Math.max(a.x1, b.x1), x2 = Math.min(a.x2, b.x2);
    if (x2 - x1 < 0.5 * Math.min(a.x2 - a.x1, b.x2 - b.x1) || x2 - x1 < 40) continue;
    const between = contentLeaves.some((c) => c.bottom > a.y + 1 && c.top < b.y - 1 && c.right > x1 && c.left < x2);
    if (between || layer(a.el) !== layer(b.el)) continue;  // вміст прокручується під шапкою: збіг випадковий
    const key = sel(a.el) + '|' + sel(b.el);
    if (pairs.has(key)) continue;
    pairs.add(key);
    add('double-divider', b.el, 'лінія ' + sel(a.el) + ' і лінія цього елемента на відстані ' + px(gap) +
      ' px без вмісту між ними');
  }

  // 17. Порожня низька рамка (поле лише для читання без значення, «сплющений» віджет).
  for (const el of all) {
    if (el.childElementCount || ownText(el) || MEDIA.has(el.localName) || el.localName === 'hr') continue;
    if (/^(input|select|textarea)$/.test(el.localName)) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 60 || r.height > 20) continue;
    if (sides(getComputedStyle(el)).length === 4)
      add('collapsed-box', el, 'порожня рамка ' + px(r.width) + 'x' + px(r.height) + ' px');
  }

  // 18. Текст без підкладки між заголовком сторінки й першою карткою (попередження).
  const h1 = [...contentRoot.querySelectorAll('h1')].find((h) => visible(h) && !ignored(h));
  if (h1) {
    const hr = h1.getBoundingClientRect();
    const firstCard = all.filter((el) => contentRoot.contains(el) && isCard(el)
      && el.getBoundingClientRect().top >= hr.bottom && !el.contains(h1))
      .sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top)[0];
    if (firstCard) {
      const limit = firstCard.getBoundingClientRect().top;
      const loose = all.filter((el) => contentRoot.contains(el) && ownText(el) && !iconText(el)
        && !/^h[1-6]$/.test(el.localName)
        && !el.closest(INTERACTIVE + ',nav,[role="navigation"],[role="tablist"],h1,h2,h3,h4,h5,h6') && !cardOf(el)
        && (() => { const b = union(textRects(el)); return b.top >= hr.bottom - 1 && b.bottom <= limit + 1; })())
        .sort((a, b) => union(textRects(a)).top - union(textRects(b)).top);
      // Перший абзац одразу під заголовком (≤ 16 px) — підзаголовок сторінки, а не сміття.
      const lead = loose.length && union(textRects(loose[0])).top - hr.bottom <= 16 ? loose[0] : null;
      const shown = [];
      for (const el of loose) {
        if (lead && (el === lead || lead.contains(el))) continue;
        if (shown.some((s) => s.contains(el) || el.contains(s))) continue;
        shown.push(el);
        add('loose-text', el, '«' + el.textContent.trim().replace(/\s+/g, ' ').slice(0, 60) +
          '» між заголовком і першою карткою ' + sel(firstCard) + ' без підкладки');
      }
    }
  }

  // 19. Правила проєкту з конфігу (`rules`): заборонені елементи, посилання й тексти на сторінці.
  for (const rule of opts.rules) {
    const why = (rule.id ? rule.id + ': ' : '') + (rule.why || '');
    if (rule.absent) for (const el of document.querySelectorAll(rule.absent))
      if (!ignored(el) && visible(el)) add('rule', el, 'є «' + rule.absent + '» — ' + why);
    if (rule.links_not_to) {
      const re = new RegExp(rule.links_not_to);
      for (const a of document.querySelectorAll('a[href]')) {
        if (ignored(a) || !visible(a) || (rule.within && !a.closest(rule.within))) continue;
        if (rule.except && a.closest(rule.except)) continue;
        const u = new URL(a.getAttribute('href'), location.href);
        if (u.origin === location.origin && re.test(u.pathname + u.search))
          add('rule', a, 'посилання на ' + u.pathname + ' — ' + why);
      }
    }
    if (rule.text_absent) {
      const re = new RegExp(rule.text_absent, 'u');
      for (const el of document.querySelectorAll(rule.within || 'h1')) {
        if (ignored(el) || !visible(el) || (rule.except && el.closest(rule.except))) continue;
        const m = (el.innerText || '').match(re);
        if (m) add('rule', el, 'текст «' + m[0] + '» — ' + why);
      }
    }
    if (rule.own_text_absent) {
      const re = new RegExp(rule.own_text_absent, 'u' + (rule.flags || ''));
      for (const el of all) {
        if (iconText(el) || (rule.within && !el.closest(rule.within))) continue;
        if (rule.except && el.closest(rule.except)) continue;
        const field = /^(textarea|input|select)$/.test(el.localName);
        if (field && (!rule.fields || /^(checkbox|radio|submit|button|file|password)$/.test(el.type))) continue;
        const value = el.localName === 'select' ? [...el.selectedOptions].map((o) => o.text).join(' ') : el.value;
        const nodes = [...el.childNodes].filter((n) => n.nodeType === 3);
        const text = (field ? value : nodes.map((n) => n.textContent).join(' '))
          .trim().replace(/\s+/g, ' ');
        const m = text.match(re);
        if (m) add('rule', el, (field ? 'значення поля «' : 'текст «') + (m[0] || text).slice(0, 80) + '» — ' + why);
      }
    }
  }
  return out;
}
"""


class ConfigError(Exception):
    """Конфіг або профіль не дають зібрати матрицю."""


class StandError(ConfigError):
    """Сервер стенду не віддав сторінку чи її ресурс на рівні з'єднання — повторити комбінацію, а не міряти."""


# Збої з'єднання з сервером стенду (а не відповіді сторінки): під `--jobs N` черга з'єднань `runserver` (10)
# переповнюється й Windows відповідає RST — сторінка без стилів і скриптів, а це не дефект розмітки.
STAND_NET_ERRORS = (
    "ERR_CONNECTION_REFUSED",
    "ERR_ADDRESS_IN_USE",
    "ERR_CONNECTION_RESET",
    "ERR_CONNECTION_CLOSED",
    "ERR_CONNECTION_ABORTED",
    "ERR_EMPTY_RESPONSE",
)
STAND_RETRIES = 3


def profile_widths(root: Path) -> list[int]:
    """Ширини з рядка профілю `dev/docs/WORKFLOW.md`: числа до першої дужки (`390 / 820 / 1440 (телефон …)`)."""
    path = root / PROFILE
    if not path.is_file():
        raise ConfigError(f"ширин немає в конфігу, а {PROFILE.as_posix()} не знайдено")
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(PROFILE_WIDTHS):
            head = line[len(PROFILE_WIDTHS) :].split("(")[0]
            widths = [int(x) for x in re.findall(r"\d{3,4}", head)]
            if widths:
                return widths
            raise ConfigError(f"у профілі «{line.strip()}» немає ширин: задати `widths` у конфігу")
    raise ConfigError(f"ширин немає ні в конфігу, ні в профілі ({PROFILE_WIDTHS.strip('- ')})")


def load_config(path: Path, root: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigError(f"немає конфігу {path} (формат — у docstring скрипта)")
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ConfigError(f"{path}: не JSON ({exc})") from exc
    if not isinstance(cfg.get("pages"), dict) or not cfg["pages"]:
        raise ConfigError("у конфігу немає `pages` (назва → шлях)")
    if not cfg.get("base_url"):
        raise ConfigError("у конфігу немає `base_url`")
    cfg.setdefault("languages", [])
    cfg.setdefault("themes", [])
    cfg.setdefault("lang", {})
    cfg.setdefault("theme", {})
    cfg.setdefault("spacing", {})
    cfg.setdefault("phone", {})
    cfg.setdefault("ignore", [])
    cfg.setdefault("mock", [])
    cfg.setdefault("rules", [])
    for i, rule in enumerate(cfg["rules"]):
        if not isinstance(rule, dict) or not rule.get("pages"):
            raise ConfigError(f"rules[{i}]: потрібне поле `pages` (регулярний вираз за назвою сторінки)")
        if not any(rule.get(k) for k in ("absent", "links_not_to", "text_absent", "own_text_absent")):
            raise ConfigError(f"rules[{i}]: потрібне одне з `absent`, `links_not_to`, `text_absent`, `own_text_absent`")
        if isinstance(rule["pages"], list):
            unknown = [p for p in rule["pages"] if p not in cfg["pages"]]
            if unknown:
                raise ConfigError(f"rules[{i}].pages: немає в `pages`: {', '.join(unknown[:5])}")
            continue
        try:
            re.compile(rule["pages"])
        except re.error as exc:
            raise ConfigError(f"rules[{i}].pages: не регулярний вираз ({exc})") from exc
    cfg.setdefault("allow", [])
    for i, item in enumerate(cfg["allow"]):
        if not isinstance(item, dict) or not item.get("why") or not item.get("id"):
            raise ConfigError(f"allow[{i}]: потрібні `id` і `why` (обґрунтування винятку, доказ — кроп)")
        if not any(item.get(k) for k in ("types", "pages", "selector", "value")):
            raise ConfigError(f"allow[{i}]: потрібне хоча б одне з `types`, `pages`, `selector`, `value`")
        for key in ("pages", "selector", "value"):
            try:
                re.compile(item.get(key) or "")
            except re.error as exc:
                raise ConfigError(f"allow[{i}].{key}: не регулярний вираз ({exc})") from exc
    cfg.setdefault("states", {})
    for state, pattern in cfg["states"].items():
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ConfigError(f"states.{state}: не регулярний вираз ({exc})") from exc
    cfg.setdefault("default_state", "filled")
    cfg.setdefault("phone_max", DEFAULT_PHONE_MAX)
    cfg.setdefault("height", DEFAULT_HEIGHT)
    if not cfg.get("widths"):
        cfg["widths"] = profile_widths(root)
    return cfg


def pick(values: list, wanted: str | None, what: str) -> list:
    """Звузити список значень матриці до `--pages/--langs/...`; невідоме значення — помилка, а не тиша."""
    if not wanted:
        return list(values)
    chosen = [w.strip() for w in wanted.split(",") if w.strip()]
    known = [str(v) for v in values]
    unknown = [w for w in chosen if w not in known]
    if unknown:
        raise ConfigError(f"невідомі {what}: {', '.join(unknown)}; у конфігу: {', '.join(known) or '—'}")
    return [v for v in values if str(v) in chosen]


def page_rules(cfg: dict, page_name: str) -> list[dict]:
    """Правила конфігу для сторінки: `pages` — список назв або регулярний вираз за назвою."""
    return [
        rule
        for rule in cfg.get("rules", [])
        if (page_name in rule["pages"] if isinstance(rule["pages"], list) else re.search(rule["pages"], page_name))
    ]


def page_state(cfg: dict, page_name: str) -> str:
    """Стан даних сторінки (`empty`, `filled`, `many`, `error` …): перший регулярний вираз `states`, що збігся з
    назвою ключа; інакше `default_state`. Стан — вимір матриці: порожня й переповнена сторінка — різні сторінки."""
    for state, pattern in cfg.get("states", {}).items():
        if re.search(pattern, page_name):
            return state
    return cfg.get("default_state", "filled")


def allow_id(cfg: dict, defect: dict) -> str | None:
    """Id винятку `allow`, під який підпадає запис (усі задані поля збіглися), або None."""
    for item in cfg.get("allow", []):
        types = item.get("types")
        if types and defect["type"] not in ([types] if isinstance(types, str) else types):
            continue
        if item.get("pages") and not re.search(item["pages"], defect.get("page", "")):
            continue
        if item.get("selector") and not re.search(item["selector"], defect.get("selector", "")):
            continue
        if item.get("value") and not re.search(item["value"], str(defect.get("value", ""))):
            continue
        return item["id"]
    return None


def by_state(items: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for d in items:
        counts[d.get("state", "")] = counts.get(d.get("state", ""), 0) + 1
    return counts


def page_url(cfg: dict, path: str, lang: str | None) -> str:
    prefix = ""
    if lang is not None:
        prefix = cfg["lang"].get("path", {}).get(lang, lang)
    path = path.replace("{lang}", prefix)
    if re.match(r"^https?://", path):
        return path
    return cfg["base_url"].rstrip("/") + "/" + path.lstrip("/")


def init_script(cfg: dict, lang: str | None, theme: str | None) -> str:
    """JS до першого скрипта сторінки: мова й тема в `localStorage`, атрибут теми на `<html>`."""
    lines = []
    store_lang = cfg["lang"].get("storage")
    if lang is not None and store_lang:
        lines.append(f"localStorage.setItem({json.dumps(store_lang)}, {json.dumps(lang)});")
    store_theme = cfg["theme"].get("storage")
    if theme is not None and store_theme:
        lines.append(f"localStorage.setItem({json.dumps(store_theme)}, {json.dumps(theme)});")
    body = "try{" + "".join(lines) + "}catch(e){}"
    attr = cfg["theme"].get("attribute")
    if theme is not None and attr:
        set_attr = f"document.documentElement.setAttribute({json.dumps(attr)}, {json.dumps(theme)})"
        body += (
            f"if(document.documentElement){{{set_attr}}}"
            f"document.addEventListener('DOMContentLoaded',()=>{{{set_attr}}});"
        )
    return body


def safe_name(text: str) -> str:
    return re.sub(r"[^\w.-]+", "_", text)[:60].strip("_") or "el"


def crop(page: Any, selector: str, path: Path) -> bool:
    try:
        loc = page.locator(selector).first
        if loc.count() == 0:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        loc.screenshot(path=str(path), timeout=5000)
        return True
    except Exception:  # кроп — допомога, а не перевірка: збій не валить прогін
        return False


def mock_handler(mock: dict) -> Any:
    """Обробник `route` для запису `mock` конфігу: фіксована JSON-відповідь."""
    status = int(mock.get("status", 200))
    body = json.dumps(mock.get("json", {}), ensure_ascii=False)

    def handle(route: Any) -> None:
        route.fulfill(status=status, body=body, content_type="application/json")

    return handle


def run_combo(browser: Any, cfg: dict, combo: dict, args: argparse.Namespace) -> tuple[list[dict], list[str]]:
    """Одна комбінація сторінка × мова × тема × ширина: дефекти й записані PNG."""
    page_name, lang, theme, width = combo["page"], combo["lang"], combo["theme"], combo["width"]
    scheme = "dark" if theme is not None and "dark" in str(theme).lower() else "light"
    phone = width <= int(cfg["phone_max"])
    ctx = browser.new_context(
        viewport={"width": width, "height": int(cfg["height"])},
        color_scheme=scheme,
        locale=lang if lang else None,
        # Анімація появи блоків (`opacity: 0` до прокрутки) ховала все нижче першого екрана: такі блоки не мірялись
        # (`visible()` їх відкидає) і виходили порожніми на `--crop body`. Зменшений рух —
        # блоки одразу в кінцевому стані.
        reduced_motion="reduce",
        # На телефонній ширині сервер має бачити телефон, а не «вузький ПК»: інакше міряється сторінка, якої телефон
        # не отримує (25 записів замість 10).
        user_agent=(cfg["phone"].get("user_agent") or PHONE_USER_AGENT) if phone else None,
    )
    url = page_url(cfg, cfg["pages"][page_name], lang)
    cookie = cfg["lang"].get("cookie")
    # Кука — на весь сайт: з повною адресою Playwright обмежив би її шляхом сторінки входу стенду (`/__ui/login/…/`), і
    # на сторінку після переадресації вона б не пішла.
    site = re.match(r"^https?://[^/]+", url).group(0) + "/"
    if lang is not None and cookie:
        ctx.add_cookies([{"name": cookie, "value": lang, "url": site}])
    if phone and cfg["phone"].get("cookies"):
        ctx.add_cookies([{"name": k, "value": str(v), "url": site} for k, v in cfg["phone"]["cookies"].items()])
    ctx.add_init_script(init_script(cfg, lang, theme))
    for mock in cfg["mock"]:
        ctx.route(mock["url"], mock_handler(mock))
    page = ctx.new_page()
    found: list[dict] = []
    image_fail: list[str] = []
    origin = re.match(r"^https?://[^/]+", cfg["base_url"]).group(0)
    stand_fail: list[str] = []

    def on_console(msg: Any) -> None:
        if msg.type == "error":
            where = (msg.location or {}).get("url") or ""
            found.append({"type": "console-error", "selector": "console", "value": f"{msg.text[:300]} {where}".strip()})

    def on_response(resp: Any) -> None:
        if resp.request.resource_type == "image" and resp.status >= 400:
            image_fail.append(f"{resp.url} ({resp.status})")

    def on_failed(req: Any) -> None:
        if req.url.startswith(origin) and any(code in (req.failure or "") for code in STAND_NET_ERRORS):
            stand_fail.append(f"{req.url} ({req.failure})")
        if req.resource_type == "image":
            image_fail.append(f"{req.url} ({req.failure or 'збій'})")

    page.on("console", on_console)
    page.on(
        "pageerror",
        lambda exc: found.append({"type": "console-error", "selector": "pageerror", "value": str(exc)[:300]}),
    )
    page.on("response", on_response)
    page.on("requestfailed", on_failed)
    try:
        resp = page.goto(url, wait_until="load", timeout=30000)
    except Exception as exc:
        ctx.close()
        if any(code in str(exc) for code in STAND_NET_ERRORS):
            raise StandError(f"{url}: стенд не віддав сторінку ({str(exc).splitlines()[0][:200]})") from exc
        raise ConfigError(f"{url}: сторінка не відкрилась ({exc})") from exc
    if resp is not None and resp.status >= 400:
        ctx.close()
        raise ConfigError(f"{url}: HTTP {resp.status} — перевірити `pages` і `base_url`")
    try:
        page.wait_for_load_state("networkidle", timeout=5000)
    except Exception as exc:  # довгі з'єднання (SSE, поллінг) — міряємо після load
        print(f"WARN {url}: мережа не затихла за 5 с ({type(exc).__name__}), міряю після load", file=sys.stderr)
    page.evaluate("document.fonts ? document.fonts.ready.then(() => true) : true")
    if stand_fail:
        ctx.close()
        raise StandError(f"{url}: стенд не віддав ресурс {stand_fail[0]}")
    opts = {
        "ignore": cfg["ignore"],
        "phoneMax": int(cfg["phone_max"]),
        "minTarget": MIN_TARGET,
        "spacing": cfg["spacing"],
        "lang": lang or "",
        "content": cfg.get("content") or "",
        "dividerGap": int(cfg.get("divider_gap", DIVIDER_GAP)),
        "rules": page_rules(cfg, page_name),
    }
    kind = (resp.headers.get("content-type") or "").split(";")[0].strip().lower() if resp is not None else ""
    if kind and kind not in ("text/html", "application/xhtml+xml"):
        found.append({"type": "blank-page", "selector": "html", "value": f"відповідь {kind}, а не HTML"})
    else:
        found.extend(page.evaluate(CHECKS_JS, opts))
    shown = {d["value"].split(" ")[0] for d in found if d["type"] == "broken-image"}
    for item in image_fail:
        if item.split(" ")[0] not in shown:
            found.append({"type": "broken-image", "selector": "network", "value": item})

    tag = f"{page_name}__{lang or '-'}-{theme or '-'}-{width}"
    png: list[str] = []
    out_dir = Path(args.out)
    if args.crop:
        path = out_dir / f"{tag}__crop-{safe_name(args.crop)}.png"
        if crop(page, args.crop, path):
            png.append(path.as_posix())
        else:
            print(f"WARN {tag}: селектор {args.crop!r} не знайдено, кроп не записано", file=sys.stderr)
    budget = args.defect_crops - args.crops_done
    for d in found:
        if budget <= 0:
            break
        if d["selector"] in ("console", "pageerror", "network", "html"):
            continue
        path = out_dir / f"{tag}__{d['type']}-{safe_name(d['selector'])}.png"
        if crop(page, d["selector"], path):
            png.append(path.as_posix())
            d["png"] = path.as_posix()
            budget -= 1
            args.crops_done += 1
    ctx.close()
    state = page_state(cfg, page_name)
    for d in found:
        d.update({"page": page_name, "state": state, "lang": lang, "theme": theme, "width": width})
    return found, png


def run_sharded(argv: list[str], pages: list[str], jobs: int, langs: list[str | None] | None = None) -> int:
    """`--jobs N`: сторінки діляться між N дочірніми процесами цього ж скрипта, їхній JSON зводиться в один.

    Мови йдуть по черзі — одна мова на всі процеси одночасно: стенд, що тримає мову в профілі користувача (вхід стенду
    під роллю записує її), інакше перемикає мову сторінці сусіднього процесу під тією ж роллю посеред завантаження.
    """
    import subprocess  # noqa: PLC0415 — потрібен лише для паралельного прогону

    drop = {"--jobs", "--pages", "--match", "--langs"}
    rest: list[str] = []
    skip = False
    for item in argv:
        if skip:
            skip = False
            continue
        name = item.split("=", 1)[0]
        if name in drop:
            skip = "=" not in item
            continue
        rest.append(item)
    shards = [pages[i::jobs] for i in range(jobs) if pages[i::jobs]]
    batches = [[*rest, "--langs", lang] if lang else rest for lang in (langs or [None])]
    merged: dict[str, Any] = {"defects": [], "warnings": [], "errors": [], "omitted": {}, "png": [], "allowed": {}}
    combos = 0
    code = 0

    def add_allowed(part: dict[str, int]) -> None:
        for key, n in part.items():
            merged["allowed"][key] = merged["allowed"].get(key, 0) + n

    def run_batch(args: list[str]) -> list[subprocess.Popen]:
        return [
            subprocess.Popen(  # noqa: S603 — той самий скрипт тим самим інтерпретатором
                [sys.executable, str(Path(__file__).resolve()), *args, "--pages", ",".join(shard)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            for shard in shards
        ]

    def in_order():  # наступна мова стартує, лише коли всі процеси попередньої вже віддали результат
        for batch in batches:
            yield from run_batch(batch)

    for proc in in_order():
        out, err = proc.communicate()
        if err.strip():
            print(err.strip(), file=sys.stderr)
        text = out.strip()
        m = re.search(r"= (\d+)\)", text.splitlines()[0]) if text.startswith("OK") else None
        if m:
            combos += int(m.group(1))
            a = re.search(r"винятки allow: (\{.*\})", text.splitlines()[0])
            if a:
                add_allowed(json.loads(a.group(1)))
            continue
        try:
            part = json.loads(text)
        except ValueError:
            merged["errors"].append(f"процес без JSON (код {proc.returncode}): {text[:300]}")
            code = 2
            continue
        combos += int(re.search(r"= (\d+)$", part["matrix"]).group(1))
        for key in ("defects", "warnings", "errors", "png"):
            merged[key].extend(part.get(key, []))
        for key, n in part.get("omitted", {}).items():
            merged["omitted"][key] = merged["omitted"].get(key, 0) + n
        add_allowed(part.get("allowed", {}))
        code = max(code, proc.returncode)
    matrix = f"{len(pages)} стор. у {len(shards)} процесах = {combos} комбінацій"
    if not any(merged[k] for k in ("defects", "warnings", "errors", "omitted")):
        extra = f"; винятки allow: {json.dumps(merged['allowed'], ensure_ascii=False)}" if merged["allowed"] else ""
        print(f"OK ui_check: дефектів немає ({matrix}){extra}")
        return 0
    order = ("type", "page", "state", "lang", "theme", "width", "selector", "value", "png")

    def rows(items: list[dict]) -> str:
        return ",\n".join(json.dumps({k: d[k] for k in order if k in d}, ensure_ascii=False) for d in items)

    head = json.dumps(
        {
            "matrix": matrix,
            "count": len(merged["defects"]),
            "warn_count": len(merged["warnings"]),
            "by_state": by_state(merged["defects"]),
            "allowed": merged["allowed"],
            "omitted": merged["omitted"],
            "png": merged["png"],
            "errors": merged["errors"],
        },
        ensure_ascii=False,
    )
    print(
        head[:-1]
        + ', "defects": [\n'
        + rows(merged["defects"])
        + '\n], "warnings": [\n'
        + rows(merged["warnings"])
        + "\n]}"
    )
    return 2 if merged["errors"] else (1 if merged["defects"] or merged["omitted"] else 0)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Перевірка UI без картинок (дефекти — JSON).")
    parser.add_argument("--root", type=Path, default=ROOT, help="корінь проєкту (для конфігу й профілю)")
    parser.add_argument("--config", type=Path, help="конфіг (за замовчуванням dev/tools/ui_check.json)")
    parser.add_argument("--base-url", help="замінити base_url конфігу")
    parser.add_argument("--pages", help="лише ці сторінки (назви з конфігу через кому) — зачеплені правкою")
    parser.add_argument("--match", help="лише сторінки, чия назва збігається з регулярним виразом (група: '@admin$')")
    parser.add_argument("--states", help="лише сторінки цих станів даних (через кому: empty,filled,many …)")
    parser.add_argument("--types", help="лише ці типи дефектів (через кому); за замовчуванням усі")
    parser.add_argument("--jobs", type=int, default=1, help="паралельних процесів (сторінки діляться між ними)")
    parser.add_argument("--langs", help="лише ці мови")
    parser.add_argument("--themes", help="лише ці теми")
    parser.add_argument("--widths", help="лише ці ширини")
    parser.add_argument("--crop", help="CSS-селектор: кроп елемента в кожній комбінації (PNG)")
    parser.add_argument("--defect-crops", type=int, default=0, help="кропи перших N дефектів (PNG); 0 — без PNG")
    parser.add_argument("--out", default="dev/ui_check", help="тека для PNG (лише з --crop/--defect-crops)")
    parser.add_argument("--limit", type=int, default=20, help="записів на тип у комбінації (решта — в omitted)")
    args = parser.parse_args(argv)
    args.crops_done = 0
    root = args.root.resolve()
    if not Path(args.out).is_absolute():
        args.out = str(root / args.out)

    try:
        cfg = load_config(args.config or root / CONFIG, root)
        if args.base_url:
            cfg["base_url"] = args.base_url
        pages = pick(list(cfg["pages"]), args.pages, "сторінки")
        if args.match:
            try:
                pages = [p for p in pages if re.search(args.match, p)]
            except re.error as exc:
                raise ConfigError(f"--match: не регулярний вираз ({exc})") from exc
            if not pages:
                raise ConfigError(f"--match {args.match!r}: жодна сторінка конфігу не збігається")
        if args.states:
            wanted = {s.strip() for s in args.states.split(",") if s.strip()}
            pages = [p for p in pages if page_state(cfg, p) in wanted]
            if not pages:
                raise ConfigError(f"--states {args.states!r}: жодної сторінки цих станів (поле `states` конфігу)")
        types = set(pick(list(TYPES), args.types, "типи"))
        langs = pick(cfg["languages"], args.langs, "мови") or [None]
        themes = pick(cfg["themes"], args.themes, "теми") or [None]
        widths = [int(w) for w in pick(cfg["widths"], args.widths, "ширини")]
    except ConfigError as exc:
        print(f"ПОМИЛКА {exc}", file=sys.stderr)
        return 2

    if args.jobs > 1 and len(pages) > 1:
        return run_sharded(argv if argv is not None else sys.argv[1:], pages, args.jobs, langs)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(
            "ПОМИЛКА Playwright не встановлений: pip install playwright && playwright install chromium", file=sys.stderr
        )
        return 2

    defects: list[dict] = []
    warnings: list[dict] = []
    errors: list[str] = []
    omitted: dict[str, int] = {}
    allowed: dict[str, int] = {}
    png: list[str] = []
    combos = [
        {"page": p, "lang": lang, "theme": t, "width": w}
        for p in pages
        for lang in langs
        for t in themes
        for w in widths
    ]
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as exc:  # браузер не встановлений — не ковтати мовчки
            print(f"ПОМИЛКА Chromium не запускається: {exc} (playwright install chromium)", file=sys.stderr)
            return 2
        try:
            for combo in combos:
                # Сторінка не відкрилась — помилка цієї сторінки, а прогін іде далі (повний прогін не губить решту).
                try:
                    for attempt in range(STAND_RETRIES + 1):
                        try:
                            found, shots = run_combo(browser, cfg, combo, args)
                            break
                        except StandError as exc:
                            if attempt == STAND_RETRIES:
                                raise
                            print(f"WARN {exc} — повтор {attempt + 1}/{STAND_RETRIES}", file=sys.stderr)
                            time.sleep(1.0 + attempt)
                except ConfigError as exc:
                    errors.append(str(exc))
                    print(f"ПОМИЛКА {exc}", file=sys.stderr)
                    continue
                png.extend(shots)
                per_type: dict[str, int] = {}
                for d in found:
                    if d["type"] not in types:
                        continue
                    aid = allow_id(cfg, d)
                    if aid:  # підтверджений очима задуманий дизайн — рахуємо, але не друкуємо
                        allowed[aid] = allowed.get(aid, 0) + 1
                        continue
                    per_type[d["type"]] = per_type.get(d["type"], 0) + 1
                    if per_type[d["type"]] > args.limit:
                        omitted[d["type"]] = omitted.get(d["type"], 0) + 1
                    elif d["type"] in WARN_TYPES:
                        warnings.append(d)
                    else:
                        defects.append(d)
        finally:
            browser.close()

    matrix = f"{len(pages)} стор. × {len(langs)} мов × {len(themes)} тем × {len(widths)} ширин = {len(combos)}"
    if not defects and not omitted and not warnings and not errors:
        extra = f"; PNG: {len(png)}" if png else ""
        if allowed:
            extra += f"; винятки allow: {json.dumps(allowed, ensure_ascii=False)}"
        print(f"OK ui_check: дефектів немає ({matrix}){extra}")
        return 0
    order = ("type", "page", "state", "lang", "theme", "width", "selector", "value", "png")

    def rows(items: list[dict]) -> str:
        return ",\n".join(json.dumps({k: d[k] for k in order if k in d}, ensure_ascii=False) for d in items)

    head = json.dumps(
        {
            "matrix": matrix,
            "count": len(defects),
            "warn_count": len(warnings),
            "by_state": by_state(defects),
            "allowed": allowed,
            "omitted": omitted,
            "png": png,
            "errors": errors,
        },
        ensure_ascii=False,
    )
    print(head[:-1] + ', "defects": [\n' + rows(defects) + '\n], "warnings": [\n' + rows(warnings) + "\n]}")
    if errors:
        return 2
    return 1 if defects or omitted else 0


if __name__ == "__main__":
    sys.exit(main())
