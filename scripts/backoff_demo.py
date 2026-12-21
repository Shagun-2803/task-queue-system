"""Why jitter? Simulate many clients retrying after the same failure.

1 000 clients all fail at t = 0 (for example, the database restarted) and
each retries 5 times. We look at *when* those retry requests arrive:

  fixed        every client waits 1 s between attempts (no backoff)
  exponential  waits 1, 2, 4, 8, 16 s (backoff, no jitter)
  full jitter  waits uniform(0, 1), uniform(0, 2), ... (this project)

and report the peak load a recovering server sees: the most retry requests
arriving within one window, for a 1 s and a 100 ms window.

The window size matters. With a 1 s base delay every client's *first*
jittered retry still falls inside the first second, so per second the peak
barely changes (it even rises, because some second retries land there too).
Per 100 ms the spreading is obvious. Servers feel load at the scale of their
request handling (milliseconds), so the short window is the relevant one.

This only shows how retries spread over time; it does not model the server
recovering or requests succeeding.

Run:  python scripts/backoff_demo.py
"""
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.retry.backoff import RetryPolicy, backoff_ceiling, full_jitter_delay  # noqa: E402

POLICY = RetryPolicy(base_delay=1.0, max_delay=60.0, multiplier=2.0, max_retries=5)


def retry_times(strategy: str, clients: int, retries: int, rng: random.Random) -> list[float]:
    """Arrival time (seconds after the failure) of every retry request."""
    arrivals = []
    for _ in range(clients):
        t = 0.0
        for n in range(1, retries + 1):
            if strategy == "fixed":
                t += 1.0
            elif strategy == "exponential":
                t += backoff_ceiling(n, POLICY)
            elif strategy == "full jitter":
                t += full_jitter_delay(n, POLICY, rng.random)
            else:
                raise ValueError(strategy)
            arrivals.append(t)
    return arrivals


def peak_load(arrivals: list[float], window: float) -> int:
    """Most arrivals that fall into one window [k*window, (k+1)*window)."""
    return max(Counter(int(t // window) for t in arrivals).values())


def summarize(clients: int = 1000, retries: int = 5, seed: int = 0) -> dict:
    rng = random.Random(seed)
    result = {}
    for strategy in ("fixed", "exponential", "full jitter"):
        arrivals = retry_times(strategy, clients, retries, rng)
        result[strategy] = {
            "peak_1s": peak_load(arrivals, 1.0),
            "peak_100ms": peak_load(arrivals, 0.1),
            "last": max(arrivals),
            "requests": len(arrivals),
        }
    return result


def main() -> None:
    clients, retries = 1000, 5
    print(f"{clients} clients fail at t=0 and retry {retries} times each\n")
    print(f"{'strategy':<12} {'requests':>9} {'peak per 1 s':>13} {'peak per 100 ms':>16} {'last retry at':>14}")
    for name, row in summarize(clients, retries).items():
        print(
            f"{name:<12} {row['requests']:>9} {row['peak_1s']:>13} "
            f"{row['peak_100ms']:>16} {row['last']:>12.1f} s"
        )


if __name__ == "__main__":
    main()
