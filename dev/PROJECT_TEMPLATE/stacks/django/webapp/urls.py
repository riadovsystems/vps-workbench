"""Корінь маршрутів. ``set_language`` — стандартна в'юха Django для перемикача мови
(POST-форма в ``templates/base.html``): ставить cookie ``django_language``, яку далі
читає ``LocaleMiddleware``.
"""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("i18n/", include("django.conf.urls.i18n")),
    path("", include("apps.home.urls")),
]
