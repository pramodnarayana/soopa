"""Pure domain BlueprintManifest and slot/config specifications for the IP Stitch Engine."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from seedwork.domain.types import JsonDict, JsonValue

from ip.engine.domain.exceptions import InvalidStitchConfigError, Result

_SLOT_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_CONFIG_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


class BlueprintVisibility(StrEnum):
    """Controls whether a Blueprint is selectable in the tenant Stitch catalog."""

    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"


class ProcessingLane(StrEnum):
    """Declares which IP execution path powers the Blueprint."""

    GEAR_1_TRANSACTIONAL = "GEAR_1_TRANSACTIONAL"
    GEAR_2_BATCH_COLUMNAR = "GEAR_2_BATCH_COLUMNAR"
    ORCHESTRATION = "ORCHESTRATION"


class BlueprintTriggerMode(StrEnum):
    """Declares how a Stitch built from this Blueprint determines its event triggers."""

    FIXED_EVENT = "FIXED_EVENT"
    HUB_ENTITY_PICKER = "HUB_ENTITY_PICKER"
    GEAR2_BATCH = "GEAR2_BATCH"
    INBOUND_COMMAND = "INBOUND_COMMAND"


class SlotCardinality(StrEnum):
    """Declares whether a connection slot binds one or multiple connections."""

    SINGLE = "SINGLE"
    MULTIPLE = "MULTIPLE"


class SlotRole(StrEnum):
    """Semantic role of a Blueprint connection slot for UI filtering and documentation."""

    SOURCE = "SOURCE"
    DESTINATION = "DESTINATION"
    TRANSPORT = "TRANSPORT"
    BIDIRECTIONAL = "BIDIRECTIONAL"


class ConfigFieldType(StrEnum):
    """Typed parameter primitives for pure-domain Blueprint config validation and UI rendering."""

    STRING = "STRING"
    INTEGER = "INTEGER"
    BOOLEAN = "BOOLEAN"
    SELECT = "SELECT"


@dataclass(frozen=True)
class BlueprintEventRoute:
    """One event subscription routed by a single Stitch activation."""

    canonical_event_type: str
    target_handler_id: str
    idempotency_key_field: str = ""
    concurrency_key_field: str = ""

    def __post_init__(self) -> None:
        if not self.canonical_event_type.strip():
            raise ValueError("BlueprintEventRoute.canonical_event_type must be non-empty.")
        if not self.target_handler_id.strip():
            raise ValueError("BlueprintEventRoute.target_handler_id must be non-empty.")


@dataclass(frozen=True)
class ConnectionSlotSpec:
    """Declarative connection requirement rendered dynamically in the Stitch UI."""

    key: str
    label: str
    description: str = ""
    role: SlotRole = SlotRole.DESTINATION
    cardinality: SlotCardinality = SlotCardinality.SINGLE
    required: bool = True
    allowed_app_ids: tuple[str, ...] = ()
    allowed_categories: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not _SLOT_KEY_PATTERN.match(self.key):
            raise ValueError(
                f"Invalid ConnectionSlotSpec key '{self.key}': must match {_SLOT_KEY_PATTERN.pattern}."
            )
        if not self.label.strip():
            raise ValueError(f"ConnectionSlotSpec '{self.key}' requires a non-empty label.")


@dataclass(frozen=True)
class BlueprintConfigFieldSpec:
    """Pure domain typed parameter specification (zero external JSON Schema library in domain/)."""

    key: str
    label: str
    field_type: ConfigFieldType
    description: str = ""
    required: bool = False
    default: str | int | bool | None = None
    enum_values: tuple[str, ...] = ()
    min_value: int | None = None
    max_value: int | None = None

    def __post_init__(self) -> None:
        if not _CONFIG_KEY_PATTERN.match(self.key):
            raise ValueError(
                f"Invalid BlueprintConfigFieldSpec key '{self.key}': "
                f"must match {_CONFIG_KEY_PATTERN.pattern}."
            )
        if not self.label.strip():
            raise ValueError(f"BlueprintConfigFieldSpec '{self.key}' requires a non-empty label.")
        if self.field_type is ConfigFieldType.SELECT and not self.enum_values:
            raise ValueError(
                f"BlueprintConfigFieldSpec '{self.key}' of type SELECT must define enum_values."
            )

    def _validate_string(self, raw_value: JsonValue) -> Result[JsonValue, InvalidStitchConfigError]:
        if not isinstance(raw_value, str):
            return Result.fail(
                InvalidStitchConfigError.for_field(
                    self.key, f"Config field '{self.key}' must be a string."
                )
            )
        trimmed = raw_value.strip()
        if self.required and not trimmed:
            return Result.fail(
                InvalidStitchConfigError.for_field(
                    self.key, f"Config field '{self.key}' cannot be empty."
                )
            )
        return Result.ok(trimmed)

    def _validate_integer(
        self, raw_value: JsonValue
    ) -> Result[JsonValue, InvalidStitchConfigError]:
        if isinstance(raw_value, bool) or not isinstance(raw_value, int):
            return Result.fail(
                InvalidStitchConfigError.for_field(
                    self.key, f"Config field '{self.key}' must be an integer."
                )
            )
        if self.min_value is not None and raw_value < self.min_value:
            return Result.fail(
                InvalidStitchConfigError.for_field(
                    self.key, f"Config field '{self.key}' must be >= {self.min_value}."
                )
            )
        if self.max_value is not None and raw_value > self.max_value:
            return Result.fail(
                InvalidStitchConfigError.for_field(
                    self.key, f"Config field '{self.key}' must be <= {self.max_value}."
                )
            )
        return Result.ok(raw_value)

    def _validate_select(self, raw_value: JsonValue) -> Result[JsonValue, InvalidStitchConfigError]:
        if not isinstance(raw_value, str) or raw_value not in self.enum_values:
            allowed = ", ".join(self.enum_values)
            return Result.fail(
                InvalidStitchConfigError.for_field(
                    self.key, f"Config field '{self.key}' must be one of: {allowed}."
                )
            )
        return Result.ok(raw_value)

    def validate_value(self, raw_value: JsonValue) -> Result[JsonValue, InvalidStitchConfigError]:
        """Validates a single value against this field specification."""
        if raw_value is None:
            if self.required:
                return Result.fail(
                    InvalidStitchConfigError.for_field(
                        self.key, f"Config field '{self.key}' is required."
                    )
                )
            return Result.ok(None)
        if self.field_type is ConfigFieldType.STRING:
            return self._validate_string(raw_value)
        if self.field_type is ConfigFieldType.INTEGER:
            return self._validate_integer(raw_value)
        if self.field_type is ConfigFieldType.BOOLEAN:
            if not isinstance(raw_value, bool):
                return Result.fail(
                    InvalidStitchConfigError.for_field(
                        self.key, f"Config field '{self.key}' must be a boolean."
                    )
                )
            return Result.ok(raw_value)
        if self.field_type is ConfigFieldType.SELECT:
            return self._validate_select(raw_value)
        return Result.fail(
            InvalidStitchConfigError.for_field(
                self.key, f"Unsupported config field type '{self.field_type}'."
            )
        )


@dataclass(frozen=True)
class BlueprintStepSpec:
    """Declarative static topology step metadata surfaced on Blueprint detail responses."""

    step_id: str
    label: str
    handler_id: str
    description: str = ""


@dataclass(frozen=True)
class BlueprintManifest:
    """Code-owned immutable contract for an Integration Workflow Blueprint."""

    id: str
    name: str
    description: str
    category: str = "General"
    visibility: BlueprintVisibility = BlueprintVisibility.PUBLIC
    processing_lane: ProcessingLane = ProcessingLane.GEAR_1_TRANSACTIONAL
    trigger_mode: BlueprintTriggerMode = BlueprintTriggerMode.FIXED_EVENT
    event_routes: tuple[BlueprintEventRoute, ...] = ()
    connection_slots: tuple[ConnectionSlotSpec, ...] = ()
    supports_mapping_spec: bool = False
    mapping_target_slot_key: str | None = None
    supports_filter_condition: bool = True
    config_fields: tuple[BlueprintConfigFieldSpec, ...] = ()
    steps: tuple[BlueprintStepSpec, ...] = ()
    tags: tuple[str, ...] = ()
    version: int = 1

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("BlueprintManifest.id must be non-empty.")
        if not self.name.strip():
            raise ValueError(f"BlueprintManifest '{self.id}' requires a non-empty name.")

        slot_keys = [slot.key for slot in self.connection_slots]
        if len(slot_keys) != len(set(slot_keys)):
            raise ValueError(f"BlueprintManifest '{self.id}' has duplicate connection slot keys.")

        config_keys = [cfg.key for cfg in self.config_fields]
        if len(config_keys) != len(set(config_keys)):
            raise ValueError(f"BlueprintManifest '{self.id}' has duplicate config field keys.")

        if (
            self.visibility is BlueprintVisibility.PUBLIC
            and self.trigger_mode is not BlueprintTriggerMode.HUB_ENTITY_PICKER
            and not self.event_routes
        ):
            raise ValueError(
                f"PUBLIC Blueprint '{self.id}' with trigger_mode='{self.trigger_mode.value}' "
                "must declare at least one BlueprintEventRoute."
            )

        if self.supports_mapping_spec:
            if not self.mapping_target_slot_key:
                raise ValueError(
                    f"Blueprint '{self.id}' sets supports_mapping_spec=True but omits "
                    "mapping_target_slot_key."
                )
            target_slot = self.slot_by_key(self.mapping_target_slot_key)
            if target_slot is None or target_slot.cardinality is not SlotCardinality.SINGLE:
                raise ValueError(
                    f"Blueprint '{self.id}' mapping_target_slot_key='{self.mapping_target_slot_key}' "
                    "must reference a SINGLE ConnectionSlotSpec."
                )

    @property
    def primary_event_type(self) -> str | None:
        """Returns the primary canonical event type declared in code (None for HUB_ENTITY_PICKER)."""
        return self.event_routes[0].canonical_event_type if self.event_routes else None

    @property
    def primary_idempotency_key_field(self) -> str:
        return self.event_routes[0].idempotency_key_field if self.event_routes else ""

    @property
    def primary_concurrency_key_field(self) -> str:
        return self.event_routes[0].concurrency_key_field if self.event_routes else ""

    def slot_by_key(self, slot_key: str) -> ConnectionSlotSpec | None:
        for slot in self.connection_slots:
            if slot.key == slot_key:
                return slot
        return None

    def validate_config(
        self, raw_config: Mapping[str, JsonValue] | None
    ) -> Result[JsonDict, InvalidStitchConfigError]:
        """Validates and normalizes raw Stitch config against declared config_fields."""
        incoming = dict(raw_config or {})
        known_keys = {f.key for f in self.config_fields}
        unknown_keys = sorted(set(incoming.keys()) - known_keys)
        if unknown_keys:
            return Result.fail(
                InvalidStitchConfigError.for_field(
                    unknown_keys[0],
                    f"Unknown config field(s) for Blueprint '{self.id}': {', '.join(unknown_keys)}.",
                )
            )

        normalized: JsonDict = {}
        for field_spec in self.config_fields:
            if field_spec.key in incoming:
                raw_val = incoming[field_spec.key]
            elif field_spec.default is not None:
                raw_val = field_spec.default
            else:
                raw_val = None

            val_res = field_spec.validate_value(raw_val)
            if val_res.is_err:
                return Result.fail(val_res.unwrap_err())
            validated = val_res.unwrap()
            if validated is not None:
                normalized[field_spec.key] = validated

        return Result.ok(normalized)


__all__ = [
    "BlueprintConfigFieldSpec",
    "BlueprintEventRoute",
    "BlueprintManifest",
    "BlueprintStepSpec",
    "BlueprintTriggerMode",
    "BlueprintVisibility",
    "ConfigFieldType",
    "ConnectionSlotSpec",
    "ProcessingLane",
    "SlotCardinality",
    "SlotRole",
]
