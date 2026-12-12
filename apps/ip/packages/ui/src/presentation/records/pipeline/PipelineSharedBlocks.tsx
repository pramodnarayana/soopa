import { Button, DataTable, useClipboardCopy } from '@soopa/ui';
import type { ColumnDef } from '@tanstack/react-table';
import { AlertCircle, Check, CheckCircle2, Clock, Copy, Lock, Minus } from 'lucide-react';
import React, { useMemo } from 'react';
import { toast } from 'sonner';
import type { JsonRecord } from '../../../domain/enums';
import { stringifyJsonPretty } from '../../shared/status-mapping';

export type PipelineStepState = 'completed' | 'failed' | 'pending' | 'skipped';

interface HeaderEntryRow {
  readonly name: string;
  readonly value: string;
}

const HEADER_COLUMNS: readonly ColumnDef<HeaderEntryRow, unknown>[] = [
  {
    id: 'name',
    header: 'Header',
    cell: ({ row }) => (
      <span className="font-mono text-xs font-medium text-foreground">{row.original.name}</span>
    ),
  },
  {
    id: 'value',
    header: 'Value',
    cell: ({ row }) => (
      <span className="break-all font-mono text-xs text-muted-foreground">
        {row.original.value}
      </span>
    ),
  },
];

function toHeaderRows(headers: JsonRecord | null | undefined): readonly HeaderEntryRow[] {
  if (!headers) return [];
  return Object.entries(headers).map(([name, val]) => ({
    name,
    value: typeof val === 'string' ? val : JSON.stringify(val),
  }));
}

export function StepStateIcon({ state }: { readonly state: PipelineStepState }): React.JSX.Element {
  switch (state) {
    case 'completed':
      return (
        <CheckCircle2
          aria-hidden="true"
          className="h-4 w-4 shrink-0 text-[var(--status-healthy-fg)]"
        />
      );
    case 'failed':
      return <AlertCircle aria-hidden="true" className="h-4 w-4 shrink-0 text-destructive" />;
    case 'pending':
      return (
        <Clock aria-hidden="true" className="h-4 w-4 shrink-0 text-[var(--status-warning-fg)]" />
      );
    case 'skipped':
      return <Minus aria-hidden="true" className="h-4 w-4 shrink-0 text-muted-foreground/50" />;
  }
}

export function PayloadBodyBlock({
  title,
  payload,
  canReadRaw,
  emptyMessage,
}: {
  readonly title: string;
  readonly payload: JsonRecord | null | undefined;
  readonly canReadRaw: boolean;
  readonly emptyMessage: string;
}): React.JSX.Element {
  const { copied, copyText } = useClipboardCopy(1_800);
  const formatted = useMemo(() => (payload ? stringifyJsonPretty(payload) : ''), [payload]);

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-muted-foreground">{title}</span>
        {canReadRaw && payload ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 gap-1 px-2 text-xs text-muted-foreground hover:text-foreground"
            onClick={() => {
              void copyText(formatted).then((ok) => {
                if (ok) toast.success(`${title} copied`);
              });
            }}
          >
            {copied ? (
              <Check aria-hidden="true" className="h-3.5 w-3.5 text-[var(--status-healthy-fg)]" />
            ) : (
              <Copy aria-hidden="true" className="h-3.5 w-3.5" />
            )}
            <span>{copied ? 'Copied' : 'Copy'}</span>
          </Button>
        ) : null}
      </div>

      {!canReadRaw ? (
        <div className="flex items-center gap-2 rounded-md border border-border bg-muted/30 px-3.5 py-3 text-xs text-muted-foreground">
          <Lock aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
          <span>Raw payload inspection requires raw record read access.</span>
        </div>
      ) : !payload ? (
        <p className="text-xs text-muted-foreground">{emptyMessage}</p>
      ) : (
        <pre className="max-h-96 overflow-auto rounded-md border border-border bg-muted/30 p-3.5 font-mono text-xs leading-relaxed text-foreground">
          {formatted}
        </pre>
      )}
    </div>
  );
}

export function HeadersSubsection({
  title,
  headers,
  canReadRaw,
}: {
  readonly title: string;
  readonly headers: JsonRecord | null | undefined;
  readonly canReadRaw: boolean;
}): React.JSX.Element {
  const rows = useMemo(() => (canReadRaw ? toHeaderRows(headers) : []), [canReadRaw, headers]);

  if (!canReadRaw) {
    return (
      <div className="space-y-1.5">
        <span className="block text-xs font-medium text-muted-foreground">{title}</span>
        <div className="flex items-center gap-2 rounded-md border border-border bg-muted/30 px-3.5 py-3 text-xs text-muted-foreground">
          <Lock aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
          <span>Raw header inspection requires raw record read access.</span>
        </div>
      </div>
    );
  }

  if (rows.length === 0) {
    return (
      <div className="space-y-1.5">
        <span className="block text-xs font-medium text-muted-foreground">{title}</span>
        <p className="text-xs text-muted-foreground">No headers recorded.</p>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <span className="block text-xs font-medium text-muted-foreground">{title}</span>
      <DataTable
        variant="grid"
        maxHeight="220px"
        data={rows}
        columns={HEADER_COLUMNS}
        getRowId={(r) => r.name}
        ariaLabel={title}
        emptyTitle="No headers."
        pageSize={25}
      />
    </div>
  );
}
