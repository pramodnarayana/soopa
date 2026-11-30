"""Security and X.509 Certificate Pure Domain Value Objects."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from edi.domain.security.enums import CertificateFormat, CertificateStatus, CertificateUsage

__all__ = ["CertificateMetadata", "X509CertificateMetadata"]


@dataclass(frozen=True)
class X509CertificateMetadata:
    """Immutable X.509 certificate metadata parsed at the security boundary."""

    subject_cn: str
    issuer_cn: str
    serial_number: str
    sha256_fingerprint: str
    not_before: datetime
    not_after: datetime
    usage: CertificateUsage = CertificateUsage.BOTH
    format: CertificateFormat = CertificateFormat.PEM

    def is_expired(self, *, at: datetime | None = None) -> bool:
        now = at or datetime.now(UTC)
        not_after = self.not_after
        if not_after.tzinfo is None:
            not_after = not_after.replace(tzinfo=UTC)
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        return now >= not_after

    def days_until_expiry(self, *, at: datetime | None = None) -> int:
        now = at or datetime.now(UTC)
        not_after = self.not_after
        if not_after.tzinfo is None:
            not_after = not_after.replace(tzinfo=UTC)
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        return (not_after - now).days

    @property
    def status(self) -> CertificateStatus:
        return CertificateStatus.EXPIRED if self.is_expired() else CertificateStatus.ACTIVE


CertificateMetadata = X509CertificateMetadata
