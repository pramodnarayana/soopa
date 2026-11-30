import { PartnerSettingsPanel } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/partners/$partnerId/settings')({
  component: PartnerSettingsRoute,
});

function PartnerSettingsRoute() {
  const { partnerId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <PartnerSettingsPanel
      partnerId={partnerId}
      onDeleted={() => void navigate({ to: '/tenant/edi/partners' })}
    />
  );
}
