import { EnvelopeFormPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute(
  '/_authenticated/tenant/edi/partners/$partnerId/envelopes/$envelopeId/edit',
)({
  component: EditPartnerEnvelopeRoutePage,
});

function EditPartnerEnvelopeRoutePage() {
  const { partnerId, envelopeId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <EnvelopeFormPage
      partnerId={partnerId}
      envelopeId={envelopeId}
      onBack={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/envelopes',
          params: { partnerId },
        })
      }
    />
  );
}
