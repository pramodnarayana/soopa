import { CreatePartnerPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/partners/new')({
  component: CreatePartnerRoute,
});

function CreatePartnerRoute() {
  const navigate = useNavigate();

  return (
    <CreatePartnerPage
      onBack={() => void navigate({ to: '/tenant/edi/partners' })}
      onCreated={(partnerId) =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId',
          params: { partnerId },
        })
      }
    />
  );
}
