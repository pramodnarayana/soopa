import { Badge } from '@soopa/ui/components/ui/badge';
import { DocumentSectionCard, SegmentRowsView } from './DocumentSectionCard';
import { DocumentSummaryHighlights } from './DocumentSummaryHighlights';
import { PartyColumnsGrid } from './PartyColumnsGrid';
import type { DocumentSegmentNode, TransactionOverview } from './types';

interface TransactionDocumentPageProps {
  readonly transaction: TransactionOverview;
  readonly showEdiCodes: boolean;
}

/** Level 3 view showing plain-English Transaction title, General Information flat segments, side-by-side Parties, and Loops. */
export function TransactionDocumentPage({
  transaction,
  showEdiCodes,
}: TransactionDocumentPageProps) {
  const envelopeSegments: readonly DocumentSegmentNode[] =
    showEdiCodes && transaction.groupNode
      ? transaction.groupNode.children.filter(
          (c): c is DocumentSegmentNode => c.kind === 'segment' && c.isEnvelope,
        )
      : [];

  const hasRenderableBody =
    transaction.headerSegments.length > 0 ||
    envelopeSegments.length > 0 ||
    transaction.parties.length > 0 ||
    transaction.loops.length > 0;

  if (!hasRenderableBody) {
    return (
      <div className="rounded-md border border-dashed border-border p-8 text-center text-xs text-muted-foreground">
        No segments found in this EDI payload.
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-bold tracking-tight text-foreground">
              {transaction.documentTitle}
            </h3>
            {showEdiCodes && transaction.transactionType ? (
              <Badge variant="outline" className="font-mono text-[11px]">
                {transaction.transactionType}
              </Badge>
            ) : null}
          </div>
          {showEdiCodes && transaction.summary.version ? (
            <span className="font-mono text-xs text-muted-foreground">
              {transaction.summary.standard} {transaction.summary.version}
            </span>
          ) : null}
        </div>

        <DocumentSummaryHighlights highlights={transaction.summary.highlights} />
      </div>

      {transaction.headerSegments.length > 0 || envelopeSegments.length > 0 ? (
        <section aria-label="General Information" className="space-y-3">
          <h4 className="rounded-md border border-border/70 bg-muted/70 px-3 py-1.5 text-sm font-semibold text-foreground">
            General Information
          </h4>
          <div className="space-y-4 px-1">
            {envelopeSegments
              .filter((s) => s.tag === 'ST' || s.tag === 'UNH')
              .map((seg) => (
                <SegmentRowsView key={seg.id} segment={seg} showEdiCodes={showEdiCodes} />
              ))}
            {transaction.headerSegments.map((seg) => (
              <SegmentRowsView key={seg.id} segment={seg} showEdiCodes={showEdiCodes} />
            ))}
            {envelopeSegments
              .filter((s) => s.tag === 'SE' || s.tag === 'UNT')
              .map((seg) => (
                <SegmentRowsView key={seg.id} segment={seg} showEdiCodes={showEdiCodes} />
              ))}
          </div>
        </section>
      ) : null}

      {transaction.parties.length > 0 ? (
        <PartyColumnsGrid parties={transaction.parties} showEdiCodes={showEdiCodes} />
      ) : null}

      {transaction.loops.length > 0 ? (
        <section aria-label="Transaction Details" className="space-y-3">
          {transaction.loops.map((loopNode) => (
            <DocumentSectionCard key={loopNode.id} node={loopNode} showEdiCodes={showEdiCodes} />
          ))}
        </section>
      ) : null}
    </div>
  );
}
