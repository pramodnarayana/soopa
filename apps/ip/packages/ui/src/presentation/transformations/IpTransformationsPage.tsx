import {
  type ApiProblem,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  ConfirmActionDialog,
  DataTable,
  PageHeader,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  StatusBadge,
  StatusTone,
} from '@soopa/ui';
import { type ColumnDef, getCoreRowModel, useReactTable } from '@tanstack/react-table';
import { ArrowUpCircle, GitMerge, Plus } from 'lucide-react';
import React, { useMemo, useState } from 'react';
import { toast } from 'sonner';
import { useConnectionsQuery } from '../../application/use-connection-queries';
import {
  useConnectionTransformationsQuery,
  usePromoteShadowTransformationMutation,
  useRegisteredTransformersQuery,
} from '../../application/use-transformation-queries';
import { IpCapability } from '../../domain/capabilities';
import type { Transformation } from '../../domain/transformation';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { mapTransformationModeTone } from '../shared/status-mapping';
import { ConfigureTransformationSheet } from './ConfigureTransformationSheet';
import { TransformationWorkbenchPanel } from './TransformationWorkbenchPanel';

export interface IpTransformationsPageProps {
  readonly initialConnectionId?: string;
  readonly onConnectionChange?: (connectionId: string | undefined) => void;
  readonly embedded?: boolean;
}

function StreamTransformationsTable({
  items,
  isLoading,
  isPromoting,
  canWriteFlows,
  onPromote,
}: {
  readonly items: readonly Transformation[];
  readonly isLoading: boolean;
  readonly isPromoting: boolean;
  readonly canWriteFlows: boolean;
  readonly onPromote: (stream: string) => void;
}) {
  const rows = useMemo(() => [...items], [items]);
  const columns = useMemo<ColumnDef<Transformation>[]>(() => {
    const baseColumns: ColumnDef<Transformation>[] = [
      {
        accessorKey: 'stream',
        header: 'Source Stream',
        cell: ({ row }) => <span className="font-mono font-semibold">{row.original.stream}</span>,
      },
      {
        accessorKey: 'transformationId',
        header: 'Code Transformer',
        cell: ({ row }) => (
          <span className="font-mono text-xs">
            {row.original.transformationId} (v{row.original.transformationVersion})
          </span>
        ),
      },
      {
        accessorKey: 'mode',
        header: 'Mode',
        cell: ({ row }) => (
          <StatusBadge
            label={row.original.mode}
            tone={mapTransformationModeTone(row.original.mode)}
          />
        ),
      },
      {
        accessorKey: 'shadowTransformationVersion',
        header: 'Shadow Candidate',
        cell: ({ row }) =>
          row.original.shadowTransformationVersion !== null ? (
            <StatusBadge
              label={`Candidate v${row.original.shadowTransformationVersion}`}
              tone={StatusTone.SHADOW}
            />
          ) : (
            <span className="text-xs text-muted-foreground">—</span>
          ),
      },
    ];

    if (canWriteFlows) {
      baseColumns.push({
        id: 'promote',
        header: 'Cutover',
        cell: ({ row }) =>
          row.original.shadowTransformationVersion !== null ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={isPromoting}
              onClick={() => onPromote(row.original.stream)}
              className="gap-1.5"
            >
              <ArrowUpCircle className="h-3.5 w-3.5 text-brand-ink" />
              <span>Promote v{row.original.shadowTransformationVersion}</span>
            </Button>
          ) : null,
      });
    }

    return baseColumns;
  }, [canWriteFlows, isPromoting, onPromote]);

  const table = useReactTable({
    data: rows,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  return (
    <DataTable
      table={table}
      columnsLength={columns.length}
      isLoading={isLoading}
      dataLength={rows.length}
      ariaLabel="Configured stream transformations"
      emptyIcon={<GitMerge className="h-6 w-6" />}
      emptyTitle="No Stream Transformations Configured"
      emptyDescription="Configure a stream Transformation above or test sample JSON in the Dry-Run Workbench below."
    />
  );
}

function firstNonNullProblem(
  ...problems: ReadonlyArray<ApiProblem | null | undefined>
): ApiProblem | null {
  for (const item of problems) {
    if (item) {
      return item;
    }
  }
  return null;
}

export function IpTransformationsPage({
  initialConnectionId = '',
  onConnectionChange,
  embedded = false,
}: IpTransformationsPageProps) {
  const { hasCapability } = useIpWorkspace();
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const connectionsView = useConnectionsQuery();
  const transformersView = useRegisteredTransformersQuery();
  const connections = connectionsView.data ?? [];
  const transformers = transformersView.data ?? [];

  const [selectedConnectionId, setSelectedConnectionId] = useState(initialConnectionId);
  const [prevInitialConnectionId, setPrevInitialConnectionId] = useState(initialConnectionId);
  const [configureOpen, setConfigureOpen] = useState(false);
  const [streamToPromote, setStreamToPromote] = useState<string | null>(null);
  const [promoteError, setPromoteError] = useState<string | null>(null);
  const [actionProblem, setActionProblem] = useState<ApiProblem | null>(null);

  if (initialConnectionId !== prevInitialConnectionId) {
    setPrevInitialConnectionId(initialConnectionId);
    setSelectedConnectionId(initialConnectionId);
  }

  const fallbackConnectionId = connections[0] ? connections[0].id : '';
  const effectiveConnectionId = selectedConnectionId || fallbackConnectionId;
  const transformationsView = useConnectionTransformationsQuery(effectiveConnectionId || null);
  const promoteMutation = usePromoteShadowTransformationMutation();

  const handleConfirmPromote = async (): Promise<void> => {
    if (!streamToPromote) return;
    setActionProblem(null);
    setPromoteError(null);
    const res = await promoteMutation.mutateAsync({
      connectionId: effectiveConnectionId,
      stream: streamToPromote,
    });
    if (!res.ok) {
      setPromoteError(res.error.message);
      setActionProblem(res.error);
      return;
    }
    toast.success(
      `Promoted "${res.value.stream}" from v${res.value.previousVersion} to v${res.value.promotedVersion}!`,
    );
    setStreamToPromote(null);
  };

  const bannerProblem = firstNonNullProblem(
    actionProblem,
    connectionsView.problem,
    transformersView.problem,
    transformationsView.problem,
  );

  return (
    <div className="space-y-6">
      {!embedded ? (
        <PageHeader
          title="Transformations"
          actions={
            canWriteFlows ? (
              <Button
                type="button"
                size="sm"
                disabled={!effectiveConnectionId}
                onClick={() => setConfigureOpen(true)}
                className="gap-1.5"
              >
                <Plus className="h-4 w-4" />
                <span>Configure Stream Transformation</span>
              </Button>
            ) : undefined
          }
        />
      ) : null}

      <ApiProblemBanner
        problem={bannerProblem}
        onRetry={() => {
          setActionProblem(null);
          void connectionsView.refetch();
          void transformersView.refetch();
          void transformationsView.refetch();
        }}
      />

      <Card>
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle>{embedded ? 'Stream Transformations' : 'Active Connection Scope'}</CardTitle>
            <CardDescription>Registered code Transformers ({transformers.length})</CardDescription>
          </div>
          {embedded ? (
            canWriteFlows ? (
              <Button
                type="button"
                size="sm"
                disabled={!effectiveConnectionId}
                onClick={() => setConfigureOpen(true)}
                className="gap-1.5"
              >
                <Plus className="h-4 w-4" />
                <span>Configure Stream Transformation</span>
              </Button>
            ) : null
          ) : (
            <div className="w-72">
              <Select
                value={effectiveConnectionId}
                onValueChange={(next) => {
                  setSelectedConnectionId(next);
                  onConnectionChange?.(next || undefined);
                }}
              >
                <SelectTrigger aria-label="Select connection for transformations">
                  <SelectValue placeholder="Select a connection..." />
                </SelectTrigger>
                <SelectContent>
                  {connections.map((conn) => (
                    <SelectItem key={conn.id} value={conn.id}>
                      {conn.name} ({conn.appId})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
        </CardHeader>
        <CardContent>
          <StreamTransformationsTable
            items={transformationsView.data ?? []}
            isLoading={connectionsView.isLoading || transformationsView.isLoading}
            isPromoting={promoteMutation.isPending}
            canWriteFlows={canWriteFlows}
            onPromote={(stream) => {
              setPromoteError(null);
              setStreamToPromote(stream);
            }}
          />
        </CardContent>
      </Card>

      <TransformationWorkbenchPanel
        connectionId={effectiveConnectionId}
        transformers={transformers}
      />

      {canWriteFlows ? (
        <>
          <ConfigureTransformationSheet
            open={configureOpen}
            onOpenChange={setConfigureOpen}
            connectionId={effectiveConnectionId}
            transformers={transformers}
          />

          <ConfirmActionDialog
            open={streamToPromote !== null}
            onOpenChange={(next) => {
              if (!next) {
                setPromoteError(null);
                setStreamToPromote(null);
              }
            }}
            title="Promote Shadow Transformation"
            description={
              <>
                Cut over active normalization for stream{' '}
                <span className="font-mono font-semibold text-foreground">{streamToPromote}</span>{' '}
                to its shadow candidate version?
              </>
            }
            confirmLabel="Promote Version"
            pendingLabel="Promoting..."
            isPending={promoteMutation.isPending}
            errorMessage={promoteError}
            onConfirm={() => void handleConfirmPromote()}
          />
        </>
      ) : null}
    </div>
  );
}
