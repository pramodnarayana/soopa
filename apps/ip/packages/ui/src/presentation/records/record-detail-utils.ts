import type { JsonRecord } from '../../domain/enums';
import { isPlainJsonRecord } from '../../domain/replay/parse-json-object';
import type { NormalizedRecord } from '../../domain/trace';
import { formatCurrencySafe } from '../shared/status-mapping';

export type PipelineStage = 'inbound' | 'replica' | 'entity' | 'routing' | 'outbound';

export function firstNonEmptyString(record: JsonRecord, keys: readonly string[]): string | null {
  for (const key of keys) {
    const val = record[key];
    if (typeof val === 'string' && val.trim().length > 0) {
      return val;
    }
    if (typeof val === 'number' && Number.isFinite(val)) {
      return String(val);
    }
  }
  return null;
}

export function firstFiniteNumber(record: JsonRecord, keys: readonly string[]): number | null {
  for (const key of keys) {
    const val = record[key];
    if (typeof val === 'number' && Number.isFinite(val)) {
      return val;
    }
  }
  return null;
}

export function formatCurrencyAmount(amount: number, currencyCode?: string | null): string {
  return formatCurrencySafe(amount, currencyCode ?? undefined);
}

export interface ParsedEntitySummary {
  readonly rawData: JsonRecord;
  readonly docIdentifier: string;
  readonly statusLabel: string;
  readonly isStatusHealthy: boolean;
  readonly customerName: string | null;
  readonly customerEmail: string | null;
  readonly customerId: string | null;
  readonly issueDate: string | null;
  readonly dueDate: string | null;
  readonly paymentTerms: string | null;
  readonly orderRef: string | null;
  readonly currency: string | null;
  readonly totalAmount: number | null;
  readonly subtotalAmount: number | null;
  readonly taxAmount: number | null;
  readonly rawItems: readonly JsonRecord[] | null;
  readonly scalarAttributes: readonly (readonly [string, unknown])[];
}

const HEALTHY_RECORD_STATUSES = new Set([
  'APPROVED',
  'PAID',
  'DELIVERED',
  'COMPLETED',
  'ACTIVE',
  'SYNCHRONIZED',
]);

export function parseEntityRecordSummary(record: NormalizedRecord): ParsedEntitySummary {
  const rawData: JsonRecord = isPlainJsonRecord(record.canonicalData) ? record.canonicalData : {};

  const docIdentifier =
    firstNonEmptyString(rawData, [
      'invoiceNumber',
      'invoice_number',
      'orderNumber',
      'order_number',
      'documentNumber',
      'load_id',
      'id',
    ]) ?? record.sourceId;

  const statusLabel = (
    firstNonEmptyString(rawData, ['status', 'financial_status', 'state']) ?? 'PROCESSED'
  ).toUpperCase();

  const customerObj = isPlainJsonRecord(rawData.customer) ? rawData.customer : null;
  const customerName =
    firstNonEmptyString(rawData, ['customerName', 'customer_name', 'customer']) ??
    (customerObj ? firstNonEmptyString(customerObj, ['name']) : null);
  const customerEmail =
    firstNonEmptyString(rawData, ['customerEmail', 'email']) ??
    (customerObj ? firstNonEmptyString(customerObj, ['email']) : null);

  const currency = typeof rawData.currency === 'string' ? rawData.currency.toUpperCase() : null;
  const candidateItems = Array.isArray(rawData.items)
    ? rawData.items
    : Array.isArray(rawData.line_items)
      ? rawData.line_items
      : null;

  const scalarAttributes = Object.entries(rawData).filter(([key, value]) => {
    if (['items', 'line_items', 'customer'].includes(key)) return false;
    if (typeof value === 'object' && value !== null) return false;
    return value !== null && value !== undefined && value !== '';
  });

  return {
    rawData,
    docIdentifier,
    statusLabel,
    isStatusHealthy: HEALTHY_RECORD_STATUSES.has(statusLabel),
    customerName,
    customerEmail,
    customerId: firstNonEmptyString(rawData, ['customerRef', 'customerId', 'customer_id']),
    issueDate: firstNonEmptyString(rawData, ['issueDate', 'issue_date', 'date']),
    dueDate: firstNonEmptyString(rawData, ['dueDate', 'due_date']),
    paymentTerms: firstNonEmptyString(rawData, ['paymentTerms', 'payment_terms']),
    orderRef: firstNonEmptyString(rawData, ['orderNumber', 'order_number', 'orderRef']),
    currency,
    totalAmount: firstFiniteNumber(rawData, ['total', 'total_amount', 'amount']),
    subtotalAmount: firstFiniteNumber(rawData, ['subtotal', 'subtotal_amount']),
    taxAmount: firstFiniteNumber(rawData, ['tax']),
    rawItems: candidateItems ? candidateItems.filter(isPlainJsonRecord) : null,
    scalarAttributes,
  };
}
