import { IpTransformationsPage, parseIpTransformationsSearchParams } from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';
import { useCallback } from 'react';

export const Route = createFileRoute('/_authenticated/tenant/ip/transformations/')({
  validateSearch: parseIpTransformationsSearchParams,
  component: IpTransformationsRoute,
});

function IpTransformationsRoute() {
  const { connectionId } = Route.useSearch();
  const navigate = Route.useNavigate();

  const handleConnectionChange = useCallback(
    (nextConnectionId: string | undefined) => {
      void navigate({
        search: { connectionId: nextConnectionId },
        replace: true,
      });
    },
    [navigate],
  );

  return (
    <IpTransformationsPage
      initialConnectionId={connectionId}
      onConnectionChange={handleConnectionChange}
    />
  );
}
