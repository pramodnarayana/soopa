import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  CopyableIdPill,
  StatusBadge,
  TraceEventTimeline,
} from '@soopa/ui';
import React from 'react';
import type { StitchRoutingDecision, TraceEventEntry } from '../../domain/trace';
import {
  formatRelativeTimestamp,
  mapStitchRoutingOutcomeTone,
  projectTraceAuditTimelineItems,
} from '../shared/status-mapping';

export function RecordRoutingStageView({
  routingDecisions,
  traceEvents,
  canReadFlows,
  onOpenRun,
}: {
  readonly routingDecisions: readonly StitchRoutingDecision[];
  readonly traceEvents: readonly TraceEventEntry[];
  readonly canReadFlows: boolean;
  readonly onOpenRun?: (runId: string) => void;
}): React.JSX.Element {
  const timelineItems = projectTraceAuditTimelineItems(traceEvents);

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-sm">
            Stitch Routing Decisions ({routingDecisions.length})
          </CardTitle>
          <CardDescription className="text-xs">
            Every Stitch evaluated for this record, including predicate mismatch reasons for
            filtered routes.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {routingDecisions.length === 0 ? (
            <div className="rounded-lg border border-dashed border-border py-5 text-center text-xs text-muted-foreground">
              No Stitch routing decisions recorded for this entity yet.
            </div>
          ) : (
            <div className="space-y-2">
              {routingDecisions.map((decision) => {
                const runId = decision.workflowRunId;
                return (
                  <div
                    key={decision.id}
                    className="flex flex-col gap-2 rounded-lg border border-border bg-muted/20 p-2.5 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusBadge
                          label={decision.outcome}
                          tone={mapStitchRoutingOutcomeTone(decision.outcome)}
                        />
                        <CopyableIdPill value={decision.stitchId} prefixLabel="Stitch" />
                        <span className="font-mono text-xs text-muted-foreground">
                          {decision.canonicalEventType}
                        </span>
                      </div>
                      {decision.reason ? (
                        <p className="text-xs text-muted-foreground">{decision.reason}</p>
                      ) : null}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs text-muted-foreground">
                        {formatRelativeTimestamp(decision.createdAt)}
                      </span>
                      {runId && canReadFlows && onOpenRun ? (
                        <Button
                          type="button"
                          variant="outline"
                          size="xs"
                          onClick={() => onOpenRun(runId)}
                          className="h-7 px-2.5 text-xs"
                        >
                          Open Run
                        </Button>
                      ) : runId ? (
                        <CopyableIdPill value={runId} prefixLabel="Run" truncateLength={16} />
                      ) : null}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-sm">Pipeline Audit Timeline ({traceEvents.length})</CardTitle>
        </CardHeader>
        <CardContent>
          <TraceEventTimeline
            events={timelineItems}
            emptyMessage="No pipeline timeline events recorded yet."
          />
        </CardContent>
      </Card>
    </div>
  );
}
