"""Pure unit tests for centralized IP address SSRF policy."""

from __future__ import annotations

import ipaddress

import pytest

from seedwork.infra.ip_policy import (
    IpRestrictionReason,
    evaluate_ip_ssrf_policy,
    is_allowed_private_ip,
    is_ip_always_restricted,
    is_ip_private_or_restricted,
)


@pytest.mark.parametrize(
    "raw_ip",
    [
        "8.8.8.8",
        "1.1.1.1",
        "2606:4700:4700::1111",
        "::ffff:8.8.8.8",
    ],
)
def test_global_unicast_ips_allowed_by_default(raw_ip: str) -> None:
    ip = ipaddress.ip_address(raw_ip)
    assert is_ip_always_restricted(ip) is False
    assert is_ip_private_or_restricted(ip) is False
    assert evaluate_ip_ssrf_policy(ip, allow_private_ips=False) is None
    assert evaluate_ip_ssrf_policy(ip, allow_private_ips=True) is None


@pytest.mark.parametrize(
    "raw_ip",
    [
        "127.0.0.1",
        "::1",
        "::ffff:127.0.0.1",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.1",
        "fc00::1",
        "fd00::1",
    ],
)
def test_private_and_loopback_ips_respect_allow_private_flag(raw_ip: str) -> None:
    ip = ipaddress.ip_address(raw_ip)
    assert is_ip_always_restricted(ip) is False
    assert is_ip_private_or_restricted(ip) is True
    assert is_allowed_private_ip(ip) is True
    assert evaluate_ip_ssrf_policy(ip, allow_private_ips=False) == IpRestrictionReason.NON_GLOBAL
    assert evaluate_ip_ssrf_policy(ip, allow_private_ips=True) is None


@pytest.mark.parametrize(
    "raw_ip",
    [
        "169.254.169.254",
        "::ffff:169.254.169.254",
        "fe80::1",
        "fd00:ec2::254",
        "100.64.0.1",
        "100.100.100.200",
        "::ffff:100.100.100.200",
        "0.0.0.1",
        "::",
        "224.0.0.1",
        "ff02::1",
        "240.0.0.1",
        "192.0.2.1",
        "198.18.0.1",
        "198.51.100.1",
        "203.0.113.1",
        "64:ff9b::169.254.169.254",
        "64:ff9b:1::1",
        "100::1",
        "2001:db8::1",
        "2002:a9fe:a9fe::1",
        "2002:0808:0808::1",
        "2001:0000:4136:e378:8000:63bf:3fff:fdd2",
    ],
)
def test_always_restricted_ips_blocked_even_when_private_allowed(raw_ip: str) -> None:
    ip = ipaddress.ip_address(raw_ip)
    assert is_ip_always_restricted(ip) is True
    assert is_ip_private_or_restricted(ip) is True
    assert is_allowed_private_ip(ip) is False
    assert (
        evaluate_ip_ssrf_policy(ip, allow_private_ips=False)
        == IpRestrictionReason.ALWAYS_RESTRICTED
    )
    assert (
        evaluate_ip_ssrf_policy(ip, allow_private_ips=True) == IpRestrictionReason.ALWAYS_RESTRICTED
    )


def test_ipv4_unspecified_zero_address_always_restricted() -> None:
    ip = ipaddress.IPv4Address(0)
    assert is_ip_always_restricted(ip) is True
    assert is_allowed_private_ip(ip) is False
    assert (
        evaluate_ip_ssrf_policy(ip, allow_private_ips=True) == IpRestrictionReason.ALWAYS_RESTRICTED
    )
