// @vitest-environment jsdom
import { ApiErrorCode } from '@soopa/ui';
import { RecordingLoggerFake } from '@soopa/ui/testing';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import React from 'react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { hasIpCapability, IpCapability } from '../domain/capabilities';
import { isIngressGateway } from '../domain/catalog';
import { normalizeAuthType } from '../domain/catalog-auth';
import {
  buildCleanIngressEndpointUrl,
  buildIngressWebhookUrl,
  groupActiveConnectionsByApp,
  isDeactivatedConnection,
} from '../domain/connection';
import {
  AuthType,
  BatchManifestStatus,
  ConnectorPropertyKey,
  ConnectorPropertyType,
  ConnectorRole,
  PriorityLane,
} from '../domain/enums';
import {
  applyFieldMappings,
  autoMapFields,
  inferSchemaFromSampleJson,
  MappingRuleType,
} from '../domain/field-mapping';
import { isTransactionalStitch } from '../domain/stitch';
import {
  isPropertyVisible,
  resolvePropertyDescription,
  resolvePropertyLabel,
  SpecFormRenderer,
  splitSpecFormValues,
} from '../presentation/connections/SpecFormRenderer';
import { ZeroLossReconciliationBanner } from '../presentation/intervals/ZeroLossReconciliationBanner';
import { IpVolumeChart } from '../presentation/overview/IpVolumeChart';
import { ApiProblemBanner } from '../presentation/shared/ApiProblemBanner';
import { IpAccessRestrictedCard } from '../presentation/shared/IpAccessRestrictedCard';
import { DestinationSchemaMonacoEditor } from '../presentation/stitch-mapper/DestinationSchemaMonacoEditor';
import { IpUIProvider } from '../provider/IpUIProvider';
import {
  createInMemoryIpWorkspaceSeed,
  SEED_BLUEPRINT,
  SEED_BLUEPRINTS,
  SEED_CATALOG_APPS,
  SEED_CONNECTION,
  SEED_DEACTIVATED_CONNECTION,
  SEED_RECONCILIATION_OVERVIEW,
  SEED_STITCH,
  SEED_TENANT_ID,
} from '../testing';

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === 'undefined') {
    globalThis.ResizeObserver = class ResizeObserver {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
    };
  }
  if (typeof Element !== 'undefined' && !Element.prototype.scrollIntoView) {
    Element.prototype.scrollIntoView = () => {};
  }
});

afterEach(() => {
  cleanup();
});

function renderWithProvider(ui: React.ReactElement) {
  const harness = createInMemoryIpWorkspaceSeed();
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <IpUIProvider
        baseUrl="http://localhost:8000"
        repositories={harness.repositories}
        navigation={harness.navigation}
        tenantId={SEED_TENANT_ID}
        tenantSlug="acme"
        logger={new RecordingLoggerFake()}
        capabilities={[
          IpCapability.RECORDS_CANONICAL_READ,
          IpCapability.RECORDS_RAW_READ,
          IpCapability.TRACES_READ,
          IpCapability.SYNC_TRIGGER,
          IpCapability.FLOWS_READ,
          IpCapability.FLOWS_WRITE,
        ]}
      >
        {ui}
      </IpUIProvider>
    </QueryClientProvider>,
  );
}

describe('Domain pure helpers (capabilities, catalog, connection, stitch, auth, field-mapping)', () => {
  it('expands tenant:admin to all tenant-scoped IP capabilities while excluding platform:admin', () => {
    const tenantAdminCaps = new Set<string>([IpCapability.TENANT_ADMIN]);
    expect(hasIpCapability(tenantAdminCaps, false, IpCapability.FLOWS_WRITE)).toBe(true);
    expect(hasIpCapability(tenantAdminCaps, false, IpCapability.RECORDS_RAW_READ)).toBe(true);
    expect(hasIpCapability(tenantAdminCaps, false, IpCapability.TRACES_READ)).toBe(true);
    expect(hasIpCapability(tenantAdminCaps, false, 'platform:admin')).toBe(false);
    expect(hasIpCapability(new Set<string>(), true, IpCapability.FLOWS_WRITE)).toBe(true);
    expect(hasIpCapability(new Set<string>(), false, IpCapability.FLOWS_WRITE)).toBe(false);
  });

  it('classifies ingress gateways via inbound role or webhook appId', () => {
    const standardApp = SEED_CATALOG_APPS[0]!;
    expect(isIngressGateway(standardApp)).toBe(false);
    expect(isIngressGateway({ role: ConnectorRole.INBOUND_GATEWAY })).toBe(true);
    expect(isIngressGateway({ appId: 'webhook' })).toBe(true);
    expect(isIngressGateway({ role: ConnectorRole.OUTBOUND_CLIENT, appId: 'stripe' })).toBe(false);
  });

  it('builds ingress endpoint URLs while handling deactivated connection grouping', () => {
    expect(buildCleanIngressEndpointUrl('https://api.soopa.local/', 'acme', 'sensor-hook')).toBe(
      'https://api.soopa.local/api/v1/ingress/acme/sensor-hook',
    );
    expect(buildCleanIngressEndpointUrl(undefined, 'acme', 'sensor-hook')).toBe(
      `${window.location.origin}/api/v1/ingress/acme/sensor-hook`,
    );
    expect(() => buildCleanIngressEndpointUrl('https://api.soopa.local', '', 'hook')).toThrow();

    expect(
      buildIngressWebhookUrl('https://api.soopa.local/', 'acme', 'webhook', 'conn_1', 'my-slug'),
    ).toBe('https://api.soopa.local/api/v1/ingress/acme/my-slug');
    expect(buildIngressWebhookUrl(undefined, 'acme', 'stripe', 'conn_1')).toBe(
      `${window.location.origin}/api/v1/webhooks/acme/stripe/conn_1`,
    );
    expect(() => buildIngressWebhookUrl('https://api.soopa.local', 'acme', '', 'conn_1')).toThrow();

    expect(isDeactivatedConnection(SEED_CONNECTION)).toBe(false);
    expect(isDeactivatedConnection(SEED_DEACTIVATED_CONNECTION)).toBe(true);

    const grouped = groupActiveConnectionsByApp([
      SEED_CONNECTION,
      { ...SEED_CONNECTION, id: 'conn_second_same_app' },
      SEED_DEACTIVATED_CONNECTION,
    ]);
    expect(grouped.get(SEED_CONNECTION.appId)?.length).toBe(2);
  });

  it('detects whether a Stitch uses entity mapping specs or transactional lane', () => {
    expect(isTransactionalStitch(null, null)).toBe(false);
    expect(isTransactionalStitch(SEED_STITCH, SEED_BLUEPRINTS[2])).toBe(false);
    expect(isTransactionalStitch({ ...SEED_STITCH, mappingSpecId: 'spec_1' }, null)).toBe(true);
    expect(isTransactionalStitch(null, SEED_BLUEPRINT)).toBe(true);
  });

  it('normalizes every supported auth type alias while rejecting unknown strings', () => {
    expect(normalizeAuthType('bearer')).toBe(AuthType.BEARER_TOKEN);
    expect(normalizeAuthType('BEARER_TOKEN')).toBe(AuthType.BEARER_TOKEN);
    expect(normalizeAuthType('basic')).toBe(AuthType.BASIC_AUTH);
    expect(normalizeAuthType('BASIC_AUTH')).toBe(AuthType.BASIC_AUTH);
    expect(normalizeAuthType('oauth2')).toBe(AuthType.OAUTH2);
    expect(normalizeAuthType('OAUTH2_CLIENT_CREDENTIALS')).toBe(AuthType.OAUTH2_CLIENT_CREDENTIALS);
    expect(normalizeAuthType('API_KEY')).toBe(AuthType.API_KEY);
    expect(normalizeAuthType('none')).toBe(AuthType.NO_AUTH);
    expect(normalizeAuthType('NO_AUTH')).toBe(AuthType.NO_AUTH);
    expect(normalizeAuthType('custom')).toBe(AuthType.CUSTOM);
    expect(normalizeAuthType('mtls')).toBe(AuthType.MTLS);
    expect(normalizeAuthType('sasl_plaintext')).toBe(AuthType.SASL_PLAINTEXT);
    expect(normalizeAuthType('sasl_ssl')).toBe(AuthType.SASL_SSL);
    expect(normalizeAuthType('unknown_scheme')).toBeNull();
  });

  it('evaluates field-mapping functions, suffix auto-mapping, schema inference edge cases', () => {
    const inferredObj = inferSchemaFromSampleJson(
      JSON.stringify({
        str: 'ok',
        num: 42.5,
        bool: true,
        empty: null,
        nested: { a: 1 },
        arr: [1, 2],
      }),
    );
    expect(inferredObj.error).toBeNull();
    expect(inferredObj.fields.length).toBeGreaterThanOrEqual(6);

    expect(inferSchemaFromSampleJson(JSON.stringify([{ code: 'A1' }])).error).toBeNull();
    expect(inferSchemaFromSampleJson('{broken').error).not.toBeNull();
    expect(inferSchemaFromSampleJson('"scalar"').error).not.toBeNull();
    expect(inferSchemaFromSampleJson('[]').error).not.toBeNull();

    const mapped = autoMapFields(
      ['customer_account_id', 'usage_units'],
      [
        { name: 'account_id', type: 'string', required: true },
        { name: 'unmatched_col', type: 'string', required: false },
      ],
    );
    expect(mapped[0]?.ruleType).toBe(MappingRuleType.DIRECT);
    expect(mapped[0]?.sourceField).toBe('customer_account_id');
    expect(mapped[1]?.ruleType).toBe(MappingRuleType.IGNORE);

    const projected = applyFieldMappings(
      {
        code: 'abc',
        name: 'HELLO',
        amount: 12.3456,
        qty: 7,
        rawNum: '99.5',
        passthrough: 'keep',
      },
      [
        { targetField: 'ignored', ruleType: MappingRuleType.IGNORE },
        { targetField: 'directVal', ruleType: MappingRuleType.DIRECT, sourceField: 'code' },
        { targetField: 'constVal', ruleType: MappingRuleType.CONSTANT, constantValue: 'SOOPA' },
        {
          targetField: 'gemVal',
          ruleType: MappingRuleType.GEM_LOOKUP,
          sourceField: 'code',
          gemEntityDomain: 'device',
        },
        {
          targetField: 'gemDefaultDomain',
          ruleType: MappingRuleType.GEM_LOOKUP,
          sourceField: 'passthrough',
        },
        {
          targetField: 'gemNullVal',
          ruleType: MappingRuleType.GEM_LOOKUP,
          sourceField: 'missing_key',
          gemEntityDomain: 'device',
        },
      ],
    );

    expect(projected).toEqual({
      directVal: 'abc',
      constVal: 'SOOPA',
      gemVal: '<GEM:device:abc>',
      gemDefaultDomain: '<GEM:entity:keep>',
      gemNullVal: null,
    });
  });
});

describe('UI component edge branches (SpecFormRenderer, RecordDetail, VolumeChart, Waterfall)', () => {
  it('toggles secret visibility, boolean switch, text inputs in SpecFormRenderer', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();

    renderWithProvider(
      <SpecFormRenderer
        properties={[
          {
            name: 'host',
            label: 'Host URL',
            type: ConnectorPropertyType.SHORT_TEXT,
            required: true,
            description: 'Target host',
            options: [],
            defaultValue: null,
            oauthConfig: null,
          },
          {
            name: 'api_secret',
            label: 'API Secret',
            type: ConnectorPropertyType.SECRET_TEXT,
            required: true,
            description: 'Secret key',
            options: [],
            defaultValue: null,
            oauthConfig: null,
          },
          {
            name: 'port',
            label: 'Port',
            type: ConnectorPropertyType.NUMBER,
            required: false,
            description: 'Port number',
            options: [],
            defaultValue: 443,
            oauthConfig: null,
          },
          {
            name: 'use_tls',
            label: 'Use TLS',
            type: ConnectorPropertyType.BOOLEAN,
            required: false,
            description: 'Encrypt traffic',
            options: [],
            defaultValue: true,
            oauthConfig: null,
          },
          {
            name: 'region',
            label: 'Region',
            type: ConnectorPropertyType.DROPDOWN,
            required: false,
            description: 'Cloud region',
            options: [
              { label: 'US East', value: 'us-east-1' },
              { label: 'EU West', value: 'eu-west-1' },
            ],
            defaultValue: 'us-east-1',
            oauthConfig: null,
          },
        ]}
        values={{
          host: '',
          api_secret: 'secret_val',
          port: 443,
          use_tls: true,
          region: 'us-east-1',
        }}
        onChangeValue={onChange}
        tenantSlug="acme"
        baseUrl="https://api.soopa.local"
        fieldErrors={{ host: 'Host URL is required.' }}
      />,
    );

    expect(screen.getByRole('alert').textContent).toContain('Host URL is required.');
    await user.type(screen.getByLabelText(/Host URL/i), 'https://grid.example');
    expect(onChange).toHaveBeenCalledWith('host', expect.any(String));

    const secretInput = screen.getByLabelText(/API Secret/i, { selector: 'input' });
    expect(secretInput.getAttribute('type')).toBe('password');
    await user.click(screen.getByRole('button', { name: /Reveal API Secret/i }));
    expect(secretInput.getAttribute('type')).toBe('text');

    const tlsSwitch = screen.getByRole('switch', { name: /Use TLS/i });
    await user.click(tlsSwitch);
    expect(onChange).toHaveBeenCalledWith('use_tls', false);
  });

  it('switches series mode in IpVolumeChart while handling invalid JSON in DestinationSchemaMonacoEditor', async () => {
    const user = userEvent.setup();
    renderWithProvider(
      <>
        <DestinationSchemaMonacoEditor value="{not-valid-json" onChange={() => undefined} />
        <IpVolumeChart buckets={[]} entityTypes={[]} totalTraces={0} granularity="hour" />
        <IpVolumeChart
          buckets={[
            {
              bucketStart: '2026-12-01T00:00:00Z',
              bucketEnd: '2026-12-01T00:15:00Z',
              total: 15,
              succeeded: 12,
              failed: 2,
              inProgress: 1,
              byEntityType: [
                { entityType: 'invoice', count: 10 },
                { entityType: 'other', count: 3 },
                { entityType: 'unknown', count: 2 },
              ],
            },
          ]}
          entityTypes={[
            {
              entityType: 'invoice',
              totalCount: 10,
              succeededCount: 8,
              failedCount: 1,
              inProgressCount: 1,
            },
          ]}
          totalTraces={15}
          granularity="15m"
        />
      </>,
    );

    await user.click(screen.getByRole('button', { name: /Format/i }));
    const byEntityBtns = screen.getAllByRole('button', { name: /Streams & Entities/i });
    const byEntityBtn = byEntityBtns[byEntityBtns.length - 1]!;
    await user.click(byEntityBtn);
    expect(byEntityBtn.getAttribute('aria-pressed')).toBe('true');
  });

  it('evaluates SpecFormRenderer visibility, labels, descriptions, value splitting helpers', () => {
    const props = [
      {
        name: ConnectorPropertyKey.AUTH_TYPE,
        label: 'Auth Type',
        type: ConnectorPropertyType.DROPDOWN,
        required: true,
        defaultValue: AuthType.BEARER_TOKEN,
        description: null,
        options: [],
        oauthConfig: null,
      },
      {
        name: ConnectorPropertyKey.TOKEN,
        label: 'Token',
        type: ConnectorPropertyType.SECRET_TEXT,
        required: true,
        defaultValue: null,
        description: 'Generic token',
        options: [],
        oauthConfig: null,
      },
      {
        name: ConnectorPropertyKey.ENDPOINT_SLUG,
        label: 'Slug',
        type: ConnectorPropertyType.SHORT_TEXT,
        required: false,
        defaultValue: 'orders',
        description: null,
        options: [],
        oauthConfig: null,
      },
      {
        name: ConnectorPropertyKey.SECRET_TOKEN,
        label: 'Webhook Secret',
        type: ConnectorPropertyType.SECRET_TEXT,
        required: false,
        defaultValue: null,
        description: null,
        options: [],
        oauthConfig: null,
      },
      {
        name: ConnectorPropertyKey.VERIFICATION_STRATEGY,
        label: 'Verification',
        type: ConnectorPropertyType.DROPDOWN,
        required: false,
        defaultValue: 'PUBLIC_UNAUTHENTICATED',
        description: null,
        options: [],
        oauthConfig: null,
      },
    ];

    expect(resolvePropertyLabel(props[2]!, AuthType.API_KEY)).toBe('Webhook URL');
    expect(resolvePropertyLabel(props[1]!, AuthType.BEARER_TOKEN)).toBe('Bearer Token');
    expect(resolvePropertyLabel(props[1]!, AuthType.API_KEY)).toBe('API Key Secret');
    expect(resolvePropertyLabel(props[1]!, AuthType.NO_AUTH)).toBe('Token');

    expect(resolvePropertyDescription(props[1]!, AuthType.BEARER_TOKEN)).toContain('Bearer');
    expect(resolvePropertyDescription(props[1]!, AuthType.API_KEY)).toContain('API key');
    expect(resolvePropertyDescription(props[1]!, AuthType.NO_AUTH)).toBe('Generic token');

    expect(isPropertyVisible(props[3]!, {}, props)).toBe(false);
    expect(isPropertyVisible(props[3]!, { verification_strategy: 'HMAC_SHA256' }, props)).toBe(
      true,
    );
    expect(isPropertyVisible(props[1]!, { auth_type: AuthType.NO_AUTH }, props)).toBe(false);
    expect(isPropertyVisible(props[1]!, { auth_type: AuthType.BEARER_TOKEN }, props)).toBe(true);

    const split = splitSpecFormValues(props, {
      auth_type: AuthType.BEARER_TOKEN,
      token: 'tok_secret',
      endpoint_slug: 'orders-in',
    });
    expect(split.rawCredentials).toEqual({ token: 'tok_secret' });
    expect(split.publicConfig).toMatchObject({
      auth_type: AuthType.BEARER_TOKEN,
      endpoint_slug: 'orders-in',
    });
  });

  it('invokes retry on ApiProblemBanner with batch inspection in ZeroLossReconciliationBanner', async () => {
    const user = userEvent.setup();
    const onInspectTrace = vi.fn();
    const onRetry = vi.fn();
    const sampleBatch = SEED_RECONCILIATION_OVERVIEW.recentBatches[0]!;

    renderWithProvider(
      <>
        <ApiProblemBanner
          problem={{
            code: ApiErrorCode.SERVER_ERROR,
            status: 503,
            message: 'Downstream unavailable',
          }}
          onRetry={onRetry}
        />
        <ZeroLossReconciliationBanner overview={undefined} isLoading />
        <ZeroLossReconciliationBanner
          overview={{
            ...SEED_RECONCILIATION_OVERVIEW,
            isZeroLossBalanced: false,
            inFlightReadingsTotal: 12,
            recentBatches: [
              {
                ...sampleBatch,
                batchId: 'bat_fail',
                status: BatchManifestStatus.FAILED,
                priorityLane: PriorityLane.P0_CRITICAL,
                quarantinedHeldCount: 0,
              },
              {
                ...sampleBatch,
                batchId: 'bat_quar',
                status: BatchManifestStatus.QUARANTINED,
                priorityLane: PriorityLane.P2_BULK_REPLAY,
                quarantinedHeldCount: 4,
              },
              {
                ...sampleBatch,
                batchId: 'bat_pending',
                status: BatchManifestStatus.PROCESSING,
                quarantinedHeldCount: 0,
              },
            ],
          }}
          onInspectTrace={onInspectTrace}
        />
      </>,
    );

    await user.click(screen.getByRole('button', { name: /Retry/i }));
    expect(onRetry).toHaveBeenCalledTimes(1);

    const traceBtns = screen.getAllByRole('button', { name: /Trace/i });
    expect(traceBtns.length).toBeGreaterThan(0);
    await user.click(traceBtns[0]!);
    expect(onInspectTrace).toHaveBeenCalledTimes(1);
  });

  it('renders IpAccessRestrictedCard with required capability label', () => {
    renderWithProvider(
      <IpAccessRestrictedCard
        title="Restricted"
        description="No access."
        requiredCapability={IpCapability.FLOWS_WRITE}
      />,
    );
    expect(screen.getByText('Restricted')).toBeTruthy();
    expect(screen.getByText(IpCapability.FLOWS_WRITE)).toBeTruthy();
  });
});
