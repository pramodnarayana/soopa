"""SSRF protection, private IP blocking, and DNS rebinding prevention."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlparse

import structlog
from seedwork.infra.ip_policy import (
    evaluate_ip_ssrf_policy,
    is_allowed_private_ip,
    is_ip_private_or_restricted,
)

from ..exceptions import SsrfSecurityError, SsrfViolationReason

logger = structlog.get_logger(__name__)

_AddrInfoEntry = tuple[
    socket.AddressFamily,
    socket.SocketKind,
    int,
    str,
    tuple[str, int] | tuple[str, int, int, int] | tuple[int, bytes],
]
_AddrInfoList = list[_AddrInfoEntry]

_override_dns: ContextVar[tuple[str, tuple[str, ...]] | None] = ContextVar(
    "override_dns", default=None
)
_orig_getaddrinfo = socket.getaddrinfo


def _normalize_addrinfo_host(host: bytes | str | None) -> str | None:
    if isinstance(host, bytes):
        return host.decode("ascii", errors="ignore").lower()
    if isinstance(host, str):
        return host.lower()
    return None


def _is_localhost_domain(hostname: str) -> bool:
    """Return True for RFC 6761 reserved localhost names (`localhost` or `*.localhost`)."""
    normalized = hostname.rstrip(".").lower()
    return normalized == "localhost" or (
        normalized.endswith(".localhost")
        and not normalized.startswith(".")
        and ".." not in normalized
    )


def _resolve_host_addr_info(
    hostname: str,
    *,
    allow_private_ips: bool,
) -> _AddrInfoList:
    """Resolve hostname via OS DNS, with RFC 6761 `*.localhost` loopback fallback in dev mode."""
    try:
        return _orig_getaddrinfo(hostname, None)
    except socket.gaierror:
        # macOS mDNSResponder and container /etc/hosts lack wildcard *.localhost resolution.
        if allow_private_ips and _is_localhost_domain(hostname):
            return _orig_getaddrinfo("127.0.0.1", None)
        raise


def _select_safe_ips(
    addr_info: _AddrInfoList,
    *,
    allow_private_ips: bool,
) -> tuple[str, ...]:
    """Return all unique resolved IPs permitted by SSRF policy, preserving resolution order."""
    seen: set[str] = set()
    safe_ips: list[str] = []
    for addr in addr_info:
        ip_str = str(addr[4][0])
        if ip_str in seen:
            continue
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if evaluate_ip_ssrf_policy(ip, allow_private_ips=allow_private_ips) is None:
            seen.add(ip_str)
            safe_ips.append(ip_str)
    return tuple(safe_ips)


def get_pinned_ips_for_host(host: str) -> tuple[str, ...]:
    """Return all pinned IP addresses for `host` while an `ssrf_safe_context` override is active."""
    override = _override_dns.get()
    if override and host.rstrip(".").lower() == override[0].rstrip("."):
        return override[1]
    return ()


def _patched_getaddrinfo(
    host: bytes | str | None,
    port: bytes | str | int | None,
    family: int = 0,
    type: int = 0,
    proto: int = 0,
    flags: int = 0,
) -> _AddrInfoList:
    normalized_host = _normalize_addrinfo_host(host)
    if normalized_host is not None:
        pinned_ips = get_pinned_ips_for_host(normalized_host)
        if pinned_ips:
            resolved: _AddrInfoList = []
            last_exc: socket.gaierror | None = None
            for pinned_ip in pinned_ips:
                try:
                    resolved.extend(_orig_getaddrinfo(pinned_ip, port, family, type, proto, flags))
                except socket.gaierror as exc:
                    last_exc = exc
                    continue
            if resolved:
                return resolved
            raise last_exc or socket.gaierror(
                socket.EAI_NONAME,
                f"No pinned IP addresses matched address family for host '{normalized_host}'",
            )
    return _orig_getaddrinfo(host, port, family, type, proto, flags)


# Apply idempotent socket patching
socket.getaddrinfo = _patched_getaddrinfo

__all__ = [
    "get_pinned_ips_for_host",
    "get_safe_ip",
    "is_allowed_private_ip",
    "is_ip_private_or_restricted",
    "ssrf_safe_context",
    "validate_target_url",
]


def validate_target_url(url: str, allow_private_ips: bool = False) -> bool:
    """Validates target URL scheme, hostname, and resolved IP addresses to prevent SSRF attacks."""
    try:
        parsed = urlparse(url)

        # 1. Enforce HTTP and HTTPS schemes only
        if parsed.scheme not in ("http", "https"):
            logger.error("ssrf_check_invalid_scheme", parsed_scheme=parsed.scheme, url=url)
            return False

        # 2. Reject URLs without hostname
        if not parsed.hostname:
            logger.error("ssrf_check_missing_hostname", url=url)
            return False

        # 3. Resolve all A and AAAA records for the hostname
        try:
            addr_info = _resolve_host_addr_info(
                parsed.hostname, allow_private_ips=allow_private_ips
            )
        except socket.gaierror as exc:
            logger.error(
                "ssrf_check_unresolvable_hostname",
                hostname=parsed.hostname,
                error=str(exc),
            )
            return False

        for addr in addr_info:
            ip_str = addr[4][0]
            try:
                ip = ipaddress.ip_address(ip_str)
            except ValueError:
                return False

            restriction_reason = evaluate_ip_ssrf_policy(ip, allow_private_ips=allow_private_ips)
            if restriction_reason is not None:
                logger.error(
                    "ssrf_check_restricted_ip_blocked",
                    hostname=parsed.hostname,
                    resolved_ip=str(ip),
                    reason=restriction_reason.value,
                )
                return False

        return True
    except (ValueError, OSError) as exc:
        logger.error("ssrf_validation_network_failure", url=url, error=str(exc))
        return False


def get_safe_ip(hostname: str, allow_private_ips: bool = False) -> str | None:
    """Resolves and returns the first safe public IP for the given hostname."""
    try:
        addr_info = _resolve_host_addr_info(hostname, allow_private_ips=allow_private_ips)
    except socket.gaierror:
        return None
    safe_ips = _select_safe_ips(addr_info, allow_private_ips=allow_private_ips)
    return safe_ips[0] if safe_ips else None


@contextmanager
def ssrf_safe_context(url: str, allow_private_ips: bool = False) -> Iterator[None]:
    """Context manager that pins the validated IP address for the given URL hostname

    to prevent DNS rebinding TOCTOU SSRF attacks during the HTTP request execution.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SsrfSecurityError(
            f"Invalid URL scheme '{parsed.scheme}'; only 'http' and 'https' are permitted",
            url=url,
            reason=SsrfViolationReason.INVALID_SCHEME,
        )
    if not parsed.hostname:
        raise SsrfSecurityError(
            f"Missing hostname in target URL '{url}'",
            url=url,
            reason=SsrfViolationReason.MISSING_HOSTNAME,
        )

    try:
        addr_info = _resolve_host_addr_info(parsed.hostname, allow_private_ips=allow_private_ips)
    except socket.gaierror as exc:
        raise SsrfSecurityError(
            f"DNS resolution failed for target host '{parsed.hostname}'",
            url=url,
            reason=SsrfViolationReason.UNRESOLVABLE_HOST,
            cause=exc,
        ) from exc

    safe_ips = _select_safe_ips(addr_info, allow_private_ips=allow_private_ips)
    if not safe_ips:
        raise SsrfSecurityError(
            f"SSRF validation failed: host '{parsed.hostname}' resolved exclusively to restricted IP addresses",
            url=url,
            reason=SsrfViolationReason.RESTRICTED_IP,
        )

    token = _override_dns.set((parsed.hostname, safe_ips))
    try:
        yield
    finally:
        _override_dns.reset(token)
