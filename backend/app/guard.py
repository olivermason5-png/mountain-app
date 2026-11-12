"""Light protection for the public endpoints: keeps the counts honest and the private pages hard to guess.

The counters (visits, hike views, places and trail reports) take requests from anyone, so a script
could post the same click thousands of times and inflate what partners are told. Each connection's
count of the same thing is kept once per window instead. The stats pages take a key in the address,
so failed tries are limited per connection, which stops anyone guessing it.

Connections are told apart by a scrambled form of their network address, made with a random secret
that changes each time the server starts. It's kept in memory only, for at most a day, and never saved,
so it can't be traced back to anyone.
"""
from __future__ import annotations

import hashlib
import secrets
import threading
import time

_SECRET = secrets.token_bytes(16)
MAX_REMEMBERED = 100_000   # past this, expired entries are cleared out before adding more


def connection(headers, client_host: str | None) -> str:
    """A scrambled tag for where a request comes from. Behind the hosting proxy the visitor's address is
    the one Cloudflare passes on, or else the last one added to X-Forwarded-For (earlier ones can be
    made up by the sender); with neither, the direct connection's."""
    address = (headers.get("cf-connecting-ip")
               or headers.get("x-forwarded-for", "").split(",")[-1].strip()
               or client_host or "")
    return hashlib.sha256(_SECRET + address.encode()).hexdigest()[:16]


class Once:
    """Lets each connection count the same thing once per window (in seconds)."""

    def __init__(self, window_s: float):
        self.window_s = window_s
        self._until: dict[str, float] = {}
        self._lock = threading.Lock()

    def first(self, *key: str) -> bool:
        """True the first time this key is seen in the window; False for repeats within it."""
        now, tag = time.monotonic(), "|".join(key)
        with self._lock:
            if len(self._until) >= MAX_REMEMBERED:
                self._until = {k: t for k, t in self._until.items() if t > now}
            if self._until.get(tag, 0) > now:
                return False
            self._until[tag] = now + self.window_s
            return True


class Tries:
    """Allows each connection a few failed tries per window, then refuses it until the window passes."""

    def __init__(self, allowed: int, window_s: float):
        self.allowed, self.window_s = allowed, window_s
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def blocked(self, who: str) -> bool:
        now = time.monotonic()
        with self._lock:
            recent = [t for t in self._failures.get(who, []) if t > now - self.window_s]
            self._failures[who] = recent
            return len(recent) >= self.allowed

    def failed(self, who: str) -> None:
        with self._lock:
            if len(self._failures) >= MAX_REMEMBERED:
                self._failures.clear()
            self._failures.setdefault(who, []).append(time.monotonic())
