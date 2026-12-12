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
  useBlueprintsQuery,
  useStitchesQuery,
  useStitchRunsQuery,
  useUpdateStitchMutation,
} from '../../application/use-stitch-queries';
import { IpCapability } from '../../domain/capabilities';
import type { Connection } from '../../domain/connection';
import { StitchStatus } from '../../domain/enums';
import type { IpStitchesSearchParams } from '../../domain/search-params';
import type { BlueprintSummary, Stitch } from '../../domain/stitch';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { DeleteStitchDialog } from './DeleteStitchDialog';
import { DispatchCanonicalEventSheet } from './DispatchCanonicalEventSheet';
import { ActiveStitchesTable, StitchRunsTable } from './StitchesTables';

export { ActiveStitchesTable, StitchRunsTable } from './StitchesTables';

export type StitchStatusFilter = 'ALL' | 'ACTIVE' | 'DRAFT' | 'PAUSED';

export interface IpStitchesPageProps {
  readonly initialState?: StitchStatusFilter;
  readonly initialSearch?: string;
  readonly onSearchChange?: (next: IpStitchesSearchParams) => void;
}

export function IpStitchesPage({
  initialState = 'ALL',
  initialSearch = '',
  onSearchChange,
}: IpStitchesPageProps = {}): React.JSX.Element {
  const { navigation, hasCapability } = useIpWorkspace();
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const [statusFilter, setStatusFilter] = useState<StitchStatusFilter>(initialState);
  const [prevInitialState, setPrevInitialState] = useState<StitchStatusFilter>(initialState);
  const [categoryFilter, setCategoryFilter] = useState<string>('ALL');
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
  const [dispatchStitchId, setDispatchStitchId] = useState<string | undefined>(undefined);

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
  const blueprintsView = useBlueprintsQuery();
  const connectionsView = useConnectionsQuery();
  const catalogAppsById = useCatalogAppLookup();
  const runsView = useStitchRunsQuery();
  const updateMutation = useUpdateStitchMutation();

  const blueprintsById = useMemo(() => {
    const map = new Map<string, BlueprintSummary>();
    for (const bp of blueprintsView.data ?? []) {
      map.set(bp.id, bp);
    }
    return map;
  }, [blueprintsView.data]);

  const connectionsById = useMemo(() => {
    const map = new Map<string, Connection>();
    for (const conn of connectionsView.data ?? []) {
      map.set(conn.id, conn);
    }
    return map;
  }, [connectionsView.data]);

  const handleToggleState = async (stitch: Stitch): Promise<void> => {
    const nextStatus =
      stitch.status === StitchStatus.ACTIVE ? StitchStatus.PAUSED : StitchStatus.ACTIVE;
    const res = await updateMutation.mutateAsync({
      stitchId: stitch.id,
      input: { status: nextStatus },
    });
    if (!res.ok) {
      toast.error(res.error.message || 'Failed to update Stitch status');
      return;
    }
    toast.success(nextStatus === StitchStatus.ACTIVE ? 'Stitch activated' : 'Stitch paused');
  };

  const handleOpenDispatchForStitch = (stitch: Stitch): void => {
    setDispatchStitchId(stitch.id);
    setDispatchOpen(true);
  };

  const allStitches = stitchesView.data ?? [];

  const availableCategories = useMemo(() => {
    const categories = new Set<string>();
    for (const stitch of allStitches) {
      const cat = blueprintsById.get(stitch.blueprintId)?.category;
      if (cat) categories.add(cat);
    }
    return Array.from(categories).sort();
  }, [allStitches, blueprintsById]);

  const filteredStitches = useMemo(() => {
    return allStitches.filter((stitch) => {
      if (statusFilter !== 'ALL' && stitch.status !== statusFilter) return false;

      if (categoryFilter !== 'ALL') {
        const bpCategory = blueprintsById.get(stitch.blueprintId)?.category ?? '';
        if (bpCategory !== categoryFilter) return false;
      }

      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase().trim();
        const bp = blueprintsById.get(stitch.blueprintId);
        const matchesName = stitch.name.toLowerCase().includes(q);
        const matchesDescription = stitch.description.toLowerCase().includes(q);
        const matchesBlueprint = (bp?.name ?? '').toLowerCase().includes(q);
        const matchesCategory = (bp?.category ?? '').toLowerCase().includes(q);
        if (!matchesName && !matchesDescription && !matchesBlueprint && !matchesCategory) {
          return false;
        }
      }

      return true;
    });
  }, [allStitches, statusFilter, categoryFilter, searchQuery, blueprintsById]);

  const activeCount = useMemo(
    () => allStitches.filter((s) => s.status === StitchStatus.ACTIVE).length,
    [allStitches],
  );
  const draftCount = useMemo(
    () => allStitches.filter((s) => s.status === StitchStatus.DRAFT).length,
    [allStitches],
  );
  const pausedCount = useMemo(
    () => allStitches.filter((s) => s.status === StitchStatus.PAUSED).length,
    [allStitches],
  );

  const combinedProblem =
    stitchesView.problem ?? blueprintsView.problem ?? runsView.problem ?? connectionsView.problem;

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
                  setDispatchStitchId(undefined);
                  setDispatchOpen(true);
                }}
                className="gap-1.5"
              >
                <Send className="h-3.5 w-3.5" />
                <span>Test Dispatch</span>
              </Button>
              {navigation.toStitchMapper ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => navigation.toStitchMapper?.()}
                  className="gap-1.5"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  <span>Field Mapper</span>
                </Button>
              ) : null}
              <Button
                type="button"
                size="sm"
                onClick={() => navigation.toCreateStitch()}
                className="gap-1.5"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Create Stitch</span>
              </Button>
            </div>
          ) : undefined
        }
      />

      <ApiProblemBanner
        problem={combinedProblem}
        onRetry={() => {
          void stitchesView.refetch();
          void blueprintsView.refetch();
          void runsView.refetch();
          void connectionsView.refetch();
        }}
      />

      <div className="flex flex-col justify-between gap-3 border-b border-border/60 pb-1 sm:flex-row sm:items-center">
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
              <TabsTrigger value="stitches" className="px-3 text-xs">
                Stitches ({allStitches.length})
              </TabsTrigger>
              <TabsTrigger value="runs" className="px-3 text-xs">
                Execution Runs ({(runsView.data ?? []).length})
              </TabsTrigger>
            </TabsList>
          </Tabs>

          {mainView === 'stitches' ? (
            <div className="ml-1 hidden items-center gap-1 border-l border-border/80 pl-3 sm:flex">
              <Button
                type="button"
                variant={statusFilter === 'ALL' ? 'secondary' : 'ghost'}
                size="sm"
                aria-pressed={statusFilter === 'ALL'}
                onClick={() => setStatusFilter('ALL')}
                className="h-7 px-2.5 text-xs"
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
                variant={statusFilter === 'DRAFT' ? 'secondary' : 'ghost'}
                size="sm"
                aria-pressed={statusFilter === 'DRAFT'}
                onClick={() => setStatusFilter('DRAFT')}
                className="h-7 px-2.5 text-xs text-[var(--status-warning-fg)]"
              >
                Draft ({draftCount})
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
            {availableCategories.length > 0 ? (
              <Select value={categoryFilter} onValueChange={setCategoryFilter}>
                <SelectTrigger className="h-8 w-44 text-xs" aria-label="Filter by category">
                  <SelectValue placeholder="All Categories" />
                </SelectTrigger>
                <SelectContent className="text-xs">
                  <SelectItem value="ALL">All Categories</SelectItem>
                  {availableCategories.map((cat) => (
                    <SelectItem key={cat} value={cat}>
                      {cat}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : null}

            <div className="relative">
              <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search stitches..."
                className="h-8 w-48 pl-8 text-xs sm:w-56"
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
          blueprintsById={blueprintsById}
          connectionsById={connectionsById}
          catalogAppsById={catalogAppsById}
          togglingStitchId={
            updateMutation.isPending ? (updateMutation.variables?.stitchId ?? null) : null
          }
          onOpenStitch={(stitchId) => navigation.toStitchDetail(stitchId)}
          onEditStitch={(s) => navigation.toEditStitch(s.id)}
          onDeleteStitch={(s) => setDeleteStitch(s)}
          onToggleState={(s) => void handleToggleState(s)}
          onDispatchEvent={handleOpenDispatchForStitch}
        />
      ) : (
        <StitchRunsTable
          runs={runsView.data ?? []}
          blueprintsById={blueprintsById}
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
            blueprintName={
              deleteStitch ? blueprintsById.get(deleteStitch.blueprintId)?.name : undefined
            }
          />

          <DispatchCanonicalEventSheet
            open={dispatchOpen}
            onOpenChange={setDispatchOpen}
            onOpenRun={(runId) => navigation.toStitchRun(runId)}
            defaultStitchId={dispatchStitchId}
          />
        </>
      ) : null}
    </div>
  );
}
