import { Badge } from '@soopa/ui/components/ui/badge';
import { AlertTriangle, ChevronDown, ChevronRight } from 'lucide-react';
import { useState } from 'react';
import { isPartyGroupNode } from './astDetection';
import { DocumentSummaryHighlights } from './DocumentSummaryHighlights';
import { PartyColumnsGrid } from './PartyColumnsGrid';
import type {
  DocumentGroupNode,
  DocumentNode,
  DocumentSegmentNode,
  InterpretedField,
} from './types';

function fieldMatchesQuery(field: InterpretedField, needle: string): boolean {
  return (
    field.label.toLowerCase().includes(needle) ||
    field.displayValue.toLowerCase().includes(needle) ||
    field.rawValue.toLowerCase().includes(needle) ||
    field.elementKey.toLowerCase().includes(needle) ||
    (field.codeDescription?.toLowerCase().includes(needle) ?? false) ||
    field.errors.some((e) => e.localMessage.toLowerCase().includes(needle))
  );
}

/** Filters document nodes cleanly by search query and Business View vs Show EDI Codes mode. */
export function filterDocumentNodes(
  nodes: readonly DocumentNode[],
  searchQuery: string,
  showEdiCodes: boolean,
): readonly DocumentNode[] {
  const needle = searchQuery.trim().toLowerCase();

  function visit(node: DocumentNode): readonly DocumentNode[] {
    if (node.kind === 'segment') {
      if (node.isEnvelope && !showEdiCodes) return [];
      if (!needle) return [node];

      const fields = showEdiCodes ? node.fields : node.pairedFields;
      const matches =
        node.title.toLowerCase().includes(needle) ||
        node.tag.toLowerCase().includes(needle) ||
        (showEdiCodes && node.rawPreview.toLowerCase().includes(needle)) ||
        fields.some((f) => fieldMatchesQuery(f, needle)) ||
        node.segmentErrors.some((e) => e.localMessage.toLowerCase().includes(needle));
      return matches ? [node] : [];
    }

    if (node.isEnvelope && !showEdiCodes) {
      return node.children.flatMap(visit);
    }

    const filteredChildren = node.children.flatMap(visit);
    if (!needle) {
      return filteredChildren.length > 0 ? [{ ...node, children: filteredChildren }] : [];
    }

    const groupTitleMatches =
      node.title.toLowerCase().includes(needle) ||
      (node.subtitle?.toLowerCase().includes(needle) ?? false);

    if (groupTitleMatches) {
      const visibleChildren = filterDocumentNodes(node.children, '', showEdiCodes);
      return [{ ...node, children: visibleChildren }];
    }

    if (filteredChildren.length === 0) return [];

    const visiblePartyIds = new Set(filteredChildren.filter(isPartyGroupNode).map((p) => p.id));
    const filteredParties = node.nestedParties.filter((p) => visiblePartyIds.has(p.id));
    return [{ ...node, nestedParties: filteredParties, children: filteredChildren }];
  }

  return nodes.flatMap(visit);
}

/** Clean flat segment presentation (`Segment Title:` followed by indented `Label : Value` rows). */
export function SegmentRowsView({
  segment,
  showEdiCodes,
}: {
  readonly segment: DocumentSegmentNode;
  readonly showEdiCodes: boolean;
}) {
  const rows = showEdiCodes ? segment.fields : segment.pairedFields;
  const hasErrors = segment.totalErrorCount > 0;

  return (
    <div
      className={
        hasErrors
          ? 'rounded-md border border-[var(--status-critical-border)] bg-[var(--status-critical-bg)] px-3 py-2 text-xs'
          : 'text-xs'
      }
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-foreground">{segment.title}:</span>
        {showEdiCodes ? (
          <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px] font-medium text-muted-foreground">
            {segment.tag}
          </code>
        ) : null}
        {hasErrors ? (
          <Badge variant="destructive" className="h-4 px-1.5 text-[10px]">
            <AlertTriangle className="mr-1 h-2.5 w-2.5" aria-hidden="true" />
            {segment.totalErrorCount} error{segment.totalErrorCount > 1 ? 's' : ''}
          </Badge>
        ) : null}
      </div>

      {showEdiCodes ? (
        <code className="mt-1 block break-all pl-4 font-mono text-[10px] text-muted-foreground">
          {segment.rawPreview}
        </code>
      ) : null}

      {segment.segmentErrors.length > 0 ? (
        <div className="mt-1.5 space-y-1 pl-4">
          {segment.segmentErrors.map((err, idx) => (
            <p
              key={`${segment.id}-err-${idx}`}
              className="text-[11px] font-medium text-[var(--status-critical-fg)]"
            >
              {err.code ? `[${err.code}] ` : ''}
              {err.localMessage}
            </p>
          ))}
        </div>
      ) : null}

      {rows.length > 0 ? (
        <dl className="mt-1 space-y-0.5 pl-4">
          {rows.map((field) => {
            const hasFieldErr = field.errors.length > 0;
            return (
              <div key={`${segment.id}-${field.elementKey}`} className="space-y-0.5">
                <div className="flex flex-wrap items-baseline gap-x-1.5 leading-relaxed">
                  <dt
                    className={
                      hasFieldErr
                        ? 'font-medium text-[var(--status-critical-fg)]'
                        : 'text-foreground/85'
                    }
                  >
                    {field.label}
                  </dt>
                  {showEdiCodes ? (
                    <code className="rounded bg-muted px-1 py-0 font-mono text-[10px] text-muted-foreground">
                      {field.elementKey}
                    </code>
                  ) : null}
                  <span className="text-muted-foreground">:</span>
                  <dd className="min-w-0 break-words font-medium text-foreground">
                    {field.displayValue}
                    {showEdiCodes && field.rawCodeHint ? (
                      <span className="ml-1.5 font-mono text-[10px] font-normal text-muted-foreground">
                        [{field.rawCodeHint}]
                      </span>
                    ) : null}
                  </dd>
                </div>
                {field.errors.map((err, eIdx) => (
                  <p
                    key={`${segment.id}-${field.elementKey}-err-${eIdx}`}
                    className="pl-2 text-[11px] font-medium text-[var(--status-critical-fg)]"
                  >
                    {err.code ? `[${err.code}] ` : ''}
                    {err.localMessage}
                  </p>
                ))}
              </div>
            );
          })}
        </dl>
      ) : null}
    </div>
  );
}

/** Collapsible group section (e.g., Stops `loop_S5`, Line Items `loop_PO1`) with precomputed side-by-side parties. */
export function GroupSectionView({
  group,
  showEdiCodes,
  depth = 0,
}: {
  readonly group: DocumentGroupNode;
  readonly showEdiCodes: boolean;
  readonly depth?: number;
}) {
  const [expanded, setExpanded] = useState(true);
  const hasErrors = group.totalErrorCount > 0;

  const nonPartyChildren =
    group.nestedParties.length > 0
      ? group.children.filter((c) => !isPartyGroupNode(c))
      : group.children;

  return (
    <div
      className={
        depth === 0
          ? 'rounded-md border border-border/80 bg-card'
          : 'rounded-md border border-border/60 bg-muted/20'
      }
    >
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full items-center justify-between gap-2 rounded-t-md bg-muted/60 px-3 py-2 text-left transition-colors hover:bg-muted/80"
        aria-expanded={expanded}
      >
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {expanded ? (
            <ChevronDown
              className="h-3.5 w-3.5 shrink-0 text-muted-foreground"
              aria-hidden="true"
            />
          ) : (
            <ChevronRight
              className="h-3.5 w-3.5 shrink-0 text-muted-foreground"
              aria-hidden="true"
            />
          )}
          <span className="truncate text-xs font-semibold text-foreground">{group.title}</span>
          {group.subtitle ? (
            <span className="truncate text-xs text-muted-foreground">· {group.subtitle}</span>
          ) : null}
          {showEdiCodes && group.rawKey ? (
            <code className="rounded bg-background/80 px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
              {group.rawKey}
            </code>
          ) : null}
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {hasErrors ? (
            <Badge variant="destructive" className="h-5 px-1.5 text-[10px]">
              <AlertTriangle className="mr-1 h-2.5 w-2.5" aria-hidden="true" />
              {group.totalErrorCount}
            </Badge>
          ) : null}
        </div>
      </button>

      {expanded ? (
        <div className="space-y-4 px-4 py-3">
          {group.summary && group.summary.highlights.length > 0 ? (
            <DocumentSummaryHighlights highlights={group.summary.highlights} />
          ) : null}

          {nonPartyChildren
            .filter((child): child is DocumentSegmentNode => child.kind === 'segment')
            .map((seg) => (
              <SegmentRowsView key={seg.id} segment={seg} showEdiCodes={showEdiCodes} />
            ))}

          {group.nestedParties.length > 0 ? (
            <PartyColumnsGrid parties={group.nestedParties} showEdiCodes={showEdiCodes} />
          ) : null}

          {nonPartyChildren
            .filter((child): child is DocumentGroupNode => child.kind === 'group')
            .map((childGroup) => (
              <GroupSectionView
                key={childGroup.id}
                group={childGroup}
                showEdiCodes={showEdiCodes}
                depth={depth + 1}
              />
            ))}
        </div>
      ) : null}
    </div>
  );
}

/** Dispatches a single DocumentNode into either flat SegmentRowsView or collapsible GroupSectionView. */
export function DocumentSectionCard({
  node,
  showEdiCodes,
}: {
  readonly node: DocumentNode;
  readonly showEdiCodes: boolean;
}) {
  if (node.kind === 'segment') {
    return <SegmentRowsView segment={node} showEdiCodes={showEdiCodes} />;
  }
  return <GroupSectionView group={node} showEdiCodes={showEdiCodes} />;
}
