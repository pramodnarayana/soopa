"""Unit tests for SSRF protection and DNS pinning."""

from __future__ import annotations

import ipaddress
import socket

import pytest
from shttp.exceptions import SsrfSecurityError, SsrfViolationReason
from shttp.security.ssrf import (
    _is_localhost_domain,
    get_safe_ip,
    is_ip_private_or_restricted,
    ssrf_safe_context,
    validate_target_url,
)


def test_validate_target_url_schemes() -> None:
    assert validate_target_url("ftp://example.com") is False
    assert validate_target_url("file:///etc/passwd") is False
    assert validate_target_url("gopher://example.com") is False
    assert validate_target_url("http://") is False


def test_validate_target_url_unresolvable_hostname() -> None:
    assert validate_target_url("http://this-hostname-definitely-does-not-exist-12345.org") is False


def test_is_ip_private_or_restricted() -> None:
    assert is_ip_private_or_restricted(ipaddress.ip_address("127.0.0.1")) is True
    assert is_ip_private_or_restricted(ipaddress.ip_address("10.0.0.1")) is True
    assert is_ip_private_or_restricted(ipaddress.ip_address("192.168.1.1")) is True
    assert is_ip_private_or_restricted(ipaddress.ip_address("169.254.169.254")) is True
    assert is_ip_private_or_restricted(ipaddress.ip_address("224.0.0.1")) is True
    assert is_ip_private_or_restricted(ipaddress.ip_address("8.8.8.8")) is False
    assert is_ip_private_or_restricted(ipaddress.ip_address("1.1.1.1")) is False


def test_get_safe_ip() -> None:
    # Test private IPs natively without mocking
    assert get_safe_ip("10.0.0.1", allow_private_ips=False) is None
    assert get_safe_ip("10.0.0.1", allow_private_ips=True) == "10.0.0.1"
    assert get_safe_ip("127.0.0.1", allow_private_ips=False) is None
    assert get_safe_ip("127.0.0.1", allow_private_ips=True) == "127.0.0.1"

    # AWS IMDS and link-local must NEVER be allowed even if allow_private_ips=True
    assert get_safe_ip("169.254.169.254", allow_private_ips=True) is None
    assert get_safe_ip("fe80::1", allow_private_ips=True) is None
    assert get_safe_ip("fd00:ec2::254", allow_private_ips=True) is None
    assert get_safe_ip("100.64.0.1", allow_private_ips=False) is None
    assert get_safe_ip("100.100.100.200", allow_private_ips=True) is None
    assert get_safe_ip("2002:a9fe:a9fe::1", allow_private_ips=True) is None
    assert validate_target_url("http://169.254.169.254", allow_private_ips=True) is False
    assert validate_target_url("http://100.100.100.200", allow_private_ips=False) is False

    # IPv6 loopback obeys allow_private_ips (despite IPv6 ::1 having is_reserved=True in stdlib)
    assert get_safe_ip("::1", allow_private_ips=False) is None
    assert get_safe_ip("::1", allow_private_ips=True) == "::1"

    # Test public IPs natively without mocking
    assert get_safe_ip("8.8.8.8") == "8.8.8.8"
    assert get_safe_ip("1.1.1.1") == "1.1.1.1"


def test_ssrf_safe_context_pinning() -> None:
    # Pin safe public IP natively
    with ssrf_safe_context("https://8.8.8.8/api"):
        res = socket.getaddrinfo("8.8.8.8", 443)
        assert res[0][4][0] == "8.8.8.8"

    # Block restricted private IP natively
    with (
        pytest.raises(SsrfSecurityError) as exc_info,
        ssrf_safe_context("http://127.0.0.1/api", allow_private_ips=False),
    ):
        pass
    assert exc_info.value.reason == SsrfViolationReason.RESTRICTED_IP
    assert exc_info.value.classify().value == "SECURITY_VIOLATION"

    # Invalid URL scheme raises SsrfSecurityError
    with pytest.raises(SsrfSecurityError) as exc_info, ssrf_safe_context("ftp://8.8.8.8"):
        pass
    assert exc_info.value.reason == SsrfViolationReason.INVALID_SCHEME
    assert exc_info.value.classify().value == "SECURITY_VIOLATION"

    # Missing hostname raises SsrfSecurityError
    with pytest.raises(SsrfSecurityError) as exc_info, ssrf_safe_context("http://"):
        pass
    assert exc_info.value.reason == SsrfViolationReason.MISSING_HOSTNAME


def test_ssrf_safe_context_unresolvable_hostname() -> None:
    # RFC 2606 reserves .invalid so DNS resolution is guaranteed to fail natively
    with (
        pytest.raises(SsrfSecurityError) as exc_info,
        ssrf_safe_context("http://unresolvable-test.invalid"),
    ):
        pass
    assert exc_info.value.reason == SsrfViolationReason.UNRESOLVABLE_HOST


def test_validate_target_url_localhost_subdomain_allowed_when_private_ips_enabled() -> None:
    url = "http://greatlakes.as2.localhost:8001/inbox"
    assert validate_target_url(url, allow_private_ips=False) is False
    assert validate_target_url(url, allow_private_ips=True) is True


def test_get_safe_ip_localhost_subdomain_falls_back_to_loopback_when_private_ips_enabled() -> None:
    host = "chrobinson.test.as2.localhost"
    assert get_safe_ip(host, allow_private_ips=False) is None
    assert get_safe_ip(host, allow_private_ips=True) == "127.0.0.1"


def test_ssrf_safe_context_pins_localhost_subdomain_when_private_ips_enabled() -> None:
    url = "http://greatlakes.as2.localhost:8001/inbox"
    with (
        pytest.raises(SsrfSecurityError),
        ssrf_safe_context(url, allow_private_ips=False),
    ):
        pass

    with ssrf_safe_context(url, allow_private_ips=True):
        res_str = socket.getaddrinfo("greatlakes.as2.localhost", 8001)
        assert res_str[0][4][0] == "127.0.0.1"
        res_bytes = socket.getaddrinfo(b"GREATLAKES.AS2.LOCALHOST", 8001)
        assert res_bytes[0][4][0] == "127.0.0.1"


def test_is_localhost_domain_rejects_empty_dns_labels() -> None:
    assert _is_localhost_domain("localhost") is True
    assert _is_localhost_domain("greatlakes.as2.localhost.") is True
    assert _is_localhost_domain(".localhost") is False
    assert _is_localhost_domain("a..localhost") is False


def test_patched_getaddrinfo_does_not_fall_back_to_os_dns_when_pinned_family_mismatches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fallback_calls: list[object] = []

    def fake_orig(
        host: bytes | str | None,
        port: bytes | str | int | None,
        family: int = 0,
        type: int = 0,
        proto: int = 0,
        flags: int = 0,
    ) -> list[
        tuple[
            socket.AddressFamily,
            socket.SocketKind,
            int,
            str,
            tuple[str, int] | tuple[str, int, int, int],
        ]
    ]:
        if host == "greatlakes.as2.localhost":
            fallback_calls.append((host, family))
            return []
        if host == "127.0.0.1" and family == socket.AF_INET6:
            raise socket.gaierror(socket.EAI_NONAME, "no IPv6 match")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 8001))]

    with ssrf_safe_context("http://greatlakes.as2.localhost:8001/inbox", allow_private_ips=True):
        monkeypatch.setattr("shttp.security.ssrf._orig_getaddrinfo", fake_orig)
        with pytest.raises(socket.gaierror):
            socket.getaddrinfo("greatlakes.as2.localhost", 8001, family=socket.AF_INET6)

    assert fallback_calls == []
