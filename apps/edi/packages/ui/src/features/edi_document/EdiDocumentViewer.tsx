import { Badge } from '@soopa/ui/components/ui/badge';
import { Button } from '@soopa/ui/components/ui/button';
import { Input } from '@soopa/ui/components/ui/input';
import { AlertTriangle, ChevronRight, Code2, Search } from 'lucide-react';
import { useMemo, useState } from 'react';
import { DocumentSectionCard, filterDocumentNodes } from './DocumentSectionCard';
import { FunctionalGroupOverviewPage } from './FunctionalGroupOverviewPage';
import { InterchangeOverviewPage } from './InterchangeOverviewPage';
import { interpretEdiDocument, resolveInitialDocumentSelection } from './interpretEdiDocument';
import { TransactionDocumentPage } from './TransactionDocumentPage';
import type { DocumentSelection, EdiDocumentMetadataHint, EdiDocumentViewerProps } from './types';
import { EMPTY_DICTIONARY, useStandardDictionary } from './useStandardDictionary';

interface UserSelectionState {
  readonly source: unknown;
  readonly selection: DocumentSelection;
}

/** Shared human-readable EDI document viewer with adaptive Interchange -> Group -> Transaction drill-down. */
export function EdiDocumentViewer({ data, validationErrors, metadata }: EdiDocumentViewerProps) {
  const [showEdiCodes, setShowEdiCodes] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [userSelection, setUserSelection] = useState<UserSelectionState | null>(null);

  const metaStandard = metadata?.standard ?? null;
  const metaVersion = metadata?.version ?? null;
  const metaTransactionType = metadata?.transactionType ?? null;

  const stableHint = useMemo<EdiDocumentMetadataHint>(
    () => ({
      standard: metaStandard,
      version: metaVersion,
      transactionType: metaTransactionType,
    }),
    [metaStandard, metaVersion, metaTransactionType],
  );

  const { dictionary, loading, dictionaryError } = useStandardDictionary(data, stableHint);
  const effectiveDictionary = dictionary ?? (loading ? null : EMPTY_DICTIONARY);

  const model = useMemo(() => {
    if (!effectiveDictionary) return null;
    return interpretEdiDocument(data, effectiveDictionary, validationErrors, stableHint);
  }, [data, effectiveDictionary, validationErrors, stableHint]);
  const parsedErrors = model?.parsedErrors ?? [];

  const effectiveSelection: DocumentSelection | null = useMemo(() => {
    if (!model) return null;
    if (userSelection && userSelection.source === data) {
      return userSelection.selection;
    }
    return resolveInitialDocumentSelection(model);
  }, [model, userSelection, data]);

  const selectView = (next: DocumentSelection) => {
    setUserSelection({ source: data, selection: next });
  };

  const trimmedSearch = searchQuery.trim();
  const filteredNodes = useMemo(() => {
    if (!model || !trimmedSearch) return [];
    return filterDocumentNodes(model.nodes, trimmedSearch, showEdiCodes);
  }, [model, trimmedSearch, showEdiCodes]);

  if (!data) {
    return (
      <div className="rounded-md border border-dashed border-border p-8 text-center text-xs text-muted-foreground">
        No document payload available to display.
      </div>
    );
  }

  if (loading && !model) {
    return (
      <div
        role="status"
        aria-live="polite"
        className="rounded-md border border-border bg-card p-8 text-center text-xs text-muted-foreground"
      >
        Loading EDI standard dictionary…
      </div>
    );
  }

  if (!model || !effectiveSelection) return null;

  const activeInterchange = model.interchanges[effectiveSelection.interchangeIndex] ?? null;
  const activeGroup = activeInterchange?.groups[effectiveSelection.groupIndex] ?? null;
  const activeTransaction =
    activeGroup?.transactions[effectiveSelection.transactionIndex] ??
    model.transactions[effectiveSelection.transactionIndex] ??
    model.transactions[0] ??
    null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-card px-3 py-2">
        <div className="relative min-w-[200px] flex-1 max-w-sm">
          <Search
            className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground"
            aria-hidden="true"
          />
          <Input
            type="search"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Filter fields, values, stops, parties…"
            className="h-7 pl-8 text-xs"
            aria-label="Filter EDI document fields"
          />
        </div>

        {model.hasEdiCodes !== false ? (
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              type="button"
              variant={showEdiCodes ? 'secondary' : 'outline'}
              size="sm"
              className="h-7 gap-1.5 px-2.5 text-xs"
              aria-pressed={showEdiCodes}
              onClick={() => setShowEdiCodes((prev) => !prev)}
            >
              <Code2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Show EDI Codes</span>
            </Button>
          </div>
        ) : null}
      </div>

      {dictionaryError ? (
        <div
          role="alert"
          className="rounded-md border border-border bg-muted/60 px-4 py-2.5 text-xs text-muted-foreground"
        >
          Standard dictionary failed to load; showing raw EDI structure and decoded standard codes.
        </div>
      ) : null}

      {parsedErrors.length > 0 ? (
        <div
          role="alert"
          className="rounded-md border border-[var(--status-critical-border)] bg-[var(--status-critical-bg)] px-4 py-3 text-xs text-[var(--status-critical-fg)]"
        >
          <div className="flex items-center gap-2 font-semibold">
            <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>Validation Errors ({parsedErrors.length})</span>
          </div>
          <ul className="mt-1.5 list-disc space-y-1 pl-6 text-[11px]">
            {parsedErrors.map((err, idx) => (
              <li key={`${err.raw}-${idx}`}>
                {err.code ? `[${err.code}] ` : ''}
                {err.segment ? (
                  <span className="font-mono font-semibold">{err.segment}: </span>
                ) : null}
                <span>{err.globalMessage}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {model.interchanges.length > 1 && !trimmedSearch ? (
        <div className="flex flex-wrap items-center gap-1.5" aria-label="Interchanges">
          {model.interchanges.map((ic, idx) => {
            const isSelected = effectiveSelection.interchangeIndex === idx;
            return (
              <Button
                key={ic.id}
                type="button"
                size="sm"
                aria-pressed={isSelected}
                variant={isSelected ? 'secondary' : 'outline'}
                className="h-7 font-mono text-xs"
                onClick={() =>
                  selectView({
                    level: 'interchange',
                    interchangeIndex: idx,
                    groupIndex: 0,
                    transactionIndex: 0,
                  })
                }
              >
                Interchange #{ic.controlNumber}
              </Button>
            );
          })}
        </div>
      ) : null}

      {activeInterchange && !trimmedSearch ? (
        <nav
          aria-label="EDI envelope hierarchy"
          className="flex flex-wrap items-center gap-1 rounded-md border border-border/70 bg-muted/35 px-3 py-1.5 text-xs"
        >
          <button
            type="button"
            aria-current={effectiveSelection.level === 'interchange' ? 'step' : undefined}
            onClick={() =>
              selectView({
                level: 'interchange',
                interchangeIndex: effectiveSelection.interchangeIndex,
                groupIndex: 0,
                transactionIndex: 0,
              })
            }
            className={
              effectiveSelection.level === 'interchange'
                ? 'font-semibold text-foreground'
                : 'text-primary underline-offset-2 hover:underline'
            }
          >
            Interchange
          </button>

          {activeGroup?.hasGroupEnvelope &&
          (effectiveSelection.level === 'group' || effectiveSelection.level === 'transaction') ? (
            <>
              <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
              <button
                type="button"
                aria-current={effectiveSelection.level === 'group' ? 'step' : undefined}
                onClick={() =>
                  selectView({
                    level: 'group',
                    interchangeIndex: effectiveSelection.interchangeIndex,
                    groupIndex: effectiveSelection.groupIndex,
                    transactionIndex: 0,
                  })
                }
                className={
                  effectiveSelection.level === 'group'
                    ? 'font-semibold text-foreground'
                    : 'text-primary underline-offset-2 hover:underline'
                }
              >
                Group{activeGroup.functionalCode ? ` (${activeGroup.functionalCode})` : ''}
              </button>
            </>
          ) : null}

          {activeTransaction && effectiveSelection.level === 'transaction' ? (
            <>
              <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
              <span aria-current="step" className="font-semibold text-foreground">
                {activeTransaction.transactionType
                  ? `${activeTransaction.transactionType} ${activeTransaction.documentTitle}`
                  : activeTransaction.documentTitle}
              </span>
            </>
          ) : null}
        </nav>
      ) : null}

      {model.interchanges.length === 0 && model.transactions.length > 1 && !trimmedSearch ? (
        <div className="flex flex-wrap items-center gap-1.5" aria-label="Transactions">
          {model.transactions.map((tx, idx) => {
            const primaryRef = tx.summary.highlights[0]?.value;
            const isSelected = effectiveSelection.transactionIndex === idx;
            return (
              <Button
                key={tx.id}
                type="button"
                size="sm"
                aria-pressed={isSelected}
                variant={isSelected ? 'secondary' : 'outline'}
                className="h-7 gap-1.5 text-xs"
                onClick={() =>
                  selectView({
                    level: 'transaction',
                    interchangeIndex: 0,
                    groupIndex: 0,
                    transactionIndex: idx,
                  })
                }
              >
                <span>
                  {idx + 1}. {tx.documentTitle}
                  {primaryRef ? ` · ${primaryRef}` : ''}
                </span>
                {tx.totalErrorCount > 0 ? (
                  <Badge variant="destructive" className="h-4 px-1 text-[10px]">
                    {tx.totalErrorCount}
                  </Badge>
                ) : null}
              </Button>
            );
          })}
        </div>
      ) : null}

      {trimmedSearch ? (
        filteredNodes.length === 0 ? (
          <div className="rounded-md border border-dashed border-border p-8 text-center text-xs text-muted-foreground">
            No fields matched &ldquo;{searchQuery}&rdquo;.
          </div>
        ) : (
          <div className="space-y-3">
            {filteredNodes.map((node) => (
              <DocumentSectionCard key={node.id} node={node} showEdiCodes={showEdiCodes} />
            ))}
          </div>
        )
      ) : effectiveSelection.level === 'interchange' && activeInterchange ? (
        <InterchangeOverviewPage
          interchange={activeInterchange}
          showEdiCodes={showEdiCodes}
          onSelectGroup={(groupIndex) =>
            selectView({
              level: 'group',
              interchangeIndex: effectiveSelection.interchangeIndex,
              groupIndex,
              transactionIndex: 0,
            })
          }
          onSelectDirectTransaction={(groupIndex, transactionIndex) =>
            selectView({
              level: 'transaction',
              interchangeIndex: effectiveSelection.interchangeIndex,
              groupIndex,
              transactionIndex,
            })
          }
        />
      ) : effectiveSelection.level === 'group' && activeGroup ? (
        <FunctionalGroupOverviewPage
          group={activeGroup}
          showEdiCodes={showEdiCodes}
          onSelectTransaction={(transactionIndex) =>
            selectView({
              level: 'transaction',
              interchangeIndex: effectiveSelection.interchangeIndex,
              groupIndex: effectiveSelection.groupIndex,
              transactionIndex,
            })
          }
        />
      ) : activeTransaction ? (
        <TransactionDocumentPage transaction={activeTransaction} showEdiCodes={showEdiCodes} />
      ) : (
        <div className="rounded-md border border-dashed border-border p-8 text-center text-xs text-muted-foreground">
          No segments found in this EDI payload.
        </div>
      )}
    </div>
  );
}
