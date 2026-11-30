import { RotateRemoteCertPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute(
  '/_authenticated/tenant/edi/partners/$partnerId/connections/$connectionId/rotate-certificate',
)({
  component: RotateRemoteCertRoute,
});

function RotateRemoteCertRoute() {
  const { partnerId, connectionId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <RotateRemoteCertPage
      partnerId={partnerId}
      connectionId={connectionId}
      onBack={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/connections',
          params: { partnerId },
        })
      }
    />
  );
}
