import {
  type ApiProblem,
  Button,
  PageHeader,
  Skeleton,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '@soopa/ui';
import { Database } from 'lucide-react';
import React, { useState } from 'react';
import { useConnectionDetailQuery } from '../../application/use-connection-queries';
import { IpCapability } from '../../domain/capabilities';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { IpTransformationsPage } from '../transformations/IpTransformationsPage';
import { ConnectionEntitiesSyncTab } from './ConnectionEntitiesSyncTab';
import { ConnectionOverviewTab } from './ConnectionOverviewTab';
import { resolveConnectionOverviewExtension } from './connection-overview-extensions';

export const ConnectionDetailTab = {
  CONNECTION: 'connection',
  ENTITIES: 'entities',
  TRANSFORMATIONS: 'transformations',
} as const;

export type ConnectionDetailTabValue =
  (typeof ConnectionDetailTab)[keyof typeof ConnectionDetailTab];

const DETAIL_TAB_TRIGGER_CLASS =
  'rounded-none border-b-2 border-transparent bg-transparent px-1 py-2.5 text-sm font-medium text-muted-foreground shadow-none hover:text-foreground data-[state=active]:border-primary data-[state=active]:text-foreground data-[state=active]:bg-transparent data-[state=active]:shadow-none -mb-px';

export interface IpConnectionDetailPageProps {
  readonly connectionId: string;
  readonly initialTab?: ConnectionDetailTabValue;
  readonly onTabChange?: (tab: ConnectionDetailTabValue) => void;
}

export function IpConnectionDetailPage({
  connectionId,
  initialTab = ConnectionDetailTab.CONNECTION,
  onTabChange,
}: IpConnectionDetailPageProps) {
  const { navigation, hasCapability } = useIpWorkspace();
  const canReadCanonical = hasCapability(IpCapability.RECORDS_CANONICAL_READ);
  const [actionProblem, setActionProblem] = useState<ApiProblem | null>(null);
  const [activeTab, setActiveTab] = useState<ConnectionDetailTabValue>(initialTab);
  const [prevInitialTab, setPrevInitialTab] = useState<ConnectionDetailTabValue>(initialTab);
  const [inspectEntityFilter, setInspectEntityFilter] = useState<string | null>(null);

  if (initialTab !== prevInitialTab) {
    setPrevInitialTab(initialTab);
    setActiveTab(initialTab);
  }

  const detailView = useConnectionDetailQuery(connectionId);
  const connection = detailView.data;
  const OverviewExtension = connection
    ? resolveConnectionOverviewExtension(connection.appId)
    : null;

  const handleTabChange = (nextTab: string): void => {
    const resolved: ConnectionDetailTabValue =
      nextTab === ConnectionDetailTab.ENTITIES
        ? ConnectionDetailTab.ENTITIES
        : nextTab === ConnectionDetailTab.TRANSFORMATIONS
          ? ConnectionDetailTab.TRANSFORMATIONS
          : ConnectionDetailTab.CONNECTION;
    setActionProblem(null);
    setActiveTab(resolved);
    onTabChange?.(resolved);
  };

  const handleInspectEntity = (entityName: string) => {
    setInspectEntityFilter(entityName);
    handleTabChange(ConnectionDetailTab.ENTITIES);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title={connection ? connection.name : `Connection ${connectionId}`}
        backButton={{
          label: 'Back to Connections',
          onClick: () => navigation.toConnections(),
        }}
        actions={
          connection && canReadCanonical && navigation.toDataExplorer ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => navigation.toDataExplorer?.(connection.id)}
              className="gap-1.5"
            >
              <Database aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Explore Data</span>
            </Button>
          ) : undefined
        }
      />

      <ApiProblemBanner
        problem={actionProblem ?? detailView.problem}
        onRetry={() => void detailView.refetch()}
      />

      {detailView.isLoading ? (
        <Skeleton className="h-72 w-full rounded-xl" />
      ) : detailView.problem && !connection ? null : !connection ? (
        <div className="rounded-xl border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
          Connection <span className="font-mono text-foreground">{connectionId}</span> was not
          found.
        </div>
      ) : (
        <Tabs value={activeTab} onValueChange={handleTabChange}>
          <TabsList className="w-full justify-start rounded-none border-b border-border bg-transparent p-0 h-auto gap-8">
            <TabsTrigger
              value={ConnectionDetailTab.CONNECTION}
              className={DETAIL_TAB_TRIGGER_CLASS}
            >
              Connection
            </TabsTrigger>
            <TabsTrigger value={ConnectionDetailTab.ENTITIES} className={DETAIL_TAB_TRIGGER_CLASS}>
              Entities
            </TabsTrigger>
            <TabsTrigger
              value={ConnectionDetailTab.TRANSFORMATIONS}
              className={DETAIL_TAB_TRIGGER_CLASS}
            >
              Transformations
            </TabsTrigger>
          </TabsList>

          <TabsContent value={ConnectionDetailTab.CONNECTION} className="space-y-6 pt-4">
            <ConnectionOverviewTab
              connection={connection}
              onProblem={setActionProblem}
              onDeactivated={() => navigation.toConnections()}
              onDeleted={() => navigation.toConnections()}
            />
            {OverviewExtension ? (
              <OverviewExtension connection={connection} onProblem={setActionProblem} />
            ) : null}
          </TabsContent>

          <TabsContent value={ConnectionDetailTab.ENTITIES} className="pt-4">
            <ConnectionEntitiesSyncTab
              connectionId={connection.id}
              connection={connection}
              initialExpandedEntity={inspectEntityFilter}
              onInspectEntity={handleInspectEntity}
              onOpenTrace={(traceId) => navigation.toTraceDetail(traceId)}
              onProblem={setActionProblem}
            />
          </TabsContent>

          <TabsContent value={ConnectionDetailTab.TRANSFORMATIONS} className="pt-4">
            <IpTransformationsPage embedded initialConnectionId={connection.id} />
          </TabsContent>
        </Tabs>
      )}
    </div>
  );
}
