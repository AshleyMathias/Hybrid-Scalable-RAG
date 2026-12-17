"""ASGI entrypoint. Uvicorn loads `app` from this module."""

from app.bootstrap import create_app

app = create_app()
