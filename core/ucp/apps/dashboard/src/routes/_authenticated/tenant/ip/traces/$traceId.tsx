import { createFileRoute, Outlet } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/ip/traces/$traceId')({
  component: IpTraceLayoutRoute,
});

function IpTraceLayoutRoute() {
  return <Outlet />;
}
