"""AS2 Connection Behavioral Aggregate Root (Bilateral Partner AS2 Channel)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlparse

from seedwork.domain.aggregate import AggregateRoot
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, UnsetType, resolve_unset
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id

from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.enums import EdiEventType
from edi.domain.events import ProvisioningEvent
from edi.domain.exceptions import EdiErrorCode, EdiPartnerError
from edi.domain.partner.as2.enums import (
    EncryptionAlgorithm,
    MdnMode,
    MdnSigningAlgorithm,
    SignatureAlgorithm,
)
from edi.domain.partner.as2.local_profile import validate_as2_id
from edi.domain.partner.enums import PartnerEnvironment
from edi.domain.security.certificate import X509CertificateMetadata

__all__ = ["As2Connection", "validate_as2_remote_url"]

_ALLOWED_AS2_SCHEMES = frozenset({"http", "https"})


def validate_as2_remote_url(url: str) -> Result[str, EdiPartnerError]:
    """Validate remote AS2 endpoint URL, explicitly allowing both https:// and http://."""
    normalized = url.strip() if url else ""
    parsed = urlparse(normalized)
    if parsed.scheme.lower() not in _ALLOWED_AS2_SCHEMES or not parsed.netloc:
        return Result.fail(
            EdiPartnerError(
                code=EdiErrorCode.VALIDATION_FAILED,
                message=f"Remote AS2 URL '{url}' must be a valid http:// or https:// URL.",
                details={"remote_url": url},
            )
        )
    return Result.ok(normalized)


@dataclass(kw_only=True, eq=False)
class As2Connection(AggregateRoot):
    """Bilateral AS2 transport channel linking a TradingPartner to a LocalAs2Profile.

    Holds the remote partner's AS2 ID, URL (HTTP or HTTPS), remote signing/encryption X.509
    certificates (with zero-downtime rollover slots), and bilateral cryptographic/MDN policy.
    """

    ID_PREFIX = DomainIdPrefix.EDI_AS2_CONNECTION.value

    id: str
    tenant_id: str
    trading_partner_id: str
    local_profile_id: str
    name: str
    environment: PartnerEnvironment = PartnerEnvironment.PROD
    remote_as2_id: str
    remote_url: str
    remote_signing_cert_pem: str | None = None
    prev_remote_signing_cert_pem: str | None = None
    signing_cert_fingerprint_sha256: str | None = None
    signing_cert_not_after: datetime | None = None
    remote_encryption_cert_pem: str | None = None
    prev_remote_encryption_cert_pem: str | None = None
    encryption_cert_fingerprint_sha256: str | None = None
    encryption_cert_not_after: datetime | None = None
    encryption_algorithm: str = EncryptionAlgorithm.AES256.value
    signature_algorithm: str = SignatureAlgorithm.SHA256.value
    mdn_mode: str = MdnMode.SYNC.value
    mdn_signing_algorithm: str = MdnSigningAlgorithm.SHA256.value
    async_mdn_url: str | None = None
    compression_enabled: bool = False
    require_signed_inbound: bool = True
    require_encrypted_inbound: bool = True
    outbound_auth_vault_ref: str | None = None
    active: bool = True
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None

    @property
    def effective_encryption_cert_pem(self) -> str | None:
        """Return explicit encryption cert if configured, otherwise fall back to signing cert."""
        return self.remote_encryption_cert_pem or self.remote_signing_cert_pem

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        trading_partner_id: str,
        local_profile_id: str,
        name: str,
        remote_as2_id: str,
        remote_url: str,
        environment: PartnerEnvironment = PartnerEnvironment.PROD,
        remote_signing_cert_pem: str | None = None,
        signing_cert_metadata: X509CertificateMetadata | None = None,
        remote_encryption_cert_pem: str | None = None,
        encryption_cert_metadata: X509CertificateMetadata | None = None,
        encryption_algorithm: str = EncryptionAlgorithm.AES256.value,
        signature_algorithm: str = SignatureAlgorithm.SHA256.value,
        mdn_mode: str = MdnMode.SYNC.value,
        mdn_signing_algorithm: str = MdnSigningAlgorithm.SHA256.value,
        async_mdn_url: str | None = None,
        compression_enabled: bool = False,
        require_signed_inbound: bool = True,
        require_encrypted_inbound: bool = True,
        outbound_auth_vault_ref: str | None = None,
        active: bool = True,
        id: str | None = None,
        idempotency_key: str | None = None,
    ) -> Result[As2Connection, EdiPartnerError]:
        """Create an As2Connection aggregate with enterprise cryptographic defaults."""
        if (
            not tenant_id.strip()
            or not trading_partner_id.strip()
            or not local_profile_id.strip()
            or not name.strip()
        ):
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="tenant_id, trading_partner_id, local_profile_id, and name must be non-empty.",
                )
            )

        as2_id_res = validate_as2_id(remote_as2_id)
        if as2_id_res.is_err:
            return Result.fail(as2_id_res.unwrap_err())

        url_res = validate_as2_remote_url(remote_url)
        if url_res.is_err:
            return Result.fail(url_res.unwrap_err())

        if async_mdn_url is not None and async_mdn_url.strip():
            async_url_res = validate_as2_remote_url(async_mdn_url)
            if async_url_res.is_err:
                return Result.fail(async_url_res.unwrap_err())
            normalized_async_mdn_url: str | None = async_url_res.unwrap()
        else:
            normalized_async_mdn_url = None

        connection_id = id or cls.new_id()
        now = datetime.now(UTC)
        connection = cls(
            id=connection_id,
            tenant_id=tenant_id.strip(),
            trading_partner_id=trading_partner_id.strip(),
            local_profile_id=local_profile_id.strip(),
            name=name.strip(),
            environment=environment,
            remote_as2_id=as2_id_res.unwrap(),
            remote_url=url_res.unwrap(),
            remote_signing_cert_pem=(
                remote_signing_cert_pem.strip()
                if remote_signing_cert_pem and remote_signing_cert_pem.strip()
                else None
            ),
            signing_cert_fingerprint_sha256=(
                signing_cert_metadata.sha256_fingerprint if signing_cert_metadata else None
            ),
            signing_cert_not_after=(
                signing_cert_metadata.not_after if signing_cert_metadata else None
            ),
            remote_encryption_cert_pem=(
                remote_encryption_cert_pem.strip()
                if remote_encryption_cert_pem and remote_encryption_cert_pem.strip()
                else None
            ),
            encryption_cert_fingerprint_sha256=(
                encryption_cert_metadata.sha256_fingerprint if encryption_cert_metadata else None
            ),
            encryption_cert_not_after=(
                encryption_cert_metadata.not_after if encryption_cert_metadata else None
            ),
            encryption_algorithm=encryption_algorithm,
            signature_algorithm=signature_algorithm,
            mdn_mode=mdn_mode,
            mdn_signing_algorithm=mdn_signing_algorithm,
            async_mdn_url=normalized_async_mdn_url,
            compression_enabled=compression_enabled,
            require_signed_inbound=require_signed_inbound,
            require_encrypted_inbound=require_encrypted_inbound,
            outbound_auth_vault_ref=(
                outbound_auth_vault_ref.strip()
                if outbound_auth_vault_ref and outbound_auth_vault_ref.strip()
                else None
            ),
            active=active,
            created_at=now,
            updated_at=now,
        )
        connection.add_domain_event(
            ProvisioningEvent(
                tenant_id=connection.tenant_id,
                event_type=EdiEventType.edi_as2_connection_created,
                resource_id=connection_id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(connection)

    def update(
        self,
        *,
        name: str | UnsetType = UNSET,
        local_profile_id: str | UnsetType = UNSET,
        environment: PartnerEnvironment | UnsetType = UNSET,
        remote_as2_id: str | UnsetType = UNSET,
        remote_url: str | UnsetType = UNSET,
        encryption_algorithm: str | UnsetType = UNSET,
        signature_algorithm: str | UnsetType = UNSET,
        mdn_mode: str | UnsetType = UNSET,
        mdn_signing_algorithm: str | UnsetType = UNSET,
        async_mdn_url: str | None | UnsetType = UNSET,
        compression_enabled: bool | UnsetType = UNSET,
        require_signed_inbound: bool | UnsetType = UNSET,
        require_encrypted_inbound: bool | UnsetType = UNSET,
        outbound_auth_vault_ref: str | None | UnsetType = UNSET,
        active: bool | UnsetType = UNSET,
        idempotency_key: str | None = None,
    ) -> Result[As2Connection, EdiPartnerError]:
        """Update connection routing, remote endpoint, or bilateral protocol settings."""
        next_name = resolve_unset(name, self.name)
        if not next_name or not next_name.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="AS2 connection name must be non-empty.",
                )
            )
        next_local_id = resolve_unset(local_profile_id, self.local_profile_id)
        if not next_local_id or not next_local_id.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="local_profile_id must be non-empty.",
                )
            )

        as2_id_res = validate_as2_id(resolve_unset(remote_as2_id, self.remote_as2_id))
        if as2_id_res.is_err:
            return Result.fail(as2_id_res.unwrap_err())

        url_res = validate_as2_remote_url(resolve_unset(remote_url, self.remote_url))
        if url_res.is_err:
            return Result.fail(url_res.unwrap_err())

        if not isinstance(async_mdn_url, UnsetType):
            if async_mdn_url and async_mdn_url.strip():
                async_res = validate_as2_remote_url(async_mdn_url)
                if async_res.is_err:
                    return Result.fail(async_res.unwrap_err())
                self.async_mdn_url = async_res.unwrap()
            else:
                self.async_mdn_url = None

        self.name = next_name.strip()
        self.local_profile_id = next_local_id.strip()
        self.environment = resolve_unset(environment, self.environment)
        self.remote_as2_id = as2_id_res.unwrap()
        self.remote_url = url_res.unwrap()
        self.encryption_algorithm = resolve_unset(encryption_algorithm, self.encryption_algorithm)
        self.signature_algorithm = resolve_unset(signature_algorithm, self.signature_algorithm)
        self.mdn_mode = resolve_unset(mdn_mode, self.mdn_mode)
        self.mdn_signing_algorithm = resolve_unset(
            mdn_signing_algorithm, self.mdn_signing_algorithm
        )
        self.compression_enabled = resolve_unset(compression_enabled, self.compression_enabled)
        self.require_signed_inbound = resolve_unset(
            require_signed_inbound, self.require_signed_inbound
        )
        self.require_encrypted_inbound = resolve_unset(
            require_encrypted_inbound, self.require_encrypted_inbound
        )
        if not isinstance(outbound_auth_vault_ref, UnsetType):
            self.outbound_auth_vault_ref = (
                outbound_auth_vault_ref.strip()
                if outbound_auth_vault_ref and outbound_auth_vault_ref.strip()
                else None
            )
        self.active = resolve_unset(active, self.active)
        self.updated_at = datetime.now(UTC)

        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_as2_connection_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def rotate_remote_signing_cert(
        self,
        *,
        cert_pem: str,
        metadata: X509CertificateMetadata | None = None,
        idempotency_key: str | None = None,
    ) -> Result[As2Connection, EdiPartnerError]:
        """Rotate remote partner primary/signing certificate into rollover slot."""
        if not cert_pem or not cert_pem.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.MISSING_CERTIFICATE,
                    message="cert_pem is required to rotate remote signing certificate.",
                )
            )
        self.prev_remote_signing_cert_pem = self.remote_signing_cert_pem
        self.remote_signing_cert_pem = cert_pem.strip()
        self.signing_cert_fingerprint_sha256 = metadata.sha256_fingerprint if metadata else None
        self.signing_cert_not_after = metadata.not_after if metadata else None
        self.updated_at = datetime.now(UTC)

        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_as2_connection_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def rotate_remote_encryption_cert(
        self,
        *,
        cert_pem: str,
        metadata: X509CertificateMetadata | None = None,
        idempotency_key: str | None = None,
    ) -> Result[As2Connection, EdiPartnerError]:
        """Rotate optional separate remote encryption certificate into rollover slot."""
        if not cert_pem or not cert_pem.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.MISSING_CERTIFICATE,
                    message="cert_pem is required to rotate remote encryption certificate.",
                )
            )
        self.prev_remote_encryption_cert_pem = self.remote_encryption_cert_pem
        self.remote_encryption_cert_pem = cert_pem.strip()
        self.encryption_cert_fingerprint_sha256 = metadata.sha256_fingerprint if metadata else None
        self.encryption_cert_not_after = metadata.not_after if metadata else None
        self.updated_at = datetime.now(UTC)

        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_as2_connection_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def mark_deleted(self, idempotency_key: str | None = None) -> None:
        """Record soft-deletion state and provisioning event prior to persistence."""
        now = datetime.now(UTC)
        self.deleted_at = now
        self.active = False
        self.updated_at = now
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_as2_connection_deleted,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
