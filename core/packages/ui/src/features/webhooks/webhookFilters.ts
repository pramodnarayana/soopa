import {
  type FacetedFilterOption,
  matchesFacet,
} from '../../components/ui/data-table-faceted-filter';
import type { Webhook } from './types';

export type WebhookStatusValue = 'ACTIVE' | 'INACTIVE';

export interface WebhookFilterCriteria {
  readonly searchQuery: string;
  readonly statusFilter: ReadonlySet<string>;
}

export function buildWebhookStatusOptions(
  webhooks: readonly Webhook[],
): readonly FacetedFilterOption[] {
  let activeCount = 0;
  let inactiveCount = 0;
  for (const webhook of webhooks) {
    if (webhook.active) activeCount += 1;
    else inactiveCount += 1;
  }
  return [
    { value: 'ACTIVE', label: 'Active', count: activeCount },
    { value: 'INACTIVE', label: 'Inactive', count: inactiveCount },
  ];
}

export function filterWebhooks(
  webhooks: readonly Webhook[],
  criteria: WebhookFilterCriteria,
): readonly Webhook[] {
  const query = criteria.searchQuery.trim().toLowerCase();
  return webhooks.filter((webhook) => {
    const statusValue: WebhookStatusValue = webhook.active ? 'ACTIVE' : 'INACTIVE';
    if (!matchesFacet(criteria.statusFilter, statusValue)) {
      return false;
    }
    if (!query) return true;
    return webhook.name.toLowerCase().includes(query) || webhook.url.toLowerCase().includes(query);
  });
}

export function formatWebhookSummary(webhooks: readonly Webhook[]): string | undefined {
  if (webhooks.length === 0) return undefined;
  const activeCount = webhooks.filter((w) => w.active).length;
  const noun = webhooks.length === 1 ? 'endpoint' : 'endpoints';
  return `${webhooks.length} ${noun} · ${activeCount} active`;
}

export interface WebhookValidationResult {
  readonly valid: boolean;
  readonly name: string;
  readonly url: string;
  readonly error: string | null;
}

export function validateWebhookInput(rawName: string, rawUrl: string): WebhookValidationResult {
  const name = rawName.trim();
  const url = rawUrl.trim();
  if (!name) {
    return { valid: false, name, url, error: 'Webhook name is required.' };
  }
  if (!url) {
    return { valid: false, name, url, error: 'Endpoint URL is required.' };
  }
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
      return {
        valid: false,
        name,
        url,
        error: 'Endpoint URL must start with https:// or http://.',
      };
    }
  } catch {
    return { valid: false, name, url, error: 'Enter a valid HTTP or HTTPS URL.' };
  }
  return { valid: true, name, url, error: null };
}
