from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.rate_limit import InMemoryRateLimiter, RequestRateLimitMiddleware


def test_rate_limiter_allows_configured_limit_then_returns_retry_delay():
    limiter = InMemoryRateLimiter(limit=2, window_seconds=30)

    assert limiter.consume("client-a") == (True, 1, 30)
    assert limiter.consume("client-a") == (True, 0, 30)
    allowed, remaining, retry_after = limiter.consume("client-a")
    assert (allowed, remaining) == (False, 0)
    assert 1 <= retry_after <= 30
    assert limiter.consume("client-b")[0] is True


def test_api_rate_limit_returns_429_and_does_not_limit_health_routes():
    app = FastAPI()
    app.add_middleware(
        RequestRateLimitMiddleware,
        requests_per_window=1,
        window_seconds=30,
    )

    @app.get("/api/ping")
    def api_ping():
        return {"ok": True}

    @app.get("/health")
    def health():
        return {"ok": True}

    with TestClient(app) as client:
        first = client.get("/api/ping")
        second = client.get("/api/ping")
        health_response = client.get("/health")

    assert first.status_code == 200
    assert first.headers["x-ratelimit-limit"] == "1"
    assert first.headers["x-ratelimit-remaining"] == "0"
    assert second.status_code == 429
    assert int(second.headers["retry-after"]) > 0
    assert second.json() == {
        "detail": "Too many requests. Please try again shortly."
    }
    assert health_response.status_code == 200
