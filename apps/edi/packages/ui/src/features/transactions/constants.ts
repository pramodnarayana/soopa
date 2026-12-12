import type { FacetedFilterOption } from '@soopa/ui/components/ui/data-table-faceted-filter';
import { EDI_DOC_TYPE_LABELS } from '../edi_document/constants';
import type { TimeRangePreset, TransactionOverallStatus } from './types';

export { EDI_DOC_TYPE_LABELS };

export const TRANSACTION_DIRECTION_OPTIONS: readonly FacetedFilterOption[] = [
  { value: 'INBOUND', label: 'Inbound' },
  { value: 'OUTBOUND', label: 'Outbound' },
];

export const TRANSACTION_STATUS_OPTIONS: readonly FacetedFilterOption[] = [
  { value: 'DELIVERED', label: 'Delivered' },
  { value: 'COMPLETED', label: 'Completed' },
  { value: 'FAILED', label: 'Failed' },
  { value: 'IN_PROGRESS', label: 'In Progress' },
];

export const TRANSACTION_DOC_TYPE_OPTIONS: readonly FacetedFilterOption[] = Object.entries(
  EDI_DOC_TYPE_LABELS,
).map(([code, label]) => ({
  value: code,
  label: `${code} · ${label}`,
}));

export const TIME_RANGE_PRESETS: readonly {
  readonly value: TimeRangePreset;
  readonly label: string;
}[] = [
  { value: '6h', label: 'Last 6h' },
  { value: '24h', label: 'Last 24h' },
  { value: '7d', label: 'Last 7d' },
  { value: '30d', label: 'Last 30d' },
  { value: 'all', label: 'All time' },
];

export const OVERALL_STATUS_LABELS: Readonly<Record<TransactionOverallStatus, string>> = {
  DELIVERED: 'Delivered',
  COMPLETED: 'Completed',
  FAILED: 'Failed',
  IN_PROGRESS: 'In Progress',
};
