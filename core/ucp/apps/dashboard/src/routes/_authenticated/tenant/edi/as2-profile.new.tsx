import { CreateLocalProfilePage, type PartnerEnvironment } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

interface NewStationSearch {
  readonly env?: PartnerEnvironment;
}

export const Route = createFileRoute('/_authenticated/tenant/edi/as2-profile/new')({
  validateSearch: (search: Record<string, unknown>): NewStationSearch => {
    const raw = search.env;
    return {
      env: raw === 'TEST' ? 'TEST' : raw === 'PROD' ? 'PROD' : undefined,
    };
  },
  component: CreateLocalProfileRoute,
});

function CreateLocalProfileRoute() {
  const navigate = useNavigate();
  const { env } = Route.useSearch();

  return (
    <CreateLocalProfilePage
      defaultEnvironment={env ?? 'PROD'}
      onBack={() =>
        void navigate({
          to: '/tenant/edi/as2-profile',
          search: env ? { station: env } : {},
        })
      }
      onCreated={(profileId) =>
        void navigate({
          to: '/tenant/edi/as2-profile',
          search: { station: profileId },
        })
      }
    />
  );
}
