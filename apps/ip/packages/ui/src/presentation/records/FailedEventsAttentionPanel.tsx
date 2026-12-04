import { Badge, Button, Card, CopyableIdPill } from '@soopa/ui';
import { Activity, AlertTriangle, ChevronDown, ChevronUp } from 'lucide-react';
import React, { useState } from 'react';
import type { IpTraceLineageItem } from '../../domain/trace';
import { formatRelativeTimestamp } from '../shared/status-mapping';

export interface FailedEventsAttentionPanelProps {
  readonly items: readonly IpTraceLineageItem[];
  readonly isTenantWideScope?: boolean;
  readonly onInspectTrace: (traceId: string) => void;
}

export function FailedEventsAttentionPanel({
  items,
  isTenantWideScope = false,
  onInspectTrace,
}: FailedEventsAttentionPanelProps): React.JSX.Element | null {
  const [expanded, setExpanded] = useState(false);

  if (items.length === 0) {
    return null;
  }

  return (
    <Card className="rounded-xl border border-destructive/30 bg-destructive/5 overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <AlertTriangle aria-hidden="true" className="h-4 w-4 text-destructive shrink-0" />
          <div className="text-xs">
            <span className="font-semibold text-destructive">
              {items.length} failed or rejected {items.length === 1 ? 'event' : 'events'}
              {isTenantWideScope ? ' (all connections)' : ''}
            </span>
            <span className="text-muted-foreground ml-2">
              Events that failed ingestion, schema validation, or delivery before reaching a
              business entity.
            </span>
          </div>
        </div>
        <Button
          type="button"
          variant="outline"
          size="xs"
          aria-expanded={expanded}
          onClick={() => setExpanded((prev) => !prev)}
          className="h-7 gap-1.5 text-xs border-destructive/30 bg-background/80 hover:bg-background"
        >
          <span>{expanded ? 'Hide Failed Events' : 'Review Failed Events'}</span>
          {expanded ? (
            <ChevronUp aria-hidden="true" className="h-3.5 w-3.5" />
          ) : (
            <ChevronDown aria-hidden="true" className="h-3.5 w-3.5" />
          )}
        </Button>
      </div>

      {expanded ? (
        <div className="border-t border-destructive/20 divide-y divide-border/50 bg-background/70">
          {items.map((item) => (
            <div
              key={item.traceId}
              className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 text-xs"
            >
              <div className="flex flex-wrap items-center gap-2.5 min-w-0">
                <Badge variant="destructive" className="text-[10px] font-mono">
                  {item.status}
                </Badge>
                <Badge variant="outline" className="text-[10px] font-mono">
                  {item.primaryLayer}
                </Badge>
                <CopyableIdPill value={item.correlationId || item.traceId} truncateLength={22} />
                {item.createdAt ? (
                  <span className="text-[11px] font-mono text-muted-foreground">
                    {formatRelativeTimestamp(item.createdAt)}
                  </span>
                ) : null}
              </div>
              <Button
                type="button"
                variant="outline"
                size="xs"
                onClick={() => onInspectTrace(item.traceId)}
                className="h-7 gap-1.5 text-xs"
              >
                <Activity aria-hidden="true" className="h-3.5 w-3.5 text-brand-ink" />
                <span>Inspect & Replay</span>
              </Button>
            </div>
          ))}
        </div>
      ) : null}
    </Card>
  );
}
