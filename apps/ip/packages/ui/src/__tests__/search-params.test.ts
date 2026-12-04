import { describe, expect, it } from 'vitest';
import {
  parseIpConnectionDetailSearchParams,
  parseIpConnectionsSearchParams,
  parseIpCreateConnectionSearchParams,
  parseIpDataExplorerSearchParams,
  parseIpIntervalsSearchParams,
  parseIpStitchDefinitionSearchParams,
  parseIpStitchesSearchParams,
  parseIpStitchMapperSearchParams,
  parseIpTracesSearchParams,
} from '../domain/search-params';

describe('IP route search param parsers', () => {
  it('parses valid connections list search params while dropping invalid values', () => {
    expect(parseIpConnectionsSearchParams({ tab: 'active', q: '  stripe ' })).toEqual({
      tab: 'active',
      q: 'stripe',
    });
    expect(parseIpConnectionsSearchParams({ tab: 'invalid', q: '   ' })).toEqual({
      tab: undefined,
      q: undefined,
    });
    expect(parseIpConnectionsSearchParams({ tab: 'directory', q: 123 })).toEqual({
      tab: 'directory',
      q: undefined,
    });
  });

  it('parses create-connection with connection-detail search params', () => {
    expect(parseIpCreateConnectionSearchParams({ appId: 'universal_simulator' })).toEqual({
      appId: 'universal_simulator',
    });
    expect(parseIpCreateConnectionSearchParams({ appId: '' })).toEqual({ appId: undefined });
    expect(parseIpConnectionDetailSearchParams({ tab: 'entities' })).toEqual({ tab: 'entities' });
    expect(parseIpConnectionDetailSearchParams({ tab: 'connection' })).toEqual({
      tab: 'connection',
    });
    expect(parseIpConnectionDetailSearchParams({ tab: 'bogus' })).toEqual({ tab: undefined });
  });

  it('parses stitches search params cleanly without suspended state', () => {
    expect(parseIpStitchesSearchParams({ state: 'active', q: 'orders' })).toEqual({
      state: 'ACTIVE',
      q: 'orders',
    });
    expect(parseIpStitchesSearchParams({ state: 'PAUSED' })).toEqual({
      state: 'PAUSED',
      q: undefined,
    });
    expect(parseIpStitchesSearchParams({ state: 'ALL' })).toEqual({
      state: 'ALL',
      q: undefined,
    });
    expect(parseIpStitchesSearchParams({ state: 'SUSPENDED' })).toEqual({
      state: undefined,
      q: undefined,
    });
  });

  it('parses traces search params including status whitelist with boolean flags', () => {
    expect(
      parseIpTracesSearchParams({ q: 'ORD-1', status: 'failed', replayedOnly: 'true' }),
    ).toEqual({
      q: 'ORD-1',
      status: 'FAILED',
      replayedOnly: true,
    });
    expect(parseIpTracesSearchParams({ replayedOnly: false })).toEqual({
      q: undefined,
      status: undefined,
      replayedOnly: false,
    });
    expect(parseIpTracesSearchParams({ status: 'UNKNOWN', replayedOnly: 'maybe' })).toEqual({
      q: undefined,
      status: undefined,
      replayedOnly: undefined,
    });
  });

  it('parses data-explorer plus intervals connectionId params', () => {
    expect(parseIpDataExplorerSearchParams({ connectionId: 'conn_1', tab: 'gem' })).toEqual({
      connectionId: 'conn_1',
      entity: undefined,
      tab: 'gem',
    });
    expect(parseIpDataExplorerSearchParams({ connectionId: 'conn_1', tab: 'invalid' })).toEqual({
      connectionId: 'conn_1',
      entity: undefined,
      tab: undefined,
    });
    expect(parseIpIntervalsSearchParams({ connectionId: 'conn_3' })).toEqual({
      connectionId: 'conn_3',
    });
    expect(parseIpIntervalsSearchParams({})).toEqual({ connectionId: undefined });
  });

  it('parses stitch mapper search params while stripping empty strings', () => {
    expect(
      parseIpStitchMapperSearchParams({
        sourceConnectionId: ' conn_src ',
        stream: ' invoices ',
        targetConnectionId: 'conn_dst',
        targetTopic: 'billing.events',
      }),
    ).toEqual({
      sourceConnectionId: 'conn_src',
      stream: 'invoices',
      targetConnectionId: 'conn_dst',
      targetTopic: 'billing.events',
    });
    expect(parseIpStitchMapperSearchParams({ sourceConnectionId: '   ', stream: 42 })).toEqual({
      sourceConnectionId: undefined,
      stream: undefined,
      targetConnectionId: undefined,
      targetTopic: undefined,
    });
  });

  it('parses stitch definition search params with strict tab whitelist', () => {
    expect(
      parseIpStitchDefinitionSearchParams({
        traceId: 'ip_trc_1',
        runId: 'ip_run_1',
        tab: 'executions',
      }),
    ).toEqual({
      traceId: 'ip_trc_1',
      runId: 'ip_run_1',
      tab: 'executions',
    });
    expect(parseIpStitchDefinitionSearchParams({ tab: 'invalid', traceId: '' })).toEqual({
      traceId: undefined,
      runId: undefined,
      tab: undefined,
    });
  });
});
