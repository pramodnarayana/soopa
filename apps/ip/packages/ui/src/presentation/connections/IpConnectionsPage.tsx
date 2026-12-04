import {
  Button,
  ConfirmActionDialog,
  Input,
  PageHeader,
  Skeleton,
  StatusBadge,
  StatusTone,
  Tabs,
  TabsList,
  TabsTrigger,
} from '@soopa/ui';
import {
  Cable,
  Cloud,
  CreditCard,
  Globe,
  Layers,
  LayoutGrid,
  Plus,
  Search,
  Server,
  Webhook,
  Zap,
} from 'lucide-react';
import React, { useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { useCatalogAppsQuery } from '../../application/use-catalog-queries';
import {
  useConnectionsQuery,
  useDeleteConnectionMutation,
} from '../../application/use-connection-queries';
import { IpCapability } from '../../domain/capabilities';
import type { CatalogAppSummary } from '../../domain/catalog';
import { type Connection, groupActiveConnectionsByApp } from '../../domain/connection';
import {
  CatalogAppCategory,
  ConnectorRuntimeArchitecture,
  EngineConnectorId,
} from '../../domain/enums';
import type { IpConnectionsSearchParams } from '../../domain/search-params';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { ActiveConnectionCard } from './ActiveConnectionCard';

const MAIN_TAB_DIRECTORY = 'directory';
const MAIN_TAB_ACTIVE = 'active';

const CATEGORY_LABELS: Readonly<Record<string, string>> = {
  API: 'API & REST',
  BILLING: 'Billing',
  CRM: 'CRM',
  ERP: 'ERP',
  ITSM: 'ITSM',
  SANDBOX: 'Sandbox',
  STORAGE: 'Storage',
};

function formatCategoryLabel(rawCategory: string): string {
  const normalized = rawCategory.trim().toUpperCase();
  const known = CATEGORY_LABELS[normalized];
  if (known) {
    return known;
  }
  return normalized
    .split(/[_\s-]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1).toLowerCase())
    .join(' ');
}

function deriveCategoryPills(
  apps: readonly CatalogAppSummary[],
): ReadonlyArray<{ readonly label: string; readonly value: string }> {
  const seen = new Set<string>();
  const dynamicPills: Array<{ readonly label: string; readonly value: string }> = [];
  for (const app of apps) {
    const raw = app.category.trim();
    if (!raw) continue;
    const upper = raw.toUpperCase();
    if (seen.has(upper)) continue;
    seen.add(upper);
    dynamicPills.push({ label: formatCategoryLabel(raw), value: raw });
  }
  dynamicPills.sort((a, b) => a.label.localeCompare(b.label));
  return [{ label: 'All', value: '' }, ...dynamicPills];
}

function getAppIcon(
  category?: string | null,
  runtimeArchitecture?: string | null,
  appId?: string | null,
) {
  const normalizedAppId = appId?.toLowerCase();
  if (normalizedAppId === EngineConnectorId.WEBHOOK || normalizedAppId?.includes('webhook')) {
    return <Webhook className="h-5 w-5 text-[var(--status-replay-fg)]" />;
  }
  const cat = category?.toUpperCase();
  const arch = runtimeArchitecture?.toUpperCase();
  if (cat === CatalogAppCategory.API || arch === ConnectorRuntimeArchitecture.GENERIC_HTTP)
    return <Globe className="h-5 w-5 text-brand-ink" />;
  if (cat === CatalogAppCategory.BILLING)
    return <CreditCard className="h-5 w-5 text-status-healthy-fg" />;
  if (cat === CatalogAppCategory.CRM) return <Cloud className="h-5 w-5 text-brand-ink" />;
  if (cat === CatalogAppCategory.STORAGE || arch === ConnectorRuntimeArchitecture.NATIVE_PROTOCOL)
    return <Server className="h-5 w-5 text-status-warning-fg" />;
  if (cat === CatalogAppCategory.SANDBOX || arch === ConnectorRuntimeArchitecture.NATIVE_SIMULATOR)
    return <Zap className="h-5 w-5 text-brand-ink" />;
  return <Layers className="h-5 w-5 text-brand-ink" />;
}

export interface IpConnectionsPageProps {
  readonly initialTab?: typeof MAIN_TAB_DIRECTORY | typeof MAIN_TAB_ACTIVE;
  readonly initialSearch?: string;
  readonly onSearchChange?: (next: IpConnectionsSearchParams) => void;
}

export function IpConnectionsPage({
  initialTab = MAIN_TAB_DIRECTORY,
  initialSearch = '',
  onSearchChange,
}: IpConnectionsPageProps = {}) {
  const { navigation, tenantSlug, baseUrl, hasCapability } = useIpWorkspace();
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const [mainTab, setMainTab] = useState<'directory' | 'active'>(initialTab);
  const [prevInitialTab, setPrevInitialTab] = useState(initialTab);
  const [activeSearch, setActiveSearch] = useState(initialSearch);
  const [search, setSearch] = useState(initialSearch);
  const [debouncedSearch, setDebouncedSearch] = useState(initialSearch.trim());
  const [prevInitialSearch, setPrevInitialSearch] = useState(initialSearch);
  const [selectedCategory, setSelectedCategory] = useState<string>('');
  const [lastEmittedUrl, setLastEmittedUrl] = useState<{
    readonly tab: 'directory' | 'active';
    readonly q: string;
  }>(() => ({
    tab: initialTab,
    q: initialSearch.trim(),
  }));
  const [connectionToDelete, setConnectionToDelete] = useState<Connection | null>(null);
  const [deleteErrorMessage, setDeleteErrorMessage] = useState<string | null>(null);
  const deleteMutation = useDeleteConnectionMutation();

  if (initialTab !== prevInitialTab) {
    setPrevInitialTab(initialTab);
    if (initialTab !== lastEmittedUrl.tab) {
      setMainTab(initialTab);
      setLastEmittedUrl((prev) => ({ ...prev, tab: initialTab }));
    }
  }
  if (initialSearch !== prevInitialSearch) {
    setPrevInitialSearch(initialSearch);
    const trimmedInit = initialSearch.trim();
    if (trimmedInit !== lastEmittedUrl.q) {
      setSearch(initialSearch);
      setActiveSearch(initialSearch);
      setDebouncedSearch(trimmedInit);
      setLastEmittedUrl((prev) => ({ ...prev, q: trimmedInit }));
    }
  }

  useEffect(() => {
    const raw = mainTab === MAIN_TAB_DIRECTORY ? search : activeSearch;
    const trimmed = raw.trim();
    const timer = setTimeout(() => {
      setDebouncedSearch(trimmed);
      if (lastEmittedUrl.tab !== mainTab || lastEmittedUrl.q !== trimmed) {
        setLastEmittedUrl({ tab: mainTab, q: trimmed });
        onSearchChange?.({
          tab: mainTab === MAIN_TAB_DIRECTORY ? undefined : mainTab,
          q: trimmed || undefined,
        });
      }
    }, 250);
    return () => clearTimeout(timer);
  }, [search, activeSearch, mainTab, lastEmittedUrl, onSearchChange]);

  const handleTabSwitch = (nextTab: 'directory' | 'active'): void => {
    setMainTab(nextTab);
    const currentQuery = (nextTab === MAIN_TAB_DIRECTORY ? search : activeSearch).trim();
    setDebouncedSearch(currentQuery);
    if (lastEmittedUrl.tab !== nextTab || lastEmittedUrl.q !== currentQuery) {
      setLastEmittedUrl({ tab: nextTab, q: currentQuery });
      onSearchChange?.({
        tab: nextTab === MAIN_TAB_DIRECTORY ? undefined : nextTab,
        q: currentQuery || undefined,
      });
    }
  };

  // 1. Fetch catalog apps once for both plugin directory filtering and active connection metadata
  const catalogView = useCatalogAppsQuery();
  const allCatalogApps = catalogView.data ?? [];
  const apps = useMemo(() => {
    const q = debouncedSearch.toLowerCase();
    return allCatalogApps.filter((app) => {
      if (selectedCategory && app.category.toUpperCase() !== selectedCategory.toUpperCase()) {
        return false;
      }
      if (!q) {
        return true;
      }
      return (
        app.displayName.toLowerCase().includes(q) ||
        app.appId.toLowerCase().includes(q) ||
        app.category.toLowerCase().includes(q) ||
        app.authType.toLowerCase().includes(q) ||
        app.runtimeArchitecture.toLowerCase().includes(q)
      );
    });
  }, [allCatalogApps, selectedCategory, debouncedSearch]);

  const catalogAppsById = useMemo(() => {
    const map = new Map<string, CatalogAppSummary>();
    for (const app of allCatalogApps) {
      map.set(app.appId, app);
    }
    return map;
  }, [allCatalogApps]);

  const categoryPills = useMemo(() => deriveCategoryPills(allCatalogApps), [allCatalogApps]);

  // 2. Fetch all connections for badge count and Active Apps card grid
  const allConnectionsView = useConnectionsQuery();
  const connections = allConnectionsView.data ?? [];
  const connectionsByApp = useMemo(() => groupActiveConnectionsByApp(connections), [connections]);

  // 3. Filter connections for Active Apps tab
  const filteredConnections = useMemo<Connection[]>(() => {
    const q = activeSearch.trim().toLowerCase();
    if (!q) return [...connections];
    return connections.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        c.appId.toLowerCase().includes(q) ||
        c.status.toLowerCase().includes(q) ||
        c.authType.toLowerCase().includes(q),
    );
  }, [connections, activeSearch]);

  const handleConnectApp = (app: CatalogAppSummary) => {
    navigation.toCreateConnection(app.appId);
  };

  const handleConfirmDelete = async () => {
    if (!connectionToDelete) return;
    setDeleteErrorMessage(null);
    const res = await deleteMutation.mutateAsync(connectionToDelete.id);
    if (res.ok) {
      toast.success(
        `Connection "${connectionToDelete.name}" deleted. Historical entities and synced data preserved.`,
      );
      setConnectionToDelete(null);
    } else {
      setDeleteErrorMessage(res.error.message || 'Failed to delete connection.');
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader title="Connections" />

      <Tabs
        value={mainTab}
        onValueChange={(next) => {
          const resolved = next === MAIN_TAB_ACTIVE ? MAIN_TAB_ACTIVE : MAIN_TAB_DIRECTORY;
          handleTabSwitch(resolved);
        }}
      >
        <TabsList>
          <TabsTrigger value={MAIN_TAB_DIRECTORY} className="gap-1.5">
            <LayoutGrid className="h-4 w-4" />
            <span>Catalog ({apps.length})</span>
          </TabsTrigger>
          <TabsTrigger value={MAIN_TAB_ACTIVE} className="gap-1.5">
            <Cable className="h-4 w-4" />
            <span>Active Connections ({connections.length})</span>
          </TabsTrigger>
        </TabsList>
      </Tabs>

      {mainTab === MAIN_TAB_DIRECTORY ? (
        <div className="space-y-5">
          {/* Search & Category Filter Toolbar */}
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="relative w-full max-w-md">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                aria-label="Search catalog apps"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search apps by name, category, or protocol..."
                className="pl-9"
              />
            </div>

            <div className="flex flex-wrap gap-1.5">
              {categoryPills.map((cat) => {
                const isSelected = selectedCategory === cat.value;
                return (
                  <Button
                    key={cat.value}
                    type="button"
                    size="sm"
                    variant={isSelected ? 'default' : 'outline'}
                    aria-pressed={isSelected}
                    onClick={() => setSelectedCategory(cat.value)}
                    className="h-8 rounded-lg text-xs"
                  >
                    {cat.label}
                  </Button>
                );
              })}
            </div>
          </div>

          <ApiProblemBanner
            problem={catalogView.problem}
            onRetry={() => void catalogView.refetch()}
          />

          {catalogView.isLoading ? (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
              {Array.from({ length: 6 }).map((_, i) => (
                <Skeleton key={i} className="h-44 w-full rounded-2xl" />
              ))}
            </div>
          ) : apps.length === 0 ? (
            <div className="flex min-h-[240px] flex-col items-center justify-center rounded-2xl border border-dashed border-border p-8 text-center">
              <LayoutGrid className="h-8 w-8 text-muted-foreground" />
              <h3 className="mt-3 font-semibold text-foreground">No Apps Found</h3>
              <p className="mt-1 max-w-sm text-xs text-muted-foreground">
                No catalog connectors matched your search or category filter. Try clearing your
                filters.
              </p>
              {(search || selectedCategory) && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setSearch('');
                    setSelectedCategory('');
                  }}
                  className="mt-4"
                >
                  Clear Filters
                </Button>
              )}
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
              {apps.map((app) => {
                const installedList = connectionsByApp.get(app.appId) ?? [];
                const isInstalled = installedList.length > 0;
                return (
                  <div
                    key={app.appId}
                    className="flex flex-col justify-between rounded-2xl border border-border bg-card p-5 shadow-xs transition-all hover:border-primary/50 hover:shadow-md"
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex items-center gap-3">
                        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-border bg-muted/60">
                          {getAppIcon(app.category, app.runtimeArchitecture, app.appId)}
                        </div>
                        <div>
                          <h3 className="font-semibold text-foreground text-sm leading-tight">
                            {app.displayName}
                          </h3>
                          <span className="font-mono text-xs text-muted-foreground">
                            {app.category} · {app.appId}
                          </span>
                        </div>
                      </div>
                      {isInstalled ? (
                        <StatusBadge
                          label={`${installedList.length} Connected`}
                          tone={StatusTone.HEALTHY}
                        />
                      ) : null}
                    </div>

                    <div className="mt-5 flex items-center justify-between border-t border-border/60 pt-3">
                      <StatusBadge label={app.authType} tone={StatusTone.NEUTRAL} />
                      {canWriteFlows ? (
                        <Button
                          type="button"
                          size="sm"
                          variant={isInstalled ? 'outline' : 'default'}
                          onClick={() => handleConnectApp(app)}
                          className="gap-1.5 font-medium"
                        >
                          <Plus className="h-4 w-4" />
                          <span>{isInstalled ? 'Add Another' : 'Connect'}</span>
                        </Button>
                      ) : null}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-5">
          <ApiProblemBanner
            problem={allConnectionsView.problem}
            onRetry={() => void allConnectionsView.refetch()}
          />

          {/* Search and Count Toolbar */}
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="relative w-full max-w-md">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                aria-label="Search active connections"
                value={activeSearch}
                onChange={(e) => setActiveSearch(e.target.value)}
                placeholder="Search active apps by name, connector, or status..."
                className="pl-9"
              />
            </div>
            <span className="text-xs text-muted-foreground tabular-nums">
              {filteredConnections.length} configured
            </span>
          </div>

          {allConnectionsView.isLoading ? (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
              {Array.from({ length: 6 }).map((_, i) => (
                <Skeleton key={i} className="h-48 w-full rounded-2xl" />
              ))}
            </div>
          ) : filteredConnections.length === 0 ? (
            <div className="flex min-h-[240px] flex-col items-center justify-center rounded-2xl border border-dashed border-border p-8 text-center">
              <Cable className="h-8 w-8 text-muted-foreground" />
              <h3 className="mt-3 font-semibold text-foreground">No Active Apps</h3>
              <p className="mt-1 max-w-sm text-xs text-muted-foreground">
                No active connections matched your search. Explore the Catalog to connect your first
                integration.
              </p>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => handleTabSwitch(MAIN_TAB_DIRECTORY)}
                className="mt-4"
              >
                Browse Catalog
              </Button>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
              {filteredConnections.map((conn) => {
                const catalogApp = catalogAppsById.get(conn.appId);
                return (
                  <ActiveConnectionCard
                    key={conn.id}
                    connection={conn}
                    catalogApp={catalogApp}
                    appIcon={getAppIcon(
                      catalogApp?.category,
                      catalogApp?.runtimeArchitecture,
                      conn.appId,
                    )}
                    baseUrl={baseUrl}
                    tenantSlug={tenantSlug}
                    detailHref={navigation.getConnectionHref?.(conn.id)}
                    onOpenDetail={(id) => navigation.toConnectionDetail(id)}
                    onRequestDelete={
                      canWriteFlows
                        ? (c) => {
                            setDeleteErrorMessage(null);
                            setConnectionToDelete(c);
                          }
                        : undefined
                    }
                  />
                );
              })}
            </div>
          )}
        </div>
      )}

      <ConfirmActionDialog
        open={connectionToDelete !== null}
        onOpenChange={(open) => {
          if (!open) {
            setDeleteErrorMessage(null);
            setConnectionToDelete(null);
          }
        }}
        title="Delete Connection"
        description={
          <>
            Are you sure you want to delete{' '}
            <span className="font-semibold text-foreground">{connectionToDelete?.name}</span>?
            Historical entities and synced data will remain preserved.
          </>
        }
        confirmLabel="Delete Connection"
        pendingLabel="Deleting..."
        isPending={deleteMutation.isPending}
        errorMessage={deleteErrorMessage}
        onConfirm={() => void handleConfirmDelete()}
      />
    </div>
  );
}
