import { EDI_DOC_TYPE_LABELS } from '../constants';

export { formatRelativeTime, formatUtcTimestamp } from '@soopa/ui/lib/date-time';
export { formatLocalTimeRangeChip as formatTimeWindowChip } from '@soopa/ui/lib/time-series';

import type {
  EdiDirection,
  ReplayCheckpoint,
  TimeRangePreset,
  TransactionDetailResponse,
  TransactionOverallStatus,
  TransactionStageState,
} from '../types';

export type TransactionDetailTab = 'summary' | 'raw_edi' | 'json' | 'delivery' | 'timeline';

export interface DetailPipelineStage {
  readonly id: 'ingest' | 'transform' | 'route' | 'deliver';
  readonly label: string;
  readonly subtitle: string;
  readonly state: TransactionStageState;
  readonly timestamp: string | null;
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

const FAILED_STATUSES = new Set(['FAILED', 'ERROR']);
const DELIVERED_STATUSES = new Set(['DELIVERED', 'SUCCESS']);
const TRANSFORMED_OR_LATER = new Set(['TRANSFORMED', 'PENDING_DELIVERY', 'DELIVERED', 'SUCCESS']);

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
    'INBOUND'
  ).toUpperCase();
  return raw === 'OUTBOUND' ? 'OUTBOUND' : 'INBOUND';
}

export function getDetailOverallStatus(
  detail: TransactionDetailResponse,
): TransactionOverallStatus {
  const stages = deriveDetailPipelineStages(detail);
  if (stages.some((s) => s.state === 'FAILED')) {
    return 'FAILED';
  }
  const delivery = stages.find((s) => s.id === 'deliver');
  if (delivery?.state === 'COMPLETED') {
    return 'DELIVERED';
  }
  return 'IN_PROGRESS';
}

export function deriveDetailPipelineStages(
  detail: TransactionDetailResponse,
): readonly DetailPipelineStage[] {
  const direction = getDetailDirection(detail);
  const msg = detail.edi_message;
  const jsons = detail.edi_json;
  const gateways = detail.api_gateway;

  const msgStatus = msg?.status?.toUpperCase() ?? null;
  const anyJsonFailed = jsons.some((j) => FAILED_STATUSES.has(j.status?.toUpperCase() ?? ''));
  const allJsonDelivered =
    jsons.length > 0 && jsons.every((j) => DELIVERED_STATUSES.has(j.status?.toUpperCase() ?? ''));
  const jsonStatus =
    jsons.length === 0
      ? null
      : anyJsonFailed
        ? 'FAILED'
        : allJsonDelivered
          ? 'DELIVERED'
          : (jsons[0]?.status?.toUpperCase() ?? null);

  const latestGw = gateways[gateways.length - 1] ?? null;
  // Latest gateway receipt status governs delivery outcome so retried webhooks that succeed
  // reflect DELIVERED rather than staying stuck as FAILED.
  const gwStatus = latestGw?.status?.toUpperCase() ?? null;

  if (direction === 'OUTBOUND') {
    const ingestState: TransactionStageState =
      jsonStatus !== null || msgStatus !== null ? 'COMPLETED' : 'PENDING';
    const transformState: TransactionStageState =
      msgStatus !== null || (jsonStatus !== null && TRANSFORMED_OR_LATER.has(jsonStatus))
        ? 'COMPLETED'
        : jsonStatus !== null && FAILED_STATUSES.has(jsonStatus)
          ? 'FAILED'
          : 'PENDING';
    const routeState: TransactionStageState =
      transformState === 'FAILED'
        ? 'SKIPPED'
        : detail.trading_partner_name || msg?.trading_partner_id || jsons[0]?.trading_partner_id
          ? 'COMPLETED'
          : transformState === 'COMPLETED'
            ? 'COMPLETED'
            : 'PENDING';
    const deliverState: TransactionStageState =
      transformState === 'FAILED'
        ? 'SKIPPED'
        : msgStatus !== null && FAILED_STATUSES.has(msgStatus)
          ? 'FAILED'
          : msgStatus !== null && DELIVERED_STATUSES.has(msgStatus)
            ? 'COMPLETED'
            : 'PENDING';

    return [
      {
        id: 'ingest',
        label: 'Ingested',
        subtitle: 'Outbound API JSON',
        state: ingestState,
        timestamp: jsons[0]?.created_at ?? msg?.created_at ?? null,
        targetTab: 'json',
      },
      {
        id: 'transform',
        label: 'Transformed',
        subtitle: msg?.format_standard
          ? `${msg.format_standard.toUpperCase()} EDI`
          : 'EDI Generated',
        state: transformState,
        timestamp: msg?.created_at ?? null,
        targetTab: 'raw_edi',
      },
      {
        id: 'route',
        label: 'Routed',
        subtitle: detail.trading_partner_name ?? 'Partner Dispatch',
        state: routeState,
        timestamp: msg?.created_at ?? jsons[0]?.updated_at ?? null,
        targetTab: 'summary',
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
        targetTab: 'delivery',
      },
    ];
  }

  const ingestState: TransactionStageState =
    msgStatus !== null || jsonStatus !== null ? 'COMPLETED' : 'PENDING';
  const transformState: TransactionStageState =
    jsonStatus !== null
      ? 'COMPLETED'
      : msgStatus !== null && FAILED_STATUSES.has(msgStatus)
        ? 'FAILED'
        : 'PENDING';
  const routeState: TransactionStageState =
    transformState === 'FAILED'
      ? 'SKIPPED'
      : detail.trading_partner_name || jsons[0]?.account_name || jsons[0]?.account_id
        ? 'COMPLETED'
        : transformState === 'COMPLETED'
          ? 'COMPLETED'
          : 'PENDING';
  const deliverState: TransactionStageState =
    transformState === 'FAILED'
      ? 'SKIPPED'
      : (gwStatus !== null && FAILED_STATUSES.has(gwStatus)) ||
          (jsonStatus !== null && FAILED_STATUSES.has(jsonStatus))
        ? 'FAILED'
        : (gwStatus !== null && DELIVERED_STATUSES.has(gwStatus)) ||
            (jsonStatus !== null && DELIVERED_STATUSES.has(jsonStatus))
          ? 'COMPLETED'
          : 'PENDING';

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
        jsons.length > 1
          ? `${jsons.length} JSON documents`
          : jsons.length === 1
            ? 'Parsed to JSON'
            : 'Awaiting parse',
      state: transformState,
      timestamp: jsons[0]?.created_at ?? null,
      targetTab: 'json',
    },
    {
      id: 'route',
      label: 'Routed',
      subtitle:
        jsons[0]?.account_name ??
        jsons[0]?.account_id ??
        detail.trading_partner_name ??
        'Account Classification',
      state: routeState,
      timestamp: jsons[0]?.updated_at ?? null,
      targetTab: 'summary',
    },
    {
      id: 'deliver',
      label: 'Delivered',
      subtitle: latestGw?.http_status_code
        ? `Webhook · HTTP ${latestGw.http_status_code}`
        : 'Webhook Delivery',
      state: deliverState,
      timestamp:
        latestGw?.created_at ??
        (deliverState === 'COMPLETED' ? (jsons[0]?.updated_at ?? null) : null),
      targetTab: 'delivery',
    },
  ];
}

export function getDetailFailureInfo(
  detail: TransactionDetailResponse,
): TransactionFailureInfo | null {
  const stages = deriveDetailPipelineStages(detail);
  const failedStage = stages.find((s) => s.state === 'FAILED');
  if (!failedStage) return null;

  const failedGw = detail.api_gateway.find((g) =>
    FAILED_STATUSES.has(g.status?.toUpperCase() ?? ''),
  );
  const failedJson = detail.edi_json.find((j) =>
    FAILED_STATUSES.has(j.status?.toUpperCase() ?? ''),
  );
  const msg = detail.edi_message;

  const errorCode = failedGw?.error_code ?? failedJson?.error_code ?? msg?.error_code ?? null;
  const message =
    failedJson?.status_message ??
    msg?.status_message ??
    (failedGw?.http_status_code
      ? `Webhook delivery failed with HTTP ${failedGw.http_status_code}.`
      : null) ??
    'Transaction processing failed at this stage.';

  const recommendedCheckpoint: ReplayCheckpoint =
    failedStage.id === 'deliver' ? 'DELIVERY' : 'TRANSFORM';

  return {
    stageLabel: failedStage.label,
    errorCode,
    message,
    recommendedCheckpoint,
  };
}

export function getDetailHeaderTitle(detail: TransactionDetailResponse, traceId: string): string {
  const docType = detail.edi_json[0]?.transaction_type ?? detail.edi_message?.transaction_type;
  const businessRef =
    extractBusinessReferenceFromMetadata(detail.edi_json[0]?.business_metadata) ??
    detail.edi_message?.interchange_control_no ??
    null;

  if (docType && businessRef) {
    return `${docType} · ${businessRef}`;
  }
  if (docType) {
    const label = getTransactionDocLabel(docType);
    return label ? `${docType} · ${label}` : `EDI ${docType}`;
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
  if (detail.edi_json[0]?.payload) {
    return {
      language: 'json',
      label: 'JSON Payload',
      initialContent: JSON.stringify(detail.edi_json[0].payload, null, 2),
    };
  }
  return null;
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
