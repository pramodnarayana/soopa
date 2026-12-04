import {
  Card,
  CopyableIdPill,
  MonacoCodeViewer,
  SegmentedControl,
  StatusBadge,
  StatusTone,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@soopa/ui';
import { KeyRound, Receipt } from 'lucide-react';
import React from 'react';
import { GemMatchStatus } from '../../domain/enums';
import type { GlobalEntityMapEntry, NormalizedRecord } from '../../domain/trace';
import { mapGemMatchStatusTone } from '../shared/status-mapping';
import {
  firstFiniteNumber,
  firstNonEmptyString,
  formatCurrencyAmount,
  type ParsedEntitySummary,
} from './record-detail-utils';

export interface RecordEntityStageViewProps {
  readonly record: NormalizedRecord;
  readonly entityName: string;
  readonly summary: ParsedEntitySummary;
  readonly entityMappings: readonly GlobalEntityMapEntry[];
  readonly viewMode: 'saas' | 'json';
  readonly onChangeViewMode: (mode: 'saas' | 'json') => void;
}

export function RecordEntityStageView({
  record,
  entityName,
  summary,
  entityMappings,
  viewMode,
  onChangeViewMode,
}: RecordEntityStageViewProps): React.JSX.Element {
  const {
    rawData,
    docIdentifier,
    statusLabel,
    isStatusHealthy,
    customerName,
    customerEmail,
    customerId,
    issueDate,
    dueDate,
    paymentTerms,
    orderRef,
    currency,
    totalAmount,
    subtotalAmount,
    taxAmount,
    rawItems,
    scalarAttributes,
  } = summary;

  const hasLineItems = rawItems !== null && rawItems.length > 0;

  return (
    <Card className="rounded-xl border border-border bg-card">
      <div className="p-4 border-b border-border/60 bg-muted/20">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-xl bg-primary/10 text-brand-ink">
              <Receipt className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-base font-bold text-foreground">
                  {entityName} #{docIdentifier}
                </h3>
                <StatusBadge
                  label={statusLabel}
                  tone={isStatusHealthy ? StatusTone.HEALTHY : StatusTone.NEUTRAL}
                />
              </div>
              <div className="text-xs text-muted-foreground flex flex-wrap items-center gap-2 mt-0.5">
                {customerName ? (
                  <span>
                    Customer: <strong className="text-foreground">{customerName}</strong>
                    {customerId ? ` (${customerId})` : ''}
                  </span>
                ) : null}
                {orderRef ? (
                  <>
                    <span>·</span>
                    <span>Ref: {orderRef}</span>
                  </>
                ) : null}
                <span>·</span>
                <span className="font-mono text-[11px] text-muted-foreground">
                  {record.canonicalType}
                </span>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-4">
            {totalAmount !== null ? (
              <div className="text-right">
                <div className="text-lg font-bold text-foreground">
                  {formatCurrencyAmount(totalAmount, currency)}
                </div>
                {issueDate || dueDate ? (
                  <div className="text-[11px] text-muted-foreground">
                    {issueDate ? `Issued ${issueDate}` : ''}
                    {issueDate && dueDate ? ' · ' : ''}
                    {dueDate ? `Due ${dueDate}` : ''}
                  </div>
                ) : null}
              </div>
            ) : null}

            <SegmentedControl
              value={viewMode}
              onChange={onChangeViewMode}
              ariaLabel="Record payload view mode"
              options={[
                { value: 'saas', label: 'Document' },
                { value: 'json', label: 'JSON' },
              ]}
            />
          </div>
        </div>
      </div>

      {viewMode === 'saas' ? (
        <div className="p-4 space-y-4">
          {customerName || customerEmail || paymentTerms || orderRef ? (
            <div className="p-3.5 rounded-xl bg-muted/20 border border-border/40 text-xs">
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-x-6 gap-y-2.5">
                {customerName ? (
                  <div className="grid grid-cols-[130px_1fr] items-center gap-2">
                    <span className="text-muted-foreground font-medium">Customer</span>
                    <div className="truncate">
                      <span className="font-semibold text-foreground">{customerName}</span>
                      {customerEmail ? (
                        <span className="text-muted-foreground text-[11px] ml-1.5 font-normal">
                          ({customerEmail})
                        </span>
                      ) : null}
                    </div>
                  </div>
                ) : null}
                {paymentTerms ? (
                  <div className="grid grid-cols-[130px_1fr] items-center gap-2">
                    <span className="text-muted-foreground font-medium">Payment Terms</span>
                    <span className="font-semibold text-foreground truncate">{paymentTerms}</span>
                  </div>
                ) : null}
                {orderRef ? (
                  <div className="grid grid-cols-[130px_1fr] items-center gap-2">
                    <span className="text-muted-foreground font-medium">Source Reference</span>
                    <span className="font-semibold text-foreground truncate">{orderRef}</span>
                  </div>
                ) : null}
              </div>
            </div>
          ) : null}

          {hasLineItems ? (
            <div>
              <div className="text-xs font-semibold text-foreground mb-2">
                Line Items ({rawItems.length})
              </div>
              <div className="rounded-lg border border-border overflow-x-auto">
                <Table className="text-xs">
                  <TableHeader className="bg-muted/40 border-b border-border text-[11px] text-muted-foreground">
                    <TableRow className="hover:bg-transparent">
                      <TableHead className="py-2 px-3 text-left font-semibold">
                        DESCRIPTION
                      </TableHead>
                      <TableHead className="py-2 px-3 text-left font-semibold">
                        SKU / CODE
                      </TableHead>
                      <TableHead className="py-2 px-3 text-right font-semibold">QTY</TableHead>
                      <TableHead className="py-2 px-3 text-right font-semibold">
                        UNIT PRICE
                      </TableHead>
                      <TableHead className="py-2 px-3 text-right font-semibold">TOTAL</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {rawItems.map((item, idx) => {
                      const desc =
                        firstNonEmptyString(item, ['description', 'name', 'title', 'sku']) ??
                        `Item #${idx + 1}`;
                      const sku = firstNonEmptyString(item, ['sku', 'item_code', 'code']) ?? '—';
                      const rawQty = Number(item.quantity ?? item.qty ?? 1);
                      const qty = Number.isFinite(rawQty) ? rawQty : 1;
                      const unitPrice = firstFiniteNumber(item, [
                        'unitPrice',
                        'unit_price',
                        'price',
                      ]);
                      const lineTotal =
                        firstFiniteNumber(item, ['total', 'amount']) ??
                        (unitPrice !== null ? unitPrice * qty : null);

                      return (
                        <TableRow key={idx} className="hover:bg-muted/20">
                          <TableCell className="py-2.5 px-3 font-medium text-foreground">
                            {desc}
                          </TableCell>
                          <TableCell className="py-2.5 px-3 font-mono text-[11px] text-muted-foreground">
                            {sku}
                          </TableCell>
                          <TableCell className="py-2.5 px-3 text-right font-mono text-muted-foreground">
                            {qty}
                          </TableCell>
                          <TableCell className="py-2.5 px-3 text-right font-mono text-muted-foreground">
                            {unitPrice !== null ? formatCurrencyAmount(unitPrice, currency) : '—'}
                          </TableCell>
                          <TableCell className="py-2.5 px-3 text-right font-mono font-semibold text-foreground">
                            {lineTotal !== null ? formatCurrencyAmount(lineTotal, currency) : '—'}
                          </TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </div>
            </div>
          ) : (
            <div>
              <div className="text-xs font-semibold text-foreground mb-2">Record Attributes</div>
              <div className="p-3.5 rounded-xl bg-muted/20 border border-border/40 text-xs">
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-x-6 gap-y-2.5">
                  {scalarAttributes.map(([key, value]) => (
                    <div key={key} className="grid grid-cols-[130px_1fr] items-center gap-2">
                      <span className="text-muted-foreground font-medium truncate">
                        {key.replace(/([A-Z])/g, ' $1').replace(/_/g, ' ')}
                      </span>
                      <span className="font-semibold text-foreground truncate font-mono">
                        {String(value)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {totalAmount !== null ? (
            <div className="flex justify-end pt-2">
              <div className="w-64 space-y-1.5 text-xs">
                {subtotalAmount !== null ? (
                  <div className="flex justify-between text-muted-foreground">
                    <span>Subtotal</span>
                    <span className="font-mono">
                      {formatCurrencyAmount(subtotalAmount, currency)}
                    </span>
                  </div>
                ) : null}
                {taxAmount !== null ? (
                  <div className="flex justify-between text-muted-foreground">
                    <span>Tax</span>
                    <span className="font-mono">{formatCurrencyAmount(taxAmount, currency)}</span>
                  </div>
                ) : null}
                <div className="flex justify-between font-bold text-foreground text-sm pt-2 border-t border-border">
                  <span>Total</span>
                  <span className="font-mono">{formatCurrencyAmount(totalAmount, currency)}</span>
                </div>
              </div>
            </div>
          ) : null}

          <GemMappingSection entityMappings={entityMappings} fallbackSourceId={record.sourceId} />
        </div>
      ) : (
        <div className="p-4 space-y-2">
          <div className="text-xs text-muted-foreground">Canonical Payload Schema</div>
          <MonacoCodeViewer value={JSON.stringify(rawData, null, 2)} language="json" height={280} />
        </div>
      )}
    </Card>
  );
}

function GemMappingSection({
  entityMappings,
  fallbackSourceId,
}: {
  readonly entityMappings: readonly GlobalEntityMapEntry[];
  readonly fallbackSourceId: string;
}) {
  return (
    <div className="pt-4 border-t border-border/60 space-y-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <KeyRound className="h-4 w-4 text-brand-ink" />
          <span className="text-xs font-bold text-foreground">GEM</span>
        </div>
        {entityMappings.length > 0 ? (
          <StatusBadge
            label={`${entityMappings.length} ${entityMappings.length === 1 ? 'MAPPING' : 'MAPPINGS'} RESOLVED`}
            tone={StatusTone.HEALTHY}
          />
        ) : (
          <span className="text-[11px] text-muted-foreground font-mono">1:1 Correlation</span>
        )}
      </div>

      {entityMappings.length > 0 ? (
        <div className="space-y-3">
          {entityMappings.map((gem) => {
            const domainLabel = gem.entityDomain
              .replace(/^domain[._]/i, '')
              .replace(/[._]/g, ' ')
              .toUpperCase();
            const matchStatus =
              gem.matchStatus ??
              (gem.destEntityId ? GemMatchStatus.AUTO_MATCHED : GemMatchStatus.UNMATCHED);

            return (
              <div key={gem.id} className="rounded-xl border border-border bg-card overflow-hidden">
                <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-border">
                  <div className="p-4 space-y-3">
                    <div className="text-xs font-bold text-foreground uppercase tracking-wide pb-2 border-b border-border/60">
                      Source Entity Details
                    </div>
                    <div className="space-y-2.5 text-xs">
                      <div className="grid grid-cols-[130px_1fr] items-center gap-2">
                        <span className="text-muted-foreground font-medium">System</span>
                        <span className="font-mono text-foreground font-semibold truncate">
                          {gem.sourceConnectionId}
                        </span>
                      </div>
                      <div className="grid grid-cols-[130px_1fr] items-center gap-2">
                        <span className="text-muted-foreground font-medium">Entity Type</span>
                        <span className="font-mono text-foreground font-semibold">
                          {domainLabel || 'ENTITY'}
                        </span>
                      </div>
                      <div className="grid grid-cols-[130px_1fr] items-center gap-2">
                        <span className="text-muted-foreground font-medium">Entity ID</span>
                        <div>
                          <CopyableIdPill value={gem.sourceEntityId} />
                        </div>
                      </div>
                      {gem.naturalKey ? (
                        <div className="grid grid-cols-[130px_1fr] items-center gap-2">
                          <span className="text-muted-foreground font-medium">Natural Key</span>
                          <span className="font-mono text-foreground font-semibold truncate">
                            {gem.naturalKey}
                          </span>
                        </div>
                      ) : null}
                    </div>
                  </div>

                  <div className="p-4 space-y-3 bg-muted/10">
                    <div className="flex items-center justify-between pb-2 border-b border-border/60">
                      <span className="text-xs font-bold text-foreground uppercase tracking-wide">
                        Destination Entity Details
                      </span>
                      <StatusBadge label={matchStatus} tone={mapGemMatchStatusTone(matchStatus)} />
                    </div>
                    <div className="space-y-2.5 text-xs">
                      <div className="grid grid-cols-[130px_1fr] items-center gap-2">
                        <span className="text-muted-foreground font-medium">System</span>
                        <span className="font-mono text-foreground font-semibold truncate">
                          {gem.destConnectionId || 'Target System'}
                        </span>
                      </div>
                      <div className="grid grid-cols-[130px_1fr] items-center gap-2">
                        <span className="text-muted-foreground font-medium">Entity Type</span>
                        <span className="font-mono text-foreground font-semibold">
                          {domainLabel || 'ENTITY'}
                        </span>
                      </div>
                      <div className="grid grid-cols-[130px_1fr] items-center gap-2">
                        <span className="text-muted-foreground font-medium">Entity ID</span>
                        <div>
                          {gem.destEntityId ? (
                            <CopyableIdPill value={gem.destEntityId} />
                          ) : (
                            <span className="text-[var(--status-warning-fg)] font-medium font-sans">
                              Pending Resolution
                            </span>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="p-3 text-xs text-muted-foreground rounded-lg border border-dashed border-border/80">
          Source identifier{' '}
          <strong className="font-mono text-foreground">{fallbackSourceId}</strong> serves as direct
          authoritative canonical key across pipeline stages.
        </div>
      )}
    </div>
  );
}
