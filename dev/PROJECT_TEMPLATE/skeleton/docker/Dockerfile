# Образ <project>. Один образ на всі контейнери деплою; різні ролі задаються
# через `command` у docker-compose.yml, а не окремими образами.
FROM python:3.15.3-slim-trixie

WORKDIR /app

# Доба, крони й логи рахуються за цим поясом.
# Перевизначається build-arg TZ.
ARG TZ=Etc/UTC
ENV TZ=${TZ} \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# tzdata — щоб /etc/localtime і Python-TZ збігались.
# Додати libpq5, якщо проєкт ходить у PostgreSQL через psycopg.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo $TZ > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

# Мережа: примусова перевага IPv4 при резолві (RFC 3484 precedence у glibc).
# Потрібно там, де є вихідні виклики зі строгим дедлайном (Telegram Bot API): шлях
# VPS→зовні по IPv6 періодично залипає на TCP-конекті, IPv4 у ту саму мить відповідає.
# Проєкту без таких викликів рядок не потрібен — прибрати.
RUN echo 'precedence ::ffff:0:0/96 100' >> /etc/gai.conf

# Спершу залежності (кешується окремо від коду).
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Непривілейований користувач. UID унікальний у межах стека — щоб теки томів
# на хості мали різних власників (перелік зайнятих UID — stack/README.md).
RUN groupadd -g <uid> <project> \
    && useradd -u <uid> -g <uid> -m -s /usr/sbin/nologin <project>

# Далі — код проєкту (.dockerignore відсікає storage, logs, dev, .env).
COPY . .

# Теки під томи мають існувати й належати користувачу ДО монтування,
# інакше контейнер під non-root не зможе писати логи й стан.
RUN mkdir -p /app/logs /app/storage \
    && chown -R <project>:<project> /app

USER <project>

CMD ["python3", "main.py"]
