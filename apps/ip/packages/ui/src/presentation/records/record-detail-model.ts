import type { ConnectionEntityField } from '../../domain/connection-entity';
import {
  ReplayStage,
  type ReplayStageValue,
  StitchRoutingOutcome,
  TraceStatus,
  type TraceStatusValue,
} from '../../domain/enums';
import type { IpEntityRecordPipelineStage } from '../../domain/search-params';
import type {
  GlobalEntityMapEntry,
  IpTrace,
  NormalizationRejection,
  NormalizedRecord,
  OutboundRecord,
  ReplicaRecord,
  StitchRoutingDecision,
} from '../../domain/trace';
import { isOutboundDelivered, isOutboundFailed } from '../../domain/trace-helpers';
import { formatBytesCompact } from '../shared/status-mapping';

export const REPLICA_CANONICAL_TYPE_PREFIX = 'REPLICA:';
export const INTERNAL_METADATA_KEYS: ReadonlySet<string> = new Set([
  'normalizer_id',
  'extensions',
  'canonical_id',
]);

export function stripReplicaTypePrefix(value: string): string {
  return value.startsWith(REPLICA_CANONICAL_TYPE_PREFIX)
    ? value.slice(REPLICA_CANONICAL_TYPE_PREFIX.length)
    : value;
}

export function idempotencyKeyMatchesToken(idempotencyKey: string, token: string): boolean {
  if (!idempotencyKey || !token) return false;
  if (idempotencyKey === token) return true;
  return idempotencyKey.split(/[:/_|;,]+/).includes(token);
}

export interface RecordFailureInfo {
  readonly stageLabel: string;
  readonly errorCode: string | null;
  readonly message: string;
  readonly recommendedReplayStage: ReplayStageValue;
}

export interface ScopedRecordTrace {
  readonly isMultiRecordBatch: boolean;
  readonly matchedReplica: ReplicaRecord | null;
  readonly entityMappings: readonly GlobalEntityMapEntry[];
  readonly normalizationRejections: readonly NormalizationRejection[];
  readonly stitchRoutingDecisions: readonly StitchRoutingDecision[];
  readonly isBatchSharedStitch: boolean;
  readonly outboundRecords: readonly OutboundRecord[];
  readonly isBatchSharedOutbound: boolean;
}

export interface RecordFieldEntry {
  readonly key: string;
  readonly path: string;
  readonly label: string;
  readonly dataType: string | null;
  readonly isPrimaryKey: boolean;
  readonly value: unknown;
  readonly errors: readonly string[];
}

export interface ObjectArraySection {
  readonly key: string;
  readonly path: string;
  readonly label: string;
  readonly columns: readonly string[];
  readonly rows: readonly Record<string, unknown>[];
}

export interface PrimitiveArraySection {
  readonly key: string;
  readonly path: string;
  readonly label: string;
  readonly values: readonly string[];
}

export interface NestedObjectSection {
  readonly key: string;
  readonly path: string;
  readonly label: string;
  readonly data: PartitionedRecordData;
}

export interface PartitionedRecordData {
  readonly scalarFields: readonly RecordFieldEntry[];
  readonly nestedObjects: readonly NestedObjectSection[];
  readonly objectArrays: readonly ObjectArraySection[];
  readonly primitiveArrays: readonly PrimitiveArraySection[];
}

const LONG_HEX_HASH_REGEX = /^[a-f0-9]{32,}$/i;
const ISO_TIMESTAMP_REGEX = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/;

export function formatRecordFieldLabel(key: string): string {
  return key
    .replace(/^canonical[._]/i, '')
    .replace(/^domain[._]/i, '')
    .replace(/^replica:/i, '')
    .replace(/[._]v\d+$/i, '')
    .replace(/[._]/g, ' ')
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/\b\w/g, (c) => c.toUpperCase())
    .replace(/\bId\b/g, 'ID')
    .replace(/\bPk\b/gi, 'PK')
    .replace(/\bUrl\b/gi, 'URL')
    .replace(/\bUtc\b/gi, 'UTC')
    .replace(/\bIso\b/gi, 'ISO')
    .replace(/\bApi\b/gi, 'API')
    .trim();
}

export function formatByteSize(bytes: number | null | undefined): string | null {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return null;
  return formatBytesCompact(bytes);
}

export function isRecordFieldPrimaryKey(key: string, primaryKey: readonly string[]): boolean {
  if (primaryKey.length === 0) return false;
  const pkNormalizedSet = new Set(primaryKey.map((k) => k.toLowerCase().replace(/[._]/g, '')));
  const kNorm = key.toLowerCase().replace(/[._]/g, '');
  if (pkNormalizedSet.has(kNorm)) return true;
  if (
    pkNormalizedSet.has('id') &&
    (kNorm === 'id' || kNorm === 'sourceid' || kNorm === 'recordid')
  ) {
    return true;
  }
  const kLower = key.toLowerCase();
  for (const pk of primaryKey) {
    const tokens = pk
      .toLowerCase()
      .split(/[^a-z0-9]+/)
      .filter((w) => w.length >= 3 && w !== 'id' && w !== 'key');
    if (tokens.length > 0 && tokens.every((token) => kLower.includes(token))) {
      return true;
    }
  }
  return false;
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isHumanReadableIdentifier(value: unknown): value is string {
  if (typeof value !== 'string') return false;
  const trimmed = value.trim();
  if (trimmed.length === 0 || trimmed.length > 64) return false;
  if (LONG_HEX_HASH_REGEX.test(trimmed)) return false;
  if (ISO_TIMESTAMP_REGEX.test(trimmed)) return false;
  return true;
}

export function resolveRecordDisplayTitle(
  record: NormalizedRecord,
  primaryKey: readonly string[],
  entityDisplayName: string,
): string {
  const data = isPlainRecord(record.canonicalData) ? record.canonicalData : {};

  for (const key of Object.keys(data)) {
    const val = data[key];
    if (isRecordFieldPrimaryKey(key, primaryKey) && isHumanReadableIdentifier(val)) {
      return val.trim();
    }
  }

  for (const key of Object.keys(data)) {
    const lower = key.toLowerCase();
    const val = data[key];
    if (
      (lower.includes('name') ||
        lower.includes('number') ||
        lower.includes('code') ||
        lower.includes('serial') ||
        lower.endsWith('_id')) &&
      isHumanReadableIdentifier(val)
    ) {
      return val.trim();
    }
  }

  if (isHumanReadableIdentifier(record.sourceId)) {
    return record.sourceId.trim();
  }

  return entityDisplayName;
}

function buildFieldErrorLookup(
  rejections: readonly NormalizationRejection[],
): ReadonlyMap<string, readonly string[]> {
  const map = new Map<string, string[]>();
  for (const rej of rejections) {
    if (!rej.fieldPath) continue;
    const normalized = rej.fieldPath.replace(/^\$\.?/, '').trim();
    if (!normalized) continue;
    const msg = `[${rej.reasonCode}] ${rej.detail}`;
    const existing = map.get(normalized) ?? [];
    existing.push(msg);
    map.set(normalized, existing);
    const leaf = normalized.split('.').pop();
    if (leaf && leaf !== normalized) {
      const leafExisting = map.get(leaf) ?? [];
      leafExisting.push(msg);
      map.set(leaf, leafExisting);
    }
  }
  return map;
}

function partitionObjectRecursive(
  obj: Record<string, unknown>,
  prefixPath: string,
  schemaTypeByKey: ReadonlyMap<string, string>,
  primaryKey: readonly string[],
  errorLookup: ReadonlyMap<string, readonly string[]>,
  depth: number,
): PartitionedRecordData {
  const scalarFields: RecordFieldEntry[] = [];
  const nestedObjects: NestedObjectSection[] = [];
  const objectArrays: ObjectArraySection[] = [];
  const primitiveArrays: PrimitiveArraySection[] = [];

  const keys = Object.keys(obj).filter((key) => depth > 0 || !INTERNAL_METADATA_KEYS.has(key));
  const sortedKeys =
    depth === 0
      ? [...keys].sort((a, b) => {
          const aPk = isRecordFieldPrimaryKey(a, primaryKey);
          const bPk = isRecordFieldPrimaryKey(b, primaryKey);
          if (aPk && !bPk) return -1;
          if (!aPk && bPk) return 1;
          return 0;
        })
      : keys;

  for (const key of sortedKeys) {
    const value = obj[key];
    const path = prefixPath ? `${prefixPath}.${key}` : key;
    const label = formatRecordFieldLabel(key);
    const errors = errorLookup.get(path) ?? errorLookup.get(key) ?? [];

    if (Array.isArray(value)) {
      if (value.length === 0) {
        scalarFields.push({
          key,
          path,
          label,
          dataType: schemaTypeByKey.get(key) ?? 'array',
          isPrimaryKey: depth === 0 && isRecordFieldPrimaryKey(key, primaryKey),
          value: null,
          errors,
        });
      } else if (value.every((item): item is Record<string, unknown> => isPlainRecord(item))) {
        const colSet = new Set<string>();
        for (const row of value) {
          for (const k of Object.keys(row)) {
            colSet.add(k);
          }
        }
        objectArrays.push({
          key,
          path,
          label,
          columns: Array.from(colSet),
          rows: value,
        });
      } else {
        primitiveArrays.push({
          key,
          path,
          label,
          values: value.map((item) =>
            typeof item === 'object' && item !== null ? JSON.stringify(item) : String(item),
          ),
        });
      }
      continue;
    }

    if (isPlainRecord(value) && depth < 4) {
      nestedObjects.push({
        key,
        path,
        label,
        data: partitionObjectRecursive(value, path, schemaTypeByKey, [], errorLookup, depth + 1),
      });
      continue;
    }

    scalarFields.push({
      key,
      path,
      label,
      dataType: schemaTypeByKey.get(key) ?? schemaTypeByKey.get(key.toLowerCase()) ?? null,
      isPrimaryKey: depth === 0 && isRecordFieldPrimaryKey(key, primaryKey),
      value,
      errors,
    });
  }

  return {
    scalarFields,
    nestedObjects,
    objectArrays,
    primitiveArrays,
  };
}

export function partitionRecordAttributes(
  record: NormalizedRecord,
  fields: readonly ConnectionEntityField[] = [],
  primaryKey: readonly string[] = [],
  rejections: readonly NormalizationRejection[] = [],
): PartitionedRecordData {
  const schemaTypeByKey = new Map<string, string>();
  for (const field of fields) {
    schemaTypeByKey.set(field.name, field.dataType);
    schemaTypeByKey.set(field.name.toLowerCase(), field.dataType);
  }
  const errorLookup = buildFieldErrorLookup(rejections);
  const rawObj = isPlainRecord(record.canonicalData) ? record.canonicalData : {};
  return partitionObjectRecursive(rawObj, '', schemaTypeByKey, primaryKey, errorLookup, 0);
}

export function convertReplicaToNormalizedRecord(replica: ReplicaRecord): NormalizedRecord {
  return {
    id: replica.id,
    tenantId: replica.tenantId,
    connectionId: replica.connectionId,
    canonicalType: `${REPLICA_CANONICAL_TYPE_PREFIX}${replica.stream}`,
    sourceId:
      replica.primaryKeyValues.length > 0
        ? replica.primaryKeyValues.map(String).join(':')
        : replica.recordKey,
    canonicalData: replica.data,
    traceId: replica.traceId,
    correlationId: replica.correlationId,
    parentTraceId: replica.parentTraceId,
    originalTraceId: replica.originalTraceId,
    replayCount: replica.replayCount,
    normalizedAt: replica.updatedAt,
  };
}

function replicaMatchesRecord(replica: ReplicaRecord, record: NormalizedRecord): boolean {
  if (replica.id === record.id) {
    return true;
  }
  const joinedPk = replica.primaryKeyValues.map(String).join(':');
  if (joinedPk.length > 0 && joinedPk === record.sourceId) {
    return true;
  }
  return replica.recordKey === record.sourceId;
}

function collectSharedBatchCorrelationIds(trace: IpTrace): ReadonlySet<string> {
  const shared = new Set<string>();
  shared.add(trace.traceId);
  if (trace.inboundRecord?.correlationId) {
    shared.add(trace.inboundRecord.correlationId);
  }
  const counts = new Map<string, number>();
  const batchSource = trace.canonicalRefs.length > 0 ? trace.canonicalRefs : trace.replicaRecords;
  for (const item of batchSource) {
    const corr = item.correlationId;
    if (!corr) continue;
    const next = (counts.get(corr) ?? 0) + 1;
    counts.set(corr, next);
    if (next > 1) {
      shared.add(corr);
    }
  }
  return shared;
}

function correlationMatchesRecord(
  candidateCorrelationId: string | null | undefined,
  record: NormalizedRecord,
  sharedBatchCorrelationIds: ReadonlySet<string>,
  mappingCanonicalIds: ReadonlySet<string>,
): boolean {
  if (!candidateCorrelationId) return false;
  if (
    record.correlationId &&
    candidateCorrelationId === record.correlationId &&
    !sharedBatchCorrelationIds.has(candidateCorrelationId)
  ) {
    return true;
  }
  if (mappingCanonicalIds.has(candidateCorrelationId)) {
    return true;
  }
  if (
    record.sourceId &&
    candidateCorrelationId === record.sourceId &&
    !sharedBatchCorrelationIds.has(candidateCorrelationId)
  ) {
    return true;
  }
  return false;
}

function outboundMatchesRecord(
  outbound: OutboundRecord,
  record: NormalizedRecord,
  sharedBatchCorrelationIds: ReadonlySet<string>,
  mappingCanonicalIds: ReadonlySet<string>,
): boolean {
  if (
    correlationMatchesRecord(
      outbound.correlationId,
      record,
      sharedBatchCorrelationIds,
      mappingCanonicalIds,
    )
  ) {
    return true;
  }
  if (outbound.idempotencyKey) {
    if (idempotencyKeyMatchesToken(outbound.idempotencyKey, record.id)) {
      return true;
    }
    if (idempotencyKeyMatchesToken(outbound.idempotencyKey, record.sourceId)) {
      return true;
    }
  }
  return false;
}

export function scopeTraceToRecord(
  trace: IpTrace | undefined,
  record: NormalizedRecord | null | undefined,
): ScopedRecordTrace {
  if (!trace) {
    return {
      isMultiRecordBatch: false,
      matchedReplica: null,
      entityMappings: [],
      normalizationRejections: [],
      stitchRoutingDecisions: [],
      isBatchSharedStitch: false,
      outboundRecords: [],
      isBatchSharedOutbound: false,
    };
  }

  const allDecisions = trace.stitchRoutingDecisions;
  const uniqueReplicaIds = new Set<string>([
    ...trace.replicaRecords.map((r) => r.id),
    ...trace.canonicalRefs.map((ref) => ref.replicaRecordId),
    ...trace.normalizationRejections.map((rej) => rej.replicaRecordId),
  ]);
  const isMultiRecordBatch =
    Math.max(
      trace.canonicalRefs.length,
      trace.replicaRecords.length,
      uniqueReplicaIds.size + trace.replicaRejections.length,
    ) > 1;

  if (!record) {
    return {
      isMultiRecordBatch,
      matchedReplica: isMultiRecordBatch ? null : (trace.replicaRecords[0] ?? null),
      entityMappings: trace.entityMappings,
      normalizationRejections: trace.normalizationRejections,
      stitchRoutingDecisions: allDecisions,
      isBatchSharedStitch: false,
      outboundRecords: trace.outboundRecords,
      isBatchSharedOutbound: false,
    };
  }

  const matchedRef = trace.canonicalRefs.find((ref) => ref.recordId === record.id);
  const matchedReplica =
    (matchedRef
      ? trace.replicaRecords.find((rep) => rep.id === matchedRef.replicaRecordId)
      : undefined) ??
    trace.replicaRecords.find((rep) => replicaMatchesRecord(rep, record)) ??
    (!isMultiRecordBatch ? (trace.replicaRecords[0] ?? null) : null);

  const exactMappings = trace.entityMappings.filter(
    (m) => m.canonicalId === record.id || m.sourceEntityId === record.sourceId,
  );
  const entityMappings =
    exactMappings.length > 0 ? exactMappings : !isMultiRecordBatch ? trace.entityMappings : [];

  const matchedReplicaId = matchedRef?.replicaRecordId ?? matchedReplica?.id ?? null;
  const normalizationRejections = matchedReplicaId
    ? trace.normalizationRejections.filter((rej) => rej.replicaRecordId === matchedReplicaId)
    : !isMultiRecordBatch
      ? trace.normalizationRejections
      : [];

  const mappingCanonicalIds = new Set(entityMappings.map((m) => m.canonicalId));
  const sharedBatchCorrelationIds = isMultiRecordBatch
    ? collectSharedBatchCorrelationIds(trace)
    : new Set<string>([trace.traceId]);

  const exactDecisions = allDecisions.filter((d) =>
    correlationMatchesRecord(
      d.correlationId,
      record,
      sharedBatchCorrelationIds,
      mappingCanonicalIds,
    ),
  );
  const stitchRoutingDecisions =
    exactDecisions.length > 0 ? exactDecisions : !isMultiRecordBatch ? allDecisions : [];
  const isBatchSharedStitch =
    isMultiRecordBatch && stitchRoutingDecisions.length === 0 && allDecisions.length > 0;

  const exactOutbounds = trace.outboundRecords.filter((o) =>
    outboundMatchesRecord(o, record, sharedBatchCorrelationIds, mappingCanonicalIds),
  );

  if (exactOutbounds.length > 0) {
    return {
      isMultiRecordBatch,
      matchedReplica,
      entityMappings,
      normalizationRejections,
      stitchRoutingDecisions,
      isBatchSharedStitch,
      outboundRecords: exactOutbounds,
      isBatchSharedOutbound: false,
    };
  }

  if (!isMultiRecordBatch) {
    return {
      isMultiRecordBatch: false,
      matchedReplica,
      entityMappings,
      normalizationRejections,
      stitchRoutingDecisions,
      isBatchSharedStitch: false,
      outboundRecords: trace.outboundRecords,
      isBatchSharedOutbound: false,
    };
  }

  return {
    isMultiRecordBatch: true,
    matchedReplica,
    entityMappings,
    normalizationRejections,
    stitchRoutingDecisions,
    isBatchSharedStitch,
    outboundRecords: [],
    isBatchSharedOutbound: trace.outboundRecords.length > 0,
  };
}

export function resolveOverallRecordStatus(
  trace: IpTrace | undefined,
  record: NormalizedRecord | null,
  scoped?: ScopedRecordTrace,
): TraceStatusValue {
  if (record && scoped?.isMultiRecordBatch) {
    if (scoped.normalizationRejections.length > 0) {
      return TraceStatus.REJECTED;
    }
    if (scoped.outboundRecords.some(isOutboundFailed)) {
      return TraceStatus.FAILED;
    }
    if (scoped.stitchRoutingDecisions.some((d) => d.outcome === StitchRoutingOutcome.FAILED)) {
      return TraceStatus.FAILED;
    }
    if (scoped.outboundRecords.length > 0 && scoped.outboundRecords.every(isOutboundDelivered)) {
      return TraceStatus.DELIVERED;
    }
    if (
      scoped.outboundRecords.some(
        (o) => o.status === TraceStatus.RETRY_SCHEDULED || o.status === 'RATE_LIMITED',
      )
    ) {
      return TraceStatus.RETRY_SCHEDULED;
    }
    if (scoped.outboundRecords.length > 0) {
      return TraceStatus.PENDING;
    }
    return record.canonicalType.startsWith(REPLICA_CANONICAL_TYPE_PREFIX)
      ? TraceStatus.REPLICATED
      : TraceStatus.NORMALIZED;
  }

  if (trace?.status) {
    return trace.status;
  }
  if (!record) {
    return TraceStatus.PENDING;
  }
  return record.canonicalType.startsWith(REPLICA_CANONICAL_TYPE_PREFIX)
    ? TraceStatus.REPLICATED
    : TraceStatus.NORMALIZED;
}

export function getRecordFailureInfo(
  trace: IpTrace | undefined,
  scoped?: ScopedRecordTrace,
): RecordFailureInfo | null {
  if (!trace) return null;

  const isBatchRecordScoped = Boolean(scoped?.isMultiRecordBatch);

  if (!isBatchRecordScoped && trace.replicaRejections.length > 0) {
    const first = trace.replicaRejections[0];
    if (first) {
      return {
        stageLabel: 'Inbound Extraction',
        errorCode: first.reason,
        message: first.detail,
        recommendedReplayStage: ReplayStage.RETRY_INGEST,
      };
    }
  }

  const rejections = scoped ? scoped.normalizationRejections : trace.normalizationRejections;
  const firstNormRej = rejections[0];
  if (firstNormRej) {
    return {
      stageLabel: 'Normalization',
      errorCode: firstNormRej.reasonCode,
      message: firstNormRej.fieldPath
        ? `(${firstNormRej.fieldPath}) ${firstNormRej.detail}`
        : firstNormRej.detail,
      recommendedReplayStage: ReplayStage.RETRY_NORMALIZE,
    };
  }

  const decisions = scoped ? scoped.stitchRoutingDecisions : (trace.stitchRoutingDecisions ?? []);
  const failedDecision = decisions.find((d) => d.outcome === StitchRoutingOutcome.FAILED);
  if (failedDecision) {
    return {
      stageLabel: 'Stitch Routing',
      errorCode: failedDecision.stitchId,
      message: failedDecision.reason ?? 'Stitch routing failed to dispatch workflow run.',
      recommendedReplayStage: ReplayStage.RETRY_STITCH,
    };
  }

  const outbounds = scoped ? scoped.outboundRecords : trace.outboundRecords;
  const failedOutbound = outbounds.find(isOutboundFailed);
  if (failedOutbound) {
    return {
      stageLabel: `Outbound Delivery (${failedOutbound.appId})`,
      errorCode:
        failedOutbound.responseStatusCode !== null
          ? `HTTP ${failedOutbound.responseStatusCode}`
          : failedOutbound.failureCategory,
      message: failedOutbound.errorMessage ?? 'Outbound delivery failed.',
      recommendedReplayStage: ReplayStage.RETRY_DELIVER,
    };
  }

  return null;
}

export function resolveDefaultPipelineStage(
  trace: IpTrace | undefined,
  scoped?: ScopedRecordTrace,
): IpEntityRecordPipelineStage {
  if (!trace) return 'inbound';

  const outbounds = scoped ? scoped.outboundRecords : trace.outboundRecords;
  if (outbounds.some(isOutboundFailed)) return 'outbound';

  const decisions = scoped ? scoped.stitchRoutingDecisions : (trace.stitchRoutingDecisions ?? []);
  if (decisions.some((d) => d.outcome === StitchRoutingOutcome.FAILED)) {
    return 'stitch';
  }

  return 'inbound';
}
