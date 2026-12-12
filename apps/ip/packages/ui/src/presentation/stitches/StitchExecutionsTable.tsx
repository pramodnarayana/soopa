import { Button, CopyableIdPill, DataTable, StatusBadge } from '@soopa/ui';
import type { ColumnDef } from '@tanstack/react-table';
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  ExternalLink,
  Network,
  PlayCircle,
} from 'lucide-react';
import React, { useMemo, useState } from 'react';
import { isNonTerminalRunStatus } from '../../application/use-stitch-queries';
import { StitchRunStatus } from '../../domain/enums';
import type { StitchRun } from '../../domain/stitch';
import { formatRelativeTimestamp, mapStitchRunStatusTone } from '../shared/status-mapping';

export interface StitchExecutionsTableProps {
  readonly runs: readonly StitchRun[];
  readonly activeRunId?: string | null;
  readonly isLoading?: boolean;
  readonly onSelectRunId?: (runId: string | null) => void;
  readonly onInspectOnDag?: (runId: string) => void;
  readonly onOpenTrace?: (traceId: string) => void;
  readonly onOpenData?: (traceId: string) => void;
}

const ExecutionStatusFilter = {
  ALL: 'ALL',
  SUCCEEDED: StitchRunStatus.SUCCEEDED,
  FAILED: StitchRunStatus.FAILED,
  RUNNING: StitchRunStatus.RUNNING,
} as const;
type ExecutionStatusFilterValue =
  (typeof ExecutionStatusFilter)[keyof typeof ExecutionStatusFilter];

function matchesStatusCategory(status: string, filter: ExecutionStatusFilterValue): boolean {
  if (filter === ExecutionStatusFilter.ALL) return true;
  const upper = status.toUpperCase();
  if (filter === ExecutionStatusFilter.SUCCEEDED) {
    return upper === StitchRunStatus.SUCCEEDED;
  }
  if (filter === ExecutionStatusFilter.FAILED) {
    return upper === StitchRunStatus.FAILED || upper === StitchRunStatus.CANCELLED;
  }
  if (filter === ExecutionStatusFilter.RUNNING) {
    return isNonTerminalRunStatus(upper);
  }
  return false;
}

export function StitchExecutionsTable({
  runs,
  activeRunId,
  isLoading = false,
  onSelectRunId,
  onInspectOnDag,
  onOpenTrace,
  onOpenData,
}: StitchExecutionsTableProps): React.JSX.Element {
  const [searchFilter, setSearchFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState<ExecutionStatusFilterValue>(
    ExecutionStatusFilter.ALL,
  );

  const filteredRuns = useMemo(() => {
    return runs.filter((run) => {
      if (!matchesStatusCategory(run.status, statusFilter)) return false;
      if (searchFilter.trim()) {
        const query = searchFilter.toLowerCase();
        const matchesRunId = run.runId.toLowerCase().includes(query);
        const matchesTraceId = run.traceId.toLowerCase().includes(query);
        const matchesPriority = run.priority.toLowerCase().includes(query);
        if (!matchesRunId && !matchesTraceId && !matchesPriority) return false;
      }
      return true;
    });
  }, [runs, statusFilter, searchFilter]);

  const completedCount = useMemo(
    () =>
      runs.filter((r) => matchesStatusCategory(r.status, ExecutionStatusFilter.SUCCEEDED)).length,
    [runs],
  );
  const failedCount = useMemo(
    () => runs.filter((r) => matchesStatusCategory(r.status, ExecutionStatusFilter.FAILED)).length,
    [runs],
  );
  const runningCount = useMemo(
    () => runs.filter((r) => matchesStatusCategory(r.status, ExecutionStatusFilter.RUNNING)).length,
    [runs],
  );

  const columns = useMemo<readonly ColumnDef<StitchRun, unknown>[]>(
    () => [
      {
        accessorKey: 'status',
        header: 'Status',
        cell: ({ row }) => (
          <StatusBadge
            label={row.original.status}
            tone={mapStitchRunStatusTone(row.original.status)}
          />
        ),
      },
      {
        accessorKey: 'runId',
        header: 'Run ID',
        cell: ({ row }) => <CopyableIdPill value={row.original.runId} truncateLength={16} />,
      },
      {
        accessorKey: 'traceId',
        header: 'Trace ID',
        cell: ({ row }) => <CopyableIdPill value={row.original.traceId} truncateLength={16} />,
      },
      {
        id: 'stepProgress',
        header: 'Step Progress',
        cell: ({ row }) => {
          const run = row.original;
          const completedSteps = run.steps.filter(
            (s) => s.status === StitchRunStatus.SUCCEEDED,
          ).length;
          const hasFailures = run.steps.some((s) => s.status === StitchRunStatus.FAILED);
          return (
            <span className="inline-flex items-center gap-1.5 font-mono text-xs">
              {hasFailures ? (
                <AlertTriangle className="h-3 w-3 text-destructive shrink-0" />
              ) : (
                <CheckCircle2 className="h-3 w-3 text-[var(--status-healthy-fg)] shrink-0" />
              )}
              <span>
                {completedSteps} / {run.steps.length} steps
              </span>
            </span>
          );
        },
      },
      {
        accessorKey: 'priority',
        header: 'Priority',
        cell: ({ row }) => (
          <span className="font-mono text-[11px] px-1.5 py-0.5 rounded bg-muted">
            {row.original.priority}
          </span>
        ),
      },
      {
        accessorKey: 'createdAt',
        header: 'Started',
        cell: ({ row }) => (
          <span className="text-xs text-muted-foreground">
            {formatRelativeTimestamp(row.original.createdAt)}
          </span>
        ),
      },
      {
        id: 'actions',
        header: 'Actions',
        meta: { headerClassName: 'text-right', cellClassName: 'text-right', stopRowClick: true },
        cell: ({ row }) => {
          const run = row.original;
          const isActive = run.runId === activeRunId;
          return (
            <div className="flex items-center justify-end gap-1.5">
              <Button
                type="button"
                size="xs"
                variant={isActive ? 'default' : 'outline'}
                onClick={() => {
                  if (onInspectOnDag) {
                    onInspectOnDag(run.runId);
                  } else {
                    onSelectRunId?.(isActive ? null : run.runId);
                  }
                }}
                className="h-6 text-[11px] gap-1 px-2"
              >
                <Network className="h-3 w-3" />
                <span>{isActive ? 'Active on DAG' : 'Inspect on DAG'}</span>
              </Button>

              {onOpenData ? (
                <Button
                  type="button"
                  size="xs"
                  variant="ghost"
                  onClick={() => onOpenData(run.traceId)}
                  className="h-6 px-1.5 text-[11px] gap-1 text-muted-foreground hover:text-foreground"
                  title="View Data for this Run"
                >
                  <Database className="h-3 w-3" />
                  <span>Data</span>
                </Button>
              ) : null}

              {onOpenTrace ? (
                <Button
                  type="button"
                  size="xs"
                  variant="ghost"
                  aria-label={`Open waterfall trace ${run.traceId}`}
                  onClick={() => onOpenTrace(run.traceId)}
                  className="h-6 w-6 p-0 text-muted-foreground hover:text-foreground"
                  title="Open Waterfall Trace"
                >
                  <ExternalLink aria-hidden="true" className="h-3.5 w-3.5" />
                </Button>
              ) : null}
            </div>
          );
        },
      },
    ],
    [activeRunId, onInspectOnDag, onOpenData, onOpenTrace, onSelectRunId],
  );

  const hasFilters = Boolean(searchFilter.trim() || statusFilter !== ExecutionStatusFilter.ALL);

  return (
    <DataTable
      variant="grid"
      data={filteredRuns}
      columns={columns}
      getRowId={(run) => run.runId}
      ariaLabel="Workflow executions table"
      isLoading={isLoading}
      totalUnfilteredCount={runs.length}
      searchValue={searchFilter}
      onSearchChange={setSearchFilter}
      searchPlaceholder="Search by run ID, trace ID..."
      searchAriaLabel="Search workflow executions"
      hasActiveFilters={hasFilters}
      onClearFilters={() => {
        setSearchFilter('');
        setStatusFilter(ExecutionStatusFilter.ALL);
      }}
      filterResetKey={`${statusFilter}:${searchFilter}`}
      filterSlot={
        <div className="flex items-center gap-1">
          <Button
            type="button"
            variant={statusFilter === ExecutionStatusFilter.ALL ? 'default' : 'ghost'}
            size="xs"
            onClick={() => setStatusFilter(ExecutionStatusFilter.ALL)}
            className="h-7 text-xs"
          >
            All ({runs.length})
          </Button>
          <Button
            type="button"
            variant={statusFilter === ExecutionStatusFilter.SUCCEEDED ? 'default' : 'ghost'}
            size="xs"
            onClick={() => setStatusFilter(ExecutionStatusFilter.SUCCEEDED)}
            className={`h-7 text-xs ${statusFilter === ExecutionStatusFilter.SUCCEEDED ? '' : 'text-status-healthy-fg'}`}
          >
            Completed ({completedCount})
          </Button>
          <Button
            type="button"
            variant={statusFilter === ExecutionStatusFilter.FAILED ? 'default' : 'ghost'}
            size="xs"
            onClick={() => setStatusFilter(ExecutionStatusFilter.FAILED)}
            className={`h-7 text-xs ${statusFilter === ExecutionStatusFilter.FAILED ? '' : 'text-status-critical-fg'}`}
          >
            Failed ({failedCount})
          </Button>
          <Button
            type="button"
            variant={statusFilter === ExecutionStatusFilter.RUNNING ? 'default' : 'ghost'}
            size="xs"
            onClick={() => setStatusFilter(ExecutionStatusFilter.RUNNING)}
            className={`h-7 text-xs ${statusFilter === ExecutionStatusFilter.RUNNING ? '' : 'text-brand-ink'}`}
          >
            Running ({runningCount})
          </Button>
        </div>
      }
      toolbarRight={
        activeRunId ? (
          <div className="flex items-center gap-2 text-xs bg-primary/10 border border-primary/20 px-3 py-1.5 rounded-lg">
            <span className="font-semibold text-brand-ink">Active on DAG:</span>
            <span className="font-mono text-foreground font-bold">{activeRunId}</span>
            <Button
              type="button"
              variant="ghost"
              size="xs"
              onClick={() => onSelectRunId?.(null)}
              className="h-5 px-1.5 text-[11px] text-muted-foreground hover:text-foreground"
            >
              Clear
            </Button>
          </div>
        ) : undefined
      }
      onRowClick={(run) => onSelectRunId?.(run.runId === activeRunId ? null : run.runId)}
      getRowClassName={(run) =>
        run.runId === activeRunId ? 'bg-primary/10 font-medium' : undefined
      }
      emptyIcon={<PlayCircle className="h-8 w-8 text-muted-foreground/40" />}
      emptyTitle="No workflow executions found"
      emptyDescription="This stitch has not executed any runs yet."
      noMatchesTitle="No runs match the current search or status filter."
      pageSize={25}
    />
  );
}
