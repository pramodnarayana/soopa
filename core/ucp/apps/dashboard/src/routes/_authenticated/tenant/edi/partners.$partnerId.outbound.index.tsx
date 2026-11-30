import { OutboundPanel } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/partners/$partnerId/outbound/')({
  component: PartnerOutboundRoute,
});

function PartnerOutboundRoute() {
  const { partnerId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <OutboundPanel
      partnerId={partnerId}
      onAddConnection={(protocol) =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/connections/new',
          params: { partnerId },
          search: { protocol },
        })
      }
      onAddOutboundRoute={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/outbound/new',
          params: { partnerId },
        })
      }
      onEditOutboundRoute={(routeId) =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/outbound/$routeId/edit',
          params: { partnerId, routeId },
        })
      }
    />
  );
}
