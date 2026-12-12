import {
  EntityRecordDetailPage,
  type IpEntityRecordPipelineStage,
  type IpEntityRecordTab,
  parseIpEntityRecordSearchParams,
} from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';
import { useCallback } from 'react';

export const Route = createFileRoute('/_authenticated/tenant/ip/records/$recordId')({
  validateSearch: parseIpEntityRecordSearchParams,
  component: IpEntityRecordDetailRoute,
});

function IpEntityRecordDetailRoute() {
  const { recordId } = Route.useParams();
  const { tab, stage, connectionId, stream, canonicalType, traceId, from, entity, stitchId } =
    Route.useSearch();
  const navigate = Route.useNavigate();

  const handleTabChange = useCallback(
    (nextTab: IpEntityRecordTab) => {
      void navigate({
        search: {
          tab: nextTab === 'data' ? undefined : nextTab,
          stage: nextTab === 'pipeline' ? stage : undefined,
          connectionId,
          stream,
          canonicalType,
          traceId,
          from,
          entity,
          stitchId,
        },
        replace: true,
      });
    },
    [navigate, stage, connectionId, stream, canonicalType, traceId, from, entity, stitchId],
  );

  const handleStageChange = useCallback(
    (nextStage: IpEntityRecordPipelineStage) => {
      void navigate({
        search: {
          tab: 'pipeline',
          stage: nextStage,
          connectionId,
          stream,
          canonicalType,
          traceId,
          from,
          entity,
          stitchId,
        },
        replace: true,
      });
    },
    [navigate, connectionId, stream, canonicalType, traceId, from, entity, stitchId],
  );

  return (
    <EntityRecordDetailPage
      key={`${recordId}:${traceId ?? ''}`}
      recordId={recordId}
      connectionId={connectionId}
      streamName={stream}
      canonicalType={canonicalType}
      traceId={traceId}
      from={from}
      entity={entity}
      stitchId={stitchId}
      initialTab={tab}
      initialStage={stage}
      onTabChange={handleTabChange}
      onStageChange={handleStageChange}
    />
  );
}
