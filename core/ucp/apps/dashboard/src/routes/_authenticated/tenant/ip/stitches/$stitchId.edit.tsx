import { EditStitchPage } from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/ip/stitches/$stitchId/edit')({
  component: IpEditStitchRoute,
});

function IpEditStitchRoute() {
  const { stitchId } = Route.useParams();
  return <EditStitchPage key={stitchId} stitchId={stitchId} />;
}
