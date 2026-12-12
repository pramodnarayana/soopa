import {
  type ConnectionDetailTabValue,
  IpConnectionDetailPage,
  parseIpConnectionDetailSearchParams,
} from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';
import { useCallback } from 'react';

export const Route = createFileRoute('/_authenticated/tenant/ip/connections/$connectionId/')({
  validateSearch: parseIpConnectionDetailSearchParams,
  component: IpConnectionDetailRoute,
});

function IpConnectionDetailRoute() {
  const { connectionId } = Route.useParams();
  const { tab } = Route.useSearch();
  const navigate = Route.useNavigate();

  const handleTabChange = useCallback(
    (nextTab: ConnectionDetailTabValue) => {
      void navigate({
        search: { tab: nextTab === 'connection' ? undefined : nextTab },
        replace: true,
      });
    },
    [navigate],
  );

  return (
    <IpConnectionDetailPage
      key={connectionId}
      connectionId={connectionId}
      initialTab={tab}
      onTabChange={handleTabChange}
    />
  );
}
