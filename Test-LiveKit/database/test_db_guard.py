"""Reject integration tests that target the application's configured database."""
from __future__ import annotations

import re
from sqlalchemy.engine import make_url

from database.config import normalize_async_database_url


def _identity(url: str) -> tuple[str, int, str, str | None]:
    parsed = make_url(normalize_async_database_url(url))
    if parsed.drivername != 'postgresql+psycopg':
        raise ValueError('PostgreSQL psycopg URL is required')
    host = (parsed.host or '').lower().rstrip('.')
    port = parsed.port or 5432
    database = parsed.database or ''
    username = parsed.username or ''
    project = None
    if host.endswith('.supabase.co'):
        match = re.fullmatch(r'db\.([a-z0-9]+)\.supabase\.co', host)
        project = match.group(1) if match else None
    elif host.endswith('.pooler.supabase.com'):
        match = re.fullmatch(r'.+\.([a-z0-9]{20})', username)
        project = match.group(1) if match else None
    if host in {'localhost', '127.0.0.1', '::1'}:
        host = 'localhost'
    return host, port, database, project


def validate_separate_test_database(test_url: str, app_url: str | None) -> None:
    """Require an explicitly separate DB; never inspect or log credential values."""
    if not test_url.strip():
        raise ValueError('TEST_DATABASE_URL is required')
    test = _identity(test_url)
    if not test[0] or not test[2]:
        raise ValueError('TEST_DATABASE_URL must name a host and database')
    if app_url and app_url.strip():
        app = _identity(app_url)
        same_server = test[:2] == app[:2] or (test[3] is not None and test[3] == app[3])
        if same_server and test[2] == app[2]:
            raise ValueError('TEST_DATABASE_URL must differ from DATABASE_URL')
