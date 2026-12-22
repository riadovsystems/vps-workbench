"""
HeadRequestBodyMiddleware: відповідь на HEAD без тіла, заголовки як у GET.

Тестовий ``Client`` сам прибирає тіло для HEAD (як ``runserver``), тому
middleware перевіряється напряму через RequestFactory — так, як його бачить gunicorn.
"""

import io

import pytest
from django.conf import settings
from django.http import FileResponse, HttpResponse
from django.test import RequestFactory

from webapp.middleware import HeadRequestBodyMiddleware

BODY = b"<html>page</html>"


def _run(method, response):
    request = getattr(RequestFactory(), method.lower())("/")
    return HeadRequestBodyMiddleware(lambda _request: response)(request)


def test_head_drops_body_keeps_length():
    response = _run("HEAD", HttpResponse(BODY))
    assert response.content == b""
    assert response["Content-Length"] == str(len(BODY))


@pytest.mark.django_db  # response.close() шле request_finished, а той чіпає з'єднання з базою
def test_head_file_response_closes_file_and_keeps_length():
    filelike = io.BytesIO(BODY)
    response = _run("HEAD", FileResponse(filelike))
    assert b"".join(response.streaming_content) == b""
    assert response["Content-Length"] == str(len(BODY))
    response.close()
    assert filelike.closed


def test_get_untouched():
    assert _run("GET", HttpResponse(BODY)).content == BODY


def test_middleware_is_outermost():
    assert settings.MIDDLEWARE[0] == "webapp.middleware.HeadRequestBodyMiddleware"
