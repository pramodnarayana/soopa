import {
  type ApiProblem,
  Button,
  Input,
  PageHeader,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui';
import { RefreshCw } from 'lucide-react';
import React, { useMemo, useState } from 'react';
import { useConnectionsQuery } from '../../application/use-connection-queries';
import {
  useDailyCompletenessQuery,
  useDailyTouRollupsQuery,
  useDeviceIntervalLineageQuery,
  useIntervalReconciliationQuery,
  useRecordSettlementReceiptMutation,
} from '../../application/use-interval-queries';
import { IpCapability } from '../../domain/capabilities';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { DailyCompletenessRibbonPanel } from './DailyCompletenessRibbonPanel';
import { DailyTouBillingRollupsTable } from './DailyTouBillingRollupsTable';
import { DeviceLoadCurveLineageDrawer } from './DeviceLoadCurveLineageDrawer';
import { ZeroLossReconciliationBanner } from './ZeroLossReconciliationBanner';

export interface IpIntervalStreamsPageProps {
  readonly initialConnectionId?: string;
  readonly initialServiceDate?: string;
  readonly onConnectionChange?: (connectionId: string | undefined) => void;
  readonly embedded?: boolean;
}

function resolveDefaultServiceDate(): string {
  return new Date().toISOString().slice(0, 10);
}

export function IpIntervalStreamsPage({
  initialConnectionId,
  initialServiceDate,
  onConnectionChange,
  embedded = false,
}: IpIntervalStreamsPageProps) {
  const { navigation, hasCapability } = useIpWorkspace();
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const canReadTraces = hasCapability(IpCapability.TRACES_READ);
  const connectionsView = useConnectionsQuery(undefined, !embedded && canReadFlows);
  const connections = connectionsView.data ?? [];

  const [selectedConnectionId, setSelectedConnectionId] = useState<string>(
    initialConnectionId ?? '',
  );
  const [prevInitialConnectionId, setPrevInitialConnectionId] = useState(initialConnectionId);

  const [serviceDate, setServiceDate] = useState<string>(
    () => initialServiceDate ?? resolveDefaultServiceDate(),
  );
  const [prevInitialServiceDate, setPrevInitialServiceDate] = useState(initialServiceDate);
  const [selectedFeederId, setSelectedFeederId] = useState<string | null>(null);
  const [searchDeviceId, setSearchDeviceId] = useState<string>('');
  const [inspectedDeviceId, setInspectedDeviceId] = useState<string | null>(null);
  const [receiptProblem, setReceiptProblem] = useState<ApiProblem | null>(null);

  if (initialConnectionId !== prevInitialConnectionId) {
    setPrevInitialConnectionId(initialConnectionId);
    setSelectedConnectionId(initialConnectionId ?? '');
    setSelectedFeederId(null);
    setInspectedDeviceId(null);
  }
  if (initialServiceDate !== prevInitialServiceDate) {
    setPrevInitialServiceDate(initialServiceDate);
    setServiceDate(initialServiceDate ?? resolveDefaultServiceDate());
  }
  const effectiveConnectionId = embedded
    ? selectedConnectionId
    : selectedConnectionId || connections[0]?.id || '';

  const reconciliationView = useIntervalReconciliationQuery({
    connectionId: effectiveConnectionId || undefined,
    recentLimit: 20,
  });

  const touRollupsView = useDailyTouRollupsQuery(
    {
      serviceDate,
      connectionId: effectiveConnectionId || undefined,
      feederId: selectedFeederId ?? undefined,
    },
    Boolean(serviceDate),
  );

  const completenessConnectionId =
    effectiveConnectionId ||
    touRollupsView.data?.find((rollup) => Boolean(rollup.connectionId))?.connectionId ||
    '';

  const completenessView = useDailyCompletenessQuery(
    {
      connectionId: completenessConnectionId,
      serviceDate,
    },
    Boolean(completenessConnectionId),
  );

  const filteredRollups = useMemo(() => {
    const raw = touRollupsView.data ?? [];
    return raw.filter((r) => {
      if (effectiveConnectionId && r.connectionId && r.connectionId !== effectiveConnectionId) {
        return false;
      }
      if (selectedFeederId && r.feederId !== selectedFeederId) {
        return false;
      }
      return true;
    });
  }, [touRollupsView.data, effectiveConnectionId, selectedFeederId]);

  const lineageView = useDeviceIntervalLineageQuery(inspectedDeviceId, serviceDate);
  const recordReceiptMutation = useRecordSettlementReceiptMutation();

  const firstProblem =
    connectionsView.problem ??
    reconciliationView.problem ??
    completenessView.problem ??
    touRollupsView.problem ??
    lineageView.problem;

  const handleRetryProblem = (): void => {
    if (connectionsView.problem) {
      void connectionsView.refetch();
    } else if (reconciliationView.problem) {
      void reconciliationView.refetch();
    } else if (completenessView.problem) {
      void completenessView.refetch();
    } else if (touRollupsView.problem) {
      void touRollupsView.refetch();
    } else if (lineageView.problem) {
      void lineageView.refetch();
    }
  };

  const handleRefreshAll = (): void => {
    void reconciliationView.refetch();
    if (completenessConnectionId && serviceDate) {
      void completenessView.refetch();
    }
    if (serviceDate) {
      void touRollupsView.refetch();
    }
  };

  return (
    <div className="space-y-6">
      {embedded ? (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-muted-foreground">
            Daily completeness, interval rollups, and load curve inspection for the selected date.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <Input
              type="date"
              aria-label="Service date"
              value={serviceDate}
              onChange={(e) => setServiceDate(e.target.value)}
              className="h-8 w-40 font-mono text-xs"
            />
            <Button
              type="button"
              variant="outline"
              size="icon-sm"
              aria-label="Refresh interval metrics"
              onClick={handleRefreshAll}
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
      ) : (
        <PageHeader
          title="Interval Streams"
          actions={
            <div className="flex flex-wrap items-center gap-2">
              {connections.length > 0 ? (
                <Select
                  value={effectiveConnectionId}
                  onValueChange={(next) => {
                    setSelectedConnectionId(next);
                    setSelectedFeederId(null);
                    setInspectedDeviceId(null);
                    onConnectionChange?.(next || undefined);
                  }}
                >
                  <SelectTrigger
                    aria-label="Select interval connection"
                    className="h-9 w-64 text-xs"
                  >
                    <SelectValue placeholder="Select connection" />
                  </SelectTrigger>
                  <SelectContent>
                    {connections.map((conn) => (
                      <SelectItem key={conn.id} value={conn.id}>
                        {conn.name} ({conn.appId})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              ) : null}
              <Input
                type="date"
                aria-label="Service date"
                value={serviceDate}
                onChange={(e) => setServiceDate(e.target.value)}
                className="w-40 font-mono text-xs"
              />
              <Button
                type="button"
                variant="outline"
                size="icon-sm"
                aria-label="Refresh interval metrics"
                onClick={handleRefreshAll}
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </Button>
            </div>
          }
        />
      )}

      <ApiProblemBanner problem={firstProblem} onRetry={handleRetryProblem} />

      <ZeroLossReconciliationBanner
        overview={reconciliationView.data}
        isLoading={reconciliationView.isLoading}
        onInspectTrace={canReadTraces ? (traceId) => navigation.toTraceDetail(traceId) : undefined}
      />

      <DailyCompletenessRibbonPanel
        items={completenessView.data ?? []}
        isLoading={completenessView.isLoading}
        selectedFeederId={selectedFeederId}
        onSelectFeeder={setSelectedFeederId}
        serviceDate={serviceDate}
      />

      <DailyTouBillingRollupsTable
        rollups={filteredRollups}
        isLoading={touRollupsView.isLoading}
        selectedFeederId={selectedFeederId}
        searchDeviceId={searchDeviceId}
        onSearchDeviceIdChange={setSearchDeviceId}
        onInspectDeviceCurve={(deviceId) => setInspectedDeviceId(deviceId)}
        onRecordSettlementReceipt={
          canWriteFlows
            ? async (batchId, receiptId): Promise<boolean> => {
                setReceiptProblem(null);
                try {
                  const res = await recordReceiptMutation.mutateAsync({
                    batchId,
                    deliveryReceiptId: receiptId,
                  });
                  if (res.ok) {
                    return true;
                  }
                  setReceiptProblem(res.error);
                  return false;
                } catch (err) {
                  setReceiptProblem({
                    status: 500,
                    code: 'SERVER_ERROR',
                    message:
                      err instanceof Error ? err.message : 'Failed to record settlement receipt.',
                  });
                  return false;
                }
              }
            : undefined
        }
        isRecordingReceipt={recordReceiptMutation.isPending}
        receiptProblem={receiptProblem}
        onClearReceiptProblem={() => setReceiptProblem(null)}
      />

      <DeviceLoadCurveLineageDrawer
        key={`${inspectedDeviceId ?? 'none'}:${serviceDate}`}
        open={Boolean(inspectedDeviceId)}
        onOpenChange={(open) => {
          if (!open) {
            setInspectedDeviceId(null);
          }
        }}
        trace={lineageView.data}
        isLoading={lineageView.isLoading}
        problem={lineageView.problem}
        onRetry={() => void lineageView.refetch()}
        onOpenBatchTrace={
          canReadTraces
            ? (traceId) => {
                setInspectedDeviceId(null);
                navigation.toTraceDetail(traceId);
              }
            : undefined
        }
      />
    </div>
  );
}
