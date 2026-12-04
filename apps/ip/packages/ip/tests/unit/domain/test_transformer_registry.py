"""Unit tests for StreamNormalizerRegistry and GenericSchemaNormalizer."""

from dataclasses import dataclass

from ip.engine.domain.normalization.dtos import (
    ReplicaSnapshot,
    TransformationContext,
    TransformationResult,
)
from ip.engine.domain.normalization.registries import (
    GENERIC_SCHEMA_NORMALIZER_ID,
    GenericSchemaNormalizer,
    StreamNormalizerRegistry,
)


@dataclass(frozen=True)
class DummyNormalizer:
    norm_id: str
    targets: tuple[str, ...] = ("canonical.record_alpha",)

    @property
    def normalizer_id(self) -> str:
        return self.norm_id

    @property
    def target_types(self) -> tuple[str, ...]:
        return self.targets

    def normalize(
        self, replica: ReplicaSnapshot, context: TransformationContext
    ) -> TransformationResult:
        _ = (replica, context)
        return TransformationResult()


def test_stream_normalizer_registry_retrieves_by_id() -> None:
    registry = StreamNormalizerRegistry()
    m1 = DummyNormalizer("synthetic.alpha")
    m2 = DummyNormalizer("synthetic.beta")

    registry.register(m1)
    registry.register(m2)

    assert registry.get("synthetic.alpha") == m1
    assert registry.get("synthetic.beta") == m2
    assert registry.get("nonexistent") is None


def test_stream_normalizer_registry_resolves_app_stream_binding() -> None:
    registry = StreamNormalizerRegistry()
    m_alpha = DummyNormalizer("synthetic.alpha")
    registry.register(m_alpha, app_streams=(("vendor_a", "orders"),))

    assert (
        registry.resolve_for_stream(
            app_id="vendor_a",
            stream_name="orders",
        )
        == m_alpha
    )


def test_stream_normalizer_registry_falls_back_to_generic_normalizer() -> None:
    registry = StreamNormalizerRegistry()
    fallback = registry.resolve_for_stream(
        app_id="unknown_vendor",
        stream_name="custom_records",
        canonical_entity_type="custom.record",
    )
    assert isinstance(fallback, GenericSchemaNormalizer)
    assert fallback.normalizer_id == GENERIC_SCHEMA_NORMALIZER_ID


def test_generic_schema_normalizer_produces_canonical_draft() -> None:
    normalizer = GenericSchemaNormalizer(canonical_type="hub.orders")
    snapshot = ReplicaSnapshot(
        id="rep_1",
        connection_id="conn_1",
        stream="orders",
        record_key="ord_100",
        version=1,
        data={"id": "ord_100", "total": 42.5},
    )
    ctx = TransformationContext(
        connection_id="conn_1",
        stream="orders",
        tenant_id="ten_1",
        trace_id="trc_1",
    )

    res = normalizer.normalize(snapshot, ctx)
    assert len(res.rejections) == 0
    assert len(res.drafts) == 1
    assert res.drafts[0].canonical_type == "hub.orders"
    assert res.drafts[0].source_id == "ord_100"
    assert res.drafts[0].fields["total"] == 42.5


def test_stream_normalizer_registry_lists_unique_normalizers() -> None:
    registry = StreamNormalizerRegistry()
    m1 = DummyNormalizer("synthetic.alpha")
    m2 = DummyNormalizer("synthetic.beta")

    registry.register(m1, app_streams=(("vendor_a", "s1"), ("vendor_a", "s2")))
    registry.register(m2)

    all_normalizers = registry.list_normalizers()
    assert len(all_normalizers) == 2
    assert m1 in all_normalizers
    assert m2 in all_normalizers
