export { TenantProvider, useTenantId } from './contexts/TenantContext';
export {
  EdiDashboardPage,
  type EdiDashboardPageProps,
} from './features/dashboard/components/EdiDashboardPage';
export type {
  DashboardTimeWindow,
  DashboardTransactionsFilter,
  EdiDashboardSummaryResponse,
} from './features/dashboard/types';
export {
  EnvelopeSheet,
  type EnvelopeSheetProps,
} from './features/edi_envelopes/components/EnvelopeSheet';
export { CreateLocalProfilePage } from './features/local_as2_profiles/components/CreateLocalProfilePage';
export { MyAs2ProfilePage } from './features/local_as2_profiles/components/MyAs2ProfilePage';
export { RotateLocalCertPage } from './features/local_as2_profiles/components/RotateLocalCertPage';
export type { PartnerEnvironment } from './features/local_as2_profiles/types';
export { AccountFormPage } from './features/partner_accounts/components/AccountFormPage';
export {
  AccountSheet,
  type AccountSheetProps,
} from './features/partner_accounts/components/AccountSheet';
export { InboundRouteFormPage } from './features/routes/components/InboundRouteFormPage';
export { OutboundRouteFormPage } from './features/routes/components/OutboundRouteFormPage';
export { AddConnectionPage } from './features/trading_partners/components/AddConnectionPage';
export { ConnectionsPanel } from './features/trading_partners/components/ConnectionsPanel';
export { CreatePartnerPage } from './features/trading_partners/components/CreatePartnerPage';
export { EditConnectionPage } from './features/trading_partners/components/EditConnectionPage';
export { InboundPanel } from './features/trading_partners/components/InboundPanel';
export { OutboundPanel } from './features/trading_partners/components/OutboundPanel';
export { PartnerAccountsPanel } from './features/trading_partners/components/PartnerAccountsPanel';
export { PartnerSettingsPanel } from './features/trading_partners/components/PartnerSettingsPanel';
export {
  PartnerWorkspaceShell,
  type PartnerWorkspaceTab,
} from './features/trading_partners/components/PartnerWorkspaceShell';
export { RotateRemoteCertPage } from './features/trading_partners/components/RotateRemoteCertPage';
export { TradingPartnersPage } from './features/trading_partners/components/TradingPartnersPage';
export {
  TransactionDetailPage,
  type TransactionDetailPageProps,
} from './features/transactions/components/TransactionDetailPage';
export {
  TransactionsPage,
  type TransactionsPageProps,
} from './features/transactions/components/TransactionsPage';
export {
  type EdiDirection,
  parseTransactionsSearchParams,
  type TimeRangePreset,
  type TransactionOverallStatus,
  type TransactionsInitialFilters,
  type TransactionsSearchParams,
} from './features/transactions/types';
export { SchedulerPage } from './routes/platform/scheduler';
export { DevelopersPage } from './routes/tenant/developers';
export { EdiToolPage } from './routes/tenant/edi_tool';
export { TenantIndexPage } from './routes/tenant/index';
export { TenantUsers as UsersPage } from './routes/tenant/users';
export { WebhooksPage } from './routes/tenant/webhooks';

import { EdiNetworkProvider } from './contexts/EdiNetworkContext';
import { TenantProvider } from './contexts/TenantContext';
import { UcpNetworkProvider } from './contexts/UcpNetworkContext';

export function EdiUIProvider({
  children,
  tenantId,
  baseUrl,
  ucpBaseUrl,
  token,
  onUnauthorized,
}: {
  children: React.ReactNode;
  tenantId?: string;
  baseUrl: string;
  ucpBaseUrl: string;
  token?: string;
  onUnauthorized?: () => void;
}) {
  return (
    <TenantProvider tenantId={tenantId}>
      <UcpNetworkProvider
        baseUrl={ucpBaseUrl}
        token={token}
        tenantId={tenantId}
        onUnauthorized={onUnauthorized}
      >
        <EdiNetworkProvider
          baseUrl={baseUrl}
          token={token}
          tenantId={tenantId}
          onUnauthorized={onUnauthorized}
        >
          {children}
        </EdiNetworkProvider>
      </UcpNetworkProvider>
    </TenantProvider>
  );
}

export { useEdiNetwork } from './contexts/EdiNetworkContext';
export { UcpNetworkProvider, useUcpNetwork } from './contexts/UcpNetworkContext';
export { DashboardProvider } from './features/dashboard/api/DashboardContext';
export type { IDashboardRepository } from './features/dashboard/api/IDashboardRepository';
export type { DashboardData } from './features/dashboard/api/useDashboardData';
