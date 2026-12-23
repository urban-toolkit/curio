"""The token bucket behind the rate limits and a person's day of map tiles
(``common/token_bucket.py``), on a clock each test moves by hand."""

from __future__ import annotations

import pytest

from utk_curio.backend.app.common.token_bucket import TokenBucket

DAY = 86_400


def test_several_are_taken_together_or_none_at_all():
    """Work that takes its whole number at once is refused whole: two that
    begin together cannot both pass on the same tokens."""
    bucket = TokenBucket(10, 10 / DAY, 0.0)

    assert bucket.take(0.0, 6) is True
    assert bucket.take(0.0, 6) is False
    assert bucket.whole(0.0) == 4, "a refused take spent something"
    assert bucket.take(0.0, 4) is True
    assert bucket.take(0.0) is False


def test_one_is_taken_when_no_number_is_named():
    bucket = TokenBucket(2, 1.0, 0.0)

    assert [bucket.take(0.0) for _ in range(3)] == [True, True, False]
    assert bucket.take(1.0) is True


def test_what_was_not_used_comes_back_and_never_overfills_the_bucket():
    bucket = TokenBucket(10, 10 / DAY, 0.0)
    bucket.take(0.0, 6)

    bucket.give_back(0.0, 5)
    assert bucket.whole(0.0) == 9
    bucket.give_back(0.0, 5)
    assert bucket.whole(0.0) == 10


@pytest.mark.parametrize("capacity", [10, 20_000, 7, 86_399])
def test_a_token_is_there_once_its_time_has_passed_whatever_the_rounding(capacity):
    """An emptied bucket gives one after the capacity's share of the day, and
    none a second before."""
    bucket = TokenBucket(capacity, capacity / DAY, 0.0)
    assert bucket.take(0.0, capacity)

    assert bucket.take(DAY / capacity * 0.99) is False
    assert bucket.take(DAY / capacity) is True


def test_how_long_until_there_are_enough():
    bucket = TokenBucket(20_000, 20_000 / DAY, 0.0)
    bucket.take(0.0, 19_600)

    assert bucket.whole(0.0) == 400
    assert bucket.seconds_until(0.0, 400) == 0.0
    assert bucket.seconds_until(0.0, 768) == pytest.approx(368 * DAY / 20_000)
    assert bucket.seconds_until(0.0, 20_001) is None, "a bucket never holds more than its capacity"
