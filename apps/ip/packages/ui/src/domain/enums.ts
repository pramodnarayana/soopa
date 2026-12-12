export type JsonPrimitive = string | number | boolean | null;
export type JsonValue =
  | JsonPrimitive
  | readonly JsonValue[]
  | { readonly [key: string]: JsonValue };
export type JsonRecord = Readonly<Record<string, unknown>>;

export const IP_PRODUCT_THEME_TOKEN = 'ip' as const;
export const PLATFORM_TENANT_ID = 'ten_000000000000000000000000' as const;
export const UNIVERSAL_SIMULATOR_APP_ID = 'universal_simulator' as const;
export const BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID = 'platform.entity_destination_sync' as const;

export const AuthType = {
  OAUTH2: 'OAUTH2',
  OAUTH2_CLIENT_CREDENTIALS: 'OAUTH2_CLIENT_CREDENTIALS',
  BEARER: 'BEARER_TOKEN',
  BEARER_TOKEN: 'BEARER_TOKEN',
  API_KEY: 'API_KEY',
  BASIC: 'BASIC_AUTH',
  BASIC_AUTH: 'BASIC_AUTH',
  NO_AUTH: 'NO_AUTH',
  CUSTOM: 'CUSTOM',
  MTLS: 'MTLS',
  SASL_PLAINTEXT: 'SASL_PLAINTEXT',
  SASL_SSL: 'SASL_SSL',
} as const;
export type AuthTypeValue = (typeof AuthType)[keyof typeof AuthType];

export const ApiKeyPlacement = {
  HEADER: 'HEADER',
  QUERY_PARAM: 'QUERY_PARAM',
} as const;
export type ApiKeyPlacementValue = (typeof ApiKeyPlacement)[keyof typeof ApiKeyPlacement];

export const ConnectorPropertyKey = {
  BASE_URL: 'base_url',
  AUTH_TYPE: 'auth_type',
  CHECK_PATH: 'check_path',
  TOKEN: 'token',
  PARAM_NAME: 'param_name',
  PLACEMENT: 'placement',
  USERNAME: 'username',
  PASSWORD: 'password',
  TOKEN_URL: 'token_url',
  CLIENT_ID: 'client_id',
  CLIENT_SECRET: 'client_secret',
  SCOPES: 'scopes',
  TIMEOUT_SECONDS: 'timeout_seconds',
  BOOTSTRAP_SERVERS: 'bootstrap_servers',
  SECURITY_PROTOCOL: 'security_protocol',
  SASL_MECHANISM: 'sasl_mechanism',
  DEFAULT_TOPIC: 'default_topic',
  PARTITION_KEY_FIELD: 'partition_key_field',
  ENDPOINT_SLUG: 'endpoint_slug',
  VERIFICATION_STRATEGY: 'verification_strategy',
  SECRET_TOKEN: 'secret_token',
  WEBHOOK_MODALITY: 'webhook_modality',
} as const;
export type ConnectorPropertyKeyValue =
  (typeof ConnectorPropertyKey)[keyof typeof ConnectorPropertyKey];

export const WebhookModality = {
  DYNAMIC: 'DYNAMIC',
  COMMAND: 'COMMAND',
  DATA: 'DATA',
} as const;
export type WebhookModalityValue = (typeof WebhookModality)[keyof typeof WebhookModality];

export const EngineConnectorId = {
  HTTP: 'http',
  SFTP: 'sftp',
  KAFKA: 'kafka',
  REDPANDA: 'redpanda',
  WEBHOOK: 'webhook',
} as const;
export type EngineConnectorIdValue = (typeof EngineConnectorId)[keyof typeof EngineConnectorId];

export const ConnectorDirection = {
  SOURCE: 'SOURCE',
  DESTINATION: 'DESTINATION',
  BIDIRECTIONAL: 'BIDIRECTIONAL',
} as const;
export type ConnectorDirectionValue =
  | (typeof ConnectorDirection)[keyof typeof ConnectorDirection]
  | (string & {});

export const ConnectionHandshakeStatus = {
  VERIFIED: 'VERIFIED',
  AUTH_FAILED: 'AUTH_FAILED',
} as const;
export type ConnectionHandshakeStatusValue =
  | (typeof ConnectionHandshakeStatus)[keyof typeof ConnectionHandshakeStatus]
  | (string & {});

export const ConnectionStatus = {
  ACTIVE: 'ACTIVE',
  PENDING_AUTH: 'PENDING_AUTH',
  AUTH_EXPIRED: 'AUTH_EXPIRED',
  DISCONNECTED: 'DISCONNECTED',
  DEACTIVATED: 'DEACTIVATED',
  SUSPENDED: 'SUSPENDED',
} as const;
export type ConnectionStatusValue =
  | (typeof ConnectionStatus)[keyof typeof ConnectionStatus]
  | (string & {});

export const SyncRunKind = {
  INITIAL: 'INITIAL',
  INCREMENTAL: 'INCREMENTAL',
  FULL_REFRESH: 'FULL_REFRESH',
  RECONCILIATION: 'RECONCILIATION',
} as const;
export type SyncRunKindValue = (typeof SyncRunKind)[keyof typeof SyncRunKind];

export const EntitySyncMode = {
  FULL_REFRESH: 'FULL_REFRESH',
  INCREMENTAL: 'INCREMENTAL',
} as const;
export type EntitySyncModeValue = (typeof EntitySyncMode)[keyof typeof EntitySyncMode];

export const EntitySyncSchedule = {
  MANUAL: 'manual',
  EVERY_30S: '30s',
  EVERY_1M: '1m',
  EVERY_5M: '5m',
  EVERY_15M: '15m',
  HOURLY: '1h',
  EVERY_6H: '6h',
  DAILY: '24h',
} as const;
export type EntitySyncScheduleValue = (typeof EntitySyncSchedule)[keyof typeof EntitySyncSchedule];

export const EntitySyncFrom = {
  ALL: 'all',
  LAST_24H: '24h',
  LAST_7D: '7d',
  LAST_30D: '30d',
  LAST_90D: '90d',
  CUSTOM: 'custom',
} as const;
export type EntitySyncFromValue = (typeof EntitySyncFrom)[keyof typeof EntitySyncFrom];

export const SyncRunStatus = {
  PENDING: 'PENDING',
  RUNNING: 'RUNNING',
  SUCCEEDED: 'SUCCEEDED',
  SKIPPED_ALREADY_ACTIVE: 'SKIPPED_ALREADY_ACTIVE',
  FAILED: 'FAILED',
  CANCELLED: 'CANCELLED',
} as const;
export type SyncRunStatusValue = (typeof SyncRunStatus)[keyof typeof SyncRunStatus] | (string & {});

export const GemMatchStatus = {
  AUTO_MATCHED: 'AUTO_MATCHED',
  CONFIRMED: 'CONFIRMED',
  UNMATCHED: 'UNMATCHED',
} as const;
export type GemMatchStatusValue =
  | (typeof GemMatchStatus)[keyof typeof GemMatchStatus]
  | (string & {});

export const PipelineLayer = {
  L1_INGEST: 'L1_INGEST',
  L2_REPLICA: 'L2_REPLICA',
  L3_NORMALIZE: 'L3_NORMALIZE',
  L4_STITCH: 'L4_STITCH',
  L4_HYDRATE: 'L4_HYDRATE',
  L5_DELIVER: 'L5_DELIVER',
} as const;
export type PipelineLayerValue = (typeof PipelineLayer)[keyof typeof PipelineLayer];

export const ReplayStage = {
  RETRY_INGEST: 'RETRY_INGEST',
  RETRY_NORMALIZE: 'RETRY_NORMALIZE',
  RETRY_STITCH: 'RETRY_STITCH',
  RETRY_DELIVER: 'RETRY_DELIVER',
} as const;
export type ReplayStageValue = (typeof ReplayStage)[keyof typeof ReplayStage];

export const ReplayDispatchStatus = {
  ACCEPTED: 'ACCEPTED',
  QUEUED: 'QUEUED',
  COMPLETED: 'COMPLETED',
  PARTIAL: 'PARTIAL',
} as const;
export type ReplayDispatchStatusValue =
  | (typeof ReplayDispatchStatus)[keyof typeof ReplayDispatchStatus]
  | (string & {});

export const TraceStatus = {
  RECEIVED: 'RECEIVED',
  INGESTED: 'INGESTED',
  REPLICATED: 'REPLICATED',
  NORMALIZED: 'NORMALIZED',
  PROCESSED: 'PROCESSED',
  DELIVERED: 'DELIVERED',
  PENDING: 'PENDING',
  RETRY_SCHEDULED: 'RETRY_SCHEDULED',
  FAILED: 'FAILED',
  REJECTED: 'REJECTED',
  DEAD_LETTERED: 'DEAD_LETTERED',
  UNKNOWN: 'UNKNOWN',
} as const;
export type TraceStatusValue = (typeof TraceStatus)[keyof typeof TraceStatus] | (string & {});

export const StitchStatus = {
  DRAFT: 'DRAFT',
  ACTIVE: 'ACTIVE',
  PAUSED: 'PAUSED',
} as const;
export type StitchStatusValue = (typeof StitchStatus)[keyof typeof StitchStatus];

export const BlueprintVisibility = {
  PUBLIC: 'PUBLIC',
  INTERNAL: 'INTERNAL',
} as const;
export type BlueprintVisibilityValue =
  | (typeof BlueprintVisibility)[keyof typeof BlueprintVisibility]
  | (string & {});

export const ProcessingLane = {
  GEAR_1_TRANSACTIONAL: 'GEAR_1_TRANSACTIONAL',
  GEAR_2_BATCH_COLUMNAR: 'GEAR_2_BATCH_COLUMNAR',
} as const;
export type ProcessingLaneValue =
  | (typeof ProcessingLane)[keyof typeof ProcessingLane]
  | (string & {});

export const BlueprintTriggerMode = {
  FIXED_EVENT: 'FIXED_EVENT',
  HUB_ENTITY_PICKER: 'HUB_ENTITY_PICKER',
  INBOUND_COMMAND: 'INBOUND_COMMAND',
  SCHEDULED: 'SCHEDULED',
} as const;
export type BlueprintTriggerModeValue =
  | (typeof BlueprintTriggerMode)[keyof typeof BlueprintTriggerMode]
  | (string & {});

export const SlotCardinality = {
  SINGLE: 'SINGLE',
  MULTIPLE: 'MULTIPLE',
} as const;
export type SlotCardinalityValue =
  | (typeof SlotCardinality)[keyof typeof SlotCardinality]
  | (string & {});

export const SlotRole = {
  SOURCE: 'SOURCE',
  DESTINATION: 'DESTINATION',
  BIDIRECTIONAL: 'BIDIRECTIONAL',
  TRANSPORT: 'TRANSPORT',
} as const;
export type SlotRoleValue = (typeof SlotRole)[keyof typeof SlotRole] | (string & {});

export const ConfigFieldType = {
  STRING: 'STRING',
  INTEGER: 'INTEGER',
  BOOLEAN: 'BOOLEAN',
  SELECT: 'SELECT',
} as const;
export type ConfigFieldTypeValue =
  | (typeof ConfigFieldType)[keyof typeof ConfigFieldType]
  | (string & {});

export const StitchNodeKind = {
  TASK: 'TASK',
  WAIT_FOR_EVENT: 'WAIT_FOR_EVENT',
  SLEEP: 'SLEEP',
} as const;
export type StitchNodeKindValue =
  | (typeof StitchNodeKind)[keyof typeof StitchNodeKind]
  | (string & {});

export const StitchRunStatus = {
  PENDING: 'PENDING',
  READY: 'READY',
  RUNNING: 'RUNNING',
  WAITING: 'WAITING',
  WAITING_ON_DEPENDENCY: 'WAITING_ON_DEPENDENCY',
  SKIPPED: 'SKIPPED',
  SUCCEEDED: 'SUCCEEDED',
  FAILED: 'FAILED',
  CANCELLED: 'CANCELLED',
} as const;
export type StitchRunStatusValue =
  | (typeof StitchRunStatus)[keyof typeof StitchRunStatus]
  | (string & {});

export const StitchRoutingOutcome = {
  MATCHED: 'MATCHED',
  FILTERED: 'FILTERED',
  FAILED: 'FAILED',
} as const;
export type StitchRoutingOutcomeValue =
  | (typeof StitchRoutingOutcome)[keyof typeof StitchRoutingOutcome]
  | (string & {});

export const FilterOperator = {
  EQ: 'EQ',
  NEQ: 'NEQ',
  IN: 'IN',
  NOT_IN: 'NOT_IN',
  GT: 'GT',
  GTE: 'GTE',
  LT: 'LT',
  LTE: 'LTE',
  CONTAINS: 'CONTAINS',
  STARTS_WITH: 'STARTS_WITH',
  EXISTS: 'EXISTS',
  IS_NON_EMPTY: 'IS_NON_EMPTY',
} as const;
export type FilterOperatorValue = (typeof FilterOperator)[keyof typeof FilterOperator];

export const ConnectorRuntimeArchitecture = {
  DECLARATIVE_HTTP: 'DECLARATIVE_HTTP',
  GENERIC_HTTP: 'GENERIC_HTTP',
  NATIVE_PROTOCOL: 'NATIVE_PROTOCOL',
  NATIVE_SIMULATOR: 'NATIVE_SIMULATOR',
  CUSTOM_PYTHON: 'CUSTOM_PYTHON',
  PYTHON_HOOK: 'PYTHON_HOOK',
  WASM: 'WASM',
} as const;
export type ConnectorRuntimeArchitectureValue =
  | (typeof ConnectorRuntimeArchitecture)[keyof typeof ConnectorRuntimeArchitecture]
  | (string & {});

export const ConnectorRole = {
  OUTBOUND_CLIENT: 'OUTBOUND_CLIENT',
  INBOUND_INGRESS: 'INBOUND_INGRESS',
  INBOUND_GATEWAY: 'INBOUND_GATEWAY',
  BIDIRECTIONAL: 'BIDIRECTIONAL',
} as const;
export type ConnectorRoleValue = (typeof ConnectorRole)[keyof typeof ConnectorRole] | (string & {});

export const CatalogAppCategory = {
  API: 'API',
  CRM: 'CRM',
  BILLING: 'BILLING',
  MESSAGING: 'MESSAGING',
  STORAGE: 'STORAGE',
  SANDBOX: 'SANDBOX',
  ITSM: 'ITSM',
} as const;
export type CatalogAppCategoryValue =
  | (typeof CatalogAppCategory)[keyof typeof CatalogAppCategory]
  | (string & {});

export const ConnectorPropertyType = {
  SHORT_TEXT: 'shortText',
  SECRET_TEXT: 'secretText',
  NUMBER: 'number',
  BOOLEAN: 'boolean',
  DROPDOWN: 'dropdown',
  OAUTH: 'oauth',
} as const;
export type ConnectorPropertyTypeValue =
  | (typeof ConnectorPropertyType)[keyof typeof ConnectorPropertyType]
  | (string & {});

export const BatchManifestStatus = {
  INGESTED: 'INGESTED',
  PROCESSING: 'PROCESSING',
  COMPLETED: 'COMPLETED',
  FAILED: 'FAILED',
  QUARANTINED: 'QUARANTINED',
} as const;
export type BatchManifestStatusValue =
  | (typeof BatchManifestStatus)[keyof typeof BatchManifestStatus]
  | (string & {});

export const PriorityLane = {
  P0_CRITICAL: 'P0_CRITICAL',
  P1_LIVE: 'P1_LIVE',
  P2_BULK_REPLAY: 'P2_BULK_REPLAY',
} as const;
export type PriorityLaneValue = (typeof PriorityLane)[keyof typeof PriorityLane] | (string & {});

export const CimQualityStatus = {
  VALID: 'VALID',
  ESTIMATED_VEE: 'ESTIMATED_VEE',
  ESTIMATED_MANUAL: 'ESTIMATED_MANUAL',
  DST_AMBIGUOUS: 'DST_AMBIGUOUS',
  POWER_DOWN: 'POWER_DOWN',
  QUARANTINED_SPIKE: 'QUARANTINED_SPIKE',
} as const;
export type CimQualityStatusValue =
  | (typeof CimQualityStatus)[keyof typeof CimQualityStatus]
  | (string & {});

export const TariffBucket = {
  PEAK: 'PEAK',
  SHOULDER: 'SHOULDER',
  OFF_PEAK: 'OFF_PEAK',
} as const;
export type TariffBucketValue = (typeof TariffBucket)[keyof typeof TariffBucket] | (string & {});
