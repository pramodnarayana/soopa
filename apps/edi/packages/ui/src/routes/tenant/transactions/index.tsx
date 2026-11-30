import { createRoute, useNavigate } from '@tanstack/react-router';
import {
  TransactionsPage,
  type TransactionsPageProps,
} from '../../../features/transactions/components/TransactionsPage';
import { Route as tenantRoute } from '../../tenant';

export const Route = createRoute({
  getParentRoute: () => tenantRoute,
  path: 'transactions',
  component: TransactionsRouteWrapper,
});

function TransactionsRouteWrapper() {
  const navigate = useNavigate();
  return (
    <TransactionsPage
      onTraceClick={(traceId) =>
        void navigate({ to: '/tenant/transactions/$traceId', params: { traceId } })
      }
      getTraceHref={(traceId) => `/tenant/transactions/${traceId}`}
    />
  );
}

export { TransactionsPage, type TransactionsPageProps };
