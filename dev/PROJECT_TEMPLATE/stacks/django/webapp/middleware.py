"""Middleware проєкту."""


class HeadRequestBodyMiddleware:
    """
    Відповідь на ``HEAD`` віддається без тіла (RFC 9110, розд. 9.3.2).

    Django під gunicorn тіло для ``HEAD`` не прибирає (це робить лише ``runserver``
    і тестовий ``Client``), тож gunicorn ≥27 викидає його сам і пише WARNING
    ``WSGI app sent body bytes on a no-body response`` на кожен запит сканера чи
    монітора. Заголовки лишаються ті самі, що в ``GET``, включно з
    ``Content-Length``. Стоїть першим у MIDDLEWARE.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.method != "HEAD":
            return response
        if response.streaming:
            # Джерело закриє response.close() — FileResponse реєструє його
            # в _resource_closers; Content-Length він уже поставив.
            response.streaming_content = []
        else:
            if "Content-Length" not in response:
                response["Content-Length"] = str(len(response.content))
            response.content = b""
        return response
