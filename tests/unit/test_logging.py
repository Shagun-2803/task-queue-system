"""Secrets must not end up in logs."""
import logging

import pytest
from fastapi.testclient import TestClient

from app.main import redact_url


@pytest.mark.parametrize(
    "url, expected",
    [
        ("postgresql://app:pw@db:5432/x", "postgresql://app:***@db:5432/x"),
        ("redis://:pw@cache:6379/0", "redis://:***@cache:6379/0"),
        ("redis://localhost:6379/0", "redis://localhost:6379/0"),
        ("sqlite:///./taskqueue.db", "sqlite:///./taskqueue.db"),
    ],
)
def test_redact_url(url, expected):
    assert redact_url(url) == expected


def test_startup_log_does_not_contain_database_password(monkeypatch, caplog):
    from app.core import config

    monkeypatch.setattr(
        config.settings, "database_url", "postgresql://app:s3cret-pw@db:5432/taskqueue"
    )
    from app.main import app

    with caplog.at_level(logging.INFO):
        with TestClient(app):
            pass

    assert "s3cret-pw" not in caplog.text
    assert "db:5432/taskqueue" in caplog.text
