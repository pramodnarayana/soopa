import { AccountFormPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/partners/$partnerId/accounts/new')(
  {
    component: AddPartnerAccountRoutePage,
  },
);

function AddPartnerAccountRoutePage() {
  const { partnerId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <AccountFormPage
      partnerId={partnerId}
      onBack={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId',
          params: { partnerId },
        })
      }
    />
  );
}
