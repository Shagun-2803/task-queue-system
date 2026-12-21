"""The starvation simulation's conclusions (scripts/starvation_demo.py)."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "starvation_demo.py"


def _load():
    spec = importlib.util.spec_from_file_location("starvation_demo", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_without_aging_low_priority_starves_under_a_steady_high_stream():
    demo = _load()
    stats = demo.simulate(demo.scenario_a, aging_interval=None)

    assert stats["low"]["served"] == 0
    assert stats["low"]["oldest_waiting"] == demo.DURATION  # waited the whole run


def test_with_aging_low_priority_is_served_and_its_wait_is_bounded():
    demo = _load()
    stats = demo.simulate(demo.scenario_a, aging_interval=10.0)

    assert stats["low"]["served"] > 0
    assert stats["low"]["oldest_waiting"] < demo.DURATION / 2


def test_with_aging_low_tasks_wait_about_two_intervals_longer_than_high():
    """low (level 3) vs high (level 1): 2 levels * 10 s = 20 s handicap."""
    demo = _load()
    stats = demo.simulate(demo.scenario_a, aging_interval=10.0)

    gap = stats["low"]["avg_wait"] - stats["high"]["avg_wait"]
    assert 15 <= gap <= 25


def test_under_stable_load_aging_shortens_the_worst_low_wait():
    demo = _load()
    without = demo.simulate(demo.scenario_b, aging_interval=None)
    with_aging = demo.simulate(demo.scenario_b, aging_interval=10.0)

    assert with_aging["low"]["max_wait"] < without["low"]["max_wait"]
