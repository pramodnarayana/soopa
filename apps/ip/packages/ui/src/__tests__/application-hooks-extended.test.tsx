// @vitest-environment jsdom
import { ok } from '@soopa/ui';
import { RecordingLoggerFake } from '@soopa/ui/testing';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import React from 'react';
import { afterEach, describe, expect, it } from 'vitest';
import { ipQueryKeys } from '../application/query-keys';
import {
  useDailyCompletenessQuery,
  useDailyTouRollupsQuery,
  useDeviceIntervalLineageQuery,
  useIntervalReconciliationQuery,
  useRecordSettlementReceiptMutation,
} from '../application/use-interval-queries';
import {
  useMappingSpecQuery,
  useMappingSpecsQuery,
  useSaveMappingSpecMutation,
} from '../application/use-mapping-spec-queries';
import {
  useGemRecordsQuery,
  useInboundRecordsQuery,
  useNormalizedRecordsQuery,
  useOutboundRecordsQuery,
  useReplicaRecordsQuery,
} from '../application/use-record-queries';
import {
  useCreateSimulatorEntityMutation,
  useDeleteSimulatorEntityMutation,
  useSimulatePushMutation,
  useSimulatorEntitiesQuery,
  useUpdateSimulatorEntityMutation,
} from '../application/use-simulator-queries';
import { IpCapability } from '../domain/capabilities';
import { IpUIProvider } from '../provider/IpUIProvider';
import {
  createInMemoryIpWorkspaceSeed,
  SEED_CONNECTION_ID,
  SEED_DEVICE_ID,
  SEED_DISCOVERED_CATALOG,
  SEED_RECONCILIATION_OVERVIEW,
  SEED_SERVICE_DATE,
  SEED_TENANT_ID,
} from '../testing';

afterEach(() => {
  cleanup();
});

function createWrapper(
  harness = createInMemoryIpWorkspaceSeed(),
  queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  }),
) {
  function Wrapper({ children }: { readonly children: React.ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        <IpUIProvider
          baseUrl="http://localhost:8000"
          repositories={harness.repositories}
          navigation={harness.navigation}
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          logger={new RecordingLoggerFake()}
          capabilities={[
            IpCapability.RECORDS_CANONICAL_READ,
            IpCapability.RECORDS_RAW_READ,
            IpCapability.TRACES_READ,
            IpCapability.SYNC_TRIGGER,
            IpCapability.FLOWS_READ,
            IpCapability.FLOWS_WRITE,
          ]}
        >
          {children}
        </IpUIProvider>
      </QueryClientProvider>
    );
  }
  return { harness, queryClient, Wrapper };
}

describe('Application query mutation hooks (records, mapping specs, simulator, intervals)', () => {
  it('fetches normalized, GEM, replica, inbound, outbound records via record hooks', async () => {
    const { Wrapper } = createWrapper();
    const { result } = renderHook(
      () => ({
        normalized: useNormalizedRecordsQuery({ connectionId: SEED_CONNECTION_ID }),
        gem: useGemRecordsQuery({ sourceConnectionId: SEED_CONNECTION_ID }),
        replica: useReplicaRecordsQuery({ connectionId: SEED_CONNECTION_ID }),
        inbound: useInboundRecordsQuery({
          connectionId: SEED_CONNECTION_ID,
          hydratePayloads: true,
        }),
        outbound: useOutboundRecordsQuery({ connectionId: SEED_CONNECTION_ID }),
      }),
      { wrapper: Wrapper },
    );

    await waitFor(() => {
      expect(result.current.normalized.data).toBeDefined();
      expect(result.current.gem.data).toBeDefined();
      expect(result.current.replica.data).toBeDefined();
      expect(result.current.inbound.data).toBeDefined();
      expect(result.current.outbound.data).toBeDefined();
    });
  });

  it('saves, fetches, lists mapping specs via mapping-spec hooks', async () => {
    const { Wrapper } = createWrapper();
    const { result: saveHook } = renderHook(() => useSaveMappingSpecMutation(), {
      wrapper: Wrapper,
    });

    let savedId = '';
    await act(async () => {
      const res = await saveHook.current.mutateAsync({
        name: 'Invoice Mapping',
        sourceType: 'canonical.invoice.v1',
        targetConnectionId: SEED_CONNECTION_ID,
        targetEntityName: 'invoices_sink',
        rules: [
          {
            targetField: 'invoiceId',
            ruleType: 'DIRECT',
            sourceField: 'id',
            constantValue: null,
            gemEntityDomain: null,
          },
        ],
      });
      expect(res.ok).toBe(true);
      if (res.ok) {
        savedId = res.value.id;
      }
    });

    const { result: readHooks } = renderHook(
      () => ({
        list: useMappingSpecsQuery({ targetConnectionId: SEED_CONNECTION_ID }),
        detail: useMappingSpecQuery(savedId, Boolean(savedId)),
      }),
      { wrapper: Wrapper },
    );

    await waitFor(() => {
      expect(readHooks.current.list.data?.length).toBeGreaterThan(0);
      expect(readHooks.current.detail.data?.id).toBe(savedId);
    });
  });

  it('creates, updates, pushes, deletes simulator entities via simulator hooks', async () => {
    const { queryClient, Wrapper } = createWrapper();
    queryClient.setQueryData(
      ipQueryKeys.connections.discoveredStreams(SEED_TENANT_ID, SEED_CONNECTION_ID),
      ok(SEED_DISCOVERED_CATALOG),
    );

    const { result } = renderHook(
      () => ({
        list: useSimulatorEntitiesQuery(SEED_CONNECTION_ID),
        create: useCreateSimulatorEntityMutation(SEED_CONNECTION_ID),
        update: useUpdateSimulatorEntityMutation(SEED_CONNECTION_ID),
        remove: useDeleteSimulatorEntityMutation(SEED_CONNECTION_ID),
        push: useSimulatePushMutation(SEED_CONNECTION_ID),
      }),
      { wrapper: Wrapper },
    );

    await waitFor(() => {
      expect(result.current.list.data).toBeDefined();
    });

    let createdId = '';
    await act(async () => {
      const created = await result.current.create.mutateAsync({
        entityName: 'telemetry_frames',
        sampleBlueprint: { frame_id: 'f1', watts: 42 },
      });
      expect(created.ok).toBe(true);
      if (created.ok) {
        createdId = created.value.id;
      }
    });

    await act(async () => {
      const updated = await result.current.update.mutateAsync({
        entityId: createdId,
        input: { recordsPerPull: 25 },
      });
      expect(updated.ok).toBe(true);
    });

    await act(async () => {
      const pushed = await result.current.push.mutateAsync({
        streamName: 'telemetry_frames',
        count: 2,
      });
      expect(pushed.ok).toBe(true);
    });

    await act(async () => {
      const removed = await result.current.remove.mutateAsync(createdId);
      expect(removed.ok).toBe(true);
    });
  });

  it('queries interval reconciliation, completeness, TOU rollups, lineage, settlement receipts', async () => {
    const { Wrapper } = createWrapper();
    const batchId = SEED_RECONCILIATION_OVERVIEW.recentBatches[0]!.batchId;

    const { result } = renderHook(
      () => ({
        reconciliation: useIntervalReconciliationQuery({ connectionId: SEED_CONNECTION_ID }),
        completeness: useDailyCompletenessQuery({
          connectionId: SEED_CONNECTION_ID,
          serviceDate: SEED_SERVICE_DATE,
        }),
        rollups: useDailyTouRollupsQuery({
          connectionId: SEED_CONNECTION_ID,
          serviceDate: SEED_SERVICE_DATE,
        }),
        lineage: useDeviceIntervalLineageQuery(SEED_DEVICE_ID, SEED_SERVICE_DATE),
        recordReceipt: useRecordSettlementReceiptMutation(),
      }),
      { wrapper: Wrapper },
    );

    await waitFor(() => {
      expect(result.current.reconciliation.data).toBeDefined();
      expect(result.current.completeness.data).toBeDefined();
      expect(result.current.rollups.data).toBeDefined();
      expect(result.current.lineage.data).toBeDefined();
    });

    await act(async () => {
      const receiptRes = await result.current.recordReceipt.mutateAsync({
        batchId,
        deliveryReceiptId: 'RCPT-SETTLE-2026',
      });
      expect(receiptRes.ok).toBe(true);
    });
  });
});
