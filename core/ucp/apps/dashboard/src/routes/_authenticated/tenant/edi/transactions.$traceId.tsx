import { TransactionDetailPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/transactions/$traceId')({
  component: TransactionDetailRoute,
});

function TransactionDetailRoute() {
  const { traceId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <TransactionDetailPage
      traceId={traceId}
      onBack={() => void navigate({ to: '/tenant/edi/transactions' })}
      onTraceClick={(targetTraceId) =>
        void navigate({
          to: '/tenant/edi/transactions/$traceId',
          params: { traceId: targetTraceId },
        })
      }
      onSelectPartner={(partnerId) =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId',
          params: { partnerId },
        })
      }
    />
  );
}
