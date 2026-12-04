import { CreateStitchPage } from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/ip/stitches/new')({
  component: IpCreateStitchRoute,
});

function IpCreateStitchRoute() {
  return <CreateStitchPage />;
}
