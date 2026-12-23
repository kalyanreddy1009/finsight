from dataclasses import dataclass
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core import security
from app.core.config import Settings
from tests.api_helpers import API, ORIGIN, ApiEnv, build_env


@dataclass
class FakeMonotonic:
    now: float = 0.0

    def __call__(self) -> float:
        return self.now


def _limiter(max_keys: int = 10_000) -> tuple[security.RateLimiter, FakeMonotonic]:
    clock = FakeMonotonic()
    return security.RateLimiter(clock=clock, max_keys=max_keys), clock


# ------------------------------------------------------------------ limiter unit tests


def test_allows_hits_up_to_the_limit_then_rejects() -> None:
    # Arrange
    limiter, clock = _limiter()

    # Act
    first = limiter.check("reads:a", 2)
    clock.now = 10
    second = limiter.check("reads:a", 2)
    clock.now = 20
    third = limiter.check("reads:a", 2)

    # Assert
    assert first is None
    assert second is None
    assert third == pytest.approx(40)


def test_a_slot_frees_when_the_oldest_hit_leaves_the_window() -> None:
    # Arrange
    limiter, clock = _limiter()
    assert limiter.check("reads:a", 1) is None

    # Act
    clock.now = 59.9
    blocked = limiter.check("reads:a", 1)
    clock.now = 60
    recovered = limiter.check("reads:a", 1)

    # Assert
    assert blocked == pytest.approx(0.1)
    assert recovered is None


def test_rejected_hits_are_not_recorded() -> None:
    # Arrange
    limiter, clock = _limiter()
    assert limiter.check("reads:a", 1) is None

    # Act
    clock.now = 30
    assert limiter.check("reads:a", 1) == pytest.approx(30)
    assert limiter.check("reads:a", 1) == pytest.approx(30)
    clock.now = 60

    # Assert: only the t=0 hit is in the window, so t=60 is allowed and recorded once.
    assert limiter.check("reads:a", 1) is None
    clock.now = 61
    assert limiter.check("reads:a", 1) == pytest.approx(59)


def test_separate_keys_and_buckets_do_not_share_a_budget() -> None:
    # Arrange
    limiter, _ = _limiter()
    assert limiter.check("reads:a", 1) is None

    # Act / Assert
    assert limiter.check("writes:a", 1) is None
    assert limiter.check("reads:b", 1) is None
    assert limiter.check("reads:a", 1) is not None


def test_empty_and_expired_keys_are_dropped_when_the_bound_is_exceeded() -> None:
    # Arrange
    limiter, clock = _limiter(max_keys=3)
    limiter.check("a", 1)
    limiter.check("b", 1)
    clock.now = 61
    limiter.check("c", 1)

    # Act: the fourth key exceeds the bound, so the expired a and b are swept.
    limiter.check("d", 1)

    # Assert
    assert limiter.tracked_keys == 2


def test_least_recently_used_key_is_evicted_beyond_the_bound() -> None:
    # Arrange
    limiter, _ = _limiter(max_keys=2)
    limiter.check("a", 1)
    limiter.check("b", 1)
    limiter.check("c", 1)  # evicts a, the oldest

    # Act / Assert
    assert limiter.tracked_keys == 2
    assert limiter.check("a", 1) is None  # a's history is gone, so it is allowed again


def test_limit_below_one_is_rejected() -> None:
    limiter, _ = _limiter()
    with pytest.raises(ValueError, match="at least 1"):
        limiter.check("reads:a", 0)


# ------------------------------------------------------------------ configuration


@pytest.mark.parametrize(
    "field",
    ["rate_limit_reads_per_minute", "rate_limit_writes_per_minute", "rate_limit_ai_per_minute"],
)
@pytest.mark.parametrize("bad_value", [0, -1])
def test_rate_limit_settings_reject_non_positive_values(field: str, bad_value: int) -> None:
    with pytest.raises(ValidationError):
        Settings(**{field: bad_value})


def test_rate_limit_settings_have_the_specified_defaults() -> None:
    settings = Settings()
    assert settings.rate_limit_reads_per_minute == 600
    assert settings.rate_limit_writes_per_minute == 120
    assert settings.rate_limit_ai_per_minute == 20


# ------------------------------------------------------------------ API behaviour


@pytest.fixture
def limited_env(tmp_path: Path):
    """Build an env with a fresh limiter on a fake clock, so setup requests do not count."""

    def make(**overrides):
        env: ApiEnv = build_env(tmp_path, **overrides)
        clock = FakeMonotonic()
        env.app.state.rate_limiter = security.RateLimiter(clock=clock)
        return env, clock

    return make


def test_reads_are_limited_per_minute(limited_env) -> None:
    env, _ = limited_env(rate_limit_reads_per_minute=3)

    statuses = [env.anon.get(f"{API}/auth/status").status_code for _ in range(4)]

    assert statuses == [200, 200, 200, 429]


def test_writes_are_limited_per_minute(limited_env) -> None:
    env, _ = limited_env(rate_limit_writes_per_minute=2)

    statuses = [
        env.client.post(
            f"{API}/categories", json={"name": f"Cat {i}", "category_type": "EXPENSE"}
        ).status_code
        for i in range(3)
    ]

    assert statuses == [201, 201, 429]


def test_rate_limited_response_uses_the_error_envelope_and_retry_after(limited_env) -> None:
    env, clock = limited_env(rate_limit_reads_per_minute=1)
    env.anon.get(f"{API}/auth/status")
    clock.now = 10.2

    response = env.anon.get(f"{API}/auth/status")

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "50"
    body = response.json()
    assert body["error"]["code"] == "RATE_LIMITED"
    assert body["error"]["message"] == "Too many requests. Wait a moment, then try again."
    assert body["data"] is None


def test_retry_after_is_at_least_one_second(limited_env) -> None:
    env, clock = limited_env(rate_limit_reads_per_minute=1)
    env.anon.get(f"{API}/auth/status")
    clock.now = 59.5

    response = env.anon.get(f"{API}/auth/status")

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "1"


def test_ai_requests_count_only_against_the_ai_bucket(limited_env) -> None:
    env, _ = limited_env(rate_limit_ai_per_minute=1, rate_limit_writes_per_minute=1)

    # An empty body fails validation inside the handler, so Ollama is never reached.
    first = env.client.post(f"{API}/ai/chat", json={})
    second = env.client.post(f"{API}/ai/chat", json={})

    assert first.status_code == 422
    assert second.status_code == 429
    assert second.headers["Retry-After"] == "60"
    # The AI hits did not use the write budget, so a write still goes through.
    write = env.client.post(f"{API}/categories", json={"name": "After AI", "category_type": "EXPENSE"})
    assert write.status_code == 201


def test_health_and_cors_preflight_are_exempt(limited_env) -> None:
    env, _ = limited_env(rate_limit_reads_per_minute=1)
    preflight = {"Origin": ORIGIN, "Access-Control-Request-Method": "GET"}

    health = [env.anon.get(f"{API}/health").status_code for _ in range(3)]
    options = [env.anon.options(f"{API}/auth/status", headers=preflight).status_code for _ in range(3)]

    assert health == [200, 200, 200]
    assert all(status != 429 for status in options)


def test_two_app_instances_keep_separate_limits(tmp_path: Path) -> None:
    first_dir, second_dir = tmp_path / "first", tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    first = build_env(first_dir, rate_limit_reads_per_minute=1)
    second = build_env(second_dir, rate_limit_reads_per_minute=1)
    first.anon.get(f"{API}/auth/status")

    assert first.anon.get(f"{API}/auth/status").status_code == 429
    assert second.anon.get(f"{API}/auth/status").status_code == 200
