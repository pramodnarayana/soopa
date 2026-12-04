"""Plain synchronous Python Integration Handlers for the Energy Smart Grid vertical.

Covers:
1. MDM -> Multi-HES Historical Extraction Fan-out (`mdm_hes_extract` -> `dispatch_hes_slice`)
2. HES Normalized Interval Batch -> MDM Kafka Streaming (`publish_intervals_to_kafka`)
3. AMI Outage Restoration & Delayed Escalation (`handle_outage_detected`,
   `handle_outage_restored`, `check_outage_escalation`) — zero sleeping state machines.
4. AMI Meter Reading -> Utility ERP Sync (`sync_meter_reading_to_erp`)
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from identity.domain.identity_context import PLATFORM_TENANT_ID
from orchestration.domain.handler import HandlerPriority
from seedwork.domain.types import JsonDict, JsonValue

from ip.engine.domain.stitch.filter_predicate import (
    ConditionGroup,
    FilterOperator,
    FilterPredicate,
)
from ip.engine.domain.stitch.stitch import Stitch
from ip.engine.ports.outbound.handler_ports import (
    BlobStorage,
    DeliveryResult,
    HttpClient,
    IpHandlerRegistrarPort,
    JobSpawner,
    KafkaProducer,
    NotificationSender,
    ReplicaReader,
)
from ip.sdk import RequestSpec
from ip.solutions.domains.energy.canonical import EnergyEntityType
from ip.solutions.domains.energy.commands import MeterReadingExtractCommand
from ip.solutions.domains.energy.itron.fetch_itron_meter_readings import (
    fetch_itron_meter_readings,
)
from ip.solutions.domains.energy.landis.fetch_landis_meter_readings import (
    fetch_landis_meter_readings,
)
from ip.solutions.domains.energy.siemens.fetch_siemens_meter_readings import (
    fetch_siemens_meter_readings,
)

DEFAULT_MDM_KAFKA_TOPIC = "mdm.meter_readings.inbound"
DEFAULT_OUTAGE_ESCALATION_HOURS = 4
MAX_EXTRACT_DAYS = 90
MAX_FANOUT_SLICES = 500


class HesVendor(StrEnum):
    """Explicit supported Head-End System (HES) vendor protocols (zero substring heuristics)."""

    ITRON = "itron"
    LANDIS = "landis"
    SIEMENS = "siemens"

    @classmethod
    def parse(cls, raw: JsonValue) -> HesVendor:
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("Missing required non-empty string field 'vendor'.")
        normalized = raw.strip().lower()
        try:
            return cls(normalized)
        except ValueError as exc:
            supported = ", ".join(v.value for v in cls)
            raise ValueError(
                f"Unsupported HES vendor '{raw}'. Supported vendors: {supported}."
            ) from exc


HesRequestBuilderFn = Callable[[MeterReadingExtractCommand], RequestSpec]

HES_REQUEST_BUILDERS: Mapping[HesVendor, HesRequestBuilderFn] = {
    HesVendor.ITRON: fetch_itron_meter_readings,
    HesVendor.LANDIS: fetch_landis_meter_readings,
    HesVendor.SIEMENS: fetch_siemens_meter_readings,
}


class EnergyHandlerId(StrEnum):
    """Canonical registered handler IDs owned by the Energy vertical."""

    MDM_HES_EXTRACT = "energy.mdm_hes_extract"
    DISPATCH_HES_SLICE = "energy.dispatch_hes_slice"
    PUBLISH_INTERVALS_KAFKA = "energy.publish_intervals_kafka"
    HANDLE_OUTAGE_DETECTED = "energy.handle_outage_detected"
    HANDLE_OUTAGE_RESTORED = "energy.handle_outage_restored"
    CHECK_OUTAGE_ESCALATION = "energy.check_outage_escalation"
    SYNC_METER_READING_ERP = "energy.sync_meter_reading_erp"


class EnergyEventType(StrEnum):
    """Canonical event types triggering Energy vertical Stitches."""

    COMMAND_MDM_HES_EXTRACT = "command.mdm.hes_extract"
    INTERVALS_NORMALIZED = "energy.intervals.normalized"
    OUTAGE_DETECTED = "energy.outage.detected"
    OUTAGE_RESTORED = "energy.outage.restored"
    MDM_METER_READING = EnergyEntityType.MDM_METER_READING.value


class EnergyNotificationEvent(StrEnum):
    """Stage-1 Notification event types emitted by Energy handlers."""

    OUTAGE_OPENED = "energy.outage.opened"
    OUTAGE_RESTORED = "energy.outage.restored"
    OUTAGE_ESCALATED = "energy.outage.escalated"


class OutageStatus(StrEnum):
    """Replica status values for AMI outage records."""

    OPEN = "OPEN"
    RESTORED = "RESTORED"


def _parse_utc_datetime(raw: JsonValue, *, field_name: str) -> datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"Expected non-empty ISO-8601 datetime string for '{field_name}'.")
    dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _parse_str_tuple(raw: JsonValue) -> tuple[str, ...]:
    if isinstance(raw, str) and raw.strip():
        return (raw.strip(),)
    if isinstance(raw, list):
        return tuple(str(item).strip() for item in raw if str(item).strip())
    return ()


def _require_str(data: JsonDict, key: str) -> str:
    raw = data.get(key)
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"Missing required non-empty string field '{key}'.")
    return raw.strip()


def _parse_strict_positive_int(raw: JsonValue, *, field_name: str) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise TypeError(f"Field '{field_name}' must be a positive integer.")
    if raw <= 0:
        raise ValueError(f"Field '{field_name}' must be greater than 0.")
    return raw


def _parse_strict_non_negative_int(raw: JsonValue, *, field_name: str) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise TypeError(f"Field '{field_name}' must be a non-negative integer.")
    if raw < 0:
        raise ValueError(f"Field '{field_name}' must be non-negative.")
    return raw


def _parse_strict_float(raw: JsonValue, *, field_name: str) -> float:
    if isinstance(raw, bool):
        raise TypeError(f"Field '{field_name}' must be a finite number, not bool.")
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            return float(raw.strip())
        except ValueError as exc:
            raise ValueError(f"Field '{field_name}' must be a valid numeric value.") from exc
    raise ValueError(f"Field '{field_name}' must be a numeric value.")


@dataclass(frozen=True)
class DailySlice:
    """Single atomic UTC day slice [start, end) for HES interval extraction."""

    start: datetime
    end: datetime


def slice_daily(start_time: datetime, end_time: datetime) -> tuple[DailySlice, ...]:
    """Partition [start_time, end_time) into deterministic daily UTC slices."""
    start_utc = (
        start_time.replace(tzinfo=UTC) if start_time.tzinfo is None else start_time.astimezone(UTC)
    )
    end_utc = end_time.replace(tzinfo=UTC) if end_time.tzinfo is None else end_time.astimezone(UTC)
    if end_utc <= start_utc:
        raise ValueError("end_time must be strictly greater than start_time.")
    if (end_utc - start_utc) > timedelta(days=MAX_EXTRACT_DAYS):
        raise ValueError(
            f"Extraction window exceeds maximum allowed range of {MAX_EXTRACT_DAYS} days."
        )

    slices: list[DailySlice] = []
    cursor = start_utc
    while cursor < end_utc:
        next_midnight = (cursor + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        slice_end = min(next_midnight, end_utc)
        slices.append(DailySlice(start=cursor, end=slice_end))
        cursor = slice_end
    return tuple(slices)


@dataclass(frozen=True)
class HesTargetDTO:
    """Explicit target HES connection binding a connection ID to its typed protocol vendor."""

    connection_id: str
    vendor: HesVendor

    @classmethod
    def from_dict(cls, data: JsonDict) -> HesTargetDTO:
        return cls(
            connection_id=_require_str(data, "connection_id"),
            vendor=HesVendor.parse(data.get("vendor")),
        )

    def to_dict(self) -> JsonDict:
        return {
            "connection_id": self.connection_id,
            "vendor": self.vendor.value,
        }


@dataclass(frozen=True)
class MdmExtractCommandDTO:
    """Typed command DTO for an MDM multi-day, multi-HES historical extraction request."""

    correlation_id: str
    hes_targets: tuple[HesTargetDTO, ...]
    start_time: datetime
    end_time: datetime
    meter_ids: tuple[str, ...] = ()
    reading_type: str = "15_MIN_INTERVAL"

    @classmethod
    def from_dict(cls, data: JsonDict) -> MdmExtractCommandDTO:
        raw_targets = data.get("hes_targets")
        if not isinstance(raw_targets, list) or not raw_targets:
            raise ValueError("MdmExtractCommandDTO requires a non-empty 'hes_targets' list.")
        parsed_targets: list[HesTargetDTO] = []
        seen: set[tuple[str, HesVendor]] = set()
        for entry in raw_targets:
            if not isinstance(entry, dict):
                raise TypeError(
                    "Each entry in 'hes_targets' must be an object with 'connection_id' and 'vendor'."
                )
            target = HesTargetDTO.from_dict(entry)
            key = (target.connection_id, target.vendor)
            if key not in seen:
                seen.add(key)
                parsed_targets.append(target)
        return cls(
            correlation_id=_require_str(data, "correlation_id"),
            hes_targets=tuple(parsed_targets),
            start_time=_parse_utc_datetime(
                data.get("start_time") or data.get("start_date"), field_name="start_time"
            ),
            end_time=_parse_utc_datetime(
                data.get("end_time") or data.get("end_date"), field_name="end_time"
            ),
            meter_ids=_parse_str_tuple(data.get("meter_ids") or data.get("meter_serials")),
            reading_type=str(data.get("reading_type") or "15_MIN_INTERVAL"),
        )

    def to_dict(self) -> JsonDict:
        return {
            "correlation_id": self.correlation_id,
            "hes_targets": [t.to_dict() for t in self.hes_targets],
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat(),
            "meter_ids": list(self.meter_ids),
            "reading_type": self.reading_type,
        }


@dataclass(frozen=True)
class HesSliceJobDTO:
    """Typed payload DTO for an isolated single-HES, single-day extraction child job."""

    correlation_id: str
    hes_connection: str
    vendor: HesVendor
    slice_start: datetime
    slice_end: datetime
    meter_ids: tuple[str, ...] = ()
    reading_type: str = "15_MIN_INTERVAL"

    @classmethod
    def from_dict(cls, data: JsonDict) -> HesSliceJobDTO:
        return cls(
            correlation_id=_require_str(data, "correlation_id"),
            hes_connection=_require_str(data, "hes_connection"),
            vendor=HesVendor.parse(data.get("vendor")),
            slice_start=_parse_utc_datetime(data.get("slice_start"), field_name="slice_start"),
            slice_end=_parse_utc_datetime(data.get("slice_end"), field_name="slice_end"),
            meter_ids=_parse_str_tuple(data.get("meter_ids") or data.get("meter_serials")),
            reading_type=str(data.get("reading_type") or "15_MIN_INTERVAL"),
        )

    def to_dict(self) -> JsonDict:
        return {
            "correlation_id": self.correlation_id,
            "hes_connection": self.hes_connection,
            "vendor": self.vendor.value,
            "slice_start": self.slice_start.isoformat(),
            "slice_end": self.slice_end.isoformat(),
            "meter_ids": list(self.meter_ids),
            "reading_type": self.reading_type,
        }


@dataclass(frozen=True)
class NormalizedIntervalBatchRefDTO:
    """Typed payload DTO for a normalized interval batch ready to stream to MDM Kafka."""

    correlation_id: str
    source_app: str
    records: tuple[JsonDict, ...] = ()
    batch_uri: str | None = None
    topic: str = DEFAULT_MDM_KAFKA_TOPIC
    valid_count: int = 0

    @classmethod
    def from_dict(cls, data: JsonDict) -> NormalizedIntervalBatchRefDTO:
        raw_records = data.get("records")
        records: list[JsonDict] = []
        if isinstance(raw_records, list):
            for entry in raw_records:
                if isinstance(entry, dict):
                    records.append(dict(entry))
        raw_uri = data.get("batch_uri")
        batch_uri = raw_uri.strip() if isinstance(raw_uri, str) and raw_uri.strip() else None
        raw_valid = data.get("valid_count")
        valid_count = (
            _parse_strict_non_negative_int(raw_valid, field_name="valid_count")
            if raw_valid is not None
            else len(records)
        )
        raw_topic = data.get("topic")
        topic = (
            raw_topic.strip()
            if isinstance(raw_topic, str) and raw_topic.strip()
            else DEFAULT_MDM_KAFKA_TOPIC
        )
        return cls(
            correlation_id=_require_str(data, "correlation_id"),
            source_app=_require_str(data, "source_app"),
            records=tuple(records),
            batch_uri=batch_uri,
            topic=topic,
            valid_count=valid_count,
        )

    def to_dict(self) -> JsonDict:
        return {
            "correlation_id": self.correlation_id,
            "source_app": self.source_app,
            "records": [dict(r) for r in self.records],
            "batch_uri": self.batch_uri,
            "topic": self.topic,
            "valid_count": self.valid_count,
        }


@dataclass(frozen=True)
class OutageDetectedDTO:
    """Typed payload DTO emitted when an AMI meter reports a power outage."""

    outage_id: str
    meter_serial_number: str
    detected_at: str
    severity: str = "CRITICAL"
    escalation_delay_hours: int = DEFAULT_OUTAGE_ESCALATION_HOURS

    @classmethod
    def from_dict(cls, data: JsonDict) -> OutageDetectedDTO:
        if "escalation_delay_hours" in data and data["escalation_delay_hours"] is not None:
            hours = _parse_strict_positive_int(
                data["escalation_delay_hours"],
                field_name="escalation_delay_hours",
            )
        else:
            hours = DEFAULT_OUTAGE_ESCALATION_HOURS
        return cls(
            outage_id=_require_str(data, "outage_id"),
            meter_serial_number=_require_str(data, "meter_serial_number"),
            detected_at=_require_str(data, "detected_at"),
            severity=str(data.get("severity") or "CRITICAL"),
            escalation_delay_hours=hours,
        )

    def to_dict(self) -> JsonDict:
        return {
            "outage_id": self.outage_id,
            "meter_serial_number": self.meter_serial_number,
            "detected_at": self.detected_at,
            "severity": self.severity,
            "escalation_delay_hours": self.escalation_delay_hours,
        }


@dataclass(frozen=True)
class OutageRestoredDTO:
    """Typed payload DTO emitted when an AMI meter reports power restoration."""

    outage_id: str
    meter_serial_number: str
    restored_at: str

    @classmethod
    def from_dict(cls, data: JsonDict) -> OutageRestoredDTO:
        return cls(
            outage_id=_require_str(data, "outage_id"),
            meter_serial_number=_require_str(data, "meter_serial_number"),
            restored_at=_require_str(data, "restored_at"),
        )

    def to_dict(self) -> JsonDict:
        return {
            "outage_id": self.outage_id,
            "meter_serial_number": self.meter_serial_number,
            "restored_at": self.restored_at,
        }


@dataclass(frozen=True)
class OutageEscalationCheckDTO:
    """Typed payload DTO for the durably delayed outage escalation check job."""

    outage_id: str
    meter_serial_number: str
    detected_at: str
    severity: str = "CRITICAL"
    service_point_id: str | None = None

    @classmethod
    def from_dict(cls, data: JsonDict) -> OutageEscalationCheckDTO:
        raw_sp = data.get("service_point_id")
        sp_id = raw_sp.strip() if isinstance(raw_sp, str) and raw_sp.strip() else None
        return cls(
            outage_id=_require_str(data, "outage_id"),
            meter_serial_number=_require_str(data, "meter_serial_number"),
            detected_at=_require_str(data, "detected_at"),
            severity=str(data.get("severity") or "CRITICAL"),
            service_point_id=sp_id,
        )

    def to_dict(self) -> JsonDict:
        return {
            "outage_id": self.outage_id,
            "meter_serial_number": self.meter_serial_number,
            "detected_at": self.detected_at,
            "severity": self.severity,
            "service_point_id": self.service_point_id,
        }


@dataclass(frozen=True)
class MeterReadingErpSyncDTO:
    """Typed payload DTO for syncing a normalized AMI meter reading to utility ERP/CIS."""

    meter_serial_number: str
    reading_timestamp: str
    kwh_delivered: float
    kwh_received: float = 0.0
    quality_flag: str = "VALIDATED"
    service_point_id: str | None = None

    @classmethod
    def from_dict(cls, data: JsonDict) -> MeterReadingErpSyncDTO:
        raw_deliv = data.get("kwh_delivered")
        if raw_deliv is None:
            raise ValueError("Missing required numeric field 'kwh_delivered'.")
        kwh_delivered = _parse_strict_float(raw_deliv, field_name="kwh_delivered")
        raw_recv = data.get("kwh_received", 0.0)
        kwh_received = (
            _parse_strict_float(raw_recv, field_name="kwh_received")
            if raw_recv is not None
            else 0.0
        )
        raw_sp = data.get("service_point_id")
        sp_id = raw_sp.strip() if isinstance(raw_sp, str) and raw_sp.strip() else None
        return cls(
            meter_serial_number=_require_str(data, "meter_serial_number"),
            reading_timestamp=_require_str(data, "reading_timestamp"),
            kwh_delivered=kwh_delivered,
            kwh_received=kwh_received,
            quality_flag=str(data.get("quality_flag") or "VALIDATED"),
            service_point_id=sp_id,
        )


def build_hes_extract_request(job: HesSliceJobDTO) -> JsonDict:
    """Build vendor-specific SOAP (Itron), REST (Landis+Gyr), or EnergyIP (Siemens) HTTP request."""
    builder = HES_REQUEST_BUILDERS.get(job.vendor)
    if builder is None:
        raise ValueError(f"Unsupported HES vendor '{job.vendor}'.")
    extract_cmd = MeterReadingExtractCommand(
        start_time=job.slice_start.isoformat(),
        end_time=job.slice_end.isoformat(),
        meter_serials=job.meter_ids,
        reading_type=job.reading_type,
    )
    req_spec = builder(extract_cmd)

    body_value: JsonValue
    if isinstance(req_spec.body, bytes):
        body_value = req_spec.body.decode("utf-8")
    else:
        body_value = req_spec.body

    return {
        "connection_id": job.hes_connection,
        "method": req_spec.method,
        "path": req_spec.path,
        "headers": dict(req_spec.headers),
        "params": dict(req_spec.params),
        "body": body_value,
    }


def mdm_hes_extract(cmd: MdmExtractCommandDTO, jobs: JobSpawner) -> DeliveryResult:
    """Fans out a multi-day, multi-HES MDM request into bounded isolated per-HES day slice jobs."""
    slices = slice_daily(cmd.start_time, cmd.end_time)
    unique_targets = list(dict.fromkeys(cmd.hes_targets))
    total_slices = len(unique_targets) * len(slices)
    if total_slices > MAX_FANOUT_SLICES:
        raise ValueError(
            f"Fan-out slice count ({total_slices}) exceeds maximum allowed limit of {MAX_FANOUT_SLICES}."
        )

    spawned = 0
    for target in unique_targets:
        for day in slices:
            jobs.spawn(
                handler_id=EnergyHandlerId.DISPATCH_HES_SLICE.value,
                connection_id=target.connection_id,
                concurrency_key=f"hes:{target.connection_id}",
                payload=HesSliceJobDTO(
                    correlation_id=cmd.correlation_id,
                    hes_connection=target.connection_id,
                    vendor=target.vendor,
                    slice_start=day.start,
                    slice_end=day.end,
                    meter_ids=cmd.meter_ids,
                    reading_type=cmd.reading_type,
                ).to_dict(),
                idempotency_key=(
                    f"{cmd.correlation_id}:{target.connection_id}:"
                    f"{day.start.isoformat()}:{day.end.isoformat()}"
                ),
            )
            spawned += 1
    return DeliveryResult(
        metadata={
            "spawned_slices": spawned,
            "correlation_id": cmd.correlation_id,
        }
    )


def dispatch_hes_slice(job: HesSliceJobDTO, hes: HttpClient) -> DeliveryResult:
    """Builds vendor-specific SOAP (Itron), REST (Landis+Gyr), or EnergyIP (Siemens) request and sends."""
    return hes.send(build_hes_extract_request(job))


def _load_batch_records(
    batch: NormalizedIntervalBatchRefDTO,
    blobs: BlobStorage | None,
) -> tuple[JsonDict, ...]:
    if batch.batch_uri:
        if blobs is None:
            raise ValueError("BlobStorage is required to hydrate 'batch_uri' interval batches.")
        raw_bytes = blobs.get_bytes(batch.batch_uri)
        try:
            decoded = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(
                f"Interval batch at '{batch.batch_uri}' is not valid UTF-8 JSON: {exc}"
            ) from exc
        if not isinstance(decoded, list):
            raise ValueError(
                f"Interval batch at '{batch.batch_uri}' must be a JSON array of records."
            )
        return tuple(dict(item) for item in decoded if isinstance(item, dict))
    return batch.records


def publish_intervals_to_kafka(
    batch: NormalizedIntervalBatchRefDTO,
    kafka: KafkaProducer,
    blobs: BlobStorage | None = None,
) -> DeliveryResult | None:
    """Streams normalized intervals to MDM Kafka topic (claim-check aware; skips empty batches)."""
    records = _load_batch_records(batch, blobs)
    if not records:
        return None
    return kafka.publish_batch(
        topic=batch.topic,
        partition_key_field="meter_id",
        records=records,
        headers={
            "correlation_id": batch.correlation_id,
            "source_hes": batch.source_app,
        },
    )


def handle_outage_detected(
    event: OutageDetectedDTO,
    replicas: ReplicaReader,
    jobs: JobSpawner,
    notify: NotificationSender,
) -> DeliveryResult:
    """Records OPEN outage state, enriches with service-point replica, notifies ops, and schedules escalation."""
    service_point = replicas.get(stream="service_points", external_id=event.meter_serial_number)
    sp_id: str | None = None
    if service_point is not None:
        raw_sp = service_point.get("service_point_id") or service_point.get("id")
        if isinstance(raw_sp, str) and raw_sp.strip():
            sp_id = raw_sp.strip()

    replicas.upsert(
        stream="outages",
        external_id=event.outage_id,
        data={
            "outage_id": event.outage_id,
            "meter_serial_number": event.meter_serial_number,
            "service_point_id": sp_id,
            "detected_at": event.detected_at,
            "severity": event.severity,
            "status": OutageStatus.OPEN.value,
        },
    )

    notify.emit(
        event_type=EnergyNotificationEvent.OUTAGE_OPENED.value,
        payload={
            "outage_id": event.outage_id,
            "meter_serial_number": event.meter_serial_number,
            "service_point_id": sp_id,
            "detected_at": event.detected_at,
            "severity": event.severity,
        },
    )

    escalation_job_id = jobs.schedule_delayed(
        handler_id=EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value,
        payload=OutageEscalationCheckDTO(
            outage_id=event.outage_id,
            meter_serial_number=event.meter_serial_number,
            detected_at=event.detected_at,
            severity=event.severity,
            service_point_id=sp_id,
        ).to_dict(),
        delay=timedelta(hours=event.escalation_delay_hours),
        idempotency_key=f"outage_escalation:{event.outage_id}",
    )
    return DeliveryResult(
        metadata={
            "outage_id": event.outage_id,
            "escalation_job_id": escalation_job_id,
            "meter_serial_number": event.meter_serial_number,
        }
    )


def handle_outage_restored(
    event: OutageRestoredDTO,
    replicas: ReplicaReader,
    notify: NotificationSender,
) -> DeliveryResult:
    """Persists authoritative RESTORED state and emits Grid Ops restoration notification."""
    replicas.upsert(
        stream="outages",
        external_id=event.outage_id,
        data={
            "outage_id": event.outage_id,
            "meter_serial_number": event.meter_serial_number,
            "restored_at": event.restored_at,
            "status": OutageStatus.RESTORED.value,
        },
    )
    notify.emit(
        event_type=EnergyNotificationEvent.OUTAGE_RESTORED.value,
        payload=event.to_dict(),
    )
    return DeliveryResult(
        metadata={
            "outage_id": event.outage_id,
            "meter_serial_number": event.meter_serial_number,
            "status": OutageStatus.RESTORED.value,
        }
    )


def check_outage_escalation(
    cmd: OutageEscalationCheckDTO,
    replicas: ReplicaReader,
    notify: NotificationSender,
) -> DeliveryResult | None:
    """Runs after the configured delay; skips if already restored, otherwise escalates to Grid Ops."""
    outage_replica = replicas.get(stream="outages", external_id=cmd.outage_id)
    if outage_replica is not None:
        raw_status = str(outage_replica.get("status") or "").strip().upper()
        if raw_status == OutageStatus.RESTORED.value:
            return None

    notify.emit(
        event_type=EnergyNotificationEvent.OUTAGE_ESCALATED.value,
        payload=cmd.to_dict(),
    )
    return DeliveryResult(
        metadata={
            "outage_id": cmd.outage_id,
            "meter_serial_number": cmd.meter_serial_number,
            "escalated": True,
        }
    )


def sync_meter_reading_to_erp(
    reading: MeterReadingErpSyncDTO,
    replicas: ReplicaReader,
    erp: HttpClient,
) -> DeliveryResult:
    """Enriches normalized meter reading with service-point replica and upserts to utility ERP/CIS."""
    sp_id = reading.service_point_id
    if sp_id is None:
        sp_replica = replicas.get(stream="service_points", external_id=reading.meter_serial_number)
        if sp_replica is not None:
            raw_sp = sp_replica.get("service_point_id") or sp_replica.get("id")
            if isinstance(raw_sp, str) and raw_sp.strip():
                sp_id = raw_sp.strip()

    return erp.upsert(
        "/meter-readings",
        {
            "meter_serial_number": reading.meter_serial_number,
            "service_point_id": sp_id,
            "reading_timestamp": reading.reading_timestamp,
            "kwh_delivered": reading.kwh_delivered,
            "kwh_received": reading.kwh_received,
            "quality_flag": reading.quality_flag,
        },
    )


def register_energy_handlers(registry: IpHandlerRegistrarPort) -> None:
    """Register all Energy vertical plain sync handlers via abstract IpHandlerRegistrarPort."""
    registrations = (
        registry.register(
            EnergyHandlerId.MDM_HES_EXTRACT.value,
            lambda data, p: mdm_hes_extract(MdmExtractCommandDTO.from_dict(data), p.jobs),
            name="MDM Historical Extract Fan-Out",
            description=(
                "Slices multi-day MDM extraction requests into isolated per-HES daily child jobs."
            ),
            priority=HandlerPriority.BULK,
        ),
        registry.register(
            EnergyHandlerId.DISPATCH_HES_SLICE.value,
            lambda data, p: dispatch_hes_slice(HesSliceJobDTO.from_dict(data), p.http),
            name="Dispatch Single HES Day Slice",
            description=(
                "Builds vendor-specific SOAP/REST extract request for Itron, Landis+Gyr, or Siemens HES."
            ),
            priority=HandlerPriority.BULK,
        ),
        registry.register(
            EnergyHandlerId.PUBLISH_INTERVALS_KAFKA.value,
            lambda data, p: publish_intervals_to_kafka(
                NormalizedIntervalBatchRefDTO.from_dict(data), p.kafka, p.blobs
            ),
            name="Publish Normalized Intervals to MDM Kafka",
            description=(
                "Streams normalized interval batches directly to MDM Kafka partitioned by meter_id."
            ),
            priority=HandlerPriority.BULK,
        ),
        registry.register(
            EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value,
            lambda data, p: handle_outage_detected(
                OutageDetectedDTO.from_dict(data), p.replicas, p.jobs, p.notify
            ),
            name="Handle AMI Outage Detected",
            description=(
                "Records outage state, notifies Grid Ops, and schedules durable delayed escalation."
            ),
            priority=HandlerPriority.REALTIME,
        ),
        registry.register(
            EnergyHandlerId.HANDLE_OUTAGE_RESTORED.value,
            lambda data, p: handle_outage_restored(
                OutageRestoredDTO.from_dict(data), p.replicas, p.notify
            ),
            name="Handle AMI Outage Restored",
            description="Persists RESTORED outage state and notifies Grid Ops immediately.",
            priority=HandlerPriority.REALTIME,
        ),
        registry.register(
            EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value,
            lambda data, p: check_outage_escalation(
                OutageEscalationCheckDTO.from_dict(data), p.replicas, p.notify
            ),
            name="Check Delayed Outage Escalation",
            description=(
                "Checks outage replica after delay; skips if restored or emits escalation alert."
            ),
            priority=HandlerPriority.REALTIME,
        ),
        registry.register(
            EnergyHandlerId.SYNC_METER_READING_ERP.value,
            lambda data, p: sync_meter_reading_to_erp(
                MeterReadingErpSyncDTO.from_dict(data), p.replicas, p.http
            ),
            name="Sync AMI Meter Reading to ERP",
            description="Synchronizes normalized AMI interval meter readings to downstream utility ERP/CIS.",
            priority=HandlerPriority.BULK,
        ),
    )
    for res in registrations:
        if res.is_err:
            raise ValueError(f"Failed to register Energy handler: {res.unwrap_err().message}")


def build_energy_stitches() -> tuple[Stitch, ...]:
    """Return declarative Hub-and-Spoke platform-shared Stitches for the Energy vertical."""
    return (
        Stitch(
            id="ip_stch_energy_mdm_hes_extract",
            tenant_id=PLATFORM_TENANT_ID,
            canonical_event_type=EnergyEventType.COMMAND_MDM_HES_EXTRACT.value,
            target_workflow_id=EnergyHandlerId.MDM_HES_EXTRACT.value,
            name="MDM Extract -> Multi-HES",
            description=(
                "Fans out multi-day MDM historical extraction requests into isolated per-HES daily slice jobs."
            ),
            idempotency_key_field="correlation_id",
            is_active=False,
        ),
        Stitch(
            id="ip_stch_energy_intervals_to_kafka",
            tenant_id=PLATFORM_TENANT_ID,
            canonical_event_type=EnergyEventType.INTERVALS_NORMALIZED.value,
            target_workflow_id=EnergyHandlerId.PUBLISH_INTERVALS_KAFKA.value,
            name="HES Intervals -> MDM Kafka",
            description=(
                "Streams normalized AMI interval batches directly to MDM Kafka when valid_count > 0."
            ),
            condition=ConditionGroup(
                all=(
                    FilterPredicate(
                        field="valid_count",
                        op=FilterOperator.GT,
                        value=0,
                    ),
                )
            ),
            idempotency_key_field="correlation_id",
            is_active=False,
        ),
        Stitch(
            id="ip_stch_energy_outage_detected",
            tenant_id=PLATFORM_TENANT_ID,
            canonical_event_type=EnergyEventType.OUTAGE_DETECTED.value,
            target_workflow_id=EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value,
            name="Outage Detected -> Escalation Timer",
            description=(
                "Alerts Grid Ops on meter outage detection and schedules a durable 4h escalation check."
            ),
            idempotency_key_field="outage_id",
            concurrency_key_field="meter_serial_number",
            is_active=False,
        ),
        Stitch(
            id="ip_stch_energy_outage_restored",
            tenant_id=PLATFORM_TENANT_ID,
            canonical_event_type=EnergyEventType.OUTAGE_RESTORED.value,
            target_workflow_id=EnergyHandlerId.HANDLE_OUTAGE_RESTORED.value,
            name="Outage Restored -> Grid Ops",
            description="Persists RESTORED outage state and notifies Grid Ops immediately.",
            idempotency_key_field="outage_id",
            concurrency_key_field="meter_serial_number",
            is_active=False,
        ),
        Stitch(
            id="ip_stch_energy_reading_erp_sync",
            tenant_id=PLATFORM_TENANT_ID,
            canonical_event_type=EnergyEventType.MDM_METER_READING.value,
            target_workflow_id=EnergyHandlerId.SYNC_METER_READING_ERP.value,
            name="AMI Energy Meter Reading ERP Sync",
            description=(
                "Synchronizes normalized AMI interval meter readings to downstream utility ERP/CIS."
            ),
            idempotency_key_field="event_id",
            concurrency_key_field="meter_serial_number",
            is_active=False,
        ),
    )


__all__ = [
    "DEFAULT_MDM_KAFKA_TOPIC",
    "DEFAULT_OUTAGE_ESCALATION_HOURS",
    "HES_REQUEST_BUILDERS",
    "MAX_EXTRACT_DAYS",
    "MAX_FANOUT_SLICES",
    "DailySlice",
    "EnergyEventType",
    "EnergyHandlerId",
    "EnergyNotificationEvent",
    "HesRequestBuilderFn",
    "HesSliceJobDTO",
    "HesTargetDTO",
    "HesVendor",
    "MdmExtractCommandDTO",
    "MeterReadingErpSyncDTO",
    "NormalizedIntervalBatchRefDTO",
    "OutageDetectedDTO",
    "OutageEscalationCheckDTO",
    "OutageRestoredDTO",
    "OutageStatus",
    "build_energy_stitches",
    "build_hes_extract_request",
    "check_outage_escalation",
    "dispatch_hes_slice",
    "handle_outage_detected",
    "handle_outage_restored",
    "mdm_hes_extract",
    "publish_intervals_to_kafka",
    "register_energy_handlers",
    "slice_daily",
    "sync_meter_reading_to_erp",
]
