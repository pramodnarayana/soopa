"""Unit tests for EDI ParamikoSftpClient outbound delivery adapter."""

from __future__ import annotations

import pytest

from edi.adapters.outbound.pipeline.sftp import ParamikoSftpClient
from edi.ports.outbound.exceptions import PortConnectionError


@pytest.mark.asyncio
async def test_paramiko_sftp_client_blocks_loopback_by_default() -> None:
    adapter = ParamikoSftpClient()

    with pytest.raises(PortConnectionError, match="SSRF blocked"):
        await adapter.deliver(
            host="127.0.0.1",
            port=2222,
            username="testuser",
            password="",
            host_key="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestHostKey",
            client_key="placeholder-client-key",
            remote_path="upload",
            filename="order.edi",
            payload=b"ISA*00*",
        )


@pytest.mark.asyncio
async def test_paramiko_sftp_client_requires_host_key() -> None:
    adapter = ParamikoSftpClient()

    with pytest.raises(ValueError, match="SFTP host_key is required"):
        await adapter.deliver(
            host="sftp.example.com",
            port=22,
            username="testuser",
            password="",
            host_key=None,
            client_key="placeholder-client-key",
            remote_path="upload",
            filename="order.edi",
            payload=b"ISA*00*",
        )
