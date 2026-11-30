import { z } from 'zod';
import {
  TransactionStageNameSchema,
  TransactionSummarySchema,
  type TransactionsInitialFilters,
} from '../transactions/types';

export const UNKNOWN_DOCUMENT_TYPE = 'UNKNOWN' as const;

export const DashboardTimeWindowSchema = z.enum(['24h', '7d', '30d']);
export type DashboardTimeWindow = z.infer<typeof DashboardTimeWindowSchema>;

export const DashboardBucketGranularitySchema = z.enum(['hour', 'day']);
export type DashboardBucketGranularity = z.infer<typeof DashboardBucketGranularitySchema>;

export const StageFailureBreakdownSchema = z.object({
  ingest: z.number().int().nonnegative(),
  transform: z.number().int().nonnegative(),
  delivery: z.number().int().nonnegative(),
});
export type StageFailureBreakdown = z.infer<typeof StageFailureBreakdownSchema>;

export const DashboardKpisSchema = z.object({
  total_transactions: z.number().int().nonnegative(),
  inbound_count: z.number().int().nonnegative(),
  outbound_count: z.number().int().nonnegative(),
  delivered_count: z.number().int().nonnegative(),
  failed_count: z.number().int().nonnegative(),
  in_progress_count: z.number().int().nonnegative(),
  replayed_count: z.number().int().nonnegative(),
  success_rate_pct: z.number().nullable(),
  failed_by_stage: StageFailureBreakdownSchema,
});
export type DashboardKpis = z.infer<typeof DashboardKpisSchema>;

export const VolumeSeriesBucketSchema = z.object({
  bucket_start: z.string(),
  total: z.number().int().nonnegative(),
  inbound: z.number().int().nonnegative(),
  outbound: z.number().int().nonnegative(),
  delivered: z.number().int().nonnegative(),
  failed: z.number().int().nonnegative(),
  in_progress: z.number().int().nonnegative(),
});
export type VolumeSeriesBucket = z.infer<typeof VolumeSeriesBucketSchema>;

export const DocumentTypeBreakdownItemSchema = z.object({
  transaction_type: z.string(),
  total_count: z.number().int().nonnegative(),
  inbound_count: z.number().int().nonnegative(),
  outbound_count: z.number().int().nonnegative(),
  delivered_count: z.number().int().nonnegative(),
  failed_count: z.number().int().nonnegative(),
  in_progress_count: z.number().int().nonnegative(),
});
export type DocumentTypeBreakdownItem = z.infer<typeof DocumentTypeBreakdownItemSchema>;

export const PipelineStageHealthItemSchema = z.object({
  stage: TransactionStageNameSchema,
  completed_count: z.number().int().nonnegative(),
  failed_count: z.number().int().nonnegative(),
  pending_count: z.number().int().nonnegative(),
  skipped_count: z.number().int().nonnegative(),
});
export type PipelineStageHealthItem = z.infer<typeof PipelineStageHealthItemSchema>;

export const EdiDashboardSummaryResponseSchema = z.object({
  window: DashboardTimeWindowSchema,
  granularity: DashboardBucketGranularitySchema,
  window_start: z.string(),
  window_end: z.string(),
  kpis: DashboardKpisSchema,
  volume_series: z.array(VolumeSeriesBucketSchema),
  document_types: z.array(DocumentTypeBreakdownItemSchema),
  stage_health: z.array(PipelineStageHealthItemSchema),
  attention_transactions: z.array(TransactionSummarySchema),
  recent_transactions: z.array(TransactionSummarySchema),
});
export type EdiDashboardSummaryResponse = z.infer<typeof EdiDashboardSummaryResponseSchema>;

export type DashboardTransactionsFilter = TransactionsInitialFilters;
