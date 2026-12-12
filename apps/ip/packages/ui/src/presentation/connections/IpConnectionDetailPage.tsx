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
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { UNDERLINE_TAB_TRIGGER_CLASS } from '../shared/tab-styles';
import { ConnectionEntitiesSyncTab } from './ConnectionEntitiesSyncTab';
import { ConnectionOverviewTab } from './ConnectionOverviewTab';
import { resolveConnectionOverviewExtension } from './connection-overview-extensions';

export const ConnectionDetailTab = {
  CONNECTION: 'connection',
  ENTITIES: 'entities',
} as const;

export type ConnectionDetailTabValue =
  (typeof ConnectionDetailTab)[keyof typeof ConnectionDetailTab];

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
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const canReadCanonical = hasCapability(IpCapability.RECORDS_CANONICAL_READ);
  const [actionProblem, setActionProblem] = useState<ApiProblem | null>(null);
  const [activeTab, setActiveTab] = useState<ConnectionDetailTabValue>(initialTab);
  const [prevInitialTab, setPrevInitialTab] = useState<ConnectionDetailTabValue>(initialTab);

  if (initialTab !== prevInitialTab) {
    setPrevInitialTab(initialTab);
    setActiveTab(initialTab);
  }

  const detailView = useConnectionDetailQuery(canReadFlows ? connectionId : '');
  const connection = detailView.data;
  const OverviewExtension = connection
    ? resolveConnectionOverviewExtension(connection.appId)
    : null;

  if (!canReadFlows) {
    return (
      <div className="space-y-6">
        <PageHeader
          title={`Connection ${connectionId}`}
          backButton={{
            label: 'Back to Connections',
            onClick: () => navigation.toConnections(),
          }}
        />
        <IpAccessRestrictedCard
          title="Connection inspection restricted"
          description="Viewing connection configuration and subscribed entities requires flow read permissions in this tenant."
          requiredCapability={IpCapability.FLOWS_READ}
        />
      </div>
    );
  }

  const handleTabChange = (nextTab: string): void => {
    const resolved: ConnectionDetailTabValue =
      nextTab === ConnectionDetailTab.ENTITIES
        ? ConnectionDetailTab.ENTITIES
        : ConnectionDetailTab.CONNECTION;
    setActionProblem(null);
    setActiveTab(resolved);
    onTabChange?.(resolved);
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
              className={`${UNDERLINE_TAB_TRIGGER_CLASS} px-1`}
            >
              Connection
            </TabsTrigger>
            <TabsTrigger
              value={ConnectionDetailTab.ENTITIES}
              className={`${UNDERLINE_TAB_TRIGGER_CLASS} px-1`}
            >
              Entities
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
              onProblem={setActionProblem}
            />
          </TabsContent>
        </Tabs>
      )}
    </div>
  );
}
