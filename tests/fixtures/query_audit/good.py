# ruff: noqa
# Фікстура tests/check_query_audit.py: правильні варіанти — скан не має знайти тут нічого.
"""Документація може згадувати SELECT * FROM users — це не SQL у коді."""

import asyncio

from django.db import transaction
from redis.asyncio import Redis

from shop.models import Client, Order

redis = Redis()


def report_prefetched():
    return [o.client.name for o in Order.objects.select_related("client").filter(paid=True)]


def report_prefetch_reverse():
    orders = Order.objects.prefetch_related("items")
    return [o.items.count() for o in orders]


def field_methods():
    return [o.title.strip() for o in Order.objects.all()]


def batch(ids):
    return list(Client.objects.filter(pk__in=ids))


def batch_write(rows):
    with transaction.atomic():
        Order.objects.bulk_create([Order(**row) for row in rows])


def has_orders(client):
    return Order.objects.filter(client=client).exists()


def dicts(rows, settings):
    names = [row.get("name") for row in rows]
    for r in rows:
        r.get("id")
    redis_cache = {}
    for row in rows:
        redis_cache.get(row["phone"], {"is_locked": False})
    return names, settings.keys(), {k: v for k, v in settings.items()}


async def pipeline(user_ids):
    async with redis.pipeline(transaction=False) as pipe:
        for uid in user_ids:
            pipe.get(f"bot:lang:{uid}")
        return await pipe.execute()


async def mget(user_ids):
    return await redis.mget([f"bot:lang:{uid}" for uid in user_ids])


async def remember(uid, lang):
    await redis.set(f"bot:lang:{uid}", lang, ex=2592000)


async def remember_then_expire(uid, lang):
    await redis.set(f"bot:tmp:{uid}", lang)
    await redis.expire(f"bot:tmp:{uid}", 60)


async def scan_prefix():
    return [k async for k in redis.scan_iter(match="bot:*", count=500)]


def explicit_columns(conn):
    return conn.execute("SELECT id, name FROM users WHERE active = 1")


def count_star(conn):
    return conn.execute("SELECT COUNT(*) FROM users")


async def wait_event(conn):
    while True:
        await asyncio.sleep(5)
        print("tick")


def ignored(cursor, items):
    for item in items:
        cursor.execute("UPDATE items SET seen = 1 WHERE id = %s", (item,))  # query-audit: ignore
