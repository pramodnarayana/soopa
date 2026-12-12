"""First-class domain and operational error value objects for the Integration Platform.

Strictly adheres to the First-Class Error Handling standard:
- Known domain and operational errors are represented as strongly-typed, immutable
  value objects (`IpError` subclasses) and returned via `Result[T, IpError]` or
  structured boundary DTOs.
- Exceptions are NEVER raised for known domain or operational outcomes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict

from ip.engine.domain.dispatch.enums import FailureDisposition


class IpErrorCode(StrEnum):
    """Strongly-typed error codes for all known Integration Platform outcomes."""

    CONNECTION_NOT_FOUND = "CONNECTION_NOT_FOUND"
    CONNECTION_ENTITY_NOT_FOUND = "CONNECTION_ENTITY_NOT_FOUND"
    CONNECTION_ENTITY_DISABLED = "CONNECTION_ENTITY_DISABLED"
    CONNECTION_DEACTIVATED = "CONNECTION_DEACTIVATED"
    CONNECTION_PENDING_AUTH = "CONNECTION_PENDING_AUTH"
    DUPLICATE_FINGERPRINT = "DUPLICATE_FINGERPRINT"
    INVALID_CONNECTION_STATE = "INVALID_CONNECTION_STATE"
    INVALID_CONFIG = "INVALID_CONFIG"
    INVALID_CONFIGURATION = "INVALID_CONFIGURATION"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    INVALID_ENDPOINT = "INVALID_ENDPOINT"
    ENDPOINT_SECURITY_VIOLATION = "ENDPOINT_SECURITY_VIOLATION"
    CONNECTOR_NOT_FOUND = "CONNECTOR_NOT_FOUND"
    STREAM_NOT_FOUND = "STREAM_NOT_FOUND"
    UNAUTHORIZED = "UNAUTHORIZED"
    HTTP_ERROR = "HTTP_ERROR"
    REMOTE_ERROR = "REMOTE_ERROR"
    NETWORK_ERROR = "NETWORK_ERROR"
    SFTP_CONNECTION_FAILED = "SFTP_CONNECTION_FAILED"
    KAFKA_CONNECTION_FAILED = "KAFKA_CONNECTION_FAILED"
    CATALOG_DISCOVERY_FAILED = "CATALOG_DISCOVERY_FAILED"
    MANIFEST_PARSE_ERROR = "MANIFEST_PARSE_ERROR"
    UNSUPPORTED_WRITE_OPERATION = "UNSUPPORTED_WRITE_OPERATION"
    WRITE_ACTION_NOT_CONFIGURED = "WRITE_ACTION_NOT_CONFIGURED"
    PAYLOAD_NOT_FOUND = "PAYLOAD_NOT_FOUND"
    TENANT_SHARD_NOT_FOUND = "TENANT_SHARD_NOT_FOUND"
    WEBHOOK_ENDPOINT_NOT_FOUND = "WEBHOOK_ENDPOINT_NOT_FOUND"
    WEBHOOK_ENDPOINT_DEACTIVATED = "WEBHOOK_ENDPOINT_DEACTIVATED"
    UNMAPPED_EVENT_ROUTE = "UNMAPPED_EVENT_ROUTE"
    WEBHOOK_VERIFICATION_FAILED = "WEBHOOK_VERIFICATION_FAILED"
    DUPLICATE_WEBHOOK_ENDPOINT_SLUG = "DUPLICATE_WEBHOOK_ENDPOINT_SLUG"
    ACTIVE_SYNC_RUN_EXISTS = "ACTIVE_SYNC_RUN_EXISTS"
    SYNC_RUN_NOT_FOUND = "SYNC_RUN_NOT_FOUND"
    INVALID_SYNC_RUN_STATE = "INVALID_SYNC_RUN_STATE"
    INBOUND_VERIFICATION_FAILED = "INBOUND_VERIFICATION_FAILED"
    INBOUND_PAYLOAD_DECODE_FAILED = "INBOUND_PAYLOAD_DECODE_FAILED"
    DUPLICATE_EXTERNAL_EVENT = "DUPLICATE_EXTERNAL_EVENT"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"
    NORMALIZER_NOT_REGISTERED = "NORMALIZER_NOT_REGISTERED"
    MAPPING_PROJECTION_FAILED = "MAPPING_PROJECTION_FAILED"
    GEM_CROSSWALK_CONFLICT = "GEM_CROSSWALK_CONFLICT"
    GEM_ENTRY_NOT_FOUND = "GEM_ENTRY_NOT_FOUND"
    RECORD_NOT_FOUND = "RECORD_NOT_FOUND"
    REPLICA_RECORD_NOT_FOUND = "REPLICA_RECORD_NOT_FOUND"
    NORMALIZATION_FAILED = "NORMALIZATION_FAILED"
    STITCH_NOT_FOUND = "STITCH_NOT_FOUND"
    BLUEPRINT_NOT_FOUND = "BLUEPRINT_NOT_FOUND"
    BLUEPRINT_INTERNAL_NOT_SELECTABLE = "BLUEPRINT_INTERNAL_NOT_SELECTABLE"
    BLUEPRINT_IMMUTABLE = "BLUEPRINT_IMMUTABLE"
    INVALID_STITCH_BINDINGS = "INVALID_STITCH_BINDINGS"
    INVALID_STITCH_CONFIG = "INVALID_STITCH_CONFIG"
    MAPPING_SPEC_NOT_SUPPORTED = "MAPPING_SPEC_NOT_SUPPORTED"
    SOURCE_ENTITY_NOT_FOUND = "SOURCE_ENTITY_NOT_FOUND"
    CONNECTION_IN_USE = "CONNECTION_IN_USE"
    MAPPING_SPEC_NOT_FOUND = "MAPPING_SPEC_NOT_FOUND"
    MAPPING_SPEC_IN_USE = "MAPPING_SPEC_IN_USE"
    MAPPING_SPEC_CONFLICT = "MAPPING_SPEC_CONFLICT"
    CONNECTION_POLICY_NOT_FOUND = "CONNECTION_POLICY_NOT_FOUND"
    STITCH_RUN_NOT_FOUND = "STITCH_RUN_NOT_FOUND"
    TRACE_NOT_FOUND = "TRACE_NOT_FOUND"
    REPLAY_STAGE_NOT_AVAILABLE = "REPLAY_STAGE_NOT_AVAILABLE"
    INVALID_REPLAY_PAYLOAD = "INVALID_REPLAY_PAYLOAD"
    INTERVAL_BATCH_NOT_FOUND = "INTERVAL_BATCH_NOT_FOUND"
    INTERVAL_RECONCILIATION_IMBALANCE = "INTERVAL_RECONCILIATION_IMBALANCE"
    INTERVAL_MALFORMED_BATCH = "INTERVAL_MALFORMED_BATCH"
    INTERVAL_ROLLUP_QUERY_FAILED = "INTERVAL_ROLLUP_QUERY_FAILED"
    CODEC_ERROR = "CODEC_ERROR"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    EXTERNAL_API_ERROR = "EXTERNAL_API_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


@dataclass(frozen=True, kw_only=True)
class IpError:
    """Base value object for all known Integration Platform errors (NOT an Exception)."""

    code: IpErrorCode
    message: str
    disposition: FailureDisposition = FailureDisposition.FAIL
    remediation: str | None = None
    http_status: int = 400
    details: JsonDict = field(default_factory=dict)

    @property
    def is_retryable(self) -> bool:
        return self.disposition is FailureDisposition.RETRY


@dataclass(frozen=True, kw_only=True)
class ConnectionNotFoundError(IpError):
    """Returned when a referenced connection ID does not exist or belongs to another tenant."""

    connection_id: str = ""
    code: IpErrorCode = IpErrorCode.CONNECTION_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = "Verify the connection_id exists and belongs to the active tenant."

    @classmethod
    def for_id(cls, connection_id: str) -> ConnectionNotFoundError:
        return cls(
            connection_id=connection_id,
            message=f"Connection '{connection_id}' was not found.",
            details={"connection_id": connection_id},
        )


@dataclass(frozen=True, kw_only=True)
class ConnectionEntityNotFoundError(IpError):
    """Returned when a subscribed entity stream does not exist on the target connection."""

    connection_id: str = ""
    stream_name: str = ""
    code: IpErrorCode = IpErrorCode.CONNECTION_ENTITY_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = (
        "Add the entity to the connection before updating, resetting, or removing it."
    )

    @classmethod
    def for_stream(cls, connection_id: str, stream_name: str) -> ConnectionEntityNotFoundError:
        return cls(
            connection_id=connection_id,
            stream_name=stream_name,
            message=f"Entity '{stream_name}' was not found on connection '{connection_id}'.",
            details={"connection_id": connection_id, "stream_name": stream_name},
        )


@dataclass(frozen=True, kw_only=True)
class ConnectionPolicyNotFoundError(IpError):
    """Returned when an operational policy does not exist for a connection."""

    connection_id: str = ""
    code: IpErrorCode = IpErrorCode.CONNECTION_POLICY_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = "Configure an operational policy for the connection."

    @classmethod
    def for_connection(cls, connection_id: str) -> ConnectionPolicyNotFoundError:
        return cls(
            connection_id=connection_id,
            message=f"Operational policy for connection '{connection_id}' was not found.",
            details={"connection_id": connection_id},
        )


@dataclass(frozen=True, kw_only=True)
class ConnectionEntityDisabledError(IpError):
    """Returned when a sync run is requested or executed for a disabled connection entity."""

    connection_id: str = ""
    stream_name: str = ""
    code: IpErrorCode = IpErrorCode.CONNECTION_ENTITY_DISABLED
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 409
    remediation: str | None = (
        "Enable synchronization on the subscribed entity before triggering or running a sync."
    )

    @classmethod
    def for_stream(cls, connection_id: str, stream_name: str) -> ConnectionEntityDisabledError:
        return cls(
            connection_id=connection_id,
            stream_name=stream_name,
            message=f"Entity '{stream_name}' on connection '{connection_id}' is disabled.",
            details={"connection_id": connection_id, "stream_name": stream_name},
        )


@dataclass(frozen=True, kw_only=True)
class ConnectionDeactivatedError(IpError):
    """Returned when an operation is attempted against a soft-deactivated connection."""

    connection_id: str = ""
    code: IpErrorCode = IpErrorCode.CONNECTION_DEACTIVATED
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 409
    remediation: str | None = "Relink the deactivated connection before resuming operations."

    @classmethod
    def for_id(cls, connection_id: str) -> ConnectionDeactivatedError:
        return cls(
            connection_id=connection_id,
            message=f"Connection '{connection_id}' is deactivated and cannot accept ingress.",
            details={"connection_id": connection_id},
        )


@dataclass(frozen=True, kw_only=True)
class ConnectionPendingAuthError(IpError):
    """Returned when an operation (like schema discovery or sync) is attempted on a connection awaiting authentication."""

    connection_id: str = ""
    code: IpErrorCode = IpErrorCode.CONNECTION_PENDING_AUTH
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 409
    remediation: str | None = (
        "Complete the authentication handshake or configure valid credentials before discovering schemas or running syncs."
    )

    @classmethod
    def for_connection(cls, connection_id: str) -> ConnectionPendingAuthError:
        return cls(
            connection_id=connection_id,
            message=f"Connection '{connection_id}' is pending authentication.",
            details={"connection_id": connection_id, "status": "PENDING_AUTH"},
        )


@dataclass(frozen=True, kw_only=True)
class DuplicateConnectionFingerprintError(IpError):
    """Returned when an active connection already exists with the same external fingerprint."""

    tenant_id: str = ""
    app_id: str = ""
    fingerprint: str = ""
    code: IpErrorCode = IpErrorCode.DUPLICATE_FINGERPRINT
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 409
    remediation: str | None = (
        "Reuse the existing connection for this endpoint or deactivate it before creating a new one."
    )

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        app_id: str,
        fingerprint: str,
    ) -> DuplicateConnectionFingerprintError:
        return cls(
            tenant_id=tenant_id,
            app_id=app_id,
            fingerprint=fingerprint,
            message=(f"A connection for {app_id} already exists with fingerprint {fingerprint}."),
            details={
                "tenant_id": tenant_id,
                "app_id": app_id,
                "fingerprint": fingerprint,
            },
        )


@dataclass(frozen=True, kw_only=True)
class InvalidConnectionStateError(IpError):
    """Returned when a lifecycle transition violates the Connection state machine."""

    connection_id: str = ""
    current_status: str = ""
    attempted_action: str = ""
    code: IpErrorCode = IpErrorCode.INVALID_CONNECTION_STATE
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 409
    remediation: str | None = (
        "Ensure the connection is in a valid lifecycle state for the requested transition."
    )


@dataclass(frozen=True, kw_only=True)
class InvalidConnectionConfigError(IpError):
    """Returned when connection or catalog parameters fail domain/configuration validation."""

    field_name: str | None = None
    code: IpErrorCode = IpErrorCode.INVALID_CONFIG
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 400
    remediation: str | None = "Provide all required non-empty configuration parameters."


@dataclass(frozen=True, kw_only=True)
class InvalidCredentialsError(IpError):
    """Returned when required authentication credentials or tokens are missing or malformed."""

    field_name: str | None = None
    code: IpErrorCode = IpErrorCode.INVALID_CREDENTIALS
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 422
    remediation: str | None = (
        "Supply all required authentication credentials (e.g. api_key, token)."
    )


@dataclass(frozen=True, kw_only=True)
class InvalidEndpointError(IpError):
    """Returned when an endpoint URL is missing, malformed, or uses an invalid scheme."""

    endpoint: str = ""
    code: IpErrorCode = IpErrorCode.INVALID_ENDPOINT
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 400
    remediation: str | None = "Configure a valid HTTPS endpoint URL with a hostname."


@dataclass(frozen=True, kw_only=True)
class EndpointSecurityViolationError(IpError):
    """Returned when an endpoint URL violates SSRF, origin pinning, or restricted host policies."""

    endpoint: str = ""
    code: IpErrorCode = IpErrorCode.ENDPOINT_SECURITY_VIOLATION
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 400
    remediation: str | None = (
        "Ensure the endpoint uses HTTPS, targets a public routable host, and matches the base URL origin."
    )


@dataclass(frozen=True, kw_only=True)
class ConnectorNotFoundError(IpError):
    """Returned when an unknown application/connector ID is requested from the catalog."""

    app_id: str = ""
    code: IpErrorCode = IpErrorCode.CONNECTOR_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = (
        "Verify the app_id against /api/v1/tenants/{tenant_id}/ip/catalog/apps."
    )

    @classmethod
    def for_app(cls, app_id: str) -> ConnectorNotFoundError:
        return cls(
            app_id=app_id,
            message=f"Connector '{app_id}' not found.",
            details={"app_id": app_id},
        )


@dataclass(frozen=True, kw_only=True)
class StreamNotFoundError(IpError):
    """Returned when a stream is requested that does not exist in the connector's catalog."""

    app_id: str = ""
    stream_name: str = ""
    code: IpErrorCode = IpErrorCode.STREAM_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = "Verify the stream name exists in the discovered connection catalog."


@dataclass(frozen=True, kw_only=True)
class AuthenticationFailedError(IpError):
    """Returned when external credential verification fails (e.g. HTTP 401/403)."""

    app_id: str = ""
    status_code: int | None = None
    code: IpErrorCode = IpErrorCode.UNAUTHORIZED
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 422
    remediation: str | None = (
        "Verify that your API key, OAuth token, or username/password credentials are valid."
    )


@dataclass(frozen=True, kw_only=True)
class UpstreamHttpError(IpError):
    """Returned when an upstream HTTP endpoint returns a non-success status code."""

    status_code: int = 500
    code: IpErrorCode = IpErrorCode.HTTP_ERROR
    disposition: FailureDisposition = FailureDisposition.RETRY
    http_status: int = 502
    remediation: str | None = "Check upstream service status and request payload parameters."


@dataclass(frozen=True, kw_only=True)
class UpstreamNetworkError(IpError):
    """Returned when a socket, DNS, timeout, or transport failure occurs talking to an upstream host."""

    endpoint: str = ""
    code: IpErrorCode = IpErrorCode.NETWORK_ERROR
    disposition: FailureDisposition = FailureDisposition.RETRY
    http_status: int = 502
    remediation: str | None = (
        "Verify network connectivity, DNS resolution, and firewall egress rules for the target endpoint."
    )


@dataclass(frozen=True, kw_only=True)
class SftpConnectionError(IpError):
    """Returned when an SFTP connection or file operation fails."""

    host: str = ""
    code: IpErrorCode = IpErrorCode.SFTP_CONNECTION_FAILED
    disposition: FailureDisposition = FailureDisposition.RETRY
    http_status: int = 502
    remediation: str | None = (
        "Verify the SFTP host, port, SSH credentials, and expected host key fingerprint."
    )


@dataclass(frozen=True, kw_only=True)
class KafkaConnectionError(IpError):
    """Returned when a Kafka connection, metadata, or produce/consume operation fails."""

    bootstrap_servers: str = ""
    code: IpErrorCode = IpErrorCode.KAFKA_CONNECTION_FAILED
    disposition: FailureDisposition = FailureDisposition.RETRY
    http_status: int = 502
    remediation: str | None = (
        "Verify Kafka bootstrap servers, SASL/SSL credentials, client certificates, and cluster reachability."
    )


@dataclass(frozen=True, kw_only=True)
class ConnectionCheckError(IpError):
    """Returned when a connection check to an external transport or broker fails."""

    code: IpErrorCode = IpErrorCode.REMOTE_ERROR
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 502
    remediation: str | None = "Verify host, port, credentials, and network firewall policies."


@dataclass(frozen=True, kw_only=True)
class CatalogDiscoveryError(IpError):
    """Returned when schema or stream discovery fails against the external system."""

    connection_id: str = ""
    code: IpErrorCode = IpErrorCode.CATALOG_DISCOVERY_FAILED
    disposition: FailureDisposition = FailureDisposition.RETRY
    http_status: int = 502
    remediation: str | None = "Verify the connection credentials and upstream schema endpoint."


@dataclass(frozen=True, kw_only=True)
class ManifestParseFailureError(IpError):
    """Returned when a declarative connector manifest fails structural or schema validation."""

    field_name: str | None = None
    code: IpErrorCode = IpErrorCode.MANIFEST_PARSE_ERROR
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 400
    remediation: str | None = (
        "Ensure the declarative manifest contains valid JSON/YAML and required fields."
    )


@dataclass(frozen=True, kw_only=True)
class UnsupportedWriteOperationError(IpError):
    """Returned when a caller requests an unsupported write operation on a connector stream."""

    operation: str = ""
    stream_name: str = ""
    code: IpErrorCode = IpErrorCode.UNSUPPORTED_WRITE_OPERATION
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 400
    remediation: str | None = (
        "Use a supported write operation (e.g. CREATE, UPDATE, UPSERT, DELETE)."
    )


@dataclass(frozen=True, kw_only=True)
class WriteActionNotConfiguredError(IpError):
    """Returned when a write operation is requested for a stream without a write_action spec."""

    app_id: str = ""
    stream_name: str = ""
    code: IpErrorCode = IpErrorCode.WRITE_ACTION_NOT_CONFIGURED
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 400
    remediation: str | None = "Configure a write_action for this stream in the connector manifest."


@dataclass(frozen=True, kw_only=True)
class PayloadNotFoundError(IpError):
    """Returned when an offloaded or inline payload cannot be retrieved from tiered storage."""

    s3_key: str | None = None
    code: IpErrorCode = IpErrorCode.PAYLOAD_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = (
        "Verify that the payload blob exists in tiered storage for the given s3_key."
    )


@dataclass(frozen=True, kw_only=True)
class TenantShardNotFoundError(IpError):
    """Returned when a tenant has no active Data Plane database shard assigned for IP."""

    tenant_id: str = ""
    code: IpErrorCode = IpErrorCode.TENANT_SHARD_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = (
        "Ensure the tenant is subscribed to 'ip' and mapped to an active shard in ucp.shard_registry."
    )

    @classmethod
    def for_tenant(cls, tenant_id: str) -> TenantShardNotFoundError:
        return cls(
            tenant_id=tenant_id,
            message=f"Tenant '{tenant_id}' is not mapped to an active Integration Platform database shard.",
            details={"tenant_id": tenant_id},
        )


@dataclass(frozen=True, kw_only=True)
class ActiveSyncRunAlreadyExistsError(IpError):
    """Returned when a sync run is already PENDING or RUNNING for the given connection and stream."""

    connection_id: str = ""
    stream: str = ""
    code: IpErrorCode = IpErrorCode.ACTIVE_SYNC_RUN_EXISTS
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 409
    remediation: str | None = "Wait for the active sync run to finish or cancel it."

    @classmethod
    def for_stream(cls, connection_id: str, stream: str) -> ActiveSyncRunAlreadyExistsError:
        return cls(
            connection_id=connection_id,
            stream=stream,
            message=f"An active sync run is already running for connection '{connection_id}', stream '{stream}'.",
            details={"connection_id": connection_id, "stream": stream},
        )


@dataclass(frozen=True, kw_only=True)
class InboundVerificationFailedError(IpError):
    """Returned when an external webhook fails cryptographic signature or token verification."""

    code: IpErrorCode = IpErrorCode.INBOUND_VERIFICATION_FAILED
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 401
    remediation: str | None = "Verify the shared secret, signing algorithm, and webhook headers."


@dataclass(frozen=True, kw_only=True)
class InboundPayloadDecodeError(IpError):
    """Returned when an incoming webhook body cannot be parsed according to its content-type."""

    code: IpErrorCode = IpErrorCode.INBOUND_PAYLOAD_DECODE_FAILED
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 400
    remediation: str | None = "Ensure payload matches the advertised Content-Type header."


@dataclass(frozen=True, kw_only=True)
class MappingProjectionError(IpError):
    """Returned when a MappingSpec fails to project a canonical payload to target wire format."""

    mapping_spec_id: str = ""
    field_name: str = ""
    code: IpErrorCode = IpErrorCode.MAPPING_PROJECTION_FAILED
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 422
    remediation: str | None = (
        "Inspect the Stitch field mapping and GEM crosswalk entries for the missing target field."
    )


@dataclass(frozen=True, kw_only=True)
class GemCrosswalkConflictError(IpError):
    """Returned when confirming a GEM link conflicts with an existing destination binding."""

    entity_domain: str = ""
    code: IpErrorCode = IpErrorCode.GEM_CROSSWALK_CONFLICT
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 409
    remediation: str | None = "Resolve the conflicting external ID mapping before confirming."


@dataclass(frozen=True, kw_only=True)
class GemEntryNotFoundError(IpError):
    """Returned when a requested GlobalEntityMap entry does not exist for the tenant."""

    gem_id: str = ""
    code: IpErrorCode = IpErrorCode.GEM_ENTRY_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = "Verify the GEM entry ID and tenant scope."


@dataclass(frozen=True, kw_only=True)
class ReplicaRecordNotFoundError(IpError):
    """Returned when a requested replica record cannot be located on the tenant shard."""

    replica_record_id: str = ""
    code: IpErrorCode = IpErrorCode.REPLICA_RECORD_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = "Verify that the replica record ID exists."

    @classmethod
    def for_id(cls, replica_record_id: str) -> ReplicaRecordNotFoundError:
        return cls(
            replica_record_id=replica_record_id,
            message=f"Replica record '{replica_record_id}' was not found.",
            details={"replica_record_id": replica_record_id},
        )


@dataclass(frozen=True, kw_only=True)
class NormalizationFailedError(IpError):
    """Returned when an unrecoverable failure occurs during replica normalization."""

    code: IpErrorCode = IpErrorCode.NORMALIZATION_FAILED
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 500
    remediation: str | None = "Check the error details and mapper implementation."

    @classmethod
    def with_message(
        cls, message: str, details: JsonDict | None = None
    ) -> NormalizationFailedError:
        return cls(
            message=message,
            details=details or {},
        )


@dataclass(frozen=True, kw_only=True)
class TraceNotFoundError(IpError):
    """Returned when a requested trace_id cannot be located on the tenant shard."""

    trace_id: str = ""
    code: IpErrorCode = IpErrorCode.TRACE_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = "Verify that the trace_id exists and belongs to the active tenant."

    @classmethod
    def for_trace(cls, trace_id: str) -> TraceNotFoundError:
        return cls(
            trace_id=trace_id,
            message=f"Trace '{trace_id}' was not found.",
            details={"trace_id": trace_id},
        )


@dataclass(frozen=True, kw_only=True)
class ReplayStageNotAvailableError(IpError):
    """Returned when a replay is requested at a stage whose source artifacts do not exist for the trace."""

    trace_id: str = ""
    stage: str = ""
    code: IpErrorCode = IpErrorCode.REPLAY_STAGE_NOT_AVAILABLE
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 409
    remediation: str | None = (
        "Select an earlier replay stage (e.g. RETRY_INGEST) that has a persisted source record."
    )

    @classmethod
    def for_stage(cls, trace_id: str, stage: str, reason: str) -> ReplayStageNotAvailableError:
        return cls(
            trace_id=trace_id,
            stage=stage,
            message=reason,
            details={"trace_id": trace_id, "stage": stage},
        )


@dataclass(frozen=True, kw_only=True)
class SyncRunNotFoundError(IpError):
    """Returned when a requested sync run ID cannot be found for the connection and tenant."""

    run_id: str = ""
    code: IpErrorCode = IpErrorCode.SYNC_RUN_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = "Verify the run_id exists and belongs to the active connection."

    @classmethod
    def for_id(cls, run_id: str) -> SyncRunNotFoundError:
        return cls(
            run_id=run_id,
            message=f"Sync run '{run_id}' was not found.",
            details={"run_id": run_id},
        )


@dataclass(frozen=True, kw_only=True)
class InvalidSyncRunStateError(IpError):
    """Returned when a lifecycle transition violates the SyncRun state machine."""

    run_id: str = ""
    current_status: str = ""
    attempted_action: str = ""
    code: IpErrorCode = IpErrorCode.INVALID_SYNC_RUN_STATE
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 409
    remediation: str | None = (
        "Ensure the sync run is in a valid lifecycle state for the requested transition."
    )


@dataclass(frozen=True, kw_only=True)
class NormalizerNotRegisteredError(IpError):
    """Returned when an explicit internal normalizer_id is not registered in StreamNormalizerRegistryPort."""

    normalizer_id: str = ""
    code: IpErrorCode = IpErrorCode.NORMALIZER_NOT_REGISTERED
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 422
    remediation: str | None = (
        "Ensure the connector's internal normalizer is registered in the IP solution bootstrap."
    )

    @classmethod
    def for_id(cls, normalizer_id: str) -> NormalizerNotRegisteredError:
        return cls(
            normalizer_id=normalizer_id,
            message=f"Stream normalizer '{normalizer_id}' is not registered.",
            details={"normalizer_id": normalizer_id},
        )


@dataclass(frozen=True, kw_only=True)
class BlueprintNotFoundError(IpError):
    """Returned when a requested Integration Blueprint is not registered or not public."""

    blueprint_id: str = ""
    code: IpErrorCode = IpErrorCode.BLUEPRINT_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = (
        "Query GET /api/v1/tenants/{tenant_id}/ip/blueprints to inspect available Blueprints."
    )

    @classmethod
    def for_id(cls, blueprint_id: str) -> BlueprintNotFoundError:
        return cls(
            blueprint_id=blueprint_id,
            message=f"Integration blueprint '{blueprint_id}' was not found.",
            details={"blueprint_id": blueprint_id},
        )


@dataclass(frozen=True, kw_only=True)
class BlueprintInternalNotSelectableError(IpError):
    """Returned when a client attempts to activate an INTERNAL child handler directly."""

    blueprint_id: str = ""
    code: IpErrorCode = IpErrorCode.BLUEPRINT_INTERNAL_NOT_SELECTABLE
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 422
    remediation: str | None = "Select a PUBLIC Blueprint from GET /ip/blueprints."

    @classmethod
    def for_id(cls, blueprint_id: str) -> BlueprintInternalNotSelectableError:
        return cls(
            blueprint_id=blueprint_id,
            message=(
                f"Blueprint '{blueprint_id}' is an internal step handler and cannot be "
                "activated directly as a Stitch."
            ),
            details={"blueprint_id": blueprint_id},
        )


@dataclass(frozen=True, kw_only=True)
class BlueprintImmutableError(IpError):
    """Returned when PATCH /stitches/{id} attempts to change a Stitch's blueprint_id."""

    stitch_id: str = ""
    blueprint_id: str = ""
    code: IpErrorCode = IpErrorCode.BLUEPRINT_IMMUTABLE
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 422
    remediation: str | None = "Create a new Stitch to activate a different Blueprint."

    @classmethod
    def for_stitch(cls, stitch_id: str, blueprint_id: str) -> BlueprintImmutableError:
        return cls(
            stitch_id=stitch_id,
            blueprint_id=blueprint_id,
            message=(
                f"Cannot change blueprint_id on Stitch '{stitch_id}'; "
                f"it is permanently bound to '{blueprint_id}'."
            ),
            details={"stitch_id": stitch_id, "blueprint_id": blueprint_id},
        )


@dataclass(frozen=True, kw_only=True)
class InvalidStitchBindingsError(IpError):
    """Returned when Stitch connection slot bindings violate the Blueprint contract."""

    code: IpErrorCode = IpErrorCode.INVALID_STITCH_BINDINGS
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 422
    remediation: str | None = (
        "Bind active, compatible tenant connections to every required Blueprint slot."
    )

    @classmethod
    def missing_required_slot(cls, stitch_id: str, slot_key: str) -> InvalidStitchBindingsError:
        return cls(
            message=f"Required connection slot '{slot_key}' is not bound on Stitch '{stitch_id}'.",
            details={"stitch_id": stitch_id, "slot_key": slot_key},
        )

    @classmethod
    def for_reason(
        cls,
        message: str,
        *,
        slot_key: str | None = None,
        connection_id: str | None = None,
    ) -> InvalidStitchBindingsError:
        details: JsonDict = {}
        if slot_key is not None:
            details["slot_key"] = slot_key
        if connection_id is not None:
            details["connection_id"] = connection_id
        return cls(message=message, details=details)


@dataclass(frozen=True, kw_only=True)
class InvalidStitchConfigError(IpError):
    """Returned when Stitch config parameters violate BlueprintManifest.config_fields."""

    code: IpErrorCode = IpErrorCode.INVALID_STITCH_CONFIG
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 422
    remediation: str | None = "Provide valid typed config values matching the Blueprint fields."

    @classmethod
    def for_field(cls, field_key: str, message: str) -> InvalidStitchConfigError:
        return cls(message=message, details={"field_key": field_key})


@dataclass(frozen=True, kw_only=True)
class MappingSpecNotSupportedError(IpError):
    """Returned when a MappingSpec is attached to a Blueprint that does not support mapping."""

    blueprint_id: str = ""
    code: IpErrorCode = IpErrorCode.MAPPING_SPEC_NOT_SUPPORTED
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 422
    remediation: str | None = "Remove mapping_spec_id or select a Blueprint that supports mappings."

    @classmethod
    def for_blueprint(cls, blueprint_id: str) -> MappingSpecNotSupportedError:
        return cls(
            blueprint_id=blueprint_id,
            message=f"Blueprint '{blueprint_id}' does not support attaching a MappingSpec.",
            details={"blueprint_id": blueprint_id},
        )


@dataclass(frozen=True, kw_only=True)
class SourceEntityNotFoundError(IpError):
    """Returned when a HUB_ENTITY_PICKER Stitch references a missing Hub entity."""

    code: IpErrorCode = IpErrorCode.SOURCE_ENTITY_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = "Verify the Hub Entity exists in GET /ip/entities for this tenant."

    @classmethod
    def for_entity(cls, entity_ref: str) -> SourceEntityNotFoundError:
        return cls(
            message=f"Hub source entity '{entity_ref}' was not found for this tenant.",
            details={"entity_ref": entity_ref},
        )


@dataclass(frozen=True, kw_only=True)
class ConnectionInUseError(IpError):
    """Returned when deleting a Connection that is actively bound to one or more Stitches."""

    connection_id: str = ""
    stitch_ids: tuple[str, ...] = ()
    slot_keys: tuple[str, ...] = ()
    code: IpErrorCode = IpErrorCode.CONNECTION_IN_USE
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 409
    remediation: str | None = (
        "Unbind or delete all referencing Stitches before deleting this connection."
    )

    @classmethod
    def for_stitches(
        cls,
        connection_id: str,
        stitch_ids: Sequence[str],
        slot_keys: Sequence[str] = (),
    ) -> ConnectionInUseError:
        ids_tuple = tuple(stitch_ids)
        slots_tuple = tuple(slot_keys)
        return cls(
            connection_id=connection_id,
            stitch_ids=ids_tuple,
            slot_keys=slots_tuple,
            message=(
                f"Connection '{connection_id}' cannot be deleted because it is bound to "
                f"{len(ids_tuple)} stitch(es): {', '.join(ids_tuple)}."
            ),
            details={
                "connection_id": connection_id,
                "stitch_ids": list(ids_tuple),
                "slot_keys": list(slots_tuple),
            },
        )


@dataclass(frozen=True, kw_only=True)
class StitchNotFoundError(IpError):
    """Returned when a requested Stitch cannot be found."""

    stitch_id: str = ""
    code: IpErrorCode = IpErrorCode.STITCH_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = "Verify the stitch_id exists and belongs to the active tenant."

    @classmethod
    def for_id(cls, stitch_id: str) -> StitchNotFoundError:
        return cls(
            stitch_id=stitch_id,
            message=f"Stitch '{stitch_id}' was not found.",
            details={"stitch_id": stitch_id},
        )


@dataclass(frozen=True, kw_only=True)
class MappingSpecNotFoundError(IpError):
    """Returned when a requested declarative MappingSpec cannot be found."""

    mapping_spec_id: str = ""
    code: IpErrorCode = IpErrorCode.MAPPING_SPEC_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = "Verify the mapping_spec_id exists and belongs to the active tenant."

    @classmethod
    def for_id(cls, mapping_spec_id: str) -> MappingSpecNotFoundError:
        return cls(
            mapping_spec_id=mapping_spec_id,
            message=f"MappingSpec '{mapping_spec_id}' was not found.",
            details={"mapping_spec_id": mapping_spec_id},
        )


@dataclass(frozen=True, kw_only=True)
class MappingSpecInUseError(IpError):
    """Returned when attempting to delete a MappingSpec that is still referenced by active stitches."""

    mapping_spec_id: str = ""
    referencing_stitch_ids: tuple[str, ...] = ()
    code: IpErrorCode = IpErrorCode.MAPPING_SPEC_IN_USE
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 409
    remediation: str | None = (
        "Reassign or delete the referencing stitches before deleting this mapping spec."
    )

    @classmethod
    def for_stitches(cls, mapping_spec_id: str, stitch_ids: Sequence[str]) -> MappingSpecInUseError:
        return cls(
            mapping_spec_id=mapping_spec_id,
            referencing_stitch_ids=tuple(stitch_ids),
            message=(
                f"MappingSpec '{mapping_spec_id}' cannot be deleted because it is in use by "
                f"stitches: {', '.join(stitch_ids)}."
            ),
            details={"mapping_spec_id": mapping_spec_id, "stitch_ids": list(stitch_ids)},
        )


@dataclass(frozen=True, kw_only=True)
class MappingSpecConflictError(IpError):
    """Returned when saving a MappingSpec conflicts with an existing spec for the same target."""

    mapping_spec_id: str = ""
    code: IpErrorCode = IpErrorCode.MAPPING_SPEC_CONFLICT
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 409
    remediation: str | None = (
        "Update the existing MappingSpec or choose a distinct source_type / target_entity_name."
    )


@dataclass(frozen=True, kw_only=True)
class StitchRunNotFoundError(IpError):
    """Returned when a requested stitch WorkflowRun cannot be found on the tenant shard."""

    run_id: str = ""
    code: IpErrorCode = IpErrorCode.STITCH_RUN_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = (
        "Verify the stitch workflow run_id exists and belongs to the active tenant."
    )

    @classmethod
    def for_id(cls, run_id: str) -> StitchRunNotFoundError:
        return cls(
            run_id=run_id,
            message=f"Stitch workflow run '{run_id}' was not found.",
            details={"run_id": run_id},
        )


@dataclass(frozen=True, kw_only=True)
class InvalidReplayPayloadError(IpError):
    """Returned when a modified payload supplied to ModifyAndReplay is structurally invalid."""

    trace_id: str = ""
    code: IpErrorCode = IpErrorCode.INVALID_REPLAY_PAYLOAD
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 400
    remediation: str | None = "Supply a non-empty JSON object for the modified replay payload."

    @classmethod
    def for_trace(cls, trace_id: str, reason: str) -> InvalidReplayPayloadError:
        return cls(
            trace_id=trace_id,
            message=reason,
            details={"trace_id": trace_id},
        )


@dataclass(frozen=True, kw_only=True)
class IntervalBatchNotFoundError(IpError):
    """Returned when a requested interval batch manifest cannot be found."""

    batch_id: str = ""
    code: IpErrorCode = IpErrorCode.INTERVAL_BATCH_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = "Verify the batch_id exists and belongs to the active tenant."

    @classmethod
    def for_batch(cls, batch_id: str) -> IntervalBatchNotFoundError:
        return cls(
            batch_id=batch_id,
            message=f"Interval batch manifest '{batch_id}' was not found.",
            details={"batch_id": batch_id},
        )


@dataclass(frozen=True, kw_only=True)
class IntervalReconciliationImbalanceError(IpError):
    """Returned when an interval batch violates the Zero-Loss Accounting Equation."""

    batch_id: str = ""
    raw_ingested: int = 0
    duplicates_dropped: int = 0
    valid_canonical: int = 0
    quarantined_held: int = 0
    code: IpErrorCode = IpErrorCode.INTERVAL_RECONCILIATION_IMBALANCE
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 422
    remediation: str | None = (
        "Ensure raw_ingested == duplicates_dropped + valid_canonical + quarantined_held before completing batch."
    )

    @classmethod
    def for_counts(
        cls,
        *,
        batch_id: str,
        raw_ingested: int,
        duplicates_dropped: int,
        valid_canonical: int,
        quarantined_held: int,
    ) -> IntervalReconciliationImbalanceError:
        accounted = duplicates_dropped + valid_canonical + quarantined_held
        return cls(
            batch_id=batch_id,
            raw_ingested=raw_ingested,
            duplicates_dropped=duplicates_dropped,
            valid_canonical=valid_canonical,
            quarantined_held=quarantined_held,
            message=(
                f"Zero-loss reconciliation imbalance for batch '{batch_id}': "
                f"raw_ingested ({raw_ingested}) != accounted ({accounted})."
            ),
            details={
                "batch_id": batch_id,
                "raw_ingested": raw_ingested,
                "duplicates_dropped": duplicates_dropped,
                "valid_canonical": valid_canonical,
                "quarantined_held": quarantined_held,
            },
        )


@dataclass(frozen=True, kw_only=True)
class IntervalMalformedBatchError(IpError):
    """Returned when an incoming interval batch payload is structurally malformed."""

    code: IpErrorCode = IpErrorCode.INTERVAL_MALFORMED_BATCH
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 400
    remediation: str | None = (
        "Ensure interval batch payload is non-empty and conforms to the expected interval schema."
    )

    @classmethod
    def with_reason(
        cls, reason: str, details: JsonDict | None = None
    ) -> IntervalMalformedBatchError:
        return cls(
            message=reason,
            details=details or {},
        )


@dataclass(frozen=True, kw_only=True)
class RecordNotFoundError(IpError):
    """Returned when a requested Data Plane record does not exist or belongs to another tenant."""

    record_id: str = ""
    code: IpErrorCode = IpErrorCode.RECORD_NOT_FOUND
    disposition: FailureDisposition = FailureDisposition.FAIL
    http_status: int = 404
    remediation: str | None = "Verify the record_id exists and belongs to the active tenant."

    @classmethod
    def for_id(cls, record_id: str, *, layer: str = "record") -> RecordNotFoundError:
        return cls(
            record_id=record_id,
            message=f"{layer.capitalize()} '{record_id}' was not found.",
        )


@dataclass(frozen=True, kw_only=True)
class IntervalRollupQueryError(IpError):
    """Returned when an interval rollup repository operation or query fails."""

    code: IpErrorCode = IpErrorCode.INTERVAL_ROLLUP_QUERY_FAILED
    disposition: FailureDisposition = FailureDisposition.RETRY
    http_status: int = 502
    remediation: str | None = "Check interval rollup store health and query parameters."


__all__ = [
    "ActiveSyncRunAlreadyExistsError",
    "AuthenticationFailedError",
    "BlueprintImmutableError",
    "BlueprintInternalNotSelectableError",
    "BlueprintNotFoundError",
    "CatalogDiscoveryError",
    "ConnectionCheckError",
    "ConnectionDeactivatedError",
    "ConnectionEntityDisabledError",
    "ConnectionEntityNotFoundError",
    "ConnectionInUseError",
    "ConnectionNotFoundError",
    "ConnectionPendingAuthError",
    "ConnectionPolicyNotFoundError",
    "ConnectorNotFoundError",
    "DuplicateConnectionFingerprintError",
    "EndpointSecurityViolationError",
    "FailureDisposition",
    "GemCrosswalkConflictError",
    "GemEntryNotFoundError",
    "InboundPayloadDecodeError",
    "InboundVerificationFailedError",
    "IntervalBatchNotFoundError",
    "IntervalMalformedBatchError",
    "IntervalReconciliationImbalanceError",
    "IntervalRollupQueryError",
    "InvalidConnectionConfigError",
    "InvalidConnectionStateError",
    "InvalidCredentialsError",
    "InvalidEndpointError",
    "InvalidReplayPayloadError",
    "InvalidStitchBindingsError",
    "InvalidStitchConfigError",
    "InvalidSyncRunStateError",
    "IpError",
    "IpErrorCode",
    "KafkaConnectionError",
    "ManifestParseFailureError",
    "MappingProjectionError",
    "MappingSpecConflictError",
    "MappingSpecInUseError",
    "MappingSpecNotFoundError",
    "MappingSpecNotSupportedError",
    "NormalizationFailedError",
    "NormalizerNotRegisteredError",
    "PayloadNotFoundError",
    "RecordNotFoundError",
    "ReplayStageNotAvailableError",
    "ReplicaRecordNotFoundError",
    "Result",
    "SftpConnectionError",
    "SourceEntityNotFoundError",
    "StitchNotFoundError",
    "StitchRunNotFoundError",
    "StreamNotFoundError",
    "SyncRunNotFoundError",
    "TenantShardNotFoundError",
    "TraceNotFoundError",
    "UnsupportedWriteOperationError",
    "UpstreamHttpError",
    "UpstreamNetworkError",
    "WriteActionNotConfiguredError",
]
