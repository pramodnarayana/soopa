"""End-to-end V1 inbound EDI pipeline test: AS2 intake -> Transform -> Delivery routing."""

from __future__ import annotations

import contextlib
import datetime
import functools
from collections.abc import AsyncIterator

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from seedwork import generate_id

from edi.adapters.outbound.security.smime import encrypt_payload, sign_payload
from edi.adapters.outbound.security.smime_crypto_service import SmimeCryptoService
from edi.application.use_cases.pipeline.compute_transform_use_case import (
    ComputeTransformCommand,
    ComputeTransformUseCase,
)
from edi.application.use_cases.pipeline.delivery_router_use_case import DeliveryRouterUseCase
from edi.application.use_cases.process_inbound_as2_message_use_case import (
    ProcessInboundAs2Command,
    ProcessInboundAs2MessageUseCase,
)
from edi.domain.partner.as2.builder import build_outbound_message
from edi.domain.routing.enums import ProcessingMode
from edi.domain.transaction.enums import PipelineEventType
from edi.ports.outbound.tenant_slug_resolver_port import TenantRoutingInfo
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort
from edi.testing.fakes.pipeline_fakes import (
    FakeDataPlaneUnitOfWork,
    FakeOutboxPublisher,
    FakeTransformerAdapter,
    FakeVault,
)

pytestmark = pytest.mark.asyncio

EDI_PAYLOAD = (
    b"ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       "
    b"*210101*1200*U*00401*000000001*0*T*:~"
    b"GS*PO*SENDER*RECEIVER*20210101*1200*1*X*004010~"
    b"ST*850*0001~BEG*00*NE*456**20210101~SE*3*0001~GE*1*1~IEA*1*000000001~"
)


class _StaticSlugResolver:
    def __init__(self, tenant_id: str, slug: str) -> None:
        self._tenant_id = tenant_id
        self._slug = slug

    async def resolve_by_slug(self, slug: str) -> TenantRoutingInfo | None:
        if slug == self._slug:
            return TenantRoutingInfo(tenant_id=self._tenant_id, slug=self._slug, status="active")
        return None

    async def get_slug_by_tenant_id(self, tenant_id: str) -> str | None:
        return self._slug if tenant_id == self._tenant_id else None


class _FakeDataPlaneFactory:
    def __init__(self, uow: FakeDataPlaneUnitOfWork) -> None:
        self._uow = uow

    @contextlib.asynccontextmanager
    async def get_data_plane_uow(
        self, tenant_id: str, app_slug: str
    ) -> AsyncIterator[DataPlaneUnitOfWorkPort]:
        _ = (tenant_id, app_slug)
        yield self._uow


def _generate_self_signed_cert() -> tuple[bytes, bytes]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test_cert")])
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=10))
        .sign(private_key, hashes.SHA256())
    )
    private_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return private_bytes, cert.public_bytes(serialization.Encoding.PEM)


async def test_inbound_as2_to_delivery_command_e2e() -> None:
    """Proves V1 inbound AS2 intake, X12->JSON transform, and webhook delivery routing."""
    tenant_id = "ten_e2e"
    now = datetime.datetime.now(datetime.UTC)
    uow = FakeDataPlaneUnitOfWork()
    vault = FakeVault()

    local_priv, local_cert = _generate_self_signed_cert()
    remote_priv, remote_cert = _generate_self_signed_cert()
    local_priv_ref = await vault.store_private_key(local_priv)

    local_profile_id = generate_id("lap")
    partner_id = generate_id("tp")
    connection_id = generate_id("as2c")
    webhook_id = generate_id("wh")
    inbound_route_id = generate_id("edi_ib_rt")

    uow.repository.local_as2_profiles[local_profile_id] = {
        "id": local_profile_id,
        "tenant_id": tenant_id,
        "name": "E2E Local AS2",
        "as2_id": "RECEIVER",
        "environment": "PROD",
        "public_cert_pem": local_cert.decode("utf-8"),
        "private_key_vault_ref": local_priv_ref,
        "is_default": True,
        "active": True,
        "created_at": now,
        "updated_at": now,
    }
    uow.repository.trading_partners[partner_id] = {
        "id": partner_id,
        "tenant_id": tenant_id,
        "name": "E2E Sender Partner",
        "status": "ACTIVE",
        "created_at": now,
        "updated_at": now,
    }
    uow.repository.as2_connections[connection_id] = {
        "id": connection_id,
        "tenant_id": tenant_id,
        "trading_partner_id": partner_id,
        "local_profile_id": local_profile_id,
        "name": "E2E AS2 Connection",
        "environment": "PROD",
        "remote_as2_id": "SENDER",
        "remote_url": "https://sender.example.com/inbox",
        "remote_signing_cert_pem": remote_cert.decode("utf-8"),
        "require_signed_inbound": True,
        "require_encrypted_inbound": True,
        "active": True,
        "created_at": now,
        "updated_at": now,
    }
    uow.repository.webhooks[webhook_id] = {
        "id": webhook_id,
        "tenant_id": tenant_id,
        "name": "E2E Webhook",
        "url": "https://erp.example.com/webhook",
        "active": True,
        "created_at": now,
        "updated_at": now,
    }
    uow.repository.routes.append(
        {
            "id": inbound_route_id,
            "tenant_id": tenant_id,
            "trading_partner_id": partner_id,
            "name": "E2E Inbound Route",
            "isa_sender_id": "SENDER",
            "isa_receiver_id": "RECEIVER",
            "transaction_type": "850",
            "webhook_id": webhook_id,
            "processing_mode": ProcessingMode.TRANSFORM.value,
            "active": True,
            "created_at": now,
            "updated_at": now,
        }
    )

    # 1. Build signed + encrypted AS2 message and ingest via ProcessInboundAs2MessageUseCase
    sign_fn = functools.partial(
        sign_payload, private_key_pem=remote_priv, public_cert_pem=remote_cert
    )
    encrypt_fn = functools.partial(encrypt_payload, public_cert_pem=local_cert, algorithm="AES256")
    msg = build_outbound_message(
        payload=EDI_PAYLOAD,
        as2_from="SENDER",
        as2_to="RECEIVER",
        sign_fn=sign_fn,
        encrypt_fn=encrypt_fn,
    )

    inbound_uc = ProcessInboundAs2MessageUseCase(
        dp_factory=_FakeDataPlaneFactory(uow),
        secret_store=vault,
        crypto_service=SmimeCryptoService(),
        tenant_slug_resolver=_StaticSlugResolver(tenant_id=tenant_id, slug="acme"),
    )
    intake_res = await inbound_uc.process_inbound_message(
        ProcessInboundAs2Command(
            headers={k.lower(): v for k, v in msg.headers.items()},
            body_bytes=msg.body,
            host_header="acme.as2.soopa.local",
            as2_base_domain="as2.soopa.local",
        )
    )
    assert intake_res.is_ok
    assert b"processed" in intake_res.unwrap().mdn_body

    stored_messages = list(uow.repository.edi_messages.values())
    assert len(stored_messages) == 1
    trace_id = str(stored_messages[0]["trace_id"])

    @contextlib.asynccontextmanager
    async def uow_factory() -> AsyncIterator[DataPlaneUnitOfWorkPort]:
        yield uow

    # 2. Run ComputeTransformUseCase to parse raw EDI into EdiJson
    transform_publisher = FakeOutboxPublisher()
    compute_uc = ComputeTransformUseCase(
        uow_factory=uow_factory,
        transformer=FakeTransformerAdapter(),
        publisher=transform_publisher,
    )
    await compute_uc.execute(
        ComputeTransformCommand(
            trace_id=trace_id,
            tenant_id=tenant_id,
            idempotency_key=f"e2e-transform-{trace_id}",
            standard="X12",
            transaction_type="850",
        )
    )
    assert len(uow.repository.edi_json) >= 1

    # 3. Run DeliveryRouterUseCase to resolve inbound webhook route and emit delivery command
    delivery_publisher = FakeOutboxPublisher()
    router_uc = DeliveryRouterUseCase(
        uow_factory=uow_factory,
        publisher=delivery_publisher,
    )
    await router_uc.deliver(trace_id=trace_id, idempotency_key=f"e2e-deliver-{trace_id}")

    delivery_commands = [
        ev
        for ev in uow.outbox.events
        if ev.get("event_type") == PipelineEventType.EXECUTE_DELIVERY_COMMAND.value
    ]
    assert len(delivery_commands) == 1
    cmd_payload = delivery_commands[0]["payload"]
    assert isinstance(cmd_payload, dict)
    assert cmd_payload["trace_id"] == trace_id
    assert cmd_payload["partner_id"] == webhook_id
    assert cmd_payload["strategy_type"] == "webhook_id"
