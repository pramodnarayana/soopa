from dataclasses import dataclass, field

from seedwork.domain.types import JsonDict


@dataclass(frozen=True)
class TransactionSet:
    """Represents a single EDI document/transaction set (e.g., an 850 or 810)."""

    transaction_type: str
    control_number: str
    data: JsonDict
    gs_sender_id: str | None = None
    gs_receiver_id: str | None = None
    envelope_version: str | None = None


@dataclass(frozen=True)
class ParsedEdiPayload:
    """Represents the complete parsed result of an inbound raw EDI file."""

    sender_id: str
    receiver_id: str
    interchange_control_number: str
    envelope_version: str | None = None
    usage_indicator: str | None = None
    transactions: list[TransactionSet] = field(default_factory=list)


@dataclass
class MappingRule:
    """Represents a rule for transforming raw JSON to business JSON."""

    source_path: str
    target_path: str
    transformation_type: str = "DIRECT"
