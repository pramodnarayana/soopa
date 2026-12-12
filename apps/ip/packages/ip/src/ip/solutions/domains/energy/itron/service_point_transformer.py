"""Pure L3 canonical transformers for Itron Premise / Service Point master records (`energy.itron_service_point`)."""

from __future__ import annotations

from ip.engine.domain.normalization.dtos import (
    CanonicalDraft,
    ReplicaSnapshot,
    TransformationContext,
    TransformationRejection,
    TransformationResult,
)
from ip.engine.domain.normalization.enums import NormalizationRejectionReason
from ip.engine.ports.outbound.transformer_port import StreamNormalizerPort
from ip.solutions.domains.energy.canonical import (
    EnergyEntityType,
    ServicePointStatus,
)


class ItronServicePointNormalizer(StreamNormalizerPort):
    """Unversioned pure normalizer for Itron Premise / Service Point master records."""

    @property
    def normalizer_id(self) -> str:
        return "energy.itron_service_point"

    @property
    def target_types(self) -> tuple[str, ...]:
        return (EnergyEntityType.MDM_SERVICE_POINT.value,)

    def normalize(
        self, replica: ReplicaSnapshot, context: TransformationContext
    ) -> TransformationResult:
        payload = replica.data
        premise_id = str(payload.get("premise_id") or "").strip()
        if not premise_id:
            return TransformationResult(
                rejections=(
                    TransformationRejection(
                        reason=NormalizationRejectionReason.MISSING_REQUIRED_FIELD,
                        field_path="premise_id",
                        detail="Missing required Itron premise_id.",
                    ),
                )
            )

        serial_number = str(payload.get("serial_number") or "").strip() or None
        customer_ref = str(payload.get("customer_ref") or "").strip() or None
        address = str(payload.get("address") or "").strip() or None
        grid_zone = str(payload.get("grid_zone") or "").strip() or None

        return TransformationResult(
            drafts=(
                CanonicalDraft(
                    canonical_type=EnergyEntityType.MDM_SERVICE_POINT.value,
                    source_id=premise_id,
                    fields={
                        "service_point_external_id": premise_id,
                        "meter_serial_number": serial_number,
                        "customer_external_id": customer_ref,
                        "service_address": address,
                        "grid_region": grid_zone,
                        "status": str(payload.get("status") or ServicePointStatus.ACTIVE.value),
                    },
                    natural_key=serial_number or premise_id,
                ),
            )
        )
