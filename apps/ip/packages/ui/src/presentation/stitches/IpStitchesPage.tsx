import {
  Button,
  Input,
  PageHeader,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Tabs,
  TabsList,
  TabsTrigger,
} from '@soopa/ui';
import { Plus, Search, Send, Sparkles } from 'lucide-react';
import React, { useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { useCatalogAppLookup } from '../../application/use-catalog-queries';
import { useConnectionsQuery } from '../../application/use-connection-queries';
import {
  useStitchesQuery,
  useStitchRunsQuery,
  useToggleStitchStateMutation,
} from '../../application/use-stitch-queries';
import { IpCapability } from '../../domain/capabilities';
import type { Connection } from '../../domain/connection';
import type { IpStitchesSearchParams } from '../../domain/search-params';
import type { Stitch } from '../../domain/stitch';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { DeleteStitchDialog } from './DeleteStitchDialog';
import { DispatchCanonicalEventSheet } from './DispatchCanonicalEventSheet';
import { ActiveStitchesTable, StitchRunsTable } from './StitchesTables';

export { ActiveStitchesTable, StitchRunsTable } from './StitchesTables';

export type StitchStatusFilter = 'ALL' | 'ACTIVE' | 'PAUSED';

export interface IpStitchesPageProps {
  readonly initialState?: StitchStatusFilter;
  readonly initialSearch?: string;
  readonly onSearchChange?: (next: IpStitchesSearchParams) => void;
}

export function IpStitchesPage({
  initialState = 'ALL',
  initialSearch = '',
  onSearchChange,
}: IpStitchesPageProps = {}) {
  const { navigation, hasCapability } = useIpWorkspace();
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const [statusFilter, setStatusFilter] = useState<StitchStatusFilter>(initialState);
  const [prevInitialState, setPrevInitialState] = useState<StitchStatusFilter>(initialState);
  const [domainFilter, setDomainFilter] = useState<string>('ALL');
  const [searchQuery, setSearchQuery] = useState(initialSearch);
  const [prevInitialSearch, setPrevInitialSearch] = useState(initialSearch);
  const [lastEmittedSearch, setLastEmittedSearch] = useState<{
    readonly state: StitchStatusFilter;
    readonly q: string;
  }>(() => ({
    state: initialState,
    q: initialSearch.trim(),
  }));
  const [mainView, setMainView] = useState<'stitches' | 'runs'>('stitches');

  const [deleteStitch, setDeleteStitch] = useState<Stitch | null>(null);
  const [dispatchOpen, setDispatchOpen] = useState(false);
  const [dispatchCanonicalEventType, setDispatchCanonicalEventType] = useState<string | undefined>(
    undefined,
  );

  if (initialState !== prevInitialState) {
    setPrevInitialState(initialState);
    if (initialState !== lastEmittedSearch.state) {
      setStatusFilter(initialState);
      setLastEmittedSearch((prev) => ({ ...prev, state: initialState }));
    }
  }
  if (initialSearch !== prevInitialSearch) {
    setPrevInitialSearch(initialSearch);
    const trimmedInit = initialSearch.trim();
    if (trimmedInit !== lastEmittedSearch.q) {
      setSearchQuery(initialSearch);
      setLastEmittedSearch((prev) => ({ ...prev, q: trimmedInit }));
    }
  }

  useEffect(() => {
    const trimmed = searchQuery.trim();
    const timer = setTimeout(() => {
      if (lastEmittedSearch.state !== statusFilter || lastEmittedSearch.q !== trimmed) {
        setLastEmittedSearch({ state: statusFilter, q: trimmed });
        onSearchChange?.({
          state: statusFilter === 'ALL' ? undefined : statusFilter,
          q: trimmed || undefined,
        });
      }
    }, 250);
    return () => clearTimeout(timer);
  }, [searchQuery, statusFilter, lastEmittedSearch, onSearchChange]);

  const stitchesView = useStitchesQuery();
  const connectionsView = useConnectionsQuery();
  const catalogAppsById = useCatalogAppLookup();
  const runsView = useStitchRunsQuery();
  const toggleMutation = useToggleStitchStateMutation();

  const connectionsById = useMemo(() => {
    const map = new Map<string, Connection>();
    for (const conn of connectionsView.data ?? []) {
      map.set(conn.id, conn);
    }
    return map;
  }, [connectionsView.data]);

  const connectionNameById = useMemo(() => {
    const map = new Map<string, string>();
    for (const conn of connectionsView.data ?? []) {
      map.set(conn.id, conn.name);
    }
    return map;
  }, [connectionsView.data]);

  const handleToggleState = async (stitch: Stitch) => {
    const res = await toggleMutation.mutateAsync({
      stitchId: stitch.id,
      isActive: !stitch.isActive,
    });
    if (!res.ok) {
      toast.error(res.error.message || 'Failed to update pipeline state');
      return;
    }
    toast.success(stitch.isActive ? 'Pipeline paused' : 'Pipeline activated');
  };

  const handleOpenDispatchForStitch = (stitch: Stitch) => {
    setDispatchCanonicalEventType(stitch.canonicalEventType);
    setDispatchOpen(true);
  };

  const allStitches = stitchesView.data ?? [];

  const availableDomains = useMemo(() => {
    const domains = new Set<string>();
    for (const stitch of allStitches) {
      if (stitch.canonicalEventType) {
        domains.add(stitch.canonicalEventType.split('.')[0]);
      }
    }
    return Array.from(domains).sort();
  }, [allStitches]);

  const filteredStitches = useMemo(() => {
    return allStitches.filter((stitch) => {
      if (statusFilter === 'ACTIVE' && !stitch.isActive) return false;
      if (statusFilter === 'PAUSED' && stitch.isActive) return false;

      if (domainFilter !== 'ALL') {
        const stitchDomain = stitch.canonicalEventType
          ? stitch.canonicalEventType.split('.')[0]
          : '';
        if (stitchDomain !== domainFilter) return false;
      }

      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase().trim();
        const matchesName = (stitch.name ?? '').toLowerCase().includes(q);
        const matchesWorkflow = stitch.workflowId.toLowerCase().includes(q);
        const matchesCanonical = stitch.canonicalEventType.toLowerCase().includes(q);
        if (!matchesName && !matchesWorkflow && !matchesCanonical) return false;
      }

      return true;
    });
  }, [allStitches, statusFilter, domainFilter, searchQuery]);

  const activeCount = useMemo(() => allStitches.filter((s) => s.isActive).length, [allStitches]);
  const pausedCount = useMemo(() => allStitches.filter((s) => !s.isActive).length, [allStitches]);

  const combinedProblem = stitchesView.problem ?? runsView.problem ?? connectionsView.problem;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Stitches"
        actions={
          canWriteFlows ? (
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  setDispatchCanonicalEventType(undefined);
                  setDispatchOpen(true);
                }}
                className="gap-1.5"
              >
                <Send className="h-3.5 w-3.5" />
                <span>Test Event Dispatch</span>
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => navigation.toCreateStitch()}
                className="gap-1.5"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Register Stitch</span>
              </Button>
              <Button
                type="button"
                size="sm"
                onClick={() => {
                  navigation.toStitchMapper?.();
                }}
                className="gap-1.5"
              >
                <Sparkles className="h-3.5 w-3.5" />
                <span>Stitch &amp; Field Mapper</span>
              </Button>
            </div>
          ) : undefined
        }
      />

      <ApiProblemBanner
        problem={combinedProblem}
        onRetry={() => {
          void stitchesView.refetch();
          void runsView.refetch();
          void connectionsView.refetch();
        }}
      />

      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-1 border-b border-border/60">
        <div className="flex items-center gap-2">
          <Tabs
            value={mainView}
            onValueChange={(val) => {
              if (val === 'stitches' || val === 'runs') {
                setMainView(val);
              }
            }}
          >
            <TabsList className="h-8">
              <TabsTrigger value="stitches" className="text-xs px-3">
                Stitches ({allStitches.length})
              </TabsTrigger>
              <TabsTrigger value="runs" className="text-xs px-3">
                Execution Runs ({(runsView.data ?? []).length})
              </TabsTrigger>
            </TabsList>
          </Tabs>

          {mainView === 'stitches' ? (
            <div className="hidden sm:flex items-center border-l border-border/80 pl-3 ml-1 gap-1">
              <Button
                type="button"
                variant={statusFilter === 'ALL' ? 'secondary' : 'ghost'}
                size="sm"
                aria-pressed={statusFilter === 'ALL'}
                onClick={() => setStatusFilter('ALL')}
                className="h-7 text-xs px-2.5"
              >
                All ({allStitches.length})
              </Button>
              <Button
                type="button"
                variant={statusFilter === 'ACTIVE' ? 'secondary' : 'ghost'}
                size="sm"
                aria-pressed={statusFilter === 'ACTIVE'}
                onClick={() => setStatusFilter('ACTIVE')}
                className="h-7 px-2.5 text-xs text-[var(--status-healthy-fg)]"
              >
                Active ({activeCount})
              </Button>
              <Button
                type="button"
                variant={statusFilter === 'PAUSED' ? 'secondary' : 'ghost'}
                size="sm"
                aria-pressed={statusFilter === 'PAUSED'}
                onClick={() => setStatusFilter('PAUSED')}
                className="h-7 px-2.5 text-xs text-muted-foreground"
              >
                Paused ({pausedCount})
              </Button>
            </div>
          ) : null}
        </div>

        {mainView === 'stitches' ? (
          <div className="flex items-center gap-2">
            {availableDomains.length > 0 ? (
              <Select value={domainFilter} onValueChange={(val) => setDomainFilter(val)}>
                <SelectTrigger className="h-8 text-xs w-40" aria-label="Filter by canonical domain">
                  <SelectValue placeholder="All Domains" />
                </SelectTrigger>
                <SelectContent className="text-xs">
                  <SelectItem value="ALL">All Domains</SelectItem>
                  {availableDomains.map((domain) => (
                    <SelectItem key={domain} value={domain}>
                      {domain.toUpperCase()} Domain
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : null}

            <div className="relative">
              <Search className="h-3.5 w-3.5 text-muted-foreground absolute left-2.5 top-1/2 -translate-y-1/2" />
              <Input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search stitches..."
                className="h-8 pl-8 text-xs w-48 sm:w-56"
              />
            </div>
          </div>
        ) : null}
      </div>

      {mainView === 'stitches' ? (
        <ActiveStitchesTable
          stitches={filteredStitches}
          isLoading={stitchesView.isLoading}
          canWriteFlows={canWriteFlows}
          connectionNameById={connectionNameById}
          connectionsById={connectionsById}
          catalogAppsById={catalogAppsById}
          togglingStitchId={
            toggleMutation.isPending ? (toggleMutation.variables?.stitchId ?? null) : null
          }
          onOpenDefinition={(wfId) => navigation.toStitchDefinition(wfId)}
          onEditStitch={(s) => navigation.toEditStitch(s.id)}
          onDeleteStitch={(s) => setDeleteStitch(s)}
          onToggleState={(s) => void handleToggleState(s)}
          onDispatchEvent={handleOpenDispatchForStitch}
        />
      ) : (
        <StitchRunsTable
          runs={runsView.data ?? []}
          isLoading={runsView.isLoading}
          getRunHref={navigation.getStitchRunHref}
          onOpenRun={(runId) => navigation.toStitchRun(runId)}
        />
      )}

      {canWriteFlows ? (
        <>
          <DeleteStitchDialog
            open={Boolean(deleteStitch)}
            onOpenChange={(open) => {
              if (!open) setDeleteStitch(null);
            }}
            stitch={deleteStitch}
          />

          <DispatchCanonicalEventSheet
            open={dispatchOpen}
            onOpenChange={setDispatchOpen}
            onOpenRun={(runId) => navigation.toStitchRun(runId)}
            defaultCanonicalEventType={dispatchCanonicalEventType}
          />
        </>
      ) : null}
    </div>
  );
}
