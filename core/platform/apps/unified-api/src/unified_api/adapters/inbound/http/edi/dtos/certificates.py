"""Shared public X.509 certificate HTTP boundary payload for EDI AS2 endpoints."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class X509CertificateDetailPayload(BaseModel):
    """Public-only X.509 certificate metadata — NEVER includes private key material."""

    pem: str
    sha256_fingerprint: str | None = None
    serial_number: str | None = None
    subject_cn: str | None = None
    not_before: datetime | None = None
    not_after: datetime | None = None
