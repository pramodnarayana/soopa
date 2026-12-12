import { IpStitchDetailPage, parseIpStitchDetailSearchParams } from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';
import { useCallback } from 'react';

export const Route = createFileRoute('/_authenticated/tenant/ip/stitches/$stitchId/')({
  validateSearch: parseIpStitchDetailSearchParams,
  component: IpStitchDetailRoute,
});

function IpStitchDetailRoute() {
  const { stitchId } = Route.useParams();
  const search = Route.useSearch();
  const navigate = Route.useNavigate();

  const handleTabChange = useCallback(
    (nextTab: 'canvas' | 'executions' | 'data') => {
      void navigate({
        search: (prev) => ({
          ...prev,
          tab: nextTab === 'canvas' ? undefined : nextTab,
        }),
        replace: true,
      });
    },
    [navigate],
  );

  return (
    <IpStitchDetailPage
      key={stitchId}
      stitchId={stitchId}
      initialTraceId={search.traceId}
      initialRunId={search.runId}
      initialTab={search.tab}
      onTabChange={handleTabChange}
    />
  );
}
