import {
  type IpEntityRecordPipelineStage,
  type IpTraceDetailTab,
  IpTraceWaterfallPage,
  parseIpTraceDetailSearchParams,
} from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';
import { useCallback } from 'react';

export const Route = createFileRoute('/_authenticated/tenant/ip/traces/$traceId/')({
  validateSearch: parseIpTraceDetailSearchParams,
  component: IpTraceWaterfallRoute,
});

function IpTraceWaterfallRoute() {
  const { traceId } = Route.useParams();
  const { tab, stage, from, connectionId, stream } = Route.useSearch();
  const navigate = Route.useNavigate();

  const handleTabChange = useCallback(
    (nextTab: IpTraceDetailTab) => {
      void navigate({
        search: {
          tab: nextTab === 'records' ? undefined : nextTab,
          stage: nextTab === 'pipeline' ? stage : undefined,
          from,
          connectionId,
          stream,
        },
        replace: true,
      });
    },
    [navigate, stage, from, connectionId, stream],
  );

  const handleStageChange = useCallback(
    (nextStage: IpEntityRecordPipelineStage) => {
      void navigate({
        search: {
          tab: 'pipeline',
          stage: nextStage,
          from,
          connectionId,
          stream,
        },
        replace: true,
      });
    },
    [navigate, from, connectionId, stream],
  );

  return (
    <IpTraceWaterfallPage
      key={traceId}
      traceId={traceId}
      initialTab={tab}
      initialStage={stage}
      from={from}
      connectionId={connectionId}
      streamName={stream}
      onTabChange={handleTabChange}
      onStageChange={handleStageChange}
    />
  );
}
