"""AS2 X.509 Certificate Generator & Inspector Adapters.

Generates self-signed X.509 certificates for tenant Local AS2 Profiles and inspects
uploaded/generated X.509 PEM certificates and keypairs into pure domain metadata.
"""

from __future__ import annotations

import datetime

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import EdiErrorCode, EdiPartnerError
from edi.domain.security.certificate import X509CertificateMetadata
from edi.ports.outbound.certificate_generator_port import CertificateGeneratorPort
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort

__all__ = [
    "CryptographyCertificateGeneratorAdapter",
    "CryptographyCertificateInspectorAdapter",
    "generate_self_signed_cert",
    "inspect_pem_certificate",
    "validate_keypair_match",
]

_DEFAULT_CERT_VALIDITY_DAYS = 730
_PRIVATE_KEY_MARKERS = (
    "BEGIN PRIVATE KEY",
    "BEGIN RSA PRIVATE KEY",
    "BEGIN EC PRIVATE KEY",
    "BEGIN ENCRYPTED PRIVATE KEY",
)


def _extract_common_name(name: x509.Name) -> str:
    attrs = name.get_attributes_for_oid(NameOID.COMMON_NAME)
    if attrs and isinstance(attrs[0].value, str):
        return attrs[0].value
    return name.rfc4514_string()


def generate_self_signed_cert(
    common_name: str,
    *,
    validity_days: int = _DEFAULT_CERT_VALIDITY_DAYS,
) -> tuple[bytes, bytes]:
    """Generates a 2048-bit RSA self-signed X.509 certificate and private key.

    Returns (private_key_pem, public_cert_pem).
    """
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )

    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Soopa EDI"),
        ]
    )

    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=validity_days))
        .sign(private_key, hashes.SHA256())
    )

    private_key_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )

    public_cert_pem = cert.public_bytes(serialization.Encoding.PEM)

    return private_key_pem, public_cert_pem


def inspect_pem_certificate(cert_pem: str) -> Result[X509CertificateMetadata, EdiPartnerError]:
    """Parse and validate a PEM-encoded X.509 public certificate, rejecting private keys."""
    if not cert_pem or not cert_pem.strip():
        return Result.fail(
            EdiPartnerError(
                code=EdiErrorCode.MISSING_CERTIFICATE,
                message="X.509 certificate PEM must be non-empty.",
            )
        )

    normalized = cert_pem.strip()
    if any(marker in normalized for marker in _PRIVATE_KEY_MARKERS):
        return Result.fail(
            EdiPartnerError(
                code=EdiErrorCode.INVALID_CERTIFICATE,
                message="Private key material is not allowed in a public certificate field.",
            )
        )

    try:
        cert = x509.load_pem_x509_certificate(normalized.encode("utf-8"))
    except ValueError as exc:
        return Result.fail(
            EdiPartnerError(
                code=EdiErrorCode.INVALID_CERTIFICATE,
                message=f"Invalid X.509 PEM certificate: {exc}",
            )
        )

    raw_fingerprint = cert.fingerprint(hashes.SHA256()).hex().upper()
    formatted_fingerprint = ":".join(
        raw_fingerprint[idx : idx + 2] for idx in range(0, len(raw_fingerprint), 2)
    )

    return Result.ok(
        X509CertificateMetadata(
            subject_cn=_extract_common_name(cert.subject),
            issuer_cn=_extract_common_name(cert.issuer),
            serial_number=format(cert.serial_number, "X"),
            sha256_fingerprint=formatted_fingerprint,
            not_before=cert.not_valid_before_utc,
            not_after=cert.not_valid_after_utc,
        )
    )


def validate_keypair_match(
    public_cert_pem: str,
    private_key_pem: bytes,
) -> Result[X509CertificateMetadata, EdiPartnerError]:
    """Validate that an uploaded X.509 certificate and unencrypted PEM private key match."""
    meta_res = inspect_pem_certificate(public_cert_pem)
    if meta_res.is_err:
        return meta_res

    if not private_key_pem or not private_key_pem.strip():
        return Result.fail(
            EdiPartnerError(
                code=EdiErrorCode.MISSING_CERTIFICATE,
                message="Private key PEM must be non-empty.",
            )
        )

    try:
        cert = x509.load_pem_x509_certificate(public_cert_pem.strip().encode("utf-8"))
        private_key = serialization.load_pem_private_key(private_key_pem.strip(), password=None)
    except (TypeError, ValueError) as exc:
        return Result.fail(
            EdiPartnerError(
                code=EdiErrorCode.INVALID_CERTIFICATE,
                message=f"Invalid unencrypted PEM private key: {exc}",
            )
        )

    cert_pub_der = cert.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    key_pub_der = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    if cert_pub_der != key_pub_der:
        return Result.fail(
            EdiPartnerError(
                code=EdiErrorCode.INVALID_CERTIFICATE,
                message="Uploaded private key does not cryptographically match the public certificate.",
            )
        )

    return meta_res


class CryptographyCertificateGeneratorAdapter(CertificateGeneratorPort):
    """Cryptography-backed implementation of CertificateGeneratorPort."""

    def generate_self_signed_cert(self, common_name: str) -> tuple[bytes, bytes]:
        return generate_self_signed_cert(common_name=common_name)


class CryptographyCertificateInspectorAdapter(CertificateInspectorPort):
    """Cryptography-backed implementation of CertificateInspectorPort."""

    def inspect_pem_certificate(
        self, cert_pem: str
    ) -> Result[X509CertificateMetadata, EdiPartnerError]:
        return inspect_pem_certificate(cert_pem)

    def validate_keypair_match(
        self, public_cert_pem: str, private_key_pem: bytes
    ) -> Result[X509CertificateMetadata, EdiPartnerError]:
        return validate_keypair_match(public_cert_pem, private_key_pem)
