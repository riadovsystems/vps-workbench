# Search Console, GA4 і швидкість сторінок

[English](seo.md) | Українська

`dev/tools/seo/seo.py` збирає для ваших сайтів:

- із **Search Console**: за якими запитами й на які сторінки вас знаходять, чи проіндексована сторінка, карти сайту;
- із **Google Analytics 4**: візити, канали, сторінки входу, ключові події, країни;
- **швидкість сторінок**: із PageSpeed Insights або заміром у локальному браузері.

Доступ до Google — **лише на читання**: інструмент просить `webmasters.readonly` і `analytics.readonly` і нічого у ваших
акаунтах змінити не може.

Потрібні акаунт Google, у якого ваш сайт є в Search Console, і Python 3.12 або новіший. Налаштування — один візит у
Google Cloud. Назви меню й кнопок — з документації Google станом на грудень 2026.

## 1. Установити

З кореня репо, в окремому середовищі:

```bash
python -m venv dev/tools/seo/.venv
source dev/tools/seo/.venv/bin/activate          # Windows PowerShell: dev\tools\seo\.venv\Scripts\Activate.ps1
python -m pip install -r dev/tools/seo/requirements.txt
```

## 2. Проєкт Google Cloud і клієнт входу

За клієнтом Google знає, яка програма просить ваші дані. Оберіть один із двох шляхів.

**Лише ви, один акаунт Google (найкоротше).** Відкрийте
[сторінку Personal mode](https://console.cloud.google.com/auth/overview/personal). Створіть новий проєкт (або виберіть
наявний у режимі Personal), тип застосунку — **Desktop app**, прийміть умови, натисніть **Continue**, далі
**Download JSON**. Увійти на кроці 5 треба тим самим акаунтом, що створив проєкт.

**Інший випадок** (акаунт фірми або кілька акаунтів):

1. У [Google Cloud console](https://console.cloud.google.com/): Menu > **IAM & Admin** > **Create a Project**, далі
   **Create**.
2. Menu > **Google Auth platform** > **Branding** > **Get Started**. Назва застосунку й пошта підтримки, аудиторія,
   контактна пошта, згода з політикою даних, **Create**.
3. Аудиторія **Internal** доступна організаціям Google Workspace і пускає лише їхніх учасників. Якщо **External** —
   відкрийте **Audience** і або додайте себе в **Test users**, або натисніть **Publish app**. Поки стан застосунку
   **Testing**, вхід перестає діяти **через 7 днів**. Опублікований, але не перевірений Google застосунок показує під час
   входу попередження «unverified app».
4. Menu > **Google Auth platform** > **Clients** > **Create Client**. Тип **Desktop app**, назва, **Create**. JSON
   завантажте одразу: секрет показують лише під час створення.

## 3. Увімкнути API

У тому самому проєкті: Menu > **APIs & Services** > **Library**. Знайдіть кожен API, відкрийте й натисніть **Enable**:

| API | Навіщо |
|-----|--------|
| Google Search Console API | `sites`, `export`, `inspect`, `sitemaps` |
| Google Analytics Data API | `ga4 report` |
| Google Analytics Admin API | `ga4 properties`, `ga4 key-events list`, пошук властивості сайту |
| PageSpeed Insights API | лише якщо хочете ключ для `pagespeed`, крок 8 |

Без GA4 два API Analytics можна пропустити.

## 4. Покласти файл клієнта

Завантажений JSON збережіть як `client.json` тут, поза репо:

| Система | Шлях |
|---------|------|
| Linux, macOS | `~/.config/vps-workbench/seo/client.json` |
| Windows | `%USERPROFILE%\.config\vps-workbench\seo\client.json` |

Інше місце — змінна `SEO_CLIENT`.

Акаунт, яким входите, має бачити дані:

- **Search Console:** сайт доданий як ресурс (ресурс-домен підтверджують записом у DNS). До чужого ресурсу власник додає
  вас: **Settings** > **Users and permissions** > **Add user**.
- **GA4:** **Admin**, у розділі **Property** — **Property access management**; досить ролі **Viewer**.

## 5. Увійти

```bash
python dev/tools/seo/seo.py auth
```

Відкриється браузер. Виберіть акаунт і дозвольте **обидва** доступи. Токен збережеться як `token.json` поруч із клієнтом
(інше місце — `SEO_TOKEN`), а команда покаже ресурси, які він бачить. Токен — це пароль до вашої статистики: нікому не
пересилайте й не кладіть у репо.

На сервері без браузера виконайте `auth` на своєму комп'ютері й скопіюйте `token.json` у той самий шлях на сервері з
правами `600`.

## 6. Записати свої сайти

```bash
cp dev/tools/seo/sites.example.txt dev/tools/seo/sites.txt
```

Впишіть у `sites.txt` свої домени, по одному в рядку. Git цей файл не бачить. Коли сайт не названо, команди беруть сайти
звідси.

## 7. Перший звіт

```bash
python dev/tools/seo/seo.py export --days 28
python dev/tools/seo/seo.py ga4 report
```

`export` пише `data/seo/<сайт>/<дата>/`: `query.csv`, `page.csv`, `country.csv`, `device.csv`, `query+page.csv`,
`query+country.csv`. Почніть із `query+page.csv`: за якими запитами яка сторінка, з кліками, показами й середньою
позицією. Дані запізнюються приблизно на три дні, а в нового ресурсу перші дні порожньо.

`ga4 report` друкує таблиці й зберігає їх у `ga4.json`. Властивість шукається за адресою її вебпотоку; якщо не знайшлась —
візьміть номер із `ga4 properties` і передайте `--host example.com --property 123456789`.

`data/` у git не потрапляє. Інше місце — `SEO_DATA`.

## 8. Швидкість сторінок

```bash
python dev/tools/seo/seo.py pagespeed                                     # головні сторінки сайтів зі списку
python dev/tools/seo/seo.py pagespeed --sitemap https://example.com/sitemap.xml
python -m playwright install chromium                                     # один раз, для `lab`
python dev/tools/seo/seo.py lab https://example.com/                      # без Google, у локальному браузері
```

`pagespeed` входу не потребує. Ключ **необов'язковий**: без нього квота спільна на всіх і часто вичерпана (помилка 429).
Щоб отримати: Menu > **APIs & Services** > **Credentials** > **Create credentials** > **API key**, обмежте його
**PageSpeed Insights API**, **Create**. Далі скопіюйте `dev/tools/seo/.env.example` у `dev/tools/seo/.env` і впишіть ключ
після `PSI_KEY=`, або задайте змінну `PSI_KEY`.

## Решта команд

```bash
python dev/tools/seo/seo.py sites
python dev/tools/seo/seo.py inspect https://example.com/some-page
python dev/tools/seo/seo.py sitemaps
python dev/tools/seo/seo.py ga4 properties
python dev/tools/seo/seo.py ga4 key-events list --host example.com
python dev/tools/seo/seo.py export --site example.com --days 90
```

## Коли не працює

| Бачите | Що зробити |
|--------|------------|
| «Немає токена», «Немає OAuth-клієнта» | кроки 2, 4 і 5 |
| «API не ввімкнено» (403) | крок 3, далі кілька хвилин зачекати |
| «не має доступу» (403), «Немає ресурсу» | дайте акаунту доступ, крок 4; `sites` показує, що він бачить |
| «Google не прийняв токен» щотижня | застосунок у стані Testing, крок 2 |
| зник клієнт входу | Google видаляє клієнти, якими не користувались пів року (пише за 30 днів); створіть новий |

## Що перевірено

Команди без клієнта, токена чи списку сайтів і тести на вигаданих відповідях (`python tests/check_seo.py`).
**Не перевірено:** справжній вхід і справжні запити до Google з цього репо, самі сторінки консолі (лише документація про
них), Linux і macOS.
