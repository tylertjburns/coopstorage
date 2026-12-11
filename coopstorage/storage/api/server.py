"""
Env-driven entry point for hosted deployments (uvicorn --factory).

Every route except /health and /auth/* requires a Google sign-in whose verified
email is in ALLOWED_EMAILS (cooptools.signin). The session cookie holds only the email.

Required env: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, SESSION_SECRET, ALLOWED_EMAILS
(comma-separated). Optional: DATABASE_URL (mounts /v2 layouts on Postgres),
COOPSTORAGE_BUILD_VERSION, SESSION_HTTPS_ONLY (default true), LOG_LEVEL (default INFO).
"""
import logging
import os

from fastapi import FastAPI

from cooptools import signin
from coopstorage.storage.api.api_factory import storage_api_factory
from coopstorage.storage.layout_manager import postgres_layout_manager

HOME_PATH = "/static/index.html"


def create_app() -> FastAPI:
    # uvicorn configures only its own loggers; without this, app and Alembic INFO lines never reach stdout.
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(),
                        format="%(levelname)s %(name)s: %(message)s")
    allowed_emails = signin.parse_emails(signin.required_env("ALLOWED_EMAILS"))
    client_id = signin.required_env("GOOGLE_CLIENT_ID")
    client_secret = signin.required_env("GOOGLE_CLIENT_SECRET")
    session_secret = signin.required_env("SESSION_SECRET")
    https_only = os.environ.get("SESSION_HTTPS_ONLY", "true").lower() != "false"

    layout_manager = postgres_layout_manager() if os.environ.get("DATABASE_URL") else None
    app = storage_api_factory(layout_manager=layout_manager)
    version = os.environ.get("COOPSTORAGE_BUILD_VERSION", "unknown")

    @app.get("/health")
    def health():
        return {"status": "ok", "version": version}

    app.include_router(signin.signin_router(allowed_emails, client_id, client_secret, home=HOME_PATH))

    # add_middleware wraps outward: the gate is added first so the session middleware runs before it.
    app.add_middleware(signin.RequireSignIn, allowed_emails=allowed_emails)
    signin.add_session(app, session_secret, cookie="coopstorage_session", https_only=https_only)
    return app
