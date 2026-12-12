import {
  type EntityInspectorTabValue,
  IpConnectionEntityDetailPage,
  parseIpConnectionEntityDetailSearchParams,
} from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';
import { useCallback } from 'react';

export const Route = createFileRoute(
  '/_authenticated/tenant/ip/connections/$connectionId/entities/$streamName',
)({
  validateSearch: parseIpConnectionEntityDetailSearchParams,
  component: IpConnectionEntityDetailRoute,
});

function IpConnectionEntityDetailRoute() {
  const { connectionId, streamName } = Route.useParams();
  const { tab } = Route.useSearch();
  const navigate = Route.useNavigate();

  const handleTabChange = useCallback(
    (nextTab: EntityInspectorTabValue) => {
      void navigate({
        search: { tab: nextTab === 'data' ? undefined : nextTab },
        replace: true,
      });
    },
    [navigate],
  );

  return (
    <IpConnectionEntityDetailPage
      key={`${connectionId}:${streamName}`}
      connectionId={connectionId}
      streamName={streamName}
      initialTab={tab}
      onTabChange={handleTabChange}
    />
  );
}
