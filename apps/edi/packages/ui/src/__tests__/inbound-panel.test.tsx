import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { EdiNetworkProvider } from '../contexts/EdiNetworkContext';
import { TenantProvider } from '../contexts/TenantContext';
import type { PartnerAccountItem } from '../features/partner_accounts/types';
import {
  DestinationType,
  FunctionalAckMode,
  type InboundRouteItem,
  ProcessingMode,
} from '../features/routes/types';
import { tradingPartnerKeys } from '../features/trading_partners/api/tradingPartnerHooks';
import { InboundPanel } from '../features/trading_partners/components/InboundPanel';
import type { TradingPartner } from '../features/trading_partners/types';

function makePartner(ackMode: FunctionalAckMode): TradingPartner {
  return {
    id: 'tp_1',
    tenant_id: 'ten_test_01',
    name: 'Acme Logistics',
    status: 'ACTIVE',
    contact_name: null,
    contact_email: null,
    functional_ack_mode: ackMode,
    as2_connections: [],
    sftp_connections: [],
    created_at: '2026-12-01T00:00:00.000Z',
    updated_at: '2026-12-01T00:00:00.000Z',
  };
}

function makeRoute(overrides: Partial<InboundRouteItem>): InboundRouteItem {
  return {
    route_id: 'route_1',
    trading_partner_id: 'tp_1',
    partner_account_id: null,
    name: 'Default Inbound',
    destination_type: DestinationType.WEBHOOK,
    destination_name: 'ERP Webhook',
    as2_connection_id: null,
    sftp_connection_id: null,
    webhook_id: 'wh_1',
    status: 'ACTIVE',
    active: true,
    transaction_type: '850',
    processing_mode: ProcessingMode.TRANSFORM,
    functional_ack_mode: null,
    ...overrides,
  };
}

function renderInboundPanel(partner: TradingPartner, routes: readonly InboundRouteItem[]): string {
  const tenantId = 'ten_test_01';
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  queryClient.setQueryData(tradingPartnerKeys.all(tenantId), [partner]);
  queryClient.setQueryData(['inbound-routes', tenantId], [...routes]);
  queryClient.setQueryData<PartnerAccountItem[]>(['partner_accounts', tenantId, partner.id], []);

  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <TenantProvider tenantId={tenantId}>
        <EdiNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
          <InboundPanel partnerId={partner.id} />
        </EdiNetworkProvider>
      </TenantProvider>
    </QueryClientProvider>,
  );
}

describe('InboundPanel', () => {
  it('displays inherited partner default and explicit route overrides in the 997 ACK column', () => {
    const html = renderInboundPanel(makePartner(FunctionalAckMode.ON_ACCEPT), [
      makeRoute({
        route_id: 'route_inherit',
        name: '850 Inherited',
        transaction_type: '850',
        functional_ack_mode: null,
      }),
      makeRoute({
        route_id: 'route_always',
        name: '204 Strict',
        transaction_type: '204',
        functional_ack_mode: FunctionalAckMode.ALWAYS,
      }),
      makeRoute({
        route_id: 'route_none',
        name: '214 Silent',
        transaction_type: '214',
        functional_ack_mode: FunctionalAckMode.NONE,
      }),
    ]);

    expect(html).toContain('997 ACK');
    expect(html).toContain('Inherit · On Accept');
    expect(html).toContain('Override · Always');
    expect(html).toContain('Override · None');
  });
});
