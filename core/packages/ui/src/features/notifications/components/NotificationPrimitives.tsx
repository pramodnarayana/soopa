import { AlertTriangle, Bell, Info, Mail, MessageSquare, ShieldAlert } from 'lucide-react';
import { Badge } from '../../../components/ui/badge';
import {
  NotificationSeverity,
  type NotificationSeverityValue,
} from '../api/notificationRepository';
import {
  getNotificationSeverityMeta,
  NOTIFICATION_CHANNEL_META,
  type NotificationChannel,
  toNotificationChannel,
} from '../notificationConstants';

export function NotificationChannelIcon({
  channel,
  className = 'h-3.5 w-3.5',
}: {
  readonly channel: NotificationChannel;
  readonly className?: string;
}) {
  switch (channel) {
    case 'EMAIL':
      return <Mail aria-hidden="true" className={className} />;
    case 'SLACK':
      return <MessageSquare aria-hidden="true" className={className} />;
    case 'IN_APP':
      return <Bell aria-hidden="true" className={className} />;
  }
}

export function NotificationChannelBadge({ channel }: { readonly channel: string }) {
  const normalized = toNotificationChannel(channel);
  const meta = NOTIFICATION_CHANNEL_META[normalized];
  return (
    <Badge
      variant="outline"
      className="inline-flex items-center gap-1 border-border bg-muted/50 font-medium text-foreground"
    >
      <NotificationChannelIcon channel={normalized} className="h-3 w-3 text-muted-foreground" />
      <span>{meta.label}</span>
    </Badge>
  );
}

export function NotificationSeverityBadge({
  severity,
}: {
  readonly severity: NotificationSeverityValue;
}) {
  const meta = getNotificationSeverityMeta(severity);
  const Icon =
    severity === NotificationSeverity.URGENT
      ? ShieldAlert
      : severity === NotificationSeverity.HIGH
        ? AlertTriangle
        : Info;

  return (
    <Badge
      variant="outline"
      className={`inline-flex items-center gap-1 font-medium ${meta.badgeClassName}`}
    >
      <Icon aria-hidden="true" className="h-3 w-3 shrink-0" />
      <span>{meta.label}</span>
    </Badge>
  );
}
