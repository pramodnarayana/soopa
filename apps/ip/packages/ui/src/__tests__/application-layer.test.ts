import {
  ApiErrorCode,
  err,
  LogLevel,
  ok,
  type PlatformResultQueryView,
  projectPlatformResultQuery,
  recordPlatformMutationOutcome,
} from '@soopa/ui';
import { RecordingLoggerFake } from '@soopa/ui/testing';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import {
  ipQueryKeys,
  useAddConnectionEntityMutation,
  useBlueprintQuery,
  useBlueprintsQuery,
  useBulkReplayMutation,
  useCatalogAppSpecQuery,
  useCatalogAppsQuery,
  useCheckConnectionMutation,
  useConfirmGemMatchMutation,
  useConnectionDetailQuery,
  useConnectionEntitiesQuery,
  useConnectionsQuery,
  useCreateConnectionMutation,
  useDeactivateConnectionMutation,
  useDeleteConnectionMutation,
  useDiscoverCatalogMutation,
  useDispatchStitchEventMutation,
  useGemEntriesQuery,
  useIpTraceLineageQuery,
  useIpTraceQuery,
  useModifyAndReplayMutation,
  usePreviewMappingSpecMutation,
  useRecentTracesQuery,
  useReconcileGemCrosswalkMutation,
  useRegisterStitchMutation,
  useRelinkConnectionMutation,
  useRemoveConnectionEntityMutation,
  useReplayTransactionMutation,
  useResetConnectionEntityCheckpointMutation,
  useSearchTracesByCorrelationQuery,
  useSimulatePushMutation,
  useStitchesQuery,
  useStitchRunQuery,
  useStitchRunsQuery,
  useSyncRunsQuery,
  useTenantHubEntitiesQuery,
  useTriggerSyncRunMutation,
  useUpdateConnectionEntityMutation,
  useUpdateConnectionMutation,
} from '../application';
import {
  AuthType,
  EntitySyncFrom,
  EntitySyncSchedule,
  GemMatchStatus,
  ReplayStage,
  SyncRunKind,
} from '../domain/enums';
import { useIpWorkspace } from '../provider/IpRepositoriesContext';
import { IpUIProvider } from '../provider/IpUIProvider';
import {
  createInMemoryIpWorkspaceSeed,
  SEED_CONNECTION_ID,
  SEED_RUN_ID,
  SEED_TENANT_ID,
  SEED_TRACE_ID,
  SEED_WORKFLOW_ID,
} from '../testing';

describe('Application Layer Query Keys', () => {
  it('constructs deterministic hierarchical query keys across all 6 IP bounded sub-resources', () => {
    expect(ipQueryKeys.all).toEqual(['ip']);
    expect(ipQueryKeys.tenant('ten_1')).toEqual(['ip', 'tenant', 'ten_1']);
    expect(ipQueryKeys.catalog.all('ten_1')).toEqual(['ip', 'tenant', 'ten_1', 'catalog']);
    expect(ipQueryKeys.catalog.spec('ten_1', 'acme_source')).toEqual([
      'ip',
      'tenant',
      'ten_1',
      'catalog',
      'spec',
      'acme_source',
    ]);
    expect(ipQueryKeys.catalog.apps('ten_1', { category: 'api' })).toEqual([
      'ip',
      'tenant',
      'ten_1',
      'catalog',
      'apps',
      'api',
      '',
    ]);
    expect(ipQueryKeys.connections.all('ten_1')).toEqual(['ip', 'tenant', 'ten_1', 'connections']);
    expect(ipQueryKeys.connections.detail('ten_1', 'conn_1')).toEqual([
      'ip',
      'tenant',
      'ten_1',
      'connections',
      'detail',
      'conn_1',
    ]);
    expect(ipQueryKeys.syncRuns.all('ten_1', 'conn_1')).toEqual([
      'ip',
      'tenant',
      'ten_1',
      'connections',
      'conn_1',
      'sync-runs',
    ]);
    expect(ipQueryKeys.syncRuns.detail('ten_1', 'conn_1', 'run_9')).toEqual([
      'ip',
      'tenant',
      'ten_1',
      'connections',
      'conn_1',
      'sync-runs',
      'detail',
      'run_9',
    ]);
    expect(ipQueryKeys.connections.discoveredStreams('ten_1', 'conn_1')).toEqual([
      'ip',
      'tenant',
      'ten_1',
      'connections',
      'conn_1',
      'discovered-streams',
    ]);
    expect(ipQueryKeys.connections.entities('ten_1', 'conn_1')).toEqual([
      'ip',
      'tenant',
      'ten_1',
      'connections',
      'conn_1',
      'entities',
    ]);
    expect(ipQueryKeys.gem.all('ten_1')).toEqual(['ip', 'tenant', 'ten_1', 'gem']);
    expect(ipQueryKeys.traces.all('ten_1')).toEqual(['ip', 'tenant', 'ten_1', 'traces']);
    expect(ipQueryKeys.records.all('ten_1')).toEqual(['ip', 'tenant', 'ten_1', 'records']);
    expect(
      ipQueryKeys.gem.list('ten_1', {
        entityDomain: 'device',
        matchStatus: GemMatchStatus.CONFIRMED,
      }),
    ).toEqual([
      'ip',
      'tenant',
      'ten_1',
      'gem',
      'list',
      'device',
      '__ALL__',
      '__ALL__',
      GemMatchStatus.CONFIRMED,
      50,
      0,
    ]);
    expect(ipQueryKeys.stitches.run('ten_1', 'run_1')).toEqual([
      'ip',
      'tenant',
      'ten_1',
      'stitches',
      'run',
      'run_1',
    ]);
    expect(ipQueryKeys.traces.detail('ten_1', 'trc_1', true)).toEqual([
      'ip',
      'tenant',
      'ten_1',
      'traces',
      'detail',
      'trc_1',
      true,
    ]);
    expect(ipQueryKeys.traces.recent('ten_1', { minReplayCount: 1, limit: 75 })).toEqual([
      'ip',
      'tenant',
      'ten_1',
      'traces',
      'recent',
      'ALL',
      1,
      75,
    ]);
  });
});

describe('Application Layer Result Projection', () => {
  it('projects Result query states into PlatformResultQueryView', () => {
    const refetchStub = async () => undefined;
    const okView = projectPlatformResultQuery({
      data: ok(['item_1']),
      isLoading: false,
      isFetching: false,
      isError: false,
      refetch: refetchStub,
    });
    expect(okView.data).toEqual(['item_1']);
    expect(okView.problem).toBeNull();
    expect(okView.isError).toBe(false);

    const problem = {
      code: ApiErrorCode.RATE_LIMITED,
      status: 429,
      message: 'Slow down',
      correlationId: 'corr_429',
    };
    const errView = projectPlatformResultQuery({
      data: err(problem),
      isLoading: false,
      isFetching: false,
      isError: false,
      refetch: refetchStub,
    });
    expect(errView.data).toBeUndefined();
    expect(errView.problem).toEqual(problem);
    expect(errView.isError).toBe(true);
  });

  it('logs structured telemetry outcomes for Result values via platform helper', () => {
    const problem = {
      code: ApiErrorCode.RATE_LIMITED,
      status: 429,
      message: 'Slow down',
      correlationId: 'corr_429',
    };
    const logger = new RecordingLoggerFake().bind({ product: 'ip', tenant_id: SEED_TENANT_ID });
    expect(
      recordPlatformMutationOutcome(logger, 'ip_trace.replay', ok({ newTraceId: 'trc_new' }), {
        trace_id: SEED_TRACE_ID,
      }),
    ).toBe(true);
    expect(
      recordPlatformMutationOutcome(logger, 'ip_trace.replay', err(problem), {
        trace_id: SEED_TRACE_ID,
      }),
    ).toBe(false);

    expect(logger.entries).toHaveLength(2);
    expect(logger.entries[0]?.level).toBe(LogLevel.INFO);
    expect(logger.entries[0]?.event).toBe('ip_trace.replay.succeeded');
    expect(logger.entries[1]?.level).toBe(LogLevel.ERROR);
    expect(logger.entries[1]?.event).toBe('ip_trace.replay.failed');
    expect(logger.entries[1]?.attributes.correlation_id).toBe('corr_429');
  });
});

describe('Application Layer InMemory Repository Ports', () => {
  it('executes Liskov-substitutable state transitions across InMemoryConnectionRepository', async () => {
    const harness = createInMemoryIpWorkspaceSeed();

    const filteredApps = await harness.catalog.listApps(SEED_TENANT_ID, {
      search: 'globex',
    });
    expect(filteredApps.ok && filteredApps.value).toHaveLength(1);

    const createdConn = await harness.connections.createConnection(SEED_TENANT_ID, {
      appId: 'globex_dest',
      name: 'Globex Sink Prod',
      authType: AuthType.API_KEY,
      publicConfig: {},
      rawCredentials: { api_key: 'sec_99' },
    });
    expect(createdConn.ok).toBe(true);
    if (createdConn.ok) {
      const deactivated = await harness.connections.deactivateConnection(
        SEED_TENANT_ID,
        createdConn.value.id,
      );
      expect(deactivated.ok && deactivated.value.status).toBe('DEACTIVATED');

      const deleted = await harness.connections.deleteConnection(
        SEED_TENANT_ID,
        createdConn.value.id,
      );
      expect(deleted.ok).toBe(true);

      const fetchAfterDelete = await harness.connections.getConnection(
        SEED_TENANT_ID,
        createdConn.value.id,
      );
      expect(fetchAfterDelete.ok).toBe(false);
    }
  });

  it('manages subscribed entities in InMemoryConnectionEntityRepository', async () => {
    const harness = createInMemoryIpWorkspaceSeed();

    const added = await harness.entities.addEntity(SEED_TENANT_ID, SEED_CONNECTION_ID, {
      streamName: 'customers_delta',
      syncMode: SyncRunKind.INCREMENTAL,
      schedule: EntitySyncSchedule.EVERY_15M,
      syncFrom: EntitySyncFrom.ALL,
      primaryKey: ['customer_id'],
      fields: [{ name: 'customer_id', dataType: 'string', nullable: false, description: null }],
      cursorField: 'updated_at',
    });
    expect(added.ok).toBe(true);

    const updated = await harness.entities.updateEntity(
      SEED_TENANT_ID,
      SEED_CONNECTION_ID,
      'customers_delta',
      {
        schedule: EntitySyncSchedule.EVERY_5M,
        syncFrom: EntitySyncFrom.LAST_7D,
      },
    );
    expect(updated.ok && updated.value.schedule).toBe(EntitySyncSchedule.EVERY_5M);
    expect(updated.ok && updated.value.syncFrom).toBe(EntitySyncFrom.LAST_7D);

    const resetState = await harness.entities.resetCheckpoint(
      SEED_TENANT_ID,
      SEED_CONNECTION_ID,
      'records_alpha',
    );
    expect(resetState.ok && resetState.value.recordsSyncedCount).toBe(0);
    expect(resetState.ok && resetState.value.cursorValue).toBeNull();

    const removed = await harness.entities.removeEntity(
      SEED_TENANT_ID,
      SEED_CONNECTION_ID,
      'customers_delta',
    );
    expect(removed.ok).toBe(true);
  });

  it('executes simulated push exclusively via InMemorySimulatorRepository', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const simulatedPush = await harness.simulator.simulatePush(SEED_TENANT_ID, SEED_CONNECTION_ID, {
      streamName: 'orders',
      count: 2,
    });
    expect(simulatedPush.ok && simulatedPush.value.recordsPushed).toBe(2);
    expect('simulatePush' in harness.connections).toBe(false);
  });

  it('reconciles GEM crosswalk entries before confirming destination binding in InMemoryGemRepository', async () => {
    const harness = createInMemoryIpWorkspaceSeed();

    const reconciled = await harness.gem.reconcileGemCrosswalk(SEED_TENANT_ID, {
      entityDomain: 'device',
      sourceConnectionId: SEED_CONNECTION_ID,
      destConnectionId: 'conn_dest_01',
      naturalKeyField: 'serial',
    });
    expect(reconciled.ok && reconciled.value.autoMatchedCount).toBeGreaterThanOrEqual(0);

    const listed = await harness.gem.listGemEntries(SEED_TENANT_ID);
    expect(listed.ok && listed.value.length).toBeGreaterThanOrEqual(1);
    const firstId = listed.ok ? listed.value[0]?.id : undefined;
    expect(firstId).toBeTruthy();

    const confirmed = await harness.gem.confirmGemMatch(SEED_TENANT_ID, firstId!, {
      destEntityId: 'DEST-CONFIRMED-01',
      destConnectionId: 'conn_dest_01',
    });
    expect(confirmed.ok && confirmed.value.matchStatus).toBe(GemMatchStatus.CONFIRMED);
    expect(confirmed.ok && confirmed.value.destEntityId).toBe('DEST-CONFIRMED-01');
  });

  it('dispatches stitches across InMemoryStitchRepository', async () => {
    const harness = createInMemoryIpWorkspaceSeed();

    const dispatched = await harness.stitches.dispatchEvent(SEED_TENANT_ID, {
      canonicalEventType: 'canonical.record_alpha.v1',
      payload: { record_id: 'REC-77410' },
      correlationId: 'REC-77410',
    });
    expect(dispatched.ok && dispatched.value.startedRunIds).toHaveLength(1);

    const blueprint = await harness.stitches.getBlueprint(SEED_TENANT_ID, SEED_WORKFLOW_ID);
    expect(blueprint.ok && blueprint.value.steps).toHaveLength(2);
  });

  it('filters replayed traces by minReplayCount in InMemoryTraceRepository', async () => {
    const harness = createInMemoryIpWorkspaceSeed();

    const bulk = await harness.traces.bulkReplayTransactions(
      SEED_TENANT_ID,
      [SEED_TRACE_ID],
      ReplayStage.RETRY_DELIVER,
    );
    expect(bulk.ok && bulk.value.replayedCount).toBe(1);

    const replayedOnlyList = await harness.traces.listRecentTraces(SEED_TENANT_ID, {
      minReplayCount: 1,
    });
    expect(
      replayedOnlyList.ok && replayedOnlyList.value.every((item) => item.replayCount >= 1),
    ).toBe(true);
  });
});

describe('Application Layer TanStack Hooks', () => {
  it('executes TanStack mutation hooks end-to-end with structured telemetry', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const logger = new RecordingLoggerFake();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    interface CapturedMutations {
      checkConn: ReturnType<typeof useCheckConnectionMutation>;
      createConn: ReturnType<typeof useCreateConnectionMutation>;
      discoverCat: ReturnType<typeof useDiscoverCatalogMutation>;
      updateConn: ReturnType<typeof useUpdateConnectionMutation>;
      relinkConn: ReturnType<typeof useRelinkConnectionMutation>;
      deactivateConn: ReturnType<typeof useDeactivateConnectionMutation>;
      addEntity: ReturnType<typeof useAddConnectionEntityMutation>;
      updateEntity: ReturnType<typeof useUpdateConnectionEntityMutation>;
      removeEntity: ReturnType<typeof useRemoveConnectionEntityMutation>;
      resetCheckpoint: ReturnType<typeof useResetConnectionEntityCheckpointMutation>;
      simulatePush: ReturnType<typeof useSimulatePushMutation>;
      triggerSync: ReturnType<typeof useTriggerSyncRunMutation>;
      reconcileGem: ReturnType<typeof useReconcileGemCrosswalkMutation>;
      confirmGem: ReturnType<typeof useConfirmGemMatchMutation>;
      previewMapping: ReturnType<typeof usePreviewMappingSpecMutation>;
      registerStitch: ReturnType<typeof useRegisterStitchMutation>;
      dispatchEvent: ReturnType<typeof useDispatchStitchEventMutation>;
      replayTrace: ReturnType<typeof useReplayTransactionMutation>;
      modifyReplay: ReturnType<typeof useModifyAndReplayMutation>;
      bulkReplay: ReturnType<typeof useBulkReplayMutation>;
    }

    let captured: CapturedMutations | null = null;

    function HooksProbe(): React.ReactElement {
      useCatalogAppsQuery();
      useCatalogAppSpecQuery('acme_source');
      captured = {
        checkConn: useCheckConnectionMutation(),
        createConn: useCreateConnectionMutation(),
        discoverCat: useDiscoverCatalogMutation(SEED_CONNECTION_ID),
        updateConn: useUpdateConnectionMutation(SEED_CONNECTION_ID),
        relinkConn: useRelinkConnectionMutation(SEED_CONNECTION_ID),
        deactivateConn: useDeactivateConnectionMutation(SEED_CONNECTION_ID),
        addEntity: useAddConnectionEntityMutation(SEED_CONNECTION_ID),
        updateEntity: useUpdateConnectionEntityMutation(SEED_CONNECTION_ID),
        removeEntity: useRemoveConnectionEntityMutation(SEED_CONNECTION_ID),
        resetCheckpoint: useResetConnectionEntityCheckpointMutation(SEED_CONNECTION_ID),
        simulatePush: useSimulatePushMutation(SEED_CONNECTION_ID),
        triggerSync: useTriggerSyncRunMutation(SEED_CONNECTION_ID),
        reconcileGem: useReconcileGemCrosswalkMutation(),
        confirmGem: useConfirmGemMatchMutation(),
        previewMapping: usePreviewMappingSpecMutation(),
        registerStitch: useRegisterStitchMutation(),
        dispatchEvent: useDispatchStitchEventMutation(),
        replayTrace: useReplayTransactionMutation(),
        modifyReplay: useModifyAndReplayMutation(),
        bulkReplay: useBulkReplayMutation(),
      };
      return React.createElement('div', null, 'probe');
    }

    renderToStaticMarkup(
      React.createElement(
        QueryClientProvider,
        { client: queryClient },
        React.createElement(IpUIProvider, {
          baseUrl: 'https://api.soopa.local',
          tenantId: SEED_TENANT_ID,
          repositories: harness.repositories,
          logger,
          navigation: harness.navigation,
          children: React.createElement(HooksProbe),
        }),
      ),
    );

    if (!captured) {
      throw new Error('Expected HooksProbe to capture mutations');
    }
    const api: CapturedMutations = captured;

    await api.checkConn.mutateAsync({
      appId: 'acme_source',
      authType: AuthType.OAUTH2,
      publicConfig: {},
      rawCredentials: {},
    });
    await api.createConn.mutateAsync({
      appId: 'globex_dest',
      name: 'Globex Vault',
      authType: AuthType.API_KEY,
      publicConfig: {},
      rawCredentials: { api_key: 'k' },
    });
    await api.discoverCat.mutateAsync();
    await api.updateConn.mutateAsync({ newName: 'Acme Updated' });
    await api.relinkConn.mutateAsync({ newName: 'Acme Renamed' });
    await api.addEntity.mutateAsync({
      streamName: 'events_beta',
      syncMode: SyncRunKind.INCREMENTAL,
      schedule: EntitySyncSchedule.EVERY_15M,
      syncFrom: EntitySyncFrom.ALL,
      primaryKey: ['event_id'],
      fields: [{ name: 'event_id', dataType: 'string', nullable: false, description: null }],
      cursorField: 'captured_at',
    });
    await api.updateEntity.mutateAsync({
      streamName: 'events_beta',
      input: { schedule: EntitySyncSchedule.EVERY_5M, syncFrom: EntitySyncFrom.LAST_24H },
    });
    await api.simulatePush.mutateAsync({ streamName: 'orders', count: 1 });
    await api.triggerSync.mutateAsync({
      streamName: 'records_alpha',
      forcedKind: SyncRunKind.INCREMENTAL,
    });
    await api.resetCheckpoint.mutateAsync('records_alpha');
    await api.removeEntity.mutateAsync('events_beta');
    await api.reconcileGem.mutateAsync({
      entityDomain: 'device',
      sourceConnectionId: SEED_CONNECTION_ID,
      destConnectionId: 'conn_dest_01',
      naturalKeyField: 'serial',
    });
    const gemList = await harness.gem.listGemEntries(SEED_TENANT_ID);
    const firstGemId = gemList.ok ? gemList.value[0]?.id : undefined;
    if (firstGemId) {
      await api.confirmGem.mutateAsync({
        gemId: firstGemId,
        input: { destEntityId: 'DEST-001', destConnectionId: 'conn_dest_01' },
      });
    }
    await api.previewMapping.mutateAsync({
      rules: [
        {
          targetField: 'recordId',
          ruleType: 'DIRECT',
          sourceField: 'record_id',
          constantValue: null,
          gemEntityDomain: null,
        },
      ],
      samplePayload: { record_id: 'REC-77410' },
    });
    await api.registerStitch.mutateAsync({
      blueprintId: SEED_WORKFLOW_ID,
      bindings: { destination: [SEED_CONNECTION_ID] },
      name: 'Alpha Sync Test',
    });
    await api.dispatchEvent.mutateAsync({
      canonicalEventType: 'canonical.record_alpha.v1',
      payload: { source_id: 'REC-77410' },
      correlationId: 'REC-77410',
    });
    await api.replayTrace.mutateAsync({
      traceId: SEED_TRACE_ID,
      stage: ReplayStage.RETRY_DELIVER,
    });
    await api.modifyReplay.mutateAsync({
      traceId: SEED_TRACE_ID,
      stage: ReplayStage.RETRY_INGEST,
      modifiedPayload: { record_id: 'REC-77410' },
    });
    await api.bulkReplay.mutateAsync({
      traceIds: [SEED_TRACE_ID],
      stage: ReplayStage.RETRY_DELIVER,
    });
    await api.deactivateConn.mutateAsync();

    expect(logger.entries.length).toBeGreaterThanOrEqual(15);
    expect(logger.entries.every((entry) => entry.level === LogLevel.INFO)).toBe(true);
  });

  it('instantiates default HttpRepositoriesBundle when repositories prop is omitted', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    const defaultProviderHtml = renderToStaticMarkup(
      React.createElement(
        QueryClientProvider,
        { client: queryClient },
        React.createElement(IpUIProvider, {
          baseUrl: 'https://api.soopa.local',
          tenantId: SEED_TENANT_ID,
          token: 'jwt_tok',
          navigation: harness.navigation,
          children: React.createElement('span', null, 'default-bundle'),
        }),
      ),
    );
    expect(defaultProviderHtml).toContain('default-bundle');
  });

  it('hydrates PlatformResultQueryView across all 16 TanStack query hooks', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const logger = new RecordingLoggerFake();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    let capturedViews: readonly PlatformResultQueryView<unknown>[] = [];

    function AllQueriesProbe(): React.ReactElement {
      capturedViews = [
        useCatalogAppsQuery({ category: 'api' }),
        useCatalogAppSpecQuery('acme_source'),
        useConnectionsQuery('ACTIVE'),
        useConnectionDetailQuery(SEED_CONNECTION_ID),
        useSyncRunsQuery(SEED_CONNECTION_ID, 20),
        useConnectionEntitiesQuery(SEED_CONNECTION_ID),
        useGemEntriesQuery({ entityDomain: 'device' }),
        useBlueprintsQuery(),
        useBlueprintQuery(SEED_WORKFLOW_ID),
        useTenantHubEntitiesQuery(),
        useStitchesQuery(),
        useStitchRunsQuery({ workflowId: SEED_WORKFLOW_ID }),
        useStitchRunQuery(SEED_RUN_ID),
        useRecentTracesQuery({ limit: 15 }),
        useSearchTracesByCorrelationQuery('REC-77410', 25),
        useIpTraceQuery(SEED_TRACE_ID, true),
        useIpTraceLineageQuery(SEED_TRACE_ID),
      ];
      return React.createElement('div', null, 'queries-probe');
    }

    const tree = React.createElement(
      QueryClientProvider,
      { client: queryClient },
      React.createElement(IpUIProvider, {
        baseUrl: 'https://api.soopa.local',
        tenantId: SEED_TENANT_ID,
        repositories: harness.repositories,
        logger,
        navigation: harness.navigation,
        children: React.createElement(AllQueriesProbe),
      }),
    );

    renderToStaticMarkup(tree);
    expect(capturedViews).toHaveLength(17);

    const cachedQueries = queryClient.getQueryCache().getAll();
    expect(cachedQueries.length).toBeGreaterThanOrEqual(17);
    await Promise.all(cachedQueries.map((query) => query.fetch()));

    renderToStaticMarkup(tree);
    expect(capturedViews.every((view) => view.data !== undefined)).toBe(true);
    expect(capturedViews.every((view) => view.problem === null)).toBe(true);
  });

  it('throws explicit boundary error when useIpWorkspace is called outside IpUIProvider', () => {
    function OrphanConsumer(): React.ReactElement {
      useIpWorkspace();
      return React.createElement('div');
    }
    expect(() => renderToStaticMarkup(React.createElement(OrphanConsumer))).toThrow(
      'useIpWorkspace must be used inside <IpUIProvider>.',
    );
  });

  it('returns structured Result errors from mutation hooks without throwing', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const logger = new RecordingLoggerFake();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    interface FailureProbeApi {
      discoverMissing: ReturnType<typeof useDiscoverCatalogMutation>;
      relinkMissing: ReturnType<typeof useRelinkConnectionMutation>;
      deactivateMissing: ReturnType<typeof useDeactivateConnectionMutation>;
      deleteMissingId: ReturnType<typeof useDeleteConnectionMutation>;
      resetMissing: ReturnType<typeof useResetConnectionEntityCheckpointMutation>;
      confirmGemMissing: ReturnType<typeof useConfirmGemMatchMutation>;
      replayMissing: ReturnType<typeof useReplayTransactionMutation>;
      modifyMissing: ReturnType<typeof useModifyAndReplayMutation>;
    }
    let failureApi: FailureProbeApi | null = null;

    function FailureHooksProbe(): React.ReactElement {
      useCatalogAppSpecQuery(null);
      failureApi = {
        discoverMissing: useDiscoverCatalogMutation('conn_missing'),
        relinkMissing: useRelinkConnectionMutation('conn_missing'),
        deactivateMissing: useDeactivateConnectionMutation('conn_missing'),
        deleteMissingId: useDeleteConnectionMutation(),
        resetMissing: useResetConnectionEntityCheckpointMutation('conn_missing'),
        confirmGemMissing: useConfirmGemMatchMutation(),
        replayMissing: useReplayTransactionMutation(),
        modifyMissing: useModifyAndReplayMutation(),
      };
      return React.createElement('div', null, 'failure-probe');
    }

    renderToStaticMarkup(
      React.createElement(
        QueryClientProvider,
        { client: queryClient },
        React.createElement(IpUIProvider, {
          baseUrl: 'https://api.soopa.local',
          tenantId: SEED_TENANT_ID,
          repositories: harness.repositories,
          logger,
          navigation: harness.navigation,
          children: React.createElement(FailureHooksProbe),
        }),
      ),
    );

    if (!failureApi) {
      throw new Error('Expected FailureHooksProbe to mount');
    }
    const api: FailureProbeApi = failureApi;

    expect((await api.discoverMissing.mutateAsync()).ok).toBe(false);
    expect((await api.relinkMissing.mutateAsync({ newName: 'Nope' })).ok).toBe(false);
    expect((await api.deactivateMissing.mutateAsync()).ok).toBe(false);
    const deleteMissingIdRes = await api.deleteMissingId.mutateAsync('');
    expect(deleteMissingIdRes.ok).toBe(false);
    if (!deleteMissingIdRes.ok) {
      expect(deleteMissingIdRes.error.code).toBe(ApiErrorCode.VALIDATION_ERROR);
    }
    expect((await api.resetMissing.mutateAsync('missing_stream')).ok).toBe(false);
    expect(
      (
        await api.confirmGemMissing.mutateAsync({
          gemId: 'gem_missing',
          input: { destConnectionId: 'conn_dest_01', destEntityId: 'DEST-99' },
        })
      ).ok,
    ).toBe(false);
    expect(
      (
        await api.replayMissing.mutateAsync({
          traceId: 'trc_missing',
          stage: ReplayStage.RETRY_DELIVER,
        })
      ).ok,
    ).toBe(false);
    expect(
      (
        await api.modifyMissing.mutateAsync({
          traceId: 'trc_missing',
          stage: ReplayStage.RETRY_INGEST,
          modifiedPayload: {},
        })
      ).ok,
    ).toBe(false);

    expect(logger.entries).toHaveLength(8);
    expect(logger.entries.every((entry) => entry.level === LogLevel.ERROR)).toBe(true);
  });
});
