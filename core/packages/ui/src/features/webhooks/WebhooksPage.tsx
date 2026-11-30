import type { ColumnDef } from '@tanstack/react-table';
import { ChevronRight, Copy, MoreHorizontal, Network, Pencil, Plus, Trash2 } from 'lucide-react';
import { useMemo, useState } from 'react';
import { toast } from 'sonner';
import { useClipboardCopy } from '../../components/observability/use-clipboard-copy';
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
import type { WebhookHookConfig } from './api/webhookHooks';
import { useUpdateWebhookMutation, useWebhooksQuery } from './api/webhookHooks';
import {
  CreateWebhookView,
  DeleteWebhookDialog,
  EditWebhookView,
} from './components/WebhookFormViews';
import type { Webhook } from './types';
import { buildWebhookStatusOptions, filterWebhooks, formatWebhookSummary } from './webhookFilters';

export type WebhooksPageProps = WebhookHookConfig;

type WebhookView =
  | { readonly kind: 'list' }
  | { readonly kind: 'create' }
  | { readonly kind: 'edit'; readonly webhookId: string };

function WebhookStatusSwitch({
  config,
  webhook,
}: {
  readonly config: WebhookHookConfig;
  readonly webhook: Webhook;
}) {
  const updateMutation = useUpdateWebhookMutation(config);

  const handleToggle = (nextActive: boolean) => {
    updateMutation.mutate(
      { id: webhook.id, payload: { active: nextActive } },
      {
        onSuccess: (result) => {
          if (!result.ok) {
            toast.error(`Failed to update "${webhook.name}": ${result.error.message}`);
          }
        },
        onError: () => {
          toast.error(`Failed to update "${webhook.name}"`);
        },
      },
    );
  };

  return (
    <StatusSwitchCell
      checked={webhook.active}
      disabled={updateMutation.isPending}
      label={`Toggle active status for ${webhook.name}`}
      onToggle={handleToggle}
    />
  );
}

/**
 * Platform-level Webhooks management page.
 *
 * Accepts explicit (baseUrl, tenantId, token) as props — usable by any app
 * in the monorepo (UCP Dashboard, EDI, IP, etc.) without needing an app-specific provider.
 */
export function WebhooksPage({ baseUrl, tenantId, token, httpClient, logger }: WebhooksPageProps) {
  const config = useMemo<WebhookHookConfig>(
    () => ({ baseUrl, tenantId, token, httpClient, logger }),
    [baseUrl, httpClient, logger, tenantId, token],
  );
  const { data: rawWebhooks, isLoading, error, refetch } = useWebhooksQuery(config);
  const webhooks = useMemo(() => rawWebhooks ?? [], [rawWebhooks]);

  const [view, setView] = useState<WebhookView>({ kind: 'list' });
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<Set<string>>(() => new Set());
  const [deleteTarget, setDeleteTarget] = useState<Webhook | null>(null);

  const { copyText } = useClipboardCopy(1_800);

  const statusOptions = useMemo(() => buildWebhookStatusOptions(webhooks), [webhooks]);
  const filteredWebhooks = useMemo(
    () => filterWebhooks(webhooks, { searchQuery, statusFilter }),
    [webhooks, searchQuery, statusFilter],
  );
  const summary = useMemo(() => formatWebhookSummary(webhooks), [webhooks]);

  const activeEditWebhook = useMemo(
    () => (view.kind === 'edit' ? (webhooks.find((w) => w.id === view.webhookId) ?? null) : null),
    [view, webhooks],
  );

  const hasActiveFilters = statusFilter.size > 0 || searchQuery.trim().length > 0;
  const controlsDisabled = isLoading || Boolean(error);

  const clearFilters = () => {
    setStatusFilter(new Set());
    setSearchQuery('');
  };

  const columns = useMemo<readonly ColumnDef<Webhook, unknown>[]>(
    () => [
      {
        id: 'name',
        accessorFn: (w) => w.name.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Name" />,
        cell: ({ row }) => (
          <p className="truncate font-medium text-foreground" title={row.original.name}>
            {row.original.name}
          </p>
        ),
      },
      {
        id: 'url',
        accessorFn: (w) => w.url.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Endpoint URL" />,
        meta: { cellClassName: 'max-w-[480px]' },
        cell: ({ row }) => <CopyableCodeCell value={row.original.url} label="Endpoint URL" />,
      },
      {
        id: 'status',
        accessorFn: (w) => (w.active ? 0 : 1),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Status" />,
        meta: { headerClassName: 'w-36', stopRowClick: true },
        cell: ({ row }) => <WebhookStatusSwitch config={config} webhook={row.original} />,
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
          const webhook = row.original;
          return (
            <div className="flex items-center justify-end gap-1">
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={`Actions for ${webhook.name}`}
                    className="h-7 w-7 text-muted-foreground hover:text-foreground"
                  >
                    <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-44">
                  <DropdownMenuItem
                    onSelect={() => setView({ kind: 'edit', webhookId: webhook.id })}
                  >
                    <Pencil aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Edit Webhook
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    onSelect={() => {
                      void copyText(webhook.url).then((ok) => {
                        if (ok) toast.success('Endpoint URL copied');
                        else toast.error('Failed to copy endpoint URL');
                      });
                    }}
                  >
                    <Copy aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Copy Endpoint URL
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    className="text-destructive focus:text-destructive"
                    onSelect={() => setDeleteTarget(webhook)}
                  >
                    <Trash2 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Delete Webhook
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
    return <CreateWebhookView config={config} onBack={() => setView({ kind: 'list' })} />;
  }

  if (view.kind === 'edit') {
    if (!activeEditWebhook) {
      return (
        <div className="flex flex-col gap-5 pb-10">
          <PageHeader
            title="Webhook"
            backButton={{ label: 'Webhooks', onClick: () => setView({ kind: 'list' }) }}
          />
          <div className="space-y-3 rounded-lg border border-border bg-card p-8 text-center">
            <p className="text-sm font-medium text-foreground">Webhook not found</p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setView({ kind: 'list' })}
            >
              Back to Webhooks
            </Button>
          </div>
        </div>
      );
    }
    return (
      <EditWebhookView
        key={activeEditWebhook.id}
        config={config}
        webhook={activeEditWebhook}
        onBack={() => setView({ kind: 'list' })}
      />
    );
  }

  return (
    <div className="flex flex-col gap-5 pb-10">
      <PageHeader
        title="Webhooks"
        description={
          summary ?? 'Configure HTTPS endpoints to receive real-time platform event notifications.'
        }
        actions={
          <Button
            id="add-webhook-btn"
            type="button"
            size="sm"
            disabled={controlsDisabled}
            onClick={() => setView({ kind: 'create' })}
          >
            <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Add Webhook
          </Button>
        }
      />

      <DataTable
        data={filteredWebhooks}
        columns={columns}
        getRowId={(w) => w.id}
        ariaLabel="Webhooks"
        variant="grid"
        filterResetKey={`${searchQuery}|${[...statusFilter].sort().join(',')}`}
        isLoading={isLoading}
        errorMessage={error ? `Failed to load webhooks: ${error.message}` : null}
        onRetry={() => void refetch()}
        totalUnfilteredCount={webhooks.length}
        searchValue={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder="Search by name or endpoint URL…"
        searchAriaLabel="Search webhooks"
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
        emptyIcon={<Network aria-hidden="true" className="h-6 w-6" />}
        emptyTitle="No webhooks"
        emptyDescription="Register an HTTPS endpoint to start receiving real-time platform event notifications."
        emptyAction={
          <Button type="button" size="sm" onClick={() => setView({ kind: 'create' })}>
            <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Add Webhook
          </Button>
        }
        noMatchesTitle="No matching webhooks"
        onRowClick={(webhook) => setView({ kind: 'edit', webhookId: webhook.id })}
        getRowClassName={(webhook) => (!webhook.active ? 'opacity-75' : undefined)}
      />

      {deleteTarget ? (
        <DeleteWebhookDialog
          key={deleteTarget.id}
          config={config}
          webhook={deleteTarget}
          onClose={() => setDeleteTarget(null)}
        />
      ) : null}
    </div>
  );
}
