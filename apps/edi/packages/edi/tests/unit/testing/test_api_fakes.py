"""Unit tests for V1 FakeControlPlaneUnitOfWork & SFTP/AS2/Profile repositories."""

from __future__ import annotations

import os
from datetime import UTC, datetime

import pytest

from edi.application.use_cases.sftp_connections.create_sftp_connection_use_case import (
    CreateSftpConnectionCmd,
    CreateSftpConnectionUseCase,
)
from edi.application.use_cases.sftp_connections.update_sftp_connection_use_case import (
    UpdateSftpConnectionCmd,
    UpdateSftpConnectionUseCase,
)
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.enums import TradingPartnerStatus
from edi.domain.partner.trading_partner import TradingPartner
from edi.domain.routing.edi_envelope import EdiEnvelope
from edi.testing.fakes.api_fakes import FakeControlPlaneUnitOfWork


class _FakeFieldEncryption:
    def encrypt_str(self, text: str) -> str:
        return f"encrypted:{text}"

    def decrypt_str(self, ciphertext: str) -> str:
        return ciphertext[10:] if ciphertext.startswith("encrypted:") else ciphertext

    def encrypt_dict(self, data: dict[str, object]) -> bytes:
        _ = data
        return b"{}"

    def decrypt_dict(self, encrypted_bytes: bytes) -> dict[str, object]:
        _ = encrypted_bytes
        return {}


@pytest.mark.asyncio
async def test_fake_save_serializes_clears_aggregate_domain_events() -> None:
    uow = FakeControlPlaneUnitOfWork()
    partner = TradingPartner.create(
        tenant_id="tenant-1",
        name="Walmart",
        idempotency_key="req-1",
    ).unwrap()

    await uow.trading_partners.save(partner)

    assert partner.domain_events == []
    assert len(uow.outbox.outbox_events) == 1
    event = uow.outbox.outbox_events[0]
    assert event.tenant_id == "tenant-1"
    assert event.event_type == "edi.trading_partner.created"
    assert event.idempotency_key == "req-1"


@pytest.mark.asyncio
async def test_fake_as2_connection_header_lookup_enforces_tenant_isolation() -> None:
    uow = FakeControlPlaneUnitOfWork()
    now = datetime.now(UTC)
    partner = TradingPartner(
        id="tp_1",
        tenant_id="tenant-1",
        name="Remote Partner",
        status=TradingPartnerStatus.ACTIVE,
        created_at=now,
        updated_at=now,
    )
    profile = LocalAs2Profile(
        id="lap_1",
        tenant_id="tenant-1",
        name="Prod",
        as2_id="LOCAL_AS2",
        public_cert_pem="CERT",
        private_key_vault_ref="vault://k",
        active=True,
        created_at=now,
        updated_at=now,
    )
    conn = As2Connection(
        id="as2c_1",
        tenant_id="tenant-1",
        trading_partner_id="tp_1",
        local_profile_id="lap_1",
        name="Remote",
        remote_as2_id="REMOTE_AS2",
        remote_url="https://remote.example.com/inbox",
        active=True,
        created_at=now,
        updated_at=now,
    )
    await uow.trading_partners.save(partner)
    await uow.local_as2_profiles.save(profile)
    await uow.as2_connections.save(conn)

    found = await uow.as2_connections.get_by_as2_headers(
        tenant_id="tenant-1", local_as2_id="LOCAL_AS2", remote_as2_id="REMOTE_AS2"
    )
    assert found == (conn, profile)

    other = await uow.as2_connections.get_by_as2_headers(
        tenant_id="tenant-2", local_as2_id="LOCAL_AS2", remote_as2_id="REMOTE_AS2"
    )
    assert other is None


@pytest.mark.asyncio
async def test_fake_as2_connection_header_lookup_rejects_inactive_trading_partner() -> None:
    uow = FakeControlPlaneUnitOfWork()
    now = datetime.now(UTC)
    partner = TradingPartner(
        id="tp_inactive",
        tenant_id="tenant-1",
        name="Paused Partner",
        status=TradingPartnerStatus.INACTIVE,
        created_at=now,
        updated_at=now,
    )
    profile = LocalAs2Profile(
        id="lap_1",
        tenant_id="tenant-1",
        name="Prod",
        as2_id="LOCAL_AS2",
        public_cert_pem="CERT",
        private_key_vault_ref="vault://k",
        active=True,
        created_at=now,
        updated_at=now,
    )
    conn = As2Connection(
        id="as2c_1",
        tenant_id="tenant-1",
        trading_partner_id="tp_inactive",
        local_profile_id="lap_1",
        name="Remote",
        remote_as2_id="REMOTE_AS2",
        remote_url="https://remote.example.com/inbox",
        active=True,
        created_at=now,
        updated_at=now,
    )
    await uow.trading_partners.save(partner)
    await uow.local_as2_profiles.save(profile)
    await uow.as2_connections.save(conn)

    found = await uow.as2_connections.get_by_as2_headers(
        tenant_id="tenant-1", local_as2_id="LOCAL_AS2", remote_as2_id="REMOTE_AS2"
    )
    assert found is None


@pytest.mark.asyncio
async def test_fake_trading_partner_has_active_dependencies_detects_edi_envelope() -> None:
    uow = FakeControlPlaneUnitOfWork()
    partner = TradingPartner.create(tenant_id="tenant-1", name="Acme").unwrap()
    await uow.trading_partners.save(partner)

    envelope = EdiEnvelope.create(
        tenant_id="tenant-1",
        trading_partner_id=partner.id,
        name="Acme X12",
        standard="X12",
        interchange_sender_id="ACME",
        interchange_receiver_id="LOCAL",
        gs_sender_id="ACME_GS",
        gs_receiver_id="LOCAL_GS",
    ).unwrap()
    await uow.edi_envelopes.save(envelope)

    assert await uow.trading_partners.has_active_dependencies("tenant-1", partner.id) is True


@pytest.mark.asyncio
async def test_sftp_connection_password_maps_to_encrypted_field() -> None:
    uow = FakeControlPlaneUnitOfWork()
    tp = TradingPartner.create(tenant_id="tenant-1", name="Acme").unwrap()
    await uow.trading_partners.save(tp)

    cipher = _FakeFieldEncryption()
    create_uc = CreateSftpConnectionUseCase(uow=uow, field_encryption=cipher)
    initial_secret = os.environ.get("DUMMY_INITIAL_PASSWORD", "initial_secret")
    created = (
        await create_uc.execute(
            "tenant-1",
            CreateSftpConnectionCmd(
                trading_partner_id=tp.id,
                name="Acme SFTP",
                host="sftp.acme.com",
                username="edi",
                password=initial_secret,
            ),
        )
    ).unwrap()

    update_uc = UpdateSftpConnectionUseCase(uow=uow, field_encryption=cipher)
    secret = os.environ.get("DUMMY_PASSWORD", "rotated_secret")
    updated = (
        await update_uc.execute("tenant-1", created.id, UpdateSftpConnectionCmd(password=secret))
    ).unwrap()
    assert updated.password_encrypted == f"encrypted:{secret}"
    assert "password" not in type(updated).__dataclass_fields__
