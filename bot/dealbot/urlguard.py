"""Which links the household may ask the bot to watch: public web pages only.

A watched page is a URL a person typed into a chat, and the private wardrobe run will later
fetch it from inside Azure. Without a guard that is server-side request forgery: "watch
http://169.254.169.254/…" would make the Function read its own cloud metadata, and
"watch http://10.0.0.4/" would probe the private network. So a page is accepted only when:

* the scheme is http or https, with no username or password in it;
* the port is the scheme's default (none given, or 80 / 443);
* the host is a public DNS name — not an IP literal, not ``localhost``, not a single label,
  not a special-use name (.local, .internal, .localhost, .home.arpa, .test, …), with an
  alphabetic top-level domain;
* every address that name resolves to is a public unicast address — no private, loopback,
  link-local (incl. 169.254.169.254 metadata), shared/CGNAT, multicast or reserved range,
  including IPv4 addresses embedded in IPv6 forms.

**Fetch-time rule for the wardrobe run (S3b):** this check runs when a page is *added*. DNS can
change afterwards (DNS rebinding), so every fetch must call :func:`resolve_public` again, connect
only to an address it returned, and re-check every redirect hop with :func:`check_public_url`.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable, Iterable
from urllib.parse import urlsplit, urlunsplit

MAX_URL_CHARS = 500
DEFAULT_PORTS = {"http": 80, "https": 443}
RESOLVE_TIMEOUT_SECONDS = 5.0

# Special-use and private names that public DNS will never answer for.
BLOCKED_SUFFIXES = (
    "localhost", "local", "internal", "intranet", "lan", "home", "corp", "private",
    "home.arpa", "arpa", "test", "example", "invalid", "onion", "localdomain",
)
_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_TLD = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")

Resolver = Callable[[str], Awaitable[Iterable[str]]]

# NAT64 prefixes carry an IPv4 address in their last 32 bits.
_NAT64 = (ipaddress.IPv6Network("64:ff9b::/96"), ipaddress.IPv6Network("64:ff9b:1::/48"))


class UrlRejected(ValueError):
    """A link the bot will not watch. ``reason`` is a stable code the chat translates."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def is_public_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True only for a globally routable unicast address, judged by what it really points at."""
    if isinstance(address, ipaddress.IPv6Address):
        embedded = address.ipv4_mapped or address.sixtofour
        if embedded is None and address.teredo:
            embedded = address.teredo[1]
        if embedded is None and any(address in net for net in _NAT64):
            embedded = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
        if embedded is not None and not is_public_address(embedded):
            return False
    return bool(
        address.is_global
        and not address.is_private
        and not address.is_loopback
        and not address.is_link_local
        and not address.is_multicast
        and not address.is_reserved
        and not address.is_unspecified
    )


def _host_ascii(host: str) -> str:
    try:
        return host.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise UrlRejected("host") from exc


def check_public_url(url: str) -> str:
    """Syntactic checks; returns the URL normalised (lower-case host, no fragment).

    Raises :class:`UrlRejected` with one of: ``too_long``, ``scheme``, ``credentials``,
    ``port``, ``host``, ``ip_literal``, ``private_name``.
    """
    text = str(url or "").strip()
    if len(text) > MAX_URL_CHARS:
        raise UrlRejected("too_long")
    if any(ch.isspace() for ch in text):
        raise UrlRejected("host")
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError as exc:
        raise UrlRejected("port" if "port" in str(exc).lower() else "host") from exc
    scheme = parts.scheme.lower()
    if scheme not in DEFAULT_PORTS:
        raise UrlRejected("scheme")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise UrlRejected("credentials")
    if port is not None and port != DEFAULT_PORTS[scheme]:
        raise UrlRejected("port")
    host = (parts.hostname or "").rstrip(".")
    if not host:
        raise UrlRejected("host")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise UrlRejected("ip_literal")
    ascii_host = _host_ascii(host)
    labels = ascii_host.split(".")
    if len(ascii_host) > 253 or len(labels) < 2 or not all(_LABEL.match(x) for x in labels):
        raise UrlRejected("host")
    if any(ascii_host == s or ascii_host.endswith("." + s) for s in BLOCKED_SUFFIXES):
        raise UrlRejected("private_name")
    if not _TLD.match(labels[-1]):
        # Also catches inet_aton spellings such as 0x7f.1 or 127.1, which resolvers read as IPs.
        raise UrlRejected("host")
    netloc = ascii_host if port is None else f"{ascii_host}:{port}"
    return urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))


async def system_resolver(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


async def resolve_public(host: str, resolver: Resolver | None = None) -> list[str]:
    """Resolve ``host`` and require every answer to be public. Returns the addresses.

    Raises ``UrlRejected("unresolvable")`` when the name does not resolve and
    ``UrlRejected("private_address")`` when any answer is not a public address.
    """
    resolve = resolver or system_resolver
    try:
        answers = await asyncio.wait_for(resolve(host), RESOLVE_TIMEOUT_SECONDS)
    except (OSError, asyncio.TimeoutError, UnicodeError) as exc:
        raise UrlRejected("unresolvable") from exc
    addresses: list[str] = []
    for answer in answers:
        try:
            address = ipaddress.ip_address(str(answer).split("%", 1)[0])
        except ValueError as exc:
            raise UrlRejected("private_address") from exc
        if not is_public_address(address):
            raise UrlRejected("private_address")
        addresses.append(str(address))
    if not addresses:
        raise UrlRejected("unresolvable")
    return addresses


async def validate_page_url(url: str, resolver: Resolver | None = None) -> str:
    """Full add-time check for a watched page; returns the normalised URL."""
    normalised = check_public_url(url)
    host = urlsplit(normalised).hostname or ""
    await resolve_public(host, resolver)
    return normalised
