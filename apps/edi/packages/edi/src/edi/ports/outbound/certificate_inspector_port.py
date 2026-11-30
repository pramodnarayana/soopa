"""Port for inspecting and validating X.509 PEM certificates and keypairs."""

from __future__ import annotations

from typing import Protocol

from seedwork.domain.exceptions import Result

from edi.domain.exceptions import EdiPartnerError
from edi.domain.security.certificate import X509CertificateMetadata

__all__ = ["CertificateInspectorPort"]


class CertificateInspectorPort(Protocol):
    """Port for validating X.509 PEM certificates, keypairs, and extracting structured metadata."""

    def inspect_pem_certificate(
        self, cert_pem: str
    ) -> Result[X509CertificateMetadata, EdiPartnerError]: ...

    def validate_keypair_match(
        self, public_cert_pem: str, private_key_pem: bytes
    ) -> Result[X509CertificateMetadata, EdiPartnerError]: ...
