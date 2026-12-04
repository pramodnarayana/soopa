import { IpStitchFieldMapperPage, parseIpStitchMapperSearchParams } from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/ip/stitches/mapper')({
  validateSearch: parseIpStitchMapperSearchParams,
  component: IpStitchMapperRoute,
});

function IpStitchMapperRoute() {
  const { sourceConnectionId, stream, targetConnectionId, targetTopic } = Route.useSearch();
  return (
    <IpStitchFieldMapperPage
      initialSourceConnectionId={sourceConnectionId}
      initialStreamName={stream}
      initialTargetConnectionId={targetConnectionId}
      initialTargetTopic={targetTopic}
    />
  );
}
