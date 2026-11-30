"""Centralized IP address SSRF policy shared across outbound network clients."""

from __future__ import annotations

import ipaddress
from enum import StrEnum

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

# Special IPv4 ranges unconditionally forbidden even when private/loopback targets are allowed:
# - 0.0.0.0/8: "This network" (RFC 1122; Linux routes 0.0.0.x to local host)
# - 100.64.0.0/10: Shared Address Space / CGNAT (RFC 6598; includes Alibaba IMDS 100.100.100.200)
# - 192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24: Documentation TEST-NETs (RFC 5737)
# - 198.18.0.0/15: Benchmarking (RFC 2544)
_ALWAYS_RESTRICTED_V4_NETWORKS: tuple[ipaddress.IPv4Network, ...] = (
    ipaddress.IPv4Network("0.0.0.0/8"),
    ipaddress.IPv4Network("100.64.0.0/10"),
    ipaddress.IPv4Network("192.0.2.0/24"),
    ipaddress.IPv4Network("198.18.0.0/15"),
    ipaddress.IPv4Network("198.51.100.0/24"),
    ipaddress.IPv4Network("203.0.113.0/24"),
)

# Special IPv6 ranges unconditionally forbidden even when private/loopback targets are allowed:
# - fd00:ec2::254/128: AWS EC2 IPv6 IMDSv2 endpoint
# - 64:ff9b::/96 & 64:ff9b:1::/48: NAT64 translation prefixes (RFC 6052 / RFC 8215)
# - 100::/64: Discard-Only Address Block (RFC 6666)
# - 2001:db8::/32: Documentation (RFC 3849)
_ALWAYS_RESTRICTED_V6_NETWORKS: tuple[ipaddress.IPv6Network, ...] = (
    ipaddress.IPv6Network("fd00:ec2::254/128"),
    ipaddress.IPv6Network("64:ff9b::/96"),
    ipaddress.IPv6Network("64:ff9b:1::/48"),
    ipaddress.IPv6Network("100::/64"),
    ipaddress.IPv6Network("2001:db8::/32"),
)


class IpRestrictionReason(StrEnum):
    """Reason why an IP address was classified as restricted by SSRF policy."""

    ALWAYS_RESTRICTED = "always_restricted"
    NON_GLOBAL = "non_global"


def _unwrap_ipv4_mapped(ip: IPAddress) -> IPAddress:
    """Unwraps IPv4-mapped IPv6 addresses (::ffff:a.b.c.d) to their underlying IPv4Address."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def is_ip_always_restricted(ip: IPAddress) -> bool:
    """Returns True for IP addresses forbidden even when private/loopback targets are enabled.

    Blocks cloud metadata endpoints (AWS IPv4/IPv6 IMDS, Alibaba CGNAT IMDS), link-local,
    multicast, unspecified, non-loopback reserved, CGNAT, 0.0.0.0/8, NAT64, 6to4, and Teredo.
    """
    if isinstance(ip, ipaddress.IPv6Address) and (
        ip.sixtofour is not None or ip.teredo is not None
    ):
        return True

    effective = _unwrap_ipv4_mapped(ip)
    if (
        effective.is_link_local
        or effective.is_multicast
        or effective.is_unspecified
        or (effective.is_reserved and not effective.is_loopback)
    ):
        return True

    if isinstance(effective, ipaddress.IPv4Address):
        return any(effective in network for network in _ALWAYS_RESTRICTED_V4_NETWORKS)
    return any(effective in network for network in _ALWAYS_RESTRICTED_V6_NETWORKS)


def is_ip_private_or_restricted(ip: IPAddress) -> bool:
    """Returns True for any address that is not a safe globally routable unicast IP."""
    if is_ip_always_restricted(ip):
        return True
    effective = _unwrap_ipv4_mapped(ip)
    return not effective.is_global


def is_allowed_private_ip(ip: IPAddress) -> bool:
    """Returns True only for RFC 1918 / ULA private or loopback IPs outside always-restricted ranges."""
    if is_ip_always_restricted(ip):
        return False
    effective = _unwrap_ipv4_mapped(ip)
    return bool(effective.is_private or effective.is_loopback)


def evaluate_ip_ssrf_policy(
    ip: IPAddress,
    *,
    allow_private_ips: bool = False,
) -> IpRestrictionReason | None:
    """Evaluates an IP address against SSRF policy using strict allowlist semantics.

    Returns None when the address is permitted, or an IpRestrictionReason when blocked.
    """
    if is_ip_always_restricted(ip):
        return IpRestrictionReason.ALWAYS_RESTRICTED

    effective = _unwrap_ipv4_mapped(ip)
    if effective.is_global:
        return None
    if allow_private_ips and (effective.is_private or effective.is_loopback):
        return None
    return IpRestrictionReason.NON_GLOBAL
