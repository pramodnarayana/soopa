import { AddConnectionPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

interface AddConnectionSearch {
  readonly protocol?: 'AS2' | 'SFTP';
}

export const Route = createFileRoute(
  '/_authenticated/tenant/edi/partners/$partnerId/connections/new',
)({
  validateSearch: (search: Record<string, unknown>): AddConnectionSearch => {
    const raw = search.protocol;
    return {
      protocol: raw === 'SFTP' ? 'SFTP' : raw === 'AS2' ? 'AS2' : undefined,
    };
  },
  component: AddConnectionRoute,
});

function AddConnectionRoute() {
  const { partnerId } = Route.useParams();
  const { protocol } = Route.useSearch();
  const navigate = useNavigate();

  return (
    <AddConnectionPage
      partnerId={partnerId}
      defaultProtocol={protocol ?? 'AS2'}
      onBack={() =>
        void navigate({
          to: '/tenant/edi/partners/$partnerId/connections',
          params: { partnerId },
        })
      }
    />
  );
}
