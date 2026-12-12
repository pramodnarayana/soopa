import { Button, cn, StatusBadge } from '@soopa/ui';
import { Cpu, Database, Hourglass, RotateCcw, Send, Workflow } from 'lucide-react';
import React, { useId, useMemo, useState } from 'react';
import { computeDagLayout, type DagLayoutEdge } from '../../domain/dag/compute-dag-layout';
import { StitchNodeKind } from '../../domain/enums';
import {
  type BlueprintSummary,
  buildNodesFromBlueprint,
  formatProcessingLaneLabel,
  type Stitch,
  type StitchNode,
  type StitchStepRun,
} from '../../domain/stitch';
import { mapStitchRunStatusTone, mapStitchStatusTone } from '../shared/status-mapping';

export type NodeArchetype = 'ASYNC_GATE' | 'STATE_MUTATION' | 'DATA_QUERY' | 'GENERIC_TASK';

export function resolveNodeArchetype(node: StitchNode): NodeArchetype {
  if (node.kind === StitchNodeKind.WAIT_FOR_EVENT || Boolean(node.waitEventKey)) {
    return 'ASYNC_GATE';
  }
  if (
    node.effectPolicy === 'TRANSACTIONAL' ||
    node.effectPolicy === 'IDEMPOTENT' ||
    node.effectPolicy === 'IDEMPOTENT_EFFECT' ||
    node.effectPolicy === 'RECONCILABLE_EFFECT'
  ) {
    return 'STATE_MUTATION';
  }
  if (node.effectPolicy === 'READ_ONLY') {
    return 'DATA_QUERY';
  }
  return 'GENERIC_TASK';
}

function buildSvgPath(edge: DagLayoutEdge): string {
  if (edge.isCrossTrack) {
    const curveOffset = edge.curveOffset ?? 90;
    return `M ${edge.sourceX} ${edge.sourceY} C ${edge.sourceX + curveOffset} ${edge.sourceY}, ${edge.targetX + curveOffset} ${edge.targetY}, ${edge.targetX} ${edge.targetY}`;
  }
  if (edge.direction === 'rtl') {
    const deltaX = Math.max(48, (edge.sourceX - edge.targetX) * 0.5);
    return `M ${edge.sourceX} ${edge.sourceY} C ${edge.sourceX - deltaX} ${edge.sourceY}, ${edge.targetX + deltaX} ${edge.targetY}, ${edge.targetX} ${edge.targetY}`;
  }
  const deltaX = Math.max(48, (edge.targetX - edge.sourceX) * 0.5);
  return `M ${edge.sourceX} ${edge.sourceY} C ${edge.sourceX + deltaX} ${edge.sourceY}, ${edge.targetX - deltaX} ${edge.targetY}, ${edge.targetX} ${edge.targetY}`;
}

export interface VisualStitchPipelineProps {
  readonly stitch?: Stitch | null;
  readonly blueprint?: BlueprintSummary | null;
  readonly nodes?: readonly StitchNode[];
  readonly stepRuns?: readonly StitchStepRun[];
  readonly selectedNodeKey?: string | null;
  readonly onSelectNode?: (nodeKey: string) => void;
  readonly onResetSelection?: () => void;
  readonly onSelectStage?: (stageKey: string) => void;
}

export function VisualStitchPipeline({
  stitch,
  blueprint,
  nodes,
  stepRuns = [],
  selectedNodeKey,
  onSelectNode,
  onResetSelection,
  onSelectStage,
}: VisualStitchPipelineProps): React.JSX.Element {
  const [internalSelectedKey, setInternalSelectedKey] = useState<string | null>(null);
  const markerBaseId = useId();
  const arrowId = `${markerBaseId}-dagster-arrow`;
  const arrowRtlId = `${markerBaseId}-dagster-arrow-rtl`;
  const arrowReturnId = `${markerBaseId}-dagster-arrow-return`;
  const activeSelectedKey = selectedNodeKey ?? internalSelectedKey;

  const rawNodes = useMemo(() => {
    if (nodes && nodes.length > 0) return nodes;
    if (blueprint) return buildNodesFromBlueprint(blueprint);
    return [];
  }, [nodes, blueprint]);

  const layout = useMemo(() => computeDagLayout(rawNodes), [rawNodes]);
  const stepByNodeKey = useMemo(() => new Map(stepRuns.map((sr) => [sr.nodeKey, sr])), [stepRuns]);

  const pipelineTitle = stitch?.name?.trim() || blueprint?.name || 'Stitch Pipeline';
  const pipelineVersion = blueprint?.version ?? stitch?.blueprintVersion ?? 1;

  const handleCardClick = (node: StitchNode): void => {
    setInternalSelectedKey(node.nodeKey);
    onSelectNode?.(node.nodeKey);

    if (onSelectStage) {
      const k = node.nodeKey.toLowerCase();
      if (node.boundary === 'source' || k.startsWith('source:') || k.includes('inbound')) {
        onSelectStage('inbound');
      } else if (
        node.boundary === 'destination' ||
        k.includes('dispatch') ||
        k.includes('deliver') ||
        k.includes('outbound')
      ) {
        onSelectStage('outbound');
      } else if (k.includes('replica') || k.includes('stage')) {
        onSelectStage('replica');
      } else if (k.includes('normalize') || k.includes('transform')) {
        onSelectStage('normalized');
      } else {
        const archetype = resolveNodeArchetype(node);
        if (archetype === 'DATA_QUERY') {
          onSelectStage('replica');
        } else if (archetype === 'STATE_MUTATION') {
          onSelectStage('outbound');
        } else {
          onSelectStage('normalized');
        }
      }
    }
  };

  const handleResetSelection = (): void => {
    setInternalSelectedKey(null);
    onResetSelection?.();
  };

  return (
    <div className="overflow-hidden rounded-xl border border-border bg-card/60 shadow-sm">
      <div className="flex flex-col items-start justify-between gap-3 border-b border-border/70 bg-card px-4 py-3 sm:flex-row sm:items-center">
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-primary/20 bg-primary/10 text-brand-ink">
            <Workflow className="h-4 w-4" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-xs font-semibold text-foreground">{pipelineTitle}</span>
              <span className="rounded border border-border/60 bg-muted px-1.5 py-0.2 font-mono text-[10px] text-muted-foreground">
                v{pipelineVersion}
              </span>
              {stitch ? (
                <StatusBadge label={stitch.status} tone={mapStitchStatusTone(stitch.status)} />
              ) : null}
            </div>
            {blueprint ? (
              <div className="mt-0.5 flex items-center gap-1.5 text-xs text-muted-foreground">
                <span>{blueprint.category}</span>
                <span>·</span>
                <span>{formatProcessingLaneLabel(blueprint.processingLane)}</span>
              </div>
            ) : null}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <span className="rounded border border-border/50 bg-muted/50 px-2 py-1 font-mono text-[11px] text-muted-foreground">
            {rawNodes.length} {rawNodes.length === 1 ? 'Step' : 'Steps'} · {layout.edges.length}{' '}
            {layout.edges.length === 1 ? 'Edge' : 'Edges'}
          </span>
          {activeSelectedKey ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={handleResetSelection}
              className="h-7 gap-1 text-xs text-muted-foreground hover:text-foreground"
            >
              <RotateCcw className="h-3 w-3" />
              <span>Reset Selection</span>
            </Button>
          ) : null}
        </div>
      </div>

      <div
        tabIndex={0}
        role="region"
        aria-label="Interactive Stitch Topological DAG Canvas"
        className="relative max-h-[720px] min-h-[260px] overflow-x-auto overflow-y-auto bg-muted/20 p-6 [background-image:radial-gradient(color-mix(in_oklab,var(--border)_65%,transparent)_1px,transparent_1px)] [background-size:16px_16px] focus-visible:outline-none"
      >
        {rawNodes.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border bg-card/60 p-10 text-center text-xs text-muted-foreground">
            This Blueprint currently has no pipeline steps configured.
          </div>
        ) : (
          <div
            style={{ width: Math.max(layout.width, 760), height: Math.max(layout.height, 240) }}
            className="relative mx-auto"
          >
            {layout.boundaries.map((boundary) => {
              const isSource = boundary.type === 'source-perimeter';
              const isDest = boundary.type === 'destination-perimeter';
              return (
                <div
                  key={boundary.id}
                  style={{ left: boundary.x, top: 0, height: layout.height }}
                  className={cn(
                    'pointer-events-none absolute z-0 border-l',
                    isSource || isDest
                      ? 'border-dashed border-primary/40'
                      : 'border-dashed border-border/80',
                  )}
                >
                  <div
                    className={cn(
                      'absolute top-2 whitespace-nowrap',
                      isSource && 'left-2',
                      isDest && 'right-2 text-right',
                      !isSource && !isDest && '-translate-x-1/2',
                    )}
                  >
                    <span
                      className={cn(
                        'rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-semibold shadow-xs',
                        isSource && 'border-primary/30 bg-primary/10 text-brand-ink',
                        isDest &&
                          'border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[var(--status-warning-fg)]',
                        !isSource && !isDest && 'border-border bg-background text-muted-foreground',
                      )}
                    >
                      {boundary.label}
                    </span>
                  </div>
                </div>
              );
            })}

            <svg
              width={Math.max(layout.width, 760)}
              height={Math.max(layout.height, 240)}
              className="pointer-events-none absolute inset-0 z-0 text-muted-foreground/60"
              aria-hidden="true"
            >
              <defs>
                <marker
                  id={arrowId}
                  viewBox="0 0 10 10"
                  refX="8"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="currentColor" />
                </marker>
                <marker
                  id={arrowRtlId}
                  viewBox="0 0 10 10"
                  refX="8"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto"
                >
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="currentColor" />
                </marker>
                <marker
                  id={arrowReturnId}
                  viewBox="0 0 10 10"
                  refX="8"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto"
                >
                  <path d="M 0 1 L 10 5 L 0 9 z" className="fill-[var(--status-warning-fg)]" />
                </marker>
              </defs>

              {layout.edges.map((edge) => {
                const isCross = edge.isCrossTrack;
                return (
                  <path
                    key={edge.id}
                    d={buildSvgPath(edge)}
                    fill="none"
                    strokeWidth={isCross ? 2.5 : 2}
                    strokeDasharray={
                      isCross ? '6 4' : edge.condition === 'ON_FAILURE' ? '5 4' : undefined
                    }
                    markerEnd={
                      isCross
                        ? `url(#${arrowReturnId})`
                        : edge.direction === 'rtl'
                          ? `url(#${arrowRtlId})`
                          : `url(#${arrowId})`
                    }
                    className={cn(
                      'transition-colors',
                      isCross
                        ? 'animate-pulse stroke-[var(--status-warning-fg)]'
                        : 'stroke-muted-foreground/70 dark:stroke-muted-foreground/60',
                    )}
                  />
                );
              })}
            </svg>

            {layout.nodes.map((item) => {
              const node = item.node;
              const archetype = resolveNodeArchetype(node);
              const isAsyncGate = archetype === 'ASYNC_GATE';
              const isStateMutation = archetype === 'STATE_MUTATION';
              const isDataQuery = archetype === 'DATA_QUERY';
              const isSelected = activeSelectedKey === node.nodeKey;
              const stepRun = stepByNodeKey.get(node.nodeKey);

              return (
                <div
                  key={node.nodeKey}
                  style={{
                    left: item.x,
                    top: item.y,
                    width: item.width,
                    height: item.height,
                  }}
                  className="absolute z-10"
                >
                  <Button
                    type="button"
                    variant="ghost"
                    onClick={() => handleCardClick(node)}
                    className={cn(
                      'group flex h-full w-full cursor-pointer flex-col items-stretch justify-between overflow-hidden rounded-xl border bg-card p-0 text-left shadow-xs transition-all hover:bg-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                      isAsyncGate &&
                        'border-dashed border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] hover:border-[var(--status-warning-fg)] hover:bg-[var(--status-warning-bg)]',
                      isStateMutation &&
                        !isAsyncGate &&
                        'border-border/80 hover:border-[var(--status-replay-border)] hover:shadow-md',
                      isDataQuery &&
                        !isAsyncGate &&
                        'border-border/80 hover:border-[var(--status-shadow-border)] hover:shadow-md',
                      !isAsyncGate &&
                        !isStateMutation &&
                        !isDataQuery &&
                        'border-border/80 hover:border-primary/80 hover:shadow-md',
                      isSelected && 'border-primary bg-accent/40 shadow-md ring-2 ring-primary/40',
                    )}
                  >
                    <span
                      className={cn(
                        'flex w-full items-center justify-between border-b px-3 py-1.5 text-[10px] font-semibold',
                        isAsyncGate &&
                          'border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[var(--status-warning-fg)]',
                        isStateMutation &&
                          !isAsyncGate &&
                          'border-[var(--status-replay-border)] bg-[var(--status-replay-bg)] text-[var(--status-replay-fg)]',
                        isDataQuery &&
                          !isAsyncGate &&
                          'border-[var(--status-shadow-border)] bg-[var(--status-shadow-bg)] text-[var(--status-shadow-fg)]',
                        !isAsyncGate &&
                          !isStateMutation &&
                          !isDataQuery &&
                          'border-border/50 bg-muted/70 text-muted-foreground',
                      )}
                    >
                      <span className="inline-flex items-center gap-1.5 uppercase tracking-wide">
                        {isAsyncGate ? <Hourglass className="h-3 w-3 animate-pulse" /> : null}
                        {isStateMutation && !isAsyncGate ? <Send className="h-3 w-3" /> : null}
                        {isDataQuery && !isAsyncGate ? <Database className="h-3 w-3" /> : null}
                        {!isAsyncGate && !isStateMutation && !isDataQuery ? (
                          <Cpu className="h-3 w-3" />
                        ) : null}
                        <span>
                          {isAsyncGate
                            ? 'ASYNC GATE'
                            : isStateMutation
                              ? 'DELIVER'
                              : isDataQuery
                                ? 'QUERY'
                                : 'STEP'}
                        </span>
                      </span>
                      <span className="font-mono text-[9px] font-normal opacity-80">
                        {node.queueName}
                      </span>
                    </span>

                    <span className="flex w-full flex-1 flex-col justify-between px-3 py-2">
                      <span className="block">
                        <span className="block truncate text-xs font-semibold text-foreground transition-colors group-hover:text-brand-ink">
                          {node.label || node.nodeKey}
                        </span>
                        <span className="mt-0.5 block truncate text-[10px] text-muted-foreground">
                          {node.description ||
                            (node.waitEventKey ? `Wait: ${node.waitEventKey}` : node.stepType)}
                        </span>
                      </span>

                      <span className="flex items-center justify-between border-t border-border/30 pt-1 text-[9px] text-muted-foreground">
                        <span className="max-w-[140px] truncate rounded border border-border/40 bg-muted/60 px-1 py-0.2 font-mono">
                          {node.boundary ?? (item.track === 0 ? 'Outbound' : 'Inbound')}
                        </span>
                        {stepRun ? (
                          <StatusBadge
                            label={stepRun.status}
                            tone={mapStitchRunStatusTone(stepRun.status)}
                          />
                        ) : (
                          <span className="font-mono text-[9px] text-muted-foreground">
                            {item.track === 0 ? '→ Next' : '← Return'}
                          </span>
                        )}
                      </span>
                    </span>
                  </Button>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
