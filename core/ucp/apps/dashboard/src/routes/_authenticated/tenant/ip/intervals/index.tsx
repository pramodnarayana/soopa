import { parseIpIntervalsSearchParams } from '@soopa/ip-ui';
import { createFileRoute, redirect } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/ip/intervals/')({
  validateSearch: parseIpIntervalsSearchParams,
  beforeLoad: ({ search }) => {
    throw redirect({
      to: '/tenant/ip/data-explorer',
      search: {
        ...(search.connectionId ? { connectionId: search.connectionId } : {}),
        entity: 'Interval Readings',
      },
      replace: true,
    });
  },
});
