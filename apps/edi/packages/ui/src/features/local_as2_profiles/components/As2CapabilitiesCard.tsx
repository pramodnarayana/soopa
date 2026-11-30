import { Badge } from '@soopa/ui/components/ui/badge';
import { DataTable } from '@soopa/ui/components/ui/data-table';
import type { ColumnDef } from '@tanstack/react-table';
import { useMemo } from 'react';
import type { As2AlgorithmCapability, As2StationCapabilities } from '../types';

interface AlgorithmPillListProps {
  readonly items: readonly As2AlgorithmCapability[];
}

function AlgorithmPillList({ items }: AlgorithmPillListProps) {
  return (
    <ul className="flex flex-wrap items-center gap-1.5" role="list">
      {items.map((item) => (
        <li key={item.code}>
          {item.recommended ? (
            <Badge
              variant="secondary"
              className="gap-1.5 border border-foreground/15 bg-foreground/[0.05] font-mono text-[11px] font-medium text-foreground"
            >
              <span
                aria-hidden="true"
                className="h-1.5 w-1.5 rounded-full bg-[var(--status-healthy-fg,hsl(142_71%_35%))]"
              />
              <span>{item.label}</span>
              <span className="sr-only">(Recommended)</span>
            </Badge>
          ) : item.legacy ? (
            <Badge
              variant="outline"
              className="border-dashed border-border bg-transparent font-mono text-[11px] font-normal text-muted-foreground"
            >
              <span>{item.label}</span>
              <span className="sr-only">(Compatibility)</span>
            </Badge>
          ) : (
            <Badge
              variant="outline"
              className="border-border bg-background font-mono text-[11px] font-normal text-foreground"
            >
              {item.label}
            </Badge>
          )}
        </li>
      ))}
    </ul>
  );
}

type CapabilityRow =
  | { readonly id: string; readonly name: string; readonly kind: 'text'; readonly text: string }
  | {
      readonly id: string;
      readonly name: string;
      readonly kind: 'algorithms';
      readonly items: readonly As2AlgorithmCapability[];
    }
  | {
      readonly id: string;
      readonly name: string;
      readonly kind: 'codes';
      readonly codes: readonly string[];
    };

export interface As2CapabilitiesCardProps {
  readonly capabilities: As2StationCapabilities;
}

export function As2CapabilitiesCard({ capabilities }: As2CapabilitiesCardProps) {
  const rows = useMemo<readonly CapabilityRow[]>(
    () => [
      { id: 'protocol', name: 'Protocol', kind: 'text', text: capabilities.protocol_version },
      { id: 'envelope', name: 'Envelope', kind: 'text', text: capabilities.message_format },
      { id: 'compression', name: 'Compression', kind: 'text', text: capabilities.compression },
      {
        id: 'transport',
        name: 'Transport',
        kind: 'text',
        text: capabilities.transport_protocols.join(' · '),
      },
      {
        id: 'encryption',
        name: 'Encryption',
        kind: 'algorithms',
        items: capabilities.encryption_algorithms,
      },
      {
        id: 'signatures',
        name: 'Signatures',
        kind: 'algorithms',
        items: capabilities.signature_algorithms,
      },
      {
        id: 'mdn_modes',
        name: 'MDN Modes',
        kind: 'algorithms',
        items: capabilities.mdn_modes,
      },
      {
        id: 'mdn_signing',
        name: 'MDN Signing',
        kind: 'algorithms',
        items: capabilities.mdn_signing_algorithms,
      },
      {
        id: 'mic',
        name: 'MIC',
        kind: 'codes',
        codes: capabilities.mic_algorithms,
      },
    ],
    [capabilities],
  );

  const columns = useMemo<readonly ColumnDef<CapabilityRow, unknown>[]>(
    () => [
      {
        id: 'name',
        enableSorting: false,
        header: 'Capability',
        meta: { headerClassName: 'w-56' },
        cell: ({ row }) => (
          <span className="text-xs font-medium text-muted-foreground">{row.original.name}</span>
        ),
      },
      {
        id: 'supported',
        enableSorting: false,
        header: 'Supported Values',
        cell: ({ row }) => {
          const item = row.original;
          if (item.kind === 'text') {
            return <span className="font-mono text-xs text-foreground">{item.text}</span>;
          }
          if (item.kind === 'algorithms') {
            return <AlgorithmPillList items={item.items} />;
          }
          return (
            <ul className="flex flex-wrap items-center gap-1.5" role="list">
              {item.codes.map((alg) => (
                <li key={alg}>
                  <code className="inline-flex items-center rounded border border-border bg-muted/40 px-2 py-0.5 font-mono text-[11px] text-foreground">
                    {alg}
                  </code>
                </li>
              ))}
            </ul>
          );
        },
      },
    ],
    [],
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-medium text-foreground">
          AS2 Capabilities
          <span className="ml-2 font-mono text-xs tabular-nums text-muted-foreground">
            {rows.length}
          </span>
        </h2>

        <div className="flex items-center gap-4 text-[11px] text-muted-foreground">
          <span className="inline-flex items-center gap-1.5">
            <span
              aria-hidden="true"
              className="h-1.5 w-1.5 rounded-full bg-[var(--status-healthy-fg,hsl(142_71%_35%))]"
            />
            Recommended
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span
              aria-hidden="true"
              className="h-2 w-2 rounded-xs border border-dashed border-muted-foreground/60"
            />
            Compatibility
          </span>
        </div>
      </div>

      <DataTable
        data={rows}
        columns={columns}
        getRowId={(row) => row.id}
        variant="grid"
        maxHeight="none"
        ariaLabel="AS2 capabilities"
        emptyTitle="No AS2 capabilities available"
      />
    </div>
  );
}
