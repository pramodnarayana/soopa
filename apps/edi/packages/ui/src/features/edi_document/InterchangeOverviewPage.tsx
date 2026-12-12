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
import type { InterchangeOverview } from './types';

interface InterchangeOverviewPageProps {
  readonly interchange: InterchangeOverview;
  readonly showEdiCodes: boolean;
  readonly onSelectGroup: (groupIndex: number) => void;
  readonly onSelectDirectTransaction: (groupIndex: number, txIndex: number) => void;
}

/** Level 1 view showing Interchange Information paired with a clickable Groups or Messages table. */
export function InterchangeOverviewPage({
  interchange,
  showEdiCodes,
  onSelectGroup,
  onSelectDirectTransaction,
}: InterchangeOverviewPageProps) {
  const hasRealGroups = interchange.groups.some((g) => g.hasGroupEnvelope);

  return (
    <div className="space-y-6">
      <MetadataInfoSection
        title="Interchange Information"
        fields={interchange.metadataFields}
        showEdiCodes={showEdiCodes}
      />

      {hasRealGroups ? (
        <section aria-label="Groups" className="space-y-2.5">
          <h3 className="px-1 text-sm font-semibold text-foreground">Groups</h3>
          <div className="overflow-x-auto rounded-md border border-border">
            <Table aria-label="Functional groups" className="text-xs">
              <TableHeader className="bg-muted/70">
                <TableRow>
                  <TableHead scope="col" className="h-9 px-3 font-semibold text-foreground">
                    Control Number
                  </TableHead>
                  <TableHead scope="col" className="h-9 px-3 font-semibold text-foreground">
                    Transaction Type
                  </TableHead>
                  <TableHead scope="col" className="h-9 px-3 font-semibold text-foreground">
                    Date
                  </TableHead>
                  <TableHead scope="col" className="h-9 px-3 font-semibold text-foreground">
                    Time
                  </TableHead>
                  <TableHead scope="col" className="h-9 px-3 font-semibold text-foreground">
                    Sender ID
                  </TableHead>
                  <TableHead scope="col" className="h-9 px-3 font-semibold text-foreground">
                    Receiver ID
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {interchange.groups.map((group, idx) => (
                  <TableRow key={group.id} className="hover:bg-muted/40">
                    <TableCell className="px-3 py-2 font-medium tabular-nums">
                      <button
                        type="button"
                        onClick={() => onSelectGroup(idx)}
                        aria-label={`Inspect functional group ${group.controlNumber}`}
                        className="inline-flex items-center gap-1.5 font-mono text-primary underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                      >
                        <span>{group.controlNumber}</span>
                        <ArrowRight className="h-3 w-3 opacity-60" aria-hidden="true" />
                      </button>
                      {group.totalErrorCount > 0 ? (
                        <Badge variant="destructive" className="ml-2 px-1.5 py-0 text-[10px]">
                          <AlertTriangle className="mr-1 h-2.5 w-2.5" aria-hidden="true" />
                          {group.totalErrorCount}
                        </Badge>
                      ) : null}
                    </TableCell>
                    <TableCell className="px-3 py-2 text-foreground">
                      {showEdiCodes ? group.functionalCode : group.functionalLabel}
                    </TableCell>
                    <TableCell className="px-3 py-2 text-muted-foreground tabular-nums">
                      {group.date}
                    </TableCell>
                    <TableCell className="px-3 py-2 text-muted-foreground tabular-nums">
                      {group.time}
                    </TableCell>
                    <TableCell className="px-3 py-2 font-mono text-foreground/90">
                      {group.senderId}
                    </TableCell>
                    <TableCell className="px-3 py-2 font-mono text-foreground/90">
                      {group.receiverId}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </section>
      ) : (
        <section aria-label="Messages" className="space-y-2.5">
          <h3 className="px-1 text-sm font-semibold text-foreground">Messages</h3>
          <div className="overflow-x-auto rounded-md border border-border">
            <Table aria-label="Messages" className="text-xs">
              <TableHeader className="bg-muted/70">
                <TableRow>
                  <TableHead scope="col" className="h-9 px-3 font-semibold text-foreground">
                    Control Number
                  </TableHead>
                  <TableHead scope="col" className="h-9 px-3 font-semibold text-foreground">
                    Document Type
                  </TableHead>
                  <TableHead scope="col" className="h-9 px-3 font-semibold text-foreground">
                    Reference
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {interchange.groups.flatMap((group, gIdx) =>
                  group.transactions.map((tx, txIdx) => {
                    const primaryRef = tx.summary.highlights[0];
                    const controlLabel = tx.controlNumber || String(txIdx + 1);
                    return (
                      <TableRow key={tx.id} className="hover:bg-muted/40">
                        <TableCell className="px-3 py-2 font-medium tabular-nums">
                          <button
                            type="button"
                            onClick={() => onSelectDirectTransaction(gIdx, txIdx)}
                            aria-label={`Inspect message ${controlLabel}`}
                            className="inline-flex items-center gap-1.5 font-mono text-primary underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                          >
                            <span>{controlLabel}</span>
                            <ArrowRight className="h-3 w-3 opacity-60" aria-hidden="true" />
                          </button>
                          {tx.totalErrorCount > 0 ? (
                            <Badge variant="destructive" className="ml-2 px-1.5 py-0 text-[10px]">
                              {tx.totalErrorCount}
                            </Badge>
                          ) : null}
                        </TableCell>
                        <TableCell className="px-3 py-2 text-foreground">
                          {tx.transactionType ? `${tx.transactionType} · ` : ''}
                          {tx.documentTitle}
                        </TableCell>
                        <TableCell className="px-3 py-2 text-muted-foreground">
                          {primaryRef ? `${primaryRef.label}: ${primaryRef.value}` : '—'}
                        </TableCell>
                      </TableRow>
                    );
                  }),
                )}
              </TableBody>
            </Table>
          </div>
        </section>
      )}
    </div>
  );
}
