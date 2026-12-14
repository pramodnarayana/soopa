"""Shared pure Canonical Value Objects and explicit JSON coercion helpers."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TypeVar

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.outcome import CanonicalMappingError
from edi.domain.constants import CANONICAL_SCHEMA_VERSION
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "CANONICAL_SCHEMA_VERSION",
    "Address",
    "CanonicalEnvelopeHeader",
    "ContactInfo",
    "DateEvent",
    "EquipmentRef",
    "LocationIdentification",
    "MeasureQuantity",
    "MoneyAmount",
    "Note",
    "Party",
    "Reference",
    "TransportRouteLeg",
    "VolumeQuantity",
    "WeightQuantity",
    "format_compact_number",
    "format_iso_date",
    "format_iso_time",
    "json_number",
    "opt_dict",
    "opt_dict_list",
    "opt_float",
    "opt_int",
    "opt_loop_or_segment_list",
    "opt_str",
    "opt_str_list",
    "parse_canonical_envelope",
    "parse_dict_list",
    "parse_optional_dict",
    "parse_optional_str_list",
    "parse_volume_field",
    "parse_weight_field",
    "put_list",
    "put_number",
    "put_str",
    "req_str",
    "resolve_multi_standard",
    "unformat_x12_date",
    "unformat_x12_time",
]

_T = TypeVar("_T")


def opt_str(mapping: JsonDict, key: str) -> str | None:
    """Return a non-empty string value from mapping or None."""
    val = mapping.get(key)
    if isinstance(val, str):
        stripped = val.strip()
        return stripped if stripped else None
    return None


def req_str(
    mapping: JsonDict,
    key: str,
    *,
    document_type: str,
    field_path: str,
) -> Result[str, CanonicalMappingError]:
    """Return a required non-empty string or fail with CanonicalMappingError."""
    val = opt_str(mapping, key)
    if val is None:
        return Result.fail(
            CanonicalMappingError.missing_field(
                field_path=field_path,
                document_type=document_type,
            )
        )
    return Result.ok(val)


def opt_int(mapping: JsonDict, key: str) -> int | None:
    """Extract an optional ASCII int (avoiding bool confusion and Unicode digit traps)."""
    val = mapping.get(key)
    if isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        stripped = val.strip()
        if stripped.isascii() and stripped.isdigit():
            return int(stripped)
    return None


def opt_float(mapping: JsonDict, key: str) -> float | None:
    """Extract an optional finite float (avoiding bool confusion and NaN/Infinity)."""
    val = mapping.get(key)
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        parsed = float(val)
        return parsed if math.isfinite(parsed) else None
    if isinstance(val, str):
        stripped = val.strip()
        if not stripped:
            return None
        try:
            parsed = float(stripped)
            return parsed if math.isfinite(parsed) else None
        except ValueError:
            return None
    return None


def opt_dict(mapping: JsonDict, key: str) -> JsonDict:
    """Extract an optional dict value, defaulting to an empty dict."""
    val = mapping.get(key)
    return dict(val) if isinstance(val, dict) else {}


def opt_dict_list(mapping: JsonDict, key: str) -> list[JsonDict]:
    """Extract a list of dicts (or wrap a single dict) from mapping."""
    val = mapping.get(key)
    if isinstance(val, dict):
        return [dict(val)]
    if isinstance(val, list):
        return [dict(item) for item in val if isinstance(item, dict)]
    return []


def opt_str_list(mapping: JsonDict, key: str) -> list[str]:
    """Extract a list of strings from mapping."""
    val = mapping.get(key)
    if not isinstance(val, list):
        return []
    return [item for item in val if isinstance(item, str)]


def parse_dict_list(
    raw: JsonDict,
    key: str,
    *,
    parser: Callable[[JsonDict, int], Result[_T, CanonicalMappingError]],
    document_type: str = "",
    field_prefix: str = "",
) -> Result[tuple[_T, ...], CanonicalMappingError]:
    """Validate and parse a list of JSON dicts (rejecting non-null malformed element types)."""
    val = raw.get(key)
    if val is None:
        return Result.ok(())
    field_path = f"{field_prefix}.{key}" if field_prefix else key
    if isinstance(val, dict):
        items: list[JsonDict] = [val]
    elif isinstance(val, list):
        items = []
        for idx, item in enumerate(val):
            if not isinstance(item, dict):
                return Result.fail(
                    CanonicalMappingError.invalid_schema(
                        message=f"Expected object at '{field_path}[{idx}]'.",
                        details={
                            "field_path": f"{field_path}[{idx}]",
                            "document_type": document_type,
                        },
                    )
                )
            items.append(item)
    else:
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=f"Expected array or object for '{field_path}'.",
                details={"field_path": field_path, "document_type": document_type},
            )
        )

    parsed: list[_T] = []
    for idx, item_dict in enumerate(items):
        item_res = parser(item_dict, idx)
        if item_res.is_err:
            return Result.fail(item_res.unwrap_err())
        parsed.append(item_res.unwrap())
    return Result.ok(tuple(parsed))


def format_compact_number(value: float) -> str:
    """Format a float cleanly without trailing '.0' for wire EDI elements."""
    return str(int(value)) if value.is_integer() else str(value)


def json_number(value: float) -> int | float:
    """Return int when whole-valued so serialized Business JSON stays clean."""
    return int(value) if value.is_integer() else value


def parse_optional_str_list(
    raw: JsonDict,
    key: str,
    *,
    document_type: str,
    field_path: str,
) -> Result[tuple[str, ...], CanonicalMappingError]:
    """Parse an optional list of strings while rejecting malformed containers or elements."""
    val = raw.get(key)
    if val is None:
        return Result.ok(())
    if not isinstance(val, list):
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=f"Expected array for '{field_path}'.",
                details={"field_path": field_path, "document_type": document_type},
            )
        )
    items: list[str] = []
    for idx, item in enumerate(val):
        if not isinstance(item, str):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Expected string at '{field_path}[{idx}]'.",
                    details={"field_path": f"{field_path}[{idx}]", "document_type": document_type},
                )
            )
        items.append(item)
    return Result.ok(tuple(items))


def parse_optional_dict(
    raw: JsonDict,
    key: str,
    *,
    parser: Callable[[JsonDict], Result[_T, CanonicalMappingError]],
    document_type: str,
    field_path: str,
) -> Result[_T | None, CanonicalMappingError]:
    """Parse an optional non-empty dict field while rejecting wrong non-null JSON types."""
    val = raw.get(key)
    if val is None:
        return Result.ok(None)
    if not isinstance(val, dict):
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=f"Expected object for '{field_path}'.",
                details={"field_path": field_path, "document_type": document_type},
            )
        )
    if not val:
        return Result.ok(None)
    parsed_res = parser(val)
    if parsed_res.is_err:
        return Result.fail(parsed_res.unwrap_err())
    return Result.ok(parsed_res.unwrap())


def format_iso_date(raw: str | None) -> str | None:
    """Format an X12 YYYYMMDD string into ISO YYYY-MM-DD when 8 digits are present."""
    if not raw:
        return None
    cleaned = raw.strip()
    if len(cleaned) == 8 and cleaned.isdigit():
        return f"{cleaned[0:4]}-{cleaned[4:6]}-{cleaned[6:8]}"
    return cleaned


def unformat_x12_date(iso_or_raw: str | None, *, fallback_raw: str | None = None) -> str | None:
    """Convert ISO YYYY-MM-DD (or raw) back into X12 YYYYMMDD wire format."""
    if fallback_raw:
        return fallback_raw
    if not iso_or_raw:
        return None
    cleaned = iso_or_raw.strip()
    if len(cleaned) == 10 and cleaned[4] == "-" and cleaned[7] == "-":
        compact = cleaned.replace("-", "")
        if compact.isdigit():
            return compact
    return cleaned


def format_iso_time(raw: str | None) -> str | None:
    """Format an X12 HHMM or HHMMSS string into HH:MM or HH:MM:SS."""
    if not raw:
        return None
    cleaned = raw.strip()
    if len(cleaned) == 4 and cleaned.isdigit():
        return f"{cleaned[0:2]}:{cleaned[2:4]}"
    if len(cleaned) == 6 and cleaned.isdigit():
        return f"{cleaned[0:2]}:{cleaned[2:4]}:{cleaned[4:6]}"
    return cleaned


def unformat_x12_time(iso_or_raw: str | None, *, fallback_raw: str | None = None) -> str | None:
    """Convert HH:MM(:SS) back into compact X12 HHMM(SS) wire format."""
    if fallback_raw:
        return fallback_raw
    if not iso_or_raw:
        return None
    cleaned = iso_or_raw.strip()
    if ":" in cleaned:
        compact = cleaned.replace(":", "")
        if compact.isdigit():
            return compact
    return cleaned


@dataclass(frozen=True, kw_only=True)
class LocationIdentification:
    type: str | None = None
    value: str

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"value": self.value}
        if self.type is not None:
            out["type"] = self.type
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[LocationIdentification, CanonicalMappingError]:
        value_res = req_str(
            raw, "value", document_type=document_type, field_path=f"{field_path}.value"
        )
        if value_res.is_err:
            return Result.fail(value_res.unwrap_err())
        return Result.ok(
            cls(
                type=opt_str(raw, "type"),
                value=value_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class Address:
    lines: tuple[str, ...] = ()
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        if self.lines:
            lines_val: list[JsonValue] = list(self.lines)
            out["lines"] = lines_val
        if self.city is not None:
            out["city"] = self.city
        if self.state is not None:
            out["state"] = self.state
        if self.postal_code is not None:
            out["postal_code"] = self.postal_code
        if self.country is not None:
            out["country"] = self.country
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[Address, CanonicalMappingError]:
        lines_res = parse_optional_str_list(
            raw, "lines", document_type=document_type, field_path=f"{field_path}.lines"
        )
        if lines_res.is_err:
            return Result.fail(lines_res.unwrap_err())
        return Result.ok(
            cls(
                lines=lines_res.unwrap(),
                city=opt_str(raw, "city"),
                state=opt_str(raw, "state"),
                postal_code=opt_str(raw, "postal_code"),
                country=opt_str(raw, "country"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class ContactInfo:
    role: str
    name: str | None = None
    channel: str | None = None
    value: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"role": self.role}
        if self.name is not None:
            out["name"] = self.name
        if self.channel is not None:
            out["channel"] = self.channel
        if self.value is not None:
            out["value"] = self.value
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[ContactInfo, CanonicalMappingError]:
        role_res = req_str(
            raw,
            "role",
            document_type=document_type,
            field_path=f"{field_path}.role",
        )
        if role_res.is_err:
            return Result.fail(role_res.unwrap_err())
        return Result.ok(
            cls(
                role=role_res.unwrap(),
                name=opt_str(raw, "name"),
                channel=opt_str(raw, "channel"),
                value=opt_str(raw, "value"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class Party:
    role: str
    name: str | None = None
    identification: LocationIdentification | None = None
    address: Address | None = None
    contacts: tuple[ContactInfo, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"role": self.role}
        if self.name is not None:
            out["name"] = self.name
        if self.identification is not None:
            out["identification"] = self.identification.to_dict()
        if self.address is not None:
            addr_dict = self.address.to_dict()
            if addr_dict:
                out["address"] = addr_dict
        if self.contacts:
            out["contacts"] = [c.to_dict() for c in self.contacts]
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[Party, CanonicalMappingError]:
        role_res = req_str(
            raw, "role", document_type=document_type, field_path=f"{field_path}.role"
        )
        if role_res.is_err:
            return Result.fail(role_res.unwrap_err())

        id_res = parse_optional_dict(
            raw,
            "identification",
            parser=lambda loc_dict: LocationIdentification.from_dict(
                loc_dict, document_type=document_type, field_path=f"{field_path}.identification"
            ),
            document_type=document_type,
            field_path=f"{field_path}.identification",
        )
        if id_res.is_err:
            return Result.fail(id_res.unwrap_err())

        addr_res = parse_optional_dict(
            raw,
            "address",
            parser=lambda addr_dict: Address.from_dict(
                addr_dict, document_type=document_type, field_path=f"{field_path}.address"
            ),
            document_type=document_type,
            field_path=f"{field_path}.address",
        )
        if addr_res.is_err:
            return Result.fail(addr_res.unwrap_err())

        contacts_res = parse_dict_list(
            raw,
            "contacts",
            document_type=document_type,
            field_prefix=field_path,
            parser=lambda contact_dict, idx: ContactInfo.from_dict(
                contact_dict,
                document_type=document_type,
                field_path=f"{field_path}.contacts[{idx}]",
            ),
        )
        if contacts_res.is_err:
            return Result.fail(contacts_res.unwrap_err())

        return Result.ok(
            cls(
                role=role_res.unwrap(),
                name=opt_str(raw, "name"),
                identification=id_res.value,
                address=addr_res.value,
                contacts=contacts_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class Reference:
    type: str
    value: str
    description: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "type": self.type,
            "value": self.value,
        }
        if self.description is not None:
            out["description"] = self.description
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[Reference, CanonicalMappingError]:
        type_res = req_str(
            raw, "type", document_type=document_type, field_path=f"{field_path}.type"
        )
        if type_res.is_err:
            return Result.fail(type_res.unwrap_err())
        value_res = req_str(
            raw, "value", document_type=document_type, field_path=f"{field_path}.value"
        )
        if value_res.is_err:
            return Result.fail(value_res.unwrap_err())
        return Result.ok(
            cls(
                type=type_res.unwrap(),
                value=value_res.unwrap(),
                description=opt_str(raw, "description"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class Note:
    text: str
    type: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"text": self.text}
        if self.type is not None:
            out["type"] = self.type
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[Note, CanonicalMappingError]:
        text_res = req_str(
            raw, "text", document_type=document_type, field_path=f"{field_path}.text"
        )
        if text_res.is_err:
            return Result.fail(text_res.unwrap_err())
        return Result.ok(
            cls(
                text=text_res.unwrap(),
                type=opt_str(raw, "type"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class DateEvent:
    event: str
    date: str | None = None
    time: str | None = None
    time_type: str | None = None
    timezone: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"event": self.event}
        if self.date is not None:
            out["date"] = self.date
        if self.time is not None:
            out["time"] = self.time
        if self.time_type is not None:
            out["time_type"] = self.time_type
        if self.timezone is not None:
            out["timezone"] = self.timezone
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[DateEvent, CanonicalMappingError]:
        event_res = req_str(
            raw,
            "event",
            document_type=document_type,
            field_path=f"{field_path}.event",
        )
        if event_res.is_err:
            return Result.fail(event_res.unwrap_err())
        return Result.ok(
            cls(
                event=event_res.unwrap(),
                date=opt_str(raw, "date"),
                time=opt_str(raw, "time"),
                time_type=opt_str(raw, "time_type"),
                timezone=opt_str(raw, "timezone"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class WeightQuantity:
    value: float
    unit: str
    type: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "value": json_number(self.value),
            "unit": self.unit,
        }
        if self.type is not None:
            out["type"] = self.type
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[WeightQuantity, CanonicalMappingError]:
        value = opt_float(raw, "value")
        if value is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"{field_path}.value",
                    document_type=document_type,
                )
            )
        unit_res = req_str(
            raw,
            "unit",
            document_type=document_type,
            field_path=f"{field_path}.unit",
        )
        if unit_res.is_err:
            return Result.fail(unit_res.unwrap_err())
        return Result.ok(
            cls(
                value=value,
                unit=unit_res.unwrap(),
                type=opt_str(raw, "type"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class VolumeQuantity:
    value: float
    unit: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"value": json_number(self.value)}
        if self.unit is not None:
            out["unit"] = self.unit
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[VolumeQuantity, CanonicalMappingError]:
        value = opt_float(raw, "value")
        if value is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"{field_path}.value",
                    document_type=document_type,
                )
            )
        return Result.ok(cls(value=value, unit=opt_str(raw, "unit")))


def put_str(out: JsonDict, key: str, value: str | None) -> None:
    """Write a non-None string into a serialized Business JSON dict."""
    if value is not None:
        out[key] = value


def put_number(out: JsonDict, key: str, value: float | None) -> None:
    """Write a compact int-or-float into a serialized Business JSON dict."""
    if value is not None:
        out[key] = json_number(value)


def put_list(out: JsonDict, key: str, items: list[JsonDict]) -> None:
    """Write a non-empty list of serialized dicts into a Business JSON dict."""
    if items:
        out[key] = list(items)


def opt_loop_or_segment_list(container: JsonDict, seg_id: str) -> list[JsonDict]:
    """Normalize Bots AST `loop_<SEG>` and bare `<SEG>` leaf entries into uniform `{SEG: ...}` dicts."""
    normalized: list[JsonDict] = [dict(item) for item in opt_dict_list(container, f"loop_{seg_id}")]
    for item in opt_dict_list(container, seg_id):
        if seg_id in item and isinstance(item[seg_id], dict):
            normalized.append(dict(item))
        else:
            normalized.append({seg_id: dict(item)})
    return normalized


def parse_weight_field(
    raw: JsonDict,
    key: str,
    *,
    document_type: str,
    field_path: str,
) -> Result[WeightQuantity | None, CanonicalMappingError]:
    """Parse an optional WeightQuantity dict field."""
    return parse_optional_dict(
        raw,
        key,
        parser=lambda w_dict: WeightQuantity.from_dict(
            w_dict, document_type=document_type, field_path=field_path
        ),
        document_type=document_type,
        field_path=field_path,
    )


def parse_volume_field(
    raw: JsonDict,
    *,
    document_type: str,
    field_path: str,
    key: str = "volume",
) -> Result[VolumeQuantity | None, CanonicalMappingError]:
    """Parse an optional VolumeQuantity dict field."""
    return parse_optional_dict(
        raw,
        key,
        parser=lambda v_dict: VolumeQuantity.from_dict(
            v_dict, document_type=document_type, field_path=field_path
        ),
        document_type=document_type,
        field_path=field_path,
    )


@dataclass(frozen=True, kw_only=True)
class CanonicalEnvelopeHeader:
    """Validated envelope metadata shared by all Canonical Business JSON root documents."""

    schema_version: str
    document_type: str
    transaction_type: str
    standard: str
    standard_version: str | None = None


def parse_canonical_envelope(
    raw: JsonDict,
    *,
    expected_document_type: str,
    expected_standard: EdiStandard,
    expected_transaction_type: str,
) -> Result[CanonicalEnvelopeHeader, CanonicalMappingError]:
    """Validate common Canonical Business JSON envelope header fields uniformly."""
    doc_type = opt_str(raw, "document_type")
    if doc_type is None or doc_type.lower() != expected_document_type:
        return Result.fail(
            CanonicalMappingError.missing_field(
                field_path="document_type",
                document_type=expected_document_type,
            )
        )
    if "schema_version" in raw and raw["schema_version"] is not None:
        schema_ver = opt_str(raw, "schema_version")
        if schema_ver != CANONICAL_SCHEMA_VERSION:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"Unsupported schema_version '{raw['schema_version']}' for "
                        f"'{expected_document_type}'; expected '{CANONICAL_SCHEMA_VERSION}'."
                    ),
                    details={
                        "field_path": "schema_version",
                        "document_type": expected_document_type,
                    },
                )
            )
    else:
        schema_ver = CANONICAL_SCHEMA_VERSION

    if "standard" in raw and raw["standard"] is not None:
        std = opt_str(raw, "standard")
        if std is None or std.lower() != expected_standard.value:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"Expected standard '{expected_standard.value}' for "
                        f"'{expected_document_type}', got '{raw['standard']}'."
                    ),
                    details={
                        "field_path": "standard",
                        "standard": str(raw["standard"]),
                        "document_type": expected_document_type,
                    },
                )
            )
    if "transaction_type" in raw and raw["transaction_type"] is not None:
        txn_type = opt_str(raw, "transaction_type")
        if txn_type is None or txn_type.upper() != expected_transaction_type.upper():
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"Expected transaction_type '{expected_transaction_type}' for "
                        f"'{expected_document_type}', got '{raw['transaction_type']}'."
                    ),
                    details={
                        "field_path": "transaction_type",
                        "transaction_type": str(raw["transaction_type"]),
                        "document_type": expected_document_type,
                    },
                )
            )
    std_version: str | None = None
    if "standard_version" in raw and raw["standard_version"] is not None:
        std_version = opt_str(raw, "standard_version")
        if std_version is None:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"Invalid standard_version '{raw['standard_version']}' for "
                        f"'{expected_document_type}'; expected a non-empty string."
                    ),
                    details={
                        "field_path": "standard_version",
                        "document_type": expected_document_type,
                    },
                )
            )
    return Result.ok(
        CanonicalEnvelopeHeader(
            schema_version=schema_ver or CANONICAL_SCHEMA_VERSION,
            document_type=expected_document_type,
            transaction_type=expected_transaction_type,
            standard=expected_standard.value,
            standard_version=std_version,
        )
    )


@dataclass(frozen=True, kw_only=True)
class MoneyAmount:
    """Exact decimal string monetary value preserving trailing zeros across financial documents."""

    amount: str
    currency: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"amount": self.amount}
        put_str(out, "currency", self.currency)
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[MoneyAmount, CanonicalMappingError]:
        raw_amount = raw.get("amount")
        amount_str: str | None = None
        if isinstance(raw_amount, bool):
            amount_str = None
        elif isinstance(raw_amount, str):
            stripped = raw_amount.strip()
            amount_str = stripped if stripped else None
        elif isinstance(raw_amount, (int, float)):
            parsed_float = float(raw_amount)
            amount_str = str(raw_amount) if math.isfinite(parsed_float) else None

        if amount_str is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"{field_path}.amount",
                    document_type=document_type,
                )
            )
        try:
            dec = Decimal(amount_str)
            if not dec.is_finite():
                raise InvalidOperation("non-finite")
        except InvalidOperation:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Expected finite decimal amount at '{field_path}.amount', got '{amount_str}'.",
                    details={"field_path": f"{field_path}.amount", "document_type": document_type},
                )
            )
        return Result.ok(cls(amount=amount_str, currency=opt_str(raw, "currency")))


@dataclass(frozen=True, kw_only=True)
class EquipmentRef:
    """Shared transport equipment & container identifier (`N7`/`M7`, `MS2`, `TD3`, `EQD`)."""

    initial: str | None = None
    number: str
    equipment_type: str | None = None
    length: float | None = None
    owner_scac: str | None = None
    weight: WeightQuantity | None = None
    volume: VolumeQuantity | None = None
    seal_numbers: tuple[str, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        put_str(out, "initial", self.initial)
        out["number"] = self.number
        put_str(out, "equipment_type", self.equipment_type)
        put_str(out, "owner_scac", self.owner_scac)
        put_number(out, "length", self.length)
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        if self.volume is not None:
            out["volume"] = self.volume.to_dict()
        if self.seal_numbers:
            out["seal_numbers"] = list(self.seal_numbers)
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[EquipmentRef, CanonicalMappingError]:
        num_res = req_str(
            raw, "number", document_type=document_type, field_path=f"{field_path}.number"
        )
        if num_res.is_err:
            return Result.fail(num_res.unwrap_err())
        weight_res = parse_weight_field(
            raw, "weight", document_type=document_type, field_path=f"{field_path}.weight"
        )
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())
        vol_res = parse_volume_field(
            raw, document_type=document_type, field_path=f"{field_path}.volume"
        )
        if vol_res.is_err:
            return Result.fail(vol_res.unwrap_err())
        seals_res = parse_optional_str_list(
            raw,
            "seal_numbers",
            document_type=document_type,
            field_path=f"{field_path}.seal_numbers",
        )
        if seals_res.is_err:
            return Result.fail(seals_res.unwrap_err())
        return Result.ok(
            cls(
                initial=opt_str(raw, "initial"),
                number=num_res.unwrap(),
                equipment_type=opt_str(raw, "equipment_type"),
                owner_scac=opt_str(raw, "owner_scac"),
                length=opt_float(raw, "length"),
                weight=weight_res.value,
                volume=vol_res.value,
                seal_numbers=seals_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class MeasureQuantity:
    """Generic physical measurement (`MEA`, `L4` dimensions)."""

    qualifier: str | None = None
    value: float
    unit: str | None = None
    attribute: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"value": json_number(self.value)}
        put_str(out, "qualifier", self.qualifier)
        put_str(out, "unit", self.unit)
        put_str(out, "attribute", self.attribute)
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[MeasureQuantity, CanonicalMappingError]:
        val = opt_float(raw, "value")
        if val is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"{field_path}.value",
                    document_type=document_type,
                )
            )
        return Result.ok(
            cls(
                qualifier=opt_str(raw, "qualifier"),
                value=val,
                unit=opt_str(raw, "unit"),
                attribute=opt_str(raw, "attribute"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class TransportRouteLeg:
    """Carrier routing & transit mode leg (`R3`, `MS3`, `TD5`, `W66`, `W27`, `TDT`)."""

    sequence: str | None = None
    carrier_scac: str | None = None
    carrier_name: str | None = None
    routing_method: str | None = None
    city: str | None = None
    state: str | None = None
    service_level: str | None = None
    transit_direction: str | None = None
    voyage_flight: str | None = None
    vessel_name: str | None = None
    vessel_id: str | None = None
    origin_location: str | None = None
    destination_location: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        for key, val in (
            ("sequence", self.sequence),
            ("carrier_scac", self.carrier_scac),
            ("carrier_name", self.carrier_name),
            ("routing_method", self.routing_method),
            ("city", self.city),
            ("state", self.state),
            ("service_level", self.service_level),
            ("transit_direction", self.transit_direction),
            ("voyage_flight", self.voyage_flight),
            ("vessel_name", self.vessel_name),
            ("vessel_id", self.vessel_id),
            ("origin_location", self.origin_location),
            ("destination_location", self.destination_location),
        ):
            put_str(out, key, val)
        return out

    @classmethod
    def from_dict(cls, raw: JsonDict) -> Result[TransportRouteLeg, CanonicalMappingError]:
        return Result.ok(
            cls(
                sequence=opt_str(raw, "sequence"),
                carrier_scac=opt_str(raw, "carrier_scac"),
                carrier_name=opt_str(raw, "carrier_name"),
                routing_method=opt_str(raw, "routing_method"),
                city=opt_str(raw, "city"),
                state=opt_str(raw, "state"),
                service_level=opt_str(raw, "service_level"),
                transit_direction=opt_str(raw, "transit_direction"),
                voyage_flight=opt_str(raw, "voyage_flight"),
                vessel_name=opt_str(raw, "vessel_name"),
                vessel_id=opt_str(raw, "vessel_id"),
                origin_location=opt_str(raw, "origin_location"),
                destination_location=opt_str(raw, "destination_location"),
            )
        )


def resolve_multi_standard(
    raw: JsonDict,
    *,
    document_type: str,
    expected_standard: EdiStandard | None,
) -> Result[EdiStandard, CanonicalMappingError]:
    """Resolve explicit or payload-declared EdiStandard for multi-standard canonical schemas."""
    if expected_standard is not None:
        return Result.ok(expected_standard)
    std_raw = opt_str(raw, "standard")
    if std_raw is None:
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=(
                    f"Canonical document_type '{document_type}' spans multiple EDI "
                    "standards; 'standard' is required."
                ),
                details={"field_path": "standard", "document_type": document_type},
            )
        )
    normalized = std_raw.lower()
    if normalized == EdiStandard.X12.value:
        return Result.ok(EdiStandard.X12)
    if normalized == EdiStandard.EDIFACT.value:
        return Result.ok(EdiStandard.EDIFACT)
    return Result.fail(
        CanonicalMappingError.invalid_schema(
            message=f"Unsupported standard '{std_raw}' for '{document_type}'.",
            details={"field_path": "standard", "document_type": document_type},
        )
    )
