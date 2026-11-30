import { ConnectionsPanel } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/partners/$partnerId/connections/')(
  {
    component: PartnerConnectionsRoute,
  },
);

function PartnerConnectionsRoute() {
  const { partnerId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <ConnectionsPanel
      partnerId={partnerId}
      onAddConnection={(protocol) =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/connections/new',
          params: { partnerId },
          search: { protocol },
        })
      }
      onEditConnection={(connectionId) =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/connections/$connectionId/edit',
          params: { partnerId, connectionId },
        })
      }
      onRotateRemoteCert={(connectionId) =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/connections/$connectionId/rotate-certificate',
          params: { partnerId, connectionId },
        })
      }
    />
  );
}
