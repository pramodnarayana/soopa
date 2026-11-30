import { PartnerAccountsPanel } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/partners/$partnerId/')({
  component: PartnerAccountsRoute,
});

function PartnerAccountsRoute() {
  const { partnerId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <PartnerAccountsPanel
      partnerId={partnerId}
      onAddAccount={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/accounts/new',
          params: { partnerId },
        })
      }
      onEditAccount={(accountId) =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/accounts/$accountId/edit',
          params: { partnerId, accountId },
        })
      }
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
