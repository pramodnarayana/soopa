import { CreateConnectionPage, parseIpCreateConnectionSearchParams } from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';
import { useCallback } from 'react';

export const Route = createFileRoute('/_authenticated/tenant/ip/connections/new')({
  validateSearch: parseIpCreateConnectionSearchParams,
  component: IpCreateConnectionRoute,
});

function IpCreateConnectionRoute() {
  const { appId } = Route.useSearch();
  const navigate = Route.useNavigate();

  const handleAppIdChange = useCallback(
    (nextAppId: string | undefined) => {
      void navigate({
        search: { appId: nextAppId },
        replace: true,
      });
    },
    [navigate],
  );

  return <CreateConnectionPage initialAppId={appId} onAppIdChange={handleAppIdChange} />;
}
