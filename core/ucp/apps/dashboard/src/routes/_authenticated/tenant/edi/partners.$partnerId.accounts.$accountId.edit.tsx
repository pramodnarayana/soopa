import { AccountFormPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute(
  '/_authenticated/tenant/edi/partners/$partnerId/accounts/$accountId/edit',
)({
  component: EditPartnerAccountRoutePage,
});

function EditPartnerAccountRoutePage() {
  const { partnerId, accountId } = Route.useParams();
  const navigate = useNavigate();

  return (
    <AccountFormPage
      partnerId={partnerId}
      accountId={accountId}
      onBack={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId',
          params: { partnerId },
        })
      }
    />
  );
}
