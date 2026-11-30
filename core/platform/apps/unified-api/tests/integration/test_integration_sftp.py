"""Integration tests for V1 tenant-scoped SFTP Connections CRUD and security guards."""

from collections.abc import Callable

import httpx
import pytest
from edi.adapters.outbound.sftp.paramiko_sftp_tester import ParamikoSftpTesterAdapter
from fastapi import FastAPI

from unified_api.adapters.inbound.http.dependencies.edi.services import get_sftp_tester

pytestmark = pytest.mark.integration


class _StubSftpTester:
    def __init__(self, responder: Callable[[], tuple[bool, str | None]]) -> None:
        self._responder = responder
        self.calls: list[tuple[str, int, str, str | None, str | None]] = []

    async def test_connection(
        self,
        host: str,
        port: int,
        username: str,
        password: str | None = None,
        client_key_string: str | None = None,
    ) -> tuple[bool, str | None]:
        self.calls.append((host, port, username, password, client_key_string))
        return self._responder()


@pytest.mark.asyncio
async def test_sftp_connections_crud_security_guards(
    app: FastAPI,
    auth_client: httpx.AsyncClient,
    seeded_api_token: dict[str, str],
) -> None:
    tenant_id = seeded_api_token["tenant_id"]
    partners_url = f"/api/v1/tenants/{tenant_id}/edi/trading-partners"
    sftp_url = f"/api/v1/tenants/{tenant_id}/edi/sftp/connections"

    # 1. Create a TradingPartner to anchor SFTP connections
    tp_res = await auth_client.post(
        partners_url,
        json={"name": "Integration SFTP Corp"},
    )
    assert tp_res.status_code == 201, tp_res.text
    trading_partner_id = tp_res.json()["id"]

    # 2. Ad-hoc test rejects raw credentials_vault_ref (422 extra forbidden)
    idor_test_res = await auth_client.post(
        f"{sftp_url}/test",
        json={
            "host": "8.8.8.8",
            "port": 22,
            "username": "testuser",
            "credentials_vault_ref": "vault://as2_key/other-tenant-secret",
        },
    )
    assert idor_test_res.status_code == 422

    # 3. Create rejects raw credentials_vault_ref (422 extra forbidden)
    idor_create_res = await auth_client.post(
        sftp_url,
        json={
            "trading_partner_id": trading_partner_id,
            "name": "IDOR SFTP",
            "host": "sftp.example.com",
            "port": 22,
            "username": "testuser",
            "credentials_vault_ref": "vault://as2_key/other-tenant-secret",
        },
    )
    assert idor_create_res.status_code == 422

    # 4a. SSRF protection ALWAYS blocks cloud metadata / link-local addresses (even with allow_local)
    imds_res = await auth_client.post(
        f"{sftp_url}/test",
        json={
            "host": "169.254.169.254",
            "port": 22,
            "username": "testuser",
            "password": "ephemeral-test-value",
        },
    )
    assert imds_res.status_code == 200
    assert imds_res.json()["success"] is False
    assert "SSRF blocked" in imds_res.json()["reason"]

    # 4b. Production SSRF posture (allow_local=False) blocks loopback/private addresses
    edi_sub_app: FastAPI | None = app.state.edi_app
    assert edi_sub_app is not None
    strict_tester = ParamikoSftpTesterAdapter(allow_local=False)
    edi_sub_app.dependency_overrides[get_sftp_tester] = lambda: strict_tester
    try:
        ssrf_res = await auth_client.post(
            f"{sftp_url}/test",
            json={
                "host": "127.0.0.1",
                "port": 22,
                "username": "testuser",
                "password": "ephemeral-test-value",
            },
        )
        assert ssrf_res.status_code == 200
        assert ssrf_res.json()["success"] is False
        assert "SSRF blocked" in ssrf_res.json()["reason"]
    finally:
        edi_sub_app.dependency_overrides.pop(get_sftp_tester, None)

    # 5. Create SFTP Connection without credentials returns 422/400 validation error
    missing_creds = await auth_client.post(
        sftp_url,
        json={
            "trading_partner_id": trading_partner_id,
            "name": "Missing Creds SFTP",
            "host": "sftp.example.com",
            "port": 22,
            "username": "testuser",
        },
    )
    assert missing_creds.status_code in (400, 422)

    # 6. Create password-authenticated SFTP Connection
    pw_value = "stored-sftp-fixture-val"
    res = await auth_client.post(
        sftp_url,
        json={
            "trading_partner_id": trading_partner_id,
            "name": "Integration Test SFTP",
            "host": "8.8.8.8",
            "port": 22,
            "username": "pwuser",
            "password": pw_value,
            "inbound_remote_path": "/inbound",
            "outbound_remote_path": "/outbound",
        },
    )
    assert res.status_code == 201, res.text
    conn = res.json()
    conn_id = conn["id"]
    assert conn["name"] == "Integration Test SFTP"
    assert conn["has_password"] is True

    # 7. Update SFTP Connection
    upd_res = await auth_client.patch(
        f"{sftp_url}/{conn_id}",
        json={"name": "Updated Test SFTP", "port": 2222},
    )
    assert upd_res.status_code == 200, upd_res.text
    assert upd_res.json()["name"] == "Updated Test SFTP"
    assert upd_res.json()["port"] == 2222

    # 8. Test Saved & Ad-Hoc SFTP Connection via injected stub tester
    stub_tester = _StubSftpTester(lambda: (True, None))
    edi_sub_app.dependency_overrides[get_sftp_tester] = lambda: stub_tester
    try:
        saved_ok = await auth_client.post(f"{sftp_url}/{conn_id}/test")
        assert saved_ok.status_code == 200
        assert saved_ok.json()["success"] is True
        assert stub_tester.calls[-1] == ("8.8.8.8", 2222, "pwuser", pw_value, None)

        missing_conn = await auth_client.post(f"{sftp_url}/sftp_missing_conn/test")
        assert missing_conn.status_code == 404
    finally:
        edi_sub_app.dependency_overrides.pop(get_sftp_tester, None)

    # 9. Delete SFTP Connection & Trading Partner
    del_conn = await auth_client.delete(f"{sftp_url}/{conn_id}")
    assert del_conn.status_code == 204
    del_tp = await auth_client.delete(f"{partners_url}/{trading_partner_id}")
    assert del_tp.status_code == 204
