"""ASGI entry point for the configured SRM service."""

from backend.app import create_app as create_app

app = create_app()
