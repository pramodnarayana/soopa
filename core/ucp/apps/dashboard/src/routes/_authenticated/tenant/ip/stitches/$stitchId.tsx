import { createFileRoute, Outlet } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/ip/stitches/$stitchId')({
  component: IpStitchLayoutRoute,
});

function IpStitchLayoutRoute() {
  return <Outlet />;
}
