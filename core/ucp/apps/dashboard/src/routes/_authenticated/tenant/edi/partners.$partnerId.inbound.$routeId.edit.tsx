import { InboundRouteFormPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute(
  '/_authenticated/tenant/edi/partners/$partnerId/inbound/$routeId/edit',
)({
  component: EditPartnerInboundRoutePage,
});

function EditPartnerInboundRoutePage() {
  const { partnerId, routeId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <InboundRouteFormPage
      partnerId={partnerId}
      routeId={routeId}
      onBack={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/inbound',
          params: { partnerId },
        })
      }
    />
  );
}
