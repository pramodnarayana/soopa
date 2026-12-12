import { StatusTone, type StatusToneValue } from '@soopa/ui';
import { formatDistanceToNowStrict, parseISO } from 'date-fns';
import {
  ConnectionStatus,
  GemMatchStatus,
  PipelineLayer,
  ReplayStage,
  type ReplayStageValue,
  StitchRunStatus,
  StitchStatus,
  SyncRunStatus,
  TraceStatus,
} from '../../domain/enums';

const CONNECTION_ERROR_STATUS = 'ERROR';

const TRACE_STATUS_TONE_MAP: Readonly<Record<string, StatusToneValue>> = {
  [TraceStatus.DELIVERED]: StatusTone.HEALTHY,
  [TraceStatus.NORMALIZED]: StatusTone.HEALTHY,
  [TraceStatus.PROCESSED]: StatusTone.HEALTHY,
  [TraceStatus.REPLICATED]: StatusTone.NEUTRAL,
  [TraceStatus.INGESTED]: StatusTone.NEUTRAL,
  [TraceStatus.RECEIVED]: StatusTone.NEUTRAL,
  [TraceStatus.UNKNOWN]: StatusTone.NEUTRAL,
  [TraceStatus.PENDING]: StatusTone.WARNING,
  [TraceStatus.RETRY_SCHEDULED]: StatusTone.WARNING,
  [TraceStatus.FAILED]: StatusTone.CRITICAL,
  [TraceStatus.REJECTED]: StatusTone.CRITICAL,
  [TraceStatus.DEAD_LETTERED]: StatusTone.CRITICAL,
};

const CONNECTION_STATUS_TONE_MAP: Readonly<Record<string, StatusToneValue>> = {
  [ConnectionStatus.ACTIVE]: StatusTone.HEALTHY,
  [ConnectionStatus.AUTH_EXPIRED]: StatusTone.WARNING,
  [ConnectionStatus.SUSPENDED]: StatusTone.WARNING,
  [ConnectionStatus.PENDING_AUTH]: StatusTone.WARNING,
  [ConnectionStatus.DISCONNECTED]: StatusTone.CRITICAL,
  [CONNECTION_ERROR_STATUS]: StatusTone.CRITICAL,
  [ConnectionStatus.DEACTIVATED]: StatusTone.NEUTRAL,
};

const SYNC_RUN_STATUS_TONE_MAP: Readonly<Record<string, StatusToneValue>> = {
  [SyncRunStatus.SUCCEEDED]: StatusTone.HEALTHY,
  [SyncRunStatus.RUNNING]: StatusTone.REPLAY,
  [SyncRunStatus.PENDING]: StatusTone.WARNING,
  [SyncRunStatus.SKIPPED_ALREADY_ACTIVE]: StatusTone.NEUTRAL,
  [SyncRunStatus.FAILED]: StatusTone.CRITICAL,
  [SyncRunStatus.CANCELLED]: StatusTone.WARNING,
};

const STITCH_STATUS_TONE_MAP: Readonly<Record<string, StatusToneValue>> = {
  [StitchStatus.ACTIVE]: StatusTone.HEALTHY,
  [StitchStatus.DRAFT]: StatusTone.WARNING,
  [StitchStatus.PAUSED]: StatusTone.NEUTRAL,
};

const STITCH_RUN_STATUS_TONE_MAP: Readonly<Record<string, StatusToneValue>> = {
  [StitchRunStatus.SUCCEEDED]: StatusTone.HEALTHY,
  [StitchRunStatus.RUNNING]: StatusTone.REPLAY,
  [StitchRunStatus.WAITING]: StatusTone.WARNING,
  [StitchRunStatus.WAITING_ON_DEPENDENCY]: StatusTone.WARNING,
  [StitchRunStatus.READY]: StatusTone.NEUTRAL,
  [StitchRunStatus.PENDING]: StatusTone.NEUTRAL,
  [StitchRunStatus.SKIPPED]: StatusTone.NEUTRAL,
  [StitchRunStatus.FAILED]: StatusTone.CRITICAL,
  [StitchRunStatus.CANCELLED]: StatusTone.NEUTRAL,
};

const GEM_MATCH_STATUS_TONE_MAP: Readonly<Record<string, StatusToneValue>> = {
  [GemMatchStatus.CONFIRMED]: StatusTone.HEALTHY,
  [GemMatchStatus.AUTO_MATCHED]: StatusTone.REPLAY,
  [GemMatchStatus.UNMATCHED]: StatusTone.WARNING,
};

const LAYER_SHORT_LABELS: Readonly<Record<string, string>> = {
  [PipelineLayer.L1_INGEST]: 'Inbound',
  [PipelineLayer.L2_REPLICA]: 'Replica',
  [PipelineLayer.L3_NORMALIZE]: 'Record',
  [PipelineLayer.L4_STITCH]: 'Stitch / Workflow',
  [PipelineLayer.L4_HYDRATE]: 'Stitch / Workflow',
  [PipelineLayer.L5_DELIVER]: 'Outbound',
};

const REPLAY_STAGE_LABELS: Readonly<Record<ReplayStageValue, string>> = {
  [ReplayStage.RETRY_INGEST]: 'Re-run Inbound',
  [ReplayStage.RETRY_NORMALIZE]: 'Re-run Processing',
  [ReplayStage.RETRY_STITCH]: 'Re-trigger Stitch / Workflow',
  [ReplayStage.RETRY_DELIVER]: 'Retry Outbound Delivery',
};

export function mapTraceStatusTone(status: string): StatusToneValue {
  return TRACE_STATUS_TONE_MAP[status] ?? StatusTone.NEUTRAL;
}

export function mapConnectionStatusTone(status: string): StatusToneValue {
  return CONNECTION_STATUS_TONE_MAP[status] ?? StatusTone.NEUTRAL;
}

const CONNECTION_STATUS_DOT_CLASS_MAP: Readonly<Record<StatusToneValue, string>> = {
  [StatusTone.HEALTHY]: 'bg-[var(--status-healthy-fg)]',
  [StatusTone.WARNING]: 'bg-[var(--status-warning-fg)]',
  [StatusTone.CRITICAL]: 'bg-[var(--status-critical-fg)]',
  [StatusTone.NEUTRAL]: 'bg-muted-foreground',
  [StatusTone.SHADOW]: 'bg-[var(--status-shadow-fg)]',
  [StatusTone.REPLAY]: 'bg-[var(--status-replay-fg)]',
};

export function mapConnectionStatusDotClass(status: string): string {
  return CONNECTION_STATUS_DOT_CLASS_MAP[mapConnectionStatusTone(status)];
}

export function mapSyncRunStatusTone(status: string): StatusToneValue {
  return SYNC_RUN_STATUS_TONE_MAP[status] ?? StatusTone.NEUTRAL;
}

export function mapStitchStatusTone(status: string): StatusToneValue {
  return STITCH_STATUS_TONE_MAP[status] ?? StatusTone.NEUTRAL;
}

export function mapStitchRunStatusTone(status: string): StatusToneValue {
  return STITCH_RUN_STATUS_TONE_MAP[status] ?? StatusTone.NEUTRAL;
}

export function mapGemMatchStatusTone(status: string): StatusToneValue {
  return GEM_MATCH_STATUS_TONE_MAP[status] ?? StatusTone.NEUTRAL;
}

export function formatLayerLabel(layer: string): string {
  return LAYER_SHORT_LABELS[layer] ?? layer;
}

export function formatReplayStageLabel(stage: ReplayStageValue): string {
  return REPLAY_STAGE_LABELS[stage];
}

export function formatRelativeTimestamp(isoValue: string | null | undefined): string {
  if (!isoValue) {
    return '—';
  }
  const parsed = parseISO(isoValue);
  if (Number.isNaN(parsed.getTime())) {
    return isoValue;
  }
  return formatDistanceToNowStrict(parsed, { addSuffix: true });
}

export function formatBytesCompact(bytes: number): string {
  if (bytes < 1_024) {
    return `${bytes} B`;
  }
  if (bytes < 1_048_576) {
    return `${(bytes / 1_024).toFixed(1)} KB`;
  }
  return `${(bytes / 1_048_576).toFixed(2)} MB`;
}

export function stringifyJsonPretty(value: unknown): string {
  if (value === null || value === undefined) {
    return 'null';
  }
  return JSON.stringify(value, null, 2);
}

export function mapTraceAuditEventTone(eventType: string): StatusToneValue {
  const upper = eventType.toUpperCase();
  if (upper.includes('FAIL') || upper.includes('ERROR') || upper.includes('REJECT')) {
    return StatusTone.CRITICAL;
  }
  if (upper.includes('COMPLETE') || upper.includes('DELIVER') || upper.includes('SUCCESS')) {
    return StatusTone.HEALTHY;
  }
  return StatusTone.NEUTRAL;
}
