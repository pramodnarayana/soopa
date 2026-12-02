"""Outbound Port Protocol for generating EDI Functional Acknowledgments (X12 997)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from edi.domain.routing.edi_envelope import EdiEnvelopeHeaders


@dataclass(frozen=True, kw_only=True)
class FunctionalAckRequest:
    """Input specification for generating an X12 997 Functional Acknowledgment."""

    raw_edi: bytes
    edi_headers: EdiEnvelopeHeaders
    is_accepted: bool
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class GeneratedFunctionalAck:
    """Serialized EDI 997 interchange payload and extracted acknowledgment control metadata."""

    edi_bytes: bytes
    control_number: str
    group_functional_id: str | None = None
    transaction_count: int = 1
    ack_code: str = "A"


class FunctionalAckGeneratorPort(Protocol):
    """Port abstracting automated EDI Functional Acknowledgment generation."""

    async def generate_997(self, request: FunctionalAckRequest) -> GeneratedFunctionalAck: ...


__all__ = [
    "FunctionalAckGeneratorPort",
    "FunctionalAckRequest",
    "GeneratedFunctionalAck",
]
