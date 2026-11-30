import type { FacetedFilterOption } from '../../components/ui/data-table-faceted-filter';
import type {
  NotificationPreference,
  NotificationTemplate,
} from './api/notificationConfigRepository';
import { type InAppNotification, NotificationSeverity } from './api/notificationRepository';
import {
  NOTIFICATION_CHANNEL_META,
  NOTIFICATION_CHANNELS,
  NOTIFICATION_SEVERITY_META,
} from './notificationConstants';

export const NOTIFICATION_READ_STATUS = {
  UNREAD: 'unread',
  READ: 'read',
} as const;

export const TEMPLATE_ACTIVE_STATUS = {
  ACTIVE: 'active',
  INACTIVE: 'inactive',
} as const;

// ─── Inbox Filters ───────────────────────────────────────────────────────────

export interface NotificationFilterCriteria {
  readonly searchQuery: string;
  readonly readStatusFilter: ReadonlySet<string>;
  readonly severityFilter: ReadonlySet<string>;
}

export function buildNotificationReadStatusOptions(
  notifications: readonly InAppNotification[],
): readonly FacetedFilterOption[] {
  let unread = 0;
  let read = 0;
  for (const item of notifications) {
    if (item.is_read) {
      read += 1;
    } else {
      unread += 1;
    }
  }
  return [
    { value: NOTIFICATION_READ_STATUS.UNREAD, label: 'Unread', count: unread },
    { value: NOTIFICATION_READ_STATUS.READ, label: 'Read', count: read },
  ];
}

export function buildNotificationSeverityOptions(
  notifications: readonly InAppNotification[],
): readonly FacetedFilterOption[] {
  const counts: Record<string, number> = {
    [NotificationSeverity.URGENT]: 0,
    [NotificationSeverity.HIGH]: 0,
    [NotificationSeverity.INFO]: 0,
  };
  for (const item of notifications) {
    counts[item.severity] = (counts[item.severity] ?? 0) + 1;
  }
  return [NotificationSeverity.URGENT, NotificationSeverity.HIGH, NotificationSeverity.INFO].map(
    (severity) => ({
      value: severity,
      label: NOTIFICATION_SEVERITY_META[severity].label,
      count: counts[severity] ?? 0,
    }),
  );
}

export function filterNotifications(
  notifications: readonly InAppNotification[],
  criteria: NotificationFilterCriteria,
): InAppNotification[] {
  const query = criteria.searchQuery.trim().toLowerCase();
  return notifications.filter((item) => {
    if (criteria.readStatusFilter.size > 0) {
      const readKey = item.is_read
        ? NOTIFICATION_READ_STATUS.READ
        : NOTIFICATION_READ_STATUS.UNREAD;
      if (!criteria.readStatusFilter.has(readKey)) {
        return false;
      }
    }
    if (criteria.severityFilter.size > 0 && !criteria.severityFilter.has(item.severity)) {
      return false;
    }
    if (query.length > 0) {
      const matchesTitle = item.title.toLowerCase().includes(query);
      const matchesBody = item.body.toLowerCase().includes(query);
      const matchesId = item.id.toLowerCase().includes(query);
      if (!matchesTitle && !matchesBody && !matchesId) {
        return false;
      }
    }
    return true;
  });
}

export function formatInboxSummary(notifications: readonly InAppNotification[]): string {
  const total = notifications.length;
  const unread = notifications.filter((n) => !n.is_read).length;
  if (total === 0) {
    return 'All caught up — no notifications yet.';
  }
  const noun = total === 1 ? 'notification' : 'notifications';
  return `${total} ${noun} · ${unread} unread`;
}

// ─── Preference Filters ──────────────────────────────────────────────────────

export interface PreferenceFilterCriteria {
  readonly searchQuery: string;
  readonly channelFilter: ReadonlySet<string>;
}

export function buildPreferenceChannelOptions(
  preferences: readonly NotificationPreference[],
): readonly FacetedFilterOption[] {
  const counts: Record<string, number> = {};
  for (const pref of preferences) {
    for (const ch of pref.channels) {
      counts[ch] = (counts[ch] ?? 0) + 1;
    }
  }
  return NOTIFICATION_CHANNELS.map((ch) => ({
    value: ch,
    label: NOTIFICATION_CHANNEL_META[ch].label,
    count: counts[ch] ?? 0,
  }));
}

export function filterPreferences(
  preferences: readonly NotificationPreference[],
  criteria: PreferenceFilterCriteria,
): NotificationPreference[] {
  const query = criteria.searchQuery.trim().toLowerCase();
  return preferences.filter((pref) => {
    if (criteria.channelFilter.size > 0) {
      const hasChannel = pref.channels.some((ch) => criteria.channelFilter.has(ch));
      if (!hasChannel) {
        return false;
      }
    }
    if (query.length > 0 && !pref.event_type.toLowerCase().includes(query)) {
      return false;
    }
    return true;
  });
}

export function formatPreferencesSummary(preferences: readonly NotificationPreference[]): string {
  const total = preferences.length;
  if (total === 0) {
    return 'Route platform and EDI events to Email, In-App, and Slack delivery channels.';
  }
  const noun = total === 1 ? 'routing rule' : 'routing rules';
  return `${total} ${noun} configured across delivery channels`;
}

// ─── Template Filters ────────────────────────────────────────────────────────

export interface TemplateFilterCriteria {
  readonly searchQuery: string;
  readonly channelFilter: ReadonlySet<string>;
  readonly statusFilter: ReadonlySet<string>;
}

export function buildTemplateChannelOptions(
  templates: readonly NotificationTemplate[],
): readonly FacetedFilterOption[] {
  const counts: Record<string, number> = {};
  for (const tmpl of templates) {
    counts[tmpl.channel] = (counts[tmpl.channel] ?? 0) + 1;
  }
  return NOTIFICATION_CHANNELS.map((ch) => ({
    value: ch,
    label: NOTIFICATION_CHANNEL_META[ch].label,
    count: counts[ch] ?? 0,
  }));
}

export function buildTemplateStatusOptions(
  templates: readonly NotificationTemplate[],
): readonly FacetedFilterOption[] {
  let active = 0;
  let inactive = 0;
  for (const tmpl of templates) {
    if (tmpl.is_active) {
      active += 1;
    } else {
      inactive += 1;
    }
  }
  return [
    { value: TEMPLATE_ACTIVE_STATUS.ACTIVE, label: 'Active', count: active },
    { value: TEMPLATE_ACTIVE_STATUS.INACTIVE, label: 'Inactive', count: inactive },
  ];
}

export function filterTemplates(
  templates: readonly NotificationTemplate[],
  criteria: TemplateFilterCriteria,
): NotificationTemplate[] {
  const query = criteria.searchQuery.trim().toLowerCase();
  return templates.filter((tmpl) => {
    if (criteria.channelFilter.size > 0 && !criteria.channelFilter.has(tmpl.channel)) {
      return false;
    }
    if (criteria.statusFilter.size > 0) {
      const statusKey = tmpl.is_active
        ? TEMPLATE_ACTIVE_STATUS.ACTIVE
        : TEMPLATE_ACTIVE_STATUS.INACTIVE;
      if (!criteria.statusFilter.has(statusKey)) {
        return false;
      }
    }
    if (query.length > 0) {
      const matchesName = tmpl.name.toLowerCase().includes(query);
      const matchesEvent = tmpl.event_type.toLowerCase().includes(query);
      if (!matchesName && !matchesEvent) {
        return false;
      }
    }
    return true;
  });
}

export function formatTemplatesSummary(templates: readonly NotificationTemplate[]): string {
  const total = templates.length;
  if (total === 0) {
    return 'Author and preview Jinja2 templates for each event type and delivery channel.';
  }
  const active = templates.filter((t) => t.is_active).length;
  const noun = total === 1 ? 'template' : 'templates';
  return `${total} ${noun} · ${active} active`;
}
