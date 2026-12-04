import { IpDataExplorerPage, parseIpDataExplorerSearchParams } from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';
import { useCallback } from 'react';

export const Route = createFileRoute('/_authenticated/tenant/ip/data-explorer')({
  validateSearch: parseIpDataExplorerSearchParams,
  component: IpDataExplorerRoute,
});

function IpDataExplorerRoute() {
  const { connectionId, entity } = Route.useSearch();
  const navigate = Route.useNavigate();

  const handleConnectionChange = useCallback(
    (nextConnectionId: string | undefined) => {
      void navigate({
        search: { connectionId: nextConnectionId, entity },
        replace: true,
      });
    },
    [navigate, entity],
  );

  const handleEntityChange = useCallback(
    (nextEntity: string | undefined) => {
      void navigate({
        search: { connectionId, entity: nextEntity },
        replace: true,
      });
    },
    [navigate, connectionId],
  );

  return (
    <IpDataExplorerPage
      initialConnectionId={connectionId}
      initialEntityKey={entity}
      onConnectionChange={handleConnectionChange}
      onEntityChange={handleEntityChange}
    />
  );
}
