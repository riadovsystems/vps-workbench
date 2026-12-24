# Сервер

[English](server.md) | Українська

Від чистого VPS до працюючого сайту і що за цим стоїть. Потрібні сервер з Ubuntu 24.04 або новішою, домен і ключ SSH. Щоб спершу
спробувати на своєму комп'ютері, переходьте до розділу [На ноутбуці](#на-ноутбуці).

## Що запускається

| Сервіс | Навіщо | Коли |
|--------|--------|------|
| `nginx` | приймає всіх відвідувачів, віддає статичні файли, решту передає далі | завжди |
| `postgres` | PostgreSQL | завжди |
| `redis` | кеш, черги, стан ботів | завжди |
| `apache`, `php` | сайти на PHP, з `.htaccess` | профіль `php` |
| `mysql` | MySQL | профіль `mysql` |
| `phpmyadmin` | MySQL у браузері; запускає й `mysql` | профіль `phpmyadmin` |
| `pgadmin` | PostgreSQL у браузері | профіль `pgadmin` |
| `cloudflared` | сайти без відкритих портів, через Cloudflare | профіль `tunnel` |
| `fail2ban` | блокує тих, хто підбирає паролі; лише сервер із Linux | профіль `fail2ban` |
| `api`, `service_bot` | [сповіщення](notifications.uk.md) у ваш Telegram | профіль `notify` |
| `service_bot_monitor` | каже, коли якийсь сервіс не відповідає | профіль `notify` |
| `certbot` | отримує сертифікати Let's Encrypt; спрацьовує й завершується | за командою |

Шаблонам проєктів потрібні ті три, що ввімкнені завжди. Решта чекає, поки ви назвете її профіль у рядку `COMPOSE_PROFILES` у
`docker/.env`, наприклад `COMPOSE_PROFILES=php,mysql`, і запустите `stack.py up`. Перший запуск із `php` триває кілька хвилин:
образ із розширеннями збирається на вашому сервері.

## Новий сервер крок за кроком

### 1. Підготувати Ubuntu

Увійдіть так, як каже провайдер, зазвичай як `root`, і завантажте стек:

```bash
sudo apt-get update && sudo apt-get install -y git
sudo git clone https://github.com/riadovsystems/vps-workbench /opt/stack
sudo bash /opt/stack/scripts/setup-ubuntu.sh
```

Скрипт ставить Docker, вмикає оновлення безпеки, створює користувача `stack` з вашим ключем SSH і закриває всі порти, крім SSH, 80 і
443. Вхід за паролем після нього ще працює.

Якщо скрипт каже, що ключа в користувача немає, додайте його, як там написано.

### 2. Перевірити ключ і лише тоді вимкнути паролі

Першого вікна не закривайте. У новому:

```bash
ssh stack@АДРЕСА_СЕРВЕРА
```

Якщо ви ввійшли, запустіть там:

```bash
sudo bash /opt/stack/scripts/setup-ubuntu.sh --lock-ssh
```

Відтепер SSH пускає лише за ключем. Скрипт відмовиться це робити, поки не знайде в журналі, що ви вже ввійшли з цим ключем.

### 3. Запустити стек

Від користувача `stack`:

```bash
sudo chown -R stack:stack /opt/stack
cd /opt/stack
python3 scripts/stack.py init --with fail2ban
sudo bash scripts/setup-host.sh
python3 scripts/stack.py up
```

- `init` створює `docker/.env` з випадковими паролями. Прочитати файл можете лише ви; ні в git, ні на екран паролі не потрапляють.
  Якщо файл уже є, `init` його не змінює.
- `setup-host.sh` налаштовує те, чого Docker не вміє: видаляє логи, старші за 30 днів, щоночі оновлює сертифікати й записує
  навантаження кожного контейнера.
- Не хочете fail2ban — приберіть `--with fail2ban`. Хочете — запустіть `setup-host.sh` до `up`: без файлів логів fail2ban не
  стартує.

### 4. Додати сайт

Спрямуйте домен на адресу сервера (запис `A` у реєстратора), а тоді:

```bash
python3 scripts/stack.py site my_shop shop.example.com
python3 scripts/stack.py cert my_shop --email you@example.com
```

Перша команда створює налаштування й першу сторінку, `sites/my_shop/public/index.html`. Друга отримує сертифікат і переводить сайт на
https. Не певні, що домен уже працює? Додайте до `cert` прапорець `--dry-run`: Let's Encrypt обмежує кількість невдалих спроб.

## Види сайтів

| Що | Команда | З чого робляться налаштування |
|----|---------|-------------------------------|
| статичні файли | `stack.py site my_shop shop.example.com` | `docker/nginx/examples/static.conf` |
| PHP | `stack.py site my_shop shop.example.com --type php` | `php.conf` і `docker/apache/examples/site.conf` |
| застосунок у власному контейнері | `stack.py site my_shop shop.example.com --type proxy --to http://my_shop-app:8000` | `proxy.conf` |
| будь-що з цього за тунелем Cloudflare | те саме з `--tunnel` | те саме |

Результат — `docker/nginx/conf.d/my_shop.conf`. Це ваш файл: правте його, а потім запускайте `stack.py up`, який перевіряє налаштування
й застосовує їх без зупинки. Якщо в них помилка, nginx далі працює зі старими.

- **Друге ім'я.** Допишіть його в `server_name` до запуску `cert`: `server_name example.com www.example.com;`.
- **PHP** працює від користувача з номером 82. Тека для завантажень має належати йому: `sudo chown -R 82:82 sites/my_shop/public/uploads`.
  Сайт бачить лише власну теку. Контейнер у всіх PHP-сайтів спільний, тож великому або чужому сайту дайте окремий.
- **Завантажені файли застосунку.** nginx бачить лише `sites/`. Для файлів, які проєкт тримає в `data/`, додайте рядок у томи `nginx` у
  `docker/compose.yml`; приклад є поруч.

Ім'я, якого немає в жодного сайту, відповіді не отримує: з'єднання закривається.

## База для проєкту

```bash
python3 scripts/stack.py db my_shop postgres --env sites/my_shop/.env
```

Замість `postgres` можна написати `mysql` або `redis`. Команда створює базу й користувача, який більше нічого не бачить, і записує адресу,
ім'я та пароль у `.env` проєкту: `MY_SHOP_POSTGRES_HOST` і далі. На екран пароль не виводиться.

У Redis проєкт може користуватися лише ключами, що починаються з його назви, `my_shop:`, і лише базою 1. Це правило самого сервера, а не
домовленість: на чужий ключ він відповідає помилкою.

Новий пароль — та сама команда з `--new-password`, потім перезапустіть проєкт.

Контейнер проєкту приєднується до мережі `shared_net` і знаходить сервіси за іменами `postgres`, `mysql`, `redis`. Шаблони в
`dev/PROJECT_TEMPLATE/` уже так налаштовані.

## Відкрити базу або адмінку зі свого комп'ютера

Бази й адмінки слухають лише `127.0.0.1` сервера, тож ззовні до них не дістатися. Ідіть через SSH. Для pgAdmin:

```bash
ssh -L 5050:127.0.0.1:5050 stack@АДРЕСА_СЕРВЕРА
```

Поки це вікно відкрите, pgAdmin на вашому комп'ютері — за адресою `http://localhost:5050`. phpMyAdmin — на порту 8081, PostgreSQL — 5432,
MySQL — 3306, Redis — 6379. Паролі — у `docker/.env` на сервері.

Не міняйте `127.0.0.1` у `compose.yml`, щоб відкрити порт: Docker обходить фаєрвол `ufw`, і порт побачить увесь інтернет. Якщо адмінці
потрібна власна адреса, поставте перед нею сторінку входу: [Під що зроблено](built-for.uk.md).

## За тунелем Cloudflare

1. У кабінеті Cloudflare створіть тунель і скопіюйте його токен у `CLOUDFLARE_TUNNEL_TOKEN` у `docker/.env`.
2. Додайте `tunnel` у `COMPOSE_PROFILES` і запустіть `stack.py up`.
3. `stack.py site my_shop shop.example.com --tunnel`. Сертифікат не потрібен, у Cloudflare він свій.
4. У кабінеті спрямуйте це ім'я на `http://nginx:8080`.

Сайт, доданий з `--tunnel`, не відкрити в обхід Cloudflare. fail2ban його не захищає, бо всі з'єднання приходять від Cloudflare:
користуйтеся правилами в кабінеті.

## Щодня

| Що | Команда |
|----|---------|
| що працює | `docker compose -f docker/compose.yml ps` |
| лог сервісу | `docker compose -f docker/compose.yml logs --tail 50 nginx` |
| хто заходив на сайти | `logs/nginx/access.log`, `logs/nginx/error.log` |
| зупинити все; дані лишаються | `python3 scripts/stack.py down` |
| застосувати зміну налаштувань | `python3 scripts/stack.py up` |
| нові налаштування після `git pull` | `python3 scripts/stack.py init --add-missing`, потім `up` |
| хто навантажив сервер о 14:20 | `sudo loadwatch 14:20 14:25` |
| найгірші моменти за 12 годин | `sudo loadwatch peaks --hours 12` |
| кого заблокував fail2ban | `docker compose -f docker/compose.yml exec fail2ban fail2ban-client status nginx-refused` |
| знову пустити адресу | те саме з `fail2ban-client unban АДРЕСА` |

Якщо прибрати профіль із `COMPOSE_PROFILES`, те, що вже працює, не зупиниться: `docker compose -f docker/compose.yml stop mysql`.

Версії образів записано в `compose.yml` точно. Щоб оновити, змініть номер і запустіть `stack.py up`. **Нова основна версія PostgreSQL**
(з 19 на 20) старих файлів не читає: спершу зробіть дамп, а тоді завантажте його в нову.

**Бекапу ще немає.** Поки він не з'явиться, робіть власну копію баз, `docker/.env` і `data/letsencrypt/`.

## Чому немає healthcheck

Docker уміє кожні кілька секунд запускати перевірку в кожному контейнері. На невеликому сервері з багатьма контейнерами ці запуски забирають
помітну частину процесора й дають короткі сплески. Та й користі мало: Docker позначає контейнер як несправний, але не
перезапускає його.

Натомість:

- `restart: unless-stopped` піднімає сервіс, який зупинився, зокрема після перезавантаження сервера;
- кожен застосунок має легку сторінку `/health`, і один монітор раз на хвилину відкриває їх усі й пише
  у ваш Telegram: [Сповіщення](notifications.uk.md#монітор);
- `loadwatch` показує, що відбувалося в момент збою.

## На ноутбуці

Windows, macOS або Linux із Docker Desktop. У Windows пишіть `python` замість `python3`:

```bash
git clone https://github.com/riadovsystems/vps-workbench
cd vps-workbench
python3 scripts/stack.py init --local
python3 scripts/stack.py up
python3 scripts/stack.py site demo demo.localhost
```

Відкрийте `http://demo.localhost:8080`. Імена, що закінчуються на `.localhost`, браузер шукає на вашому ж комп'ютері. З `--local`
вебсервер видно лише з нього. `setup-ubuntu.sh`, `setup-host.sh`, fail2ban і сертифікати — для сервера.

Якщо порт зайнятий, змініть його номер у `docker/.env`. У Windows і macOS бази лежать у томах Docker, а не в `data/`.
**`docker compose down --volumes` їх видаляє**; `stack.py down` — ні.

## Що перевірено

2026-12-24, у Windows 11 з Docker Desktop, із чистої копії, скриптом `python tests/live_stack.py`: вхід у кожну базу з правильним і
неправильним паролем, межі проєктів, статичний сайт і сайт на PHP, невідоме ім'я, адмінки, https, перезапуск зі збереженням
даних. Для CI є завдання з тим самим скриптом на Linux.

Скрипти для сервера того ж дня запускалися в Ubuntu 24.04 і 26.04, у контейнерах із systemd:

- `--lock-ssh` відмовляє, поки входу з ключем не було, і спрацьовує після нього; далі без ключа не пускає, з ключем пускає;
- кожен скрипт можна запускати повторно, він нічого не псує;
- в Ubuntu 24.04 — `setup-host.sh` і сам стек: ротація логів, запис навантаження, бази в `data/`;
- з іншої, зовнішньої адреси: відкриті лише порти 22, 80 і 443; fail2ban блокує адресу після чужих доменів, пошуку файлів `.php` і
  невдалих входів, а бан за сайти SSH не зачіпає.

Сертифікат видавав Pebble — тестовий центр від Let's Encrypt.

**Не перевірено:** справжній VPS з Ubuntu від провайдера; сам Let's Encrypt і оновлення сертифіката через два місяці; справжній тунель
Cloudflare і Cloudflare Access; апаратний ключ; macOS; сервери на ARM; завдання CI на GitHub.
