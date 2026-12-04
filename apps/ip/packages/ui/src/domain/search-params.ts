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
  readonly tab?: 'connection' | 'entities' | 'transformations';
}

export function parseIpConnectionDetailSearchParams(
  search: Record<string, unknown>,
): IpConnectionDetailSearchParams {
  const rawTab = readNonEmptyString(search.tab);
  return {
    tab:
      rawTab === 'connection' || rawTab === 'entities' || rawTab === 'transformations'
        ? rawTab
        : undefined,
  };
}

export interface IpStitchesSearchParams {
  readonly state?: 'ALL' | 'ACTIVE' | 'PAUSED';
  readonly q?: string;
}

export function parseIpStitchesSearchParams(
  search: Record<string, unknown>,
): IpStitchesSearchParams {
  const rawState = readNonEmptyString(search.state)?.toUpperCase();
  return {
    state:
      rawState === 'ALL' || rawState === 'ACTIVE' || rawState === 'PAUSED' ? rawState : undefined,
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
}

export function parseIpDataExplorerSearchParams(
  search: Record<string, unknown>,
): IpDataExplorerSearchParams {
  return {
    connectionId: readNonEmptyString(search.connectionId),
    entity: readNonEmptyString(search.entity),
  };
}

export interface IpTransformationsSearchParams {
  readonly connectionId?: string;
}

export function parseIpTransformationsSearchParams(
  search: Record<string, unknown>,
): IpTransformationsSearchParams {
  return {
    connectionId: readNonEmptyString(search.connectionId),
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

export interface IpStitchDefinitionSearchParams {
  readonly traceId?: string;
  readonly runId?: string;
  readonly tab?: 'canvas' | 'executions' | 'data';
}

export function parseIpStitchDefinitionSearchParams(
  search: Record<string, unknown>,
): IpStitchDefinitionSearchParams {
  const rawTab = readNonEmptyString(search.tab);
  return {
    traceId: readNonEmptyString(search.traceId),
    runId: readNonEmptyString(search.runId),
    tab: rawTab === 'canvas' || rawTab === 'executions' || rawTab === 'data' ? rawTab : undefined,
  };
}
