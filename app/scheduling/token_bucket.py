"""Token bucket rate limiter, written from scratch.

Picture a bucket holding up to `capacity` tokens. Tokens drip in at `rate`
per second; a full bucket overflows (extra tokens are lost). Each request
takes a token; with no token left, the request must wait.

    - `capacity` = the largest burst allowed at once
    - `rate`     = the long-run average allowed
    - in ANY time window of length T, at most  capacity + rate * T  requests
      get through (the bucket can start full, then refills rate * T)

"Lazy refill": instead of a timer adding tokens, the bucket remembers when
it last refilled and, on each call, adds (now - last) * rate tokens.

The clock is passed in (`now`, in seconds) so the class is pure and tests
control time exactly. Use a monotonic clock (time.monotonic) in real code:
wall-clock time can jump backwards. If `now` ever goes backwards anyway,
the bucket simply does not refill.
"""
import math

# Floating point: 0.1 s * 10 tokens/s can come out as 0.9999999999999999.
# A token counts as available if we are within EPSILON of it.
EPSILON = 1e-9


def _check_positive_finite(name: str, value: float) -> None:
    if not (math.isfinite(value) and value > 0):
        raise ValueError(f"{name} must be a positive finite number, got {value}")


class TokenBucket:
    def __init__(self, rate: float, capacity: float, now: float):
        _check_positive_finite("rate", rate)
        _check_positive_finite("capacity", capacity)
        if capacity < 1:
            raise ValueError(f"capacity must be >= 1 (or no request could ever pass), got {capacity}")
        self.rate = rate
        self.capacity = capacity
        self._tokens = float(capacity)  # start full
        self._last = now

    def _refill(self, now: float) -> None:
        if now > self._last:
            self._tokens = min(self.capacity, self._tokens + (now - self._last) * self.rate)
            self._last = now

    def available(self, now: float) -> float:
        self._refill(now)
        return self._tokens

    def try_acquire(self, now: float, tokens: float = 1) -> bool:
        """Take `tokens` if available now and return True; otherwise take nothing."""
        if not 0 < tokens <= self.capacity:
            raise ValueError(f"tokens must be in (0, capacity={self.capacity}], got {tokens}")
        self._refill(now)
        if self._tokens + EPSILON >= tokens:
            self._tokens = max(0.0, self._tokens - tokens)
            return True
        return False

    def wait_time(self, now: float, tokens: float = 1) -> float:
        """Seconds until `tokens` will be available (0 if they are now)."""
        self._refill(now)
        missing = tokens - self._tokens
        return 0.0 if missing <= EPSILON else missing / self.rate
