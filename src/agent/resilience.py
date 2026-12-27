"""Per-workspace, single-event-loop admission control for the model graph."""

import asyncio
import time
from contextlib import asynccontextmanager

import openai


class Busy(Exception):
    pass


class Unavailable(Exception):
    pass


class ProviderGuard:
    def __init__(self, limit=4, threshold=3, cooldown=30, clock=time.monotonic):
        self.limit = limit
        self.threshold = threshold
        self.cooldown = cooldown
        self.clock = clock
        self.active = 0
        self.failures = 0
        self.retry_at = None
        self.probing = False
        self.rejections = 0
        self.timeouts = 0

    def metrics(self):
        return {
            "active": self.active,
            "limit": self.limit,
            "rejected": self.rejections,
            "timeouts": self.timeouts,
            "consecutive_failures": self.failures,
            "state": "half-open"
            if self.probing
            else "open"
            if self.retry_at is not None
            else "closed",
        }

    @asynccontextmanager
    async def request(self, deadline):
        probe = self.retry_at is not None
        if probe and (self.probing or self.clock() < self.retry_at):
            self.rejections += 1
            raise Unavailable()
        if self.active >= self.limit:
            self.rejections += 1
            raise Busy()
        if probe:
            self.probing = True
        self.active += 1
        try:
            async with asyncio.timeout(deadline):
                yield
        except (
            TimeoutError,
            ConnectionError,
            openai.APIConnectionError,
            openai.RateLimitError,
            openai.InternalServerError,
        ) as exc:
            self.timeouts += int(isinstance(exc, (TimeoutError, openai.APITimeoutError)))
            self.failures += 1
            if self.failures >= self.threshold:
                self.retry_at = self.clock() + self.cooldown
            raise
        else:
            if not self.retry_at or probe:
                self.retry_at = None
                self.failures = 0
        finally:
            self.active -= 1
            if probe:
                self.probing = False
