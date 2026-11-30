"""Fetching watched pages: DNS re-checked and pinned, redirects re-checked, robots.txt and pacing."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest
from aiohttp import web
from botfakes import resolver_for, run
from dealbot.pagefetch import (
    BLOCKED,
    BUDGET,
    NOT_FOUND,
    PRIVATE_ADDRESS,
    RATE_LIMITED,
    REDIRECT_REFUSED,
    ROBOTS,
    ROBOTS_UNREACHABLE,
    SERVER_ERROR,
    TOO_LARGE,
    TOO_MANY_REDIRECTS,
    AiohttpTransport,
    FetchError,
    GuardedFetcher,
    RawResponse,
    Robots,
)
from dealscout.collector.http import HONEST_USER_AGENT

PUBLIC = "93.184.215.14"
SHOP = "https://shop.example.com"
PAGE = f"{SHOP}/collections/sale"


def ok(body: str = "<html></html>", **headers: str) -> RawResponse:
    return RawResponse(200, {"content-type": "text/html", **headers}, body.encode())


def redirect(location: str) -> RawResponse:
    return RawResponse(302, {"location": location}, b"")


class FakeTransport:
    def __init__(self, routes: dict[str, RawResponse | Exception]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, tuple[str, ...], str]] = []

    async def get(self, url, addresses, headers, timeout, limit):
        self.calls.append((url, tuple(addresses), headers.get("User-Agent", "")))
        found = self.routes.get(url, RawResponse(404, {}, b""))
        if isinstance(found, Exception):
            raise found
        if len(found.body) > limit:
            return replace(found, body=found.body[:limit], truncated=True)
        return found

    @property
    def urls(self) -> list[str]:
        return [url for url, _, _ in self.calls]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(round(seconds, 2))
        self.now += seconds


def _fetcher(routes, answers=None, **options):
    transport = FakeTransport(routes)
    clock = Clock()
    fetcher = GuardedFetcher(
        transport=transport, resolver=resolver_for(answers or {"shop.example.com": [PUBLIC]}),
        monotonic=clock.monotonic, sleep=clock.sleep, **options,
    )
    return fetcher, transport, clock


def _error(fetcher, url=PAGE) -> str:
    with pytest.raises(FetchError) as caught:
        run(fetcher.get(url))
    return caught.value.reason


def test_every_request_connects_only_to_the_address_the_public_check_returned():
    fetcher, transport, _ = _fetcher({PAGE: ok("hello")})

    page = run(fetcher.get(PAGE))

    assert page.text == "hello"
    assert {addresses for _, addresses, _ in transport.calls} == {(PUBLIC,)}


def test_a_name_that_now_resolves_to_a_private_address_is_never_contacted():
    fetcher, transport, _ = _fetcher({PAGE: ok()}, {"shop.example.com": ["10.0.0.4"]})

    assert _error(fetcher) == PRIVATE_ADDRESS
    assert transport.calls == []


def test_a_redirect_to_a_private_address_is_refused_before_any_connection():
    fetcher, transport, _ = _fetcher({PAGE: redirect("http://169.254.169.254/latest/meta-data")})

    assert _error(fetcher) == REDIRECT_REFUSED
    assert transport.urls == [f"{SHOP}/robots.txt", PAGE]


def test_each_redirect_hop_is_resolved_and_pinned_again():
    fetcher, transport, _ = _fetcher(
        {PAGE: redirect("https://cdn.example.net/sale")},
        {"shop.example.com": [PUBLIC], "cdn.example.net": ["10.1.1.1"]},
    )

    assert _error(fetcher) == PRIVATE_ADDRESS
    assert not any("cdn.example.net" in url for url in transport.urls)


def test_a_redirect_to_a_public_page_is_followed_with_its_own_robots_txt():
    target = "https://www.example.org/sale"
    fetcher, transport, _ = _fetcher(
        {PAGE: redirect(target), target: ok("moved")},
        {"shop.example.com": [PUBLIC], "www.example.org": [PUBLIC]},
    )

    assert run(fetcher.get(PAGE)).url == target
    assert "https://www.example.org/robots.txt" in transport.urls


def test_too_many_redirects_stop():
    hops = {f"{SHOP}/{i}": redirect(f"{SHOP}/{i + 1}") for i in range(10)}
    fetcher, _, _ = _fetcher(hops)

    assert _error(fetcher, f"{SHOP}/0") == TOO_MANY_REDIRECTS


def test_robots_txt_that_disallows_the_page_stops_the_request():
    robots = ok("User-agent: *\nDisallow: /collections/\n")
    fetcher, transport, _ = _fetcher({f"{SHOP}/robots.txt": robots, PAGE: ok()})

    assert _error(fetcher) == ROBOTS
    assert transport.urls == [f"{SHOP}/robots.txt"]


def test_an_unreachable_robots_txt_disallows_and_a_missing_one_allows():
    down, _, _ = _fetcher({f"{SHOP}/robots.txt": RawResponse(503, {}, b""), PAGE: ok()})
    missing, transport, _ = _fetcher({PAGE: ok("read")})

    assert _error(down) == ROBOTS_UNREACHABLE
    assert run(missing.get(PAGE)).text == "read"


@pytest.mark.parametrize(
    ("robots", "path", "allowed"),
    [
        ("User-agent: *\nDisallow: /sale\nAllow: /sale/men", "/sale/men/coats", True),  # longest wins
        ("User-agent: *\nDisallow: /sale\nAllow: /sale", "/sale", True),  # a tie goes to allow
        ("User-agent: *\nDisallow: /*sort_by*", "/collections/sale?sort_by=price", False),
        ("User-agent: *\nDisallow: /*.json$", "/collections/sale/products.json", False),
        ("User-agent: *\nDisallow: /*.json$", "/collections/sale/products.json?limit=250", True),
        ("User-agent: *\nDisallow: /\n\nUser-agent: dealScout\nAllow: /", "/sale", True),
        ("User-agent: other\nDisallow: /", "/sale", True),
        ("User-agent: *\nDisallow:", "/sale", True),
    ],
)
def test_robots_txt_is_read_as_rfc_9309_says(robots, path, allowed):
    assert Robots.parse(robots).allows(path) is allowed


def test_requests_to_one_host_are_paced_and_a_crawl_delay_is_honoured():
    second = f"{SHOP}/collections/new"
    fetcher, _, clock = _fetcher({
        f"{SHOP}/robots.txt": ok("User-agent: *\nCrawl-delay: 5\n"), PAGE: ok(), second: ok(),
    })

    run(fetcher.get(PAGE))
    run(fetcher.get(second))

    assert clock.slept == [5.0, 5.0]


@pytest.mark.parametrize(
    ("status", "reason"),
    [(403, BLOCKED), (404, NOT_FOUND), (429, RATE_LIMITED), (503, SERVER_ERROR)],
)
def test_a_status_becomes_a_reason(status, reason):
    fetcher, _, _ = _fetcher({PAGE: RawResponse(status, {}, b"")})

    assert _error(fetcher) == reason


def test_a_body_over_the_cap_is_too_large():
    fetcher, _, _ = _fetcher({PAGE: ok("x" * 2000)}, max_bytes=1000)

    assert _error(fetcher) == TOO_LARGE


def test_the_run_budget_stops_requests():
    fetcher, _, _ = _fetcher({PAGE: ok()}, max_requests=1)

    assert _error(fetcher) == BUDGET


def test_the_engines_user_agent_policy_is_followed():
    url = "https://www.sportsdirect.lv/sale"
    fetcher, transport, _ = _fetcher({url: ok()}, {"www.sportsdirect.lv": [PUBLIC]})

    run(fetcher.get(url))

    assert {agent for _, _, agent in transport.calls} == {HONEST_USER_AGENT}


def test_the_pinned_transport_connects_without_dns_and_never_follows_a_redirect():
    async def scenario():
        async def page(request):
            return web.Response(text=f"host={request.host}")

        async def moved(request):
            raise web.HTTPFound("http://169.254.169.254/")

        app = web.Application()
        app.router.add_get("/page", page)
        app.router.add_get("/moved", moved)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = runner.addresses[0][1]
        try:
            # .example never resolves: only the pinned address can have answered.
            base = f"http://shop.pinned.example:{port}"
            transport = AiohttpTransport()
            served = await transport.get(f"{base}/page", ["127.0.0.1"], {}, 5.0, 1000)
            bounced = await transport.get(f"{base}/moved", ["127.0.0.1"], {}, 5.0, 1000)
            capped = await transport.get(f"{base}/page", ["127.0.0.1"], {}, 5.0, 5)
            return served, bounced, capped
        finally:
            await runner.cleanup()

    served, bounced, capped = asyncio.run(scenario())

    assert served.status == 200 and served.body.startswith(b"host=shop.pinned.example")
    assert bounced.status == 302 and bounced.headers["location"] == "http://169.254.169.254/"
    assert capped.truncated and len(capped.body) == 5
