import { ArrowRight, Bell, Check, CheckCheck, RefreshCw } from 'lucide-react';
import { useMemo, useState } from 'react';
import { toast } from 'sonner';
import { Button } from '../../../components/ui/button';
import { Popover, PopoverContent, PopoverTrigger } from '../../../components/ui/popover';
import { Skeleton } from '../../../components/ui/skeleton';
import {
  type InAppNotification,
  type NotificationContext,
  useMarkAllNotificationsAsRead,
  useMarkNotificationAsRead,
  useNotifications,
} from '../api/useNotifications';
import {
  formatRelativeNotificationTime,
  formatUnreadBadgeCount,
  formatUtcNotificationTimestamp,
  getNotificationSeverityMeta,
} from '../notificationConstants';

export interface NotificationBellProps extends NotificationContext {
  readonly onViewAll?: () => void;
}

const BELL_PREVIEW_LIMIT = 12;

function NotificationBellItem({
  notification,
  onMarkAsRead,
  disabled,
}: {
  readonly notification: InAppNotification;
  readonly onMarkAsRead: (id: string) => void;
  readonly disabled: boolean;
}) {
  const severityMeta = getNotificationSeverityMeta(notification.severity);

  return (
    <li
      className={`px-4 py-3 transition-colors hover:bg-muted/50 ${
        !notification.is_read ? 'bg-accent/40' : ''
      }`}
    >
      <div className="flex items-start gap-2.5">
        <span
          className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
            notification.is_read ? 'bg-transparent' : severityMeta.dotClassName
          }`}
          aria-hidden="true"
        />
        <div className="min-w-0 flex-1">
          <p
            className={`truncate text-sm leading-snug ${
              notification.is_read
                ? 'font-normal text-muted-foreground'
                : 'font-semibold text-foreground'
            }`}
          >
            {notification.title}
          </p>
          <p className="mt-0.5 line-clamp-2 text-xs leading-relaxed text-muted-foreground">
            {notification.body}
          </p>
          <p
            className="mt-1.5 font-mono text-[11px] text-muted-foreground/80 tabular-nums"
            title={formatUtcNotificationTimestamp(notification.created_at)}
          >
            {formatRelativeNotificationTime(notification.created_at)}
          </p>
        </div>

        {!notification.is_read ? (
          <Button
            type="button"
            variant="ghost"
            size="icon"
            disabled={disabled}
            onClick={() => onMarkAsRead(notification.id)}
            className="h-7 w-7 shrink-0 text-muted-foreground hover:bg-accent hover:text-foreground"
            title="Mark as read"
            aria-label={`Mark "${notification.title}" as read`}
          >
            <Check aria-hidden="true" className="h-3.5 w-3.5" />
          </Button>
        ) : null}
      </div>
    </li>
  );
}

export function NotificationBell({
  tenantId,
  userId,
  accessToken,
  apiUrl,
  httpClient,
  logger,
  onViewAll,
}: NotificationBellProps) {
  const [open, setOpen] = useState(false);

  const ctx = useMemo<NotificationContext>(
    () => ({ tenantId, userId, accessToken, apiUrl, httpClient, logger }),
    [accessToken, apiUrl, httpClient, logger, tenantId, userId],
  );
  const { data: rawNotifications, isLoading, isError, refetch } = useNotifications(ctx);
  const notifications = useMemo(() => rawNotifications ?? [], [rawNotifications]);

  const markAsRead = useMarkNotificationAsRead(ctx);
  const markAllAsRead = useMarkAllNotificationsAsRead(ctx);

  const unreadIds = useMemo(
    () => notifications.filter((n) => !n.is_read).map((n) => n.id),
    [notifications],
  );
  const unreadCount = unreadIds.length;
  const badgeText = formatUnreadBadgeCount(unreadCount);
  const visibleItems = useMemo(() => notifications.slice(0, BELL_PREVIEW_LIMIT), [notifications]);

  const handleMarkAsRead = (id: string): void => {
    markAsRead.mutate(id, {
      onSuccess: (result) => {
        if (!result.ok) {
          toast.error(result.error.message || 'Failed to mark notification as read');
        }
      },
      onError: () => {
        toast.error('Failed to mark notification as read');
      },
    });
  };

  const handleMarkAllAsRead = (): void => {
    if (unreadIds.length === 0) return;
    markAllAsRead.mutate(unreadIds, {
      onSuccess: (outcome) => {
        if (outcome.failedIds.length > 0) {
          toast.error(`Failed to mark ${outcome.failedIds.length} notification(s) as read`);
        }
      },
      onError: () => {
        toast.error('Failed to mark notifications as read');
      },
    });
  };

  const handleViewAll = (): void => {
    setOpen(false);
    onViewAll?.();
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="relative h-8 w-8 rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
          aria-label={unreadCount > 0 ? `Notifications (${unreadCount} unread)` : 'Notifications'}
        >
          <Bell aria-hidden="true" className="h-4 w-4" />
          {unreadCount > 0 ? (
            <span className="absolute -top-0.5 -right-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-destructive px-1 font-mono text-[10px] font-semibold text-destructive-foreground tabular-nums">
              {badgeText}
            </span>
          ) : null}
        </Button>
      </PopoverTrigger>

      <PopoverContent
        align="end"
        className="w-96 overflow-hidden border-border bg-popover p-0 text-popover-foreground shadow-lg"
      >
        <div className="flex items-center justify-between border-b border-border bg-muted/40 px-4 py-2.5">
          <div className="flex items-center gap-2">
            <h3 className="text-xs font-semibold tracking-tight text-foreground">Notifications</h3>
            {unreadCount > 0 ? (
              <span className="rounded-full bg-destructive/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-destructive tabular-nums">
                {unreadCount} unread
              </span>
            ) : null}
          </div>

          {unreadCount > 0 ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-6 gap-1 px-2 text-[11px] text-muted-foreground hover:text-foreground"
              disabled={markAllAsRead.isPending}
              onClick={handleMarkAllAsRead}
            >
              <CheckCheck aria-hidden="true" className="h-3 w-3" />
              Mark all read
            </Button>
          ) : null}
        </div>

        <div className="max-h-80 overflow-y-auto">
          {isLoading ? (
            <div className="space-y-3 p-4">
              {Array.from({ length: 3 }, (_, idx) => (
                <div key={idx} className="space-y-1.5">
                  <Skeleton className="h-3.5 w-3/4" />
                  <Skeleton className="h-3 w-full" />
                  <Skeleton className="h-2.5 w-20" />
                </div>
              ))}
            </div>
          ) : isError ? (
            <div className="flex flex-col items-center justify-center gap-2 px-4 py-8 text-center">
              <Bell aria-hidden="true" className="h-7 w-7 text-destructive/60" />
              <p className="text-xs font-medium text-foreground">Failed to load notifications</p>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-7 gap-1.5 text-xs"
                onClick={() => void refetch()}
              >
                <RefreshCw aria-hidden="true" className="h-3 w-3" />
                Retry
              </Button>
            </div>
          ) : visibleItems.length === 0 ? (
            <div className="flex flex-col items-center justify-center px-4 py-10 text-center">
              <Bell aria-hidden="true" className="mb-2 h-7 w-7 text-muted-foreground/40" />
              <p className="text-xs font-medium text-foreground">You&apos;re all caught up</p>
              <p className="mt-0.5 text-[11px] text-muted-foreground">
                New system and EDI alerts will appear here.
              </p>
            </div>
          ) : (
            <ul className="divide-y divide-border/60">
              {visibleItems.map((notification) => (
                <NotificationBellItem
                  key={notification.id}
                  notification={notification}
                  onMarkAsRead={handleMarkAsRead}
                  disabled={markAsRead.isPending && markAsRead.variables === notification.id}
                />
              ))}
            </ul>
          )}
        </div>

        {onViewAll ? (
          <div className="border-t border-border bg-muted/20 p-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 w-full justify-between text-xs text-muted-foreground hover:text-foreground"
              onClick={handleViewAll}
            >
              <span>View all notifications</span>
              <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
            </Button>
          </div>
        ) : null}
      </PopoverContent>
    </Popover>
  );
}
