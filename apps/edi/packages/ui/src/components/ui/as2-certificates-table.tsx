import { useClipboardCopy } from '@soopa/ui';
import { Badge } from '@soopa/ui/components/ui/badge';
import { Button } from '@soopa/ui/components/ui/button';
import { DataTable, DataTableColumnHeader } from '@soopa/ui/components/ui/data-table';
import type { ColumnDef } from '@tanstack/react-table';
import {
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  KeyRound,
  Loader2,
  Trash2,
} from 'lucide-react';
import type React from 'react';
import { useMemo } from 'react';
import { useToast } from '../../hooks/use-toast';
import {
  downloadPemCertificate,
  evaluateCertificateExpiry,
  formatCertificateDate,
} from '../../utils/certificate';

export interface As2CertificateTableRow {
  readonly id: string;
  readonly role: 'Active' | 'Rollover';
  readonly usage?: string;
  readonly subjectCn: string;
  readonly notBefore: string | null | undefined;
  readonly notAfter: string | null | undefined;
  readonly serialNumber: string | null | undefined;
  readonly sha256Fingerprint: string | null | undefined;
  readonly pem: string | null;
  readonly downloadFilename: string;
  readonly canRetire?: boolean;
}

export function CertHealthBadge({ notAfter }: { readonly notAfter: string | null | undefined }) {
  const info = evaluateCertificateExpiry(notAfter);
  const styleMap = {
    healthy:
      'border-[var(--status-healthy-border)] bg-[var(--status-healthy-bg)] text-[var(--status-healthy-fg)]',
    warning:
      'border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[var(--status-warning-fg)]',
    critical:
      'border-[var(--status-critical-border)] bg-[var(--status-critical-bg)] text-[var(--status-critical-fg)]',
    unknown: 'border-border bg-muted text-muted-foreground',
  } as const;

  const dotMap = {
    healthy: 'bg-[var(--status-healthy-fg)]',
    warning: 'bg-[var(--status-warning-fg)]',
    critical: 'bg-[var(--status-critical-fg)]',
    unknown: 'bg-muted-foreground',
  } as const;

  return (
    <Badge
      variant="outline"
      className={`gap-1.5 text-[11px] font-medium tabular-nums ${styleMap[info.severity]}`}
    >
      <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${dotMap[info.severity]}`} />
      {info.label}
    </Badge>
  );
}

function CopyValueButton({
  label,
  value,
  ariaLabel,
  onCopied,
  children,
}: {
  readonly label: string;
  readonly value: string;
  readonly ariaLabel?: string;
  readonly onCopied?: (announcement: string) => void;
  readonly children?: (copied: boolean) => React.ReactNode;
}) {
  const { toast } = useToast();
  const { copied, copyText } = useClipboardCopy(1_800);

  const handleCopy = async () => {
    const ok = await copyText(value);
    if (ok) {
      onCopied?.(`${label} copied to clipboard`);
      toast({ title: `${label} copied`, variant: 'success' });
    } else {
      toast({ title: 'Failed to copy to clipboard', variant: 'destructive' });
    }
  };

  if (children) {
    return (
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="h-7 text-xs"
        aria-label={ariaLabel}
        onClick={() => void handleCopy()}
      >
        {children(copied)}
      </Button>
    );
  }

  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      className="h-7 w-7 shrink-0 text-muted-foreground hover:text-foreground"
      aria-label={ariaLabel ?? `Copy ${label}`}
      onClick={() => void handleCopy()}
    >
      {copied ? (
        <Check aria-hidden="true" className="h-3.5 w-3.5 text-[var(--status-healthy-fg)]" />
      ) : (
        <Copy aria-hidden="true" className="h-3.5 w-3.5" />
      )}
    </Button>
  );
}

function CertificateExpandedDetails({
  row,
  onCopied,
}: {
  readonly row: As2CertificateTableRow;
  readonly onCopied?: (announcement: string) => void;
}) {
  return (
    <div className="bg-muted/20 @container">
      <dl className="divide-y divide-border/70">
        {row.usage ? (
          <div className="grid grid-cols-1 gap-2 px-6 py-3.5 @lg:grid-cols-12 @lg:items-center">
            <dt className="text-xs font-medium text-muted-foreground @lg:col-span-3">Usage</dt>
            <dd className="text-xs font-medium text-foreground @lg:col-span-9">{row.usage}</dd>
          </div>
        ) : null}

        <div className="grid grid-cols-1 gap-2 px-6 py-3.5 @lg:grid-cols-12 @lg:items-center">
          <dt className="text-xs font-medium text-muted-foreground @lg:col-span-3">Subject CN</dt>
          <dd className="min-w-0 truncate font-mono text-xs text-foreground @lg:col-span-9">
            {row.subjectCn}
          </dd>
        </div>

        <div className="grid grid-cols-1 gap-2 px-6 py-3.5 @lg:grid-cols-12 @lg:items-center">
          <dt className="text-xs font-medium text-muted-foreground @lg:col-span-3">Validity</dt>
          <dd className="flex flex-wrap items-center gap-2.5 font-mono text-xs tabular-nums text-foreground @lg:col-span-9">
            <span>
              {formatCertificateDate(row.notBefore)} — {formatCertificateDate(row.notAfter)}
            </span>
            <CertHealthBadge notAfter={row.notAfter} />
          </dd>
        </div>

        <div className="grid grid-cols-1 gap-2 px-6 py-3.5 @lg:grid-cols-12 @lg:items-center">
          <dt className="text-xs font-medium text-muted-foreground @lg:col-span-3">Serial</dt>
          <dd className="flex min-w-0 items-center justify-between gap-3 @lg:col-span-9">
            <code className="truncate font-mono text-xs text-foreground select-all">
              {row.serialNumber ?? '—'}
            </code>
            {row.serialNumber ? (
              <CopyValueButton
                label="Certificate serial number"
                value={row.serialNumber}
                ariaLabel={`Copy ${row.role} certificate serial number`}
                onCopied={onCopied}
              />
            ) : null}
          </dd>
        </div>

        <div className="grid grid-cols-1 gap-2 px-6 py-3.5 @lg:grid-cols-12 @lg:items-center">
          <dt className="text-xs font-medium text-muted-foreground @lg:col-span-3">SHA-256</dt>
          <dd className="flex min-w-0 items-center justify-between gap-3 @lg:col-span-9">
            <code className="break-all font-mono text-xs text-foreground select-all">
              {row.sha256Fingerprint ?? '—'}
            </code>
            {row.sha256Fingerprint ? (
              <CopyValueButton
                label="SHA-256 fingerprint"
                value={row.sha256Fingerprint}
                ariaLabel={`Copy ${row.role} SHA-256 certificate fingerprint`}
                onCopied={onCopied}
              />
            ) : null}
          </dd>
        </div>

        {row.pem ? (
          <div className="grid grid-cols-1 gap-2 px-6 py-3.5 @lg:grid-cols-12 @lg:items-center">
            <dt className="text-xs font-medium text-muted-foreground @lg:col-span-3">Public PEM</dt>
            <dd className="flex flex-wrap items-center gap-2 @lg:col-span-9">
              <CopyValueButton
                label={`${row.role} PEM certificate`}
                value={row.pem}
                onCopied={onCopied}
              >
                {(copied) => (
                  <>
                    {copied ? (
                      <Check
                        aria-hidden="true"
                        className="mr-1.5 h-3.5 w-3.5 text-[var(--status-healthy-fg)]"
                      />
                    ) : (
                      <Copy aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
                    )}
                    Copy PEM
                  </>
                )}
              </CopyValueButton>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-7 text-xs"
                onClick={() => downloadPemCertificate(row.pem ?? '', row.downloadFilename)}
              >
                <Download aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
                Download .cer
              </Button>
            </dd>
          </div>
        ) : null}
      </dl>
    </div>
  );
}

export interface As2CertificatesTableProps {
  readonly title?: string;
  readonly rows: readonly As2CertificateTableRow[];
  readonly showUsage?: boolean;
  readonly headerAction?: React.ReactNode;
  readonly emptyTitle?: string;
  readonly emptyDescription?: string;
  readonly emptyAction?: React.ReactNode;
  readonly retirePending?: boolean;
  readonly onRetireRollover?: (row: As2CertificateTableRow) => void;
  readonly onCopied?: (announcement: string) => void;
}

export function As2CertificatesTable({
  title = 'X.509 Certificates',
  rows,
  showUsage = false,
  headerAction,
  emptyTitle = 'No certificates configured',
  emptyDescription,
  emptyAction,
  retirePending = false,
  onRetireRollover,
  onCopied,
}: As2CertificatesTableProps) {
  const columns = useMemo<readonly ColumnDef<As2CertificateTableRow, unknown>[]>(() => {
    const defs: ColumnDef<As2CertificateTableRow, unknown>[] = [
      {
        id: 'expand',
        enableSorting: false,
        header: () => <span className="sr-only">Expand row</span>,
        meta: { headerClassName: 'w-10', cellClassName: 'w-10' },
        cell: ({ row }) => {
          const isExpanded = row.getIsExpanded();
          return (
            <button
              type="button"
              aria-expanded={isExpanded}
              aria-label={`${isExpanded ? 'Collapse' : 'Expand'} ${row.original.role} certificate details`}
              onClick={(e) => {
                e.stopPropagation();
                row.toggleExpanded();
              }}
              className="inline-flex h-6 w-6 items-center justify-center rounded text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {isExpanded ? (
                <ChevronDown aria-hidden="true" className="h-4 w-4" />
              ) : (
                <ChevronRight aria-hidden="true" className="h-4 w-4" />
              )}
            </button>
          );
        },
      },
      {
        id: 'role',
        accessorFn: (item) => (item.role === 'Active' ? 0 : 1),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Status" />,
        meta: { headerClassName: 'w-32' },
        cell: ({ row }) => {
          const isRollover = row.original.role === 'Rollover';
          return (
            <Badge
              variant="outline"
              className={
                isRollover
                  ? 'gap-1.5 border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[11px] font-medium text-[var(--status-warning-fg)]'
                  : 'gap-1.5 border-[var(--status-healthy-border)] bg-[var(--status-healthy-bg)] text-[11px] font-medium text-[var(--status-healthy-fg)]'
              }
            >
              <span
                aria-hidden="true"
                className={`h-1.5 w-1.5 rounded-full ${
                  isRollover ? 'bg-[var(--status-warning-fg)]' : 'bg-[var(--status-healthy-fg)]'
                }`}
              />
              {row.original.role}
            </Badge>
          );
        },
      },
    ];

    if (showUsage) {
      defs.push({
        id: 'usage',
        accessorFn: (item) => (item.usage ?? '').toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Usage" />,
        meta: { headerClassName: 'w-44' },
        cell: ({ row }) => (
          <Badge variant="outline" className="font-mono text-[11px] font-normal text-foreground">
            {row.original.usage ?? '—'}
          </Badge>
        ),
      });
    }

    defs.push(
      {
        id: 'subjectCn',
        accessorFn: (item) => item.subjectCn.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Subject CN" />,
        cell: ({ row }) => (
          <span className="font-mono text-xs font-medium text-foreground">
            {row.original.subjectCn}
          </span>
        ),
      },
      {
        id: 'issued',
        accessorFn: (item) => item.notBefore ?? '',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Issued" />,
        meta: { headerClassName: 'w-36' },
        cell: ({ row }) => (
          <span className="font-mono text-xs tabular-nums text-muted-foreground">
            {formatCertificateDate(row.original.notBefore)}
          </span>
        ),
      },
      {
        id: 'expires',
        accessorFn: (item) => item.notAfter ?? '',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Expires" />,
        meta: { headerClassName: 'w-64' },
        cell: ({ row }) => (
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs tabular-nums text-foreground">
              {formatCertificateDate(row.original.notAfter)}
            </span>
            <CertHealthBadge notAfter={row.original.notAfter} />
          </div>
        ),
      },
      {
        id: 'actions',
        enableSorting: false,
        header: () => <span className="sr-only">Actions</span>,
        meta: {
          headerClassName: 'w-40 text-right',
          cellClassName: 'text-right',
          stopRowClick: true,
        },
        cell: ({ row }) => {
          const item = row.original;
          const showRetire = Boolean(item.canRetire && onRetireRollover);
          return (
            <div className="inline-flex items-center justify-end gap-1">
              {item.pem ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-7 px-2 text-xs text-muted-foreground hover:text-foreground"
                  aria-label={`Download ${item.role} certificate`}
                  onClick={() => downloadPemCertificate(item.pem ?? '', item.downloadFilename)}
                >
                  <Download aria-hidden="true" className="mr-1 h-3.5 w-3.5" />
                  .cer
                </Button>
              ) : null}

              {showRetire && onRetireRollover ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={retirePending}
                  className="h-7 px-2 text-xs text-muted-foreground hover:text-destructive"
                  onClick={() => onRetireRollover(item)}
                >
                  {retirePending ? (
                    <Loader2 aria-hidden="true" className="mr-1 h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Trash2 aria-hidden="true" className="mr-1 h-3.5 w-3.5" />
                  )}
                  Retire
                </Button>
              ) : null}
            </div>
          );
        },
      },
    );

    return defs;
  }, [onRetireRollover, retirePending, showUsage]);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-medium text-foreground">
          {title}
          <span className="ml-2 font-mono text-xs tabular-nums text-muted-foreground">
            {rows.length}
          </span>
        </h2>

        {headerAction ?? null}
      </div>

      <DataTable
        data={rows}
        columns={columns}
        getRowId={(item) => item.id}
        variant="grid"
        maxHeight="none"
        ariaLabel={title}
        emptyIcon={<KeyRound aria-hidden="true" className="h-6 w-6" />}
        emptyTitle={emptyTitle}
        emptyDescription={emptyDescription}
        emptyAction={emptyAction}
        renderExpandedRow={(row) => (
          <CertificateExpandedDetails row={row.original} onCopied={onCopied} />
        )}
      />
    </div>
  );
}
