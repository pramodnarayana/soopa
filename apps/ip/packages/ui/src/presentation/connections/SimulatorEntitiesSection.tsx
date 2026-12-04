import { ApiErrorCode, type ApiProblem, Button, ConfirmActionDialog, DataTable } from '@soopa/ui';
import { type ColumnDef, getCoreRowModel, useReactTable } from '@tanstack/react-table';
import { Pencil, Plus, Radio, Trash2 } from 'lucide-react';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import {
  useDeleteSimulatorEntityMutation,
  useSimulatePushMutation,
  useSimulatorEntitiesQuery,
} from '../../application/use-simulator-queries';
import { IpCapability } from '../../domain/capabilities';
import {
  PushCadenceMode,
  type PushCadenceModeValue,
  type SimulatorEntity,
} from '../../domain/simulator';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { SimulatorEntityFormView } from './SimulatorEntityFormView';

export interface SimulatorEntitiesSectionProps {
  readonly connectionId: string;
  readonly onProblem: (problem: ApiProblem | null) => void;
}

function formatPushModeLabel(mode: PushCadenceModeValue | string | undefined): string {
  switch (mode) {
    case PushCadenceMode.MANUAL:
      return 'Manual (On-Demand)';
    case PushCadenceMode.RANDOM_BURST:
      return 'Random Burst';
    case PushCadenceMode.CONSTANT_PACED:
      return 'Constant Paced';
    case PushCadenceMode.POISSON_JITTER:
      return 'Poisson Jitter';
    case PushCadenceMode.CRON_BATCH:
      return 'Cron Batch';
    case PushCadenceMode.CHAOS_FAULT:
      return 'Chaos Fault';
    case PushCadenceMode.DIURNAL_WAVE:
      return 'Diurnal Wave';
    case PushCadenceMode.THIN_PUSH:
      return 'Thin Push';
    default:
      return mode || 'Manual (On-Demand)';
  }
}

function formatPushCadenceSummary(entity: SimulatorEntity): string {
  const mode = entity.pushMode ?? PushCadenceMode.MANUAL;
  const cfg = (entity.pushConfig ?? {}) as Record<string, unknown>;
  switch (mode) {
    case PushCadenceMode.MANUAL: {
      const records =
        typeof cfg.records_per_push === 'number' && cfg.records_per_push >= 1
          ? cfg.records_per_push
          : 1;
      return `${records} msg${records === 1 ? '' : 's'} / click`;
    }
    case PushCadenceMode.RANDOM_BURST: {
      const minB = cfg.min_batch ?? 1;
      const maxB = cfg.max_batch ?? 10;
      const intv = cfg.interval_seconds ?? 5;
      return `${minB}–${maxB} msgs / ${intv}s`;
    }
    case PushCadenceMode.CONSTANT_PACED: {
      const rate = cfg.messages_per_second ?? 1;
      return `${rate} msg/s`;
    }
    case PushCadenceMode.POISSON_JITTER: {
      const minD = cfg.min_delay_seconds ?? 1;
      const maxD = cfg.max_delay_seconds ?? 10;
      const minB = cfg.min_batch ?? 1;
      const maxB = cfg.max_batch ?? 5;
      return `${minB}–${maxB} msgs (${minD}–${maxD}s)`;
    }
    case PushCadenceMode.CRON_BATCH: {
      const expr = cfg.cron_expression ?? '*/5 * * * *';
      const b = cfg.batch_size ?? 100;
      return `${b} msgs (${expr})`;
    }
    case PushCadenceMode.CHAOS_FAULT: {
      const drop = cfg.drop_rate_percent ?? 20;
      return `${drop}% drops`;
    }
    case PushCadenceMode.DIURNAL_WAVE: {
      const peak = cfg.peak_multiplier ?? 5;
      return `Circadian (${peak}x peak)`;
    }
    case PushCadenceMode.THIN_PUSH: {
      const intv = cfg.interval_seconds ?? 2;
      return `Ping / ${intv}s`;
    }
    default:
      return '';
  }
}

function formatSimulateDataButtonLabel(entity: SimulatorEntity): string {
  const mode = entity.pushMode ?? PushCadenceMode.MANUAL;
  const cfg = (entity.pushConfig ?? {}) as Record<string, unknown>;
  switch (mode) {
    case PushCadenceMode.MANUAL: {
      const count =
        typeof cfg.records_per_push === 'number' && cfg.records_per_push >= 1
          ? Math.min(100, Math.trunc(cfg.records_per_push))
          : 1;
      return `Simulate Data (${count})`;
    }
    case PushCadenceMode.RANDOM_BURST: {
      const minB = cfg.min_batch ?? 1;
      const maxB = cfg.max_batch ?? 10;
      return `Simulate Data (${minB}–${maxB})`;
    }
    case PushCadenceMode.CRON_BATCH: {
      const b = Math.min(
        100,
        typeof cfg.batch_size === 'number' && cfg.batch_size >= 1
          ? Math.trunc(cfg.batch_size)
          : 100,
      );
      return `Simulate Data (${b})`;
    }
    case PushCadenceMode.CHAOS_FAULT: {
      const b = Math.min(
        100,
        typeof cfg.batch_size === 'number' && cfg.batch_size >= 1 ? Math.trunc(cfg.batch_size) : 5,
      );
      return `Simulate Data (${b})`;
    }
    case PushCadenceMode.CONSTANT_PACED:
      return 'Simulate Data (1)';
    case PushCadenceMode.THIN_PUSH:
      return 'Simulate Data (Ping)';
    case PushCadenceMode.POISSON_JITTER: {
      const minB = cfg.min_batch ?? 1;
      const maxB = cfg.max_batch ?? 5;
      return `Simulate Data (${minB}–${maxB})`;
    }
    case PushCadenceMode.DIURNAL_WAVE:
      return 'Simulate Data (Wave)';
    default:
      return 'Simulate Data';
  }
}

function resolveEntityPushBatchCount(entity: SimulatorEntity): number {
  const mode = entity.pushMode ?? PushCadenceMode.MANUAL;
  const cfg = (entity.pushConfig ?? {}) as Record<string, unknown>;
  let count = 1;
  switch (mode) {
    case PushCadenceMode.MANUAL:
      count =
        typeof cfg.records_per_push === 'number' && cfg.records_per_push >= 1
          ? Math.trunc(cfg.records_per_push)
          : 1;
      break;
    case PushCadenceMode.CRON_BATCH:
      count =
        typeof cfg.batch_size === 'number' && cfg.batch_size >= 1
          ? Math.trunc(cfg.batch_size)
          : 100;
      break;
    case PushCadenceMode.CHAOS_FAULT:
      count =
        typeof cfg.batch_size === 'number' && cfg.batch_size >= 1 ? Math.trunc(cfg.batch_size) : 5;
      break;
    case PushCadenceMode.CONSTANT_PACED:
    case PushCadenceMode.THIN_PUSH:
      count = 1;
      break;
    case PushCadenceMode.RANDOM_BURST: {
      const minB = typeof cfg.min_batch === 'number' && cfg.min_batch >= 1 ? cfg.min_batch : 1;
      const maxB = typeof cfg.max_batch === 'number' && cfg.max_batch >= 1 ? cfg.max_batch : 10;
      const low = Math.min(minB, maxB);
      const high = Math.max(minB, maxB);
      count = Math.floor(Math.random() * (high - low + 1)) + low;
      break;
    }
    case PushCadenceMode.POISSON_JITTER: {
      const minB = typeof cfg.min_batch === 'number' && cfg.min_batch >= 1 ? cfg.min_batch : 1;
      const maxB = typeof cfg.max_batch === 'number' && cfg.max_batch >= 1 ? cfg.max_batch : 5;
      const low = Math.min(minB, maxB);
      const high = Math.max(minB, maxB);
      count = Math.floor(Math.random() * (high - low + 1)) + low;
      break;
    }
    default:
      count = 1;
  }
  return Math.min(100, Math.max(1, count));
}

export function SimulatorEntitiesSection({
  connectionId,
  onProblem,
}: SimulatorEntitiesSectionProps): React.JSX.Element {
  const { hasCapability } = useIpWorkspace();
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const canTriggerSync = hasCapability(IpCapability.SYNC_TRIGGER);
  const [formViewOpen, setFormViewOpen] = useState(false);
  const [editingEntity, setEditingEntity] = useState<SimulatorEntity | null>(null);
  const [entityToDelete, setEntityToDelete] = useState<SimulatorEntity | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [simulatingStreams, setSimulatingStreams] = useState<ReadonlySet<string>>(() => new Set());
  const entitiesView = useSimulatorEntitiesQuery(connectionId);
  const deleteEntityMutation = useDeleteSimulatorEntityMutation(connectionId);
  const simulatePushMutation = useSimulatePushMutation(connectionId);

  useEffect(() => {
    if (entitiesView.problem) {
      onProblem(entitiesView.problem);
    }
  }, [entitiesView.problem, onProblem]);

  const handleSimulateData = useCallback(
    async (entity: SimulatorEntity): Promise<void> => {
      if (simulatingStreams.has(entity.entityName)) {
        return;
      }
      onProblem(null);
      setSimulatingStreams((prev) => new Set([...prev, entity.entityName]));
      try {
        const count = resolveEntityPushBatchCount(entity);
        const res = await simulatePushMutation.mutateAsync({
          streamName: entity.entityName,
          count,
        });
        if (!res.ok) {
          onProblem(res.error);
          return;
        }
        toast.success(
          `Simulated data for "${entity.entityName}" (${res.value.recordsPushed} record${res.value.recordsPushed === 1 ? '' : 's'} ingested into L1).`,
        );
      } catch (caught) {
        onProblem({
          code: ApiErrorCode.SERVER_ERROR,
          status: 500,
          message:
            caught instanceof Error
              ? caught.message
              : 'Unexpected error while triggering simulated data push.',
        });
      } finally {
        setSimulatingStreams((prev) => {
          const next = new Set(prev);
          next.delete(entity.entityName);
          return next;
        });
      }
    },
    [simulatingStreams, simulatePushMutation, onProblem],
  );

  const handleDeleteEntity = useCallback(
    async (entity: SimulatorEntity): Promise<boolean> => {
      onProblem(null);
      setDeleteError(null);
      const res = await deleteEntityMutation.mutateAsync(entity.id);
      if (!res.ok) {
        setDeleteError(res.error.message);
        onProblem(res.error);
        return false;
      }
      toast.success(`Removed entity "${entity.entityName}" from Simulator.`);
      return true;
    },
    [deleteEntityMutation, onProblem],
  );

  const rows = useMemo(() => [...(entitiesView.data ?? [])], [entitiesView.data]);

  const columns = useMemo<ColumnDef<SimulatorEntity>[]>(
    () => [
      {
        accessorKey: 'entityName',
        header: 'Entity',
        cell: ({ row }) => (
          <span className="font-mono text-xs font-semibold text-foreground">
            {row.original.entityName}
          </span>
        ),
      },
      {
        accessorKey: 'primaryKeyField',
        header: 'Primary Key',
        cell: ({ row }) => (
          <span className="font-mono text-xs text-muted-foreground">
            {row.original.primaryKeyField}
          </span>
        ),
      },
      {
        accessorKey: 'cursorField',
        header: 'Cursor',
        cell: ({ row }) => (
          <span className="font-mono text-xs text-muted-foreground">
            {row.original.cursorField}
          </span>
        ),
      },
      {
        accessorKey: 'pushMode',
        header: 'Push Cadence',
        cell: ({ row }) => (
          <div className="flex flex-col gap-0.5">
            <span className="text-xs font-semibold text-foreground">
              {formatPushModeLabel(row.original.pushMode)}
            </span>
            <span className="font-mono text-[11px] text-muted-foreground">
              {formatPushCadenceSummary(row.original)}
            </span>
          </div>
        ),
      },
      {
        accessorKey: 'version',
        header: 'Version',
        cell: ({ row }) => (
          <span className="font-mono text-xs tabular-nums">v{row.original.version}</span>
        ),
      },
      {
        id: 'actions',
        header: 'Actions',
        meta: { className: 'text-right' },
        cell: ({ row }) => (
          <div className="flex items-center justify-end gap-1.5">
            {canTriggerSync ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={simulatingStreams.has(row.original.entityName)}
                onClick={() => void handleSimulateData(row.original)}
                className="h-7 gap-1 px-2 text-xs"
              >
                <Radio className="h-3 w-3 text-brand-ink" />
                <span>{formatSimulateDataButtonLabel(row.original)}</span>
              </Button>
            ) : null}
            {canWriteFlows ? (
              <>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setEditingEntity(row.original);
                    setFormViewOpen(true);
                  }}
                  className="h-7 gap-1 px-2 text-xs"
                >
                  <Pencil className="h-3 w-3" />
                  <span>Edit</span>
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={
                    deleteEntityMutation.isPending &&
                    deleteEntityMutation.variables === row.original.id
                  }
                  onClick={() => {
                    setDeleteError(null);
                    setEntityToDelete(row.original);
                  }}
                  className="h-7 gap-1 px-2 text-xs text-destructive hover:text-destructive"
                >
                  <Trash2 className="h-3 w-3" />
                  <span>Delete</span>
                </Button>
              </>
            ) : null}
          </div>
        ),
      },
    ],
    [
      canTriggerSync,
      canWriteFlows,
      simulatingStreams,
      handleSimulateData,
      deleteEntityMutation.isPending,
      deleteEntityMutation.variables,
    ],
  );

  const table = useReactTable({
    data: rows,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  if (formViewOpen) {
    return (
      <SimulatorEntityFormView
        key={editingEntity?.id ?? 'new'}
        connectionId={connectionId}
        editingEntity={editingEntity}
        onProblem={onProblem}
        onCancel={() => {
          setFormViewOpen(false);
          setEditingEntity(null);
        }}
        onEntitySaved={() => {
          setFormViewOpen(false);
          setEditingEntity(null);
        }}
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-foreground">Simulator Entities</h2>
        {canWriteFlows ? (
          <Button
            type="button"
            size="sm"
            onClick={() => {
              setEditingEntity(null);
              setFormViewOpen(true);
            }}
            className="h-8 gap-1.5 text-xs"
          >
            <Plus className="h-3.5 w-3.5" />
            <span>Create Entity</span>
          </Button>
        ) : null}
      </div>

      <DataTable
        table={table}
        columnsLength={columns.length}
        isLoading={entitiesView.isLoading}
        dataLength={rows.length}
        ariaLabel="Simulator Entities"
        emptyTitle="No entities"
      />

      <ConfirmActionDialog
        open={entityToDelete !== null}
        onOpenChange={(open) => {
          if (!open) {
            setDeleteError(null);
            setEntityToDelete(null);
          }
        }}
        title="Delete Simulator Entity"
        description={
          <>
            Remove simulated entity{' '}
            <span className="font-mono font-semibold text-foreground">
              {entityToDelete?.entityName}
            </span>{' '}
            from this Simulator connection?
          </>
        }
        confirmLabel="Delete Entity"
        pendingLabel="Deleting..."
        isPending={deleteEntityMutation.isPending}
        errorMessage={deleteError}
        onConfirm={() => {
          if (entityToDelete) {
            void handleDeleteEntity(entityToDelete).then((succeeded) => {
              if (succeeded) {
                setEntityToDelete(null);
              }
            });
          }
        }}
      />
    </div>
  );
}
