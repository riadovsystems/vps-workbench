# ruff: noqa
# Фікстура tests/check_query_audit.py: драйвери БД, Redis, SQL, опитування. Мітка «# expect: <правило>» — що скан
# має зловити в цьому рядку; рядки без мітки — без знахідок.
import asyncio
import time

import asyncpg
from redis.asyncio import Redis

redis = Redis()


async def loop_fetch(pool, user_ids):
    rows = []
    async with pool.acquire() as conn:
        for uid in user_ids:
            rows.append(await conn.fetchrow("SELECT id, name FROM users WHERE id = $1", uid))  # expect: loop-db
    return rows


def loop_execute(cursor, items):
    for item in items:
        cursor.execute("UPDATE items SET seen = 1 WHERE id = %s", (item,))  # expect: loop-db
        cursor.connection.commit()  # expect: loop-commit


async def loop_redis(user_ids):
    langs = {}
    for uid in user_ids:
        langs[uid] = await redis.get(f"bot:lang:{uid}")  # expect: loop-redis
    return langs


async def loop_redis_comprehension(r, keys):
    return [await r.hget("bot:h", k) for k in keys]  # expect: loop-redis


async def all_keys():
    return await redis.keys("bot:*")  # expect: redis-keys


async def remember(uid, lang):
    await redis.set(f"bot:lang:{uid}", lang)  # expect: redis-set-no-ttl


def select_star(conn):
    return conn.execute("SELECT * FROM users WHERE active = 1")  # expect: select-star


def select_star_fstring(conn, table):
    return conn.execute(f"select u.* from {table} u")  # expect: select-star


async def poll_queue(conn):
    while True:  # expect: polling
        job = await conn.fetchrow("SELECT id FROM jobs WHERE done = false LIMIT 1")
        if job:
            await conn.execute("UPDATE jobs SET done = true WHERE id = $1", job["id"])
        await asyncio.sleep(5)


def poll_redis():
    while True:  # expect: polling
        if redis.exists("bot:flag"):
            break
        time.sleep(1)
