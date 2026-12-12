"""Local AS2 Profile (Tenant-Hosted AS2 Station) Behavioral Aggregate Root."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from seedwork.domain.aggregate import AggregateRoot
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, UnsetType, resolve_unset
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id

from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.enums import EdiEventType
from edi.domain.events import ProvisioningEvent
from edi.domain.exceptions import As2InboundError, EdiErrorCode, EdiPartnerError
from edi.domain.partner.as2.enums import (
    As2EncryptionAlgorithm,
    As2SignatureAlgorithm,
    MdnMode,
    MdnSigningAlgorithm,
)
from edi.domain.partner.enums import PartnerEnvironment
from edi.domain.security.certificate import X509CertificateMetadata

__all__ = [
    "DEFAULT_LOCAL_AS2_HTTP_PORT",
    "As2AlgorithmSpec",
    "As2CapabilitySpec",
    "LocalAs2EndpointUrls",
    "LocalAs2Profile",
    "ParsedAs2Host",
    "build_local_as2_endpoint_urls",
    "derive_default_as2_id",
    "get_local_as2_capabilities",
    "parse_as2_host",
    "validate_as2_id",
]

_AS2_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SLUG_STRIP_PATTERN = re.compile(r"[^A-Za-z0-9]+")
_RFC1123_LABEL_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
DEFAULT_LOCAL_AS2_HTTP_PORT = 8001


@dataclass(frozen=True)
class As2AlgorithmSpec:
    """Declarative capability metadata for a single AS2 cryptographic or protocol option."""

    code: str
    label: str
    recommended: bool = False
    legacy: bool = False


@dataclass(frozen=True)
class As2CapabilitySpec:
    """Authoritative AS2 station protocol & cryptographic capabilities."""

    protocol_version: str
    message_format: str
    compression: str
    transport_protocols: tuple[str, ...]
    encryption_algorithms: tuple[As2AlgorithmSpec, ...]
    signature_algorithms: tuple[As2AlgorithmSpec, ...]
    mdn_modes: tuple[As2AlgorithmSpec, ...]
    mdn_signing_algorithms: tuple[As2AlgorithmSpec, ...]
    mic_algorithms: tuple[str, ...]


_LOCAL_AS2_CAPABILITIES = As2CapabilitySpec(
    protocol_version="AS2 1.2 (RFC 4130)",
    message_format="S/MIME v3.2 (PKCS#7 / CMS)",
    compression="ZLIB (RFC 5402)",
    transport_protocols=("HTTPS (TLS 1.2 / 1.3)", "HTTP"),
    encryption_algorithms=(
        As2AlgorithmSpec(
            code=As2EncryptionAlgorithm.AES256.value.upper(),
            label="AES-256-CBC",
            recommended=True,
        ),
        As2AlgorithmSpec(
            code=As2EncryptionAlgorithm.AES128.value.upper(),
            label="AES-128-CBC",
        ),
        As2AlgorithmSpec(
            code=As2EncryptionAlgorithm.DES3.value.upper(),
            label="3DES-EDE-CBC",
            legacy=True,
        ),
    ),
    signature_algorithms=(
        As2AlgorithmSpec(
            code=As2SignatureAlgorithm.SHA256.value.upper(),
            label="SHA-256",
            recommended=True,
        ),
        As2AlgorithmSpec(
            code=As2SignatureAlgorithm.SHA384.value.upper(),
            label="SHA-384",
        ),
        As2AlgorithmSpec(
            code=As2SignatureAlgorithm.SHA512.value.upper(),
            label="SHA-512",
        ),
        As2AlgorithmSpec(
            code=As2SignatureAlgorithm.SHA1.value.upper(),
            label="SHA-1",
            legacy=True,
        ),
    ),
    mdn_modes=(
        As2AlgorithmSpec(
            code=MdnMode.SYNC.value,
            label="Synchronous MDN",
            recommended=True,
        ),
        As2AlgorithmSpec(
            code=MdnMode.ASYNC.value,
            label="Asynchronous MDN",
        ),
        As2AlgorithmSpec(
            code=MdnMode.NONE.value,
            label="No MDN",
        ),
    ),
    mdn_signing_algorithms=(
        As2AlgorithmSpec(
            code=MdnSigningAlgorithm.SHA256.value,
            label="Signed (SHA-256)",
            recommended=True,
        ),
        As2AlgorithmSpec(
            code=MdnSigningAlgorithm.SHA1.value,
            label="Signed (SHA-1)",
            legacy=True,
        ),
        As2AlgorithmSpec(
            code=MdnSigningAlgorithm.NONE.value,
            label="Unsigned",
        ),
    ),
    mic_algorithms=("sha256", "sha1", "md5"),
)


def get_local_as2_capabilities() -> As2CapabilitySpec:
    """Return the canonical protocol and cryptographic capabilities of the hosted AS2 engine."""
    return _LOCAL_AS2_CAPABILITIES


@dataclass(frozen=True)
class LocalAs2EndpointUrls:
    """Computed inbound AS2 endpoint URLs for a single environment (`PROD` or `TEST`)."""

    https_url: str
    http_url: str


@dataclass(frozen=True)
class ParsedAs2Host:
    """Validated tenant slug and environment resolved from an inbound HTTP Host header."""

    tenant_slug: str
    environment: PartnerEnvironment


def validate_as2_id(as2_id: str) -> Result[str, EdiPartnerError]:
    """Validate RFC 4130 printable ASCII AS2 identifier (1-128 chars, no spaces/quotes)."""
    normalized = as2_id.strip() if as2_id else ""
    if not normalized or not _AS2_ID_PATTERN.match(normalized):
        return Result.fail(
            EdiPartnerError(
                code=EdiErrorCode.VALIDATION_FAILED,
                message=(
                    f"AS2 ID '{as2_id}' must be 1-128 ASCII characters "
                    "(letters, digits, '.', '_', or '-' with no spaces)."
                ),
                details={"as2_id": as2_id},
            )
        )
    return Result.ok(normalized)


def derive_default_as2_id(
    tenant_slug: str,
    environment: PartnerEnvironment = PartnerEnvironment.PROD,
) -> str:
    """Derive a clean, human-readable default AS2 ID from a tenant slug.

    Examples:
        - ('great-lakes', PROD) -> 'GREATLAKES_AS2'
        - ('great-lakes', TEST) -> 'GREATLAKES_AS2_TEST'
    """
    cleaned = _SLUG_STRIP_PATTERN.sub("", tenant_slug.strip()).upper()
    prefix = cleaned[:110] if cleaned else "TENANT"
    if environment == PartnerEnvironment.TEST:
        return f"{prefix}_AS2_TEST"
    return f"{prefix}_AS2"


def build_local_as2_endpoint_urls(
    tenant_slug: str,
    as2_base_domain: str,
    environment: PartnerEnvironment = PartnerEnvironment.PROD,
    *,
    local_http_port: int | None = DEFAULT_LOCAL_AS2_HTTP_PORT,
) -> LocalAs2EndpointUrls:
    """Compute canonical environment-scoped inbound AS2 URLs (`<slug>.<base>/inbox` or `<slug>.test.<base>/inbox`)."""
    slug = tenant_slug.strip().lower()
    base_without_scheme = (
        as2_base_domain.strip().lower().removeprefix("https://").removeprefix("http://").strip("/")
    )
    base_host = base_without_scheme.split(":", maxsplit=1)[0].rstrip(".")
    host = (
        f"{slug}.test.{base_host}"
        if environment == PartnerEnvironment.TEST
        else f"{slug}.{base_host}"
    )
    is_localhost = base_host == "localhost" or base_host.endswith(".localhost")
    http_port_suffix = (
        f":{local_http_port}"
        if is_localhost and local_http_port is not None and local_http_port != 80
        else ""
    )
    return LocalAs2EndpointUrls(
        https_url=f"https://{host}/inbox",
        http_url=f"http://{host}{http_port_suffix}/inbox",
    )


def parse_as2_host(
    host_header: str | None,
    as2_base_domain: str,
) -> Result[ParsedAs2Host, As2InboundError]:
    """Parse and strictly validate `<tenant-slug>` and environment from an inbound HTTP Host header.

    Recognized host patterns:
        - `<tenant-slug>.<as2_base_domain>` -> PartnerEnvironment.PROD
        - `<tenant-slug>.test.<as2_base_domain>` -> PartnerEnvironment.TEST
    """
    raw_host = (host_header or "").strip().lower()
    if not raw_host:
        return Result.fail(
            As2InboundError.invalid_host_header(host="", reason="missing_host_header")
        )

    # Strip optional :port suffix (IPv4/hostname)
    hostname = raw_host.split(":", maxsplit=1)[0].rstrip(".")
    normalized_base = (
        as2_base_domain.strip()
        .lower()
        .removeprefix("https://")
        .removeprefix("http://")
        .strip("/")
        .split(":", maxsplit=1)[0]
        .rstrip(".")
    )
    if not normalized_base:
        return Result.fail(
            As2InboundError.invalid_host_header(
                host=raw_host,
                reason="missing_as2_base_domain",
            )
        )

    test_suffix = f".test.{normalized_base}"
    prod_suffix = f".{normalized_base}"

    if hostname.endswith(test_suffix):
        slug = hostname[: -len(test_suffix)]
        environment = PartnerEnvironment.TEST
    elif hostname.endswith(prod_suffix):
        slug = hostname[: -len(prod_suffix)]
        if slug == "test":
            return Result.fail(
                As2InboundError.invalid_host_header(
                    host=raw_host,
                    reason="missing_tenant_slug_for_test_host",
                )
            )
        environment = PartnerEnvironment.PROD
    else:
        return Result.fail(
            As2InboundError.invalid_host_header(
                host=raw_host,
                reason=f"host_does_not_match_base_domain:{normalized_base}",
            )
        )

    if "." in slug or not _RFC1123_LABEL_PATTERN.match(slug):
        return Result.fail(
            As2InboundError.invalid_host_header(
                host=raw_host,
                reason="invalid_tenant_slug_label",
            )
        )
    return Result.ok(ParsedAs2Host(tenant_slug=slug, environment=environment))


@dataclass(kw_only=True, eq=False)
class LocalAs2Profile(AggregateRoot):
    """Behavioral Aggregate Root representing a tenant's Soopa-hosted AS2 station.

    Owns the tenant's editable AS2 ID, active/rollover private key Vault references,
    public X.509 certificate PEMs, and parsed certificate validity metadata.
    """

    ID_PREFIX = DomainIdPrefix.EDI_LOCAL_AS2_PROFILE.value

    id: str
    tenant_id: str
    name: str
    as2_id: str
    environment: PartnerEnvironment = PartnerEnvironment.PROD
    is_default: bool = False
    public_cert_pem: str
    private_key_vault_ref: str
    cert_fingerprint_sha256: str | None = None
    cert_serial_number: str | None = None
    cert_subject_cn: str | None = None
    cert_not_before: datetime | None = None
    cert_not_after: datetime | None = None
    prev_public_cert_pem: str | None = None
    prev_private_key_vault_ref: str | None = None
    prev_cert_not_after: datetime | None = None
    active: bool = True
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        name: str,
        as2_id: str,
        public_cert_pem: str,
        private_key_vault_ref: str,
        cert_metadata: X509CertificateMetadata | None = None,
        environment: PartnerEnvironment = PartnerEnvironment.PROD,
        is_default: bool = False,
        id: str | None = None,
        active: bool = True,
        idempotency_key: str | None = None,
    ) -> Result[LocalAs2Profile, EdiPartnerError]:
        """Create a tenant-owned LocalAs2Profile enforcing AS2 ID and keypair invariants."""
        if not tenant_id or not tenant_id.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="tenant_id must be non-empty.",
                )
            )
        normalized_name = name.strip() if name else ""
        if not normalized_name:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="Local AS2 profile name must be non-empty.",
                )
            )

        as2_id_res = validate_as2_id(as2_id)
        if as2_id_res.is_err:
            return Result.fail(as2_id_res.unwrap_err())
        normalized_as2_id = as2_id_res.unwrap()

        if not public_cert_pem or not public_cert_pem.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.MISSING_CERTIFICATE,
                    message="public_cert_pem is required for a Local AS2 Profile.",
                )
            )
        if not private_key_vault_ref or not private_key_vault_ref.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.MISSING_CERTIFICATE,
                    message="private_key_vault_ref is required for a Local AS2 Profile.",
                )
            )

        profile_id = id or cls.new_id()
        now = datetime.now(UTC)
        profile = cls(
            id=profile_id,
            tenant_id=tenant_id.strip(),
            name=normalized_name,
            as2_id=normalized_as2_id,
            environment=environment,
            is_default=is_default,
            public_cert_pem=public_cert_pem.strip(),
            private_key_vault_ref=private_key_vault_ref.strip(),
            cert_fingerprint_sha256=cert_metadata.sha256_fingerprint if cert_metadata else None,
            cert_serial_number=cert_metadata.serial_number if cert_metadata else None,
            cert_subject_cn=cert_metadata.subject_cn if cert_metadata else None,
            cert_not_before=cert_metadata.not_before if cert_metadata else None,
            cert_not_after=cert_metadata.not_after if cert_metadata else None,
            active=active,
            created_at=now,
            updated_at=now,
        )
        profile.add_domain_event(
            ProvisioningEvent(
                tenant_id=profile.tenant_id,
                event_type=EdiEventType.edi_local_as2_profile_created,
                resource_id=profile_id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(profile)

    def update(
        self,
        *,
        name: str | UnsetType = UNSET,
        as2_id: str | UnsetType = UNSET,
        is_default: bool | UnsetType = UNSET,
        active: bool | UnsetType = UNSET,
        idempotency_key: str | None = None,
    ) -> Result[LocalAs2Profile, EdiPartnerError]:
        """Update editable profile metadata (such as human-readable as2_id)."""
        next_name = resolve_unset(name, self.name)
        if not next_name or not next_name.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="Local AS2 profile name must be non-empty.",
                )
            )
        next_as2_id_raw = resolve_unset(as2_id, self.as2_id)
        as2_id_res = validate_as2_id(next_as2_id_raw)
        if as2_id_res.is_err:
            return Result.fail(as2_id_res.unwrap_err())

        self.name = next_name.strip()
        self.as2_id = as2_id_res.unwrap()
        self.is_default = resolve_unset(is_default, self.is_default)
        self.active = resolve_unset(active, self.active)
        self.updated_at = datetime.now(UTC)

        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_local_as2_profile_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def rotate_certificate(
        self,
        *,
        public_cert_pem: str,
        private_key_vault_ref: str,
        cert_metadata: X509CertificateMetadata | None = None,
        idempotency_key: str | None = None,
    ) -> Result[LocalAs2Profile, EdiPartnerError]:
        """Shift active keypair into rollover slots and install new active keypair."""
        if not public_cert_pem or not public_cert_pem.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.MISSING_CERTIFICATE,
                    message="public_cert_pem is required to rotate a Local AS2 Profile certificate.",
                )
            )
        if not private_key_vault_ref or not private_key_vault_ref.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.MISSING_CERTIFICATE,
                    message="private_key_vault_ref is required to rotate a Local AS2 Profile certificate.",
                )
            )

        self.prev_public_cert_pem = self.public_cert_pem
        self.prev_private_key_vault_ref = self.private_key_vault_ref
        self.prev_cert_not_after = self.cert_not_after

        self.public_cert_pem = public_cert_pem.strip()
        self.private_key_vault_ref = private_key_vault_ref.strip()
        self.cert_fingerprint_sha256 = cert_metadata.sha256_fingerprint if cert_metadata else None
        self.cert_serial_number = cert_metadata.serial_number if cert_metadata else None
        self.cert_subject_cn = cert_metadata.subject_cn if cert_metadata else None
        self.cert_not_before = cert_metadata.not_before if cert_metadata else None
        self.cert_not_after = cert_metadata.not_after if cert_metadata else None
        self.updated_at = datetime.now(UTC)

        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_local_as2_profile_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def clear_rollover_certificate(
        self,
        *,
        idempotency_key: str | None = None,
    ) -> str | None:
        """Clear previous rollover certificate slots and return the retired vault ref for cleanup."""
        retired_vault_ref = self.prev_private_key_vault_ref
        self.prev_public_cert_pem = None
        self.prev_private_key_vault_ref = None
        self.prev_cert_not_after = None
        self.updated_at = datetime.now(UTC)

        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_local_as2_profile_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return retired_vault_ref

    def mark_deleted(self, idempotency_key: str | None = None) -> None:
        """Record soft-deletion state and provisioning event prior to persistence."""
        now = datetime.now(UTC)
        self.deleted_at = now
        self.active = False
        self.is_default = False
        self.updated_at = now
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_local_as2_profile_deleted,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
