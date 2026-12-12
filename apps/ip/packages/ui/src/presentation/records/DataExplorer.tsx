import { Button, Card, SearchableSelect, type SearchableSelectOption } from '@soopa/ui';
import { Layers } from 'lucide-react';
import React, { useMemo, useState } from 'react';
import { useConnectionEntitiesQuery } from '../../application/use-connection-entity-queries';
import { useIntervalReconciliationQuery } from '../../application/use-interval-queries';
import {
  useNormalizedRecordsQuery,
  useOutboundRecordsQuery,
  useReplicaRecordsQuery,
} from '../../application/use-record-queries';
import { useRecentTracesQuery } from '../../application/use-trace-queries';
import { IpCapability } from '../../domain/capabilities';
import type { ConnectionEntityField } from '../../domain/connection-entity';
import { TraceStatus } from '../../domain/enums';
import type { IpTraceLineageItem, NormalizedRecord } from '../../domain/trace';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { IpIntervalStreamsPage } from '../intervals/IpIntervalStreamsPage';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { FailedEventsAttentionPanel } from './FailedEventsAttentionPanel';
import { NormalizedEntityDataTable } from './NormalizedEntityDataTable';
import { convertReplicaToNormalizedRecord } from './record-detail-model';

export interface DataExplorerProps {
  readonly connectionId?: string;
  readonly connectionNamesById?: ReadonlyMap<string, string>;
  readonly initialEntityKey?: string;
  readonly onEntityChange?: (entityKey: string | undefined) => void;
}

export function isIntervalEntityKey(entityKey: string): boolean {
  const lower = entityKey.toLowerCase();
  return lower.includes('interval') || lower.includes('telemetry') || lower.includes('reading');
}

interface EntityGroup {
  readonly key: string;
  readonly streamName: string;
  readonly displayName: string;
  readonly canonicalEntityType: string | null;
  readonly primaryKey: readonly string[];
  readonly fields: readonly ConnectionEntityField[];
  readonly records: readonly NormalizedRecord[];
}

export function deriveFriendlyEntityName(typeKey: string): string {
  return typeKey
    .replace(/^canonical[._]/i, '')
    .replace(/^domain[._]/i, '')
    .replace(/^replica:/i, '')
    .replace(/[._]v\d+$/i, '')
    .replace(/[._-]+/g, ' ')
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .toLowerCase()
    .replace(/\b\w/g, (c) => c.toUpperCase())
    .trim();
}

export function DataExplorer({
  connectionId,
  connectionNamesById,
  initialEntityKey,
  onEntityChange,
}: DataExplorerProps): React.JSX.Element {
  const { navigation, hasCapability } = useIpWorkspace();
  const canReadCanonical = hasCapability(IpCapability.RECORDS_CANONICAL_READ);
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const canReadTraces = hasCapability(IpCapability.TRACES_READ);
  const canReadRaw = hasCapability(IpCapability.RECORDS_RAW_READ);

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

  // Queries — identical canonical + Tier B replica sources as Connection -> Entity -> Data
  const normalizedQuery = useNormalizedRecordsQuery({ connectionId, limit: 100 }, canReadCanonical);
  const replicaQuery = useReplicaRecordsQuery({ connectionId, limit: 100 }, canReadRaw);
  const outboundQuery = useOutboundRecordsQuery({ connectionId, limit: 100 }, canReadCanonical);
  const connectionEntitiesView = useConnectionEntitiesQuery(
    connectionId ?? '',
    canReadFlows && Boolean(connectionId),
  );
  const intervalReconciliationQuery = useIntervalReconciliationQuery(
    {
      connectionId,
      recentLimit: 1,
    },
    canReadCanonical,
  );
  const failedTracesQuery = useRecentTracesQuery(
    { status: TraceStatus.FAILED, limit: 25 },
    canReadTraces,
  );
  const rejectedTracesQuery = useRecentTracesQuery(
    { status: TraceStatus.REJECTED, limit: 25 },
    canReadTraces,
  );
  const deadLetteredTracesQuery = useRecentTracesQuery(
    { status: TraceStatus.DEAD_LETTERED, limit: 25 },
    canReadTraces,
  );

  const allNormalized = normalizedQuery.data ?? [];
  const allReplicas = replicaQuery.data ?? [];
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
    for (const item of deadLetteredTracesQuery.data ?? []) {
      byTraceId.set(item.traceId, item);
    }
    return Array.from(byTraceId.values()).sort((a, b) =>
      (b.createdAt ?? '').localeCompare(a.createdAt ?? ''),
    );
  }, [deadLetteredTracesQuery.data, failedTracesQuery.data, rejectedTracesQuery.data]);

  // Unified entity catalog: real Control Plane streams + L3 canonical types + Tier B L2 replicas
  const entityGroups = useMemo<readonly EntityGroup[]>(() => {
    const groupsByKey = new Map<
      string,
      {
        streamName: string;
        displayName: string;
        canonicalEntityType: string | null;
        hasCanonicalRecords: boolean;
        primaryKey: readonly string[];
        fields: readonly ConnectionEntityField[];
        records: NormalizedRecord[];
        seenRecordIds: Set<string>;
      }
    >();

    const ensureGroup = (
      key: string,
      defaults: {
        streamName: string;
        displayName: string;
        canonicalEntityType: string | null;
        primaryKey: readonly string[];
        fields: readonly ConnectionEntityField[];
      },
    ) => {
      const existing = groupsByKey.get(key);
      if (existing) return existing;
      const records: NormalizedRecord[] = [];
      const created = {
        ...defaults,
        hasCanonicalRecords: defaults.canonicalEntityType !== null,
        records,
        seenRecordIds: new Set<string>(),
      };
      groupsByKey.set(key, created);
      return created;
    };

    // 1. Register Control Plane configured connection entities keyed stably by canonical type or stream name
    const keyByCanonicalType = new Map<string, string>();
    const keyByStreamName = new Map<string, string>();
    for (const ent of configuredEntities) {
      const displayName = deriveFriendlyEntityName(ent.streamName);
      const stableKey = ent.canonicalEntityType
        ? ent.canonicalEntityType.toLowerCase()
        : `stream:${ent.streamName.toLowerCase()}`;
      ensureGroup(stableKey, {
        streamName: ent.streamName,
        displayName,
        canonicalEntityType: ent.canonicalEntityType ?? null,
        primaryKey: ent.primaryKey,
        fields: ent.fields,
      });
      keyByStreamName.set(ent.streamName.toLowerCase(), stableKey);
      if (ent.canonicalEntityType) {
        keyByCanonicalType.set(ent.canonicalEntityType.toLowerCase(), stableKey);
      }
    }

    // 2. Attach L3 normalized records and promote group to Tier A so Tier B replicas never mix in
    for (const record of allNormalized) {
      const canonicalKey = record.canonicalType.toLowerCase();
      const groupKey =
        keyByCanonicalType.get(canonicalKey) ?? keyByStreamName.get(canonicalKey) ?? canonicalKey;
      const group = ensureGroup(groupKey, {
        streamName: record.canonicalType,
        displayName: deriveFriendlyEntityName(record.canonicalType),
        canonicalEntityType: record.canonicalType,
        primaryKey: [],
        fields: [],
      });
      if (group.canonicalEntityType === null) {
        group.canonicalEntityType = record.canonicalType;
      }
      group.hasCanonicalRecords = true;
      keyByCanonicalType.set(canonicalKey, groupKey);
      if (!group.seenRecordIds.has(record.id)) {
        group.seenRecordIds.add(record.id);
        group.records.push(record);
      }
    }

    // 3. Attach Tier B L2 replica records strictly to non-canonical (Tier B) entity groups
    for (const rep of allReplicas) {
      const streamKey = rep.stream.toLowerCase();
      const groupKey =
        keyByStreamName.get(streamKey) ??
        keyByCanonicalType.get(streamKey) ??
        `stream:${streamKey}`;
      const group = ensureGroup(groupKey, {
        streamName: rep.stream,
        displayName: deriveFriendlyEntityName(rep.stream),
        canonicalEntityType: null,
        primaryKey: [],
        fields: [],
      });
      if (group.canonicalEntityType !== null || group.hasCanonicalRecords) {
        continue;
      }
      if (!group.seenRecordIds.has(rep.id)) {
        group.seenRecordIds.add(rep.id);
        group.records.push(convertReplicaToNormalizedRecord(rep));
      }
    }

    // 4. Surface Interval Readings automatically when interval batch data exists
    const hasExistingIntervalGroup = Array.from(groupsByKey.values()).some((g) =>
      isIntervalEntityKey(g.streamName),
    );
    if (hasIntervalData && !hasExistingIntervalGroup) {
      ensureGroup('stream:interval_readings', {
        streamName: 'interval_readings',
        displayName: 'Interval Readings',
        canonicalEntityType: null,
        primaryKey: [],
        fields: [],
      });
    }

    // 5. Preserve deep-linked entity selections
    if (initialEntityKey) {
      const loweredInit = initialEntityKey.toLowerCase();
      const matchedExisting =
        groupsByKey.has(initialEntityKey) ||
        groupsByKey.has(loweredInit) ||
        keyByStreamName.has(loweredInit) ||
        keyByCanonicalType.has(loweredInit);
      if (!matchedExisting) {
        ensureGroup(initialEntityKey, {
          streamName: initialEntityKey,
          displayName: deriveFriendlyEntityName(initialEntityKey),
          canonicalEntityType: null,
          primaryKey: [],
          fields: [],
        });
      }
    }

    return Array.from(groupsByKey.entries())
      .map(([key, g]) => ({
        key,
        streamName: g.streamName,
        displayName: g.displayName,
        canonicalEntityType: g.canonicalEntityType,
        primaryKey: g.primaryKey,
        fields: g.fields,
        records: g.records,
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
  }, [
    allNormalized,
    allReplicas,
    configuredEntities,
    hasIntervalData,
    initialEntityKey,
    intervalBatchCount,
  ]);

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
        searchString: `${group.displayName} ${group.streamName} ${group.key}`,
      };
    });
  }, [entityGroups, intervalBatchCount]);

  const activeEntity = useMemo(() => {
    if (!selectedEntityKey) return null;
    const lowered = selectedEntityKey.toLowerCase();
    return (
      entityGroups.find(
        (g) =>
          g.key === selectedEntityKey ||
          g.key === lowered ||
          g.streamName.toLowerCase() === lowered ||
          g.displayName.toLowerCase() === lowered ||
          g.canonicalEntityType?.toLowerCase() === lowered,
      ) ?? null
    );
  }, [entityGroups, selectedEntityKey]);

  const combinedProblem =
    normalizedQuery.problem ??
    replicaQuery.problem ??
    outboundQuery.problem ??
    connectionEntitiesView.problem ??
    intervalReconciliationQuery.problem ??
    failedTracesQuery.problem ??
    rejectedTracesQuery.problem ??
    deadLetteredTracesQuery.problem;

  const handleRefreshAll = () => {
    if (canReadCanonical) {
      void normalizedQuery.refetch();
      void outboundQuery.refetch();
      void intervalReconciliationQuery.refetch();
    }
    if (canReadRaw) void replicaQuery.refetch();
    if (canReadFlows && connectionId) {
      void connectionEntitiesView.refetch();
    }
    if (canReadTraces) {
      void failedTracesQuery.refetch();
      void rejectedTracesQuery.refetch();
      void deadLetteredTracesQuery.refetch();
    }
  };

  return (
    <div className="space-y-6">
      <ApiProblemBanner problem={combinedProblem} onRetry={handleRefreshAll} />

      {/* Top Toolbar: Action-Driven Searchable Entity Combobox */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-4">
        <div className="flex items-center gap-3 w-full sm:max-w-md">
          <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider whitespace-nowrap">
            Entity:
          </span>
          <div className="flex-1">
            <SearchableSelect
              options={entityOptions}
              value={activeEntity?.key ?? ''}
              onChange={handleSelectEntity}
              placeholder="Select an entity to explore..."
              searchPlaceholder="Type entity name to search..."
              emptyText="No subscribed or synced entities found."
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
          onInspectTrace={(traceId) => navigation.toTraceDetail(traceId, { from: 'explorer' })}
        />
      ) : null}

      {/* Primary View: Exact Same Unified DataTable & Record Detail Flow as Connection -> Entities */}
      {activeEntity === null ? (
        <Card className="rounded-xl border border-dashed border-border p-12 text-center bg-card/20">
          <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-xl bg-muted/60 text-muted-foreground mb-3">
            <Layers className="h-5 w-5" />
          </div>
          <h3 className="text-sm font-semibold text-foreground">No Entity Selected</h3>
          <p className="text-xs text-muted-foreground mt-1">
            {entityGroups.length > 0
              ? 'Select an entity from the dropdown above to inspect records and delivery journeys.'
              : 'Discover and sync entities on a connection to explore their records here.'}
          </p>
        </Card>
      ) : isIntervalEntityKey(activeEntity.key) ? (
        <div className="space-y-6">
          <IpIntervalStreamsPage embedded initialConnectionId={connectionId} />
          {activeEntity.records.length > 0 ? (
            <NormalizedEntityDataTable
              connectionId={connectionId}
              streamName={activeEntity.streamName}
              canonicalEntityType={activeEntity.canonicalEntityType}
              primaryKey={activeEntity.primaryKey}
              fields={activeEntity.fields}
              records={activeEntity.records}
              outboundRecords={outboundRecords}
              isLoading={normalizedQuery.isLoading}
              onRefresh={handleRefreshAll}
              connectionNamesById={connectionNamesById}
              showConnectionColumn={!connectionId}
              from="explorer"
              explorerEntityKey={activeEntity.key}
            />
          ) : null}
        </div>
      ) : (
        <NormalizedEntityDataTable
          connectionId={connectionId}
          streamName={activeEntity.streamName}
          canonicalEntityType={activeEntity.canonicalEntityType}
          primaryKey={activeEntity.primaryKey}
          fields={activeEntity.fields}
          records={activeEntity.records}
          outboundRecords={outboundRecords}
          isLoading={normalizedQuery.isLoading || (canReadRaw && replicaQuery.isLoading)}
          onRefresh={handleRefreshAll}
          connectionNamesById={connectionNamesById}
          showConnectionColumn={!connectionId}
          from="explorer"
          explorerEntityKey={activeEntity.key}
          emptyAction={
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => handleSelectEntity('')}
              className="text-xs"
            >
              Choose Another Entity
            </Button>
          }
        />
      )}
    </div>
  );
}
