"""Мінімальні пейтести оверлею: сторінка живе, htmx-фрагмент живе, перемикачі є."""

import pytest
from django.test import Client
from django.urls import reverse


@pytest.mark.parametrize("lang", ["uk", "en"])
def test_home_page_renders_in_every_profile_language(lang):
    client = Client()
    response = client.get(reverse("home:index"), HTTP_ACCEPT_LANGUAGE=lang)
    assert response.status_code == 200
    assert b'id="theme-toggle"' in response.content
    assert b"set_language" in response.content or b"/i18n/setlang/" in response.content


def test_htmx_fragment_returns_partial_only():
    client = Client()
    response = client.get(reverse("home:ping"))
    assert response.status_code == 200
    # Фрагмент, а не повна сторінка: без <html> навколо.
    assert b"<html" not in response.content
    assert b"<!DOCTYPE" not in response.content


def test_set_language_view_is_wired():
    client = Client()
    response = client.post(
        reverse("set_language"),
        data={"language": "en", "next": "/"},
    )
    assert response.status_code == 302
    assert response.cookies["django_language"].value == "en"


def test_health_returns_200_without_template():
    response = Client().get(reverse("home:health"))
    assert response.status_code == 200
    assert response.content == b"ok"
