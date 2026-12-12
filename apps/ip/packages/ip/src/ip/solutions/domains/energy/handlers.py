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

from orchestration.domain.handler import HandlerPriority
from seedwork.domain.types import JsonDict, JsonValue

from ip.engine.domain.enums import IpEventType
from ip.engine.domain.stitch.blueprint import (
    BlueprintConfigFieldSpec,
    BlueprintEventRoute,
    BlueprintManifest,
    BlueprintStepSpec,
    BlueprintTriggerMode,
    BlueprintVisibility,
    ConfigFieldType,
    ConnectionSlotSpec,
    ProcessingLane,
    SlotCardinality,
    SlotRole,
)
from ip.engine.ports.outbound.handler_ports import (
    BlobStorage,
    DeliveryResult,
    HandlerPorts,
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
    """Canonical registered handler & Blueprint IDs owned by the Energy vertical."""

    MDM_HES_EXTRACT = "energy.mdm_hes_extract"
    DISPATCH_HES_SLICE = "energy.dispatch_hes_slice"
    DELIVER_GEAR2_BATCH_TO_MDM = "energy.deliver_gear2_batch_to_mdm"
    PUBLISH_INTERVALS_KAFKA = "energy.publish_intervals_kafka"
    HANDLE_OUTAGE_DETECTED = "energy.handle_outage_detected"
    HANDLE_OUTAGE_RESTORED = "energy.handle_outage_restored"
    CHECK_OUTAGE_ESCALATION = "energy.check_outage_escalation"
    SYNC_METER_READING_ERP = "energy.sync_meter_reading_erp"


class EnergyEventType(StrEnum):
    """Canonical event types triggering Energy vertical Blueprints."""

    COMMAND_MDM_HES_EXTRACT = "command.mdm.hes_extract"
    INTERVAL_BATCH_PROCESSED = IpEventType.INTERVAL_BATCH_PROCESSED.value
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
    normalized_records = tuple(
        {**rec, "meter_id": rec.get("meter_id") or rec.get("source_device_id") or ""}
        for rec in records
    )
    return kafka.publish_batch(
        topic=batch.topic,
        partition_key_field="meter_id",
        records=normalized_records,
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


def _resolve_mdm_extract_command(data: JsonDict, ports: HandlerPorts) -> MdmExtractCommandDTO:
    """Builds MdmExtractCommandDTO, deriving hes_targets from Stitch bindings when omitted."""
    enriched: JsonDict = dict(data)
    if not enriched.get("hes_targets"):
        bound_hes = ports.bindings.connections("hes_sources")
        if bound_hes:
            derived_targets: list[JsonValue] = []
            for conn in bound_hes:
                vendor_name = conn.app_id.strip().lower()
                if vendor_name not in {v.value for v in HesVendor}:
                    raise ValueError(
                        f"Bound HES connection '{conn.connection_id}' has app_id '{conn.app_id}', "
                        "which does not map to a supported HES vendor protocol."
                    )
                derived_targets.append({"connection_id": conn.connection_id, "vendor": vendor_name})
            enriched["hes_targets"] = derived_targets
    return MdmExtractCommandDTO.from_dict(enriched)


def _handle_mdm_hes_extract(data: JsonDict, ports: HandlerPorts) -> DeliveryResult:
    cmd = _resolve_mdm_extract_command(data, ports)
    return mdm_hes_extract(cmd, ports.jobs)


def _handle_dispatch_hes_slice(data: JsonDict, ports: HandlerPorts) -> DeliveryResult:
    job = HesSliceJobDTO.from_dict(data)
    hes_http = (
        ports.http_for(job.hes_connection)
        if ports.bindings.authorized_connection_ids()
        else ports.http
    )
    return dispatch_hes_slice(job, hes_http)


def deliver_gear2_batch_to_mdm(
    data: JsonDict,
    ports: HandlerPorts,
) -> DeliveryResult | None:
    """Streams a Gear-2 normalized L3 interval batch from S3 immediately to the bound MDM connection."""
    raw_valid = data.get("valid_canonical_count", data.get("valid_count", 0))
    valid_count = (
        _parse_strict_non_negative_int(raw_valid, field_name="valid_canonical_count")
        if raw_valid is not None
        else 0
    )
    if valid_count <= 0:
        return None

    source_conn_id = str(data.get("connection_id") or "").strip()
    allowed_sources = set(ports.bindings.connection_ids("hes_sources")) | set(
        ports.bindings.connection_ids("pickup_channels")
    )
    if allowed_sources and source_conn_id and source_conn_id not in allowed_sources:
        return None

    mdm_res = ports.bindings.require_connection("mdm")
    if mdm_res.is_err:
        raise ValueError(mdm_res.unwrap_err().message)
    mdm_conn = mdm_res.unwrap()

    raw_uri = data.get("l3_canonical_uri") or data.get("batch_uri")
    batch_uri = raw_uri.strip() if isinstance(raw_uri, str) and raw_uri.strip() else None
    raw_topic = ports.bindings.config.get("mdm_delivery_topic") or data.get("topic")
    topic = (
        raw_topic.strip()
        if isinstance(raw_topic, str) and raw_topic.strip()
        else DEFAULT_MDM_KAFKA_TOPIC
    )
    correlation_id = str(data.get("correlation_id") or data.get("batch_id") or "").strip()
    if not correlation_id:
        raise ValueError(
            "Missing required non-empty 'correlation_id' or 'batch_id' on batch event."
        )

    batch_dto = NormalizedIntervalBatchRefDTO.from_dict(
        {
            **data,
            "correlation_id": correlation_id,
            "source_app": source_conn_id or str(data.get("source_app") or "hes"),
            "batch_uri": batch_uri or "",
            "topic": topic,
            "valid_count": valid_count,
        }
    )
    return publish_intervals_to_kafka(
        batch_dto,
        ports.kafka_for(mdm_conn.connection_id),
        ports.blobs,
    )


def _handle_outage_detected_with_config(data: JsonDict, ports: HandlerPorts) -> DeliveryResult:
    enriched: JsonDict = dict(data)
    if (
        "escalation_delay_hours" not in enriched
        and "escalation_delay_hours" in ports.bindings.config
    ):
        enriched["escalation_delay_hours"] = ports.bindings.config["escalation_delay_hours"]
    return handle_outage_detected(
        OutageDetectedDTO.from_dict(enriched),
        ports.replicas,
        ports.jobs,
        ports.notify,
    )


def _handle_sync_meter_reading_erp(data: JsonDict, ports: HandlerPorts) -> DeliveryResult:
    dest_conn = ports.bindings.get_connection("destination")
    erp_client = ports.http_for(dest_conn.connection_id) if dest_conn is not None else ports.http
    return sync_meter_reading_to_erp(
        MeterReadingErpSyncDTO.from_dict(data),
        ports.replicas,
        erp_client,
    )


ENERGY_BLUEPRINT_MANIFESTS: Mapping[str, BlueprintManifest] = {
    EnergyHandlerId.MDM_HES_EXTRACT.value: BlueprintManifest(
        id=EnergyHandlerId.MDM_HES_EXTRACT.value,
        name="MDM Historical Interval Extract (Multi-HES)",
        description=(
            "Fans out multi-day MDM extraction commands across bound Head-End Systems and "
            "immediately streams normalized Gear-2 interval batches back to the bound MDM."
        ),
        category="Energy & AMI",
        visibility=BlueprintVisibility.PUBLIC,
        processing_lane=ProcessingLane.GEAR_2_BATCH_COLUMNAR,
        trigger_mode=BlueprintTriggerMode.INBOUND_COMMAND,
        event_routes=(
            BlueprintEventRoute(
                canonical_event_type=EnergyEventType.COMMAND_MDM_HES_EXTRACT.value,
                target_handler_id=EnergyHandlerId.MDM_HES_EXTRACT.value,
                idempotency_key_field="correlation_id",
            ),
            BlueprintEventRoute(
                canonical_event_type=EnergyEventType.INTERVAL_BATCH_PROCESSED.value,
                target_handler_id=EnergyHandlerId.DELIVER_GEAR2_BATCH_TO_MDM.value,
                idempotency_key_field="batch_id",
            ),
        ),
        connection_slots=(
            ConnectionSlotSpec(
                key="mdm",
                label="MDM System",
                description="Master Data Management system issuing extraction commands and receiving interval batches.",
                role=SlotRole.BIDIRECTIONAL,
                cardinality=SlotCardinality.SINGLE,
                required=True,
            ),
            ConnectionSlotSpec(
                key="hes_sources",
                label="Head-End Systems (HES)",
                description="One or more HES connections queried for historical meter interval slices.",
                role=SlotRole.SOURCE,
                cardinality=SlotCardinality.MULTIPLE,
                required=True,
            ),
            ConnectionSlotSpec(
                key="pickup_channels",
                label="Interval Pickup Channels",
                description="Optional SFTP or streaming channels delivering asynchronous HES batch files.",
                role=SlotRole.TRANSPORT,
                cardinality=SlotCardinality.MULTIPLE,
                required=False,
            ),
        ),
        supports_mapping_spec=False,
        supports_filter_condition=True,
        config_fields=(
            BlueprintConfigFieldSpec(
                key="mdm_delivery_topic",
                label="MDM Delivery Topic",
                field_type=ConfigFieldType.STRING,
                description="Kafka topic on the bound MDM connection receiving normalized interval batches.",
                required=False,
                default=DEFAULT_MDM_KAFKA_TOPIC,
            ),
            BlueprintConfigFieldSpec(
                key="max_extract_days",
                label="Max Extraction Window (Days)",
                field_type=ConfigFieldType.INTEGER,
                description="Maximum extraction date range allowed per MDM request.",
                required=False,
                default=MAX_EXTRACT_DAYS,
                min_value=1,
                max_value=365,
            ),
        ),
        steps=(
            BlueprintStepSpec(
                step_id="fanout_hes_slices",
                label="Fan-Out Daily HES Slices",
                handler_id=EnergyHandlerId.MDM_HES_EXTRACT.value,
                description="Partitions the requested extraction range into bounded per-HES daily child jobs.",
            ),
            BlueprintStepSpec(
                step_id="dispatch_hes_slice",
                label="Query HES Slice",
                handler_id=EnergyHandlerId.DISPATCH_HES_SLICE.value,
                description="Sends vendor-specific SOAP or REST extraction request to each bound HES.",
            ),
            BlueprintStepSpec(
                step_id="deliver_gear2_batch_to_mdm",
                label="Stream Normalized Batch to MDM",
                handler_id=EnergyHandlerId.DELIVER_GEAR2_BATCH_TO_MDM.value,
                description="Streams each normalized Gear-2 L3 interval batch from S3 directly to the bound MDM.",
            ),
        ),
    ),
    EnergyHandlerId.DISPATCH_HES_SLICE.value: BlueprintManifest(
        id=EnergyHandlerId.DISPATCH_HES_SLICE.value,
        name="Dispatch Single HES Day Slice",
        description=(
            "Internal child handler executing a single vendor-specific HES extraction slice."
        ),
        category="Energy & AMI",
        visibility=BlueprintVisibility.INTERNAL,
        processing_lane=ProcessingLane.GEAR_2_BATCH_COLUMNAR,
        trigger_mode=BlueprintTriggerMode.FIXED_EVENT,
    ),
    EnergyHandlerId.DELIVER_GEAR2_BATCH_TO_MDM.value: BlueprintManifest(
        id=EnergyHandlerId.DELIVER_GEAR2_BATCH_TO_MDM.value,
        name="Deliver Gear-2 Interval Batch to MDM",
        description=(
            "Internal Gear-2 delivery handler streaming a normalized L3 batch from S3 to the bound MDM."
        ),
        category="Energy & AMI",
        visibility=BlueprintVisibility.INTERNAL,
        processing_lane=ProcessingLane.GEAR_2_BATCH_COLUMNAR,
        trigger_mode=BlueprintTriggerMode.GEAR2_BATCH,
    ),
    EnergyHandlerId.PUBLISH_INTERVALS_KAFKA.value: BlueprintManifest(
        id=EnergyHandlerId.PUBLISH_INTERVALS_KAFKA.value,
        name="Publish Normalized Intervals to Kafka",
        description="Internal helper handler publishing a batch reference directly to Kafka.",
        category="Energy & AMI",
        visibility=BlueprintVisibility.INTERNAL,
        processing_lane=ProcessingLane.GEAR_2_BATCH_COLUMNAR,
        trigger_mode=BlueprintTriggerMode.GEAR2_BATCH,
    ),
    EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value: BlueprintManifest(
        id=EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value,
        name="AMI Outage Detection & Escalation",
        description=(
            "Records OPEN outage state, notifies Grid Operations immediately, and schedules a "
            "durable delayed escalation check if power is not restored."
        ),
        category="Energy & AMI",
        visibility=BlueprintVisibility.PUBLIC,
        processing_lane=ProcessingLane.GEAR_1_TRANSACTIONAL,
        trigger_mode=BlueprintTriggerMode.FIXED_EVENT,
        event_routes=(
            BlueprintEventRoute(
                canonical_event_type=EnergyEventType.OUTAGE_DETECTED.value,
                target_handler_id=EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value,
                idempotency_key_field="outage_id",
                concurrency_key_field="meter_serial_number",
            ),
        ),
        supports_mapping_spec=False,
        supports_filter_condition=True,
        config_fields=(
            BlueprintConfigFieldSpec(
                key="escalation_delay_hours",
                label="Escalation Delay (Hours)",
                field_type=ConfigFieldType.INTEGER,
                description="Hours to wait before checking whether an open outage must be escalated.",
                required=False,
                default=DEFAULT_OUTAGE_ESCALATION_HOURS,
                min_value=1,
                max_value=72,
            ),
        ),
        steps=(
            BlueprintStepSpec(
                step_id="handle_outage_detected",
                label="Record Outage & Notify Ops",
                handler_id=EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value,
            ),
            BlueprintStepSpec(
                step_id="check_outage_escalation",
                label="Delayed Escalation Check",
                handler_id=EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value,
            ),
        ),
    ),
    EnergyHandlerId.HANDLE_OUTAGE_RESTORED.value: BlueprintManifest(
        id=EnergyHandlerId.HANDLE_OUTAGE_RESTORED.value,
        name="AMI Outage Restoration Notification",
        description="Persists RESTORED outage state and notifies Grid Operations immediately.",
        category="Energy & AMI",
        visibility=BlueprintVisibility.PUBLIC,
        processing_lane=ProcessingLane.GEAR_1_TRANSACTIONAL,
        trigger_mode=BlueprintTriggerMode.FIXED_EVENT,
        event_routes=(
            BlueprintEventRoute(
                canonical_event_type=EnergyEventType.OUTAGE_RESTORED.value,
                target_handler_id=EnergyHandlerId.HANDLE_OUTAGE_RESTORED.value,
                idempotency_key_field="outage_id",
                concurrency_key_field="meter_serial_number",
            ),
        ),
        supports_mapping_spec=False,
        supports_filter_condition=True,
        steps=(
            BlueprintStepSpec(
                step_id="handle_outage_restored",
                label="Record Restoration & Notify Ops",
                handler_id=EnergyHandlerId.HANDLE_OUTAGE_RESTORED.value,
            ),
        ),
    ),
    EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value: BlueprintManifest(
        id=EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value,
        name="Check Delayed Outage Escalation",
        description="Internal delayed handler verifying whether an outage has been restored.",
        category="Energy & AMI",
        visibility=BlueprintVisibility.INTERNAL,
        processing_lane=ProcessingLane.ORCHESTRATION,
        trigger_mode=BlueprintTriggerMode.FIXED_EVENT,
    ),
    EnergyHandlerId.SYNC_METER_READING_ERP.value: BlueprintManifest(
        id=EnergyHandlerId.SYNC_METER_READING_ERP.value,
        name="Sync AMI Meter Readings to Utility ERP",
        description=(
            "Enriches normalized AMI meter readings with service-point metadata and delivers "
            "them to the bound utility ERP/CIS system."
        ),
        category="Energy & AMI",
        visibility=BlueprintVisibility.PUBLIC,
        processing_lane=ProcessingLane.GEAR_1_TRANSACTIONAL,
        trigger_mode=BlueprintTriggerMode.FIXED_EVENT,
        event_routes=(
            BlueprintEventRoute(
                canonical_event_type=EnergyEventType.MDM_METER_READING.value,
                target_handler_id=EnergyHandlerId.SYNC_METER_READING_ERP.value,
                idempotency_key_field="event_id",
                concurrency_key_field="meter_serial_number",
            ),
        ),
        connection_slots=(
            ConnectionSlotSpec(
                key="destination",
                label="Utility ERP / CIS Connection",
                description="Target utility ERP or CIS system receiving enriched meter readings.",
                role=SlotRole.DESTINATION,
                cardinality=SlotCardinality.SINGLE,
                required=True,
            ),
        ),
        supports_mapping_spec=False,
        supports_filter_condition=True,
        steps=(
            BlueprintStepSpec(
                step_id="sync_meter_reading_erp",
                label="Enrich & Upsert to ERP",
                handler_id=EnergyHandlerId.SYNC_METER_READING_ERP.value,
            ),
        ),
    ),
}


def register_energy_handlers(registry: IpHandlerRegistrarPort) -> None:
    """Register all Energy vertical plain sync handlers and Blueprint manifests."""
    registrations = (
        registry.register(
            EnergyHandlerId.MDM_HES_EXTRACT.value,
            _handle_mdm_hes_extract,
            name=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.MDM_HES_EXTRACT.value].name,
            description=ENERGY_BLUEPRINT_MANIFESTS[
                EnergyHandlerId.MDM_HES_EXTRACT.value
            ].description,
            priority=HandlerPriority.BULK,
            manifest=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.MDM_HES_EXTRACT.value],
        ),
        registry.register(
            EnergyHandlerId.DISPATCH_HES_SLICE.value,
            _handle_dispatch_hes_slice,
            name=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.DISPATCH_HES_SLICE.value].name,
            description=ENERGY_BLUEPRINT_MANIFESTS[
                EnergyHandlerId.DISPATCH_HES_SLICE.value
            ].description,
            priority=HandlerPriority.BULK,
            manifest=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.DISPATCH_HES_SLICE.value],
        ),
        registry.register(
            EnergyHandlerId.DELIVER_GEAR2_BATCH_TO_MDM.value,
            deliver_gear2_batch_to_mdm,
            name=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.DELIVER_GEAR2_BATCH_TO_MDM.value].name,
            description=ENERGY_BLUEPRINT_MANIFESTS[
                EnergyHandlerId.DELIVER_GEAR2_BATCH_TO_MDM.value
            ].description,
            priority=HandlerPriority.BULK,
            manifest=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.DELIVER_GEAR2_BATCH_TO_MDM.value],
        ),
        registry.register(
            EnergyHandlerId.PUBLISH_INTERVALS_KAFKA.value,
            lambda data, p: publish_intervals_to_kafka(
                NormalizedIntervalBatchRefDTO.from_dict(data), p.kafka, p.blobs
            ),
            name=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.PUBLISH_INTERVALS_KAFKA.value].name,
            description=ENERGY_BLUEPRINT_MANIFESTS[
                EnergyHandlerId.PUBLISH_INTERVALS_KAFKA.value
            ].description,
            priority=HandlerPriority.BULK,
            manifest=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.PUBLISH_INTERVALS_KAFKA.value],
        ),
        registry.register(
            EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value,
            _handle_outage_detected_with_config,
            name=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value].name,
            description=ENERGY_BLUEPRINT_MANIFESTS[
                EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value
            ].description,
            priority=HandlerPriority.REALTIME,
            manifest=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value],
        ),
        registry.register(
            EnergyHandlerId.HANDLE_OUTAGE_RESTORED.value,
            lambda data, p: handle_outage_restored(
                OutageRestoredDTO.from_dict(data), p.replicas, p.notify
            ),
            name=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.HANDLE_OUTAGE_RESTORED.value].name,
            description=ENERGY_BLUEPRINT_MANIFESTS[
                EnergyHandlerId.HANDLE_OUTAGE_RESTORED.value
            ].description,
            priority=HandlerPriority.REALTIME,
            manifest=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.HANDLE_OUTAGE_RESTORED.value],
        ),
        registry.register(
            EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value,
            lambda data, p: check_outage_escalation(
                OutageEscalationCheckDTO.from_dict(data), p.replicas, p.notify
            ),
            name=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value].name,
            description=ENERGY_BLUEPRINT_MANIFESTS[
                EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value
            ].description,
            priority=HandlerPriority.REALTIME,
            manifest=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value],
        ),
        registry.register(
            EnergyHandlerId.SYNC_METER_READING_ERP.value,
            _handle_sync_meter_reading_erp,
            name=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.SYNC_METER_READING_ERP.value].name,
            description=ENERGY_BLUEPRINT_MANIFESTS[
                EnergyHandlerId.SYNC_METER_READING_ERP.value
            ].description,
            priority=HandlerPriority.BULK,
            manifest=ENERGY_BLUEPRINT_MANIFESTS[EnergyHandlerId.SYNC_METER_READING_ERP.value],
        ),
    )
    for res in registrations:
        if res.is_err:
            raise ValueError(f"Failed to register Energy handler: {res.unwrap_err().message}")


__all__ = [
    "DEFAULT_MDM_KAFKA_TOPIC",
    "DEFAULT_OUTAGE_ESCALATION_HOURS",
    "ENERGY_BLUEPRINT_MANIFESTS",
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
    "build_hes_extract_request",
    "check_outage_escalation",
    "deliver_gear2_batch_to_mdm",
    "dispatch_hes_slice",
    "handle_outage_detected",
    "handle_outage_restored",
    "mdm_hes_extract",
    "publish_intervals_to_kafka",
    "register_energy_handlers",
    "slice_daily",
    "sync_meter_reading_to_erp",
]
