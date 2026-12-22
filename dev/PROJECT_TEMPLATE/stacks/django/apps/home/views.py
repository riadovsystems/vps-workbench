"""Мінімальні в'юхи-приклад: серверний рендер + одна htmx-точка інтерактивності.

``ping`` повертає лише фрагмент (``_fragment.html``), а не повну сторінку — так htmx
підміняє шматок DOM, не рендерячи сторінку вдруге на клієнті (шаблон "точкова
інтерактивність над серверним рендером", STACKS.md, розділ Django).
"""

from datetime import datetime

from django.http import HttpResponse
from django.shortcuts import render


def index(request):
    return render(request, "home/index.html")


def ping(request):
    return render(request, "home/_fragment.html", {"now": datetime.now()})


def health(request):
    """Живість процесу для зовнішнього монітора (лише статус 200) — без бази й шаблонів.

    Монітор шле ``Host: localhost`` (поле ``host`` цілі): у production ``DJANGO_ALLOWED_HOSTS`` має містити
    ``localhost``.
    """
    return HttpResponse("ok", content_type="text/plain")
