import { TraceStatus } from './enums';

function readNonEmptyString(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined;
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : undefined;
}

function readBooleanFlag(value: unknown): boolean | undefined {
  if (value === true || value === 'true' || value === '1') return true;
  if (value === false || value === 'false' || value === '0') return false;
  return undefined;
}

export interface IpConnectionsSearchParams {
  readonly tab?: 'directory' | 'active';
  readonly q?: string;
}

export function parseIpConnectionsSearchParams(
  search: Record<string, unknown>,
): IpConnectionsSearchParams {
  const rawTab = readNonEmptyString(search.tab);
  return {
    tab: rawTab === 'directory' || rawTab === 'active' ? rawTab : undefined,
    q: readNonEmptyString(search.q),
  };
}

export interface IpCreateConnectionSearchParams {
  readonly appId?: string;
}

export function parseIpCreateConnectionSearchParams(
  search: Record<string, unknown>,
): IpCreateConnectionSearchParams {
  return {
    appId: readNonEmptyString(search.appId),
  };
}

export interface IpConnectionDetailSearchParams {
  readonly tab?: 'connection' | 'entities';
}

export function parseIpConnectionDetailSearchParams(
  search: Record<string, unknown>,
): IpConnectionDetailSearchParams {
  const rawTab = readNonEmptyString(search.tab);
  return {
    tab: rawTab === 'connection' || rawTab === 'entities' ? rawTab : undefined,
  };
}

export type IpConnectionEntityDetailTab = 'data' | 'schema' | 'runs' | 'settings';

export interface IpConnectionEntityDetailSearchParams {
  readonly tab?: IpConnectionEntityDetailTab;
}

export function parseIpConnectionEntityDetailSearchParams(
  search: Record<string, unknown>,
): IpConnectionEntityDetailSearchParams {
  const rawTab = readNonEmptyString(search.tab);
  return {
    tab:
      rawTab === 'data' || rawTab === 'schema' || rawTab === 'runs' || rawTab === 'settings'
        ? rawTab
        : undefined,
  };
}

export type IpEntityRecordTab = 'data' | 'pipeline';
export type IpEntityRecordPipelineStage = 'inbound' | 'stitch' | 'outbound';
export type IpEntityRecordSourceView = 'explorer' | 'entity' | 'stitch' | 'trace';

export interface IpEntityRecordSearchParams {
  readonly tab?: IpEntityRecordTab;
  readonly stage?: IpEntityRecordPipelineStage;
  readonly connectionId?: string;
  readonly stream?: string;
  readonly canonicalType?: string;
  readonly traceId?: string;
  readonly from?: IpEntityRecordSourceView;
  readonly entity?: string;
  readonly stitchId?: string;
}

export function parseIpEntityRecordSearchParams(
  search: Record<string, unknown>,
): IpEntityRecordSearchParams {
  const rawTab = readNonEmptyString(search.tab);
  const rawStage = readNonEmptyString(search.stage);
  const rawFrom = readNonEmptyString(search.from);
  return {
    tab: rawTab === 'data' || rawTab === 'pipeline' ? rawTab : undefined,
    stage:
      rawStage === 'inbound' || rawStage === 'stitch' || rawStage === 'outbound'
        ? rawStage
        : undefined,
    connectionId: readNonEmptyString(search.connectionId),
    stream: readNonEmptyString(search.stream),
    canonicalType: readNonEmptyString(search.canonicalType),
    traceId: readNonEmptyString(search.traceId),
    from:
      rawFrom === 'explorer' || rawFrom === 'entity' || rawFrom === 'stitch' || rawFrom === 'trace'
        ? rawFrom
        : undefined,
    entity: readNonEmptyString(search.entity),
    stitchId: readNonEmptyString(search.stitchId),
  };
}

export type IpTraceDetailTab = 'records' | 'pipeline';
export type IpTraceDetailSourceView = 'entity' | 'traces' | 'overview' | 'explorer' | 'stitch';

export interface IpTraceDetailSearchParams {
  readonly tab?: IpTraceDetailTab;
  readonly stage?: IpEntityRecordPipelineStage;
  readonly from?: IpTraceDetailSourceView;
  readonly connectionId?: string;
  readonly stream?: string;
}

export function parseIpTraceDetailSearchParams(
  search: Record<string, unknown>,
): IpTraceDetailSearchParams {
  const rawTab = readNonEmptyString(search.tab);
  const rawStage = readNonEmptyString(search.stage);
  const rawFrom = readNonEmptyString(search.from);
  return {
    tab: rawTab === 'records' || rawTab === 'pipeline' ? rawTab : undefined,
    stage:
      rawStage === 'inbound' || rawStage === 'stitch' || rawStage === 'outbound'
        ? rawStage
        : undefined,
    from:
      rawFrom === 'entity' ||
      rawFrom === 'traces' ||
      rawFrom === 'overview' ||
      rawFrom === 'explorer' ||
      rawFrom === 'stitch'
        ? rawFrom
        : undefined,
    connectionId: readNonEmptyString(search.connectionId),
    stream: readNonEmptyString(search.stream),
  };
}

export interface IpStitchesSearchParams {
  readonly state?: 'ALL' | 'ACTIVE' | 'DRAFT' | 'PAUSED';
  readonly q?: string;
}

export function parseIpStitchesSearchParams(
  search: Record<string, unknown>,
): IpStitchesSearchParams {
  const rawState = readNonEmptyString(search.state)?.toUpperCase();
  return {
    state:
      rawState === 'ALL' || rawState === 'ACTIVE' || rawState === 'DRAFT' || rawState === 'PAUSED'
        ? rawState
        : undefined,
    q: readNonEmptyString(search.q),
  };
}

export interface IpTracesSearchParams {
  readonly q?: string;
  readonly status?: string;
  readonly replayedOnly?: boolean;
}

const VALID_TRACE_STATUSES: ReadonlySet<string> = new Set(Object.values(TraceStatus));

export function parseIpTracesSearchParams(search: Record<string, unknown>): IpTracesSearchParams {
  const rawStatus = readNonEmptyString(search.status)?.toUpperCase();
  return {
    q: readNonEmptyString(search.q),
    status: rawStatus && VALID_TRACE_STATUSES.has(rawStatus) ? rawStatus : undefined,
    replayedOnly: readBooleanFlag(search.replayedOnly),
  };
}

export interface IpDataExplorerSearchParams {
  readonly connectionId?: string;
  readonly entity?: string;
  readonly tab?: 'records' | 'gem';
}

export function parseIpDataExplorerSearchParams(
  search: Record<string, unknown>,
): IpDataExplorerSearchParams {
  const rawTab = readNonEmptyString(search.tab);
  return {
    connectionId: readNonEmptyString(search.connectionId),
    entity: readNonEmptyString(search.entity),
    tab: rawTab === 'records' || rawTab === 'gem' ? rawTab : undefined,
  };
}

export interface IpIntervalsSearchParams {
  readonly connectionId?: string;
}

export function parseIpIntervalsSearchParams(
  search: Record<string, unknown>,
): IpIntervalsSearchParams {
  return {
    connectionId: readNonEmptyString(search.connectionId),
  };
}

export interface IpStitchMapperSearchParams {
  readonly sourceConnectionId?: string;
  readonly stream?: string;
  readonly targetConnectionId?: string;
  readonly targetTopic?: string;
}

export function parseIpStitchMapperSearchParams(
  search: Record<string, unknown>,
): IpStitchMapperSearchParams {
  return {
    sourceConnectionId: readNonEmptyString(search.sourceConnectionId),
    stream: readNonEmptyString(search.stream),
    targetConnectionId: readNonEmptyString(search.targetConnectionId),
    targetTopic: readNonEmptyString(search.targetTopic),
  };
}

export interface IpStitchDetailSearchParams {
  readonly traceId?: string;
  readonly runId?: string;
  readonly tab?: 'canvas' | 'executions' | 'data';
}

export function parseIpStitchDetailSearchParams(
  search: Record<string, unknown>,
): IpStitchDetailSearchParams {
  const rawTab = readNonEmptyString(search.tab);
  return {
    traceId: readNonEmptyString(search.traceId),
    runId: readNonEmptyString(search.runId),
    tab: rawTab === 'canvas' || rawTab === 'executions' || rawTab === 'data' ? rawTab : undefined,
  };
}
