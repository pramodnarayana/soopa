import { InboundRouteFormPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/partners/$partnerId/inbound/new')({
  component: AddPartnerInboundRoutePage,
});

function AddPartnerInboundRoutePage() {
  const { partnerId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <InboundRouteFormPage
      partnerId={partnerId}
      onBack={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/inbound',
          params: { partnerId },
        })
      }
    />
  );
}
