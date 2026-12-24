# ruff: noqa
# Фікстура tests/check_query_audit.py: кожен рядок із «# expect: <правило>» — зіпсований приклад, який скан має
# зловити рівно цим правилом; рядки без мітки не мають давати знахідок.
from django.db import transaction

from shop.models import Client, Order


def report_n_plus_one():
    out = []
    for order in Order.objects.filter(paid=True):
        out.append(order.client.name)  # expect: n-plus-one
    return out


def report_reverse_relation():
    orders = Order.objects.all()
    return [o.items.count() for o in orders]  # expect: n-plus-one


def loop_orm(ids):
    result = []
    for pk in ids:
        result.append(Client.objects.get(pk=pk))  # expect: loop-orm
    return result


def loop_orm_comprehension(ids):
    return [Client.objects.filter(pk=pk).first() for pk in ids]  # expect: loop-orm


def loop_save(orders):
    for order in orders:
        order.paid = True
        order.save()  # expect: loop-orm


def loop_atomic(rows):
    for row in rows:
        with transaction.atomic():  # expect: loop-commit
            Order.objects.create(**row)  # expect: loop-orm


def has_orders(client):
    if Order.objects.filter(client=client).count():  # expect: count-exists
        return True
    return Order.objects.filter(client=client).count() > 0  # expect: count-exists


def how_many(client):
    return len(Order.objects.filter(client=client))  # expect: len-qs


def sqlalchemy_loop(session, ids):
    return [session.get(Client, pk) for pk in ids]  # expect: loop-orm
