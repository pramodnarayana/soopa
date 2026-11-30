import {
  type FacetedFilterOption,
  matchesFacet,
} from '../../components/ui/data-table-faceted-filter';
import type { ApiToken } from './types';

export { formatRelativeUtc } from '../../lib/date-time';

export type ApiTokenStatusValue = 'ACTIVE' | 'INACTIVE';

export interface ApiTokenFilterCriteria {
  readonly searchQuery: string;
  readonly statusFilter: ReadonlySet<string>;
}

export function buildApiTokenStatusOptions(
  tokens: readonly ApiToken[],
): readonly FacetedFilterOption[] {
  let activeCount = 0;
  let inactiveCount = 0;
  for (const token of tokens) {
    if (token.active) activeCount += 1;
    else inactiveCount += 1;
  }
  return [
    { value: 'ACTIVE', label: 'Active', count: activeCount },
    { value: 'INACTIVE', label: 'Inactive', count: inactiveCount },
  ];
}

export function filterApiTokens(
  tokens: readonly ApiToken[],
  criteria: ApiTokenFilterCriteria,
): readonly ApiToken[] {
  const query = criteria.searchQuery.trim().toLowerCase();
  return tokens.filter((token) => {
    const statusValue: ApiTokenStatusValue = token.active ? 'ACTIVE' : 'INACTIVE';
    if (!matchesFacet(criteria.statusFilter, statusValue)) {
      return false;
    }
    if (!query) return true;
    return (
      token.name.toLowerCase().includes(query) ||
      token.client_id.toLowerCase().includes(query) ||
      (token.scopes ?? []).some((scope) => scope.toLowerCase().includes(query))
    );
  });
}

export function formatApiTokenSummary(tokens: readonly ApiToken[]): string | undefined {
  if (tokens.length === 0) return undefined;
  const activeCount = tokens.filter((t) => t.active).length;
  const noun = tokens.length === 1 ? 'token' : 'tokens';
  return `${tokens.length} ${noun} · ${activeCount} active`;
}

export function extractTokenSecretSegment(combinedToken: string): string {
  const dotIndex = combinedToken.indexOf('.');
  if (dotIndex === -1) return '';
  return combinedToken.slice(dotIndex + 1);
}
