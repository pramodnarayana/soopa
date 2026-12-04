import type { IpDashboardSummary } from '../../../domain/dashboard';
import type { IpDashboardSummaryWire } from '../schemas/dashboard.schema';
import { mapLineageItemFromWire } from './trace.mapper';

export function mapIpDashboardSummaryFromWire(wire: IpDashboardSummaryWire): IpDashboardSummary {
  return {
    window: wire.window,
    granularity: wire.granularity,
    windowStart: wire.window_start,
    windowEnd: wire.window_end,
    stalledThresholdMinutes: wire.stalled_threshold_minutes,
    kpis: {
      totalTraces: wire.kpis.total_traces,
      succeededTraces: wire.kpis.succeeded_traces,
      failedTraces: wire.kpis.failed_traces,
      inProgressTraces: wire.kpis.in_progress_traces,
      stalledTraces: wire.kpis.stalled_traces,
      replayedTraces: wire.kpis.replayed_traces,
      successRatePct: wire.kpis.success_rate_pct,
      activeConnections: wire.kpis.active_connections,
      attentionConnections: wire.kpis.attention_connections,
      activeStitches: wire.kpis.active_stitches,
      failedByStage: {
        ingest: wire.kpis.failed_by_stage.ingest,
        replica: wire.kpis.failed_by_stage.replica,
        normalize: wire.kpis.failed_by_stage.normalize,
        hydrate: wire.kpis.failed_by_stage.hydrate,
        dispatch: wire.kpis.failed_by_stage.dispatch,
      },
    },
    volumeSeries: wire.volume_series.map((bucket) => ({
      bucketStart: bucket.bucket_start,
      bucketEnd: bucket.bucket_end,
      total: bucket.total,
      succeeded: bucket.succeeded,
      failed: bucket.failed,
      inProgress: bucket.in_progress,
      byEntityType: bucket.by_entity_type.map((entry) => ({
        entityType: entry.entity_type,
        count: entry.count,
      })),
    })),
    entityTypes: wire.entity_types.map((item) => ({
      entityType: item.entity_type,
      totalCount: item.total_count,
      succeededCount: item.succeeded_count,
      failedCount: item.failed_count,
      inProgressCount: item.in_progress_count,
    })),
    attentionTraces: wire.attention_traces.map(mapLineageItemFromWire),
    recentTraces: wire.recent_traces.map(mapLineageItemFromWire),
  };
}
