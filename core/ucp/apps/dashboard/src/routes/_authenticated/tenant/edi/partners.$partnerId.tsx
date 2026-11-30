import { PartnerWorkspaceShell, type PartnerWorkspaceTab } from '@soopa/edi-ui';
import { createFileRoute, Outlet, useNavigate, useRouterState } from '@tanstack/react-router';

export const Route = createFileRoute('/_authenticated/tenant/edi/partners/$partnerId')({
  component: PartnerWorkspaceLayout,
});

function resolveActiveTab(pathname: string): PartnerWorkspaceTab {
  if (/\/connections(\/|$)/.test(pathname)) return 'connections';
  if (/\/inbound(\/|$)/.test(pathname)) return 'inbound';
  if (/\/outbound(\/|$)/.test(pathname)) return 'outbound';
  if (/\/envelopes(\/|$)/.test(pathname)) return 'envelopes';
  if (/\/settings(\/|$)/.test(pathname)) return 'settings';
  return 'accounts';
}

function PartnerWorkspaceLayout() {
  const { partnerId } = Route.useParams();
  const navigate = useNavigate();
  const pathname = useRouterState({ select: (s) => s.location.pathname });

  const activeTab = resolveActiveTab(pathname);

  const handleSelectTab = (tab: PartnerWorkspaceTab) => {
    switch (tab) {
      case 'accounts':
        void navigate({ to: '/tenant/edi/partners/$partnerId', params: { partnerId } });
        break;
      case 'connections':
        void navigate({
          to: '/tenant/edi/partners/$partnerId/connections',
          params: { partnerId },
        });
        break;
      case 'inbound':
        void navigate({ to: '/tenant/edi/partners/$partnerId/inbound', params: { partnerId } });
        break;
      case 'outbound':
        void navigate({ to: '/tenant/edi/partners/$partnerId/outbound', params: { partnerId } });
        break;
      case 'envelopes':
        void navigate({ to: '/tenant/edi/partners/$partnerId/envelopes', params: { partnerId } });
        break;
      case 'settings':
        void navigate({ to: '/tenant/edi/partners/$partnerId/settings', params: { partnerId } });
        break;
    }
  };

  return (
    <PartnerWorkspaceShell
      partnerId={partnerId}
      activeTab={activeTab}
      onBack={() => void navigate({ to: '/tenant/edi/partners' })}
      onSelectTab={handleSelectTab}
    >
      <Outlet />
    </PartnerWorkspaceShell>
  );
}
