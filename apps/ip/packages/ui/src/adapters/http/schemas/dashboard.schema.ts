import { z } from 'zod';
import { IpTraceLineageItemWireSchema } from './trace.schema';

export const IpDashboardWindowWireSchema = z.enum(['6h', '24h', '7d', '30d']);
export const IpBucketGranularityWireSchema = z.enum(['15m', 'hour', 'day']);

export const IpStageFailureBreakdownWireSchema = z.object({
  ingest: z.number().default(0),
  replica: z.number().default(0),
  normalize: z.number().default(0),
  hydrate: z.number().default(0),
  dispatch: z.number().default(0),
});

export const IpDashboardKpisWireSchema = z.object({
  total_traces: z.number(),
  succeeded_traces: z.number(),
  failed_traces: z.number(),
  in_progress_traces: z.number(),
  stalled_traces: z.number(),
  replayed_traces: z.number(),
  success_rate_pct: z.number().nullable(),
  active_connections: z.number(),
  attention_connections: z.number(),
  active_stitches: z.number(),
  failed_by_stage: IpStageFailureBreakdownWireSchema,
});

export const IpBucketEntityTypeCountWireSchema = z.object({
  entity_type: z.string(),
  count: z.number(),
});

export const IpVolumeSeriesBucketWireSchema = z.object({
  bucket_start: z.string(),
  bucket_end: z.string(),
  total: z.number(),
  succeeded: z.number(),
  failed: z.number(),
  in_progress: z.number(),
  by_entity_type: z.array(IpBucketEntityTypeCountWireSchema).default([]),
});

export const IpEntityTypeBreakdownWireSchema = z.object({
  entity_type: z.string(),
  total_count: z.number(),
  succeeded_count: z.number(),
  failed_count: z.number(),
  in_progress_count: z.number(),
});

export const IpDashboardSummaryWireSchema = z.object({
  window: IpDashboardWindowWireSchema,
  granularity: IpBucketGranularityWireSchema,
  window_start: z.string(),
  window_end: z.string(),
  stalled_threshold_minutes: z.number(),
  kpis: IpDashboardKpisWireSchema,
  volume_series: z.array(IpVolumeSeriesBucketWireSchema).default([]),
  entity_types: z.array(IpEntityTypeBreakdownWireSchema).default([]),
  attention_traces: z.array(IpTraceLineageItemWireSchema).default([]),
  recent_traces: z.array(IpTraceLineageItemWireSchema).default([]),
});

export type IpDashboardSummaryWire = z.infer<typeof IpDashboardSummaryWireSchema>;
