import {
  IpStitchesPage,
  type IpStitchesSearchParams,
  parseIpStitchesSearchParams,
} from '@soopa/ip-ui';
import { createFileRoute } from '@tanstack/react-router';
import { useCallback } from 'react';

export const Route = createFileRoute('/_authenticated/tenant/ip/stitches/')({
  validateSearch: parseIpStitchesSearchParams,
  component: IpStitchesRoute,
});

function IpStitchesRoute() {
  const { state, q } = Route.useSearch();
  const navigate = Route.useNavigate();

  const handleSearchChange = useCallback(
    (next: IpStitchesSearchParams) => {
      void navigate({
        search: next,
        replace: true,
      });
    },
    [navigate],
  );

  return (
    <IpStitchesPage initialState={state} initialSearch={q} onSearchChange={handleSearchChange} />
  );
}
