import {
  type IpTracesSearchParams,
  IpTracesTimelinePage,
  parseIpTracesSearchParams,
} from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';
import { useCallback } from 'react';

export const Route = createFileRoute('/_authenticated/tenant/ip/traces/')({
  validateSearch: parseIpTracesSearchParams,
  component: IpTracesTimelineRoute,
});

function IpTracesTimelineRoute() {
  const { q, status, replayedOnly } = Route.useSearch();
  const navigate = Route.useNavigate();

  const handleSearchChange = useCallback(
    (next: IpTracesSearchParams) => {
      void navigate({
        search: next,
        replace: true,
      });
    },
    [navigate],
  );

  return (
    <IpTracesTimelinePage
      initialCorrelationQuery={q}
      initialStatus={status}
      initialReplayedOnly={replayedOnly}
      onSearchChange={handleSearchChange}
    />
  );
}
