import type { ColumnDef } from '@tanstack/react-table';
import {
  ChevronRight,
  MoreHorizontal,
  Pencil,
  Plus,
  SlidersHorizontal,
  Trash2,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import { Button } from '../../../components/ui/button';
import { CopyableCodeCell } from '../../../components/ui/copyable-code-cell';
import { DataTable, DataTableColumnHeader } from '../../../components/ui/data-table';
import { DataTableFacetedFilter } from '../../../components/ui/data-table-faceted-filter';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '../../../components/ui/dropdown-menu';
import { PageHeader } from '../../../components/ui/page-header';
import {
  type NotificationConfigContext,
  type NotificationPreference,
  usePreferences,
} from '../api/useNotificationConfig';
import {
  buildPreferenceChannelOptions,
  filterPreferences,
  formatPreferencesSummary,
} from '../notificationFilters';
import { DeletePreferenceDialog, PreferenceRuleFormView } from './NotificationPreferenceViews';
import { NotificationChannelBadge } from './NotificationPrimitives';

export type NotificationPreferencesPageProps = NotificationConfigContext;

type PreferenceView =
  | { readonly kind: 'list' }
  | { readonly kind: 'create' }
  | { readonly kind: 'edit'; readonly eventType: string };

export function NotificationPreferencesPage({
  tenantId,
  accessToken,
  apiUrl,
  httpClient,
  logger,
}: NotificationPreferencesPageProps) {
  const ctx = useMemo<NotificationConfigContext>(
    () => ({ tenantId, accessToken, apiUrl, httpClient, logger }),
    [accessToken, apiUrl, httpClient, logger, tenantId],
  );
  const { data: rawPreferences, isLoading, error, refetch } = usePreferences(ctx);
  const preferences = useMemo(() => rawPreferences ?? [], [rawPreferences]);

  const [view, setView] = useState<PreferenceView>({ kind: 'list' });
  const [searchQuery, setSearchQuery] = useState('');
  const [channelFilter, setChannelFilter] = useState<Set<string>>(() => new Set());
  const [deleteTarget, setDeleteTarget] = useState<NotificationPreference | null>(null);

  const channelOptions = useMemo(() => buildPreferenceChannelOptions(preferences), [preferences]);
  const filteredPreferences = useMemo(
    () => filterPreferences(preferences, { searchQuery, channelFilter }),
    [channelFilter, preferences, searchQuery],
  );
  const summary = useMemo(() => formatPreferencesSummary(preferences), [preferences]);

  const activeEditPreference = useMemo(
    () =>
      view.kind === 'edit'
        ? (preferences.find((p) => p.event_type === view.eventType) ?? null)
        : null,
    [preferences, view],
  );

  const hasActiveFilters = channelFilter.size > 0 || searchQuery.trim().length > 0;
  const controlsDisabled = isLoading || Boolean(error);

  const clearFilters = () => {
    setSearchQuery('');
    setChannelFilter(new Set());
  };

  const columns = useMemo<readonly ColumnDef<NotificationPreference, unknown>[]>(
    () => [
      {
        id: 'event_type',
        accessorKey: 'event_type',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Event Type" />,
        cell: ({ row }) => <CopyableCodeCell value={row.original.event_type} label="event type" />,
        meta: {
          stopRowClick: true,
        },
      },
      {
        id: 'channels',
        accessorFn: (row) => row.channels.length,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Delivery Channels" />,
        cell: ({ row }) => (
          <div className="flex flex-wrap items-center gap-1.5">
            {row.original.channels.map((ch) => (
              <NotificationChannelBadge key={ch} channel={ch} />
            ))}
          </div>
        ),
      },
      {
        id: 'actions',
        header: '',
        enableSorting: false,
        cell: ({ row }) => {
          const pref = row.original;
          return (
            <div className="flex items-center justify-end gap-1">
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 text-muted-foreground hover:text-foreground"
                    aria-label={`Actions for ${pref.event_type}`}
                  >
                    <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem
                    onClick={() => setView({ kind: 'edit', eventType: pref.event_type })}
                  >
                    <Pencil aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Edit Rule
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    className="text-destructive focus:text-destructive"
                    onClick={() => setDeleteTarget(pref)}
                  >
                    <Trash2 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Delete Rule
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              <ChevronRight aria-hidden="true" className="h-4 w-4 text-muted-foreground/50" />
            </div>
          );
        },
        meta: {
          stopRowClick: true,
          headerClassName: 'w-20',
          cellClassName: 'w-20',
        },
      },
    ],
    [],
  );

  if (view.kind === 'create') {
    return (
      <PreferenceRuleFormView
        key="new-preference"
        ctx={ctx}
        preference={null}
        onBack={() => setView({ kind: 'list' })}
      />
    );
  }

  if (view.kind === 'edit' && activeEditPreference) {
    return (
      <>
        <PreferenceRuleFormView
          key={activeEditPreference.event_type}
          ctx={ctx}
          preference={activeEditPreference}
          onBack={() => setView({ kind: 'list' })}
          onRequestDelete={setDeleteTarget}
        />
        <DeletePreferenceDialog
          ctx={ctx}
          preference={deleteTarget}
          onOpenChange={(open) => {
            if (!open) setDeleteTarget(null);
          }}
          onDeleted={() => setView({ kind: 'list' })}
        />
      </>
    );
  }

  const filterResetKey = `${searchQuery}|${[...channelFilter].sort().join(',')}`;

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title="Channel Preferences"
        description={summary}
        actions={
          <Button
            type="button"
            size="sm"
            className="gap-1.5"
            onClick={() => setView({ kind: 'create' })}
          >
            <Plus aria-hidden="true" className="h-3.5 w-3.5" />
            Add Rule
          </Button>
        }
      />

      <DataTable
        columns={columns}
        data={filteredPreferences}
        totalUnfilteredCount={preferences.length}
        getRowId={(row) => row.event_type}
        ariaLabel="Notification channel routing rules"
        variant="grid"
        isLoading={isLoading}
        errorMessage={error ? error.message || 'Failed to load channel preferences.' : null}
        onRetry={() => void refetch()}
        searchValue={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder="Search rules by event type..."
        searchAriaLabel="Search routing rules"
        filterSlot={
          <DataTableFacetedFilter
            title="Channel"
            options={channelOptions}
            selectedValues={channelFilter}
            onChange={setChannelFilter}
            disabled={controlsDisabled}
          />
        }
        hasActiveFilters={hasActiveFilters}
        onClearFilters={clearFilters}
        filterResetKey={filterResetKey}
        initialSorting={[{ id: 'event_type', desc: false }]}
        onRowClick={(row) => setView({ kind: 'edit', eventType: row.event_type })}
        emptyIcon={
          <SlidersHorizontal aria-hidden="true" className="h-6 w-6 text-muted-foreground" />
        }
        emptyTitle="No routing rules configured"
        emptyDescription="Add a routing rule to direct platform and EDI alerts to Email, In-App, or Slack."
        emptyAction={
          <Button
            type="button"
            size="sm"
            className="gap-1.5"
            onClick={() => setView({ kind: 'create' })}
          >
            <Plus aria-hidden="true" className="h-3.5 w-3.5" />
            Add Rule
          </Button>
        }
        noMatchesTitle="No routing rules match your filters"
      />

      <DeletePreferenceDialog
        ctx={ctx}
        preference={deleteTarget}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        onDeleted={() => setDeleteTarget(null)}
      />
    </div>
  );
}
