import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { EdiNetworkProvider } from '../contexts/EdiNetworkContext';
import { TenantProvider } from '../contexts/TenantContext';
import { UcpNetworkProvider } from '../contexts/UcpNetworkContext';
import { AccountSheet } from '../features/partner_accounts/components/AccountSheet';
import type { PartnerAccountItem } from '../features/partner_accounts/types';
import { validatePartnerAccountInput } from '../features/partner_accounts/utils/partnerAccountForm';
import { InboundRouteFormPage } from '../features/routes/components/InboundRouteFormPage';
import {
  DestinationType,
  Direction,
  type InboundRouteItem,
  ProcessingMode,
} from '../features/routes/types';
import { tradingPartnerKeys } from '../features/trading_partners/api/tradingPartnerHooks';
import { InboundPanel } from '../features/trading_partners/components/InboundPanel';
import type { TradingPartner } from '../features/trading_partners/types';

function makePartner(): TradingPartner {
  return {
    id: 'tp_1',
    tenant_id: 'ten_test_01',
    name: 'Acme Logistics',
    status: 'ACTIVE',
    contact_name: null,
    contact_email: null,
    functional_ack_mode: 'NONE',
    as2_connections: [],
    sftp_connections: [],
    created_at: '2026-12-01T00:00:00.000Z',
    updated_at: '2026-12-01T00:00:00.000Z',
  };
}

function makeAccount(): PartnerAccountItem {
  return {
    id: 'pac_1',
    tenant_id: 'ten_test_01',
    trading_partner_id: 'tp_1',
    account_id: 'WM-WEST-01',
    name: 'Walmart West DC',
    status: 'ACTIVE',
    created_at: '2026-12-01T00:00:00.000Z',
    updated_at: '2026-12-01T00:00:00.000Z',
  };
}

function makeInboundRoute(overrides: Partial<InboundRouteItem>): InboundRouteItem {
  return {
    route_id: 'route_1',
    trading_partner_id: 'tp_1',
    partner_account_id: null,
    name: 'Inbound Route',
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

function makeQueryClient(
  accounts: readonly PartnerAccountItem[] = [],
  routes: readonly InboundRouteItem[] = [],
): QueryClient {
  const tenantId = 'ten_test_01';
  const partner = makePartner();
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  queryClient.setQueryData(tradingPartnerKeys.all(tenantId), [partner]);
  queryClient.setQueryData<InboundRouteItem[]>(['inbound-routes', tenantId], [...routes]);
  queryClient.setQueryData<PartnerAccountItem[]>(
    ['partner_accounts', tenantId, partner.id],
    [...accounts],
  );
  queryClient.setQueryData(
    ['destinations', Direction.INBOUND, tenantId],
    [
      {
        id: 'wh_1',
        name: 'ERP Webhook',
        subtitle: 'https://tms.example.com/edi',
        type: DestinationType.WEBHOOK,
      },
    ],
  );
  return queryClient;
}

describe('InboundRouteFormPage', () => {
  it('requires a partner account in Transform mode and never exposes All accounts when 0 accounts exist', () => {
    const queryClient = makeQueryClient([]);
    const html = renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <TenantProvider tenantId="ten_test_01">
          <UcpNetworkProvider baseUrl="http://localhost/api/v1">
            <EdiNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
              <InboundRouteFormPage partnerId="tp_1" onBack={() => undefined} />
            </EdiNetworkProvider>
          </UcpNetworkProvider>
        </TenantProvider>
      </QueryClientProvider>,
    );

    expect(html).toContain('Account *');
    expect(html).toContain('New Account');
    expect(html).toContain('metadata.account_id');
    expect(html).not.toContain('All accounts');
    expect(html).not.toContain('Partner-level (no account)');
    expect(html).not.toContain('New Partner Account');
  });

  it('auto-selects existing partner account for new Transform inbound routes', () => {
    const queryClient = makeQueryClient([makeAccount()]);
    const html = renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <TenantProvider tenantId="ten_test_01">
          <UcpNetworkProvider baseUrl="http://localhost/api/v1">
            <EdiNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
              <InboundRouteFormPage partnerId="tp_1" onBack={() => undefined} />
            </EdiNetworkProvider>
          </UcpNetworkProvider>
        </TenantProvider>
      </QueryClientProvider>,
    );

    expect(html).toContain('Walmart West DC');
    expect(html).toContain('WM-WEST-01');
  });

  it('allows partner-level scope only in Raw Passthrough mode', () => {
    const passthroughRoute = makeInboundRoute({
      route_id: 'route_pass',
      processing_mode: ProcessingMode.PASSTHROUGH,
      webhook_id: null,
      as2_connection_id: 'as2c_1',
      destination_type: DestinationType.AS2,
      destination_name: 'AS2 Target',
      partner_account_id: null,
    });
    const queryClient = makeQueryClient([makeAccount()], [passthroughRoute]);
    const html = renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <TenantProvider tenantId="ten_test_01">
          <UcpNetworkProvider baseUrl="http://localhost/api/v1">
            <EdiNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
              <InboundRouteFormPage
                partnerId="tp_1"
                routeId="route_pass"
                onBack={() => undefined}
              />
            </EdiNetworkProvider>
          </UcpNetworkProvider>
        </TenantProvider>
      </QueryClientProvider>,
    );

    expect(html).toContain('Partner-level (raw passthrough — no account)');
    expect(html).not.toContain('Account *');
    expect(html).not.toContain('Webhook Payload Format');
  });

  it('defaults Webhook Payload Format selector to EDI JSON in Transform mode', () => {
    const newRouteClient = makeQueryClient([makeAccount()]);
    const createHtml = renderToStaticMarkup(
      <QueryClientProvider client={newRouteClient}>
        <TenantProvider tenantId="ten_test_01">
          <UcpNetworkProvider baseUrl="http://localhost/api/v1">
            <EdiNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
              <InboundRouteFormPage partnerId="tp_1" onBack={() => undefined} />
            </EdiNetworkProvider>
          </UcpNetworkProvider>
        </TenantProvider>
      </QueryClientProvider>,
    );
    expect(createHtml).toContain('Webhook Payload Format');
    expect(createHtml).toMatch(/role="radio" aria-checked="true"[^>]*>EDI JSON/);
    expect(createHtml).toMatch(/role="radio" aria-checked="false"[^>]*>Business JSON/);
  });

  it('selects BUSINESS_JSON on Webhook Payload Format when editing an existing Business JSON route', () => {
    const bizRoute = makeInboundRoute({
      route_id: 'route_biz',
      webhook_payload_format: 'BUSINESS_JSON',
    });
    const editClient = makeQueryClient([makeAccount()], [bizRoute]);
    const editHtml = renderToStaticMarkup(
      <QueryClientProvider client={editClient}>
        <TenantProvider tenantId="ten_test_01">
          <UcpNetworkProvider baseUrl="http://localhost/api/v1">
            <EdiNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
              <InboundRouteFormPage partnerId="tp_1" routeId="route_biz" onBack={() => undefined} />
            </EdiNetworkProvider>
          </UcpNetworkProvider>
        </TenantProvider>
      </QueryClientProvider>,
    );
    expect(editHtml).toContain('Webhook Payload Format');
    expect(editHtml).toMatch(/role="radio" aria-checked="false"[^>]*>EDI JSON/);
    expect(editHtml).toMatch(/role="radio" aria-checked="true"[^>]*>Business JSON/);
  });
});

describe('AccountSheet', () => {
  it('renders slide-over drawer inputs for partner account creation without modal dialog', () => {
    const queryClient = makeQueryClient([]);
    const html = renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <TenantProvider tenantId="ten_test_01">
          <UcpNetworkProvider baseUrl="http://localhost/api/v1">
            <EdiNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
              <AccountSheet
                open
                onOpenChange={() => undefined}
                tradingPartnerId="tp_1"
                partnerName="Acme Logistics"
                onSaved={() => undefined}
              />
            </EdiNetworkProvider>
          </UcpNetworkProvider>
        </TenantProvider>
      </QueryClientProvider>,
    );

    expect(html).toContain('Create Partner Account');
    expect(html).toContain('Account Name *');
    expect(html).toContain('Account ID *');
    expect(html).toContain('metadata.account_id');
  });
});

describe('InboundPanel', () => {
  it('shows Unassigned for Transform routes without an account and Partner-level for Passthrough routes', () => {
    const queryClient = makeQueryClient(
      [],
      [
        makeInboundRoute({
          route_id: 'route_tx',
          name: 'Legacy Transform',
          processing_mode: ProcessingMode.TRANSFORM,
          partner_account_id: null,
        }),
        makeInboundRoute({
          route_id: 'route_pt',
          name: 'Raw Forward',
          processing_mode: ProcessingMode.PASSTHROUGH,
          partner_account_id: null,
        }),
      ],
    );
    const html = renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <TenantProvider tenantId="ten_test_01">
          <EdiNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
            <InboundPanel partnerId="tp_1" />
          </EdiNetworkProvider>
        </TenantProvider>
      </QueryClientProvider>,
    );

    expect(html).toContain('Unassigned');
    expect(html).toContain('Partner-level');
    expect(html).not.toContain('All accounts');
  });
});

describe('validatePartnerAccountInput', () => {
  it('trims valid name and accountId and rejects blank inputs', () => {
    expect(validatePartnerAccountInput('  Walmart West  ', ' WM-01 ')).toEqual({
      ok: true,
      name: 'Walmart West',
      accountId: 'WM-01',
    });
    expect(validatePartnerAccountInput('   ', 'WM-01')).toEqual({
      ok: false,
      error: 'Account Name and Account ID are required.',
    });
  });
});
