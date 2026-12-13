import { z } from 'zod';

export const EdiDirectionSchema = z.enum(['INBOUND', 'OUTBOUND']);
export type EdiDirection = z.infer<typeof EdiDirectionSchema>;

export const TransactionOverallStatusSchema = z.enum([
  'DELIVERED',
  'COMPLETED',
  'FAILED',
  'IN_PROGRESS',
]);
export type TransactionOverallStatus = z.infer<typeof TransactionOverallStatusSchema>;

export const TransactionStageStateSchema = z.enum(['COMPLETED', 'FAILED', 'PENDING', 'SKIPPED']);
export type TransactionStageState = z.infer<typeof TransactionStageStateSchema>;

export const TransactionStageNameSchema = z.enum(['INGEST', 'TRANSFORM', 'DELIVERY']);
export type TransactionStageName = z.infer<typeof TransactionStageNameSchema>;

export type TransactionSortField =
  | 'created_at'
  | 'status'
  | 'transaction_type'
  | 'partner_name'
  | 'direction';

export type SortOrder = 'asc' | 'desc';

export type ReplayCheckpoint = 'TRANSFORM' | 'DELIVERY';

export const TimeRangePresetSchema = z.enum(['6h', '24h', '7d', '30d', 'all']);
export type TimeRangePreset = z.infer<typeof TimeRangePresetSchema>;

export interface TransactionsInitialFilters {
  readonly statuses?: readonly TransactionOverallStatus[];
  readonly directions?: readonly EdiDirection[];
  readonly transactionTypes?: readonly string[];
  readonly timeRange?: TimeRangePreset;
  readonly createdAfter?: string;
  readonly createdBefore?: string;
}

export interface TransactionsSearchParams {
  readonly status?: TransactionOverallStatus;
  readonly direction?: EdiDirection;
  readonly transactionType?: string;
  readonly timeRange?: TimeRangePreset;
  readonly createdAfter?: string;
  readonly createdBefore?: string;
}

function parseIsoTimestampParam(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined;
  const trimmed = value.trim();
  if (trimmed.length === 0 || Number.isNaN(Date.parse(trimmed))) return undefined;
  return trimmed;
}

export function parseTransactionsSearchParams(
  search: Record<string, unknown>,
): TransactionsSearchParams {
  const status = TransactionOverallStatusSchema.safeParse(search.status);
  const direction = EdiDirectionSchema.safeParse(search.direction);
  const timeRange = TimeRangePresetSchema.safeParse(search.timeRange);
  const transactionType =
    typeof search.transactionType === 'string' && search.transactionType.trim().length > 0
      ? search.transactionType.trim()
      : undefined;
  const createdAfter = parseIsoTimestampParam(search.createdAfter);
  const createdBefore = parseIsoTimestampParam(search.createdBefore);

  return {
    ...(status.success ? { status: status.data } : {}),
    ...(direction.success ? { direction: direction.data } : {}),
    ...(transactionType ? { transactionType } : {}),
    ...(timeRange.success ? { timeRange: timeRange.data } : {}),
    ...(createdAfter ? { createdAfter } : {}),
    ...(createdBefore ? { createdBefore } : {}),
  };
}

const JsonRecordSchema = z.record(z.string(), z.unknown());

export const TransactionSummarySchema = z.object({
  trace_id: z.string(),
  direction: z.string(),
  overall_status: TransactionOverallStatusSchema,
  ingest_status: TransactionStageStateSchema,
  transform_status: TransactionStageStateSchema,
  delivery_status: TransactionStageStateSchema,
  failed_stage: TransactionStageNameSchema.nullable().default(null),
  transaction_type: z.string().nullable().default(null),
  format_standard: z.string().nullable().default(null),
  document_count: z.number().int().default(1),
  business_reference: z.string().nullable().default(null),
  trading_partner_id: z.string().nullable().default(null),
  trading_partner_name: z.string().nullable().default(null),
  partner_account_id: z.string().nullable().default(null),
  account_id: z.string().nullable().default(null),
  account_name: z.string().nullable().default(null),
  connection_type: z.string().nullable().default(null),
  sender_id: z.string().nullable().default(null),
  receiver_id: z.string().nullable().default(null),
  interchange_control_no: z.string().nullable().default(null),
  file_name: z.string().nullable().default(null),
  http_status_code: z.number().int().nullable().default(null),
  error_code: z.string().nullable().default(null),
  status_message: z.string().nullable().default(null),
  replay_count: z.number().int().default(0),
  parent_trace_id: z.string().nullable().default(null),
  original_trace_id: z.string().nullable().default(null),
  processing_time_ms: z.number().int().nullable().optional(),
  created_at: z.string(),
  updated_at: z.string(),
});

export type TransactionSummary = z.infer<typeof TransactionSummarySchema>;

export const TransactionListResponseSchema = z.object({
  items: z.array(TransactionSummarySchema),
  total_count: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});

export type TransactionListResponse = z.infer<typeof TransactionListResponseSchema>;

export interface TransactionListParams {
  readonly directions?: readonly string[];
  readonly statuses?: readonly TransactionOverallStatus[];
  readonly tradingPartnerIds?: readonly string[];
  readonly partnerAccountIds?: readonly string[];
  readonly transactionTypes?: readonly string[];
  readonly connectionTypes?: readonly string[];
  readonly search?: string;
  readonly createdAfter?: string;
  readonly createdBefore?: string;
  readonly sortBy?: TransactionSortField;
  readonly sortOrder?: SortOrder;
  readonly limit: number;
  readonly offset: number;
}

export const EdiMessageDetailSchema = z.object({
  id: z.string(),
  trace_id: z.string(),
  direction: z.string().nullable().default(null),
  connection_type: z.string().nullable().default(null),
  sender_id: z.string().nullable().default(null),
  receiver_id: z.string().nullable().default(null),
  as2_sender_id: z.string().nullable().optional(),
  as2_receiver_id: z.string().nullable().optional(),
  gs_sender_id: z.string().nullable().default(null),
  gs_receiver_id: z.string().nullable().default(null),
  message_id: z.string().nullable().optional(),
  mdn_id: z.string().nullable().optional(),
  mdn_mode: z.string().nullable().optional(),
  mdn_response: z.string().nullable().optional(),
  file_name: z.string().nullable().optional(),
  content_type: z.string().nullable().optional(),
  signature_algorithm: z.string().nullable().optional(),
  encryption_algorithm: z.string().nullable().optional(),
  trading_partner_id: z.string().nullable().optional(),
  status: z.string().nullable().default(null),
  edi_data: z.string().nullable().default(null),
  interchange_control_no: z.string().nullable().optional(),
  envelope_version: z.string().nullable().optional(),
  usage_indicator: z.string().nullable().optional(),
  transaction_type: z.string().nullable().optional(),
  format_standard: z.string().nullable().optional(),
  storage_uri: z.string().nullable().optional(),
  file_size_bytes: z.number().nullable().optional(),
  msg_headers: JsonRecordSchema.nullable().optional(),
  state: z.string().nullable().optional(),
  status_message: z.string().nullable().optional(),
  error_code: z.string().nullable().optional(),
  error_details: JsonRecordSchema.nullable().optional(),
  created_at: z.string(),
  updated_at: z.string(),
  replay_count: z.number().int().default(0),
  parent_trace_id: z.string().nullable().default(null),
  original_trace_id: z.string().nullable().default(null),
});

export type EdiMessageDetail = z.infer<typeof EdiMessageDetailSchema>;

export const ModifyPayloadFormatSchema = z.enum(['RAW_EDI', 'EDI_JSON', 'BUSINESS_JSON']);
export type ModifyPayloadFormat = z.infer<typeof ModifyPayloadFormatSchema>;

export const EdiJsonDetailSchema = z.object({
  id: z.string(),
  trace_id: z.string(),
  direction: z.string().nullable().default(null),
  doc_index: z.number().int().optional(),
  status: z.string().nullable().default(null),
  status_message: z.string().nullable().optional(),
  error_code: z.string().nullable().optional(),
  error_details: JsonRecordSchema.nullable().optional(),
  trading_partner_id: z.string().nullable().optional(),
  partner_account_id: z.string().nullable().optional(),
  account_id: z.string().nullable().optional(),
  account_name: z.string().nullable().optional(),
  business_metadata: JsonRecordSchema.nullable().default(null),
  transaction_type: z.string().nullable().default(null),
  standard: z.string().nullable().optional(),
  payload: z
    .union([JsonRecordSchema, z.array(z.unknown())])
    .nullable()
    .default(null),
  created_at: z.string(),
  updated_at: z.string(),
  replay_count: z.number().int().default(0),
  parent_trace_id: z.string().nullable().default(null),
  original_trace_id: z.string().nullable().default(null),
});

export type EdiJsonDetail = z.infer<typeof EdiJsonDetailSchema>;

export const BusinessJsonDetailSchema = z.object({
  id: z.string(),
  trace_id: z.string(),
  direction: z.string().nullable().default(null),
  doc_index: z.number().int().default(0),
  document_type: z.string().nullable().default(null),
  schema_version: z.string().nullable().default(null),
  status: z.string().nullable().default(null),
  status_message: z.string().nullable().optional(),
  error_code: z.string().nullable().optional(),
  error_details: JsonRecordSchema.nullable().optional(),
  trading_partner_id: z.string().nullable().optional(),
  partner_account_id: z.string().nullable().optional(),
  account_id: z.string().nullable().optional(),
  account_name: z.string().nullable().optional(),
  business_metadata: JsonRecordSchema.nullable().default(null),
  transaction_type: z.string().nullable().default(null),
  standard: z.string().nullable().optional(),
  payload: z
    .union([JsonRecordSchema, z.array(z.unknown())])
    .nullable()
    .default(null),
  created_at: z.string(),
  updated_at: z.string(),
  replay_count: z.number().int().default(0),
  parent_trace_id: z.string().nullable().default(null),
  original_trace_id: z.string().nullable().default(null),
});

export type BusinessJsonDetail = z.infer<typeof BusinessJsonDetailSchema>;

export const ApiGatewayDetailSchema = z.object({
  id: z.string(),
  trace_id: z.string(),
  status: z.string().nullable().default(null),
  webhook_url: z.string().nullable().default(null),
  http_status_code: z.number().int().nullable().default(null),
  payload: z
    .union([JsonRecordSchema, z.array(z.unknown())])
    .nullable()
    .default(null),
  response: z.string().nullable().default(null),
  headers: JsonRecordSchema.nullable().optional(),
  error_code: z.string().nullable().optional(),
  error_details: JsonRecordSchema.nullable().optional(),
  created_at: z.string(),
  updated_at: z.string(),
  replay_count: z.number().int().default(0),
  parent_trace_id: z.string().nullable().default(null),
  original_trace_id: z.string().nullable().default(null),
});

export type ApiGatewayDetail = z.infer<typeof ApiGatewayDetailSchema>;

export const TraceEventItemSchema = z.object({
  id: z.string(),
  trace_id: z.string(),
  event_type: z.string(),
  actor: z.string(),
  metadata: JsonRecordSchema.default({}),
  created_at: z.string(),
});

export type TraceEventItem = z.infer<typeof TraceEventItemSchema>;

export const TraceProcessingMetricsSchema = z.object({
  total_duration_ms: z.number().int().nullable().default(null),
  transform_duration_ms: z.number().int().nullable().default(null),
  delivery_duration_ms: z.number().int().nullable().default(null),
});

export type TraceProcessingMetrics = z.infer<typeof TraceProcessingMetricsSchema>;

export const AckReceiptItemSchema = z.object({
  id: z.string(),
  trace_id: z.string(),
  ack_trace_id: z.string().nullable().default(null),
  type: z.string(),
  direction: z.string(),
  control_number: z.string().nullable().default(null),
  status: z.string(),
  raw_content: z.string().nullable().default(null),
  received_at: z.string(),
  updated_at: z.string(),
});

export type AckReceiptItem = z.infer<typeof AckReceiptItemSchema>;

export const TransactionDetailResponseSchema = z.object({
  edi_message: EdiMessageDetailSchema.nullable().default(null),
  edi_json: z.array(EdiJsonDetailSchema).default([]),
  business_json: z.array(BusinessJsonDetailSchema).default([]),
  api_gateway: z.array(ApiGatewayDetailSchema).default([]),
  trace_events: z.array(TraceEventItemSchema).optional().default([]),
  ack_receipts: z.array(AckReceiptItemSchema).optional(),
  trading_partner_id: z.string().nullable().optional(),
  trading_partner_name: z.string().nullable().optional(),
  overall_status: TransactionOverallStatusSchema,
  ingest_status: TransactionStageStateSchema,
  transform_status: TransactionStageStateSchema,
  delivery_status: TransactionStageStateSchema,
  failed_stage: TransactionStageNameSchema.nullable().default(null),
  error_code: z.string().nullable().default(null),
  status_message: z.string().nullable().default(null),
  processing_time_ms: z.number().int().nullable().optional(),
  stage_timings: TraceProcessingMetricsSchema.nullable().optional(),
});

export type TransactionDetailResponse = z.infer<typeof TransactionDetailResponseSchema>;

export const ReplayTriggerSchema = z.enum(['ORIGINAL', 'TRANSFORM', 'DELIVERY', 'MODIFIED']);
export type ReplayTrigger = z.infer<typeof ReplayTriggerSchema>;

export const TraceLineageItemSchema = z.object({
  trace_id: z.string(),
  correlation_id: z.string().nullable().optional().default(null),
  status: z.string(),
  primary_layer: z.string().optional().default(''),
  created_at: z.string().nullable().default(null),
  updated_at: z.string().nullable().optional().default(null),
  replay_count: z.number().int().default(0),
  parent_trace_id: z.string().nullable().optional().default(null),
  original_trace_id: z.string().nullable().optional().default(null),
  overall_status: TransactionOverallStatusSchema.optional(),
  ingest_status: TransactionStageStateSchema.optional(),
  transform_status: TransactionStageStateSchema.optional(),
  delivery_status: TransactionStageStateSchema.optional(),
  failed_stage: TransactionStageNameSchema.nullable().optional().default(null),
  error_code: z.string().nullable().optional().default(null),
  status_message: z.string().nullable().optional().default(null),
  http_status_code: z.number().int().nullable().optional().default(null),
  mdn_id: z.string().nullable().optional().default(null),
  mdn_mode: z.string().nullable().optional().default(null),
  processing_time_ms: z.number().int().nullable().optional(),
  replay_trigger: ReplayTriggerSchema.optional().default('ORIGINAL'),
  events: z.array(TraceEventItemSchema).optional().default([]),
});

export type TraceLineageItem = z.infer<typeof TraceLineageItemSchema>;
export const TraceLineageArraySchema = z.array(TraceLineageItemSchema);

export const ReplayResponseSchema = z.object({
  status: z.string(),
  original_trace_id: z.string(),
  parent_trace_id: z.string(),
  new_trace_id: z.string(),
  stage: z.string(),
  replay_count: z.number().int(),
  correlation_id: z.string().nullable().optional().default(null),
});

export type ReplayResponse = z.infer<typeof ReplayResponseSchema>;

export const ModifyAndReplayResponseSchema = ReplayResponseSchema;

export type ModifyAndReplayResponse = ReplayResponse;

export const BulkReplayFailureItemSchema = z.object({
  trace_id: z.string(),
  error_code: z.string(),
  message: z.string(),
});

export const BulkReplayResponseSchema = z.object({
  status: z.string(),
  stage: z.string(),
  replayed_count: z.number().int(),
  succeeded_trace_ids: z.array(z.string()).default([]),
  new_trace_ids: z.array(z.string()).default([]),
  failed_items: z.array(BulkReplayFailureItemSchema).default([]),
});

export type BulkReplayResponse = z.infer<typeof BulkReplayResponseSchema>;
