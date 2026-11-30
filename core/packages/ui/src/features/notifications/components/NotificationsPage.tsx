import type { ColumnDef, Row } from '@tanstack/react-table';
import { Bell, Check, CheckCheck, ChevronDown, ChevronRight, RefreshCw } from 'lucide-react';
import type React from 'react';
import { useCallback, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { Badge } from '../../../components/ui/badge';
import { Button } from '../../../components/ui/button';
import { CopyableCodeCell } from '../../../components/ui/copyable-code-cell';
import { DataTable, DataTableColumnHeader } from '../../../components/ui/data-table';
import { DataTableFacetedFilter } from '../../../components/ui/data-table-faceted-filter';
import { PageHeader } from '../../../components/ui/page-header';
import {
  type InAppNotification,
  type NotificationContext,
  useMarkAllNotificationsAsRead,
  useMarkNotificationAsRead,
  useNotifications,
} from '../api/useNotifications';
import {
  formatRelativeNotificationTime,
  formatUtcNotificationTimestamp,
  getNotificationSeverityMeta,
} from '../notificationConstants';
import {
  buildNotificationReadStatusOptions,
  buildNotificationSeverityOptions,
  filterNotifications,
  formatInboxSummary,
} from '../notificationFilters';
import { NotificationSeverityBadge } from './NotificationPrimitives';

export type NotificationsPageProps = NotificationContext;

function NotificationExpandedDetail({
  notification,
  onMarkAsRead,
  isMarking,
}: {
  readonly notification: InAppNotification;
  readonly onMarkAsRead: (id: string) => void;
  readonly isMarking: boolean;
}) {
  return (
    <div className="space-y-4 bg-muted/25 px-6 py-5" onClick={(e) => e.stopPropagation()}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <p className="text-sm font-semibold text-foreground">{notification.title}</p>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <NotificationSeverityBadge severity={notification.severity} />
            <span className="font-mono tabular-nums">
              {formatUtcNotificationTimestamp(notification.created_at)}
            </span>
          </div>
        </div>

        {!notification.is_read ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-7 gap-1.5 text-xs"
            disabled={isMarking}
            onClick={() => onMarkAsRead(notification.id)}
          >
            <Check aria-hidden="true" className="h-3.5 w-3.5" />
            Mark as Read
          </Button>
        ) : null}
      </div>

      <div className="rounded-md border border-border bg-card p-3.5 text-sm leading-relaxed whitespace-pre-wrap text-foreground">
        {notification.body}
      </div>

      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <span className="font-medium">Notification ID:</span>
        <CopyableCodeCell value={notification.id} label="notification ID" />
      </div>
    </div>
  );
}

export function NotificationsPage({
  tenantId,
  userId,
  accessToken,
  apiUrl,
  httpClient,
  logger,
}: NotificationsPageProps) {
  const ctx = useMemo<NotificationContext>(
    () => ({ tenantId, userId, accessToken, apiUrl, httpClient, logger }),
    [accessToken, apiUrl, httpClient, logger, tenantId, userId],
  );
  const { data: rawNotifications, isLoading, isFetching, error, refetch } = useNotifications(ctx);
  const notifications = useMemo(() => rawNotifications ?? [], [rawNotifications]);

  const markAsRead = useMarkNotificationAsRead(ctx);
  const markAllAsRead = useMarkAllNotificationsAsRead(ctx);

  const [searchQuery, setSearchQuery] = useState('');
  const [readStatusFilter, setReadStatusFilter] = useState<Set<string>>(() => new Set());
  const [severityFilter, setSeverityFilter] = useState<Set<string>>(() => new Set());

  const unreadIds = useMemo(
    () => notifications.filter((n) => !n.is_read).map((n) => n.id),
    [notifications],
  );
  const readStatusOptions = useMemo(
    () => buildNotificationReadStatusOptions(notifications),
    [notifications],
  );
  const severityOptions = useMemo(
    () => buildNotificationSeverityOptions(notifications),
    [notifications],
  );
  const filteredNotifications = useMemo(
    () => filterNotifications(notifications, { searchQuery, readStatusFilter, severityFilter }),
    [notifications, readStatusFilter, searchQuery, severityFilter],
  );
  const summary = useMemo(() => formatInboxSummary(notifications), [notifications]);

  const hasActiveFilters =
    readStatusFilter.size > 0 || severityFilter.size > 0 || searchQuery.trim().length > 0;
  const controlsDisabled = isLoading || Boolean(error);

  const clearFilters = () => {
    setSearchQuery('');
    setReadStatusFilter(new Set());
    setSeverityFilter(new Set());
  };

  const markAsReadMutate = markAsRead.mutate;
  const handleMarkAsRead = useCallback(
    (id: string): void => {
      markAsReadMutate(id, {
        onSuccess: (result) => {
          if (!result.ok) {
            toast.error(result.error.message || 'Failed to mark notification as read');
          }
        },
        onError: () => {
          toast.error('Failed to mark notification as read');
        },
      });
    },
    [markAsReadMutate],
  );

  const handleMarkAllAsRead = (): void => {
    if (unreadIds.length === 0) return;
    markAllAsRead.mutate(unreadIds, {
      onSuccess: (outcome) => {
        if (outcome.failedIds.length > 0) {
          toast.error(
            `Marked ${outcome.succeededCount} as read; ${outcome.failedIds.length} failed.`,
          );
          return;
        }
        toast.success(
          `Marked ${outcome.succeededCount} notification${outcome.succeededCount === 1 ? '' : 's'} as read`,
        );
      },
      onError: () => {
        toast.error('Failed to mark notifications as read');
      },
    });
  };

  const columns = useMemo<readonly ColumnDef<InAppNotification, unknown>[]>(
    () => [
      {
        id: 'expand',
        header: '',
        enableSorting: false,
        cell: ({ row }) => (
          <div className="flex items-center justify-center text-muted-foreground">
            {row.getIsExpanded() ? (
              <ChevronDown aria-hidden="true" className="h-4 w-4" />
            ) : (
              <ChevronRight aria-hidden="true" className="h-4 w-4" />
            )}
          </div>
        ),
        meta: {
          headerClassName: 'w-9 px-2',
          cellClassName: 'w-9 px-2',
        },
      },
      {
        id: 'severity',
        accessorFn: (row) => getNotificationSeverityMeta(row.severity).sortWeight,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Severity" />,
        cell: ({ row }) => <NotificationSeverityBadge severity={row.original.severity} />,
        meta: {
          headerClassName: 'w-28',
          cellClassName: 'w-28',
        },
      },
      {
        id: 'title',
        accessorKey: 'title',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Message" />,
        cell: ({ row }) => {
          const item = row.original;
          const severityMeta = getNotificationSeverityMeta(item.severity);
          return (
            <div className="flex min-w-0 items-start gap-2.5">
              <span
                className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
                  item.is_read ? 'bg-transparent' : severityMeta.dotClassName
                }`}
                aria-hidden="true"
              />
              <div className="min-w-0 flex-1">
                <p
                  className={`truncate text-sm ${
                    item.is_read
                      ? 'font-normal text-muted-foreground'
                      : 'font-semibold text-foreground'
                  }`}
                >
                  {item.title}
                </p>
                <p className="mt-0.5 line-clamp-1 text-xs text-muted-foreground">{item.body}</p>
              </div>
            </div>
          );
        },
      },
      {
        id: 'created_at',
        accessorKey: 'created_at',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Received" />,
        cell: ({ row }) => (
          <span
            className="whitespace-nowrap font-mono text-xs text-muted-foreground tabular-nums"
            title={formatUtcNotificationTimestamp(row.original.created_at)}
          >
            {formatRelativeNotificationTime(row.original.created_at)}
          </span>
        ),
        meta: {
          headerClassName: 'w-32 text-right',
          cellClassName: 'w-32 text-right',
        },
      },
      {
        id: 'status',
        accessorFn: (row) => (row.is_read ? 1 : 0),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Status" />,
        cell: ({ row }) =>
          row.original.is_read ? (
            <Badge
              variant="outline"
              className="border-border bg-muted/40 text-xs font-normal text-muted-foreground"
            >
              Read
            </Badge>
          ) : (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-7 gap-1.5 text-xs"
              disabled={markAsRead.isPending && markAsRead.variables === row.original.id}
              onClick={() => handleMarkAsRead(row.original.id)}
            >
              <Check aria-hidden="true" className="h-3.5 w-3.5" />
              Mark Read
            </Button>
          ),
        meta: {
          stopRowClick: true,
          headerClassName: 'w-32 text-right',
          cellClassName: 'w-32 text-right',
        },
      },
    ],
    [handleMarkAsRead, markAsRead.isPending, markAsRead.variables],
  );

  const renderExpandedRow = useCallback(
    (row: Row<InAppNotification>): React.ReactNode => (
      <NotificationExpandedDetail
        notification={row.original}
        onMarkAsRead={handleMarkAsRead}
        isMarking={markAsRead.isPending && markAsRead.variables === row.original.id}
      />
    ),
    [handleMarkAsRead, markAsRead.isPending, markAsRead.variables],
  );

  const filterResetKey = `${searchQuery}|${[...readStatusFilter].sort().join(',')}|${[...severityFilter].sort().join(',')}`;

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title="Notifications"
        description={summary}
        actions={
          <div className="flex items-center gap-2">
            {unreadIds.length > 0 ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-8 gap-1.5 text-xs"
                disabled={markAllAsRead.isPending}
                onClick={handleMarkAllAsRead}
              >
                <CheckCheck aria-hidden="true" className="h-3.5 w-3.5" />
                Mark All Read ({unreadIds.length})
              </Button>
            ) : null}
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8 gap-1.5 text-xs"
              disabled={isFetching}
              onClick={() => void refetch()}
              aria-label="Refresh notifications"
            >
              <RefreshCw
                aria-hidden="true"
                className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`}
              />
              Refresh
            </Button>
          </div>
        }
      />

      <DataTable
        columns={columns}
        data={filteredNotifications}
        totalUnfilteredCount={notifications.length}
        getRowId={(row) => row.id}
        ariaLabel="Notifications inbox"
        variant="grid"
        isLoading={isLoading}
        errorMessage={error ? error.message || 'Failed to load notifications.' : null}
        onRetry={() => void refetch()}
        searchValue={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder="Search notifications by title, message, or ID..."
        searchAriaLabel="Search notifications"
        filterSlot={
          <>
            <DataTableFacetedFilter
              title="Status"
              options={readStatusOptions}
              selectedValues={readStatusFilter}
              onChange={setReadStatusFilter}
              disabled={controlsDisabled}
            />
            <DataTableFacetedFilter
              title="Severity"
              options={severityOptions}
              selectedValues={severityFilter}
              onChange={setSeverityFilter}
              disabled={controlsDisabled}
            />
          </>
        }
        hasActiveFilters={hasActiveFilters}
        onClearFilters={clearFilters}
        filterResetKey={filterResetKey}
        initialSorting={[{ id: 'created_at', desc: true }]}
        renderExpandedRow={renderExpandedRow}
        emptyIcon={<Bell aria-hidden="true" className="h-6 w-6 text-muted-foreground" />}
        emptyTitle="No notifications"
        emptyDescription="You're all caught up. System and EDI alerts will appear here as they occur."
        noMatchesTitle="No notifications match your filters"
      />
    </div>
  );
}
