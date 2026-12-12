"""Unit Tests for Host-Routed Multi-Tenant Inbound AS2 Processing & Dual-Key Rollover."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest

from edi.adapters.outbound.security.certificates import CryptographyCertificateGeneratorAdapter
from edi.adapters.outbound.security.smime_crypto_service import SmimeCryptoService
from edi.application.use_cases.process_inbound_as2_message_use_case import (
    ProcessInboundAs2Command,
    ProcessInboundAs2MessageUseCase,
)
from edi.domain.exceptions import EdiErrorCode
from edi.domain.partner.as2.builder import build_outbound_message
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.enums import PartnerEnvironment, TradingPartnerStatus
from edi.domain.routing.enums import EdiConnectionType
from edi.testing.fakes.api_fakes import FakeTenantSlugResolver
from edi.testing.fakes.pipeline_fakes import FakeDataPlaneUnitOfWork, FakeVault

SAMPLE_X12 = (
    b"ISA*00*          *00*          *ZZ*WALMART        *ZZ*GREATLAKES     "
    b"*260101*1200*U*00401*000000001*0*P*>~"
    b"GS*PO*WALMART*GREATLAKES*20260101*1200*1*X*004010~"
    b"ST*850*0001~BEG*00*SA*PO123**20260101~SE*3*0001~GE*1*1~IEA*1*000000001~"
)


class _FakeDataPlaneFactory:
    def __init__(self) -> None:
        self.uows: dict[str, FakeDataPlaneUnitOfWork] = {}

    def get_uow(self, tenant_id: str) -> FakeDataPlaneUnitOfWork:
        return self.uows.setdefault(tenant_id, FakeDataPlaneUnitOfWork())

    @asynccontextmanager
    async def get_data_plane_uow(
        self, tenant_id: str, app_slug: str
    ) -> AsyncIterator[FakeDataPlaneUnitOfWork]:
        _ = app_slug
        yield self.get_uow(tenant_id)


def _sync_profile_to_dp(dp_uow: FakeDataPlaneUnitOfWork, profile: LocalAs2Profile) -> None:
    dp_uow.repository.local_as2_profiles[profile.id] = {
        "id": profile.id,
        "tenant_id": profile.tenant_id,
        "name": profile.name,
        "as2_id": profile.as2_id,
        "environment": profile.environment.value,
        "is_default": profile.is_default,
        "public_cert_pem": profile.public_cert_pem,
        "private_key_vault_ref": profile.private_key_vault_ref,
        "prev_public_cert_pem": profile.prev_public_cert_pem,
        "prev_private_key_vault_ref": profile.prev_private_key_vault_ref,
        "active": profile.active,
        "created_at": profile.created_at,
        "updated_at": profile.updated_at,
    }


def _sync_connection_to_dp(dp_uow: FakeDataPlaneUnitOfWork, conn: As2Connection) -> None:
    dp_uow.repository.as2_connections[conn.id] = {
        "id": conn.id,
        "tenant_id": conn.tenant_id,
        "trading_partner_id": conn.trading_partner_id,
        "local_profile_id": conn.local_profile_id,
        "name": conn.name,
        "environment": conn.environment.value,
        "remote_as2_id": conn.remote_as2_id,
        "remote_url": conn.remote_url,
        "remote_signing_cert_pem": conn.remote_signing_cert_pem,
        "prev_remote_signing_cert_pem": conn.prev_remote_signing_cert_pem,
        "remote_encryption_cert_pem": conn.remote_encryption_cert_pem,
        "prev_remote_encryption_cert_pem": conn.prev_remote_encryption_cert_pem,
        "encryption_algorithm": conn.encryption_algorithm,
        "signature_algorithm": conn.signature_algorithm,
        "mdn_mode": conn.mdn_mode,
        "mdn_signing_algorithm": conn.mdn_signing_algorithm,
        "async_mdn_url": conn.async_mdn_url,
        "compression_enabled": conn.compression_enabled,
        "require_signed_inbound": conn.require_signed_inbound,
        "require_encrypted_inbound": conn.require_encrypted_inbound,
        "outbound_auth_vault_ref": conn.outbound_auth_vault_ref,
        "active": conn.active,
        "created_at": conn.created_at,
        "updated_at": conn.updated_at,
    }


def _seed_tenant_as2(
    dp_factory: _FakeDataPlaneFactory,
    vault: FakeVault,
    slug_resolver: FakeTenantSlugResolver,
    *,
    require_encrypted: bool = True,
    require_signed: bool = True,
    environment: PartnerEnvironment = PartnerEnvironment.PROD,
    partner_status: TradingPartnerStatus = TradingPartnerStatus.ACTIVE,
) -> tuple[bytes, bytes, bytes, bytes, LocalAs2Profile, As2Connection]:
    gen = CryptographyCertificateGeneratorAdapter()
    local_priv, local_cert = gen.generate_self_signed_cert("GREATLAKES_AS2")
    remote_priv, remote_cert = gen.generate_self_signed_cert("WALMART_AS2")

    slug_resolver.register("ten_gl", "great-lakes", status="active")
    vault.secrets["vault://local/v1"] = local_priv.decode("utf-8")

    dp_uow = dp_factory.get_uow("ten_gl")
    now = datetime.now(UTC)
    dp_uow.repository.trading_partners["tp_wmt"] = {
        "id": "tp_wmt",
        "tenant_id": "ten_gl",
        "name": "Walmart",
        "status": partner_status.value,
        "created_at": now,
        "updated_at": now,
    }
    profile = LocalAs2Profile(
        id="lap_gl",
        tenant_id="ten_gl",
        name="Prod" if environment == PartnerEnvironment.PROD else "Test",
        as2_id="GREATLAKES_AS2",
        environment=environment,
        is_default=True,
        public_cert_pem=local_cert.decode("utf-8"),
        private_key_vault_ref="vault://local/v1",
        active=True,
        created_at=now,
        updated_at=now,
    )
    _sync_profile_to_dp(dp_uow, profile)

    conn = As2Connection(
        id="as2c_wmt",
        tenant_id="ten_gl",
        trading_partner_id="tp_wmt",
        local_profile_id="lap_gl",
        name="Walmart Prod",
        environment=environment,
        remote_as2_id="WALMART_AS2",
        remote_url="https://as2.walmart.com/inbox",
        remote_signing_cert_pem=remote_cert.decode("utf-8"),
        require_encrypted_inbound=require_encrypted,
        require_signed_inbound=require_signed,
        active=True,
        created_at=now,
        updated_at=now,
    )
    _sync_connection_to_dp(dp_uow, conn)

    dp_uow.repository.routes.append(
        {
            "id": "in_route_1",
            "tenant_id": "ten_gl",
            "direction": "INBOUND",
            "name": "Walmart All Inbound",
            "trading_partner_id": "tp_wmt",
            "transaction_type": "*",
            "webhook_id": "wh_1",
            "connection_type": EdiConnectionType.WEBHOOK.value,
            "active": True,
            "created_at": now,
            "updated_at": now,
        }
    )
    return local_priv, local_cert, remote_priv, remote_cert, profile, conn


@pytest.mark.asyncio
async def test_inbound_rejects_invalid_host_header() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )

    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={"as2-from": "WALMART_AS2", "as2-to": "GREATLAKES_AS2", "message-id": "<1>"},
            body_bytes=SAMPLE_X12,
            host_header="evil.example.com",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.AS2_INVALID_HOST_HEADER


@pytest.mark.asyncio
async def test_inbound_rejects_unknown_tenant_slug() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )

    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={"as2-from": "WALMART_AS2", "as2-to": "GREATLAKES_AS2", "message-id": "<1>"},
            body_bytes=SAMPLE_X12,
            host_header="unknown-tenant.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.AS2_TENANT_NOT_FOUND


@pytest.mark.asyncio
async def test_inbound_enforces_security_policy_when_unencrypted() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(dp_factory, vault, slug_resolver, require_encrypted=True, require_signed=True)

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={
                "as2-from": "WALMART_AS2",
                "as2-to": "GREATLAKES_AS2",
                "message-id": "<msg-plain>",
                "content-type": "application/edi-x12",
            },
            body_bytes=SAMPLE_X12,
            host_header="great-lakes.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.AS2_INSUFFICIENT_SECURITY


@pytest.mark.asyncio
async def test_inbound_dual_key_rollover_decrypts_with_prev_key_verifies_with_prev_cert() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    crypto = SmimeCryptoService()
    gen = CryptographyCertificateGeneratorAdapter()

    _old_local_priv, old_local_cert, old_remote_priv, old_remote_cert, profile, conn = (
        _seed_tenant_as2(dp_factory, vault, slug_resolver)
    )

    # Rotate BOTH local keypair AND remote signing cert so v1 keys sit in prev_* rollover slots
    new_local_priv, new_local_cert = gen.generate_self_signed_cert("GREATLAKES_AS2_V2")
    vault.secrets["vault://local/v2"] = new_local_priv.decode("utf-8")
    profile.rotate_certificate(
        public_cert_pem=new_local_cert.decode("utf-8"),
        private_key_vault_ref="vault://local/v2",
    )

    _new_remote_priv, new_remote_cert = gen.generate_self_signed_cert("WALMART_AS2_V2")
    conn.rotate_remote_signing_cert(cert_pem=new_remote_cert.decode("utf-8"))

    # Simulate Config Sync replicating the rotated snapshots to the tenant Data Plane shard
    dp_uow = dp_factory.get_uow("ten_gl")
    _sync_profile_to_dp(dp_uow, profile)
    _sync_connection_to_dp(dp_uow, conn)

    # Partner sends message signed with OLD remote key and encrypted with OLD local cert!
    outbound = build_outbound_message(
        payload=SAMPLE_X12,
        as2_from="WALMART_AS2",
        as2_to="GREATLAKES_AS2",
        sign_fn=lambda data: crypto.sign(
            data, private_key_pem=old_remote_priv, public_cert_pem=old_remote_cert
        ),
        encrypt_fn=lambda data: crypto.encrypt(
            data, public_cert_pem=old_local_cert, algorithm="AES256"
        ),
        message_id="<rollover-msg-1>",
    )

    use_case = ProcessInboundAs2MessageUseCase(dp_factory, vault, crypto, slug_resolver)
    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers=outbound.headers,
            body_bytes=outbound.body,
            host_header="great-lakes.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_ok
    processed = res.unwrap()
    assert processed.tenant_id == "ten_gl"
    assert processed.trading_partner_id == "tp_wmt"
    assert processed.as2_connection_id == "as2c_wmt"
    assert processed.routing_error is None
    assert b"processed" in processed.mdn_body


@pytest.mark.asyncio
async def test_inbound_rejects_test_host_targeting_prod_profile() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
        environment=PartnerEnvironment.PROD,
    )

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={
                "as2-from": "WALMART_AS2",
                "as2-to": "GREATLAKES_AS2",
                "message-id": "<msg-cross-env-1>",
                "content-type": "application/edi-x12",
            },
            body_bytes=SAMPLE_X12,
            host_header="great-lakes.test.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.AS2_CONNECTION_NOT_FOUND


@pytest.mark.asyncio
async def test_inbound_accepts_test_host_targeting_test_profile() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
        environment=PartnerEnvironment.TEST,
    )

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={
                "as2-from": "WALMART_AS2",
                "as2-to": "GREATLAKES_AS2",
                "message-id": "<msg-test-env-1>",
                "content-type": "application/edi-x12",
            },
            body_bytes=SAMPLE_X12,
            host_header="great-lakes.test.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_ok
    processed = res.unwrap()
    assert processed.tenant_id == "ten_gl"
    assert processed.as2_connection_id == "as2c_wmt"


@pytest.mark.asyncio
async def test_inbound_rejects_as2_message_when_trading_partner_inactive() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
        partner_status=TradingPartnerStatus.INACTIVE,
    )

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={
                "as2-from": "WALMART_AS2",
                "as2-to": "GREATLAKES_AS2",
                "message-id": "<msg-inactive-partner-1>",
                "content-type": "application/edi-x12",
            },
            body_bytes=SAMPLE_X12,
            host_header="great-lakes.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.AS2_CONNECTION_NOT_FOUND


def _empty_x12_ping_command() -> ProcessInboundAs2Command:
    ping_payload = (
        b"ISA*00*          *00*          *ZZ*WALMART_AS2    *ZZ*GREATLAKES_AS2 "
        b"*240101*1200*^*00501*000000001*0*T*:\n"
        b"IEA*0*000000001\n"
    )
    return ProcessInboundAs2Command(
        headers={
            "as2-from": "WALMART_AS2",
            "as2-to": "GREATLAKES_AS2",
            "message-id": "<msg-ping-1>",
            "content-type": "application/edi-x12",
        },
        body_bytes=ping_payload,
        host_header="great-lakes.as2.flowwolf.io",
        as2_base_domain="as2.flowwolf.io",
    )


@pytest.mark.asyncio
async def test_inbound_empty_x12_interchange_returns_processed_mdn() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
    )

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    res = await use_case.process_inbound_message(_empty_x12_ping_command())
    assert res.is_ok
    processed = res.unwrap()
    assert b"processed" in processed.mdn_body
    assert processed.routing_error is not None
    assert processed.routing_error.code == EdiErrorCode.INVALID_PAYLOAD


@pytest.mark.asyncio
async def test_inbound_empty_x12_interchange_persists_failed_message() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
    )

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    await use_case.process_inbound_message(_empty_x12_ping_command())

    dp_uow = dp_factory.get_uow("ten_gl")
    saved = dp_uow.repository.edi_messages[next(iter(dp_uow.repository.edi_messages))]
    assert saved["status"] == "FAILED"
    assert saved["error_code"] == EdiErrorCode.INVALID_PAYLOAD.value
    assert "empty" in str(saved["status_message"]).lower()
    assert dp_uow.repository.outbox == []


@pytest.mark.asyncio
async def test_inbound_empty_x12_with_multiple_routes_fails_as_invalid_payload() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
    )
    dp_uow = dp_factory.get_uow("ten_gl")
    second_route = dict(dp_uow.repository.routes[0])
    second_route["id"] = "rte_gl_in_204"
    second_route["transaction_type"] = "204"
    dp_uow.repository.routes.append(second_route)

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    res = await use_case.process_inbound_message(_empty_x12_ping_command())
    assert res.is_ok
    processed = res.unwrap()
    assert processed.routing_error is not None
    assert processed.routing_error.code == EdiErrorCode.INVALID_PAYLOAD


@pytest.mark.asyncio
async def test_inbound_missing_route_returns_processed_mdn() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
    )
    dp_uow = dp_factory.get_uow("ten_gl")
    dp_uow.repository.routes.clear()

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={
                "as2-from": "WALMART_AS2",
                "as2-to": "GREATLAKES_AS2",
                "message-id": "<msg-no-route-1>",
                "content-type": "application/edi-x12",
            },
            body_bytes=SAMPLE_X12,
            host_header="great-lakes.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_ok
    processed = res.unwrap()
    assert b"processed" in processed.mdn_body
    assert processed.routing_error is not None
    assert processed.routing_error.code == EdiErrorCode.ROUTE_NOT_FOUND


@pytest.mark.asyncio
async def test_inbound_missing_route_persists_failed_message() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
    )
    dp_uow = dp_factory.get_uow("ten_gl")
    dp_uow.repository.routes.clear()

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={
                "as2-from": "WALMART_AS2",
                "as2-to": "GREATLAKES_AS2",
                "message-id": "<msg-no-route-2>",
                "content-type": "application/edi-x12",
            },
            body_bytes=SAMPLE_X12,
            host_header="great-lakes.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )

    saved = dp_uow.repository.edi_messages[next(iter(dp_uow.repository.edi_messages))]
    assert saved["status"] == "FAILED"
    assert saved["error_code"] == EdiErrorCode.ROUTE_NOT_FOUND.value
    assert "No active inbound route" in str(saved["status_message"])
    assert dp_uow.repository.outbox == []


@pytest.mark.asyncio
async def test_inbound_inactive_route_returns_processed_mdn() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
    )
    dp_uow = dp_factory.get_uow("ten_gl")
    dp_uow.repository.routes[0]["active"] = False

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={
                "as2-from": "WALMART_AS2",
                "as2-to": "GREATLAKES_AS2",
                "message-id": "<msg-inactive-route-1>",
                "content-type": "application/edi-x12",
            },
            body_bytes=SAMPLE_X12,
            host_header="great-lakes.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_ok
    processed = res.unwrap()
    assert b"processed" in processed.mdn_body
    assert processed.routing_error is not None
    assert processed.routing_error.code == EdiErrorCode.ROUTE_NOT_ACTIVE


@pytest.mark.asyncio
async def test_inbound_inactive_route_persists_failed_message() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
    )
    dp_uow = dp_factory.get_uow("ten_gl")
    dp_uow.repository.routes[0]["active"] = False

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={
                "as2-from": "WALMART_AS2",
                "as2-to": "GREATLAKES_AS2",
                "message-id": "<msg-inactive-route-2>",
                "content-type": "application/edi-x12",
            },
            body_bytes=SAMPLE_X12,
            host_header="great-lakes.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )

    saved = dp_uow.repository.edi_messages[next(iter(dp_uow.repository.edi_messages))]
    assert saved["status"] == "FAILED"
    assert saved["error_code"] == EdiErrorCode.ROUTE_NOT_ACTIVE.value
    assert "Route Not Active" in str(saved["status_message"])
    assert dp_uow.repository.outbox == []


@pytest.mark.asyncio
async def test_inbound_truncated_isa_prefix_returns_invalid_payload_error() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
    )

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={
                "as2-from": "WALMART_AS2",
                "as2-to": "GREATLAKES_AS2",
                "message-id": "<msg-short-isa>",
                "content-type": "application/edi-x12",
            },
            body_bytes=b"ISA",
            host_header="great-lakes.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.INVALID_PAYLOAD


def test_extract_isa_headers_ignores_ship_to_qualifier_inside_n1_segment() -> None:
    payload = (
        b"ISA*00*          *00*          *ZZ*WALMART_AS2    *ZZ*GREATLAKES_AS2 "
        b"*240101*1200*^*00501*000000001*0*T*:~"
        b"GS*SM*WALMART_AS2*GREATLAKES_AS2*20260101*1200*1*X*005010~"
        b"N1*ST*WALMART*~"
        b"IEA*0*000000001~"
    )
    dp_factory = _FakeDataPlaneFactory()
    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, FakeVault(), SmimeCryptoService(), FakeTenantSlugResolver()
    )
    res = use_case._extract_isa_headers(
        payload,
        as2_from="WALMART_AS2",
        as2_to="GREATLAKES_AS2",
        message_id="<msg-n1-st>",
    )
    assert res.is_ok
    assert res.unwrap().transaction_type is None


@pytest.mark.asyncio
async def test_inbound_empty_functional_group_without_st_marks_failed() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
    )
    empty_gs_payload = (
        b"ISA*00*          *00*          *ZZ*WALMART_AS2    *ZZ*GREATLAKES_AS2 "
        b"*240101*1200*U*00401*000000001*0*P*>~"
        b"GS*PO*WALMART*GREATLAKES*20260101*1200*1*X*004010~"
        b"GE*0*1~IEA*1*000000001~"
    )

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={
                "as2-from": "WALMART_AS2",
                "as2-to": "GREATLAKES_AS2",
                "message-id": "<msg-empty-gs-1>",
                "content-type": "application/edi-x12",
            },
            body_bytes=empty_gs_payload,
            host_header="great-lakes.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_ok
    processed = res.unwrap()
    assert b"processed" in processed.mdn_body
    assert processed.routing_error is not None
    assert processed.routing_error.code == EdiErrorCode.INVALID_PAYLOAD

    dp_uow = dp_factory.get_uow("ten_gl")
    saved = dp_uow.repository.edi_messages[next(iter(dp_uow.repository.edi_messages))]
    assert saved["status"] == "FAILED"
    assert saved["error_code"] == EdiErrorCode.INVALID_PAYLOAD.value
    assert dp_uow.repository.outbox == []


@pytest.mark.asyncio
async def test_inbound_997_is_accepted_without_configured_inbound_route() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
    )
    dp_uow = dp_factory.get_uow("ten_gl")
    dp_uow.repository.routes[0]["transaction_type"] = "204"

    x12_997 = (
        b"ISA*00*          *00*          *ZZ*WALMART_AS2    *ZZ*GREATLAKES_AS2 "
        b"*240101*1200*U*00401*000000009*0*P*>~"
        b"GS*FA*WALMART*GREATLAKES*20260101*1200*9*X*004010~"
        b"ST*997*0001~AK1*SM*81065060~AK9*A*1*1*1~SE*4*0001~GE*1*9~IEA*1*000000009~"
    )
    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={
                "as2-from": "WALMART_AS2",
                "as2-to": "GREATLAKES_AS2",
                "message-id": "<msg-997-no-route>",
                "content-type": "application/edi-x12",
            },
            body_bytes=x12_997,
            host_header="great-lakes.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_ok
    processed = res.unwrap()
    assert b"processed" in processed.mdn_body
    assert processed.routing_error is None

    saved = dp_uow.repository.edi_messages[next(iter(dp_uow.repository.edi_messages))]
    assert saved["status"] == "RECEIVED"
    assert saved["error_code"] is None
    assert len(dp_uow.outbox.events) == 1


@pytest.mark.asyncio
async def test_inbound_850_still_fails_route_not_found_when_only_204_route_exists() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
    )
    dp_uow = dp_factory.get_uow("ten_gl")
    dp_uow.repository.routes[0]["transaction_type"] = "204"

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={
                "as2-from": "WALMART_AS2",
                "as2-to": "GREATLAKES_AS2",
                "message-id": "<msg-850-no-route>",
                "content-type": "application/edi-x12",
            },
            body_bytes=SAMPLE_X12,
            host_header="great-lakes.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_ok
    processed = res.unwrap()
    assert processed.routing_error is not None
    assert processed.routing_error.code == EdiErrorCode.ROUTE_NOT_FOUND
    assert dp_uow.repository.outbox == []


@pytest.mark.asyncio
async def test_inbound_accepts_edifact_contrl_without_configured_inbound_route() -> None:
    dp_factory = _FakeDataPlaneFactory()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    _seed_tenant_as2(
        dp_factory,
        vault,
        slug_resolver,
        require_encrypted=False,
        require_signed=False,
    )
    dp_uow = dp_factory.get_uow("ten_gl")
    dp_uow.repository.routes[0]["transaction_type"] = "ORDERS"

    edifact_contrl = (
        b"UNA:+.? '"
        b"UNB+UNOA:2+WALMART_AS2:14+GREATLAKES_AS2:14+260101:1200+CTRL0099'"
        b"UNH+1+CONTRL:D:96A:UN'"
        b"UCI+101+GREATLAKES_AS2:14+WALMART_AS2:14+7'"
        b"UNT+3+1'"
        b"UNZ+1+CTRL0099'"
    )
    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory, vault, SmimeCryptoService(), slug_resolver
    )
    res = await use_case.process_inbound_message(
        ProcessInboundAs2Command(
            headers={
                "as2-from": "WALMART_AS2",
                "as2-to": "GREATLAKES_AS2",
                "message-id": "<msg-contrl-no-route>",
                "content-type": "application/edifact",
            },
            body_bytes=edifact_contrl,
            host_header="great-lakes.as2.flowwolf.io",
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert res.is_ok
    processed = res.unwrap()
    assert b"processed" in processed.mdn_body
    assert processed.routing_error is None

    saved = dp_uow.repository.edi_messages[next(iter(dp_uow.repository.edi_messages))]
    assert saved["status"] == "RECEIVED"
    assert saved["format_standard"] == "EDIFACT"
    assert saved["transaction_type"] == "CONTRL"
    assert saved["interchange_control_no"] == "CTRL0099"
    assert len(dp_uow.outbox.events) == 1
