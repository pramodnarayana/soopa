import {
  IpConnectionsPage,
  type IpConnectionsSearchParams,
  parseIpConnectionsSearchParams,
} from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';
import { useCallback } from 'react';

export const Route = createFileRoute('/_authenticated/tenant/ip/connections/')({
  validateSearch: parseIpConnectionsSearchParams,
  component: IpConnectionsRoute,
});

function IpConnectionsRoute() {
  const { tab, q } = Route.useSearch();
  const navigate = Route.useNavigate();

  const handleSearchChange = useCallback(
    (next: IpConnectionsSearchParams) => {
      void navigate({
        search: next,
        replace: true,
      });
    },
    [navigate],
  );

  return (
    <IpConnectionsPage initialTab={tab} initialSearch={q} onSearchChange={handleSearchChange} />
  );
}
