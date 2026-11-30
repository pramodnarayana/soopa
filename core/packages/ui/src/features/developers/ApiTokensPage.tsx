import type { ColumnDef } from '@tanstack/react-table';
import { ChevronRight, Copy, KeyRound, MoreHorizontal, Pencil, Plus, Trash2 } from 'lucide-react';
import { useMemo, useState } from 'react';
import { toast } from 'sonner';
import { useClipboardCopy } from '../../components/observability/use-clipboard-copy';
import { Badge } from '../../components/ui/badge';
import { Button } from '../../components/ui/button';
import { CopyableCodeCell } from '../../components/ui/copyable-code-cell';
import { DataTable, DataTableColumnHeader } from '../../components/ui/data-table';
import { DataTableFacetedFilter } from '../../components/ui/data-table-faceted-filter';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '../../components/ui/dropdown-menu';
import { PageHeader } from '../../components/ui/page-header';
import { StatusSwitchCell } from '../../components/ui/status-switch-cell';
import type { ApiTokenHookConfig } from './api/apiTokenHooks';
import { useApiTokensQuery, useUpdateApiTokenMutation } from './api/apiTokenHooks';
import {
  buildApiTokenStatusOptions,
  filterApiTokens,
  formatApiTokenSummary,
  formatRelativeUtc,
} from './apiTokenFilters';
import {
  CreateApiTokenView,
  DeleteTokenDialog,
  EditApiTokenView,
  TokenCredentialsView,
} from './components/ApiTokenFormViews';
import type { ApiToken, ApiTokenCreated } from './types';

export type ApiTokensPageProps = ApiTokenHookConfig;

type ApiTokenView =
  | { readonly kind: 'list' }
  | { readonly kind: 'create' }
  | { readonly kind: 'created'; readonly token: ApiTokenCreated }
  | { readonly kind: 'edit'; readonly tokenId: string };

function TokenStatusSwitch({
  config,
  token,
}: {
  readonly config: ApiTokenHookConfig;
  readonly token: ApiToken;
}) {
  const updateMutation = useUpdateApiTokenMutation(config);

  const handleToggle = (nextActive: boolean) => {
    updateMutation.mutate(
      { id: token.id, data: { active: nextActive } },
      {
        onSuccess: (result) => {
          if (!result.ok) {
            toast.error(`Failed to update "${token.name}": ${result.error.message}`);
          }
        },
        onError: () => {
          toast.error(`Failed to update "${token.name}"`);
        },
      },
    );
  };

  return (
    <StatusSwitchCell
      checked={token.active}
      disabled={updateMutation.isPending}
      label={`Toggle active status for ${token.name}`}
      onToggle={handleToggle}
    />
  );
}

/**
 * Platform-level API Tokens management page.
 *
 * Accepts explicit (baseUrl, tenantId, token) as props — usable by any app
 * in the monorepo (UCP Dashboard, EDI, IP, etc.) without needing an app-specific provider.
 */
export function ApiTokensPage({
  baseUrl,
  tenantId,
  token,
  httpClient,
  logger,
}: ApiTokensPageProps) {
  const config = useMemo<ApiTokenHookConfig>(
    () => ({ baseUrl, tenantId, token, httpClient, logger }),
    [baseUrl, httpClient, logger, tenantId, token],
  );
  const { data: rawTokens, isLoading, error, refetch } = useApiTokensQuery(config);
  const tokens = useMemo(() => rawTokens ?? [], [rawTokens]);

  const [view, setView] = useState<ApiTokenView>({ kind: 'list' });
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<Set<string>>(() => new Set());
  const [deleteTarget, setDeleteTarget] = useState<ApiToken | null>(null);

  const { copyText } = useClipboardCopy(1_800);

  const statusOptions = useMemo(() => buildApiTokenStatusOptions(tokens), [tokens]);
  const filteredTokens = useMemo(
    () => filterApiTokens(tokens, { searchQuery, statusFilter }),
    [tokens, searchQuery, statusFilter],
  );
  const summary = useMemo(() => formatApiTokenSummary(tokens), [tokens]);

  const activeEditToken = useMemo(
    () => (view.kind === 'edit' ? (tokens.find((t) => t.id === view.tokenId) ?? null) : null),
    [view, tokens],
  );

  const hasActiveFilters = statusFilter.size > 0 || searchQuery.trim().length > 0;
  const controlsDisabled = isLoading || Boolean(error);

  const clearFilters = () => {
    setStatusFilter(new Set());
    setSearchQuery('');
  };

  const columns = useMemo<readonly ColumnDef<ApiToken, unknown>[]>(
    () => [
      {
        id: 'name',
        accessorFn: (t) => t.name.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Name" />,
        cell: ({ row }) => (
          <p className="truncate font-medium text-foreground" title={row.original.name}>
            {row.original.name}
          </p>
        ),
      },
      {
        id: 'client_id',
        accessorFn: (t) => t.client_id.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Client ID" />,
        cell: ({ row }) => <CopyableCodeCell value={row.original.client_id} label="Client ID" />,
      },
      {
        id: 'scopes',
        enableSorting: false,
        header: 'Scopes',
        cell: ({ row }) => {
          const scopes = row.original.scopes ?? [];
          if (scopes.length === 0) {
            return (
              <Badge
                variant="outline"
                title="Tokens without capability scopes fail closed with HTTP 403. Edit this token to assign least-privilege scopes."
                className="border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] font-mono text-[10px] font-medium text-[var(--status-warning-fg)]"
              >
                No scopes (blocked)
              </Badge>
            );
          }
          const visible = scopes.slice(0, 2);
          const overflow = scopes.length - visible.length;
          return (
            <div className="flex flex-wrap items-center gap-1" title={scopes.join(', ')}>
              {visible.map((scope) => (
                <Badge key={scope} variant="outline" className="font-mono text-[10px] font-normal">
                  {scope}
                </Badge>
              ))}
              {overflow > 0 ? (
                <Badge variant="secondary" className="font-mono text-[10px] font-normal">
                  +{overflow}
                </Badge>
              ) : null}
            </div>
          );
        },
      },
      {
        id: 'status',
        accessorFn: (t) => (t.active ? 0 : 1),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Status" />,
        meta: { headerClassName: 'w-36', stopRowClick: true },
        cell: ({ row }) => <TokenStatusSwitch config={config} token={row.original} />,
      },
      {
        id: 'created_at',
        accessorFn: (t) => t.created_at,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Created" />,
        meta: { headerClassName: 'w-40' },
        cell: ({ row }) => {
          const formatted = formatRelativeUtc(row.original.created_at);
          return (
            <span className="text-xs text-muted-foreground tabular-nums" title={formatted.exactUtc}>
              {formatted.label}
            </span>
          );
        },
      },
      {
        id: 'last_used_at',
        accessorFn: (t) => t.last_used_at ?? '',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Last Used" />,
        meta: { headerClassName: 'w-40' },
        cell: ({ row }) => {
          const formatted = formatRelativeUtc(row.original.last_used_at);
          return (
            <span className="text-xs text-muted-foreground tabular-nums" title={formatted.exactUtc}>
              {formatted.label}
            </span>
          );
        },
      },
      {
        id: 'actions',
        enableSorting: false,
        header: () => <span className="sr-only">Actions</span>,
        meta: {
          headerClassName: 'w-20 text-right',
          cellClassName: 'text-right',
          stopRowClick: true,
        },
        cell: ({ row }) => {
          const apiToken = row.original;
          return (
            <div className="flex items-center justify-end gap-1">
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={`Actions for ${apiToken.name}`}
                    className="h-7 w-7 text-muted-foreground hover:text-foreground"
                  >
                    <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-44">
                  <DropdownMenuItem
                    onSelect={() => setView({ kind: 'edit', tokenId: apiToken.id })}
                  >
                    <Pencil aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Edit Token
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    onSelect={() => {
                      void copyText(apiToken.client_id).then((ok) => {
                        if (ok) toast.success('Client ID copied');
                        else toast.error('Failed to copy Client ID');
                      });
                    }}
                  >
                    <Copy aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Copy Client ID
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    className="text-destructive focus:text-destructive"
                    onSelect={() => setDeleteTarget(apiToken)}
                  >
                    <Trash2 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Delete Token
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              <ChevronRight
                aria-hidden="true"
                className="h-4 w-4 text-muted-foreground/40 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-foreground"
              />
            </div>
          );
        },
      },
    ],
    [config, copyText],
  );

  if (view.kind === 'create') {
    return (
      <CreateApiTokenView
        config={config}
        onBack={() => setView({ kind: 'list' })}
        onCreated={(created) => setView({ kind: 'created', token: created })}
      />
    );
  }

  if (view.kind === 'created') {
    return <TokenCredentialsView token={view.token} onDone={() => setView({ kind: 'list' })} />;
  }

  if (view.kind === 'edit') {
    if (!activeEditToken) {
      return (
        <div className="flex flex-col gap-5 pb-10">
          <PageHeader
            title="API Token"
            backButton={{ label: 'API Tokens', onClick: () => setView({ kind: 'list' }) }}
          />
          <div className="space-y-3 rounded-lg border border-border bg-card p-8 text-center">
            <p className="text-sm font-medium text-foreground">API token not found</p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setView({ kind: 'list' })}
            >
              Back to API Tokens
            </Button>
          </div>
        </div>
      );
    }
    return (
      <EditApiTokenView
        key={activeEditToken.id}
        config={config}
        token={activeEditToken}
        onBack={() => setView({ kind: 'list' })}
      />
    );
  }

  return (
    <div className="flex flex-col gap-5 pb-10">
      <PageHeader
        title="API Tokens"
        description={summary ?? 'Manage programmatic credentials for authenticating API requests.'}
        actions={
          <Button
            id="generate-token-btn"
            type="button"
            size="sm"
            disabled={controlsDisabled}
            onClick={() => setView({ kind: 'create' })}
          >
            <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Generate Token
          </Button>
        }
      />

      <DataTable
        data={filteredTokens}
        columns={columns}
        getRowId={(t) => t.id}
        ariaLabel="API tokens"
        variant="grid"
        initialSorting={[{ id: 'created_at', desc: true }]}
        filterResetKey={`${searchQuery}|${[...statusFilter].sort().join(',')}`}
        isLoading={isLoading}
        errorMessage={error ? `Failed to load API tokens: ${error.message}` : null}
        onRetry={() => void refetch()}
        totalUnfilteredCount={tokens.length}
        searchValue={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder="Search by token name, client ID, or scope…"
        searchAriaLabel="Search API tokens"
        filterSlot={
          <DataTableFacetedFilter
            title="Status"
            options={statusOptions}
            selectedValues={statusFilter}
            onChange={setStatusFilter}
            disabled={controlsDisabled}
          />
        }
        hasActiveFilters={hasActiveFilters}
        onClearFilters={clearFilters}
        emptyIcon={<KeyRound aria-hidden="true" className="h-6 w-6" />}
        emptyTitle="No API tokens"
        emptyDescription="Generate a programmatic API token to authenticate automated requests against the platform API."
        emptyAction={
          <Button type="button" size="sm" onClick={() => setView({ kind: 'create' })}>
            <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Generate Token
          </Button>
        }
        noMatchesTitle="No matching API tokens"
        onRowClick={(apiToken) => setView({ kind: 'edit', tokenId: apiToken.id })}
        getRowClassName={(apiToken) => (!apiToken.active ? 'opacity-75' : undefined)}
      />

      {deleteTarget ? (
        <DeleteTokenDialog
          key={deleteTarget.id}
          config={config}
          token={deleteTarget}
          onClose={() => setDeleteTarget(null)}
        />
      ) : null}
    </div>
  );
}
