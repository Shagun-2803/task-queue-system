"""The pinned libraries must work together outside eager mode.

Eager mode (the rest of the suite) never opens a Redis transport, so a
version mismatch between kombu (Celery's messaging layer) and redis-py
only shows up when a real worker starts. CI run #5 failed exactly this way:
an unpinned kombu 5.7.0 refused the pinned redis-py 5.0.1.
"""
from types import SimpleNamespace

import redis
from kombu.transport.redis import Channel


def test_kombu_redis_transport_accepts_the_installed_redis_py():
    # _get_client is where kombu checks the redis-py version before it
    # connects; calling it needs no Redis server.
    client = Channel._get_client(SimpleNamespace(global_keyprefix=None))
    assert client is redis.Redis


def test_kombu_is_pinned_in_requirements():
    # Celery only bounds kombu loosely, so without a pin a fresh install
    # picks the newest release, which may not match the pinned redis-py.
    with open("requirements.txt", encoding="utf-8") as f:
        pins = [line.strip() for line in f]
    assert any(line.startswith("kombu==") for line in pins)
