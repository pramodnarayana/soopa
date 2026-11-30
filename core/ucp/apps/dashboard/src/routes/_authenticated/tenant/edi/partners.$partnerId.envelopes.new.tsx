import { EnvelopeFormPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute(
  '/_authenticated/tenant/edi/partners/$partnerId/envelopes/new',
)({
  component: AddPartnerEnvelopeRoutePage,
});

function AddPartnerEnvelopeRoutePage() {
  const { partnerId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <EnvelopeFormPage
      partnerId={partnerId}
      onBack={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/envelopes',
          params: { partnerId },
        })
      }
    />
  );
}
