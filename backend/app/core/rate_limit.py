import math
import time
from threading import Lock

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


class InMemoryRateLimiter:
    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window_seconds = window_seconds
        self._clients: dict[str, tuple[float, int]] = {}
        self._last_cleanup = time.monotonic()
        self._lock = Lock()

    def consume(self, client_key: str) -> tuple[bool, int, int]:
        now = time.monotonic()
        with self._lock:
            window_start, count = self._clients.get(client_key, (now, 0))
            if now - window_start >= self.window_seconds:
                window_start, count = now, 0

            if count >= self.limit:
                retry_after = max(1, math.ceil(self.window_seconds - (now - window_start)))
                return False, 0, retry_after

            count += 1
            self._clients[client_key] = (window_start, count)
            if now - self._last_cleanup >= self.window_seconds:
                self._clients = {
                    key: entry
                    for key, entry in self._clients.items()
                    if now - entry[0] < self.window_seconds
                }
                self._last_cleanup = now

            return True, self.limit - count, max(
                1,
                math.ceil(self.window_seconds - (now - window_start)),
            )


class RequestRateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app,
        *,
        requests_per_window: int = 120,
        window_seconds: int = 60,
    ):
        super().__init__(app)
        self.limiter = InMemoryRateLimiter(requests_per_window, window_seconds)

    async def dispatch(self, request: Request, call_next) -> Response:
        if not request.url.path.startswith("/api/"):
            return await call_next(request)

        client_key = request.client.host if request.client else "unknown"
        allowed, remaining, reset_after = self.limiter.consume(client_key)
        if not allowed:
            response = JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please try again shortly."},
                headers={"Retry-After": str(reset_after)},
            )
        else:
            response = await call_next(request)

        response.headers["X-RateLimit-Limit"] = str(self.limiter.limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        response.headers["X-RateLimit-Reset"] = str(int(time.time()) + reset_after)
        return response
