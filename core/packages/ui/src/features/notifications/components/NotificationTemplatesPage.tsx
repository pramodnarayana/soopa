import type { ColumnDef } from '@tanstack/react-table';
import { ChevronRight, FileText, MoreHorizontal, Pencil, Plus, Trash2 } from 'lucide-react';
import { useMemo, useState } from 'react';
import { toast } from 'sonner';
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
import { StatusSwitchCell } from '../../../components/ui/status-switch-cell';
import {
  type NotificationConfigContext,
  type NotificationTemplate,
  toUpsertTemplateInput,
  useTemplates,
  useUpsertTemplate,
} from '../api/useNotificationConfig';
import {
  buildTemplateChannelOptions,
  buildTemplateStatusOptions,
  filterTemplates,
  formatTemplatesSummary,
} from '../notificationFilters';
import { NotificationChannelBadge } from './NotificationPrimitives';
import {
  DeleteTemplateDialog,
  NotificationTemplateStudioView,
} from './NotificationTemplateStudioView';

export type NotificationTemplatesPageProps = NotificationConfigContext;

type TemplateView =
  | { readonly kind: 'list' }
  | { readonly kind: 'create' }
  | { readonly kind: 'edit'; readonly templateId: string };

function TemplateStatusSwitch({
  ctx,
  template,
}: {
  readonly ctx: NotificationConfigContext;
  readonly template: NotificationTemplate;
}) {
  const upsertMutation = useUpsertTemplate(ctx);

  const handleToggle = (nextActive: boolean): void => {
    upsertMutation.mutate(toUpsertTemplateInput(template, { is_active: nextActive }), {
      onSuccess: (result) => {
        if (!result.ok) {
          toast.error(`Failed to update "${template.name}": ${result.error.message}`);
        }
      },
      onError: () => {
        toast.error(`Failed to update "${template.name}"`);
      },
    });
  };

  return (
    <StatusSwitchCell
      checked={template.is_active}
      disabled={upsertMutation.isPending}
      label={`Toggle active status for ${template.name}`}
      onToggle={handleToggle}
    />
  );
}

export function NotificationTemplatesPage({
  tenantId,
  accessToken,
  apiUrl,
  httpClient,
  logger,
}: NotificationTemplatesPageProps) {
  const ctx = useMemo<NotificationConfigContext>(
    () => ({ tenantId, accessToken, apiUrl, httpClient, logger }),
    [accessToken, apiUrl, httpClient, logger, tenantId],
  );
  const { data: rawTemplates, isLoading, error, refetch } = useTemplates(ctx);
  const templates = useMemo(() => rawTemplates ?? [], [rawTemplates]);

  const [view, setView] = useState<TemplateView>({ kind: 'list' });
  const [searchQuery, setSearchQuery] = useState('');
  const [channelFilter, setChannelFilter] = useState<Set<string>>(() => new Set());
  const [statusFilter, setStatusFilter] = useState<Set<string>>(() => new Set());
  const [deleteTarget, setDeleteTarget] = useState<NotificationTemplate | null>(null);

  const channelOptions = useMemo(() => buildTemplateChannelOptions(templates), [templates]);
  const statusOptions = useMemo(() => buildTemplateStatusOptions(templates), [templates]);
  const filteredTemplates = useMemo(
    () => filterTemplates(templates, { searchQuery, channelFilter, statusFilter }),
    [channelFilter, searchQuery, statusFilter, templates],
  );
  const summary = useMemo(() => formatTemplatesSummary(templates), [templates]);

  const activeEditTemplate = useMemo(
    () => (view.kind === 'edit' ? (templates.find((t) => t.id === view.templateId) ?? null) : null),
    [templates, view],
  );

  const hasActiveFilters =
    channelFilter.size > 0 || statusFilter.size > 0 || searchQuery.trim().length > 0;
  const controlsDisabled = isLoading || Boolean(error);

  const clearFilters = () => {
    setSearchQuery('');
    setChannelFilter(new Set());
    setStatusFilter(new Set());
  };

  const columns = useMemo<readonly ColumnDef<NotificationTemplate, unknown>[]>(
    () => [
      {
        id: 'name',
        accessorKey: 'name',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Template" />,
        cell: ({ row }) => (
          <div className="min-w-0">
            <p className="truncate text-sm font-medium text-foreground">{row.original.name}</p>
            {row.original.subject_template ? (
              <p className="mt-0.5 truncate text-xs text-muted-foreground">
                {row.original.subject_template}
              </p>
            ) : null}
          </div>
        ),
      },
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
        id: 'channel',
        accessorKey: 'channel',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Channel" />,
        cell: ({ row }) => <NotificationChannelBadge channel={row.original.channel} />,
        meta: {
          headerClassName: 'w-32',
          cellClassName: 'w-32',
        },
      },
      {
        id: 'is_active',
        accessorKey: 'is_active',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Status" />,
        cell: ({ row }) => <TemplateStatusSwitch ctx={ctx} template={row.original} />,
        meta: {
          stopRowClick: true,
          headerClassName: 'w-32',
          cellClassName: 'w-32',
        },
      },
      {
        id: 'actions',
        header: '',
        enableSorting: false,
        cell: ({ row }) => {
          const tmpl = row.original;
          return (
            <div className="flex items-center justify-end gap-1">
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 text-muted-foreground hover:text-foreground"
                    aria-label={`Actions for ${tmpl.name}`}
                  >
                    <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem onClick={() => setView({ kind: 'edit', templateId: tmpl.id })}>
                    <Pencil aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Edit in Studio
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    className="text-destructive focus:text-destructive"
                    onClick={() => setDeleteTarget(tmpl)}
                  >
                    <Trash2 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Delete Template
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
    [ctx],
  );

  if (view.kind === 'create') {
    return (
      <NotificationTemplateStudioView
        key="new-template"
        ctx={ctx}
        template={null}
        onBack={() => setView({ kind: 'list' })}
      />
    );
  }

  if (view.kind === 'edit' && activeEditTemplate) {
    return (
      <>
        <NotificationTemplateStudioView
          key={activeEditTemplate.id}
          ctx={ctx}
          template={activeEditTemplate}
          onBack={() => setView({ kind: 'list' })}
          onRequestDelete={setDeleteTarget}
        />
        <DeleteTemplateDialog
          ctx={ctx}
          template={deleteTarget}
          onOpenChange={(open) => {
            if (!open) setDeleteTarget(null);
          }}
          onDeleted={() => setView({ kind: 'list' })}
        />
      </>
    );
  }

  const filterResetKey = `${searchQuery}|${[...channelFilter].sort().join(',')}|${[...statusFilter].sort().join(',')}`;

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title="Notification Templates"
        description={summary}
        actions={
          <Button
            type="button"
            size="sm"
            className="gap-1.5"
            onClick={() => setView({ kind: 'create' })}
          >
            <Plus aria-hidden="true" className="h-3.5 w-3.5" />
            New Template
          </Button>
        }
      />

      <DataTable
        columns={columns}
        data={filteredTemplates}
        totalUnfilteredCount={templates.length}
        getRowId={(row) => row.id}
        ariaLabel="Notification templates"
        variant="grid"
        isLoading={isLoading}
        errorMessage={error ? error.message || 'Failed to load notification templates.' : null}
        onRetry={() => void refetch()}
        searchValue={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder="Search templates by name or event type..."
        searchAriaLabel="Search notification templates"
        filterSlot={
          <>
            <DataTableFacetedFilter
              title="Channel"
              options={channelOptions}
              selectedValues={channelFilter}
              onChange={setChannelFilter}
              disabled={controlsDisabled}
            />
            <DataTableFacetedFilter
              title="Status"
              options={statusOptions}
              selectedValues={statusFilter}
              onChange={setStatusFilter}
              disabled={controlsDisabled}
            />
          </>
        }
        hasActiveFilters={hasActiveFilters}
        onClearFilters={clearFilters}
        filterResetKey={filterResetKey}
        initialSorting={[{ id: 'name', desc: false }]}
        onRowClick={(row) => setView({ kind: 'edit', templateId: row.id })}
        emptyIcon={<FileText aria-hidden="true" className="h-6 w-6 text-muted-foreground" />}
        emptyTitle="No notification templates"
        emptyDescription="Create a Jinja2 template to customize email, in-app, and Slack alert messages."
        emptyAction={
          <Button
            type="button"
            size="sm"
            className="gap-1.5"
            onClick={() => setView({ kind: 'create' })}
          >
            <Plus aria-hidden="true" className="h-3.5 w-3.5" />
            New Template
          </Button>
        }
        noMatchesTitle="No templates match your filters"
      />

      <DeleteTemplateDialog
        ctx={ctx}
        template={deleteTarget}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        onDeleted={() => setDeleteTarget(null)}
      />
    </div>
  );
}
