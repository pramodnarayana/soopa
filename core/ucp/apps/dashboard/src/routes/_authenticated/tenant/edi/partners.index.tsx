import { TradingPartnersPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/partners/')({
  component: TradingPartnersRoute,
});

function TradingPartnersRoute() {
  const navigate = useNavigate();

  return (
    <TradingPartnersPage
      onAddPartner={() => void navigate({ to: '/tenant/edi/partners/new' })}
      onSelectPartner={(partnerId) =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId',
          params: { partnerId },
        })
      }
      onAddConnection={(partnerId, protocol) =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/connections/new',
          params: { partnerId },
          search: { protocol },
        })
      }
    />
  );
}
