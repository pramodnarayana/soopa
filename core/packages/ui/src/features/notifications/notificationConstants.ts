import { formatRelativeTime, formatUtcTimestamp } from '../../lib/date-time';
import { NotificationSeverity, type NotificationSeverityValue } from './api/notificationRepository';

export const NOTIFICATION_CHANNELS = ['EMAIL', 'IN_APP', 'SLACK'] as const;
export type NotificationChannel = (typeof NOTIFICATION_CHANNELS)[number];

const NOTIFICATION_CHANNEL_SET: ReadonlySet<string> = new Set(NOTIFICATION_CHANNELS);

export function isNotificationChannel(value: string): value is NotificationChannel {
  return NOTIFICATION_CHANNEL_SET.has(value);
}

export function toNotificationChannel(candidate?: string): NotificationChannel {
  if (candidate && isNotificationChannel(candidate)) {
    return candidate;
  }
  return 'IN_APP';
}

export interface NotificationChannelMeta {
  readonly value: NotificationChannel;
  readonly label: string;
  readonly description: string;
}

export const NOTIFICATION_CHANNEL_META: Readonly<
  Record<NotificationChannel, NotificationChannelMeta>
> = {
  EMAIL: {
    value: 'EMAIL',
    label: 'Email',
    description: 'Deliver formatted HTML and plain-text alerts to recipient inboxes.',
  },
  IN_APP: {
    value: 'IN_APP',
    label: 'In-App',
    description: 'Surface real-time alerts in the workspace notification bell and inbox.',
  },
  SLACK: {
    value: 'SLACK',
    label: 'Slack',
    description: 'Post structured alert messages to connected Slack channels.',
  },
};

export interface NotificationSeverityMeta {
  readonly value: NotificationSeverityValue;
  readonly label: string;
  readonly badgeClassName: string;
  readonly dotClassName: string;
  readonly sortWeight: number;
}

export const NOTIFICATION_SEVERITY_META: Readonly<
  Record<NotificationSeverityValue, NotificationSeverityMeta>
> = {
  [NotificationSeverity.URGENT]: {
    value: NotificationSeverity.URGENT,
    label: 'Urgent',
    badgeClassName: 'border-destructive/30 bg-destructive/10 text-destructive',
    dotClassName: 'bg-destructive',
    sortWeight: 3,
  },
  [NotificationSeverity.HIGH]: {
    value: NotificationSeverity.HIGH,
    label: 'High',
    badgeClassName:
      'border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[var(--status-warning-fg)]',
    dotClassName: 'bg-amber-500',
    sortWeight: 2,
  },
  [NotificationSeverity.INFO]: {
    value: NotificationSeverity.INFO,
    label: 'Info',
    badgeClassName: 'border-border bg-muted/60 text-muted-foreground',
    dotClassName: 'bg-sky-500',
    sortWeight: 1,
  },
};

export function getNotificationSeverityMeta(
  severity: NotificationSeverityValue,
): NotificationSeverityMeta {
  return (
    NOTIFICATION_SEVERITY_META[severity] ?? NOTIFICATION_SEVERITY_META[NotificationSeverity.INFO]
  );
}

export function formatUnreadBadgeCount(unreadCount: number): string {
  if (unreadCount <= 0) return '';
  return unreadCount > 99 ? '99+' : String(unreadCount);
}

export const formatRelativeNotificationTime = formatRelativeTime;
export const formatUtcNotificationTimestamp = formatUtcTimestamp;

export const DEFAULT_JINJA_TEMPLATE = `Hello {{ user_name }},

{% if event_type == "invoice.payment_failed" %}
Your payment of {{ amount }} has failed. Please update your payment details.
{% else %}
You have a new notification regarding your account.
{% endif %}

Regards,
The Soopa Team`;

export const DEFAULT_MOCK_PAYLOAD_JSON = `{
  "user_name": "Alice",
  "event_type": "invoice.payment_failed",
  "amount": "$500"
}`;

export type PreferenceRuleValidationResult =
  | {
      readonly valid: true;
      readonly eventType: string;
      readonly channels: readonly NotificationChannel[];
    }
  | { readonly valid: false; readonly error: string };

export function validatePreferenceRuleInput(
  rawEventType: string,
  channels: ReadonlySet<NotificationChannel>,
): PreferenceRuleValidationResult {
  const eventType = rawEventType.trim();
  if (!eventType) {
    return { valid: false, error: 'Event type is required (e.g. edi.transaction.failed).' };
  }
  if (channels.size === 0) {
    return { valid: false, error: 'Select at least one delivery channel.' };
  }
  const ordered = NOTIFICATION_CHANNELS.filter((ch) => channels.has(ch));
  return { valid: true, eventType, channels: ordered };
}

export type TemplateValidationResult =
  | {
      readonly valid: true;
      readonly name: string;
      readonly eventType: string;
      readonly subject: string | null;
      readonly body: string;
    }
  | { readonly valid: false; readonly error: string };

export function validateTemplateInput(
  rawName: string,
  rawEventType: string,
  rawSubject: string,
  rawBody: string,
  channel: NotificationChannel,
): TemplateValidationResult {
  const name = rawName.trim();
  if (!name) {
    return { valid: false, error: 'Template name is required.' };
  }
  const eventType = rawEventType.trim();
  if (!eventType) {
    return { valid: false, error: 'Event type is required.' };
  }
  if (!rawBody.trim()) {
    return { valid: false, error: 'Template body cannot be empty.' };
  }
  const trimmedSubject = rawSubject.trim();
  return {
    valid: true,
    name,
    eventType,
    subject: channel === 'EMAIL' && trimmedSubject.length > 0 ? trimmedSubject : null,
    body: rawBody,
  };
}

export function parseMockPayloadJson(raw: string): Record<string, unknown> | null {
  try {
    const parsed: unknown = JSON.parse(raw);
    if (parsed !== null && typeof parsed === 'object' && !Array.isArray(parsed)) {
      return parsed as Record<string, unknown>;
    }
    return null;
  } catch {
    return null;
  }
}
