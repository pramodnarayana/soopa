"""Unit Tests for V1 Self-Service AS2 & Trading Partner Application Use Cases."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from security.types import JsonDict

from edi.adapters.outbound.security.certificates import (
    CryptographyCertificateGeneratorAdapter,
    CryptographyCertificateInspectorAdapter,
)
from edi.application.use_cases.as2_connections.rotate_as2_connection_certificate_use_case import (
    RotateAs2ConnectionCertCmd,
    RotateAs2ConnectionCertificateUseCase,
)
from edi.application.use_cases.as2_connections.test_as2_connection_use_case import (
    TestAs2ConnectionUseCase as As2ConnectionTestUseCase,
)
from edi.application.use_cases.inbound_routes.create_inbound_route_use_case import (
    CreateInboundRouteCmd,
    CreateInboundRouteUseCase,
)
from edi.application.use_cases.local_as2_profiles.clear_local_as2_profile_rollover_certificate_use_case import (
    ClearLocalAs2ProfileRolloverCertificateUseCase,
)
from edi.application.use_cases.local_as2_profiles.create_local_as2_profile_use_case import (
    CreateLocalAs2ProfileCmd,
    CreateLocalAs2ProfileUseCase,
)
from edi.application.use_cases.local_as2_profiles.delete_local_as2_profile_use_case import (
    DeleteLocalAs2ProfileUseCase,
)
from edi.application.use_cases.local_as2_profiles.export_local_as2_profile_use_case import (
    ExportLocalAs2ProfileQuery,
    ExportLocalAs2ProfileUseCase,
)
from edi.application.use_cases.local_as2_profiles.handle_edi_app_subscribed_use_case import (
    EdiSubscriptionEventCmd,
    HandleEdiAppSubscribedUseCase,
    PlatformSubscriptionEventType,
)
from edi.application.use_cases.local_as2_profiles.initialize_local_as2_stations_use_case import (
    InitializeLocalAs2StationsCmd,
    InitializeLocalAs2StationsUseCase,
)
from edi.application.use_cases.local_as2_profiles.provision_local_as2_profile_use_case import (
    ProvisionLocalAs2ProfileCmd,
    ProvisionLocalAs2ProfileUseCase,
)
from edi.application.use_cases.local_as2_profiles.rotate_local_as2_profile_certificate_use_case import (
    RotateLocalAs2ProfileCertCmd,
    RotateLocalAs2ProfileCertificateUseCase,
)
from edi.application.use_cases.outbound_routes.create_outbound_route_use_case import (
    CreateOutboundRouteCmd,
    CreateOutboundRouteUseCase,
)
from edi.application.use_cases.sftp_connections.create_sftp_connection_use_case import (
    CreateSftpConnectionCmd,
    CreateSftpConnectionUseCase,
)
from edi.application.use_cases.sftp_connections.delete_sftp_connection_use_case import (
    DeleteSftpConnectionUseCase,
)
from edi.application.use_cases.sftp_connections.test_sftp_connection_use_case import (
    TestAdHocSftpParamsCmd as AdHocSftpParamsCmd,
)
from edi.application.use_cases.sftp_connections.test_sftp_connection_use_case import (
    TestSftpConnectionUseCase as SftpConnectionTestUseCase,
)
from edi.application.use_cases.trading_partners.create_trading_partner_use_case import (
    CreateTradingPartnerCmd,
    CreateTradingPartnerUseCase,
)
from edi.application.use_cases.trading_partners.onboard_as2_trading_partner_use_case import (
    OnboardAs2TradingPartnerCmd,
    OnboardAs2TradingPartnerUseCase,
)
from edi.domain.exceptions import EdiErrorCode
from edi.domain.partner.enums import PartnerEnvironment
from edi.domain.partner.sftp.connection import SftpConnection
from edi.domain.partner.trading_partner import TradingPartner
from edi.testing.fakes.api_fakes import FakeControlPlaneUnitOfWork, FakeTenantSlugResolver
from edi.testing.fakes.pipeline_fakes import FakeVault


@pytest.mark.asyncio
async def test_provision_local_as2_profile_is_idempotent() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    slug_resolver.register("ten_gl", "great-lakes")

    use_case = ProvisionLocalAs2ProfileUseCase(
        uow=uow,
        certificate_generator=CryptographyCertificateGeneratorAdapter(),
        certificate_inspector=CryptographyCertificateInspectorAdapter(),
        secret_store=vault,
        tenant_slug_resolver=slug_resolver,
    )

    first = await use_case.execute(ProvisionLocalAs2ProfileCmd(tenant_id="ten_gl"))
    assert first.is_ok
    p1 = first.unwrap()
    assert p1.as2_id == "GREATLAKES_AS2"
    assert p1.is_default is True
    assert len(vault.secrets) == 1

    second = await use_case.execute(ProvisionLocalAs2ProfileCmd(tenant_id="ten_gl"))
    assert second.is_ok
    assert second.unwrap().id == p1.id
    assert len(vault.secrets) == 1


@pytest.mark.asyncio
async def test_export_local_as2_profile_returns_dual_urls_without_private_key() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    slug_resolver.register("ten_gl", "great-lakes")

    prov = ProvisionLocalAs2ProfileUseCase(
        uow=uow,
        certificate_generator=CryptographyCertificateGeneratorAdapter(),
        certificate_inspector=CryptographyCertificateInspectorAdapter(),
        secret_store=vault,
        tenant_slug_resolver=slug_resolver,
    )
    profile = (await prov.execute(ProvisionLocalAs2ProfileCmd(tenant_id="ten_gl"))).unwrap()

    export_uc = ExportLocalAs2ProfileUseCase(uow=uow, tenant_slug_resolver=slug_resolver)
    export_res = await export_uc.execute(
        ExportLocalAs2ProfileQuery(
            tenant_id="ten_gl",
            profile_id=profile.id,
            as2_base_domain="as2.flowwolf.io",
        )
    )
    assert export_res.is_ok
    sheet = export_res.unwrap()
    assert sheet.as2_url == "https://great-lakes.as2.flowwolf.io/inbox"
    assert sheet.as2_http_url == "http://great-lakes.as2.flowwolf.io/inbox"
    assert "BEGIN CERTIFICATE" in sheet.public_cert_pem
    assert "PRIVATE KEY" not in sheet.public_cert_pem
    assert not hasattr(sheet, "private_key_pem")


@pytest.mark.asyncio
async def test_rotate_local_profile_cert_retains_rollover_until_cleared() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()

    prov = ProvisionLocalAs2ProfileUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
    )
    profile = (
        await prov.execute(ProvisionLocalAs2ProfileCmd(tenant_id="ten_1", tenant_slug="acme"))
    ).unwrap()
    old_ref = profile.private_key_vault_ref

    rotate_uc = RotateLocalAs2ProfileCertificateUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
    )
    rotated = (
        await rotate_uc.execute(
            "ten_1", profile.id, RotateLocalAs2ProfileCertCmd(action="generate")
        )
    ).unwrap()
    assert rotated.prev_private_key_vault_ref == old_ref
    assert rotated.private_key_vault_ref != old_ref
    assert old_ref in vault.secrets

    clear_uc = ClearLocalAs2ProfileRolloverCertificateUseCase(uow=uow, secret_store=vault)
    cleared = (await clear_uc.execute("ten_1", profile.id)).unwrap()
    assert cleared.prev_private_key_vault_ref is None
    # Secret must remain intact until the enclosing transaction commits.
    assert old_ref in vault.secrets
    await uow.commit()
    assert old_ref not in vault.secrets


@pytest.mark.asyncio
async def test_onboard_as2_trading_partner_provisions_all_entities_atomically() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()
    slug_resolver = FakeTenantSlugResolver()
    slug_resolver.register("ten_gl", "great-lakes")

    _, partner_cert_bytes = gen.generate_self_signed_cert("WALMART_AS2")
    onboard_uc = OnboardAs2TradingPartnerUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
        tenant_slug_resolver=slug_resolver,
    )
    res = await onboard_uc.execute(
        "ten_gl",
        OnboardAs2TradingPartnerCmd(
            partner_name="Walmart Inc",
            remote_as2_id="WALMART_AS2",
            remote_url="http://as2.walmart.com/inbox",
            remote_signing_cert_pem=partner_cert_bytes.decode("utf-8"),
            environment=PartnerEnvironment.PROD,
            create_outbound_route=True,
        ),
    )
    assert res.is_ok
    out = res.unwrap()
    assert out.trading_partner.name == "Walmart Inc"
    assert out.local_as2_profile.as2_id == "GREATLAKES_AS2"
    assert out.as2_connection.remote_url == "http://as2.walmart.com/inbox"
    assert out.outbound_route is not None
    assert out.outbound_route.as2_connection_id == out.as2_connection.id


@pytest.mark.asyncio
async def test_rotate_as2_connection_cert_supports_encryption_slot() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()

    _, sign_cert = gen.generate_self_signed_cert("PARTNER_SIGN")
    _, enc_cert = gen.generate_self_signed_cert("PARTNER_ENC")

    onboard_uc = OnboardAs2TradingPartnerUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
    )
    out = (
        await onboard_uc.execute(
            "ten_1",
            OnboardAs2TradingPartnerCmd(
                partner_name="Target",
                remote_as2_id="TARGET_AS2",
                remote_url="https://as2.target.com/inbox",
                remote_signing_cert_pem=sign_cert.decode("utf-8"),
            ),
            tenant_slug="acme",
        )
    ).unwrap()

    rotate_uc = RotateAs2ConnectionCertificateUseCase(uow=uow, certificate_inspector=inspector)
    rot_res = await rotate_uc.execute(
        "ten_1",
        out.as2_connection.id,
        RotateAs2ConnectionCertCmd(cert_pem=enc_cert.decode("utf-8"), slot="ENCRYPTION"),
    )
    assert rot_res.is_ok
    updated = rot_res.unwrap()
    assert updated.remote_encryption_cert_pem == enc_cert.decode("utf-8").strip()
    assert updated.effective_encryption_cert_pem == enc_cert.decode("utf-8").strip()

    bad_res = await rotate_uc.execute(
        "ten_1",
        out.as2_connection.id,
        RotateAs2ConnectionCertCmd(cert_pem="invalid", slot="SIGNING"),
    )
    assert bad_res.is_err
    assert bad_res.unwrap_err().code == EdiErrorCode.INVALID_CERTIFICATE


@pytest.mark.asyncio
async def test_delete_local_profile_retains_secret_on_rollback() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()

    prov = ProvisionLocalAs2ProfileUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
    )
    profile = (
        await prov.execute(ProvisionLocalAs2ProfileCmd(tenant_id="ten_1", tenant_slug="acme"))
    ).unwrap()
    await uow.commit()

    delete_uc = DeleteLocalAs2ProfileUseCase(uow=uow, secret_store=vault)
    del_res = await delete_uc.execute("ten_1", profile.id)
    assert del_res.is_ok
    assert profile.private_key_vault_ref in vault.secrets

    await uow.rollback()
    assert profile.private_key_vault_ref in vault.secrets


@pytest.mark.asyncio
async def test_delete_local_profile_deletes_secret_after_commit() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()

    prov = ProvisionLocalAs2ProfileUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
    )
    profile = (
        await prov.execute(ProvisionLocalAs2ProfileCmd(tenant_id="ten_1", tenant_slug="acme"))
    ).unwrap()
    await uow.commit()

    delete_uc = DeleteLocalAs2ProfileUseCase(uow=uow, secret_store=vault)
    del_res = await delete_uc.execute("ten_1", profile.id)
    assert del_res.is_ok
    assert profile.private_key_vault_ref in vault.secrets

    await uow.commit()
    assert profile.private_key_vault_ref not in vault.secrets


@pytest.mark.asyncio
async def test_onboard_as2_trading_partner_compensates_orphan_secret_on_failure() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()

    onboard_uc = OnboardAs2TradingPartnerUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
    )
    res = await onboard_uc.execute(
        "ten_orphan",
        OnboardAs2TradingPartnerCmd(
            partner_name="Broken Partner",
            remote_as2_id="BROKEN_AS2",
            remote_url="https://as2.broken.test/inbox",
            remote_signing_cert_pem="not-a-valid-x509-cert",
        ),
        tenant_slug="orphan-co",
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.INVALID_CERTIFICATE
    assert len(vault.secrets) == 0


@pytest.mark.asyncio
async def test_create_local_profile_rejects_mismatched_uploaded_keypair() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()

    _priv_a, cert_a = gen.generate_self_signed_cert("PROFILE_A")
    priv_b, _cert_b = gen.generate_self_signed_cert("PROFILE_B")

    create_uc = CreateLocalAs2ProfileUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
    )
    res = await create_uc.execute(
        "ten_1",
        CreateLocalAs2ProfileCmd(
            name="Uploaded Mismatch",
            as2_id="MISMATCH_AS2",
            public_cert_pem=cert_a.decode("utf-8"),
            private_key_pem=priv_b.decode("utf-8"),
        ),
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.INVALID_CERTIFICATE
    assert len(vault.secrets) == 0


@pytest.mark.asyncio
async def test_export_local_as2_profile_fails_when_tenant_slug_missing() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()

    prov = ProvisionLocalAs2ProfileUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
    )
    profile = (
        await prov.execute(ProvisionLocalAs2ProfileCmd(tenant_id="ten_no_slug", tenant_slug="tmp"))
    ).unwrap()

    export_uc = ExportLocalAs2ProfileUseCase(uow=uow, tenant_slug_resolver=FakeTenantSlugResolver())
    export_res = await export_uc.execute(
        ExportLocalAs2ProfileQuery(
            tenant_id="ten_no_slug",
            profile_id=profile.id,
            as2_base_domain="as2.soopa.io",
        )
    )
    assert export_res.is_err
    assert export_res.unwrap_err().code == EdiErrorCode.VALIDATION_FAILED


class _StubAs2Tester:
    def __init__(self, *, transport_ok: bool, detail: str) -> None:
        self._transport_ok = transport_ok
        self._detail = detail

    async def test_connection(
        self,
        remote_url: str,
        as2_from: str,
        as2_to: str,
        local_private_key_pem: bytes | None,
        local_cert_pem: bytes | None,
        remote_cert_pem: bytes | None,
        encryption_algorithm: str,
        signature_algorithm: str,
        custom_payload: str | None = None,
    ) -> tuple[bool, str | None, str | None, str | None]:
        _ = (
            remote_url,
            as2_from,
            as2_to,
            local_private_key_pem,
            local_cert_pem,
            remote_cert_pem,
            encryption_algorithm,
            signature_algorithm,
            custom_payload,
        )
        return self._transport_ok, self._detail, "payload", "raw-mdn"


class _StubSftpTester:
    def __init__(self) -> None:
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
        return True, None


class _StubCipher:
    def encrypt_str(self, text: str) -> str:
        return f"enc:{text}"

    def decrypt_str(self, ciphertext: str) -> str:
        return ciphertext.removeprefix("enc:")

    def encrypt_dict(self, data: JsonDict) -> bytes:
        _ = data
        return b"{}"

    def decrypt_dict(self, encrypted_bytes: bytes) -> JsonDict:
        _ = encrypted_bytes
        return {}

    def encrypt(self, data: JsonDict) -> bytes:
        return self.encrypt_dict(data)

    def decrypt(self, encrypted_bytes: bytes) -> JsonDict:
        return self.decrypt_dict(encrypted_bytes)


@pytest.mark.asyncio
async def test_test_as2_connection_evaluates_mdn_disposition() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()

    onboard_uc = OnboardAs2TradingPartnerUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
    )
    out = (
        await onboard_uc.execute(
            "ten_1",
            OnboardAs2TradingPartnerCmd(
                partner_name="Partner",
                remote_as2_id="PARTNER_AS2",
                remote_url="https://as2.partner.test/inbox",
                require_signed_inbound=False,
                require_encrypted_inbound=False,
            ),
            tenant_slug="acme",
        )
    ).unwrap()

    tester = _StubAs2Tester(
        transport_ok=True,
        detail="automatic-action/MDN-sent-automatically; processed/error: authentication-failed",
    )
    use_case = As2ConnectionTestUseCase(uow=uow, secret_store=vault, as2_tester=tester)
    res = await use_case.execute("ten_1", out.as2_connection.id)
    assert res.is_ok
    result = res.unwrap()
    assert result.success is False
    assert result.reason is not None and "authentication-failed" in result.reason


@pytest.mark.asyncio
async def test_test_as2_connection_fails_when_vault_retrieval_errors() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()

    onboard_uc = OnboardAs2TradingPartnerUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
    )
    out = (
        await onboard_uc.execute(
            "ten_1",
            OnboardAs2TradingPartnerCmd(
                partner_name="Partner",
                remote_as2_id="PARTNER_AS2",
                remote_url="https://as2.partner.test/inbox",
                require_signed_inbound=False,
                require_encrypted_inbound=False,
            ),
            tenant_slug="acme",
        )
    ).unwrap()
    vault.secrets.clear()

    tester = _StubAs2Tester(transport_ok=True, detail="processed")
    use_case = As2ConnectionTestUseCase(uow=uow, secret_store=vault, as2_tester=tester)
    res = await use_case.execute("ten_1", out.as2_connection.id)
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.INTERNAL_ERROR


@pytest.mark.asyncio
async def test_test_sftp_connection_executes_ad_hoc_params() -> None:
    uow = FakeControlPlaneUnitOfWork()
    tester = _StubSftpTester()
    use_case = SftpConnectionTestUseCase(
        uow=uow,
        sftp_tester=tester,
        field_encryption=_StubCipher(),
        secret_store=FakeVault(),
    )
    ad_hoc_cred = "ephemeral-fixture-value"
    res = await use_case.execute_ad_hoc(
        AdHocSftpParamsCmd(
            host="sftp.partner.test",
            port=2222,
            username="edi_user",
            password=ad_hoc_cred,
            private_key_pem="-----BEGIN OPENSSH PRIVATE KEY-----",
        )
    )
    assert res.is_ok
    assert res.unwrap().success is True
    assert tester.calls == [
        ("sftp.partner.test", 2222, "edi_user", ad_hoc_cred, "-----BEGIN OPENSSH PRIVATE KEY-----")
    ]


@pytest.mark.asyncio
async def test_test_sftp_connection_executes_saved_ssh_key_connection() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault(secrets={"vault://sftp/key1": "ssh-private-key-material"})
    cipher = _StubCipher()
    tester = _StubSftpTester()

    partner = TradingPartner.create(tenant_id="ten_1", name="Acme SFTP").unwrap()
    await uow.trading_partners.save(partner)

    conn = SftpConnection.create(
        tenant_id="ten_1",
        trading_partner_id=partner.id,
        name="Primary SFTP",
        host="sftp.acme.test",
        port=22,
        username="acme",
        credentials_vault_ref="vault://sftp/key1",
    ).unwrap()
    await uow.sftp_connections.save(conn)

    use_case = SftpConnectionTestUseCase(
        uow=uow,
        sftp_tester=tester,
        field_encryption=cipher,
        secret_store=vault,
    )
    res = await use_case.execute_saved("ten_1", conn.id)
    assert res.is_ok
    assert res.unwrap().success is True
    assert tester.calls == [("sftp.acme.test", 22, "acme", None, "ssh-private-key-material")]


@pytest.mark.asyncio
async def test_test_sftp_connection_executes_saved_password_connection() -> None:
    uow = FakeControlPlaneUnitOfWork()
    cipher = _StubCipher()
    tester = _StubSftpTester()

    partner = TradingPartner.create(tenant_id="ten_1", name="Beta SFTP").unwrap()
    await uow.trading_partners.save(partner)

    fixture_cred = "decrypted-fixture-credential"
    conn = SftpConnection.create(
        tenant_id="ten_1",
        trading_partner_id=partner.id,
        name="Password SFTP",
        host="sftp.beta.test",
        port=22,
        username="beta",
        password_encrypted=cipher.encrypt_str(fixture_cred),
    ).unwrap()
    await uow.sftp_connections.save(conn)

    use_case = SftpConnectionTestUseCase(
        uow=uow,
        sftp_tester=tester,
        field_encryption=cipher,
        secret_store=FakeVault(),
    )
    res = await use_case.execute_saved("ten_1", conn.id)
    assert res.is_ok
    assert res.unwrap().success is True
    assert tester.calls == [("sftp.beta.test", 22, "beta", fixture_cred, None)]


@pytest.mark.asyncio
async def test_create_sftp_connection_stores_ssh_key_in_vault() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    partner = TradingPartner.create(tenant_id="ten_1", name="SSH Partner").unwrap()
    await uow.trading_partners.save(partner)

    create_uc = CreateSftpConnectionUseCase(
        uow=uow,
        field_encryption=_StubCipher(),
        secret_store=vault,
    )
    ssh_pem = "-----BEGIN OPENSSH PRIVATE KEY-----\ntest-ssh-key\n-----END OPENSSH PRIVATE KEY-----"
    res = await create_uc.execute(
        "ten_1",
        CreateSftpConnectionCmd(
            trading_partner_id=partner.id,
            name="SSH Channel",
            host="sftp.ssh.test",
            username="sshuser",
            private_key_pem=ssh_pem,
        ),
    )
    assert res.is_ok
    conn = res.unwrap()
    assert conn.credentials_vault_ref is not None
    assert vault.secrets[conn.credentials_vault_ref] == ssh_pem


@pytest.mark.asyncio
async def test_delete_sftp_connection_deletes_vault_secret_after_commit() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    partner = TradingPartner.create(tenant_id="ten_1", name="Del SFTP").unwrap()
    await uow.trading_partners.save(partner)

    create_uc = CreateSftpConnectionUseCase(uow=uow, secret_store=vault)
    conn = (
        await create_uc.execute(
            "ten_1",
            CreateSftpConnectionCmd(
                trading_partner_id=partner.id,
                name="Cleanup Channel",
                host="sftp.del.test",
                username="deluser",
                private_key_pem="-----BEGIN OPENSSH PRIVATE KEY-----\nkey\n-----END OPENSSH PRIVATE KEY-----",
            ),
        )
    ).unwrap()
    await uow.commit()
    assert conn.credentials_vault_ref is not None
    vault_ref = conn.credentials_vault_ref
    assert vault_ref in vault.secrets

    delete_uc = DeleteSftpConnectionUseCase(uow=uow, secret_store=vault)
    del_res = await delete_uc.execute("ten_1", conn.id)
    assert del_res.is_ok
    assert vault_ref in vault.secrets

    await uow.commit()
    assert vault_ref not in vault.secrets


@pytest.mark.asyncio
async def test_create_outbound_route_rejects_foreign_tenant_partner() -> None:
    uow = FakeControlPlaneUnitOfWork()
    foreign_partner = TradingPartner.create(tenant_id="ten_victim", name="Victim Corp").unwrap()
    await uow.trading_partners.save(foreign_partner)

    use_case = CreateOutboundRouteUseCase(uow=uow)
    res = await use_case.execute(
        "ten_attacker",
        CreateOutboundRouteCmd(
            trading_partner_id=foreign_partner.id,
            name="Cross-Tenant Attack",
            as2_connection_id="as2c_any",
        ),
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.TRADING_PARTNER_NOT_FOUND


@pytest.mark.asyncio
async def test_create_outbound_route_rejects_mismatched_partner_connection() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()

    onboard_uc = OnboardAs2TradingPartnerUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
    )
    out_a = (
        await onboard_uc.execute(
            "ten_1",
            OnboardAs2TradingPartnerCmd(
                partner_name="Partner A",
                remote_as2_id="PARTNER_A_AS2",
                remote_url="https://as2.a.test/inbox",
                require_signed_inbound=False,
                require_encrypted_inbound=False,
                create_outbound_route=False,
            ),
            tenant_slug="acme",
        )
    ).unwrap()

    partner_b = TradingPartner.create(tenant_id="ten_1", name="Partner B").unwrap()
    await uow.trading_partners.save(partner_b)

    use_case = CreateOutboundRouteUseCase(uow=uow)
    res = await use_case.execute(
        "ten_1",
        CreateOutboundRouteCmd(
            trading_partner_id=partner_b.id,
            name="Mismatched Route",
            as2_connection_id=out_a.as2_connection.id,
        ),
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.VALIDATION_FAILED


@pytest.mark.asyncio
async def test_create_inbound_route_rejects_foreign_tenant_connection() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()

    onboard_uc = OnboardAs2TradingPartnerUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
    )
    victim = (
        await onboard_uc.execute(
            "ten_victim",
            OnboardAs2TradingPartnerCmd(
                partner_name="Victim Partner",
                remote_as2_id="VICTIM_AS2",
                remote_url="https://as2.victim.test/inbox",
                require_signed_inbound=False,
                require_encrypted_inbound=False,
                create_outbound_route=False,
            ),
            tenant_slug="victim",
        )
    ).unwrap()

    attacker_partner = (
        await CreateTradingPartnerUseCase(uow=uow).execute(
            "ten_attacker",
            CreateTradingPartnerCmd(name="Attacker Partner"),
        )
    ).unwrap()

    use_case = CreateInboundRouteUseCase(uow=uow)
    res = await use_case.create_inbound_route(
        "ten_attacker",
        CreateInboundRouteCmd(
            trading_partner_id=attacker_partner.id,
            name="Cross-Tenant Inbound",
            isa_sender_id="SENDER",
            isa_receiver_id="RECEIVER",
            transaction_type="850",
            as2_connection_id=victim.as2_connection.id,
        ),
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.AS2_CONNECTION_NOT_FOUND


@pytest.mark.asyncio
async def test_initialize_as2_stations_provisions_both_environments() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()
    slug_resolver = FakeTenantSlugResolver()
    slug_resolver.register("ten_gl", "greatlakes")

    use_case = InitializeLocalAs2StationsUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
        tenant_slug_resolver=slug_resolver,
    )

    prod, test = (
        await use_case.execute(InitializeLocalAs2StationsCmd(tenant_id="ten_gl"))
    ).unwrap()
    assert prod.environment == PartnerEnvironment.PROD
    assert test.environment == PartnerEnvironment.TEST
    assert prod.is_default is True
    assert test.is_default is True
    assert prod.as2_id != test.as2_id
    assert len(vault.secrets) == 2


@pytest.mark.asyncio
async def test_initialize_as2_stations_is_idempotent_on_repeat_calls() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()
    slug_resolver = FakeTenantSlugResolver()
    slug_resolver.register("ten_gl", "greatlakes")

    use_case = InitializeLocalAs2StationsUseCase(
        uow=uow,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
        tenant_slug_resolver=slug_resolver,
    )

    prod, test = (
        await use_case.execute(InitializeLocalAs2StationsCmd(tenant_id="ten_gl"))
    ).unwrap()
    second_prod, second_test = (
        await use_case.execute(InitializeLocalAs2StationsCmd(tenant_id="ten_gl"))
    ).unwrap()
    assert second_prod.id == prod.id
    assert second_test.id == test.id
    assert len(vault.secrets) == 2


@pytest.mark.asyncio
async def test_handle_edi_app_subscribed_initializes_as2_stations() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()
    slug_resolver = FakeTenantSlugResolver()
    slug_resolver.register("ten_api_only", "apilogistics")

    @asynccontextmanager
    async def _uow_factory() -> AsyncIterator[FakeControlPlaneUnitOfWork]:
        yield uow

    handler = HandleEdiAppSubscribedUseCase(
        uow_factory=_uow_factory,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
        tenant_slug_resolver=slug_resolver,
    )

    ignored = (
        await handler.execute(
            EdiSubscriptionEventCmd(
                event_type=PlatformSubscriptionEventType.APP_SUBSCRIBED.value,
                tenant_id="ten_api_only",
                app_slug="ip",
            )
        )
    ).unwrap()
    assert ignored == ()
    assert len(uow.local_as2_profiles.profiles) == 0

    provisioned = (
        await handler.execute(
            EdiSubscriptionEventCmd(
                event_type=PlatformSubscriptionEventType.APP_SUBSCRIBED.value,
                tenant_id="ten_api_only",
                app_slug="edi",
                idempotency_key="evt_sub_1",
            )
        )
    ).unwrap()
    assert len(provisioned) == 2
    assert provisioned[0].environment == PartnerEnvironment.PROD
    assert provisioned[1].environment == PartnerEnvironment.TEST
    assert uow.committed is True
    assert len(vault.secrets) == 2


@pytest.mark.asyncio
async def test_handle_tenant_provisioned_with_edi_subscription_initializes_stations() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()
    slug_resolver = FakeTenantSlugResolver()
    slug_resolver.register("ten_new", "freshfreight")

    @asynccontextmanager
    async def _uow_factory() -> AsyncIterator[FakeControlPlaneUnitOfWork]:
        yield uow

    handler = HandleEdiAppSubscribedUseCase(
        uow_factory=_uow_factory,
        certificate_generator=gen,
        certificate_inspector=inspector,
        secret_store=vault,
        tenant_slug_resolver=slug_resolver,
    )

    provisioned = (
        await handler.execute(
            EdiSubscriptionEventCmd(
                event_type=PlatformSubscriptionEventType.TENANT_PROVISIONED.value,
                tenant_id="ten_new",
                subscriptions=("edi",),
                idempotency_key="evt_prov_1",
            )
        )
    ).unwrap()
    assert provisioned is not None
    assert provisioned[0].environment == PartnerEnvironment.PROD
    assert provisioned[1].environment == PartnerEnvironment.TEST
