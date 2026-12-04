import { IpStitchDefinitionPage, parseIpStitchDefinitionSearchParams } from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';
import { useCallback } from 'react';

export const Route = createFileRoute('/_authenticated/tenant/ip/stitches/definitions/$workflowId')({
  validateSearch: parseIpStitchDefinitionSearchParams,
  component: IpStitchDefinitionRoute,
});

function IpStitchDefinitionRoute() {
  const { workflowId } = Route.useParams();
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
    <IpStitchDefinitionPage
      key={workflowId}
      workflowId={workflowId}
      initialTraceId={search.traceId}
      initialRunId={search.runId}
      initialTab={search.tab}
      onTabChange={handleTabChange}
    />
  );
}
