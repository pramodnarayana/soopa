import { Badge } from '@soopa/ui/components/ui/badge';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@soopa/ui/components/ui/card';
import { ChevronRight, FileText, Layers } from 'lucide-react';
import { getTransactionDocLabel } from '../../transactions/utils/transactionFormatters';
import {
  type DocumentTypeBreakdownItem,
  type PipelineStageHealthItem,
  UNKNOWN_DOCUMENT_TYPE,
} from '../types';
import {
  computeStagePassRate,
  formatInteger,
  formatSuccessRate,
} from '../utils/dashboardFormatters';

const STAGE_LABELS: Readonly<Record<PipelineStageHealthItem['stage'], string>> = {
  INGEST: 'Ingest',
  TRANSFORM: 'Transform',
  DELIVERY: 'Delivery',
};

export interface DocumentMixAndStagePanelProps {
  readonly documentTypes: readonly DocumentTypeBreakdownItem[];
  readonly stageHealth: readonly PipelineStageHealthItem[];
  readonly totalTransactions: number;
  readonly onSelectDocumentType?: (transactionType: string) => void;
}

export function DocumentMixAndStagePanel({
  documentTypes,
  stageHealth,
  totalTransactions,
  onSelectDocumentType,
}: DocumentMixAndStagePanelProps) {
  const maxDocCount = documentTypes.reduce(
    (max, item) => (item.total_count > max ? item.total_count : max),
    0,
  );

  return (
    <Card className="flex h-full flex-col">
      <CardHeader className="pb-3">
        <CardTitle className="text-base font-semibold tracking-tight">
          Document Mix & Pipeline Health
        </CardTitle>
        <CardDescription className="text-xs">
          Top EDI transaction sets and 3-stage execution outcomes
        </CardDescription>
      </CardHeader>

      <CardContent className="flex flex-1 flex-col justify-between gap-5 pt-1">
        {/* Document Types Breakdown */}
        <section className="space-y-2.5" aria-label="Top EDI document types">
          <div className="flex items-center justify-between text-xs font-medium text-muted-foreground">
            <span className="inline-flex items-center gap-1.5">
              <FileText aria-hidden="true" className="h-3.5 w-3.5" />
              Document Types
            </span>
            <span className="tabular-nums">
              {documentTypes.length > 0 ? `Top ${documentTypes.length}` : 'None'}
            </span>
          </div>

          {documentTypes.length === 0 ? (
            <div className="rounded-md border border-dashed border-border bg-muted/20 px-3 py-5 text-center text-xs text-muted-foreground">
              No EDI documents processed in this window.
            </div>
          ) : (
            <div className="space-y-1.5">
              {documentTypes.slice(0, 6).map((item) => {
                const label =
                  item.transaction_type === UNKNOWN_DOCUMENT_TYPE
                    ? 'Unclassified'
                    : getTransactionDocLabel(item.transaction_type);
                const sharePct =
                  totalTransactions > 0
                    ? Math.round((item.total_count / totalTransactions) * 100)
                    : 0;
                const barWidthPct =
                  maxDocCount > 0 ? Math.max((item.total_count / maxDocCount) * 100, 6) : 0;
                const isClickable =
                  Boolean(onSelectDocumentType) && item.transaction_type !== UNKNOWN_DOCUMENT_TYPE;

                const content = (
                  <div className="w-full space-y-1">
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <div className="flex min-w-0 items-center gap-1.5">
                        <span className="shrink-0 font-mono font-semibold text-foreground">
                          {item.transaction_type}
                        </span>
                        {label ? (
                          <span className="truncate text-muted-foreground">{label}</span>
                        ) : null}
                      </div>
                      <div className="flex shrink-0 items-center gap-1.5 tabular-nums">
                        {item.failed_count > 0 ? (
                          <Badge
                            variant="outline"
                            className="h-4 border-destructive/30 bg-destructive/10 px-1.5 text-[10px] font-medium text-destructive"
                          >
                            {formatInteger(item.failed_count)} failed
                          </Badge>
                        ) : null}
                        <span className="font-medium text-foreground">
                          {formatInteger(item.total_count)}
                        </span>
                        <span className="w-8 text-right text-[11px] text-muted-foreground">
                          {sharePct}%
                        </span>
                        {isClickable ? (
                          <ChevronRight
                            aria-hidden="true"
                            className="h-3.5 w-3.5 text-muted-foreground/60 transition-transform group-hover:translate-x-0.5 group-hover:text-foreground"
                          />
                        ) : null}
                      </div>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
                      <div
                        className={`h-full rounded-full transition-all ${
                          item.failed_count > 0 ? 'bg-destructive/75' : 'bg-chart-1'
                        }`}
                        style={{ width: `${barWidthPct}%` }}
                      />
                    </div>
                  </div>
                );

                if (isClickable) {
                  return (
                    <button
                      key={item.transaction_type}
                      type="button"
                      onClick={() => onSelectDocumentType?.(item.transaction_type)}
                      className="group flex w-full rounded-md px-2 py-1.5 text-left transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                    >
                      {content}
                    </button>
                  );
                }

                return (
                  <div key={item.transaction_type} className="px-2 py-1.5">
                    {content}
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {/* Pipeline Stage Health */}
        <section
          className="space-y-2.5 border-t border-border pt-4"
          aria-label="Pipeline stage health"
        >
          <div className="flex items-center justify-between text-xs font-medium text-muted-foreground">
            <span className="inline-flex items-center gap-1.5">
              <Layers aria-hidden="true" className="h-3.5 w-3.5" />
              Pipeline Stages
            </span>
            <span>Pass rate</span>
          </div>

          <div className="space-y-2.5">
            {stageHealth.map((item) => {
              const passRate = computeStagePassRate(item.completed_count, item.failed_count);
              const total =
                item.completed_count + item.failed_count + item.pending_count + item.skipped_count;
              const completedPct = total > 0 ? (item.completed_count / total) * 100 : 0;
              const pendingPct = total > 0 ? (item.pending_count / total) * 100 : 0;
              const failedPct = total > 0 ? (item.failed_count / total) * 100 : 0;

              return (
                <div key={item.stage} className="space-y-1">
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="font-medium text-foreground">{STAGE_LABELS[item.stage]}</span>
                    <div className="flex items-center gap-2 tabular-nums">
                      {item.failed_count > 0 ? (
                        <span className="text-[11px] font-medium text-destructive">
                          {formatInteger(item.failed_count)} failed
                        </span>
                      ) : null}
                      {item.pending_count > 0 ? (
                        <span className="text-[11px] text-amber-600 dark:text-amber-400">
                          {formatInteger(item.pending_count)} pending
                        </span>
                      ) : null}
                      <span className="w-11 text-right font-mono font-medium text-foreground">
                        {formatSuccessRate(passRate)}
                      </span>
                    </div>
                  </div>
                  <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-muted">
                    {completedPct > 0 ? (
                      <span
                        className="h-full bg-emerald-500/85"
                        style={{ width: `${completedPct}%` }}
                      />
                    ) : null}
                    {pendingPct > 0 ? (
                      <span
                        className="h-full bg-amber-500/85"
                        style={{ width: `${pendingPct}%` }}
                      />
                    ) : null}
                    {failedPct > 0 ? (
                      <span className="h-full bg-destructive" style={{ width: `${failedPct}%` }} />
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      </CardContent>
    </Card>
  );
}
