import { useClipboardCopy } from '@soopa/ui';
import { Badge } from '@soopa/ui/components/ui/badge';
import { Button } from '@soopa/ui/components/ui/button';
import { ConfirmActionDialog } from '@soopa/ui/components/ui/confirm-action-dialog';
import { DataTable, DataTableColumnHeader } from '@soopa/ui/components/ui/data-table';
import {
  DataTableFacetedFilter,
  type FacetedFilterOption,
  matchesFacet,
} from '@soopa/ui/components/ui/data-table-faceted-filter';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@soopa/ui/components/ui/dropdown-menu';
import { StatusSwitchCell } from '@soopa/ui/components/ui/status-switch-cell';
import type { ColumnDef } from '@tanstack/react-table';
import {
  Activity,
  Cable,
  Check,
  CheckCircle2,
  Copy,
  Edit3,
  Loader2,
  MoreHorizontal,
  Plus,
  RefreshCw,
  Server,
  Shield,
  Trash2,
  XCircle,
} from 'lucide-react';
import { useCallback, useMemo, useState } from 'react';
import { useToast } from '../../../hooks/use-toast';
import { useLocalAs2ProfilesQuery } from '../../local_as2_profiles/api/localAs2ProfileHooks';
import { evaluateCertificateExpiry } from '../../local_as2_profiles/types';
import {
  useDeleteAs2ConnectionMutation,
  useDeleteSftpConnectionMutation,
  useTestAs2ConnectionMutation,
  useTestSftpConnectionMutation,
  useTradingPartnersQuery,
  useUpdateAs2ConnectionMutation,
  useUpdateSftpConnectionMutation,
} from '../api/tradingPartnerHooks';
import type {
  As2Connection,
  SftpConnection,
  TestAs2ConnectionResponse,
  TestSftpConnectionResponse,
} from '../types';
import { buildUnifiedConnectionRows, type UnifiedConnectionRow } from '../utils/tableHelpers';
import { TestAs2ConnectionSheet } from './TestAs2ConnectionSheet';

export function ConnectionCertBadge({
  notAfter,
  hasCert,
}: {
  readonly notAfter: string | null | undefined;
  readonly hasCert: boolean;
}) {
  if (!hasCert) {
    return (
      <Badge
        variant="outline"
        className="gap-1.5 border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[11px] font-medium text-[var(--status-warning-fg)]"
      >
        <span
          aria-hidden="true"
          className="h-1.5 w-1.5 rounded-full bg-[var(--status-warning-fg)]"
        />
        No Cert
      </Badge>
    );
  }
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

function CopyAs2IdButton({ value }: { readonly value: string }) {
  const { toast } = useToast();
  const { copied, copyText } = useClipboardCopy(2_000);

  const handleCopy = async () => {
    const ok = await copyText(value);
    toast(
      ok
        ? { title: 'AS2 ID copied', variant: 'success' }
        : { title: 'Copy failed', variant: 'destructive' },
    );
  };

  return (
    <button
      type="button"
      aria-label={`Copy AS2 ID ${value}`}
      onClick={() => void handleCopy()}
      className="text-muted-foreground hover:text-foreground"
    >
      {copied ? (
        <Check aria-hidden="true" className="h-3 w-3 text-[var(--status-healthy-fg)]" />
      ) : (
        <Copy aria-hidden="true" className="h-3 w-3" />
      )}
    </button>
  );
}

function As2ConnectionStatusSwitch({ conn }: { readonly conn: As2Connection }) {
  const { toast } = useToast();
  const updateAs2 = useUpdateAs2ConnectionMutation();

  return (
    <StatusSwitchCell
      checked={conn.active}
      disabled={updateAs2.isPending}
      label={`Toggle status for ${conn.name}`}
      onToggle={(nextActive) => {
        updateAs2.mutate(
          { connectionId: conn.id, payload: { active: nextActive } },
          {
            onSuccess: () => {
              toast({
                title: nextActive ? `${conn.name} activated` : `${conn.name} deactivated`,
                variant: 'success',
              });
            },
            onError: (err) => {
              toast({
                title: 'Update failed',
                description: err instanceof Error ? err.message : String(err),
                variant: 'destructive',
              });
            },
          },
        );
      }}
    />
  );
}

function SftpConnectionStatusSwitch({ conn }: { readonly conn: SftpConnection }) {
  const { toast } = useToast();
  const updateSftp = useUpdateSftpConnectionMutation();

  return (
    <StatusSwitchCell
      checked={conn.active}
      disabled={updateSftp.isPending}
      label={`Toggle status for ${conn.name}`}
      onToggle={(nextActive) => {
        updateSftp.mutate(
          { connectionId: conn.id, payload: { active: nextActive } },
          {
            onSuccess: () => {
              toast({
                title: nextActive ? `${conn.name} activated` : `${conn.name} deactivated`,
                variant: 'success',
              });
            },
            onError: (err) => {
              toast({
                title: 'Update failed',
                description: err instanceof Error ? err.message : String(err),
                variant: 'destructive',
              });
            },
          },
        );
      }}
    />
  );
}

export interface ConnectionsPanelProps {
  readonly partnerId: string;
  readonly onAddConnection: (protocol: 'AS2' | 'SFTP') => void;
  readonly onEditConnection?: (connectionId: string) => void;
  readonly onRotateRemoteCert: (connectionId: string) => void;
}

export function ConnectionsPanel({
  partnerId,
  onAddConnection,
  onEditConnection,
  onRotateRemoteCert,
}: ConnectionsPanelProps) {
  const { toast } = useToast();
  const { data: partners = [], isLoading, error, refetch } = useTradingPartnersQuery();
  const { data: localProfiles = [] } = useLocalAs2ProfilesQuery();
  const deleteAs2 = useDeleteAs2ConnectionMutation();
  const testAs2 = useTestAs2ConnectionMutation();
  const deleteSftp = useDeleteSftpConnectionMutation();
  const testSftp = useTestSftpConnectionMutation();

  const partner = useMemo(
    () => partners.find((p) => p.id === partnerId) ?? null,
    [partners, partnerId],
  );

  const [searchQuery, setSearchQuery] = useState('');
  const [protocolFilter, setProtocolFilter] = useState<Set<string>>(() => new Set());
  const [envFilter, setEnvFilter] = useState<Set<string>>(() => new Set());
  const [statusFilter, setStatusFilter] = useState<Set<string>>(() => new Set());
  const [testingIds, setTestingIds] = useState<ReadonlySet<string>>(() => new Set());
  const [as2TestResults, setAs2TestResults] = useState<Record<string, TestAs2ConnectionResponse>>(
    {},
  );
  const [as2TestTarget, setAs2TestTarget] = useState<As2Connection | null>(null);
  const [sftpTestResults, setSftpTestResults] = useState<
    Record<string, TestSftpConnectionResponse>
  >({});

  const as2TestLocalId = useMemo(
    () =>
      as2TestTarget
        ? localProfiles.find((profile) => profile.id === as2TestTarget.local_profile_id)?.as2_id
        : undefined,
    [as2TestTarget, localProfiles],
  );
  const [deleteTarget, setDeleteTarget] = useState<{
    kind: 'AS2' | 'SFTP';
    id: string;
    name: string;
  } | null>(null);

  const allRows = useMemo(
    () =>
      partner ? buildUnifiedConnectionRows(partner.as2_connections, partner.sftp_connections) : [],
    [partner],
  );

  const protocolOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    let as2Count = 0;
    let sftpCount = 0;
    for (const row of allRows) {
      if (row.protocol === 'AS2') as2Count += 1;
      else sftpCount += 1;
    }
    return [
      { value: 'AS2', label: 'AS2', count: as2Count },
      { value: 'SFTP', label: 'SFTP', count: sftpCount },
    ];
  }, [allRows]);

  const envOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    let prodCount = 0;
    let testCount = 0;
    for (const row of allRows) {
      if (row.environment === 'PROD') prodCount += 1;
      else testCount += 1;
    }
    return [
      { value: 'PROD', label: 'PROD', count: prodCount },
      { value: 'TEST', label: 'TEST', count: testCount },
    ];
  }, [allRows]);

  const statusOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    let activeCount = 0;
    let inactiveCount = 0;
    for (const row of allRows) {
      if (row.active) activeCount += 1;
      else inactiveCount += 1;
    }
    return [
      { value: 'ACTIVE', label: 'Active', count: activeCount },
      { value: 'INACTIVE', label: 'Inactive', count: inactiveCount },
    ];
  }, [allRows]);

  const filteredRows = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return allRows.filter((row) => {
      if (!matchesFacet(protocolFilter, row.protocol)) return false;
      if (!matchesFacet(envFilter, row.environment)) return false;
      if (!matchesFacet(statusFilter, row.active ? 'ACTIVE' : 'INACTIVE')) return false;
      if (!q) return true;
      return row.searchText.includes(q);
    });
  }, [allRows, envFilter, protocolFilter, searchQuery, statusFilter]);

  const hasActiveFilters =
    protocolFilter.size > 0 ||
    envFilter.size > 0 ||
    statusFilter.size > 0 ||
    searchQuery.trim().length > 0;

  const handleTestAs2 = useCallback(
    async (connectionId: string, customPayload?: string): Promise<TestAs2ConnectionResponse> => {
      setTestingIds((prev) => {
        const next = new Set(prev);
        next.add(connectionId);
        return next;
      });
      try {
        const res = await testAs2.mutateAsync({ connectionId, customPayload });
        setAs2TestResults((prev) => ({ ...prev, [connectionId]: res }));
        return res;
      } finally {
        setTestingIds((prev) => {
          const next = new Set(prev);
          next.delete(connectionId);
          return next;
        });
      }
    },
    [testAs2],
  );

  const handleTestSftp = useCallback(
    async (conn: SftpConnection) => {
      setTestingIds((prev) => {
        const next = new Set(prev);
        next.add(conn.id);
        return next;
      });
      try {
        const res = await testSftp.mutateAsync(conn.id);
        setSftpTestResults((prev) => ({ ...prev, [conn.id]: res }));
        toast({
          title: res.success ? 'SFTP connected' : 'SFTP test failed',
          description: res.message ?? res.reason ?? undefined,
          variant: res.success ? 'success' : 'destructive',
        });
      } catch (err) {
        toast({
          title: 'SFTP test failed',
          description: err instanceof Error ? err.message : String(err),
          variant: 'destructive',
        });
      } finally {
        setTestingIds((prev) => {
          const next = new Set(prev);
          next.delete(conn.id);
          return next;
        });
      }
    },
    [testSftp, toast],
  );

  const columns = useMemo<readonly ColumnDef<UnifiedConnectionRow, unknown>[]>(
    () => [
      {
        id: 'name',
        accessorFn: (r) => r.name.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Connection" />,
        cell: ({ row }) => <span className="font-medium text-foreground">{row.original.name}</span>,
      },
      {
        id: 'protocol',
        accessorFn: (r) => `${r.protocol}:${r.environment}`,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Protocol" />,
        cell: ({ row }) => (
          <Badge variant="outline" className="font-mono text-[11px] font-normal">
            {row.original.protocol} · {row.original.environment}
          </Badge>
        ),
      },
      {
        id: 'endpoint',
        enableSorting: false,
        header: 'Endpoint',
        meta: { stopRowClick: true },
        cell: ({ row }) => {
          const item = row.original;
          if (item.kind === 'AS2') {
            const conn = item.connection;
            return (
              <div className="space-y-0.5 font-mono text-xs">
                <div className="flex items-center gap-1.5 text-foreground">
                  <span>{conn.remote_as2_id}</span>
                  <CopyAs2IdButton value={conn.remote_as2_id} />
                </div>
                <div
                  title={conn.remote_url}
                  className="max-w-xs truncate text-[11px] text-muted-foreground"
                >
                  {conn.remote_url}
                </div>
              </div>
            );
          }

          const conn = item.connection;
          return (
            <div className="font-mono text-xs text-foreground">
              <div>
                {conn.username}@{conn.host}:{conn.port}
              </div>
              {conn.inbound_remote_path || conn.outbound_remote_path ? (
                <div className="text-[11px] text-muted-foreground">
                  {conn.inbound_remote_path ? `in:${conn.inbound_remote_path}` : ''}
                  {conn.inbound_remote_path && conn.outbound_remote_path ? ' · ' : ''}
                  {conn.outbound_remote_path ? `out:${conn.outbound_remote_path}` : ''}
                </div>
              ) : null}
            </div>
          );
        },
      },
      {
        id: 'security',
        accessorFn: (r) => r.certSortRank,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Security" />,
        cell: ({ row }) => {
          const item = row.original;
          if (item.kind === 'AS2') {
            const conn = item.connection;
            return (
              <div className="flex flex-wrap items-center gap-1.5">
                <ConnectionCertBadge
                  hasCert={conn.has_remote_signing_cert}
                  notAfter={conn.signing_cert_not_after}
                />
                <span className="font-mono text-[11px] text-muted-foreground">
                  {conn.encryption_algorithm} · {conn.signature_algorithm}
                </span>
              </div>
            );
          }
          const conn = item.connection;
          return (
            <span className="font-mono text-xs text-muted-foreground">
              {conn.has_private_key && conn.has_password
                ? 'Key + Password'
                : conn.has_private_key
                  ? 'SSH Key'
                  : conn.has_password
                    ? 'Password'
                    : 'None'}
            </span>
          );
        },
      },
      {
        id: 'status',
        accessorFn: (r) => (r.active ? 0 : 1),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Status" />,
        meta: { headerClassName: 'w-36', stopRowClick: true },
        cell: ({ row }) => {
          const item = row.original;
          return item.kind === 'AS2' ? (
            <As2ConnectionStatusSwitch conn={item.connection} />
          ) : (
            <SftpConnectionStatusSwitch conn={item.connection} />
          );
        },
      },
      {
        id: 'actions',
        enableSorting: false,
        header: () => <span className="sr-only">Actions</span>,
        meta: {
          headerClassName: 'w-28 text-right',
          cellClassName: 'text-right',
          stopRowClick: true,
        },
        cell: ({ row }) => {
          const item = row.original;
          const isTesting = testingIds.has(item.id);
          return (
            <div className="flex items-center justify-end gap-1">
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-7 px-2.5 text-xs"
                disabled={isTesting}
                onClick={() => {
                  if (item.kind === 'AS2') {
                    setAs2TestTarget(item.connection);
                  } else {
                    void handleTestSftp(item.connection);
                  }
                }}
              >
                {isTesting ? (
                  <Loader2 aria-hidden="true" className="h-3 w-3 animate-spin" />
                ) : (
                  <Activity aria-hidden="true" className="mr-1 h-3 w-3" />
                )}
                Test
              </Button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={`Actions for ${item.name}`}
                    className="h-7 w-7 text-muted-foreground hover:text-foreground"
                  >
                    <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-44">
                  {onEditConnection ? (
                    <DropdownMenuItem onSelect={() => onEditConnection(item.id)}>
                      <Edit3 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                      Edit
                    </DropdownMenuItem>
                  ) : null}
                  {item.kind === 'AS2' ? (
                    <DropdownMenuItem onSelect={() => onRotateRemoteCert(item.id)}>
                      <RefreshCw aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                      Rotate Certificate
                    </DropdownMenuItem>
                  ) : null}
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    className="text-destructive focus:text-destructive"
                    disabled={deleteAs2.isPending || deleteSftp.isPending}
                    onSelect={() =>
                      setDeleteTarget({ kind: item.kind, id: item.id, name: item.name })
                    }
                  >
                    <Trash2 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Delete
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          );
        },
      },
    ],
    [
      deleteAs2.isPending,
      deleteSftp.isPending,
      handleTestSftp,
      onEditConnection,
      onRotateRemoteCert,
      testingIds,
    ],
  );

  const testBanners: { id: string; name: string; success: boolean; detail: string }[] = partner
    ? partner.sftp_connections.flatMap((c) => {
        const r = sftpTestResults[c.id];
        if (!r) return [];
        return [
          {
            id: c.id,
            name: c.name,
            success: r.success,
            detail: r.success ? (r.message ?? 'Connected') : (r.reason ?? 'Failed'),
          },
        ];
      })
    : [];

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-medium text-foreground">
          Connections
          <span className="ml-2 font-mono text-xs tabular-nums text-muted-foreground">
            {allRows.length}
          </span>
        </h2>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button type="button" size="sm">
              <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              Add Connection
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-44">
            <DropdownMenuItem onSelect={() => onAddConnection('AS2')}>
              <Shield aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
              AS2 Connection
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => onAddConnection('SFTP')}>
              <Server aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
              SFTP Connection
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {testBanners.map((b) => (
        <div
          key={b.id}
          role={b.success ? 'status' : 'alert'}
          className={`flex items-center justify-between gap-2 rounded-md border px-3.5 py-2 text-xs ${
            b.success
              ? 'border-[var(--status-healthy-border)] bg-[var(--status-healthy-bg)] text-[var(--status-healthy-fg)]'
              : 'border-[var(--status-critical-border)] bg-[var(--status-critical-bg)] text-[var(--status-critical-fg)]'
          }`}
        >
          <div className="flex items-center gap-2">
            {b.success ? (
              <CheckCircle2 aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
            ) : (
              <XCircle aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
            )}
            <span className="font-medium">{b.name}:</span>
            <span className="font-mono">{b.detail}</span>
          </div>
        </div>
      ))}

      <DataTable
        data={filteredRows}
        columns={columns}
        getRowId={(r) => r.id}
        ariaLabel="Partner connections"
        filterResetKey={`${searchQuery}|${[...protocolFilter].sort().join(',')}|${[...envFilter].sort().join(',')}|${[...statusFilter].sort().join(',')}`}
        isLoading={isLoading}
        errorMessage={error ? error.message : null}
        onRetry={() => void refetch()}
        totalUnfilteredCount={allRows.length}
        searchValue={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder="Search connection, AS2 ID, host…"
        searchAriaLabel="Search connections"
        filterSlot={
          allRows.length > 0 ? (
            <>
              <DataTableFacetedFilter
                title="Protocol"
                options={protocolOptions}
                selectedValues={protocolFilter}
                onChange={setProtocolFilter}
              />
              <DataTableFacetedFilter
                title="Environment"
                options={envOptions}
                selectedValues={envFilter}
                onChange={setEnvFilter}
              />
              <DataTableFacetedFilter
                title="Status"
                options={statusOptions}
                selectedValues={statusFilter}
                onChange={setStatusFilter}
              />
            </>
          ) : null
        }
        hasActiveFilters={hasActiveFilters}
        onClearFilters={() => {
          setSearchQuery('');
          setProtocolFilter(new Set());
          setEnvFilter(new Set());
          setStatusFilter(new Set());
        }}
        emptyIcon={<Cable aria-hidden="true" className="h-5 w-5" />}
        emptyTitle="No connections"
        emptyAction={
          <div className="flex items-center gap-2">
            <Button type="button" size="sm" onClick={() => onAddConnection('AS2')}>
              <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              AS2
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => onAddConnection('SFTP')}
            >
              <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              SFTP
            </Button>
          </div>
        }
        noMatchesTitle="No matching connections"
        onRowClick={onEditConnection ? (r) => onEditConnection(r.id) : undefined}
        getRowClassName={(r) => (!r.active ? 'opacity-75' : undefined)}
      />

      <TestAs2ConnectionSheet
        connection={as2TestTarget}
        localAs2Id={as2TestLocalId}
        open={as2TestTarget !== null}
        isPending={as2TestTarget !== null && testingIds.has(as2TestTarget.id)}
        initialResult={as2TestTarget ? (as2TestResults[as2TestTarget.id] ?? null) : null}
        onOpenChange={(open) => {
          if (!open) setAs2TestTarget(null);
        }}
        onSendTest={handleTestAs2}
      />

      <ConfirmActionDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        title={`Delete "${deleteTarget?.name ?? ''}"?`}
        description="Unlink from routes before deleting."
        confirmLabel="Delete"
        isPending={deleteAs2.isPending || deleteSftp.isPending}
        onConfirm={() => {
          if (!deleteTarget) return;
          const target = deleteTarget;
          const mutation = target.kind === 'AS2' ? deleteAs2 : deleteSftp;
          mutation.mutate(target.id, {
            onSuccess: () => {
              toast({ title: `Deleted "${target.name}"`, variant: 'success' });
              setDeleteTarget(null);
            },
            onError: (err) => {
              toast({
                title: 'Delete failed',
                description: err instanceof Error ? err.message : String(err),
                variant: 'destructive',
              });
            },
          });
        }}
      />
    </div>
  );
}
