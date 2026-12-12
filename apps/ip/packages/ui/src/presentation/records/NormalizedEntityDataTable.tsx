import { Button, DataTable, StatusBadge, StatusTone } from '@soopa/ui';
import type { ColumnDef } from '@tanstack/react-table';
import { Database, RefreshCw } from 'lucide-react';
import React, { useCallback, useMemo, useState } from 'react';
import {
  useNormalizedRecordsQuery,
  useOutboundRecordsQuery,
  useReplicaRecordsQuery,
} from '../../application/use-record-queries';
import { IpCapability } from '../../domain/capabilities';
import type { ConnectionEntityField } from '../../domain/connection-entity';
import type { IpEntityRecordSourceView } from '../../domain/search-params';
import type { NormalizedRecord, OutboundRecord } from '../../domain/trace';
import { isOutboundDelivered, isOutboundFailed } from '../../domain/trace-helpers';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { formatRelativeTimestamp } from '../shared/status-mapping';
import {
  convertReplicaToNormalizedRecord,
  formatRecordFieldLabel,
  INTERNAL_METADATA_KEYS,
  idempotencyKeyMatchesToken,
  isRecordFieldPrimaryKey,
  REPLICA_CANONICAL_TYPE_PREFIX,
  stripReplicaTypePrefix,
} from './record-detail-model';

export interface NormalizedEntityDataTableProps {
  readonly connectionId?: string;
  readonly streamName: string;
  readonly canonicalEntityType?: string | null;
  readonly fields?: readonly ConnectionEntityField[];
  readonly primaryKey?: readonly string[];
  /**
   * Optional pre-fetched records (used by cross-connection Data Explorer & Stitch Data views
   * so every surface shares this exact unified table without duplicating queries).
   */
  readonly records?: readonly NormalizedRecord[];
  readonly outboundRecords?: readonly OutboundRecord[];
  readonly isLoading?: boolean;
  readonly onRefresh?: () => void;
  readonly connectionNamesById?: ReadonlyMap<string, string>;
  readonly showConnectionColumn?: boolean;
  readonly from?: IpEntityRecordSourceView;
  readonly explorerEntityKey?: string;
  readonly stitchId?: string;
  readonly emptyAction?: React.ReactNode;
  readonly onSelectRecord?: (record: NormalizedRecord) => void;
}

function formatDateCompact(isoString: string): string {
  try {
    const d = new Date(isoString);
    if (Number.isNaN(d.getTime())) return isoString;
    return d.toISOString().replace('T', ' ').slice(0, 19);
  } catch {
    return isoString;
  }
}

function renderDeliveryStatusBadge(outs: readonly OutboundRecord[]): React.JSX.Element {
  if (outs.length === 0) {
    return <StatusBadge label="SYNCED" tone={StatusTone.NEUTRAL} />;
  }

  if (outs.length === 1) {
    const out = outs[0];
    if (!out) {
      return <StatusBadge label="SYNCED" tone={StatusTone.NEUTRAL} />;
    }
    const isFailed = isOutboundFailed(out);
    const isDelivered = isOutboundDelivered(out);
    const appName = out.appId.replace(/[_-]/g, ' ').toUpperCase();
    return (
      <StatusBadge
        label={
          isFailed
            ? `${out.responseStatusCode ?? 'ERR'} FAILED (${appName})`
            : isDelivered
              ? `DELIVERED (${appName})`
              : `${out.status} (${appName})`
        }
        tone={
          isFailed ? StatusTone.CRITICAL : isDelivered ? StatusTone.HEALTHY : StatusTone.WARNING
        }
      />
    );
  }

  const failedCount = outs.filter(isOutboundFailed).length;
  const deliveredCount = outs.filter(isOutboundDelivered).length;

  if (failedCount > 0) {
    return (
      <StatusBadge label={`${failedCount}/${outs.length} FAILED`} tone={StatusTone.CRITICAL} />
    );
  }
  if (deliveredCount === outs.length) {
    return <StatusBadge label={`DELIVERED (${outs.length})`} tone={StatusTone.HEALTHY} />;
  }
  return (
    <StatusBadge label={`${deliveredCount}/${outs.length} DELIVERED`} tone={StatusTone.WARNING} />
  );
}

export function NormalizedEntityDataTable({
  connectionId,
  streamName,
  canonicalEntityType,
  fields,
  primaryKey = [],
  records: providedRecords,
  outboundRecords: providedOutbounds,
  isLoading: providedIsLoading = false,
  onRefresh: providedOnRefresh,
  connectionNamesById,
  showConnectionColumn = false,
  from,
  explorerEntityKey,
  stitchId,
  emptyAction,
  onSelectRecord,
}: NormalizedEntityDataTableProps): React.JSX.Element {
  const { navigation, hasCapability } = useIpWorkspace();
  const canReadCanonical = hasCapability(IpCapability.RECORDS_CANONICAL_READ);
  const canReadRaw = hasCapability(IpCapability.RECORDS_RAW_READ);
  const isControlledRecords = providedRecords !== undefined;
  const isReplicaOnlyTier = !isControlledRecords && !canonicalEntityType;
  const [search, setSearch] = useState('');

  const normalizedQuery = useNormalizedRecordsQuery(
    {
      connectionId,
      canonicalType: canonicalEntityType ?? undefined,
      limit: 100,
    },
    !isControlledRecords && canReadCanonical && !isReplicaOnlyTier,
  );
  const shouldFallbackToReplica =
    !isReplicaOnlyTier &&
    !normalizedQuery.isLoading &&
    !normalizedQuery.problem &&
    (normalizedQuery.data?.length ?? 0) === 0;
  const replicaQuery = useReplicaRecordsQuery(
    { connectionId, stream: streamName, limit: 100 },
    !isControlledRecords && canReadRaw && (isReplicaOnlyTier || shouldFallbackToReplica),
  );
  const outboundQuery = useOutboundRecordsQuery(
    { connectionId, limit: 100 },
    providedOutbounds === undefined && canReadCanonical,
  );

  const activeQuery = isReplicaOnlyTier ? replicaQuery : normalizedQuery;
  const activeProblem = isControlledRecords
    ? null
    : isReplicaOnlyTier
      ? replicaQuery.problem
      : (normalizedQuery.problem ??
        ((normalizedQuery.data?.length ?? 0) === 0 ? replicaQuery.problem : null));

  const handleRefreshRecords = () => {
    if (providedOnRefresh) {
      providedOnRefresh();
      return;
    }
    if (isReplicaOnlyTier) {
      if (canReadRaw) void replicaQuery.refetch();
      if (providedOutbounds === undefined && canReadCanonical) void outboundQuery.refetch();
      return;
    }
    if (canReadCanonical) {
      void normalizedQuery.refetch();
      if (providedOutbounds === undefined) void outboundQuery.refetch();
    }
    if (canReadRaw && (normalizedQuery.data?.length ?? 0) === 0) {
      void replicaQuery.refetch();
    }
  };

  // Tier A reads from entity-specific L3 canonical tables; Tier B falls back cleanly to L2 replica_records
  const matchingRecords = useMemo<readonly NormalizedRecord[]>(() => {
    if (providedRecords !== undefined) {
      return providedRecords;
    }
    const allNormalized = canonicalEntityType ? (normalizedQuery.data ?? []) : [];
    if (allNormalized.length > 0) {
      return allNormalized;
    }
    const replicaRecords = replicaQuery.data ?? [];
    return replicaRecords.map(convertReplicaToNormalizedRecord);
  }, [providedRecords, normalizedQuery.data, replicaQuery.data, canonicalEntityType]);

  const effectiveOutbounds = useMemo<readonly OutboundRecord[]>(
    () => providedOutbounds ?? outboundQuery.data ?? [],
    [providedOutbounds, outboundQuery.data],
  );

  const { outboundsByCorrelation, outboundsByTrace, traceRecordCounts, sharedCorrelationIds } =
    useMemo(() => {
      const byCorr = new Map<string, Map<string, OutboundRecord>>();
      const byTrace = new Map<string, Map<string, OutboundRecord>>();
      for (const out of effectiveOutbounds) {
        if (out.correlationId && out.correlationId !== out.traceId) {
          const bucket = byCorr.get(out.correlationId) ?? new Map<string, OutboundRecord>();
          bucket.set(out.id, out);
          byCorr.set(out.correlationId, bucket);
        }
        if (out.traceId) {
          const bucket = byTrace.get(out.traceId) ?? new Map<string, OutboundRecord>();
          bucket.set(out.id, out);
          byTrace.set(out.traceId, bucket);
        }
      }
      const counts = new Map<string, number>();
      const corrCounts = new Map<string, number>();
      const sharedCorrs = new Set<string>();
      for (const rec of matchingRecords) {
        if (rec.traceId) {
          counts.set(rec.traceId, (counts.get(rec.traceId) ?? 0) + 1);
        }
        if (rec.correlationId) {
          const next = (corrCounts.get(rec.correlationId) ?? 0) + 1;
          corrCounts.set(rec.correlationId, next);
          if (next > 1) {
            sharedCorrs.add(rec.correlationId);
          }
        }
      }
      return {
        outboundsByCorrelation: byCorr,
        outboundsByTrace: byTrace,
        traceRecordCounts: counts,
        sharedCorrelationIds: sharedCorrs,
      };
    }, [effectiveOutbounds, matchingRecords]);

  const getOutboundsForRecord = useCallback(
    (rec: NormalizedRecord): readonly OutboundRecord[] => {
      if (
        rec.correlationId &&
        rec.correlationId !== rec.traceId &&
        !sharedCorrelationIds.has(rec.correlationId)
      ) {
        const byCorr = outboundsByCorrelation.get(rec.correlationId);
        if (byCorr && byCorr.size > 0) {
          return Array.from(byCorr.values());
        }
      }
      if (!sharedCorrelationIds.has(rec.sourceId)) {
        const bySource = outboundsByCorrelation.get(rec.sourceId);
        if (bySource && bySource.size > 0) {
          return Array.from(bySource.values());
        }
      }
      const traceBucket = rec.traceId ? outboundsByTrace.get(rec.traceId) : undefined;
      if (!traceBucket || traceBucket.size === 0) {
        return [];
      }
      const traceOutbounds = Array.from(traceBucket.values());
      const idempotencyMatches = traceOutbounds.filter(
        (out) =>
          out.idempotencyKey &&
          (idempotencyKeyMatchesToken(out.idempotencyKey, rec.id) ||
            idempotencyKeyMatchesToken(out.idempotencyKey, rec.sourceId)),
      );
      if (idempotencyMatches.length > 0) {
        return idempotencyMatches;
      }
      if ((traceRecordCounts.get(rec.traceId) ?? 0) <= 1) {
        return traceOutbounds;
      }
      return [];
    },
    [outboundsByCorrelation, outboundsByTrace, sharedCorrelationIds, traceRecordCounts],
  );

  const activeIsRefreshing = isControlledRecords
    ? providedIsLoading
    : activeQuery.isFetching || (shouldFallbackToReplica && replicaQuery.isFetching);
  const activeIsLoading = isControlledRecords
    ? providedIsLoading && matchingRecords.length === 0
    : matchingRecords.length === 0 &&
      (isReplicaOnlyTier
        ? replicaQuery.isLoading
        : normalizedQuery.isLoading ||
          (canReadRaw && shouldFallbackToReplica && replicaQuery.isLoading));

  // Client-side search across all fields of the record
  const filteredRows = useMemo<readonly NormalizedRecord[]>(() => {
    const query = search.trim().toLowerCase();
    if (!query) return matchingRecords;

    return matchingRecords.filter((record) => {
      if (record.sourceId.toLowerCase().includes(query)) return true;
      if (record.id.toLowerCase().includes(query)) return true;
      if (record.canonicalType.toLowerCase().includes(query)) return true;
      if (record.connectionId.toLowerCase().includes(query)) return true;

      const dataObj = record.canonicalData;
      if (dataObj && typeof dataObj === 'object') {
        for (const val of Object.values(dataObj)) {
          if (val !== null && val !== undefined) {
            if (String(val).toLowerCase().includes(query)) return true;
          }
        }
      }
      return false;
    });
  }, [matchingRecords, search]);

  const resolveRecordNavParams = useCallback(
    (record: NormalizedRecord) => {
      const targetConnectionId = record.connectionId || connectionId || undefined;
      const targetStream = streamName || stripReplicaTypePrefix(record.canonicalType) || undefined;
      const targetCanonicalType = record.canonicalType.startsWith(REPLICA_CANONICAL_TYPE_PREFIX)
        ? undefined
        : record.canonicalType;
      return {
        connectionId: targetConnectionId,
        stream: targetStream,
        canonicalType: targetCanonicalType,
        traceId: record.traceId || undefined,
        from: from ?? 'entity',
        entity: from === 'explorer' ? explorerEntityKey || streamName : undefined,
        stitchId: from === 'stitch' ? stitchId : undefined,
      };
    },
    [connectionId, explorerEntityKey, from, stitchId, streamName],
  );

  const handleRowClick = useCallback(
    (record: NormalizedRecord) => {
      if (onSelectRecord) {
        onSelectRecord(record);
        return;
      }
      if (navigation.toRecordDetail) {
        navigation.toRecordDetail(record.id, resolveRecordNavParams(record));
      } else if (record.traceId) {
        navigation.toTraceDetail(record.traceId);
      }
    },
    [onSelectRecord, resolveRecordNavParams, navigation],
  );

  const resolveRowHref = useCallback(
    (record: NormalizedRecord): string | undefined => {
      if (navigation.getRecordDetailHref) {
        return navigation.getRecordDetailHref(record.id, resolveRecordNavParams(record));
      }
      return record.traceId ? navigation.getTraceHref?.(record.traceId) : undefined;
    },
    [resolveRecordNavParams, navigation],
  );

  const canOpenRecordDetail = Boolean(onSelectRecord || navigation.toRecordDetail);

  // Pure Airtable-style data grid columns (PK first + dynamic attributes + Delivery + Synced At)
  const columns = useMemo<readonly ColumnDef<NormalizedRecord, unknown>[]>(() => {
    const attributeKeys: string[] = [];
    if (matchingRecords.length > 0) {
      for (const record of matchingRecords) {
        if (record.canonicalData && typeof record.canonicalData === 'object') {
          for (const key of Object.keys(record.canonicalData)) {
            if (!INTERNAL_METADATA_KEYS.has(key) && !attributeKeys.includes(key)) {
              attributeKeys.push(key);
            }
          }
        }
      }
    } else if (fields && fields.length > 0) {
      for (const f of fields) {
        if (!attributeKeys.includes(f.name)) {
          attributeKeys.push(f.name);
        }
      }
    }

    if (attributeKeys.length === 0) {
      attributeKeys.push('source_id');
    }

    const sortedAttributeKeys = [...attributeKeys].sort((a, b) => {
      const aIsPk = isRecordFieldPrimaryKey(a, primaryKey);
      const bIsPk = isRecordFieldPrimaryKey(b, primaryKey);
      if (aIsPk && !bIsPk) return -1;
      if (!aIsPk && bIsPk) return 1;
      return 0;
    });

    const dynamicCols: ColumnDef<NormalizedRecord, unknown>[] = sortedAttributeKeys.map((key) => {
      const isPk = isRecordFieldPrimaryKey(key, primaryKey);
      const label = formatRecordFieldLabel(key);

      return {
        id: `attr_${key}`,
        accessorFn: (row) => {
          if (
            key in row.canonicalData &&
            row.canonicalData[key] !== undefined &&
            row.canonicalData[key] !== null
          ) {
            return row.canonicalData[key];
          }
          if (key === 'source_id' || key === 'record_id') {
            return row.sourceId;
          }
          if (key === 'id') {
            return row.id;
          }
          if (key === 'trace_id' || key === 'traceId') {
            return row.traceId;
          }
          return null;
        },
        header: () => (
          <div className="flex items-center gap-1.5">
            <span>{label}</span>
            {isPk ? (
              <span className="rounded bg-primary/10 px-1 py-0.5 font-mono text-[10px] font-medium text-brand-ink">
                PK
              </span>
            ) : null}
          </div>
        ),
        meta: {
          cellClassName: 'whitespace-nowrap',
        },
        cell: ({ getValue }) => {
          const val = getValue();
          if (val === null || val === undefined) {
            return <span className="font-mono text-xs text-muted-foreground">—</span>;
          }

          if (typeof val === 'boolean') {
            return (
              <StatusBadge
                label={val ? 'TRUE' : 'FALSE'}
                tone={val ? StatusTone.HEALTHY : StatusTone.NEUTRAL}
              />
            );
          }

          if (typeof val === 'number') {
            return (
              <span className="font-mono text-xs tabular-nums text-foreground">
                {val.toLocaleString(undefined, { maximumFractionDigits: 4 })}
              </span>
            );
          }

          if (typeof val === 'string') {
            if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(val)) {
              return (
                <span className="font-mono text-xs text-foreground">{formatDateCompact(val)}</span>
              );
            }
            return (
              <span
                className={
                  isPk ? 'font-mono text-xs font-medium text-foreground' : 'text-xs text-foreground'
                }
              >
                {val}
              </span>
            );
          }

          if (typeof val === 'object') {
            const rawJson = JSON.stringify(val);
            return (
              <span
                className="block max-w-[200px] truncate font-mono text-[11px] text-muted-foreground"
                title={rawJson}
              >
                {rawJson}
              </span>
            );
          }

          return <span className="text-xs text-foreground">{String(val)}</span>;
        },
      };
    });

    if (showConnectionColumn) {
      dynamicCols.push({
        id: 'connection',
        header: 'Connection',
        meta: { cellClassName: 'whitespace-nowrap' },
        cell: ({ row }) => (
          <span className="text-xs text-muted-foreground">
            {connectionNamesById?.get(row.original.connectionId) ?? row.original.connectionId}
          </span>
        ),
      });
    }

    dynamicCols.push({
      id: 'deliveryStatus',
      header: 'Delivery',
      meta: { cellClassName: 'whitespace-nowrap' },
      cell: ({ row }) => renderDeliveryStatusBadge(getOutboundsForRecord(row.original)),
    });

    dynamicCols.push({
      accessorKey: 'normalizedAt',
      header: 'Synced At',
      meta: { cellClassName: 'whitespace-nowrap' },
      cell: ({ row }) => (
        <span className="text-xs text-muted-foreground whitespace-nowrap">
          {formatRelativeTimestamp(row.original.normalizedAt)}
        </span>
      ),
    });

    return dynamicCols;
  }, [
    fields,
    primaryKey,
    matchingRecords,
    showConnectionColumn,
    connectionNamesById,
    getOutboundsForRecord,
  ]);

  if (!isControlledRecords && isReplicaOnlyTier && !canReadRaw) {
    return (
      <IpAccessRestrictedCard
        title="Replica Records Restricted"
        description="Inspecting raw replica records for Tier B entities requires raw record read permissions in this tenant."
        requiredCapability={IpCapability.RECORDS_RAW_READ}
      />
    );
  }

  if (!isControlledRecords && !isReplicaOnlyTier && !canReadCanonical) {
    return (
      <IpAccessRestrictedCard
        title="Normalized Records Restricted"
        description="Inspecting synced canonical records requires canonical record read permissions in this tenant."
        requiredCapability={IpCapability.RECORDS_CANONICAL_READ}
      />
    );
  }

  return (
    <DataTable
      variant="grid"
      maxHeight="520px"
      data={filteredRows}
      columns={columns}
      getRowId={(row) => row.id}
      ariaLabel={`${streamName} records table`}
      isLoading={activeIsLoading}
      errorMessage={
        activeProblem
          ? `Failed to load records: ${activeProblem.message || activeProblem.code}`
          : null
      }
      onRetry={handleRefreshRecords}
      searchValue={search}
      onSearchChange={setSearch}
      searchPlaceholder="Search in records..."
      searchAriaLabel={`Search ${streamName} records`}
      hasActiveFilters={search.trim().length > 0}
      onClearFilters={() => setSearch('')}
      totalUnfilteredCount={matchingRecords.length}
      onRowClick={canOpenRecordDetail ? handleRowClick : undefined}
      getRowHref={canOpenRecordDetail ? resolveRowHref : undefined}
      pageSize={15}
      emptyIcon={<Database aria-hidden="true" className="h-5 w-5" />}
      emptyTitle={
        isReplicaOnlyTier
          ? `No replica records found for "${streamName}".`
          : `No normalized records found for "${streamName}".`
      }
      emptyDescription="Run a sync to populate records."
      emptyAction={emptyAction}
      noMatchesTitle={`No records matching "${search}".`}
      toolbarRight={
        <div className="flex items-center gap-2">
          <span className="hidden items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-foreground sm:inline-flex">
            <Database aria-hidden="true" className="h-3.5 w-3.5 text-brand-ink shrink-0" />
            <span>{formatRecordFieldLabel(streamName)}</span>
          </span>
          <span className="rounded-full border border-border bg-muted/80 px-2.5 py-0.5 font-mono text-[11px] font-medium tabular-nums text-muted-foreground">
            Showing {filteredRows.length.toLocaleString()}{' '}
            {filteredRows.length === 1 ? 'record' : 'records'}
            {!isControlledRecords ? ' (recent preview, max 100)' : ''}
          </span>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleRefreshRecords}
            disabled={activeIsRefreshing}
            className="h-8 w-8 p-0"
            aria-label="Refresh records"
            title="Refresh records"
          >
            <RefreshCw
              aria-hidden="true"
              className={`h-3.5 w-3.5 ${activeIsRefreshing ? 'animate-spin' : ''}`}
            />
          </Button>
        </div>
      }
    />
  );
}
