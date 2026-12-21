"""Checks on configuration and deployment files.

These do not start Docker; they read the files and check the settings that
were wrong in the original project.
"""
import re
from pathlib import Path

import yaml

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]


def _env_example_keys() -> set[str]:
    """Keys in .env.example, including commented-out alternatives like `# KEY=...`."""
    keys = set()
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^#?\s*([A-Z][A-Z0-9_]*)=", line.strip())
        if match:
            keys.add(match.group(1))
    return keys


def test_env_example_documents_every_setting():
    expected = {name.upper() for name in Settings.model_fields}
    assert expected <= _env_example_keys()


def _compose() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


def test_compose_services_reach_redis_by_service_name():
    """Inside a container `localhost` is the container itself, so every
    Redis/Celery URL must be set explicitly and point at the `redis` service."""
    services = _compose()["services"]
    for name in ("api", "worker"):
        env = services[name]["environment"]
        for key in ("REDIS_URL", "CELERY_BROKER_URL", "CELERY_RESULT_BACKEND"):
            assert key in env, f"{name} is missing {key}"
            assert "redis:6379" in env[key], f"{name}.{key} = {env[key]}"
        assert "@postgres:5432" in env["DATABASE_URL"]


def test_compose_api_runs_migrations_before_serving():
    command = _compose()["services"]["api"]["command"]
    command = " ".join(command) if isinstance(command, list) else command
    assert command.index("alembic upgrade head") < command.index("uvicorn")


def test_dockerfile_uses_python_312():
    first_from = next(
        line for line in (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()
        if line.startswith("FROM")
    )
    assert "python:3.12" in first_from



def test_compose_runs_exactly_one_dispatcher():
    """With a real broker, tasks only leave PENDING through the dispatcher."""
    services = _compose()["services"]
    dispatchers = [s for s in services.values() if "app.scheduling.run_dispatcher" in str(s.get("command", ""))]
    assert len(dispatchers) == 1
    dispatcher = dispatchers[0]
    assert dispatcher.get("deploy", {}).get("replicas", 1) == 1
    assert "@postgres:5432" in dispatcher["environment"]["DATABASE_URL"]
    assert "redis:6379" in dispatcher["environment"]["CELERY_BROKER_URL"]
    assert "redis:6379" in dispatcher["environment"]["CELERY_RESULT_BACKEND"]
