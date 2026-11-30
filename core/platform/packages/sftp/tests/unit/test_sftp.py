"""Unit tests for centralized platform SFTP package."""

from __future__ import annotations

import socket
from datetime import UTC, datetime

import paramiko
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sftp.client import (
    SftpConnectionConfig,
    SftpFileMetadata,
    create_ssh_client,
)
from sftp.client import (
    test_sftp_connection as run_test_sftp_connection,
)
from sftp.exceptions import (
    SftpAuthenticationError,
    SftpHostValidationError,
)
from sftp.keys import parse_client_private_key, setup_host_key
from sftp.patches import apply_legacy_algorithm_support
from sftp.policies import DiagnosticHostKeyPolicy
from sftp.security import resolve_and_validate_host


def _generate_rsa_private_key_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return pem.decode("utf-8")


def test_resolve_and_validate_host_empty_raises() -> None:
    with pytest.raises(SftpHostValidationError, match="Host cannot be empty"):
        resolve_and_validate_host("")


def test_resolve_and_validate_host_ssrf_blocked() -> None:
    # 127.0.0.1 is loopback and not globally routable
    with pytest.raises(SftpHostValidationError, match="SSRF blocked"):
        resolve_and_validate_host("127.0.0.1", allow_local=False)


def test_resolve_and_validate_host_allow_local() -> None:
    ips = resolve_and_validate_host("127.0.0.1", allow_local=True)
    assert "127.0.0.1" in ips


def test_resolve_and_validate_host_allows_ipv6_loopback_when_allow_local() -> None:
    # Python's ipaddress marks IPv6 ::1 as both is_loopback and is_reserved (::/8).
    ips = resolve_and_validate_host("::1", allow_local=True)
    assert "::1" in ips


def test_resolve_and_validate_host_blocks_ipv6_loopback_when_not_allow_local() -> None:
    with pytest.raises(SftpHostValidationError, match="SSRF blocked"):
        resolve_and_validate_host("::1", allow_local=False)


def test_resolve_and_validate_host_allows_localhost_when_allow_local() -> None:
    ips = resolve_and_validate_host("localhost", allow_local=True)
    assert any(ip in {"127.0.0.1", "::1"} for ip in ips)


def test_resolve_and_validate_host_blocks_imds_even_when_allow_local() -> None:
    with pytest.raises(SftpHostValidationError, match="SSRF blocked"):
        resolve_and_validate_host("169.254.169.254", allow_local=True)


def test_resolve_and_validate_host_blocks_unspecified_even_when_allow_local() -> None:
    with pytest.raises(SftpHostValidationError, match="SSRF blocked"):
        resolve_and_validate_host("::", allow_local=True)


def test_resolve_and_validate_host_blocks_ipv4_mapped_imds_even_when_allow_local() -> None:
    with pytest.raises(SftpHostValidationError, match="SSRF blocked"):
        resolve_and_validate_host("::ffff:169.254.169.254", allow_local=True)


def test_resolve_and_validate_host_blocks_reserved_even_when_allow_local() -> None:
    with pytest.raises(SftpHostValidationError, match="SSRF blocked"):
        resolve_and_validate_host("240.0.0.1", allow_local=True)


@pytest.mark.parametrize(
    "restricted_host",
    [
        "fd00:ec2::254",
        "100.100.100.200",
        "2002:a9fe:a9fe::1",
        "64:ff9b::169.254.169.254",
    ],
)
def test_resolve_and_validate_host_blocks_cloud_imds_and_tunnel_vectors(
    restricted_host: str,
) -> None:
    with pytest.raises(SftpHostValidationError, match="SSRF blocked"):
        resolve_and_validate_host(restricted_host, allow_local=True)


def test_create_ssh_client_pins_validated_socket_without_second_dns_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prevents DNS rebinding (TOCTOU) by passing a pre-connected socket to Paramiko."""
    resolve_calls = 0

    def fake_getaddrinfo(
        host: str,
        port: int,
        type: int = 0,
    ) -> list[tuple[int, int, int, str, tuple[str, int]]]:
        nonlocal resolve_calls
        resolve_calls += 1
        assert host == "partner.sftp.test"
        return [
            (socket.AF_INET6, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("::1", port)),
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", port)),
        ]

    attempted_addrs: list[tuple[int, tuple[str, int]]] = []

    class FakeSocket:
        def __init__(self, family: int, sock_type: int) -> None:
            self.family = family
            self.sock_type = sock_type
            self.timeout: float | None = None
            self.connected_addr: tuple[str, int] | None = None
            self.closed = False

        def settimeout(self, value: float | None) -> None:
            self.timeout = value

        def connect(self, addr: tuple[str, int]) -> None:
            attempted_addrs.append((self.family, addr))
            # Simulate IPv6 connection refused to prove dual-stack failover to validated IPv4
            if self.family == socket.AF_INET6:
                raise ConnectionRefusedError("IPv6 listener unavailable")
            self.connected_addr = addr

        def close(self) -> None:
            self.closed = True

    created_sockets: list[FakeSocket] = []

    def fake_socket(family: int, sock_type: int) -> FakeSocket:
        sock = FakeSocket(family, sock_type)
        created_sockets.append(sock)
        return sock

    captured: dict[str, object] = {}

    def fake_connect(
        _self: paramiko.SSHClient,
        *,
        hostname: str,
        port: int,
        sock: object = None,
        **_kwargs: object,
    ) -> None:
        captured["hostname"] = hostname
        captured["port"] = port
        captured["sock"] = sock

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(socket, "socket", fake_socket)
    monkeypatch.setattr(paramiko.SSHClient, "connect", fake_connect)

    client = create_ssh_client(
        SftpConnectionConfig(
            host="partner.sftp.test",
            port=2222,
            username="edi",
            private_key=_generate_rsa_private_key_pem(),
            allow_local=True,
            timeout_seconds=2.0,
        )
    )
    client.close()

    assert resolve_calls == 1
    assert attempted_addrs == [
        (socket.AF_INET6, ("::1", 2222)),
        (socket.AF_INET, ("127.0.0.1", 2222)),
    ]
    assert created_sockets[0].closed is True
    assert captured["sock"] is created_sockets[1]
    assert created_sockets[1].connected_addr == ("127.0.0.1", 2222)
    assert captured["hostname"] == "partner.sftp.test"
    assert captured["port"] == 2222


def test_parse_client_private_key_rsa() -> None:
    pem = _generate_rsa_private_key_pem()
    pkey = parse_client_private_key(pem)
    assert isinstance(pkey, paramiko.RSAKey)


def test_parse_client_private_key_invalid_raises() -> None:
    with pytest.raises(SftpAuthenticationError, match="Failed to parse private key"):
        parse_client_private_key("invalid-private-key-data")


def test_setup_host_key_autoadd_policy_when_none() -> None:
    client = paramiko.SSHClient()
    setup_host_key(client, "sftp.example.com", 22, host_key_string=None)
    assert len(client.get_host_keys()) == 0
    assert isinstance(client._policy, paramiko.AutoAddPolicy)


def test_setup_host_key_reject_policy_when_provided() -> None:
    client = paramiko.SSHClient()
    rsa_key = paramiko.RSAKey.generate(2048)
    host_key_str = f"ssh-rsa {rsa_key.get_base64()} test@example.com"
    setup_host_key(client, "sftp.example.com", 22, host_key_string=host_key_str)
    assert client.get_host_keys().lookup("sftp.example.com") is not None
    assert isinstance(client._policy, paramiko.RejectPolicy)


def test_diagnostic_host_key_policy() -> None:
    policy = DiagnosticHostKeyPolicy()
    client = paramiko.SSHClient()
    # Should silently pass without raising
    policy.missing_host_key(client, "sftp.example.com", paramiko.RSAKey.generate(2048))


def test_apply_legacy_algorithm_support_idempotency() -> None:
    apply_legacy_algorithm_support()
    apply_legacy_algorithm_support()
    if hasattr(paramiko.Transport, "_preferred_keys"):
        assert "ssh-rsa" in paramiko.Transport._preferred_keys


def test_sftp_file_metadata() -> None:
    now = datetime.now(UTC)
    meta = SftpFileMetadata(filename="orders.edi", size_bytes=2048, modified_at=now)
    assert meta.filename == "orders.edi"
    assert meta.size_bytes == 2048
    assert meta.modified_at == now


@pytest.mark.asyncio
async def test_test_sftp_connection_failure() -> None:
    config = SftpConnectionConfig(
        host="127.0.0.1",
        port=2222,
        username="nonexistent",
        password="bad",
        allow_local=True,
        timeout_seconds=0.1,
    )
    success, error = await run_test_sftp_connection(config)
    assert success is False
    assert error is not None
