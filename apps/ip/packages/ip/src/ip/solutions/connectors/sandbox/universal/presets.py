"""Pure DTOs and preset catalog contract for the Universal Sandbox Simulator."""

from __future__ import annotations

from dataclasses import dataclass

from seedwork.domain.types import JsonDict


@dataclass(frozen=True)
class SimulatorCanonicalPresetDTO:
    """Strongly-typed preset describing a predefined normalized entity table for simulation."""

    canonical_type: str
    display_name: str
    domain: str
    table_name: str
    stream_name: str
    primary_key: str
    cursor_field: str
    description: str
    sample_payload: JsonDict


__all__ = [
    "SimulatorCanonicalPresetDTO",
]
