"""The inner API of the stack. For now it has one part, `notify`.

A new part is a package next to `notify/` with a router of its own and one more `include_router` here.
"""

from __future__ import annotations

from fastapi import FastAPI

from app.notify.router import router as notify

# No pages with documentation: if you open the api to the Internet, they would show strangers what is here
app = FastAPI(title="Stack API", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(notify)


@app.get("/health")
def health() -> dict[str, bool]:
    return {"ok": True}
