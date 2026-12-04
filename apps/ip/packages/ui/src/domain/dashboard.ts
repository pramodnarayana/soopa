import type { IpTraceLineageItem } from './trace';

export type IpDashboardWindow = '6h' | '24h' | '7d' | '30d';
export type IpBucketGranularity = '15m' | 'hour' | 'day';

export const IP_UNKNOWN_ENTITY_TYPE = 'UNKNOWN';
export const IP_OTHER_ENTITY_TYPE = 'OTHER';

export interface IpStageFailureBreakdown {
  readonly ingest: number;
  readonly replica: number;
  readonly normalize: number;
  readonly hydrate: number;
  readonly dispatch: number;
}

export interface IpDashboardKpis {
  readonly totalTraces: number;
  readonly succeededTraces: number;
  readonly failedTraces: number;
  readonly inProgressTraces: number;
  readonly stalledTraces: number;
  readonly replayedTraces: number;
  readonly successRatePct: number | null;
  readonly activeConnections: number;
  readonly attentionConnections: number;
  readonly activeStitches: number;
  readonly failedByStage: IpStageFailureBreakdown;
}

export interface IpBucketEntityTypeCount {
  readonly entityType: string;
  readonly count: number;
}

export interface IpVolumeSeriesBucket {
  readonly bucketStart: string;
  readonly bucketEnd: string;
  readonly total: number;
  readonly succeeded: number;
  readonly failed: number;
  readonly inProgress: number;
  readonly byEntityType: readonly IpBucketEntityTypeCount[];
}

export interface IpEntityTypeBreakdownItem {
  readonly entityType: string;
  readonly totalCount: number;
  readonly succeededCount: number;
  readonly failedCount: number;
  readonly inProgressCount: number;
}

export interface IpDashboardSummary {
  readonly window: IpDashboardWindow;
  readonly granularity: IpBucketGranularity;
  readonly windowStart: string;
  readonly windowEnd: string;
  readonly stalledThresholdMinutes: number;
  readonly kpis: IpDashboardKpis;
  readonly volumeSeries: readonly IpVolumeSeriesBucket[];
  readonly entityTypes: readonly IpEntityTypeBreakdownItem[];
  readonly attentionTraces: readonly IpTraceLineageItem[];
  readonly recentTraces: readonly IpTraceLineageItem[];
}
