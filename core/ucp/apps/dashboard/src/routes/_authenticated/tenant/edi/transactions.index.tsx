import {
  parseTransactionsSearchParams,
  type TransactionsInitialFilters,
  TransactionsPage,
} from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';
import { useMemo } from 'react';

export const Route = createFileRoute('/_authenticated/tenant/edi/transactions/')({
  validateSearch: parseTransactionsSearchParams,
  component: TransactionsRoute,
});

function TransactionsRoute() {
  const navigate = useNavigate();
  const search = Route.useSearch();

  const initialFilters = useMemo<TransactionsInitialFilters | undefined>(() => {
    if (
      !search.status &&
      !search.direction &&
      !search.transactionType &&
      !search.timeRange &&
      !search.createdAfter &&
      !search.createdBefore
    ) {
      return undefined;
    }
    return {
      statuses: search.status ? [search.status] : undefined,
      directions: search.direction ? [search.direction] : undefined,
      transactionTypes: search.transactionType ? [search.transactionType] : undefined,
      timeRange: search.timeRange,
      createdAfter: search.createdAfter,
      createdBefore: search.createdBefore,
    };
  }, [
    search.createdAfter,
    search.createdBefore,
    search.direction,
    search.status,
    search.timeRange,
    search.transactionType,
  ]);

  const filterKey = `${search.status ?? ''}|${search.direction ?? ''}|${search.transactionType ?? ''}|${search.timeRange ?? ''}|${search.createdAfter ?? ''}|${search.createdBefore ?? ''}`;

  return (
    <TransactionsPage
      key={filterKey}
      initialFilters={initialFilters}
      onTraceClick={(traceId) =>
        void navigate({ to: '/tenant/edi/transactions/$traceId', params: { traceId } })
      }
      getTraceHref={(traceId) => `/tenant/edi/transactions/${traceId}`}
    />
  );
}
