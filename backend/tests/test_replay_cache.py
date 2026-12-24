import pytest

from app.core.replay_cache import REPLAY_MAX_ENTRIES, REPLAY_TTL_SECONDS, ReplayCache, ReplayMismatchError


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def cache(clock: FakeClock) -> ReplayCache:
    return ReplayCache(clock=clock)


def test_the_defaults_are_ten_minutes_and_thirty_two_entries() -> None:
    assert REPLAY_TTL_SECONDS == 600
    assert REPLAY_MAX_ENTRIES == 32


def test_a_stored_answer_is_returned_for_the_same_fingerprint(cache: ReplayCache) -> None:
    cache.put("device:key-1", "fp-a", {"answer": "Rs 500 spent."})

    assert cache.get("device:key-1", "fp-a") == {"answer": "Rs 500 spent."}


def test_an_unknown_key_returns_none(cache: ReplayCache) -> None:
    assert cache.get("device:missing", "fp-a") is None


def test_an_entry_expires_exactly_at_the_ttl(cache: ReplayCache, clock: FakeClock) -> None:
    cache.put("device:key-1", "fp-a", {"answer": "one"})
    clock.now += REPLAY_TTL_SECONDS - 0.001
    assert cache.get("device:key-1", "fp-a") == {"answer": "one"}

    clock.now += 0.001
    assert cache.get("device:key-1", "fp-a") is None


def test_the_same_key_with_another_fingerprint_raises(cache: ReplayCache) -> None:
    cache.put("device:key-1", "fp-a", {"answer": "one"})

    with pytest.raises(ReplayMismatchError):
        cache.get("device:key-1", "fp-b")


def test_the_oldest_stored_entry_is_evicted_over_the_bound(clock: FakeClock) -> None:
    cache = ReplayCache(clock=clock, max_entries=2)
    cache.put("device:a", "fp", {"n": 1})
    cache.put("device:b", "fp", {"n": 2})
    cache.put("device:c", "fp", {"n": 3})

    assert cache.get("device:a", "fp") is None
    assert cache.get("device:b", "fp") == {"n": 2}
    assert cache.get("device:c", "fp") == {"n": 3}


def test_changing_a_returned_answer_does_not_change_the_stored_one(cache: ReplayCache) -> None:
    cache.put("device:key-1", "fp-a", {"answer": "one", "tools_used": []})
    returned = cache.get("device:key-1", "fp-a")
    assert returned is not None
    returned["answer"] = "changed"
    returned["tools_used"].append({"name": "x"})

    assert cache.get("device:key-1", "fp-a") == {"answer": "one", "tools_used": []}


def test_changing_the_stored_dict_after_put_does_not_change_the_entry(cache: ReplayCache) -> None:
    data = {"answer": "one"}
    cache.put("device:key-1", "fp-a", data)
    data["answer"] = "changed"

    assert cache.get("device:key-1", "fp-a") == {"answer": "one"}


def test_expired_entries_are_dropped_when_another_key_is_accessed(
    cache: ReplayCache, clock: FakeClock
) -> None:
    cache.put("device:old", "fp", {"n": 1})
    clock.now += REPLAY_TTL_SECONDS
    cache.put("device:new", "fp", {"n": 2})

    assert list(cache._entries) == ["device:new"]
