import { Badge } from '@soopa/ui/components/ui/badge';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@soopa/ui/components/ui/table';
import { AlertTriangle, ArrowRight } from 'lucide-react';
import { MetadataInfoSection } from './MetadataInfoSection';
import type { FunctionalGroupOverview } from './types';

interface FunctionalGroupOverviewPageProps {
  readonly group: FunctionalGroupOverview;
  readonly showEdiCodes: boolean;
  readonly onSelectTransaction: (txIndex: number) => void;
}

/** Level 2 view showing Functional Group Information paired with a clickable Transactions table. */
export function FunctionalGroupOverviewPage({
  group,
  showEdiCodes,
  onSelectTransaction,
}: FunctionalGroupOverviewPageProps) {
  return (
    <div className="space-y-6">
      <MetadataInfoSection
        title="Functional Group Information"
        fields={group.metadataFields}
        showEdiCodes={showEdiCodes}
      />

      <section aria-label="Transactions" className="space-y-2.5">
        <h3 className="px-1 text-sm font-semibold text-foreground">Transactions</h3>
        <div className="overflow-x-auto rounded-md border border-border">
          <Table aria-label="Transactions" className="text-xs">
            <TableHeader className="bg-muted/70">
              <TableRow>
                <TableHead scope="col" className="h-9 px-3 font-semibold text-foreground">
                  Control Number
                </TableHead>
                <TableHead scope="col" className="h-9 px-3 font-semibold text-foreground">
                  Document Type
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {group.transactions.map((tx, idx) => {
                const controlLabel = tx.controlNumber || String(idx + 1).padStart(4, '0');
                return (
                  <TableRow key={tx.id} className="hover:bg-muted/40">
                    <TableCell className="px-3 py-2 font-medium tabular-nums">
                      <button
                        type="button"
                        onClick={() => onSelectTransaction(idx)}
                        aria-label={`Inspect transaction ${controlLabel}`}
                        className="inline-flex items-center gap-1.5 font-mono text-primary underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                      >
                        <span>{controlLabel}</span>
                        <ArrowRight className="h-3 w-3 opacity-60" aria-hidden="true" />
                      </button>
                      {tx.totalErrorCount > 0 ? (
                        <Badge variant="destructive" className="ml-2 px-1.5 py-0 text-[10px]">
                          <AlertTriangle className="mr-1 h-2.5 w-2.5" aria-hidden="true" />
                          {tx.totalErrorCount}
                        </Badge>
                      ) : null}
                    </TableCell>
                    <TableCell className="px-3 py-2 font-medium text-foreground">
                      {tx.transactionType
                        ? `${tx.transactionType} — ${tx.documentTitle}`
                        : tx.documentTitle}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      </section>
    </div>
  );
}
