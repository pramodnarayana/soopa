import { Button, CopyableIdPill, StatusBadge, StatusTone } from '@soopa/ui';
import type { ColumnDef } from '@tanstack/react-table';
import { ChevronDown, ChevronRight } from 'lucide-react';
import React from 'react';
import type { NormalizedRecord, OutboundRecord } from '../../domain/trace';
import { formatCurrencySafe, formatRelativeTimestamp } from '../shared/status-mapping';

function formatHeaderLabel(key: string): string {
  return key
    .replace(/[._]/g, ' ')
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/\b\w/g, (c) => c.toUpperCase())
    .replace(/\bId\b/g, 'ID')
    .replace(/\bRef\b/g, 'Ref')
    .trim();
}

function formatCellValue(val: unknown): string {
  if (val === null || val === undefined) return '—';
  if (typeof val === 'number') {
    return val.toLocaleString();
  }
  if (typeof val === 'object') {
    return JSON.stringify(val);
  }
  return String(val);
}

function renderDeliveryStatus(outs: readonly OutboundRecord[]): React.JSX.Element {
  if (!outs || outs.length === 0) {
    return <StatusBadge label="PROCESSING" tone={StatusTone.NEUTRAL} />;
  }

  if (outs.length === 1) {
    const out = outs[0]!;
    const isFailed =
      out.status === 'FAILED' || (out.responseStatusCode != null && out.responseStatusCode >= 400);
    const isDelivered = out.status === 'DELIVERED' || out.responseStatusCode === 200;
    const appName = out.appId.replace(/[_-]/g, ' ').toUpperCase();
    return (
      <StatusBadge
        label={
          isFailed
            ? `${out.responseStatusCode ?? 503} FAILED (${appName})`
            : isDelivered
              ? `DELIVERED (${appName})`
              : `${out.status} (${appName})`
        }
        tone={
          isFailed ? StatusTone.CRITICAL : isDelivered ? StatusTone.HEALTHY : StatusTone.NEUTRAL
        }
      />
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5 max-w-[280px]">
      {outs.map((out) => {
        const isFailed =
          out.status === 'FAILED' ||
          (out.responseStatusCode != null && out.responseStatusCode >= 400);
        const isDelivered = out.status === 'DELIVERED' || out.responseStatusCode === 200;
        const appName = out.appId.replace(/[_-]/g, ' ').toUpperCase();
        return (
          <StatusBadge
            key={out.id}
            label={`${appName}: ${isFailed ? `${out.responseStatusCode ?? 'FAIL'}` : isDelivered ? '200 OK' : out.status}`}
            tone={
              isFailed ? StatusTone.CRITICAL : isDelivered ? StatusTone.HEALTHY : StatusTone.NEUTRAL
            }
          />
        );
      })}
    </div>
  );
}

export interface BuildRecordsTableColumnsOptions {
  readonly records: readonly NormalizedRecord[];
  readonly entityName: string;
  readonly expandedRowIds: ReadonlySet<string>;
  readonly getOutboundsForRecord: (rec: NormalizedRecord) => readonly OutboundRecord[];
  readonly onToggleRow: (rowId: string, record: NormalizedRecord) => void;
}

export function buildRecordsTableColumns({
  records,
  entityName,
  expandedRowIds,
  getOutboundsForRecord,
  onToggleRow,
}: BuildRecordsTableColumnsOptions): ColumnDef<NormalizedRecord>[] {
  const renderActionsCell = (record: NormalizedRecord, rowId: string) => {
    const isExpanded = expandedRowIds.has(rowId);
    return (
      <div className="flex items-center justify-end gap-2" onClick={(e) => e.stopPropagation()}>
        <Button
          type="button"
          variant="ghost"
          size="xs"
          aria-expanded={isExpanded}
          aria-label={
            isExpanded
              ? `Hide details for ${record.sourceId}`
              : `Show details for ${record.sourceId}`
          }
          className="gap-1 text-xs h-7 text-muted-foreground hover:text-foreground"
          onClick={() => onToggleRow(rowId, record)}
        >
          <span>{isExpanded ? 'Hide' : 'Details'}</span>
          {isExpanded ? (
            <ChevronDown aria-hidden="true" className="h-3.5 w-3.5" />
          ) : (
            <ChevronRight aria-hidden="true" className="h-3.5 w-3.5" />
          )}
        </Button>
      </div>
    );
  };

  const deliveryColumn: ColumnDef<NormalizedRecord> = {
    id: 'deliveryStatus',
    header: 'Target Delivery',
    cell: ({ row }) => renderDeliveryStatus(getOutboundsForRecord(row.original)),
  };

  const timestampColumn: ColumnDef<NormalizedRecord> = {
    id: 'receivedAt',
    header: 'Timestamp',
    cell: ({ row }) => (
      <span className="text-xs text-muted-foreground font-mono">
        {formatRelativeTimestamp(row.original.normalizedAt)}
      </span>
    ),
  };

  const actionsColumn: ColumnDef<NormalizedRecord> = {
    id: 'actions',
    header: '',
    cell: ({ row }) => renderActionsCell(row.original, row.id),
  };

  const sampleRecord = records[0]?.canonicalData;
  const isInvoice =
    entityName.toLowerCase().includes('invoice') ||
    (sampleRecord && typeof sampleRecord === 'object' && 'invoiceNumber' in sampleRecord);

  if (isInvoice) {
    return [
      {
        id: 'invoiceNumber',
        header: 'Invoice #',
        cell: ({ row }) => {
          const data = (row.original.canonicalData ?? {}) as Record<string, unknown>;
          const num = String(data.invoiceNumber ?? row.original.sourceId);
          return <CopyableIdPill value={num} truncateLength={14} />;
        },
      },
      {
        id: 'orderNumber',
        header: 'Order Ref',
        cell: ({ row }) => {
          const data = (row.original.canonicalData ?? {}) as Record<string, unknown>;
          return (
            <span className="font-mono text-xs text-muted-foreground">
              {String(data.orderNumber ?? '—')}
            </span>
          );
        },
      },
      {
        id: 'customer',
        header: 'Customer',
        cell: ({ row }) => {
          const data = (row.original.canonicalData ?? {}) as Record<string, unknown>;
          return (
            <span className="text-xs text-foreground font-medium">
              {String(data.customerRef ?? data.customer ?? '—')}
            </span>
          );
        },
      },
      {
        id: 'total',
        header: 'Total Amount',
        cell: ({ row }) => {
          const data = (row.original.canonicalData ?? {}) as Record<string, unknown>;
          const total = data.total ?? data.total_amount;
          const currency = String(data.currency ?? 'USD');
          if (total !== undefined && total !== null && Number.isFinite(Number(total))) {
            return (
              <span className="text-xs font-semibold text-foreground">
                {formatCurrencySafe(Number(total), currency)}
              </span>
            );
          }
          return <span className="text-xs text-muted-foreground">—</span>;
        },
      },
      deliveryColumn,
      timestampColumn,
      actionsColumn,
    ];
  }

  const isOrder =
    entityName.toLowerCase().includes('order') ||
    (sampleRecord &&
      typeof sampleRecord === 'object' &&
      ('orderNumber' in sampleRecord ||
        'order_number' in sampleRecord ||
        'line_items' in sampleRecord));

  if (isOrder) {
    return [
      {
        id: 'orderNumber',
        header: 'Order #',
        cell: ({ row }) => {
          const data = (row.original.canonicalData ?? {}) as Record<string, unknown>;
          const num = String(
            data.orderNumber ?? data.order_number ?? data.name ?? row.original.sourceId,
          );
          return <CopyableIdPill value={num} truncateLength={14} />;
        },
      },
      {
        id: 'customer',
        header: 'Customer',
        cell: ({ row }) => {
          const data = (row.original.canonicalData ?? {}) as Record<string, unknown>;
          const cust =
            data.customer && typeof data.customer === 'object'
              ? ((data.customer as Record<string, unknown>).email ??
                (data.customer as Record<string, unknown>).name)
              : (data.customerRef ?? data.email ?? '—');
          return <span className="text-xs text-foreground font-medium">{String(cust)}</span>;
        },
      },
      {
        id: 'total',
        header: 'Order Total',
        cell: ({ row }) => {
          const data = (row.original.canonicalData ?? {}) as Record<string, unknown>;
          const total = data.total_price ?? data.total ?? data.totalAmount;
          const currency = String(data.currency ?? 'USD');
          if (total !== undefined && total !== null && Number.isFinite(Number(total))) {
            return (
              <span className="text-xs font-semibold text-foreground">
                {formatCurrencySafe(Number(total), currency)}
              </span>
            );
          }
          return <span className="text-xs text-muted-foreground">—</span>;
        },
      },
      deliveryColumn,
      timestampColumn,
      actionsColumn,
    ];
  }

  const isTelemetry =
    entityName.toLowerCase().includes('reading') ||
    entityName.toLowerCase().includes('interval') ||
    entityName.toLowerCase().includes('telemetry') ||
    (sampleRecord &&
      typeof sampleRecord === 'object' &&
      ('deviceId' in sampleRecord || 'device_id' in sampleRecord || 'endpoint_id' in sampleRecord));

  if (isTelemetry) {
    return [
      {
        id: 'deviceId',
        header: 'Device / Endpoint ID',
        cell: ({ row }) => {
          const data = (row.original.canonicalData ?? {}) as Record<string, unknown>;
          const id = String(
            data.deviceId ?? data.device_id ?? data.endpoint_id ?? row.original.sourceId,
          );
          return <CopyableIdPill value={id} truncateLength={14} />;
        },
      },
      {
        id: 'readingValue',
        header: 'Active Reading',
        cell: ({ row }) => {
          const data = (row.original.canonicalData ?? {}) as Record<string, unknown>;
          const val =
            data.reading_value ?? data.readingValue ?? data.reading ?? data.value ?? data.val;
          const uom = String(data.uom ?? data.unit ?? '');
          if (val !== undefined && val !== null && Number.isFinite(Number(val))) {
            return (
              <span className="text-xs font-semibold text-foreground font-mono">
                {Number(val).toLocaleString()}
                {uom ? ` ${uom}` : ''}
              </span>
            );
          }
          return <span className="text-xs text-muted-foreground">—</span>;
        },
      },
      {
        id: 'intervalTime',
        header: 'Interval Period',
        cell: ({ row }) => {
          const data = (row.original.canonicalData ?? {}) as Record<string, unknown>;
          const start = data.interval_start ?? data.timestamp ?? data.period;
          return (
            <span className="text-xs text-muted-foreground font-mono">{String(start ?? '—')}</span>
          );
        },
      },
      { ...deliveryColumn, header: 'Delivery Status' },
      timestampColumn,
      actionsColumn,
    ];
  }

  const isShipment =
    entityName.toLowerCase().includes('load') ||
    entityName.toLowerCase().includes('tender') ||
    entityName.toLowerCase().includes('shipment') ||
    (sampleRecord &&
      typeof sampleRecord === 'object' &&
      ('tender_id' in sampleRecord || 'load_id' in sampleRecord));

  if (isShipment) {
    return [
      {
        id: 'loadId',
        header: 'Load / Tender #',
        cell: ({ row }) => {
          const data = (row.original.canonicalData ?? {}) as Record<string, unknown>;
          const id = String(
            data.tender_id ?? data.load_id ?? data.shipment_number ?? row.original.sourceId,
          );
          return <CopyableIdPill value={id} truncateLength={14} />;
        },
      },
      {
        id: 'route',
        header: 'Origin → Destination',
        cell: ({ row }) => {
          const data = (row.original.canonicalData ?? {}) as Record<string, unknown>;
          const origin = String(data.origin_city ?? data.origin ?? '—');
          const dest = String(data.destination_city ?? data.destination ?? '—');
          return (
            <span className="text-xs text-foreground font-medium">
              {origin} → {dest}
            </span>
          );
        },
      },
      {
        id: 'carrier',
        header: 'Carrier',
        cell: ({ row }) => {
          const data = (row.original.canonicalData ?? {}) as Record<string, unknown>;
          return (
            <span className="text-xs text-muted-foreground">
              {String(data.carrier ?? data.scac ?? '—')}
            </span>
          );
        },
      },
      deliveryColumn,
      timestampColumn,
      actionsColumn,
    ];
  }

  const dynamicCols: ColumnDef<NormalizedRecord>[] = [
    {
      id: 'primaryIdentifier',
      header: 'Identifier',
      cell: ({ row }) => (
        <div className="flex items-center gap-2">
          <span className="font-semibold text-foreground">{row.original.sourceId}</span>
          <CopyableIdPill value={row.original.sourceId} truncateLength={14} />
        </div>
      ),
    },
  ];

  if (sampleRecord && typeof sampleRecord === 'object') {
    const excludedKeys = new Set([
      'transformation_id',
      'transformation_version',
      'extensions',
      'canonical_id',
    ]);
    const keys = Object.keys(sampleRecord)
      .filter((k) => !excludedKeys.has(k))
      .slice(0, 4);

    for (const k of keys) {
      dynamicCols.push({
        id: k,
        header: formatHeaderLabel(k),
        cell: ({ row }) => {
          const data = row.original.canonicalData as Record<string, unknown>;
          return (
            <span className="text-xs text-foreground truncate max-w-[180px] block">
              {formatCellValue(data[k])}
            </span>
          );
        },
      });
    }
  }

  dynamicCols.push(
    { ...deliveryColumn, header: 'Delivery Status' },
    { ...timestampColumn, id: 'timestamp', header: 'Updated' },
    actionsColumn,
  );

  return dynamicCols;
}
