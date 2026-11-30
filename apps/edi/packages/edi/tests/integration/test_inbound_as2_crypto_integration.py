import datetime
import functools
from contextlib import asynccontextmanager

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from seedwork import generate_id
from sqlalchemy import select

from edi.adapters.outbound.database.models.data_plane import (
    As2Connection,
    EdiMessage,
    InboundRoute,
    LocalAs2Profile,
    TradingPartner,
    Webhook,
)
from edi.adapters.outbound.security.smime import encrypt_payload, sign_payload
from edi.adapters.outbound.security.smime_crypto_service import SmimeCryptoService
from edi.application.use_cases.process_inbound_as2_message_use_case import (
    ProcessInboundAs2Command,
    ProcessInboundAs2MessageUseCase,
)
from edi.bootstrap.container import create_edi_data_plane_uow
from edi.domain.partner.as2.builder import build_outbound_message
from edi.ports.outbound.tenant_slug_resolver_port import TenantRoutingInfo
from edi.testing.fakes.pipeline_fakes import InMemoryStorageAdapter

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

EDI_PAYLOAD = b"ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       *210101*1200*U*00401*000000001*0*T*:~GS*PO*SENDER*RECEIVER*20210101*1200*1*X*004010~ST*850*0001~BEG*00*NE*456**20210101~SE*3*0001~GE*1*1~IEA*1*000000001~"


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


def generate_self_signed_cert() -> tuple[bytes, bytes]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, "test_cert"),
        ]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime.now(datetime.UTC).replace(tzinfo=None))
        .not_valid_after(
            datetime.datetime.now(datetime.UTC).replace(tzinfo=None) + datetime.timedelta(days=10)
        )
        .sign(private_key, hashes.SHA256())
    )

    private_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )
    cert_bytes = cert.public_bytes(serialization.Encoding.PEM)
    return private_bytes, cert_bytes


async def test_inbound_as2_crypto_integration(tenant_db_session, override_get_secret_store) -> None:
    """
    Tests the ProcessInboundAs2MessageUseCase full crypto pipeline reading
    replicated config exclusively from the tenant Data Plane shard.
    Sends a fully Enveloped (Signed & Encrypted) AS2 HTTP Request and validates
    that it is properly decrypted, signature verified, and the raw EDI is saved.
    """
    tenant_id = "test-tenant"

    local_priv, local_cert = generate_self_signed_cert()
    remote_priv, remote_cert = generate_self_signed_cert()

    override_get_secret_store.secrets["fake/tenant/local_priv"] = local_priv.decode("utf-8")

    local_profile = LocalAs2Profile(
        id=generate_id("lap"),
        tenant_id=tenant_id,
        name="Production AS2",
        as2_id="RECEIVER",
        environment="PROD",
        is_default=True,
        active=True,
        public_cert_pem=local_cert.decode("utf-8"),
        private_key_vault_ref="fake/tenant/local_priv",
    )
    trading_partner = TradingPartner(
        id=generate_id("tp"),
        tenant_id=tenant_id,
        name="Remote Partner",
        status="ACTIVE",
    )
    webhook_id = generate_id("wh")
    t_webhook = Webhook(
        id=webhook_id,
        tenant_id=tenant_id,
        name="Crypto Test Webhook",
        url="http://127.0.0.1:9999/webhook",
        active=True,
    )
    tenant_db_session.add_all([local_profile, trading_partner, t_webhook])
    await tenant_db_session.flush()

    connection = As2Connection(
        id=generate_id("as2c"),
        tenant_id=tenant_id,
        trading_partner_id=trading_partner.id,
        local_profile_id=local_profile.id,
        name="Remote AS2 Prod",
        environment="PROD",
        remote_as2_id="SENDER",
        remote_url="https://remote.example.com/inbox",
        remote_signing_cert_pem=remote_cert.decode("utf-8"),
        encryption_algorithm="AES256",
        signature_algorithm="SHA256",
        require_signed_inbound=True,
        require_encrypted_inbound=True,
        active=True,
    )
    tenant_db_session.add(connection)
    await tenant_db_session.flush()

    t_route = InboundRoute(
        id=generate_id("rt"),
        tenant_id=tenant_id,
        trading_partner_id=trading_partner.id,
        name="Test Route",
        isa_sender_id="SENDER",
        isa_receiver_id="RECEIVER",
        transaction_type="850",
        webhook_id=webhook_id,
        active=True,
    )
    tenant_db_session.add(t_route)
    await tenant_db_session.commit()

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

    class FakeDpFactory:
        @asynccontextmanager
        async def get_data_plane_uow(self, tid: str, app_slug: str):
            yield create_edi_data_plane_uow(
                tenant_session=tenant_db_session, storage=InMemoryStorageAdapter()
            )

    use_case = ProcessInboundAs2MessageUseCase(
        dp_factory=FakeDpFactory(),
        secret_store=override_get_secret_store,
        crypto_service=SmimeCryptoService(),
        tenant_slug_resolver=_StaticSlugResolver(tenant_id=tenant_id, slug="acme"),
    )

    cmd = ProcessInboundAs2Command(
        headers={k.lower(): v for k, v in msg.headers.items()},
        body_bytes=msg.body,
        host_header="acme.as2.soopa.local",
        as2_base_domain="as2.soopa.local",
    )

    res = await use_case.process_inbound_message(cmd)
    assert res.is_ok
    processed = res.unwrap()
    assert b"processed" in processed.mdn_body

    db_res = await tenant_db_session.execute(
        select(EdiMessage).where(EdiMessage.as2_sender_id == "SENDER")
    )
    edi_msg = db_res.scalar_one()
    assert edi_msg.edi_data == EDI_PAYLOAD.decode("utf-8")
    assert edi_msg.as2_connection_id == connection.id
