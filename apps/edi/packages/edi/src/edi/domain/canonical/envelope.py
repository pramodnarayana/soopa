"""Shared pure Canonical Value Objects and explicit JSON coercion helpers."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.outcome import CanonicalMappingError

__all__ = [
    "Address",
    "ContactInfo",
    "DateEvent",
    "LocationIdentification",
    "Note",
    "Party",
    "Reference",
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
    "opt_str",
    "opt_str_list",
    "parse_dict_list",
    "parse_optional_dict",
    "parse_optional_str_list",
    "req_str",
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
        unit = opt_str(raw, "unit") or "Pounds"
        return Result.ok(
            cls(
                value=value,
                unit=unit,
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
