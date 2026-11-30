import { MyAs2ProfilePage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

interface As2ProfileSearch {
  readonly station?: string;
}

export const Route = createFileRoute('/_authenticated/tenant/edi/as2-profile/')({
  validateSearch: (search: Record<string, unknown>): As2ProfileSearch => {
    const raw = search.station;
    return {
      station: typeof raw === 'string' && raw.trim() ? raw.trim() : undefined,
    };
  },
  component: MyAs2ProfileRoute,
});

function MyAs2ProfileRoute() {
  const navigate = useNavigate();
  const { station } = Route.useSearch();

  return (
    <MyAs2ProfilePage
      key={station ?? 'default'}
      initialStation={station}
      onAddCustomStation={(env) =>
        void navigate({
          to: '/tenant/edi/as2-profile/new',
          search: { env },
        })
      }
      onNewCertificate={(profileId, stationKey) =>
        void navigate({
          to: '/tenant/edi/as2-profile/$profileId/rotate-certificate',
          params: { profileId },
          search: { station: stationKey },
        })
      }
    />
  );
}
