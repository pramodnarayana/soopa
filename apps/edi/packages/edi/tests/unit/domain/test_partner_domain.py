"""Pure Domain Unit Tests for V1 Self-Service EDI & AS2 Aggregates."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from edi.domain.enums import FunctionalAckMode
from edi.domain.exceptions import EdiErrorCode
from edi.domain.partner.as2.connection import As2Connection, validate_as2_remote_url
from edi.domain.partner.as2.local_profile import (
    LocalAs2Profile,
    build_local_as2_endpoint_urls,
    derive_default_as2_id,
    get_local_as2_capabilities,
    parse_as2_host,
    validate_as2_id,
)
from edi.domain.partner.enums import PartnerEnvironment, TradingPartnerStatus
from edi.domain.partner.sftp.connection import SftpConnection
from edi.domain.partner.trading_partner import TradingPartner
from edi.domain.security.certificate import X509CertificateMetadata


def _sample_cert_meta(days: int = 365) -> X509CertificateMetadata:
    now = datetime.now(UTC)
    return X509CertificateMetadata(
        sha256_fingerprint="AA:BB:CC",
        serial_number="123456",
        subject_cn="TEST_AS2",
        issuer_cn="TEST_AS2",
        not_before=now - timedelta(days=1),
        not_after=now + timedelta(days=days),
    )


def test_derive_default_as2_id_prod() -> None:
    assert derive_default_as2_id("great-lakes", PartnerEnvironment.PROD) == "GREATLAKES_AS2"


def test_derive_default_as2_id_test() -> None:
    assert derive_default_as2_id("great-lakes", PartnerEnvironment.TEST) == "GREATLAKES_AS2_TEST"


def test_build_local_as2_endpoint_urls_prod_environment() -> None:
    urls = build_local_as2_endpoint_urls("greatlakes", "as2.flowwolf.io")
    assert urls.https_url == "https://greatlakes.as2.flowwolf.io/inbox"
    assert urls.http_url == "http://greatlakes.as2.flowwolf.io/inbox"


def test_build_local_as2_endpoint_urls_test_environment() -> None:
    urls = build_local_as2_endpoint_urls(
        "greatlakes", "as2.flowwolf.io", environment=PartnerEnvironment.TEST
    )
    assert urls.https_url == "https://greatlakes.test.as2.flowwolf.io/inbox"
    assert urls.http_url == "http://greatlakes.test.as2.flowwolf.io/inbox"


def test_build_local_as2_endpoint_urls_localhost_uses_dev_http_port() -> None:
    prod_urls = build_local_as2_endpoint_urls("greatlakes", "as2.localhost")
    assert prod_urls.https_url == "https://greatlakes.as2.localhost/inbox"
    assert prod_urls.http_url == "http://greatlakes.as2.localhost:8001/inbox"

    test_urls = build_local_as2_endpoint_urls(
        "chrobinson", "as2.localhost", environment=PartnerEnvironment.TEST
    )
    assert test_urls.https_url == "https://chrobinson.test.as2.localhost/inbox"
    assert test_urls.http_url == "http://chrobinson.test.as2.localhost:8001/inbox"


def test_build_local_as2_endpoint_urls_localhost_respects_custom_http_port() -> None:
    urls = build_local_as2_endpoint_urls("greatlakes", "as2.localhost", local_http_port=9001)
    assert urls.https_url == "https://greatlakes.as2.localhost/inbox"
    assert urls.http_url == "http://greatlakes.as2.localhost:9001/inbox"


def test_get_local_as2_capabilities_exposes_recommended_crypto_suite() -> None:
    caps = get_local_as2_capabilities()
    assert caps.protocol_version == "AS2 1.2 (RFC 4130)"
    assert any(a.code == "AES256" and a.recommended for a in caps.encryption_algorithms)
    assert any(a.code == "SHA256" and a.recommended for a in caps.signature_algorithms)
    assert any(m.code == "SYNC" and m.recommended for m in caps.mdn_modes)


def test_parse_as2_host_resolves_production_host() -> None:
    res = parse_as2_host("great-lakes.as2.flowwolf.io:443", "as2.flowwolf.io")
    assert res.is_ok
    parsed = res.unwrap()
    assert parsed.tenant_slug == "great-lakes"
    assert parsed.environment == PartnerEnvironment.PROD


def test_parse_as2_host_resolves_test_host() -> None:
    res = parse_as2_host("great-lakes.test.as2.flowwolf.io:443", "as2.flowwolf.io")
    assert res.is_ok
    parsed = res.unwrap()
    assert parsed.tenant_slug == "great-lakes"
    assert parsed.environment == PartnerEnvironment.TEST


def test_parse_as2_host_rejects_bare_test_host_without_tenant_slug() -> None:
    res = parse_as2_host("test.as2.flowwolf.io", "as2.flowwolf.io")
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.AS2_INVALID_HOST_HEADER


def test_parse_as2_host_rejects_multi_level_subdomain() -> None:
    res = parse_as2_host("a.b.as2.flowwolf.io", "as2.flowwolf.io")
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.AS2_INVALID_HOST_HEADER


def test_parse_as2_host_rejects_multi_level_test_subdomain() -> None:
    res = parse_as2_host("a.b.test.as2.flowwolf.io", "as2.flowwolf.io")
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.AS2_INVALID_HOST_HEADER


def test_parse_as2_host_rejects_unmatched_domain() -> None:
    res = parse_as2_host("evil.example.com", "as2.flowwolf.io")
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.AS2_INVALID_HOST_HEADER


def test_validate_as2_id_rejects_whitespace() -> None:
    res = validate_as2_id("BAD AS2 ID")
    assert res.is_err


def test_validate_as2_remote_url_accepts_https() -> None:
    res = validate_as2_remote_url("https://as2.walmart.com/inbox")
    assert res.is_ok
    assert res.unwrap() == "https://as2.walmart.com/inbox"


def test_validate_as2_remote_url_accepts_plain_http() -> None:
    res = validate_as2_remote_url("http://as2.legacy-partner.com:8080/as2")
    assert res.is_ok
    assert res.unwrap() == "http://as2.legacy-partner.com:8080/as2"


def test_validate_as2_remote_url_rejects_ftp_scheme() -> None:
    res = validate_as2_remote_url("ftp://partner.example.com/inbox")
    assert res.is_err


def test_local_as2_profile_creation_emits_event() -> None:
    res = LocalAs2Profile.create(
        tenant_id="ten_1",
        name="Prod Station",
        as2_id="GREATLAKES_AS2",
        public_cert_pem="-----BEGIN CERTIFICATE-----\nAAA\n-----END CERTIFICATE-----",
        private_key_vault_ref="vault://as2/key1",
        cert_metadata=_sample_cert_meta(),
        is_default=True,
    )
    assert res.is_ok
    profile = res.unwrap()
    assert profile.id.startswith("lap_")
    assert profile.cert_fingerprint_sha256 == "AA:BB:CC"
    assert len(profile.domain_events) == 1


def test_local_as2_profile_rotate_preserves_rollover_key() -> None:
    profile = LocalAs2Profile.create(
        tenant_id="ten_1",
        name="Prod Station",
        as2_id="GREATLAKES_AS2",
        public_cert_pem="CERT_V1",
        private_key_vault_ref="vault://as2/v1",
        cert_metadata=_sample_cert_meta(30),
    ).unwrap()
    profile.clear_domain_events()

    rot = profile.rotate_certificate(
        public_cert_pem="CERT_V2",
        private_key_vault_ref="vault://as2/v2",
        cert_metadata=_sample_cert_meta(730),
    )
    assert rot.is_ok
    assert profile.public_cert_pem == "CERT_V2"
    assert profile.private_key_vault_ref == "vault://as2/v2"
    assert profile.prev_public_cert_pem == "CERT_V1"
    assert profile.prev_private_key_vault_ref == "vault://as2/v1"

    retired = profile.clear_rollover_certificate()
    assert retired == "vault://as2/v1"
    assert profile.prev_private_key_vault_ref is None
    assert profile.prev_public_cert_pem is None


def test_trading_partner_creates_cleanly() -> None:
    res = TradingPartner.create(tenant_id="ten_1", name="  Walmart Supply Chain  ")
    assert res.is_ok
    partner = res.unwrap()
    assert partner.id.startswith("tp_")
    assert partner.name == "Walmart Supply Chain"
    assert partner.status == TradingPartnerStatus.ACTIVE
    assert partner.functional_ack_mode == FunctionalAckMode.NONE


def test_trading_partner_functional_ack_mode_lifecycle() -> None:
    created = TradingPartner.create(
        tenant_id="ten_1",
        name="Walmart",
        functional_ack_mode="ON_ACCEPT",
    )
    assert created.is_ok
    partner = created.unwrap()
    assert partner.functional_ack_mode == FunctionalAckMode.ON_ACCEPT

    bad = partner.update(functional_ack_mode="INVALID")
    assert bad.is_err
    assert bad.unwrap_err().code == EdiErrorCode.VALIDATION_FAILED

    updated = partner.update(functional_ack_mode=FunctionalAckMode.ALWAYS)
    assert updated.is_ok
    assert partner.functional_ack_mode == FunctionalAckMode.ALWAYS


def test_trading_partner_noop_update_skips_mutation() -> None:
    partner = TradingPartner.create(
        tenant_id="ten_1",
        name="Walmart",
        contact_name="EDI Team",
        contact_email="edi@walmart.com",
        functional_ack_mode=FunctionalAckMode.ON_ACCEPT,
    ).unwrap()
    partner.pull_domain_events()
    original_updated_at = partner.updated_at

    noop_res = partner.update(
        name=" Walmart ",
        contact_name="EDI Team",
        contact_email="edi@walmart.com",
        functional_ack_mode="on_accept",
    )
    assert noop_res.is_ok
    assert partner.updated_at == original_updated_at
    assert partner.pull_domain_events() == []


def test_trading_partner_status_only_allows_active_or_inactive() -> None:
    assert {status.value for status in TradingPartnerStatus} == {"ACTIVE", "INACTIVE"}
    with pytest.raises(ValueError, match="TESTING"):
        TradingPartnerStatus("TESTING")


def test_as2_connection_effective_encryption_cert_fallback() -> None:
    conn = As2Connection.create(
        tenant_id="ten_1",
        trading_partner_id="tp_1",
        local_profile_id="lap_1",
        name="Walmart Prod",
        remote_as2_id="WALMART_AS2",
        remote_url="http://as2.walmart.com/inbox",
        remote_signing_cert_pem="SIGN_CERT",
    ).unwrap()
    assert conn.id.startswith("as2c_")
    assert conn.effective_encryption_cert_pem == "SIGN_CERT"

    conn.rotate_remote_encryption_cert(cert_pem="ENC_CERT")
    assert conn.effective_encryption_cert_pem == "ENC_CERT"


def test_sftp_connection_enforces_credential_xor() -> None:
    ciphertext = "enc_blob"
    both_err = SftpConnection.create(
        tenant_id="ten_1",
        trading_partner_id="tp_1",
        name="SFTP Prod",
        host="sftp.example.com",
        username="edi",
        password_encrypted=ciphertext,
        credentials_vault_ref="vault://ssh/key",
    )
    assert both_err.is_err

    ok = SftpConnection.create(
        tenant_id="ten_1",
        trading_partner_id="tp_1",
        name="SFTP Prod",
        host="sftp.example.com",
        username="edi",
        password_encrypted=ciphertext,
    )
    assert ok.is_ok
    assert ok.unwrap().id.startswith("sftpc_")
