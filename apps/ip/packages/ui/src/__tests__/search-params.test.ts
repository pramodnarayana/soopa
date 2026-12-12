import { describe, expect, it } from 'vitest';
import {
  parseIpConnectionDetailSearchParams,
  parseIpConnectionEntityDetailSearchParams,
  parseIpConnectionsSearchParams,
  parseIpCreateConnectionSearchParams,
  parseIpDataExplorerSearchParams,
  parseIpEntityRecordSearchParams,
  parseIpIntervalsSearchParams,
  parseIpStitchDetailSearchParams,
  parseIpStitchesSearchParams,
  parseIpStitchMapperSearchParams,
  parseIpTraceDetailSearchParams,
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
    expect(parseIpStitchesSearchParams({ state: 'DRAFT' })).toEqual({
      state: 'DRAFT',
      q: undefined,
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
    expect(parseIpTracesSearchParams({ status: 'BOGUS_STATUS', replayedOnly: 'maybe' })).toEqual({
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

  it('parses stitch detail search params with strict tab whitelist', () => {
    expect(
      parseIpStitchDetailSearchParams({
        traceId: 'ip_trc_1',
        runId: 'ip_run_1',
        tab: 'executions',
      }),
    ).toEqual({
      traceId: 'ip_trc_1',
      runId: 'ip_run_1',
      tab: 'executions',
    });
    expect(parseIpStitchDetailSearchParams({ tab: 'invalid', traceId: '' })).toEqual({
      traceId: undefined,
      runId: undefined,
      tab: undefined,
    });
  });

  it('parses connection entity detail search params with strict tab whitelist', () => {
    expect(parseIpConnectionEntityDetailSearchParams({ tab: 'runs' })).toEqual({ tab: 'runs' });
    expect(parseIpConnectionEntityDetailSearchParams({ tab: 'settings' })).toEqual({
      tab: 'settings',
    });
    expect(parseIpConnectionEntityDetailSearchParams({ tab: 'bogus' })).toEqual({
      tab: undefined,
    });
  });

  it('parses entity record search params while dropping unknown enum values', () => {
    expect(
      parseIpEntityRecordSearchParams({
        tab: 'pipeline',
        stage: 'outbound',
        connectionId: ' conn_1 ',
        stream: 'records_alpha',
        canonicalType: ' canonical.record_alpha ',
        traceId: 'trc_01',
        from: 'trace',
        entity: 'records_alpha',
        stitchId: 'st_01',
      }),
    ).toEqual({
      tab: 'pipeline',
      stage: 'outbound',
      connectionId: 'conn_1',
      stream: 'records_alpha',
      canonicalType: 'canonical.record_alpha',
      traceId: 'trc_01',
      from: 'trace',
      entity: 'records_alpha',
      stitchId: 'st_01',
    });
    expect(
      parseIpEntityRecordSearchParams({
        tab: 'unknown',
        stage: 'invalid',
        from: 'invalid',
        canonicalType: '   ',
        traceId: '   ',
      }),
    ).toEqual({
      tab: undefined,
      stage: undefined,
      connectionId: undefined,
      stream: undefined,
      canonicalType: undefined,
      traceId: undefined,
      from: undefined,
      entity: undefined,
      stitchId: undefined,
    });
  });

  it('parses trace detail search params with source context preservation', () => {
    expect(
      parseIpTraceDetailSearchParams({
        tab: 'records',
        stage: 'stitch',
        from: 'stitch',
        connectionId: 'conn_1',
        stream: 'records_alpha',
      }),
    ).toEqual({
      tab: 'records',
      stage: 'stitch',
      from: 'stitch',
      connectionId: 'conn_1',
      stream: 'records_alpha',
    });
    expect(
      parseIpTraceDetailSearchParams({
        tab: 'bogus',
        stage: 'bogus',
        from: 'bogus',
        stream: '',
      }),
    ).toEqual({
      tab: undefined,
      stage: undefined,
      from: undefined,
      connectionId: undefined,
      stream: undefined,
    });
  });
});
