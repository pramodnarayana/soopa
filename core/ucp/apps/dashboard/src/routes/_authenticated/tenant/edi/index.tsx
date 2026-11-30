import { type DashboardTransactionsFilter, EdiDashboardPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/')({
  component: EdiDashboard,
});

/**
 * Tenant EDI Operations Dashboard route.
 *
 * The subscription guard and EdiUIProvider live in the parent layout (edi.tsx).
 */
function EdiDashboard() {
  const navigate = useNavigate();

  const handleViewTransactions = (filter?: DashboardTransactionsFilter) => {
    void navigate({
      to: '/tenant/edi/transactions',
      search: {
        status: filter?.statuses?.[0],
        direction: filter?.directions?.[0],
        transactionType: filter?.transactionTypes?.[0],
        timeRange: filter?.timeRange,
        createdAfter: filter?.createdAfter,
        createdBefore: filter?.createdBefore,
      },
    });
  };

  return (
    <EdiDashboardPage
      onViewTransactions={handleViewTransactions}
      onTraceClick={(traceId) =>
        void navigate({ to: '/tenant/edi/transactions/$traceId', params: { traceId } })
      }
      getTraceHref={(traceId) => `/tenant/edi/transactions/${traceId}`}
    />
  );
}
