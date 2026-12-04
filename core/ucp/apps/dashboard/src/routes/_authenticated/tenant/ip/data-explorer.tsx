import { IpDataExplorerPage, parseIpDataExplorerSearchParams } from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';
import { useCallback } from 'react';

export const Route = createFileRoute('/_authenticated/tenant/ip/data-explorer')({
  validateSearch: parseIpDataExplorerSearchParams,
  component: IpDataExplorerRoute,
});

function IpDataExplorerRoute() {
  const { connectionId, entity, tab } = Route.useSearch();
  const navigate = Route.useNavigate();

  const handleConnectionChange = useCallback(
    (nextConnectionId: string | undefined) => {
      void navigate({
        search: { connectionId: nextConnectionId, entity, tab },
        replace: true,
      });
    },
    [navigate, entity, tab],
  );

  const handleEntityChange = useCallback(
    (nextEntity: string | undefined) => {
      void navigate({
        search: { connectionId, entity: nextEntity, tab },
        replace: true,
      });
    },
    [navigate, connectionId, tab],
  );

  const handleTabChange = useCallback(
    (nextTab: 'records' | 'gem') => {
      void navigate({
        search: { connectionId, entity, tab: nextTab },
        replace: true,
      });
    },
    [navigate, connectionId, entity],
  );

  return (
    <IpDataExplorerPage
      initialConnectionId={connectionId}
      initialEntityKey={entity}
      initialTab={tab}
      onConnectionChange={handleConnectionChange}
      onEntityChange={handleEntityChange}
      onTabChange={handleTabChange}
    />
  );
}
