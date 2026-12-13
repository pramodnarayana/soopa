import { EDI_DOC_TYPE_LABELS } from '../constants';

export { formatRelativeTime, formatUtcTimestamp } from '@soopa/ui/lib/date-time';
export { formatLocalTimeRangeChip as formatTimeWindowChip } from '@soopa/ui/lib/time-series';

import type {
  BusinessJsonDetail,
  EdiDirection,
  EdiJsonDetail,
  ReplayCheckpoint,
  ReplayTrigger,
  TimeRangePreset,
  TraceEventItem,
  TraceLineageItem,
  TransactionDetailResponse,
  TransactionOverallStatus,
  TransactionStageState,
} from '../types';

export type TransactionDetailTab =
  | 'document'
  | 'business_json'
  | 'edi_json'
  | 'raw_edi'
  | 'delivery'
  | 'timeline';

export interface DocumentSlot {
  readonly docIndex: number;
  readonly ediJson: EdiJsonDetail | null;
  readonly businessJson: BusinessJsonDetail | null;
  readonly labelDoc: EdiJsonDetail | BusinessJsonDetail;
}

export interface DetailPipelineStage {
  readonly id: 'ingest' | 'transform' | 'route' | 'deliver';
  readonly label: string;
  readonly subtitle: string;
  readonly state: TransactionStageState;
  readonly timestamp: string | null;
  readonly durationMs?: number | null;
  readonly targetTab: TransactionDetailTab;
}

export interface TransactionFailureInfo {
  readonly stageLabel: string;
  readonly errorCode: string | null;
  readonly message: string;
  readonly recommendedCheckpoint: ReplayCheckpoint;
}

export interface EditableArtifactInfo {
  readonly language: 'edi' | 'json';
  readonly label: string;
  readonly initialContent: string;
}

const PRIORITY_REF_KEYS = [
  'shipment_id',
  'load_number',
  'po_number',
  'order_number',
  'invoice_number',
  'bol_number',
  'pro_number',
  'reference_number',
  'control_number',
] as const;

export function getTransactionDocLabel(docType: string | null | undefined): string | null {
  if (!docType) return null;
  return EDI_DOC_TYPE_LABELS[docType.toUpperCase()] ?? EDI_DOC_TYPE_LABELS[docType] ?? null;
}

export function extractBusinessReferenceFromMetadata(
  metadata: Record<string, unknown> | null | undefined,
): string | null {
  if (!metadata) return null;

  const coerce = (val: unknown): string | null => {
    if (typeof val === 'string') {
      const trimmed = val.trim();
      return trimmed.length > 0 ? trimmed : null;
    }
    if (typeof val === 'number' && Number.isFinite(val)) {
      return String(val);
    }
    if (Array.isArray(val)) {
      for (const item of val) {
        const coerced = coerce(item);
        if (coerced) return coerced;
      }
    }
    return null;
  };

  for (const key of PRIORITY_REF_KEYS) {
    if (key in metadata) {
      const ref = coerce(metadata[key]);
      if (ref) return ref;
    }
  }

  for (const [key, val] of Object.entries(metadata)) {
    if (key.startsWith('_')) continue;
    const ref = coerce(val);
    if (ref) return ref;
  }

  return null;
}

export function extractPublicBusinessMetadata(
  metadata: Record<string, unknown> | null | undefined,
): readonly { readonly key: string; readonly label: string; readonly value: string }[] {
  if (!metadata) return [];
  const entries: { key: string; label: string; value: string }[] = [];
  for (const [key, val] of Object.entries(metadata)) {
    if (key.startsWith('_') || val === null || val === undefined) continue;
    const formatted =
      typeof val === 'string'
        ? val.trim()
        : typeof val === 'number' || typeof val === 'boolean'
          ? String(val)
          : Array.isArray(val)
            ? val
                .filter((item) => item !== null && item !== undefined && String(item).trim() !== '')
                .map((item) => (typeof item === 'object' ? JSON.stringify(item) : String(item)))
                .join(', ')
            : JSON.stringify(val);
    if (!formatted) continue;
    const label = key.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
    entries.push({ key, label, value: formatted });
  }
  return entries;
}

export function getDetailDirection(detail: TransactionDetailResponse): EdiDirection {
  const raw = (
    detail.edi_message?.direction ??
    detail.edi_json[0]?.direction ??
    detail.business_json[0]?.direction ??
    'INBOUND'
  ).toUpperCase();
  return raw === 'OUTBOUND' ? 'OUTBOUND' : 'INBOUND';
}

export function getDetailOverallStatus(
  detail: TransactionDetailResponse,
): TransactionOverallStatus {
  return detail.overall_status;
}

export function deriveDetailPipelineStages(
  detail: TransactionDetailResponse,
): readonly DetailPipelineStage[] {
  const direction = getDetailDirection(detail);
  const msg = detail.edi_message;
  const jsons = detail.edi_json;
  const bJsons = detail.business_json;
  const primaryJson = jsons[0] ?? bJsons[0];
  const jsonCount = Math.max(jsons.length, bJsons.length);
  const gateways = detail.api_gateway;
  const latestGw = gateways[gateways.length - 1] ?? null;

  const ingestState = detail.ingest_status;
  const transformState = detail.transform_status;
  const deliverState = detail.delivery_status;

  if (direction === 'OUTBOUND') {
    const routeState: TransactionStageState =
      transformState === 'FAILED'
        ? 'SKIPPED'
        : detail.trading_partner_name || msg?.trading_partner_id || primaryJson?.trading_partner_id
          ? 'COMPLETED'
          : transformState === 'COMPLETED'
            ? 'COMPLETED'
            : 'PENDING';

    return [
      {
        id: 'ingest',
        label: 'Ingested',
        subtitle:
          bJsons.length > 0 && jsons.length === 0 ? 'Outbound Business JSON' : 'Outbound API JSON',
        state: ingestState,
        timestamp: primaryJson?.created_at ?? msg?.created_at ?? null,
        targetTab: bJsons.length > 0 ? 'business_json' : 'edi_json',
      },
      {
        id: 'transform',
        label: 'Transformed',
        subtitle: msg?.format_standard
          ? `${msg.format_standard.toUpperCase()} EDI`
          : 'EDI Generated',
        state: transformState,
        timestamp: msg?.created_at ?? null,
        durationMs: detail.stage_timings?.transform_duration_ms ?? null,
        targetTab: 'raw_edi',
      },
      {
        id: 'route',
        label: 'Routed',
        subtitle: detail.trading_partner_name ?? 'Partner Dispatch',
        state: routeState,
        timestamp: msg?.created_at ?? primaryJson?.updated_at ?? null,
        targetTab: 'document',
      },
      {
        id: 'deliver',
        label: 'Delivered',
        subtitle:
          msg?.connection_type && msg.connection_type !== 'UNKNOWN'
            ? msg.connection_type
            : 'Partner Transport',
        state: deliverState,
        timestamp:
          deliverState === 'COMPLETED' || deliverState === 'FAILED'
            ? (msg?.updated_at ?? null)
            : null,
        durationMs: detail.stage_timings?.delivery_duration_ms ?? null,
        targetTab: 'delivery',
      },
    ];
  }

  const routeState: TransactionStageState =
    transformState === 'FAILED'
      ? 'SKIPPED'
      : detail.trading_partner_name || primaryJson?.account_name || primaryJson?.account_id
        ? 'COMPLETED'
        : transformState === 'COMPLETED'
          ? 'COMPLETED'
          : 'PENDING';

  const hasInboundAckReceipt = (detail.ack_receipts ?? []).some((a) => a.direction === 'INBOUND');
  const isCompletedWithoutDelivery =
    detail.overall_status === 'COMPLETED' && !latestGw?.http_status_code;
  const isAckTx =
    msg?.transaction_type === '997' ||
    msg?.transaction_type === '999' ||
    msg?.transaction_type === 'CONTRL';
  const deliverLabel = isCompletedWithoutDelivery ? 'Completed' : 'Delivered';
  const deliverSubtitle = latestGw?.http_status_code
    ? `Webhook · HTTP ${latestGw.http_status_code}`
    : isCompletedWithoutDelivery
      ? hasInboundAckReceipt
        ? 'ACK Reconciled'
        : isAckTx
          ? 'ACK Stored'
          : 'Completed'
      : 'Webhook Delivery';

  return [
    {
      id: 'ingest',
      label: 'Ingested',
      subtitle:
        msg?.connection_type && msg.connection_type !== 'UNKNOWN'
          ? `${msg.connection_type} Inbound`
          : 'Raw EDI Received',
      state: ingestState,
      timestamp: msg?.created_at ?? null,
      targetTab: 'raw_edi',
    },
    {
      id: 'transform',
      label: 'Transformed',
      subtitle:
        jsonCount > 1
          ? `${jsonCount} JSON documents`
          : jsonCount === 1
            ? 'Parsed to JSON'
            : 'Awaiting parse',
      state: transformState,
      timestamp: primaryJson?.created_at ?? null,
      durationMs: detail.stage_timings?.transform_duration_ms ?? null,
      targetTab: bJsons.length > 0 ? 'business_json' : 'edi_json',
    },
    {
      id: 'route',
      label: 'Routed',
      subtitle:
        primaryJson?.account_name ??
        primaryJson?.account_id ??
        detail.trading_partner_name ??
        'Account Classification',
      state: routeState,
      timestamp: primaryJson?.updated_at ?? null,
      targetTab: 'document',
    },
    {
      id: 'deliver',
      label: deliverLabel,
      subtitle: deliverSubtitle,
      state: deliverState,
      timestamp:
        latestGw?.created_at ??
        (deliverState === 'COMPLETED' ? (primaryJson?.updated_at ?? null) : null),
      durationMs: detail.stage_timings?.delivery_duration_ms ?? null,
      targetTab: 'delivery',
    },
  ];
}

export function getDetailFailureInfo(
  detail: TransactionDetailResponse,
): TransactionFailureInfo | null {
  if (detail.overall_status !== 'FAILED') return null;

  const stageLabel =
    detail.failed_stage === 'INGEST'
      ? 'Ingested'
      : detail.failed_stage === 'TRANSFORM'
        ? 'Transformed'
        : 'Delivered';
  const recommendedCheckpoint: ReplayCheckpoint =
    detail.failed_stage === 'DELIVERY' ? 'DELIVERY' : 'TRANSFORM';

  return {
    stageLabel,
    errorCode: detail.error_code ?? null,
    message: detail.status_message ?? 'Transaction processing failed at this stage.',
    recommendedCheckpoint,
  };
}

export function getDetailHeaderTitle(detail: TransactionDetailResponse, traceId: string): string {
  const primaryJson = detail.edi_json[0] ?? detail.business_json[0];
  const docType = primaryJson?.transaction_type ?? detail.edi_message?.transaction_type;
  const docLabel = docType ? getTransactionDocLabel(docType) : null;
  const fileName = detail.edi_message?.file_name?.trim() || null;
  const businessRef =
    extractBusinessReferenceFromMetadata(primaryJson?.business_metadata) ??
    fileName ??
    detail.edi_message?.interchange_control_no ??
    null;

  if (docType && businessRef) {
    return docLabel ? `${docType} · ${docLabel} · ${businessRef}` : `${docType} · ${businessRef}`;
  }
  if (docType) {
    return docLabel ? `${docType} · ${docLabel}` : `EDI ${docType}`;
  }
  if (businessRef) {
    return businessRef;
  }
  return `Transaction ${traceId.slice(0, 12)}`;
}

export function getEditableArtifact(
  detail: TransactionDetailResponse,
): EditableArtifactInfo | null {
  if (detail.edi_message?.edi_data) {
    return {
      language: 'edi',
      label: 'Raw EDI Payload',
      initialContent: detail.edi_message.edi_data,
    };
  }
  if (getDetailDirection(detail) !== 'OUTBOUND') {
    return null;
  }
  if (detail.business_json[0]?.payload) {
    return {
      language: 'json',
      label: 'Business JSON Payload',
      initialContent: JSON.stringify(detail.business_json[0].payload, null, 2),
    };
  }
  if (detail.edi_json[0]?.payload) {
    return {
      language: 'json',
      label: 'JSON Payload',
      initialContent: JSON.stringify(detail.edi_json[0].payload, null, 2),
    };
  }
  return null;
}

export function resolveSlotEditTargetTab(
  detail: TransactionDetailResponse,
  selectedDocIndex: number,
  activeTab: TransactionDetailTab,
): TransactionDetailTab | null {
  if (detail.edi_message?.edi_data) {
    return 'raw_edi';
  }
  if (getDetailDirection(detail) !== 'OUTBOUND') {
    return null;
  }
  const matchedBiz = detail.business_json.find(
    (doc, idx) => (doc.doc_index ?? idx) === selectedDocIndex,
  );
  const matchedEdi = detail.edi_json.find(
    (doc, idx) => (doc.doc_index ?? idx) === selectedDocIndex,
  );
  if (activeTab === 'business_json' && matchedBiz?.payload) return 'business_json';
  if (activeTab === 'edi_json' && matchedEdi?.payload) return 'edi_json';
  if (matchedBiz?.payload) return 'business_json';
  if (matchedEdi?.payload) return 'edi_json';
  return detail.business_json[0]?.payload
    ? 'business_json'
    : detail.edi_json[0]?.payload
      ? 'edi_json'
      : null;
}

export function computeTimeRangeAfter(
  preset: TimeRangePreset,
  now: Date = new Date(),
): string | undefined {
  if (preset === 'all') return undefined;
  const hours = preset === '6h' ? 6 : preset === '24h' ? 24 : preset === '7d' ? 24 * 7 : 24 * 30;
  return new Date(now.getTime() - hours * 60 * 60 * 1000).toISOString();
}

export function formatByteSize(bytes: number | null | undefined): string | null {
  if (bytes === null || bytes === undefined || bytes < 0) return null;
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function downloadTextFile(filename: string, content: string, mimeType: string): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export interface NormalizedLineageAttempt {
  readonly attemptNumber: number;
  readonly overallStatus: TransactionOverallStatus;
  readonly triggerLabel: string;
  readonly item: TraceLineageItem;
}

export interface LineageSummary {
  readonly attempts: readonly NormalizedLineageAttempt[];
  readonly totalCount: number;
  readonly succeededCount: number;
  readonly failedCount: number;
  readonly inProgressCount: number;
  readonly latestAttempt: NormalizedLineageAttempt | null;
  readonly latestSucceededAttempt: NormalizedLineageAttempt | null;
  readonly latestFailedAttempt: NormalizedLineageAttempt | null;
  readonly isRecovered: boolean;
  readonly isUnresolvedFailure: boolean;
}

const TRACE_EVENT_LABELS: Readonly<Record<string, string>> = {
  RECEIVED: 'Interchange Received',
  TRANSFORMATION_SUCCESSFUL: 'Transformation Succeeded',
  TRANSFORMATION_FAILED: 'Transformation Failed',
  DELIVERY_SUCCESSFUL: 'Delivery Succeeded',
  DELIVERY_ATTEMPT_FAILED: 'Delivery Attempt Retrying',
  DELIVERY_FAILED: 'Delivery Failed',
  REPLAY_TRIGGERED: 'Replay Queued',
  REPLAY_TRANSFORM: 'Replay from Transform Requested',
  REPLAY_DELIVER: 'Replay from Delivery Requested',
  MODIFY_AND_REPLAY_TRANSFORM: 'Edited & Replayed (Transform)',
  MODIFY_AND_REPLAY_DELIVER: 'Edited & Replayed (Delivery)',
  CREATED_FROM_MODIFICATION: 'Created from Payload Edit',
  MODIFIED_AND_REPLAYED: 'Modified & Replayed',
  ACK_RECONCILED: 'Functional ACK Reconciled',
  ACK_STORED_UNMATCHED: 'Functional ACK Stored (Unmatched)',
};

export function isSucceededOverallStatus(status: TransactionOverallStatus): boolean {
  return status === 'DELIVERED' || status === 'COMPLETED';
}

export function getLineageAttemptOverallStatus(item: TraceLineageItem): TransactionOverallStatus {
  if (item.overall_status) {
    return item.overall_status;
  }
  const normalized = item.status.toUpperCase();
  if (normalized === 'FAILED' || normalized === 'ERROR' || normalized.endsWith('_FAILED')) {
    return 'FAILED';
  }
  if (normalized === 'COMPLETED') {
    return 'COMPLETED';
  }
  const hasAckTerminalEvent = item.events.some((ev) => {
    const type = ev.event_type.toUpperCase();
    return type === 'ACK_RECONCILED' || type === 'ACK_STORED_UNMATCHED';
  });
  if (
    normalized === 'SUCCESS' &&
    item.http_status_code == null &&
    !item.mdn_id &&
    hasAckTerminalEvent
  ) {
    return 'COMPLETED';
  }
  if (normalized === 'DELIVERED' || normalized === 'SUCCESS' || normalized === 'PROCESSED') {
    return 'DELIVERED';
  }
  return 'IN_PROGRESS';
}

export function formatReplayTriggerLabel(trigger: ReplayTrigger, replayCount: number): string {
  if (trigger === 'MODIFIED') return 'Edit & Replay';
  if (replayCount === 0 || trigger === 'ORIGINAL') return 'Original';
  switch (trigger) {
    case 'TRANSFORM':
      return 'Replay · Transform';
    case 'DELIVERY':
      return 'Replay · Delivery';
  }
}

export function formatTraceEventLabel(eventType: string): string {
  const mapped = TRACE_EVENT_LABELS[eventType.toUpperCase()];
  if (mapped) return mapped;
  return eventType
    .toLowerCase()
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export function isFailureTraceEvent(eventType: string): boolean {
  const upper = eventType.toUpperCase();
  return upper.includes('FAILED') || upper.includes('FAILURE');
}

export function filterVisibleTimelineEvents(
  events: readonly TraceEventItem[],
  overallStatus: TransactionOverallStatus,
): readonly TraceEventItem[] {
  if (!isSucceededOverallStatus(overallStatus)) {
    return events;
  }
  return events.filter((ev) => !isFailureTraceEvent(ev.event_type));
}

export function summarizeLineageAttempts(lineage: readonly TraceLineageItem[]): LineageSummary {
  const attempts: NormalizedLineageAttempt[] = lineage.map((item, idx) => {
    const overallStatus = getLineageAttemptOverallStatus(item);
    return {
      attemptNumber: idx + 1,
      overallStatus,
      triggerLabel: formatReplayTriggerLabel(item.replay_trigger, item.replay_count),
      item,
    };
  });

  let succeededCount = 0;
  let failedCount = 0;
  let inProgressCount = 0;
  let latestSucceededAttempt: NormalizedLineageAttempt | null = null;
  let latestFailedAttempt: NormalizedLineageAttempt | null = null;

  for (const attempt of attempts) {
    if (isSucceededOverallStatus(attempt.overallStatus)) {
      succeededCount += 1;
      latestSucceededAttempt = attempt;
    } else if (attempt.overallStatus === 'FAILED') {
      failedCount += 1;
      latestFailedAttempt = attempt;
    } else {
      inProgressCount += 1;
    }
  }

  const latestAttempt = attempts[attempts.length - 1] ?? null;
  const isRecovered =
    failedCount > 0 &&
    latestAttempt !== null &&
    isSucceededOverallStatus(latestAttempt.overallStatus);
  const isUnresolvedFailure =
    failedCount > 0 && latestAttempt !== null && latestAttempt.overallStatus === 'FAILED';

  return {
    attempts,
    totalCount: attempts.length,
    succeededCount,
    failedCount,
    inProgressCount,
    latestAttempt,
    latestSucceededAttempt,
    latestFailedAttempt,
    isRecovered,
    isUnresolvedFailure,
  };
}

export function formatDurationMs(
  durationMs: number | null | undefined,
  options?: { readonly isInProgress?: boolean },
): string | null {
  if (durationMs === null || durationMs === undefined || !Number.isFinite(durationMs)) {
    return options?.isInProgress ? 'In progress' : null;
  }
  const safeMs = Math.max(0, Math.round(durationMs));
  if (safeMs < 1000) {
    return `${safeMs} ms`;
  }
  if (safeMs < 60_000) {
    return `${(safeMs / 1000).toFixed(2)} s`;
  }
  const totalSeconds = Math.floor(safeMs / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const remainingSeconds = totalSeconds % 60;
  return `${minutes}m ${remainingSeconds}s`;
}

export function computeAttemptElapsedMs(
  createdAt?: string | null,
  updatedAt?: string | null,
  status?: TransactionOverallStatus,
): number | null {
  if (!createdAt || !updatedAt || status === 'IN_PROGRESS') return null;
  const start = Date.parse(createdAt);
  const end = Date.parse(updatedAt);
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return null;
  return end - start;
}
