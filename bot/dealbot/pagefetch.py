"""Fetching watched pages without letting a chat message steer the server.

A watched page is a URL someone typed into a chat, and the wardrobe run fetches it later
from inside Azure. Three things could turn that into a request nobody meant:

* **DNS rebinding.** The name was public when the page was added
  (``urlguard.validate_page_url``) and points at 10.0.0.4 today. So every request resolves
  the host again with ``urlguard.resolve_public`` and the connection is pinned to the
  addresses that check returned: the HTTP client gets a resolver that answers only with
  those addresses, only for that host, and never asks DNS itself.
* **Redirects.** A public page can redirect to ``http://169.254.169.254/``. The client never
  follows a redirect; each hop is re-checked with ``urlguard.check_public_url``, resolved
  and pinned again, and its own robots.txt is read, for at most five hops.
* **Size and time.** A body is read only up to :data:`MAX_BYTES`; each request has a
  timeout; a run has a request budget. No proxy from the environment is used, because a
  proxy would make the pinning meaningless.

And the engine's courtesy (``dealscout/collector/http.py``):

* robots.txt is honoured as RFC 9309 says: the most specific rule wins, ``*`` and ``$``
  work, a missing robots.txt (4xx) allows, and an unreachable one (5xx, a network error)
  disallows everything until it can be read;
* at most one request per host every :data:`DELAY` seconds, or longer when robots.txt
  asks for a crawl delay (capped at :data:`MAX_CRAWL_DELAY`);
* the engine's User-Agent policy (``headers_for``).

A failure raises :class:`FetchError` with a stable reason code that the chat translates.
Nothing here logs; a URL never reaches a log.
"""

from __future__ import annotations

import asyncio
import re
import socket
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urljoin, urlsplit

import aiohttp
from aiohttp.abc import AbstractResolver
from dealscout.collector.http import headers_for

from .urlguard import Resolver, UrlRejected, check_public_url, resolve_public

AGENT = "dealscout"  # the product token looked for in robots.txt, before "*"
DELAY = 2.0  # seconds between two requests to one host
MAX_CRAWL_DELAY = 10.0
TIMEOUT = 20.0
MAX_BYTES = 5_000_000
ROBOTS_BYTES = 512 * 1024  # RFC 9309 asks crawlers to read at least 500 KiB
MAX_REDIRECTS = 5
MAX_REQUESTS = 400

# Why a page could not be read. Stable codes: the chat translates them.
ROBOTS = "robots"
ROBOTS_UNREACHABLE = "robots_unreachable"
REFUSED_URL = "refused_url"
REDIRECT_REFUSED = "redirect_refused"
TOO_MANY_REDIRECTS = "too_many_redirects"
UNRESOLVABLE = "unresolvable"
PRIVATE_ADDRESS = "private_address"
NETWORK = "network"
BLOCKED = "blocked"
NOT_FOUND = "not_found"
RATE_LIMITED = "rate_limited"
SERVER_ERROR = "server_error"
HTTP_ERROR = "http_error"
TOO_LARGE = "too_large"
BUDGET = "budget"  # the run's request budget is spent: not the page's fault

# Worth a second try before telling anyone: the next run may well read the page.
TRANSIENT = frozenset({ROBOTS_UNREACHABLE, UNRESOLVABLE, NETWORK, RATE_LIMITED, SERVER_ERROR})
_REDIRECTS = (301, 302, 303, 307, 308)


class FetchError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class RawResponse:
    status: int
    headers: Mapping[str, str]  # lower-case names
    body: bytes
    truncated: bool = False
    charset: str = ""


@dataclass(frozen=True)
class Page:
    url: str  # after redirects
    status: int
    content_type: str
    text: str


class Transport(Protocol):
    async def get(
        self, url: str, addresses: list[str], headers: dict[str, str], timeout: float, limit: int
    ) -> RawResponse: ...


# ── robots.txt (RFC 9309) ───────────────────────────────────────────
@dataclass(frozen=True)
class Robots:
    rules: tuple[tuple[bool, str], ...] = ()  # (allow, path pattern) for our group
    crawl_delay: float | None = None

    @classmethod
    def parse(cls, text: str, agent: str = AGENT) -> Robots:
        # A byte-order mark would turn the first "User-agent" into an unknown key and drop
        # that whole group: for the usual one-group file, every rule in it.
        text = text.removeprefix("\ufeff")
        groups: list[tuple[list[str], list[tuple[bool, str]], list[float]]] = []
        current: tuple[list[str], list[tuple[bool, str]], list[float]] | None = None
        agent_line = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            key, sep, value = line.partition(":")
            if not sep:
                continue
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if current is None or not agent_line:
                    current = ([], [], [])
                    groups.append(current)
                current[0].append(value.lower())
                agent_line = True
                continue
            agent_line = False
            if current is None:
                continue
            if key in ("allow", "disallow") and value:
                current[1].append((key == "allow", value))
            elif key == "crawl-delay":
                try:
                    current[2].append(float(value))
                except ValueError:
                    pass
        token = agent.lower()
        chosen = [g for g in groups if token in g[0]] or [g for g in groups if "*" in g[0]]
        rules = tuple(rule for group in chosen for rule in group[1])
        delays = [d for group in chosen for d in group[2] if d >= 0]
        return cls(rules, max(delays) if delays else None)

    def allows(self, path: str) -> bool:
        """Whether ``path`` (with its query) may be fetched: the longest match wins, allow on a tie."""
        if path == "/robots.txt":
            return True
        best: tuple[int, bool] = (-1, True)
        for allow, pattern in self.rules:
            if _robots_pattern(pattern).match(path):
                length = len(pattern)
                if length > best[0] or (length == best[0] and allow):
                    best = (length, allow)
        return best[1]


ALLOW_ALL = Robots()
_PATTERNS: dict[str, re.Pattern[str]] = {}


def _robots_pattern(pattern: str) -> re.Pattern[str]:
    compiled = _PATTERNS.get(pattern)
    if compiled is None:
        anchored = pattern.endswith("$")
        body = pattern[:-1] if anchored else pattern
        regex = ".*".join(re.escape(part) for part in body.split("*"))
        compiled = re.compile(regex + ("$" if anchored else ""))
        _PATTERNS[pattern] = compiled
    return compiled


def _path(url: str) -> str:
    parts = urlsplit(url)
    return (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


# ── the pinned HTTP client ──────────────────────────────────────────
class PinnedResolver(AbstractResolver):
    """Answers only for one host, only with the addresses already checked for it."""

    def __init__(self, host: str, addresses: list[str]) -> None:
        self._host = host.rstrip(".").lower()
        self._addresses = list(addresses)

    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_INET) -> list:
        if host.rstrip(".").lower() != self._host or not self._addresses:
            raise OSError("host not pinned")
        return [
            {
                "hostname": host,
                "host": address,
                "port": port,
                "family": socket.AF_INET6 if ":" in address else socket.AF_INET,
                "proto": 0,
                "flags": socket.AI_NUMERICHOST,
            }
            for address in self._addresses
        ]

    async def close(self) -> None:
        return None


class AiohttpTransport:
    """One GET to an already-checked address: no redirects, no proxy, no DNS of its own."""

    async def get(
        self, url: str, addresses: list[str], headers: dict[str, str], timeout: float, limit: int
    ) -> RawResponse:
        host = urlsplit(url).hostname or ""
        connector = aiohttp.TCPConnector(
            resolver=PinnedResolver(host, addresses), use_dns_cache=False, force_close=True, limit=1
        )
        async with aiohttp.ClientSession(connector=connector, headers=headers, trust_env=False) as session:
            async with session.get(
                url, allow_redirects=False, timeout=aiohttp.ClientTimeout(total=timeout)
            ) as response:
                body = bytearray()
                truncated = False
                async for chunk in response.content.iter_chunked(65536):
                    body += chunk
                    if len(body) > limit:
                        truncated = True
                        break
                return RawResponse(
                    response.status,
                    {k.lower(): v for k, v in response.headers.items()},
                    bytes(body[:limit]),
                    truncated,
                    response.charset or "",
                )


def _decode(raw: RawResponse) -> str:
    """The body as text, without a leading byte-order mark (it breaks robots.txt and JSON)."""
    try:
        text = raw.body.decode(raw.charset or "utf-8", errors="replace")
    except LookupError:
        text = raw.body.decode("utf-8", errors="replace")
    return text.removeprefix("\ufeff")


def _status_error(status: int) -> str:
    if status in (401, 403):
        return BLOCKED
    if status in (404, 410):
        return NOT_FOUND
    if status == 429:
        return RATE_LIMITED
    if status >= 500:
        return SERVER_ERROR
    return HTTP_ERROR


class GuardedFetcher:
    """GETs pages the way a guest should, for one run. Keeps robots.txt and pacing per host."""

    def __init__(
        self,
        *,
        transport: Transport | None = None,
        resolver: Resolver | None = None,
        delay: float = DELAY,
        timeout: float = TIMEOUT,
        max_requests: int = MAX_REQUESTS,
        max_bytes: int = MAX_BYTES,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
    ) -> None:
        self._transport = transport or AiohttpTransport()
        self._resolver = resolver
        self.delay = delay
        self.timeout = timeout
        self.max_requests = max_requests
        self.max_bytes = max_bytes
        self._monotonic = monotonic
        self._sleep = sleep
        self._robots: dict[str, Robots | FetchError] = {}
        self._last: dict[str, float] = {}
        self.requests = 0

    @property
    def spent(self) -> bool:
        return self.requests >= self.max_requests

    async def get(self, url: str) -> Page:
        """GET ``url``: robots.txt honoured, every hop checked, resolved and pinned."""
        return await self._get(url, robots=True, limit=self.max_bytes)

    async def robots(self, url: str) -> Robots:
        """The robots.txt rules for ``url``'s site (read once per run)."""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        known = self._robots.get(origin)
        if known is None:
            try:
                page = await self._get(f"{origin}/robots.txt", robots=False, limit=ROBOTS_BYTES)
                known = Robots.parse(page.text)
            except FetchError as exc:
                if exc.reason == BUDGET:
                    raise
                # RFC 9309: unavailable (4xx, or redirects we will not follow) allows;
                # unreachable (5xx, network, rate limiting) disallows until it can be read.
                known = FetchError(ROBOTS_UNREACHABLE) if exc.reason in TRANSIENT else ALLOW_ALL
            self._robots[origin] = known
        if isinstance(known, FetchError):
            raise FetchError(known.reason)
        return known

    async def _get(self, url: str, *, robots: bool, limit: int) -> Page:
        try:
            current = check_public_url(url)
        except UrlRejected:
            raise FetchError(REFUSED_URL) from None
        for _ in range(MAX_REDIRECTS + 1):
            delay = None
            if robots:
                rules = await self.robots(current)
                if not rules.allows(_path(current)):
                    raise FetchError(ROBOTS)
                delay = rules.crawl_delay
            raw = await self._request(current, delay, limit)
            if raw.status in _REDIRECTS:
                location = str(raw.headers.get("location") or "").strip()
                if not location:
                    raise FetchError(HTTP_ERROR)
                try:
                    current = check_public_url(urljoin(current, location))
                except UrlRejected:
                    raise FetchError(REDIRECT_REFUSED) from None
                continue
            if raw.status != 200:
                raise FetchError(_status_error(raw.status))
            if raw.truncated and limit == self.max_bytes:
                raise FetchError(TOO_LARGE)
            content_type = str(raw.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
            return Page(current, raw.status, content_type, _decode(raw))
        raise FetchError(TOO_MANY_REDIRECTS)

    async def _request(self, url: str, crawl_delay: float | None, limit: int) -> RawResponse:
        if self.spent:
            raise FetchError(BUDGET)
        host = urlsplit(url).hostname or ""
        try:
            addresses = await resolve_public(host, self._resolver)
        except UrlRejected as exc:
            raise FetchError(PRIVATE_ADDRESS if exc.reason == "private_address" else UNRESOLVABLE) from None
        interval = max(self.delay, min(crawl_delay or 0.0, MAX_CRAWL_DELAY))
        wait = self._last.get(host, float("-inf")) + interval - self._monotonic()
        if wait > 0:
            await self._sleep(wait)
        self.requests += 1
        try:
            return await self._transport.get(url, addresses, headers_for(url), self.timeout, limit)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            raise FetchError(NETWORK) from None
        finally:
            self._last[host] = self._monotonic()
