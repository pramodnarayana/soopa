import { OutboundRouteFormPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute(
  '/_authenticated/tenant/edi/partners/$partnerId/outbound/$routeId/edit',
)({
  component: EditPartnerOutboundRoutePage,
});

function EditPartnerOutboundRoutePage() {
  const { partnerId, routeId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <OutboundRouteFormPage
      partnerId={partnerId}
      routeId={routeId}
      onBack={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/outbound',
          params: { partnerId },
        })
      }
    />
  );
}
