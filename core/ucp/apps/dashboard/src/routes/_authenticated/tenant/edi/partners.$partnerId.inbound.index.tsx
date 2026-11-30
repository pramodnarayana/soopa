import { InboundPanel } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/partners/$partnerId/inbound/')({
  component: PartnerInboundRoute,
});

function PartnerInboundRoute() {
  const { partnerId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <InboundPanel
      partnerId={partnerId}
      onAddInboundRoute={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/inbound/new',
          params: { partnerId },
        })
      }
      onEditInboundRoute={(routeId) =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/inbound/$routeId/edit',
          params: { partnerId, routeId },
        })
      }
    />
  );
}
