"""A token bucket: a request budget that refills continuously.

A bucket holds at most ``capacity`` tokens and earns ``per_second`` of them
back as time passes; each request spends one, and work of several requests
takes them all before its first and gives back those it did not send. Refill is
continuous rather than per window, which avoids the burst-at-the-boundary that
a fixed window has: a burst that crosses a boundary gets one allowance, not two.

Every call takes the time (``time.monotonic()``) from its caller, so a test
moves a bucket's clock by hand.
"""

from __future__ import annotations

#: How little a bucket may be short of a token and still give it: more than the
#: rounding of its refills can lose, and less than any wait anyone would notice.
_ROUNDING = 1e-6


class TokenBucket:
    __slots__ = ("capacity", "per_second", "tokens", "updated")

    def __init__(self, capacity: int, per_second: float, now: float) -> None:
        self.capacity = float(capacity)
        self.per_second = per_second
        self.tokens = float(capacity)
        self.updated = now

    def refill(self, now: float) -> float:
        """Earn the tokens due since the last call; return how many there are."""
        if now > self.updated:
            earned = (now - self.updated) * self.per_second
            self.tokens = min(self.capacity, self.tokens + earned)
            self.updated = now
        return self.tokens

    def take(self, now: float, count: int = 1) -> bool:
        """Spend *count* tokens, one when none is named: all of them, or none
        when there are fewer."""
        if self.refill(now) + _ROUNDING < count:
            return False
        self.tokens = max(0.0, self.tokens - count)
        return True

    def give_back(self, now: float, count: int = 1) -> None:
        """Put back *count* tokens spent on what was not done after all, never
        more than the bucket holds."""
        self.tokens = min(self.capacity, self.refill(now) + count)

    def whole(self, now: float) -> int:
        """How many whole tokens there are."""
        return int(self.refill(now) + _ROUNDING)

    def seconds_until(self, now: float, count: int) -> float | None:
        """How long until *count* tokens are there: 0 when they are, and None
        when the bucket never holds that many."""
        if count > self.capacity:
            return None
        if self.refill(now) + _ROUNDING >= count:
            return 0.0
        return (count - self.tokens) / self.per_second

    def state(self) -> list[float]:
        """What a budget the backend processes of a start share keeps of this
        bucket (``shared_budgets.State``): its tokens and its last refill."""
        return [self.tokens, self.updated]

    @classmethod
    def from_state(cls, capacity: int, per_second: float, state, now: float) -> "TokenBucket":
        """The bucket whose :meth:`state` a shared budget kept, or a full new
        one when it kept none."""
        bucket = cls(capacity, per_second, now)
        try:
            tokens, updated = (float(value) for value in state)
        except (TypeError, ValueError):  # none kept, or not one Curio wrote
            return bucket
        bucket.tokens = min(bucket.capacity, max(0.0, tokens))
        bucket.updated = updated
        return bucket
