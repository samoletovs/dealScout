"""Watched pages may only point at public websites (SSRF guard)."""

from __future__ import annotations

import ipaddress

import pytest
from botfakes import resolver_for, run
from dealbot.urlguard import (
    UrlRejected,
    check_public_url,
    is_public_address,
    validate_page_url,
)


def test_a_public_page_is_normalised():
    assert check_public_url("HTTPS://WWW.Cos.COM/Sale?x=1#top") == "https://www.cos.com/Sale?x=1"
    assert check_public_url("https://www.cos.com:443/sale") == "https://www.cos.com:443/sale"


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("ftp://www.cos.com/sale", "scheme"),
        ("javascript:alert(1)", "scheme"),
        ("https://user:pass@www.cos.com/", "credentials"),
        ("https://www.cos.com:8443/", "port"),
        ("http://www.cos.com:443/", "port"),
        ("http://169.254.169.254/latest/meta-data", "ip_literal"),
        ("http://10.0.0.4/", "ip_literal"),
        ("http://[::1]/", "ip_literal"),
        ("http://localhost/", "host"),
        ("http://shop.localhost/", "private_name"),
        ("http://printer.local/", "private_name"),
        ("http://metadata.google.internal/", "private_name"),
        ("http://router.home.arpa/", "private_name"),
        ("http://intranet/", "host"),
        ("http://0x7f.1/", "host"),
        ("http://127.1/", "host"),
        ("https://" + "a" * 600 + ".com/", "too_long"),
    ],
)
def test_private_and_odd_targets_are_refused_before_any_lookup(url, reason):
    with pytest.raises(UrlRejected) as refused:
        check_public_url(url)

    assert refused.value.reason == reason


@pytest.mark.parametrize(
    "answers",
    [
        ["10.0.0.4"],
        ["169.254.169.254"],
        ["127.0.0.1"],
        ["100.64.0.1"],
        ["224.0.0.1"],
        ["::1"],
        ["::ffff:127.0.0.1"],
        ["64:ff9b::7f00:1"],
        ["93.184.215.14", "192.168.1.10"],
    ],
)
def test_a_name_that_resolves_to_any_private_address_is_refused(answers):
    resolve = resolver_for({"sale.example.com": answers})

    with pytest.raises(UrlRejected) as refused:
        run(validate_page_url("https://sale.example.com/", resolve))

    assert refused.value.reason == "private_address"


def test_an_unknown_host_is_refused_as_unresolvable():
    with pytest.raises(UrlRejected) as refused:
        run(validate_page_url("https://nowhere.example.com/", resolver_for({})))

    assert refused.value.reason == "unresolvable"


def test_a_name_with_only_public_addresses_is_accepted():
    resolve = resolver_for({"www.cos.com": ["93.184.215.14", "2606:2800:21f:cb07:6820:80da:af6b:8b2c"]})

    assert run(validate_page_url("https://www.cos.com/sale", resolve)) == "https://www.cos.com/sale"


@pytest.mark.parametrize(
    ("address", "public"),
    [("8.8.8.8", True), ("10.1.2.3", False), ("172.16.0.1", False), ("169.254.1.1", False),
     ("0.0.0.0", False), ("2001:4860:4860::8888", True), ("fe80::1", False), ("2002:7f00:1::", False)],
)
def test_public_address_classification(address, public):
    assert is_public_address(ipaddress.ip_address(address)) is public
