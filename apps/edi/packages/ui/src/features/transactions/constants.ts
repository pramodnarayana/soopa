import type { FacetedFilterOption } from '@soopa/ui/components/ui/data-table-faceted-filter';
import type { TimeRangePreset, TransactionOverallStatus } from './types';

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

export const EDI_DOC_TYPE_LABELS: Readonly<Record<string, string>> = {
  '204': 'Load Tender',
  '210': 'Freight Invoice',
  '214': 'Shipment Status',
  '810': 'Invoice',
  '850': 'Purchase Order',
  '855': 'PO Acknowledgment',
  '856': 'Advance Ship Notice',
  '940': 'Warehouse Shipping Order',
  '945': 'Warehouse Shipping Advice',
  '990': 'Response to Load Tender',
  '997': 'Functional Acknowledgment',
  '999': 'Implementation Acknowledgment',
  ORDERS: 'EDIFACT Orders',
  INVOIC: 'EDIFACT Invoice',
  DESADV: 'EDIFACT Despatch Advice',
  CONTRL: 'EDIFACT Control Acknowledgment',
};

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
