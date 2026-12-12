import {
  Badge,
  Button,
  CopyableIdPill,
  DataTable,
  FormSection,
  formatUtcTimestamp,
  StatusBadge,
  StatusTone,
} from '@soopa/ui';
import type { ColumnDef } from '@tanstack/react-table';
import React, { useMemo } from 'react';
import { StitchRoutingOutcome } from '../../../domain/enums';
import type { StitchRoutingDecision } from '../../../domain/trace';
import { ReadOnlyFieldGrid, type ReadOnlyFieldItem } from '../../shared/ReadOnlyFieldGrid';

function buildRoutingColumns(
  onOpenStitchRun?: (runId: string) => void,
): readonly ColumnDef<StitchRoutingDecision, unknown>[] {
  return [
    {
      id: 'stitchId',
      header: 'Stitch',
      cell: ({ row }) => <CopyableIdPill value={row.original.stitchId} truncateLength={18} />,
    },
    {
      id: 'outcome',
      header: 'Outcome',
      cell: ({ row }) => {
        const outcome = row.original.outcome;
        const tone =
          outcome === StitchRoutingOutcome.MATCHED
            ? StatusTone.HEALTHY
            : outcome === StitchRoutingOutcome.FAILED
              ? StatusTone.CRITICAL
              : StatusTone.WARNING;
        return <StatusBadge label={outcome} tone={tone} />;
      },
    },
    {
      id: 'workflowRunId',
      header: 'Workflow Run',
      cell: ({ row }) => {
        const runId = row.original.workflowRunId;
        if (!runId) {
          return <span className="text-xs text-muted-foreground">—</span>;
        }
        return (
          <div className="flex items-center gap-2">
            <CopyableIdPill value={runId} truncateLength={18} />
            {onOpenStitchRun ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => onOpenStitchRun(runId)}
                className="h-7 px-2 text-xs"
              >
                Open Run
              </Button>
            ) : null}
          </div>
        );
      },
    },
    {
      id: 'reason',
      header: 'Reason',
      cell: ({ row }) => (
        <span className="text-xs text-muted-foreground">{row.original.reason ?? '—'}</span>
      ),
    },
    {
      id: 'createdAt',
      header: 'Evaluated At',
      cell: ({ row }) => (
        <span className="font-mono text-xs tabular-nums text-muted-foreground">
          {formatUtcTimestamp(row.original.createdAt)}
        </span>
      ),
    },
  ];
}

export interface StitchStageViewProps {
  readonly routingDecisions: readonly StitchRoutingDecision[];
  readonly isBatchSharedStitch?: boolean;
  readonly onOpenStitchRun?: (runId: string) => void;
}

export function StitchStageView({
  routingDecisions,
  isBatchSharedStitch = false,
  onOpenStitchRun,
}: StitchStageViewProps): React.JSX.Element {
  const routingColumns = useMemo(() => buildRoutingColumns(onOpenStitchRun), [onOpenStitchRun]);
  const singleDecision = routingDecisions.length === 1 ? (routingDecisions[0] ?? null) : null;

  const singleItems = useMemo<readonly ReadOnlyFieldItem[]>(() => {
    if (!singleDecision) return [];
    const outcomeTone =
      singleDecision.outcome === StitchRoutingOutcome.MATCHED
        ? StatusTone.HEALTHY
        : singleDecision.outcome === StitchRoutingOutcome.FAILED
          ? StatusTone.CRITICAL
          : StatusTone.WARNING;
    const items: ReadOnlyFieldItem[] = [
      {
        key: 'stitch',
        label: 'Stitch',
        value: <CopyableIdPill value={singleDecision.stitchId} truncateLength={18} />,
      },
      {
        key: 'outcome',
        label: 'Outcome',
        value: <StatusBadge label={singleDecision.outcome} tone={outcomeTone} />,
      },
      {
        key: 'event_type',
        label: 'Event Type',
        value: (
          <span className="font-mono text-xs text-foreground">
            {singleDecision.canonicalEventType}
          </span>
        ),
      },
      {
        key: 'evaluated_at',
        label: 'Evaluated At',
        value: (
          <span className="font-mono text-sm tabular-nums text-foreground">
            {formatUtcTimestamp(singleDecision.createdAt)}
          </span>
        ),
      },
    ];
    const runId = singleDecision.workflowRunId;
    if (runId) {
      items.push({
        key: 'workflow_run',
        label: 'Workflow Run',
        value: (
          <div className="flex items-center justify-between gap-2">
            <CopyableIdPill value={runId} truncateLength={18} />
            {onOpenStitchRun ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => onOpenStitchRun(runId)}
                className="h-6 px-2 text-xs"
              >
                Open Run
              </Button>
            ) : null}
          </div>
        ),
      });
    }
    if (singleDecision.reason) {
      items.push({
        key: 'reason',
        label: 'Reason',
        value: <span className="text-sm text-foreground">{singleDecision.reason}</span>,
      });
    }
    return items;
  }, [singleDecision, onOpenStitchRun]);

  return (
    <FormSection
      title="Stitch Routing"
      description="Workflow routing rules evaluated for this record."
      actions={
        routingDecisions.length > 0 ? (
          <Badge variant="secondary" className="font-mono text-[11px]">
            {routingDecisions.length} {routingDecisions.length === 1 ? 'rule' : 'rules'}
          </Badge>
        ) : (
          <StatusBadge
            label={isBatchSharedStitch ? 'BATCH SCOPED' : 'NO STITCH'}
            tone={StatusTone.NEUTRAL}
          />
        )
      }
    >
      {routingDecisions.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          {isBatchSharedStitch
            ? 'No record-specific stitch routing decision was correlated to this individual record. Open the parent batch Sync Run to inspect batch-level routing decisions.'
            : 'No stitch routing rules evaluated this record. Create or activate a Stitch to route it to a destination.'}
        </p>
      ) : singleDecision ? (
        <ReadOnlyFieldGrid items={singleItems} />
      ) : (
        <DataTable
          variant="grid"
          data={routingDecisions}
          columns={routingColumns}
          getRowId={(d) => d.id}
          ariaLabel="Stitch routing decisions"
          emptyTitle="No routing decisions."
          pageSize={10}
        />
      )}
    </FormSection>
  );
}
