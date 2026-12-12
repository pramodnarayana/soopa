import type { FrontendLoggerPort } from '@soopa/ui';
import { createContext, useContext } from 'react';
import type { IpCapabilityValue } from '../domain/capabilities';
import type {
  IpConnectionEntityDetailTab,
  IpDataExplorerSearchParams,
  IpEntityRecordSearchParams,
  IpTraceDetailSearchParams,
  IpTracesSearchParams,
} from '../domain/search-params';
import type { CatalogRepositoryPort } from '../ports/catalog-repository.port';
import type { ConnectionEntityRepositoryPort } from '../ports/connection-entity-repository.port';
import type { ConnectionRepositoryPort } from '../ports/connection-repository.port';
import type { DashboardRepositoryPort } from '../ports/dashboard-repository.port';
import type { GemRepositoryPort } from '../ports/gem-repository.port';
import type { IntervalRepositoryPort } from '../ports/interval-repository.port';
import type { MappingSpecRepositoryPort } from '../ports/mapping-spec-repository.port';
import type { RecordRepositoryPort } from '../ports/record-repository.port';
import type { SimulatorRepositoryPort } from '../ports/simulator-repository.port';
import type { StitchRepositoryPort } from '../ports/stitch-repository.port';
import type { SyncRunRepositoryPort } from '../ports/sync-run-repository.port';
import type { TraceRepositoryPort } from '../ports/trace-repository.port';

export interface IpRepositoriesBundle {
  readonly dashboard: DashboardRepositoryPort;
  readonly catalog: CatalogRepositoryPort;
  readonly connections: ConnectionRepositoryPort;
  readonly entities: ConnectionEntityRepositoryPort;
  readonly syncRuns: SyncRunRepositoryPort;
  readonly gem: GemRepositoryPort;
  readonly mappingSpecs: MappingSpecRepositoryPort;
  readonly stitches: StitchRepositoryPort;
  readonly traces: TraceRepositoryPort;
  readonly records: RecordRepositoryPort;
  readonly intervals: IntervalRepositoryPort;
  readonly simulator: SimulatorRepositoryPort;
}

export interface StitchMapperParams {
  readonly sourceConnectionId?: string;
  readonly streamName?: string;
  readonly targetConnectionId?: string;
  readonly targetTopic?: string;
}

export interface StitchDetailNavParams {
  readonly traceId?: string;
  readonly runId?: string;
  readonly tab?: 'canvas' | 'executions' | 'data';
}

export interface IpNavigationPort {
  readonly toOverview: () => void;
  readonly toTraces: (queryOrParams?: string | IpTracesSearchParams) => void;
  readonly toTraceDetail: (traceId: string, params?: IpTraceDetailSearchParams) => void;
  readonly toConnections: () => void;
  readonly toCreateConnection: (appId?: string) => void;
  readonly toConnectionDetail: (connectionId: string, tab?: 'connection' | 'entities') => void;
  readonly toConnectionEntityDetail?: (
    connectionId: string,
    streamName: string,
    tab?: IpConnectionEntityDetailTab,
  ) => void;
  readonly getConnectionEntityHref?: (
    connectionId: string,
    streamName: string,
    tab?: IpConnectionEntityDetailTab,
  ) => string;
  readonly toRecordDetail?: (recordId: string, params?: IpEntityRecordSearchParams) => void;
  readonly getRecordDetailHref?: (recordId: string, params?: IpEntityRecordSearchParams) => string;
  readonly toStitches: () => void;
  readonly toCreateStitch: () => void;
  readonly toEditStitch: (stitchId: string) => void;
  readonly toStitchDetail: (stitchId: string, search?: StitchDetailNavParams) => void;
  readonly getStitchDetailHref?: (stitchId: string, search?: StitchDetailNavParams) => string;
  readonly toStitchRun: (runId: string) => void;
  readonly toDataExplorer?: (connectionIdOrParams?: string | IpDataExplorerSearchParams) => void;
  readonly toIntervals?: (connectionId?: string) => void;
  readonly toStitchMapper?: (params?: StitchMapperParams) => void;
  readonly getTraceHref?: (traceId: string, params?: IpTraceDetailSearchParams) => string;
  readonly getStitchRunHref?: (runId: string) => string;
  readonly getConnectionHref?: (connectionId: string) => string;
}

export interface IpWorkspaceContextValue {
  readonly baseUrl?: string;
  readonly assetBaseUrl?: string;
  readonly tenantId: string;
  readonly tenantSlug: string;
  readonly repositories: IpRepositoriesBundle;
  readonly navigation: IpNavigationPort;
  readonly logger: FrontendLoggerPort;
  readonly openCommandPalette: () => void;
  readonly capabilities: ReadonlySet<string>;
  readonly isPlatformAdmin: boolean;
  readonly hasCapability: (capability: IpCapabilityValue | string) => boolean;
}

export const IpWorkspaceContext = createContext<IpWorkspaceContextValue | null>(null);

export function useOptionalIpWorkspace(): IpWorkspaceContextValue | null {
  return useContext(IpWorkspaceContext);
}

export function useIpWorkspace(): IpWorkspaceContextValue {
  const ctx = useContext(IpWorkspaceContext);
  if (!ctx) {
    throw new Error('useIpWorkspace must be used inside <IpUIProvider>.');
  }
  return ctx;
}
