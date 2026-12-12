"""Unit tests for L3 normalization domain models and value objects."""

from dataclasses import dataclass

from ip.engine.domain.normalization.dtos import (
    CanonicalDraft,
    CanonicalEntityDefinition,
    ReplicaSnapshot,
    SourceReference,
    TransformationContext,
    TransformationResult,
)
from ip.engine.domain.normalization.enums import (
    CanonicalAction,
    NormalizationOutcome,
    NormalizationRejectionReason,
    PendingReferenceStatus,
    RuleSeverity,
)
from ip.engine.domain.normalization.events import CanonicalRecordChangedEvent
from ip.engine.domain.normalization.ledger import (
    NormalizationLedgerEntry,
    NormalizationRejectionEntry,
    PendingReferenceEntry,
    ProducedCanonicalRef,
)
from ip.engine.domain.trace.enums import IpTraceEventType
from seedwork.domain.types import JsonDict


@dataclass(frozen=True)
class MockQualityRule:
    rule_code: str
    severity_level: RuleSeverity
    required_field: str

    @property
    def code(self) -> str:
        return self.rule_code

    @property
    def severity(self) -> RuleSeverity:
        return self.severity_level

    def evaluate(self, fields: JsonDict) -> str | None:
        if self.required_field not in fields or fields[self.required_field] is None:
            return f"Missing required field: {self.required_field}"
        return None


def test_canonical_draft_creation() -> None:
    ref = SourceReference(
        field_name="parent_entity_id",
        target_canonical_type="canonical.parent_entity",
        target_source_id="parent_100",
    )
    draft = CanonicalDraft(
        canonical_type="canonical.record_alpha",
        source_id="rec_123",
        fields={"metric_value": 42.5, "record_id": "REC-1"},
        references=(ref,),
        extensions={"raw_flag": "A"},
    )
    assert draft.canonical_type == "canonical.record_alpha"
    assert draft.source_id == "rec_123"
    assert draft.fields["metric_value"] == 42.5
    assert len(draft.references) == 1
    assert draft.references[0].target_source_id == "parent_100"
    assert draft.extensions["raw_flag"] == "A"


def test_transformation_result_empty_defaults() -> None:
    res = TransformationResult()
    assert res.drafts == ()
    assert res.rejections == ()


def test_transformation_context_properties() -> None:
    ctx = TransformationContext(
        connection_id="conn_1",
        stream="records_alpha",
        tenant_id="tenant_a",
        trace_id="trc_1",
        correlation_id="corr_1",
    )
    assert ctx.connection_id == "conn_1"
    assert ctx.stream == "records_alpha"
    assert ctx.tenant_id == "tenant_a"
    assert ctx.trace_id == "trc_1"
    assert ctx.correlation_id == "corr_1"


def test_replica_snapshot_properties() -> None:
    snapshot = ReplicaSnapshot(
        id="rep_1",
        connection_id="conn_1",
        stream="devices",
        record_key="key_123",
        version=3,
        data={"serial": "SN-999"},
        is_deleted=False,
    )
    assert snapshot.id == "rep_1"
    assert snapshot.version == 3
    assert not snapshot.is_deleted
    assert snapshot.data["serial"] == "SN-999"


def test_quality_rule_evaluation() -> None:
    rule_reject = MockQualityRule(
        rule_code="QR_RECORD_ID",
        severity_level=RuleSeverity.REJECT,
        required_field="record_id",
    )
    rule_flag = MockQualityRule(
        rule_code="QR_METRIC",
        severity_level=RuleSeverity.FLAG,
        required_field="metric_value",
    )

    entity_def = CanonicalEntityDefinition(
        canonical_type="canonical.record_alpha",
        schema_version=1,
        quality_rules=(rule_reject, rule_flag),
    )

    assert entity_def.canonical_type == "canonical.record_alpha"
    assert len(entity_def.quality_rules) == 2

    assert rule_reject.evaluate({}) == "Missing required field: record_id"
    assert rule_reject.evaluate({"record_id": "REC-1"}) is None


def test_normalization_ledger_entry_factory() -> None:
    ref = ProducedCanonicalRef(
        canonical_type="canonical.record_alpha",
        record_id="ip_rec_1",
        source_id="rec_1",
    )
    entry = NormalizationLedgerEntry.create(
        tenant_id="tenant_123",
        replica_record_id="rep_999",
        replica_version=2,
        normalizer_id="synthetic.record_alpha",
        produced_canonical_refs=(ref,),
        outcome=NormalizationOutcome.NORMALIZED,
        trace_id="trc_abc",
        correlation_id="corr_xyz",
    )
    assert entry.id.startswith("ip_nlg_")
    assert entry.replica_record_id == "rep_999"
    assert entry.replica_version == 2
    assert entry.normalizer_id == "synthetic.record_alpha"
    assert entry.produced_canonical_refs == (ref,)
    assert entry.outcome == NormalizationOutcome.NORMALIZED
    assert entry.trace_id == "trc_abc"


def test_normalization_rejection_entry_factory() -> None:
    rej = NormalizationRejectionEntry.create(
        tenant_id="tenant_123",
        replica_record_id="rep_999",
        stream="records_alpha",
        normalizer_id="synthetic.record_alpha",
        reason_code=NormalizationRejectionReason.MISSING_REQUIRED_FIELD.value,
        detail="Payload missing timestamp",
        trace_id="trc_abc",
        field_path="recorded_at",
    )
    assert rej.id.startswith("ip_nrj_")
    assert rej.reason_code == NormalizationRejectionReason.MISSING_REQUIRED_FIELD.value
    assert rej.field_path == "recorded_at"
    assert rej.detail == "Payload missing timestamp"


def test_pending_reference_entry_factory() -> None:
    pending = PendingReferenceEntry.create(
        tenant_id="tenant_123",
        source_connection_id="conn_1",
        target_canonical_type="canonical.parent_entity",
        target_source_id="parent_100",
        referencing_canonical_type="canonical.record_alpha",
        referencing_source_id="rec_1",
        referencing_field="parent_entity_id",
        trace_id="trc_abc",
    )
    assert pending.id.startswith("ip_pref_")
    assert pending.status == PendingReferenceStatus.PENDING
    assert pending.target_canonical_type == "canonical.parent_entity"
    assert pending.resolved_at is None


def test_normalization_ledger_entry_traced_aggregate_transitions() -> None:
    ledger = NormalizationLedgerEntry.begin(
        tenant_id="tenant_1",
        replica_record_id="rep_10",
        replica_version=3,
        normalizer_id="synthetic.record_alpha",
        trace_id="trc_norm",
        correlation_id="corr_norm",
    )
    ledger.record_pending_reference(
        field_name="parent_entity_id",
        target_canonical_type="canonical.parent_entity",
        target_source_id="parent_999",
    )
    ledger.record_canonical_upsert(
        connection_id="conn_1",
        canonical_type="canonical.record_alpha",
        record_id="ip_rec_10",
        source_id="rec_10",
        changed_fields=("metric_value", "record_serial"),
    )
    ledger.record_unseen_draft_tombstone(
        connection_id="conn_1",
        canonical_type="canonical.record_alpha",
        source_id="rec_old",
    )
    ledger.record_resolved_reference(
        field_name="parent_entity_id",
        referencing_canonical_type="canonical.record_alpha",
        referencing_source_id="rec_early",
        target_id="canon_parent_999",
    )
    outcome = ledger.complete_normalization(rejections_count=0)

    assert outcome == NormalizationOutcome.NORMALIZED
    assert ledger.outcome == NormalizationOutcome.NORMALIZED
    assert ledger.produced_canonical_refs == (
        ProducedCanonicalRef(
            canonical_type="canonical.record_alpha",
            record_id="ip_rec_10",
            source_id="rec_10",
        ),
    )

    domain_events = [e for e in ledger.domain_events if isinstance(e, CanonicalRecordChangedEvent)]
    assert len(domain_events) == 2
    assert domain_events[0].action == CanonicalAction.UPSERT.value
    assert domain_events[0].source_id == "rec_10"
    assert domain_events[1].action == CanonicalAction.TOMBSTONE.value
    assert domain_events[1].source_id == "rec_old"

    trace_types = [t.event_type for t in ledger.trace_events]
    assert trace_types == [
        IpTraceEventType.REFERENCE_PENDING.value,
        IpTraceEventType.TOMBSTONED.value,
        IpTraceEventType.REFERENCE_RESOLVED.value,
        IpTraceEventType.NORMALIZED.value,
    ]


def test_normalization_ledger_entry_reject_execution_transition() -> None:
    rejected = NormalizationLedgerEntry.reject_execution(
        tenant_id="tenant_1",
        replica_record_id="rep_10",
        replica_version=1,
        normalizer_id="synthetic.record_alpha",
        reason_code=NormalizationRejectionReason.NORMALIZER_ERROR.value,
        detail="Invalid payload",
        summary_message="Normalizer execution failed: Invalid payload",
        trace_id="trc_rej",
    )
    assert rejected.outcome == NormalizationOutcome.REJECTED
    assert rejected.produced_canonical_refs == ()
    assert len(rejected.trace_events) == 1
    assert rejected.trace_events[0].event_type == IpTraceEventType.NORMALIZATION_REJECTED.value


def test_normalization_ledger_entry_tombstone_transition() -> None:
    tombstoned = NormalizationLedgerEntry.begin(
        tenant_id="tenant_1",
        replica_record_id="rep_11",
        replica_version=2,
        normalizer_id="synthetic.record_alpha",
        trace_id="trc_tomb",
    )
    tombstoned.record_canonical_tombstone(
        connection_id="conn_1",
        canonical_type="canonical.record_alpha",
        source_id="rec_11",
    )
    tombstoned.complete_tombstone(tombstoned_count=1)
    assert tombstoned.outcome == NormalizationOutcome.TOMBSTONED
    assert len(tombstoned.domain_events) == 1
    assert len(tombstoned.trace_events) == 1
    assert tombstoned.trace_events[0].event_type == IpTraceEventType.TOMBSTONED.value
