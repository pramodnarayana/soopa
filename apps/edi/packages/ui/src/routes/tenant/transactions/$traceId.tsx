import { createRoute, useParams, useRouter } from '@tanstack/react-router';
import {
  TransactionDetailPage,
  type TransactionDetailPageProps,
} from '../../../features/transactions/components/TransactionDetailPage';
import { Route as transactionsRoute } from './index';

export const Route = createRoute({
  getParentRoute: () => transactionsRoute,
  path: '$traceId',
  component: TracePageWrapper,
});

function TracePageWrapper() {
  const { traceId } = useParams({ from: Route.id });
  const router = useRouter();
  return (
    <TransactionDetailPage
      traceId={traceId}
      onBack={() => router.history.back()}
      onTraceClick={(targetTraceId) =>
        void router.navigate({
          to: '/tenant/transactions/$traceId',
          params: { traceId: targetTraceId },
        })
      }
    />
  );
}

export { TransactionDetailPage, type TransactionDetailPageProps };
