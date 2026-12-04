import { Button, Card, SearchableSelect, type SearchableSelectOption } from '@soopa/ui';
import { FileSpreadsheet, Layers, RefreshCw } from 'lucide-react';
import React, { useMemo, useState } from 'react';
import { useConnectionEntitiesQuery } from '../../application/use-connection-entity-queries';
import { useIntervalReconciliationQuery } from '../../application/use-interval-queries';
import {
  useNormalizedRecordsQuery,
  useOutboundRecordsQuery,
} from '../../application/use-record-queries';
import { useRecentTracesQuery } from '../../application/use-trace-queries';
import { IpCapability } from '../../domain/capabilities';
import { TraceStatus } from '../../domain/enums';
import type { IpTraceLineageItem, NormalizedRecord } from '../../domain/trace';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { IpIntervalStreamsPage } from '../intervals/IpIntervalStreamsPage';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { FailedEventsAttentionPanel } from './FailedEventsAttentionPanel';
import { RecordsTable } from './RecordsTable';

export interface DataExplorerProps {
  readonly connectionId?: string;
  readonly initialEntityKey?: string;
  readonly onEntityChange?: (entityKey: string | undefined) => void;
  readonly onOpenTraceStitches?: (traceId: string) => void;
}

export function isIntervalEntityKey(entityKey: string): boolean {
  const lower = entityKey.toLowerCase();
  return lower.includes('interval') || lower.includes('telemetry') || lower.includes('reading');
}

interface EntityGroup {
  readonly key: string;
  readonly displayName: string;
  readonly records: readonly NormalizedRecord[];
}

export function deriveFriendlyEntityName(typeKey: string): string {
  const lower = typeKey.toLowerCase();
  if (lower.includes('invoice')) return 'Invoices';
  if (lower.includes('order')) return 'Orders';
  if (lower.includes('telemetry') || lower.includes('reading') || lower.includes('interval')) {
    return 'Interval Readings';
  }
  if (lower.includes('load') || lower.includes('tender') || lower.includes('shipment')) {
    return 'Shipment Loads';
  }
  if (lower.includes('customer')) return 'Customers';
  if (lower.includes('device')) return 'Devices';

  // Fallback: strip canonical/domain prefixes and version suffixes
  return typeKey
    .replace(/^canonical[._]/i, '')
    .replace(/^domain[._]/i, '')
    .replace(/[._]v\d+$/i, '')
    .replace(/[._]/g, ' ')
    .toLowerCase()
    .replace(/\b\w/g, (c) => c.toUpperCase())
    .trim();
}

const DEFAULT_FALLBACK_ENTITIES: readonly string[] = [
  'Orders',
  'Invoices',
  'Interval Readings',
  'Customers',
];

export function DataExplorer({
  connectionId,
  initialEntityKey,
  onEntityChange,
  onOpenTraceStitches,
}: DataExplorerProps) {
  const { navigation, hasCapability } = useIpWorkspace();
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const canReadTraces = hasCapability(IpCapability.TRACES_READ);

  const [selectedEntityKey, setSelectedEntityKey] = useState<string>(initialEntityKey ?? '');
  const [prevInitialEntityKey, setPrevInitialEntityKey] = useState<string | undefined>(
    initialEntityKey,
  );

  if (initialEntityKey !== prevInitialEntityKey) {
    setPrevInitialEntityKey(initialEntityKey);
    setSelectedEntityKey(initialEntityKey ?? '');
  }

  const handleSelectEntity = (nextKey: string): void => {
    setSelectedEntityKey(nextKey);
    onEntityChange?.(nextKey || undefined);
  };

  // Queries
  const normalizedQuery = useNormalizedRecordsQuery({ connectionId, limit: 100 });
  const outboundQuery = useOutboundRecordsQuery({ connectionId, limit: 100 });
  const connectionEntitiesView = useConnectionEntitiesQuery(
    connectionId ?? '',
    canReadFlows && Boolean(connectionId),
  );
  const intervalReconciliationQuery = useIntervalReconciliationQuery({
    connectionId,
    recentLimit: 1,
  });
  const failedTracesQuery = useRecentTracesQuery(
    { status: TraceStatus.FAILED, limit: 25 },
    canReadTraces,
  );
  const rejectedTracesQuery = useRecentTracesQuery(
    { status: TraceStatus.REJECTED, limit: 25 },
    canReadTraces,
  );

  const allRecords = normalizedQuery.data ?? [];
  const outboundRecords = outboundQuery.data ?? [];
  const configuredEntities = connectionEntitiesView.data ?? [];
  const intervalBatchCount = intervalReconciliationQuery.data?.totalBatches ?? 0;
  const hasIntervalData =
    intervalBatchCount > 0 || (intervalReconciliationQuery.data?.recentBatches.length ?? 0) > 0;

  const attentionTraces = useMemo<readonly IpTraceLineageItem[]>(() => {
    const byTraceId = new Map<string, IpTraceLineageItem>();
    for (const item of failedTracesQuery.data ?? []) {
      byTraceId.set(item.traceId, item);
    }
    for (const item of rejectedTracesQuery.data ?? []) {
      byTraceId.set(item.traceId, item);
    }
    return Array.from(byTraceId.values()).sort((a, b) =>
      (b.createdAt ?? '').localeCompare(a.createdAt ?? ''),
    );
  }, [failedTracesQuery.data, rejectedTracesQuery.data]);

  // Group records by discovered business entity (avoiding cross-vertical static pollution)
  const entityGroups = useMemo<readonly EntityGroup[]>(() => {
    const groupsMap = new Map<string, NormalizedRecord[]>();

    // 1. Register Control Plane configured connection entities
    for (const ent of configuredEntities) {
      const name = deriveFriendlyEntityName(ent.streamName);
      if (!groupsMap.has(name)) {
        groupsMap.set(name, []);
      }
    }

    // 2. Map fetched records into their matching entity group
    for (const record of allRecords) {
      const friendlyName = deriveFriendlyEntityName(record.canonicalType);
      const list = groupsMap.get(friendlyName) ?? [];
      list.push(record);
      groupsMap.set(friendlyName, list);
    }

    // 3. Surface Interval Readings automatically when interval data exists
    if (hasIntervalData && !groupsMap.has('Interval Readings')) {
      groupsMap.set('Interval Readings', []);
    }

    // 4. Preserve deep-linked entity selections
    if (initialEntityKey && !groupsMap.has(initialEntityKey)) {
      groupsMap.set(initialEntityKey, []);
    }

    // 5. Fallback defaults only when the tenant has zero discovered or configured entities
    if (groupsMap.size === 0) {
      for (const name of DEFAULT_FALLBACK_ENTITIES) {
        groupsMap.set(name, []);
      }
    }

    return Array.from(groupsMap.entries())
      .map(([name, recs]) => ({
        key: name,
        displayName: name,
        records: recs,
      }))
      .sort((a, b) => {
        const weightA =
          a.records.length > 0
            ? a.records.length
            : isIntervalEntityKey(a.key)
              ? intervalBatchCount
              : 0;
        const weightB =
          b.records.length > 0
            ? b.records.length
            : isIntervalEntityKey(b.key)
              ? intervalBatchCount
              : 0;
        if (weightB !== weightA) {
          return weightB - weightA;
        }
        return a.displayName.localeCompare(b.displayName);
      });
  }, [allRecords, configuredEntities, hasIntervalData, initialEntityKey, intervalBatchCount]);

  // Options for single SearchableSelect dropdown
  const entityOptions: readonly SearchableSelectOption[] = useMemo(() => {
    return entityGroups.map((group) => {
      const isIntervalOnly = isIntervalEntityKey(group.key) && group.records.length === 0;
      const badgeLabel = isIntervalOnly
        ? intervalBatchCount > 0
          ? `${intervalBatchCount} ${intervalBatchCount === 1 ? 'batch' : 'batches'}`
          : 'Interval rollups'
        : `${group.records.length} ${group.records.length === 1 ? 'record' : 'records'}`;

      return {
        value: group.key,
        label: (
          <div className="flex items-center justify-between w-full gap-3 py-0.5">
            <span className="font-medium text-foreground">{group.displayName}</span>
            <span className="text-[11px] font-mono text-muted-foreground px-1.5 py-0.5 bg-muted rounded-full">
              {badgeLabel}
            </span>
          </div>
        ),
        searchString: `${group.displayName} ${group.key}`,
      };
    });
  }, [entityGroups, intervalBatchCount]);

  // Active entity selection - Action-driven only (No default fallback)
  const activeEntity = useMemo(() => {
    if (!selectedEntityKey) return null;
    return entityGroups.find((g) => g.key === selectedEntityKey) ?? null;
  }, [entityGroups, selectedEntityKey]);

  const combinedProblem =
    normalizedQuery.problem ?? outboundQuery.problem ?? connectionEntitiesView.problem;

  return (
    <div className="space-y-6">
      <ApiProblemBanner
        problem={combinedProblem}
        onRetry={() => {
          void normalizedQuery.refetch();
          void outboundQuery.refetch();
          if (canReadFlows && connectionId) {
            void connectionEntitiesView.refetch();
          }
        }}
      />

      {/* Top Toolbar: Action-Driven Searchable Entity Combobox */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-4">
        <div className="flex items-center gap-3 w-full sm:max-w-md">
          <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider whitespace-nowrap">
            Business Entity:
          </span>
          <div className="flex-1">
            <SearchableSelect
              options={entityOptions}
              value={activeEntity?.key ?? ''}
              onChange={handleSelectEntity}
              placeholder="Select an entity to explore..."
              searchPlaceholder="Type entity name to search..."
              emptyText="No matching entities found."
            />
          </div>
        </div>

        {activeEntity ? (
          <div className="flex items-center gap-3">
            <span className="text-xs text-muted-foreground font-mono">
              Viewing{' '}
              <span className="font-semibold text-foreground">{activeEntity.displayName}</span>
              {!isIntervalEntityKey(activeEntity.key) ? (
                <>
                  {' '}
                  ·{' '}
                  <span className="font-semibold text-foreground">
                    {activeEntity.records.length}
                  </span>{' '}
                  records
                </>
              ) : null}
            </span>
            <Button
              type="button"
              variant="ghost"
              size="xs"
              onClick={() => handleSelectEntity('')}
              className="text-xs text-muted-foreground hover:text-foreground h-7"
            >
              Clear Selection
            </Button>
          </div>
        ) : null}
      </div>

      {/* Surface pre-normalization failed or rejected events inline (EDI parity) */}
      {canReadTraces ? (
        <FailedEventsAttentionPanel
          items={attentionTraces}
          isTenantWideScope={Boolean(connectionId)}
          onInspectTrace={(traceId) => navigation.toTraceDetail(traceId)}
        />
      ) : null}

      {/* Primary View: Selected Business Entity Table, Seamless Interval View, or Placeholder */}
      {activeEntity === null ? (
        <Card className="rounded-xl border border-dashed border-border p-12 text-center bg-card/20">
          <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-xl bg-muted/60 text-muted-foreground mb-3">
            <Layers className="h-5 w-5" />
          </div>
          <h3 className="text-sm font-semibold text-foreground">No Entity Selected</h3>
          <p className="text-xs text-muted-foreground mt-1">
            Select a business entity from the dropdown above to view records.
          </p>
        </Card>
      ) : isIntervalEntityKey(activeEntity.key) ? (
        <div className="space-y-6">
          <IpIntervalStreamsPage embedded initialConnectionId={connectionId} />
          {activeEntity.records.length > 0 ? (
            <RecordsTable
              entityName={activeEntity.displayName}
              records={activeEntity.records}
              isLoading={normalizedQuery.isLoading}
              outboundRecords={outboundRecords}
              onOpenTraceStitches={onOpenTraceStitches}
            />
          ) : null}
        </div>
      ) : normalizedQuery.isLoading || activeEntity.records.length > 0 ? (
        <RecordsTable
          entityName={activeEntity.displayName}
          records={activeEntity.records}
          isLoading={normalizedQuery.isLoading}
          outboundRecords={outboundRecords}
          onOpenTraceStitches={onOpenTraceStitches}
        />
      ) : (
        <Card className="rounded-xl border border-dashed border-border p-12 text-center bg-card/50">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-muted/60 text-muted-foreground mb-4">
            <FileSpreadsheet className="h-6 w-6" />
          </div>
          <h3 className="text-sm font-semibold text-foreground mb-1">
            No synced records found for {activeEntity.displayName}
          </h3>
          <p className="text-xs text-muted-foreground max-w-md mx-auto mb-4">
            No business records for {activeEntity.displayName} have been ingested under the current
            connection filter. Synced records appear automatically upon inbound webhook receipt or
            scheduled extraction.
          </p>
          <div className="flex items-center justify-center gap-3">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void normalizedQuery.refetch()}
              className="text-xs gap-1.5"
            >
              <RefreshCw className="h-3 w-3" />
              <span>Refresh Records</span>
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => handleSelectEntity('')}
              className="text-xs"
            >
              Choose Another Entity
            </Button>
          </div>
        </Card>
      )}
    </div>
  );
}
