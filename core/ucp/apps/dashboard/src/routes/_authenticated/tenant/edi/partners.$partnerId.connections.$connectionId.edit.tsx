import { EditConnectionPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute(
  '/_authenticated/tenant/edi/partners/$partnerId/connections/$connectionId/edit',
)({
  component: EditPartnerConnectionRoutePage,
});

function EditPartnerConnectionRoutePage() {
  const { partnerId, connectionId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <EditConnectionPage
      partnerId={partnerId}
      connectionId={connectionId}
      onBack={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/connections',
          params: { partnerId },
        })
      }
      onRotateRemoteCert={(connId) =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/connections/$connectionId/rotate-certificate',
          params: { partnerId, connectionId: connId },
        })
      }
    />
  );
}
