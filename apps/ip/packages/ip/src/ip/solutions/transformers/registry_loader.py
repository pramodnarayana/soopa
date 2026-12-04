"""Default internal L3 StreamNormalizerRegistry loader registering built-in Energy and TMS normalizers."""

from __future__ import annotations

from ip.engine.domain.normalization.registries import StreamNormalizerRegistry
from ip.engine.ports.outbound.transformer_port import (
    StreamNormalizerPort,
    StreamNormalizerRegistryPort,
)
from ip.solutions.domains.energy.itron.meter_reading_transformer import (
    ItronMeterReadingNormalizer,
)
from ip.solutions.domains.energy.itron.service_point_transformer import (
    ItronServicePointNormalizer,
)
from ip.solutions.domains.energy.landis.meter_reading_transformer import (
    LandisMeterReadingNormalizer,
)
from ip.solutions.domains.energy.landis.service_point_transformer import (
    AmiServicePointNormalizer,
)
from ip.solutions.domains.energy.sap.billing_reading_transformer import (
    SapBillingReadingNormalizer,
)
from ip.solutions.domains.tms.transformers import (
    MercuryGateCarrierNormalizer,
    MercuryGateLoadNormalizer,
)

_NORMALIZER_BINDINGS: tuple[
    tuple[StreamNormalizerPort, tuple[tuple[str, str], ...], tuple[str, ...]], ...
] = (
    (
        LandisMeterReadingNormalizer(),
        (
            ("landis_gyr", "meter_readings"),
            ("landis_gyr", "meter_reading"),
            ("universal_simulator", "meter_readings"),
            ("universal_simulator", "meter_reading"),
        ),
        ("meter_readings", "meter_reading"),
    ),
    (
        AmiServicePointNormalizer(),
        (
            ("landis_gyr", "service_points"),
            ("landis_gyr", "service_point"),
            ("universal_simulator", "service_points"),
            ("universal_simulator", "service_point"),
        ),
        ("service_points", "service_point"),
    ),
    (
        ItronMeterReadingNormalizer(),
        (("itron", "meter_readings"), ("itron", "meter_reading")),
        (),
    ),
    (
        ItronServicePointNormalizer(),
        (("itron", "service_points"), ("itron", "service_point")),
        (),
    ),
    (
        SapBillingReadingNormalizer(),
        (
            ("sap_isu", "billing_readings"),
            ("sap_isu", "billing_reading"),
            ("universal_simulator", "billing_readings"),
            ("universal_simulator", "billing_reading"),
        ),
        ("billing_readings", "billing_reading"),
    ),
    (
        MercuryGateLoadNormalizer(),
        (
            ("mercurygate", "loads"),
            ("mercurygate", "load"),
            ("universal_simulator", "loads"),
            ("universal_simulator", "load"),
        ),
        ("loads", "load"),
    ),
    (
        MercuryGateCarrierNormalizer(),
        (
            ("mercurygate", "carriers"),
            ("mercurygate", "carrier"),
            ("universal_simulator", "carriers"),
            ("universal_simulator", "carrier"),
        ),
        ("carriers", "carrier"),
    ),
)


def register_default_normalizers(registry: StreamNormalizerRegistryPort) -> None:
    """Register all built-in Energy and TMS pure normalizers and their internal stream routes."""
    for normalizer, app_streams, default_streams in _NORMALIZER_BINDINGS:
        registry.register(
            normalizer,
            app_streams=app_streams,
            default_streams=default_streams,
        )


def create_default_normalizer_registry() -> StreamNormalizerRegistry:
    """Create and populate a StreamNormalizerRegistry with all built-in domain normalizers."""
    registry = StreamNormalizerRegistry()
    register_default_normalizers(registry)
    return registry


__all__ = [
    "AmiServicePointNormalizer",
    "ItronMeterReadingNormalizer",
    "ItronServicePointNormalizer",
    "LandisMeterReadingNormalizer",
    "MercuryGateCarrierNormalizer",
    "MercuryGateLoadNormalizer",
    "SapBillingReadingNormalizer",
    "create_default_normalizer_registry",
    "register_default_normalizers",
]
