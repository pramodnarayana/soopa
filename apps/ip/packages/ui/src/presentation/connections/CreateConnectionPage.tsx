import { PageHeader, Skeleton } from '@soopa/ui';
import React, { useState } from 'react';
import { useCatalogAppSpecQuery } from '../../application/use-catalog-queries';
import { IpCapability } from '../../domain/capabilities';
import type { CatalogAppSummary } from '../../domain/catalog';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { CreateConnectionCatalogStep } from './CreateConnectionCatalogStep';
import { CreateConnectionSpecStep } from './CreateConnectionSpecStep';

export interface CreateConnectionPageProps {
  readonly initialAppId?: string;
  readonly initialApp?: CatalogAppSummary | null;
  readonly onAppIdChange?: (appId: string | undefined) => void;
  readonly onBack?: () => void;
  readonly onCreated?: (connectionId: string) => void;
}

export function CreateConnectionPage({
  initialAppId,
  initialApp = null,
  onAppIdChange,
  onBack,
  onCreated,
}: CreateConnectionPageProps = {}): React.JSX.Element {
  const { navigation, hasCapability } = useIpWorkspace();
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const [selectedApp, setSelectedApp] = useState<CatalogAppSummary | null>(initialApp);
  const [selectedAppIdOverride, setSelectedAppIdOverride] = useState<string | null>(null);
  const [prevInitialAppId, setPrevInitialAppId] = useState<string | undefined>(initialAppId);

  if (initialAppId !== prevInitialAppId) {
    setPrevInitialAppId(initialAppId);
    setSelectedAppIdOverride(null);
    if (!initialAppId || (selectedApp && selectedApp.appId !== initialAppId)) {
      setSelectedApp(initialApp && initialApp.appId === initialAppId ? initialApp : null);
    }
  }

  const activeAppId =
    selectedAppIdOverride !== null
      ? selectedAppIdOverride || null
      : (selectedApp?.appId ?? initialAppId ?? null);
  const specView = useCatalogAppSpecQuery(canWriteFlows ? activeAppId : null);

  const handleBack = (): void => {
    if (onBack) {
      onBack();
    } else {
      navigation.toConnections();
    }
  };

  if (!canWriteFlows) {
    return (
      <div className="space-y-6">
        <PageHeader
          title="New Connection"
          backButton={{
            label: 'Connections',
            onClick: handleBack,
          }}
        />
        <IpAccessRestrictedCard
          title="Connection Provisioning Restricted"
          description="Creating or modifying integration connections requires flow write permissions in this tenant."
          requiredCapability={IpCapability.FLOWS_WRITE}
          backLabel="Back to Connections"
          onBack={handleBack}
        />
      </div>
    );
  }

  const handleCreated = (connectionId: string): void => {
    if (onCreated) {
      onCreated(connectionId);
    } else {
      navigation.toConnectionDetail(connectionId);
    }
  };

  const displayName = specView.data?.displayName ?? selectedApp?.displayName ?? activeAppId;

  return (
    <div className="space-y-6">
      <PageHeader
        title={activeAppId ? `Connect ${displayName}` : 'New Connection'}
        description={
          activeAppId
            ? 'Configure authentication, test connectivity, and register this encrypted connection.'
            : 'Choose a connector from the catalog to link a new source or destination.'
        }
        backButton={{
          label: 'Connections',
          onClick: handleBack,
        }}
      />

      {!activeAppId ? (
        <CreateConnectionCatalogStep
          onSelectApp={(app) => {
            setSelectedApp(app);
            setSelectedAppIdOverride(app.appId);
            onAppIdChange?.(app.appId);
          }}
          onCancel={handleBack}
        />
      ) : specView.isLoading ? (
        <Skeleton className="h-64 w-full rounded-xl" />
      ) : specView.problem || !specView.data ? (
        <div className="space-y-4">
          <ApiProblemBanner problem={specView.problem} onRetry={() => void specView.refetch()} />
          {!specView.problem ? (
            <div className="rounded-xl border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
              Connector specification for{' '}
              <span className="font-mono text-foreground">{activeAppId}</span> was not found.
            </div>
          ) : null}
        </div>
      ) : (
        <CreateConnectionSpecStep
          key={specView.data.appId}
          spec={specView.data}
          iconUrl={selectedApp?.iconUrl}
          defaultName={`${specView.data.displayName} Primary`}
          onChangeConnector={() => {
            setSelectedApp(null);
            setSelectedAppIdOverride('');
            onAppIdChange?.(undefined);
          }}
          onCancel={handleBack}
          onCreated={handleCreated}
        />
      )}
    </div>
  );
}
