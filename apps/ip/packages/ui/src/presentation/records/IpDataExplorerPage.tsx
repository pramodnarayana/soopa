import {
  Button,
  PageHeader,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '@soopa/ui';
import { useQueryClient } from '@tanstack/react-query';
import { Filter, RefreshCw } from 'lucide-react';
import React, { useMemo, useState } from 'react';
import { ipQueryKeys } from '../../application/query-keys';
import { useConnectionsQuery } from '../../application/use-connection-queries';
import { IpCapability } from '../../domain/capabilities';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { IpGemCrosswalkPanel } from '../gem/IpGemCrosswalkPanel';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { DataExplorer } from './DataExplorer';

export interface IpDataExplorerPageProps {
  readonly initialConnectionId?: string;
  readonly initialEntityKey?: string;
  readonly initialTab?: 'records' | 'gem';
  readonly onConnectionChange?: (connectionId: string | undefined) => void;
  readonly onEntityChange?: (entityKey: string | undefined) => void;
  readonly onTabChange?: (tab: 'records' | 'gem') => void;
}

export function IpDataExplorerPage({
  initialConnectionId,
  initialEntityKey,
  initialTab,
  onConnectionChange,
  onEntityChange,
  onTabChange,
}: IpDataExplorerPageProps = {}) {
  const { tenantId, hasCapability } = useIpWorkspace();
  const canReadCanonical = hasCapability(IpCapability.RECORDS_CANONICAL_READ);
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const queryClient = useQueryClient();
  const connectionsQuery = useConnectionsQuery(undefined, canReadCanonical && canReadFlows);
  const [selectedConnectionId, setSelectedConnectionId] = useState<string>(
    initialConnectionId || 'all',
  );
  const [prevInitialConnectionId, setPrevInitialConnectionId] = useState(initialConnectionId);
  const [activeTab, setActiveTab] = useState<'records' | 'gem'>(initialTab ?? 'records');
  const [prevInitialTab, setPrevInitialTab] = useState(initialTab);

  if (initialConnectionId !== prevInitialConnectionId) {
    setPrevInitialConnectionId(initialConnectionId);
    setSelectedConnectionId(initialConnectionId || 'all');
  }
  if (initialTab !== prevInitialTab) {
    setPrevInitialTab(initialTab);
    setActiveTab(initialTab ?? 'records');
  }

  const connections = useMemo(() => connectionsQuery.data ?? [], [connectionsQuery.data]);
  const connectionNamesById = useMemo(
    () => new Map(connections.map((c) => [c.id, c.name || c.id])),
    [connections],
  );

  if (!canReadCanonical) {
    return (
      <div className="space-y-6">
        <PageHeader title="Data Explorer" />
        <IpAccessRestrictedCard
          title="Data Explorer Restricted"
          description="Exploring normalized business records and interval streams requires canonical record read permissions in this tenant."
          requiredCapability={IpCapability.RECORDS_CANONICAL_READ}
        />
      </div>
    );
  }

  const handleRefresh = () => {
    if (canReadFlows) {
      void connectionsQuery.refetch();
    }
    void queryClient.invalidateQueries({ queryKey: ipQueryKeys.records.all(tenantId) });
    void queryClient.invalidateQueries({ queryKey: ipQueryKeys.gem.all(tenantId) });
    void queryClient.invalidateQueries({ queryKey: ipQueryKeys.intervals.all(tenantId) });
    void queryClient.invalidateQueries({ queryKey: ipQueryKeys.traces.all(tenantId) });
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Data Explorer"
        actions={
          <div className="flex items-center gap-3">
            {canReadFlows ? (
              <div className="flex items-center gap-2">
                <Filter aria-hidden="true" className="h-3.5 w-3.5 text-muted-foreground" />
                <Select
                  value={selectedConnectionId}
                  onValueChange={(val) => {
                    setSelectedConnectionId(val);
                    onConnectionChange?.(val === 'all' ? undefined : val);
                  }}
                >
                  <SelectTrigger aria-label="Filter by connection" className="h-8 w-48 text-xs">
                    <SelectValue placeholder="All Connections" />
                  </SelectTrigger>
                  <SelectContent className="text-xs">
                    <SelectItem value="all">All Connections</SelectItem>
                    {connections.map((c) => (
                      <SelectItem key={c.id} value={c.id}>
                        {c.name || c.id}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            ) : null}
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleRefresh}
              className="gap-1.5"
            >
              <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Refresh</span>
            </Button>
          </div>
        }
      />

      {canReadFlows ? (
        <ApiProblemBanner
          problem={connectionsQuery.problem}
          onRetry={() => void connectionsQuery.refetch()}
        />
      ) : null}

      <Tabs
        value={activeTab}
        onValueChange={(next) => {
          if (next === 'records' || next === 'gem') {
            setActiveTab(next);
            onTabChange?.(next);
          }
        }}
        className="space-y-4"
      >
        <TabsList>
          <TabsTrigger value="records">Synced Records</TabsTrigger>
          <TabsTrigger value="gem">Identity Crosswalk (GEM)</TabsTrigger>
        </TabsList>

        <TabsContent value="records" className="pt-1">
          <DataExplorer
            connectionId={selectedConnectionId === 'all' ? undefined : selectedConnectionId}
            connectionNamesById={connectionNamesById}
            initialEntityKey={initialEntityKey}
            onEntityChange={onEntityChange}
          />
        </TabsContent>

        <TabsContent value="gem" className="pt-1">
          <IpGemCrosswalkPanel
            connectionId={selectedConnectionId === 'all' ? undefined : selectedConnectionId}
          />
        </TabsContent>
      </Tabs>
    </div>
  );
}
