import { EnvelopesPanel } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/partners/$partnerId/envelopes/')({
  component: PartnerEnvelopesRoute,
});

function PartnerEnvelopesRoute() {
  const { partnerId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <EnvelopesPanel
      partnerId={partnerId}
      onAddEnvelope={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/envelopes/new',
          params: { partnerId },
        })
      }
      onEditEnvelope={(envelopeId) =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/envelopes/$envelopeId/edit',
          params: { partnerId, envelopeId },
        })
      }
    />
  );
}
