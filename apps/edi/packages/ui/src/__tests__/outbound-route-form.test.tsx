import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { EdiNetworkProvider } from '../contexts/EdiNetworkContext';
import { TenantProvider } from '../contexts/TenantContext';
import { EnvelopeSheet } from '../features/edi_envelopes/components/EnvelopeSheet';
import type { EdiEnvelopeItem } from '../features/edi_envelopes/types';
import type { PartnerAccountItem } from '../features/partner_accounts/types';
import { OutboundRouteFormPage } from '../features/routes/components/OutboundRouteFormPage';
import type { OutboundRouteItem } from '../features/routes/types';
import { tradingPartnerKeys } from '../features/trading_partners/api/tradingPartnerHooks';
import { PartnerWorkspaceShell } from '../features/trading_partners/components/PartnerWorkspaceShell';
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

function makeEnvelope(): EdiEnvelopeItem {
  return {
    id: 'env_1',
    trading_partner_id: 'tp_1',
    name: 'Acme Prod X12',
    standard: 'X12',
    version: '005010',
    usage_indicator: 'P',
    syntax_identifier: null,
    interchange_sender_qualifier: 'ZZ',
    interchange_sender_id: 'SOOPA',
    interchange_receiver_qualifier: '01',
    interchange_receiver_id: 'ACME',
    gs_sender_id: 'SOOPA',
    gs_receiver_id: 'ACME',
    segment_terminator: '~\n',
    element_separator: '*',
    subelement_separator: '>',
    created_at: '2026-12-01T00:00:00.000Z',
    updated_at: '2026-12-01T00:00:00.000Z',
  };
}

function makeQueryClient(envelopes: readonly EdiEnvelopeItem[] = []): QueryClient {
  const tenantId = 'ten_test_01';
  const partner = makePartner();
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  queryClient.setQueryData(tradingPartnerKeys.all(tenantId), [partner]);
  queryClient.setQueryData<OutboundRouteItem[]>(['outbound-routes', tenantId], []);
  queryClient.setQueryData(['inbound-routes', tenantId], []);
  queryClient.setQueryData<EdiEnvelopeItem[]>(
    ['edi_envelopes', tenantId, partner.id],
    [...envelopes],
  );
  queryClient.setQueryData<PartnerAccountItem[]>(['partner_accounts', tenantId, partner.id], []);
  return queryClient;
}

describe('OutboundRouteFormPage', () => {
  it('always renders envelope dropdown + New Envelope trigger without inline envelope fields when 0 envelopes exist', () => {
    const queryClient = makeQueryClient([]);
    const html = renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <TenantProvider tenantId="ten_test_01">
          <EdiNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
            <OutboundRouteFormPage partnerId="tp_1" onBack={() => undefined} />
          </EdiNetworkProvider>
        </TenantProvider>
      </QueryClientProvider>,
    );

    expect(html).toContain('Outbound Envelope *');
    expect(html).toContain('New Envelope');
    expect(html).toContain('Create Envelope');
    expect(html).not.toContain('Envelope Preview');
    expect(html).not.toContain('ISA Sender ID');
  });

  it('renders Edit Envelope action and wire preview when partner already has an envelope', () => {
    const queryClient = makeQueryClient([makeEnvelope()]);
    const html = renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <TenantProvider tenantId="ten_test_01">
          <EdiNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
            <OutboundRouteFormPage partnerId="tp_1" onBack={() => undefined} />
          </EdiNetworkProvider>
        </TenantProvider>
      </QueryClientProvider>,
    );

    expect(html).toContain('Acme Prod X12');
    expect(html).toContain('Edit Envelope');
    expect(html).toContain('ISA*00*');
  });
});

describe('EnvelopeSheet', () => {
  it('renders interchange fields and live wire preview inside slide-over sheet when open', () => {
    const queryClient = makeQueryClient([]);
    const html = renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <TenantProvider tenantId="ten_test_01">
          <EdiNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
            <EnvelopeSheet
              open
              onOpenChange={() => undefined}
              partner={makePartner()}
              onSaved={() => undefined}
            />
          </EdiNetworkProvider>
        </TenantProvider>
      </QueryClientProvider>,
    );

    expect(html).toContain('Create Outbound Envelope');
    expect(html).toContain('Envelope Preview');
    expect(html).toContain('Segment Terminator');
  });
});

describe('PartnerWorkspaceShell', () => {
  it('omits standalone Envelopes tab so envelopes are managed strictly in Outbound', () => {
    const queryClient = makeQueryClient([makeEnvelope()]);
    const html = renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <TenantProvider tenantId="ten_test_01">
          <EdiNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
            <PartnerWorkspaceShell
              partnerId="tp_1"
              activeTab="outbound"
              onBack={() => undefined}
              onSelectTab={() => undefined}
            >
              <div>child</div>
            </PartnerWorkspaceShell>
          </EdiNetworkProvider>
        </TenantProvider>
      </QueryClientProvider>,
    );

    expect(html).toContain('Accounts');
    expect(html).toContain('Connections');
    expect(html).toContain('Inbound');
    expect(html).toContain('Outbound');
    expect(html).toContain('Settings');
    expect(html).not.toContain('Envelopes');
  });
});
