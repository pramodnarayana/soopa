import { describe, expect, it } from 'vitest';
import {
  type NotificationPreference,
  type NotificationTemplate,
  toUpsertTemplateInput,
  upsertTemplateInCache,
} from '../features/notifications/api/useNotificationConfig';
import {
  type InAppNotification,
  NotificationSeverity,
  setNotificationReadInCache,
} from '../features/notifications/api/useNotifications';
import {
  formatUnreadBadgeCount,
  parseMockPayloadJson,
  toNotificationChannel,
  validatePreferenceRuleInput,
  validateTemplateInput,
} from '../features/notifications/notificationConstants';
import {
  buildNotificationReadStatusOptions,
  buildNotificationSeverityOptions,
  buildPreferenceChannelOptions,
  buildTemplateChannelOptions,
  buildTemplateStatusOptions,
  filterNotifications,
  filterPreferences,
  filterTemplates,
  formatInboxSummary,
  formatPreferencesSummary,
  formatTemplatesSummary,
  NOTIFICATION_READ_STATUS,
  TEMPLATE_ACTIVE_STATUS,
} from '../features/notifications/notificationFilters';
import { ok } from '../network';

const SAMPLE_NOTIFICATIONS: readonly InAppNotification[] = [
  {
    id: 'ntf_1',
    title: 'AS2 Delivery Failed',
    body: 'Partner Acme rejected MDN signature.',
    severity: NotificationSeverity.URGENT,
    is_read: false,
    created_at: '2026-11-30T10:00:00Z',
  },
  {
    id: 'ntf_2',
    title: 'Certificate Expiring Soon',
    body: 'Production AS2 cert expires in 14 days.',
    severity: NotificationSeverity.HIGH,
    is_read: false,
    created_at: '2026-11-30T09:00:00Z',
  },
  {
    id: 'ntf_3',
    title: 'Partner Onboarded',
    body: 'Global Logistics connection verified.',
    severity: NotificationSeverity.INFO,
    is_read: true,
    created_at: '2026-11-29T12:00:00Z',
  },
];

const SAMPLE_PREFERENCES: readonly NotificationPreference[] = [
  {
    id: 'pref_1',
    tenant_id: 'tnt_1',
    event_type: 'edi.transaction.failed',
    channels: ['EMAIL', 'IN_APP', 'SLACK'],
  },
  {
    id: 'pref_2',
    tenant_id: 'tnt_1',
    event_type: 'edi.certificate.expiring',
    channels: ['EMAIL'],
  },
];

const SAMPLE_TEMPLATES: readonly NotificationTemplate[] = [
  {
    id: 'tmpl_1',
    tenant_id: 'tnt_1',
    name: 'EDI Failure Email',
    event_type: 'edi.transaction.failed',
    channel: 'EMAIL',
    subject_template: 'EDI {{ doc }} failed',
    body_template: '<p>Failed</p>',
    is_active: true,
  },
  {
    id: 'tmpl_2',
    tenant_id: 'tnt_1',
    name: 'Cert Expiry Slack',
    event_type: 'edi.certificate.expiring',
    channel: 'SLACK',
    subject_template: null,
    body_template: 'Certificate expiring soon',
    is_active: false,
  },
];

describe('notificationConstants', () => {
  it('caps unread badge count at 99+', () => {
    expect(formatUnreadBadgeCount(0)).toBe('');
    expect(formatUnreadBadgeCount(7)).toBe('7');
    expect(formatUnreadBadgeCount(99)).toBe('99');
    expect(formatUnreadBadgeCount(142)).toBe('99+');
  });

  it('normalizes channels safely with IN_APP fallback', () => {
    expect(toNotificationChannel('EMAIL')).toBe('EMAIL');
    expect(toNotificationChannel('SLACK')).toBe('SLACK');
    expect(toNotificationChannel('UNKNOWN')).toBe('IN_APP');
    expect(toNotificationChannel(undefined)).toBe('IN_APP');
  });

  it('rejects blank event type or empty channels on preference rule validation', () => {
    expect(validatePreferenceRuleInput('   ', new Set(['EMAIL'])).valid).toBe(false);
    expect(validatePreferenceRuleInput('edi.failed', new Set()).valid).toBe(false);
  });

  it('preserves canonical channel ordering on valid preference rule input', () => {
    expect(validatePreferenceRuleInput(' edi.failed ', new Set(['SLACK', 'EMAIL']))).toEqual({
      valid: true,
      eventType: 'edi.failed',
      channels: ['EMAIL', 'SLACK'],
    });
  });

  it('rejects missing required fields on template validation', () => {
    expect(validateTemplateInput('', 'edi.failed', '', 'Body', 'IN_APP').valid).toBe(false);
    expect(validateTemplateInput('Name', '  ', '', 'Body', 'IN_APP').valid).toBe(false);
    expect(validateTemplateInput('Name', 'edi.failed', '', '   ', 'IN_APP').valid).toBe(false);
  });

  it('strips subject for non-EMAIL channels while preserving it for EMAIL', () => {
    expect(validateTemplateInput(' Alert ', ' edi.failed ', ' Subj ', 'Hello', 'SLACK')).toEqual({
      valid: true,
      name: 'Alert',
      eventType: 'edi.failed',
      subject: null,
      body: 'Hello',
    });
    expect(validateTemplateInput(' Alert ', ' edi.failed ', ' Subj ', 'Hello', 'EMAIL')).toEqual({
      valid: true,
      name: 'Alert',
      eventType: 'edi.failed',
      subject: 'Subj',
      body: 'Hello',
    });
  });

  it('parses only JSON objects for mock template payloads', () => {
    expect(parseMockPayloadJson('{"user":"Alice"}')).toEqual({ user: 'Alice' });
    expect(parseMockPayloadJson('[1, 2, 3]')).toBeNull();
    expect(parseMockPayloadJson('{broken')).toBeNull();
  });
});

describe('notificationFilters', () => {
  it('filters inbox notifications by read status, severity, and search query', () => {
    expect(
      filterNotifications(SAMPLE_NOTIFICATIONS, {
        searchQuery: '',
        readStatusFilter: new Set([NOTIFICATION_READ_STATUS.UNREAD]),
        severityFilter: new Set([NotificationSeverity.URGENT]),
      }).map((n) => n.id),
    ).toEqual(['ntf_1']);

    expect(
      filterNotifications(SAMPLE_NOTIFICATIONS, {
        searchQuery: 'mdn',
        readStatusFilter: new Set(),
        severityFilter: new Set(),
      }).map((n) => n.id),
    ).toEqual(['ntf_1']);
  });

  it('builds inbox faceted counts and summary copy accurately', () => {
    expect(buildNotificationReadStatusOptions(SAMPLE_NOTIFICATIONS)).toEqual([
      { value: 'unread', label: 'Unread', count: 2 },
      { value: 'read', label: 'Read', count: 1 },
    ]);
    expect(buildNotificationSeverityOptions(SAMPLE_NOTIFICATIONS).map((o) => o.count)).toEqual([
      1, 1, 1,
    ]);
    expect(formatInboxSummary(SAMPLE_NOTIFICATIONS)).toBe('3 notifications · 2 unread');
    expect(formatInboxSummary([])).toBe('All caught up — no notifications yet.');
  });

  it('filters preferences by channel and event type', () => {
    expect(
      filterPreferences(SAMPLE_PREFERENCES, {
        searchQuery: 'cert',
        channelFilter: new Set(['EMAIL']),
      }).map((p) => p.id),
    ).toEqual(['pref_2']);
    expect(buildPreferenceChannelOptions(SAMPLE_PREFERENCES).map((o) => o.count)).toEqual([
      2, 1, 1,
    ]);
    expect(formatPreferencesSummary(SAMPLE_PREFERENCES)).toBe(
      '2 routing rules configured across delivery channels',
    );
  });

  it('filters templates by channel, active status, and query', () => {
    expect(
      filterTemplates(SAMPLE_TEMPLATES, {
        searchQuery: 'slack',
        channelFilter: new Set(['SLACK']),
        statusFilter: new Set([TEMPLATE_ACTIVE_STATUS.INACTIVE]),
      }).map((t) => t.id),
    ).toEqual(['tmpl_2']);
    expect(buildTemplateChannelOptions(SAMPLE_TEMPLATES).map((o) => o.count)).toEqual([1, 0, 1]);
    expect(buildTemplateStatusOptions(SAMPLE_TEMPLATES).map((o) => o.count)).toEqual([1, 1]);
    expect(formatTemplatesSummary(SAMPLE_TEMPLATES)).toBe('2 templates · 1 active');
  });
});

describe('optimistic notification cache updaters', () => {
  it('marks matching notification IDs as read or unread without mutating other items', () => {
    const updated = setNotificationReadInCache(
      ok([...SAMPLE_NOTIFICATIONS]),
      new Set(['ntf_1']),
      true,
    );
    expect(updated?.ok).toBe(true);
    if (updated?.ok) {
      expect(updated.value[0]?.is_read).toBe(true);
      expect(updated.value[1]?.is_read).toBe(false);
    }
  });

  it('optimistically updates matching template fields by (event_type, channel)', () => {
    const first = SAMPLE_TEMPLATES[0]!;
    const updated = upsertTemplateInCache(
      ok([...SAMPLE_TEMPLATES]),
      toUpsertTemplateInput(first, { is_active: false }),
    );
    expect(updated?.ok).toBe(true);
    if (updated?.ok) {
      expect(updated.value[0]?.is_active).toBe(false);
      expect(updated.value[1]?.is_active).toBe(false);
    }
  });

  it('projects NotificationTemplate to UpsertNotificationTemplateInput with overrides', () => {
    const first = SAMPLE_TEMPLATES[0]!;
    expect(toUpsertTemplateInput(first, { subject_template: null, is_active: false })).toEqual({
      name: first.name,
      event_type: first.event_type,
      channel: first.channel,
      subject_template: null,
      body_template: first.body_template,
      is_active: false,
    });
  });
});
