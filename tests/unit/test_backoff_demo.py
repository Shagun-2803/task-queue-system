"""Smoke test for scripts/backoff_demo.py (the jitter simulation)."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "backoff_demo.py"


def _load():
    spec = importlib.util.spec_from_file_location("backoff_demo", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_jitter_lowers_the_short_window_peak():
    demo = _load()
    result = demo.summarize(clients=200, retries=5, seed=1)

    # Without jitter every client retries at exactly the same moment.
    assert result["fixed"]["peak_100ms"] == 200
    assert result["exponential"]["peak_100ms"] == 200
    # With full jitter the same requests are spread out (measured per 100 ms;
    # per second the first retries, all within [0, 1 s), still coincide).
    assert result["full jitter"]["peak_100ms"] < 200 / 2
    assert all(row["requests"] == 200 * 5 for row in result.values())


def test_jitter_never_waits_longer_than_plain_exponential():
    demo = _load()
    result = demo.summarize(clients=200, retries=5, seed=2)
    assert result["full jitter"]["last"] <= result["exponential"]["last"]
