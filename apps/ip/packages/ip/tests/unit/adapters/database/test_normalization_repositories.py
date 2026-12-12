"""Pure zero-mock Data Mapper unit tests for Layer 3 Normalization SQLAlchemy repositories."""

from __future__ import annotations

from ip.engine.adapters.outbound.database.data_plane.normalization_ledger_repository import (
    SqlAlchemyNormalizationLedgerRepository,
)
from ip.engine.adapters.outbound.database.data_plane.normalization_rejection_repository import (
    SqlAlchemyNormalizationRejectionRepository,
)
from ip.engine.adapters.outbound.database.data_plane.pending_reference_repository import (
    SqlAlchemyPendingReferenceRepository,
)
from ip.engine.domain.normalization.enums import (
    NormalizationOutcome,
    NormalizationRejectionReason,
    PendingReferenceStatus,
)
from ip.engine.domain.normalization.ledger import (
    NormalizationLedgerEntry,
    NormalizationRejectionEntry,
    PendingReferenceEntry,
    ProducedCanonicalRef,
)


def test_normalization_ledger_data_mappers_round_trip_domain_mutations() -> None:
    ref_order = ProducedCanonicalRef(
        canonical_type="commerce.order",
        record_id="ip_ord_01",
        source_id="ord_01",
    )
    ref_line = ProducedCanonicalRef(
        canonical_type="commerce.line",
        record_id="ip_ln_01",
        source_id="ln_01",
    )
    entry = NormalizationLedgerEntry.create(
        tenant_id="ten_01",
        replica_record_id="rep_01",
        replica_version=1,
        normalizer_id="commerce.order_normalizer",
        produced_canonical_refs=(ref_order, ref_line),
        outcome=NormalizationOutcome.NORMALIZED,
        trace_id="trc_01",
        correlation_id="corr_01",
    )

    orm = SqlAlchemyNormalizationLedgerRepository._to_orm_model(entry)
    assert orm.id == entry.id
    assert orm.replica_version == 1
    assert orm.normalizer_id == "commerce.order_normalizer"
    assert orm.outcome == NormalizationOutcome.NORMALIZED.value
    assert orm.produced_canonical_refs == [
        {
            "canonical_type": "commerce.order",
            "record_id": "ip_ord_01",
            "source_id": "ord_01",
        },
        {
            "canonical_type": "commerce.line",
            "record_id": "ip_ln_01",
            "source_id": "ln_01",
        },
    ]

    domain = SqlAlchemyNormalizationLedgerRepository._to_domain_model(orm)
    assert domain.id == entry.id
    assert domain.replica_version == 1
    assert domain.normalizer_id == "commerce.order_normalizer"
    assert domain.outcome == NormalizationOutcome.NORMALIZED
    assert domain.produced_canonical_refs == (ref_order, ref_line)

    updated = NormalizationLedgerEntry.create(
        tenant_id="ten_01",
        replica_record_id="rep_01",
        replica_version=2,
        normalizer_id="commerce.order_normalizer",
        produced_canonical_refs=(ref_order,),
        outcome=NormalizationOutcome.TOMBSTONED,
        trace_id="trc_02",
        correlation_id="corr_02",
    )
    SqlAlchemyNormalizationLedgerRepository._update_record_from_domain(orm, updated)
    assert orm.replica_version == 1
    assert orm.outcome == NormalizationOutcome.TOMBSTONED.value
    assert orm.produced_canonical_refs == [
        {
            "canonical_type": "commerce.order",
            "record_id": "ip_ord_01",
            "source_id": "ord_01",
        }
    ]
    assert orm.trace_id == "trc_01"
    assert orm.correlation_id == "corr_02"


def test_normalization_rejection_data_mappers_round_trip_fields() -> None:
    rejection = NormalizationRejectionEntry.create(
        tenant_id="ten_01",
        replica_record_id="rep_01",
        stream="orders",
        normalizer_id="commerce.order_normalizer",
        reason_code=NormalizationRejectionReason.SCHEMA_VALIDATION_FAILED.value,
        field_path="amount",
        detail="Amount must be numeric",
        trace_id="trc_01",
        correlation_id="corr_01",
    )
    orm_rej = SqlAlchemyNormalizationRejectionRepository._to_orm_model(rejection)
    domain_rej = SqlAlchemyNormalizationRejectionRepository._to_domain_model(orm_rej)
    assert domain_rej.id == rejection.id
    assert domain_rej.normalizer_id == "commerce.order_normalizer"
    assert domain_rej.reason_code == NormalizationRejectionReason.SCHEMA_VALIDATION_FAILED.value
    assert domain_rej.field_path == "amount"
    assert domain_rej.detail == "Amount must be numeric"


def test_pending_reference_data_mappers_roundtrip() -> None:
    entry = PendingReferenceEntry.create(
        tenant_id="ten_01",
        source_connection_id="conn_01",
        target_canonical_type="commerce.customer",
        target_source_id="cust_99",
        referencing_canonical_type="commerce.order",
        referencing_source_id="ord_01",
        referencing_field="customer_id",
        trace_id="trc_01",
    )
    orm = SqlAlchemyPendingReferenceRepository._to_orm_model(entry)
    assert orm.id == entry.id
    assert orm.status == PendingReferenceStatus.PENDING.value

    domain = SqlAlchemyPendingReferenceRepository._to_domain_model(orm)
    assert domain.id == entry.id
    assert domain.target_canonical_type == "commerce.customer"
    assert domain.target_source_id == "cust_99"
    assert domain.referencing_canonical_type == "commerce.order"
    assert domain.referencing_source_id == "ord_01"
    assert domain.referencing_field == "customer_id"
    assert domain.status == PendingReferenceStatus.PENDING
