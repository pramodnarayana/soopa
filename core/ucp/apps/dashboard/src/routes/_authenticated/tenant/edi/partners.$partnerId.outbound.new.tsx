import { OutboundRouteFormPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/partners/$partnerId/outbound/new')(
  {
    component: AddPartnerOutboundRoutePage,
  },
);

function AddPartnerOutboundRoutePage() {
  const { partnerId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <OutboundRouteFormPage
      partnerId={partnerId}
      onBack={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/outbound',
          params: { partnerId },
        })
      }
    />
  );
}
