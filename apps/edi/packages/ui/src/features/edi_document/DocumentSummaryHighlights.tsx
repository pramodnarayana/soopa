import type { DocumentSummaryHighlight } from './types';

/** Renders concise plain-English highlights for an EDI transaction or loop. */
export function DocumentSummaryHighlights({
  highlights,
}: {
  readonly highlights: readonly DocumentSummaryHighlight[];
}) {
  if (highlights.length === 0) return null;

  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-2 rounded-md border border-border/60 bg-muted/30 px-3 py-2 sm:grid-cols-4">
      {highlights.map((item) => (
        <div key={`${item.label}-${item.value}`} className="min-w-0">
          <dt className="truncate text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
            {item.label}
          </dt>
          <dd className="truncate text-xs font-semibold text-foreground" title={item.value}>
            {item.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}
