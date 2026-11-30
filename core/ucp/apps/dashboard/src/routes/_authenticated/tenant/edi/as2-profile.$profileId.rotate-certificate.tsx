import { RotateLocalCertPage } from '@soopa/edi-ui';
import { createFileRoute, useNavigate } from '@tanstack/react-router';

interface RotateCertSearch {
  readonly station?: string;
}

export const Route = createFileRoute(
  '/_authenticated/tenant/edi/as2-profile/$profileId/rotate-certificate',
)({
  validateSearch: (search: Record<string, unknown>): RotateCertSearch => {
    const raw = search.station;
    return {
      station: typeof raw === 'string' && raw.trim() ? raw.trim() : undefined,
    };
  },
  component: RotateLocalCertRoute,
});

function RotateLocalCertRoute() {
  const { profileId } = Route.useParams();
  const { station } = Route.useSearch();
  const navigate = useNavigate();

  return (
    <RotateLocalCertPage
      profileId={profileId}
      onBack={() =>
        void navigate({
          to: '/tenant/edi/as2-profile',
          search: station ? { station } : {},
        })
      }
    />
  );
}
