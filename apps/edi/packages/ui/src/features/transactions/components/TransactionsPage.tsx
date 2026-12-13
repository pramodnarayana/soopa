import { Button } from '@soopa/ui/components/ui/button';
import { DataTable, DataTableColumnHeader } from '@soopa/ui/components/ui/data-table';
import {
  DataTableFacetedFilter,
  type FacetedFilterOption,
} from '@soopa/ui/components/ui/data-table-faceted-filter';
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui/components/ui/select';
import type { ColumnDef, PaginationState, SortingState } from '@tanstack/react-table';
import { Activity, ChevronRight, RefreshCw, RotateCw, X } from 'lucide-react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { usePartnerAccountsQuery } from '../../partner_accounts/api/partnerAccountsApi';
import { useTradingPartnersQuery } from '../../trading_partners/api/tradingPartnerHooks';
import { useBulkReplayTransactionsMutation, useTransactionsQuery } from '../api/transactionsApi';
import {
  TIME_RANGE_PRESETS,
  TRANSACTION_DIRECTION_OPTIONS,
  TRANSACTION_DOC_TYPE_OPTIONS,
  TRANSACTION_STATUS_OPTIONS,
} from '../constants';
import type {
  ReplayCheckpoint,
  SortOrder,
  TimeRangePreset,
  TransactionListParams,
  TransactionOverallStatus,
  TransactionSortField,
  TransactionSummary,
  TransactionsInitialFilters,
} from '../types';
import { computeTimeRangeAfter, formatTimeWindowChip } from '../utils/transactionFormatters';
import {
  CopyTraceIdButton,
  DirectionFlowCell,
  MiniPipelineProgress,
  TransactionDocumentCell,
  TransactionPartnerCell,
  TransactionStatusCell,
  TransactionTimeCell,
} from './TransactionStatusPrimitives';

export interface TransactionsPageProps {
  readonly onTraceClick?: (traceId: string) => void;
  readonly getTraceHref?: (traceId: string) => string;
  readonly initialFilters?: TransactionsInitialFilters;
}

const SORT_COLUMN_MAP: Readonly<Record<string, TransactionSortField>> = {
  document: 'transaction_type',
  partner: 'partner_name',
  direction: 'direction',
  status: 'status',
  created_at: 'created_at',
};

export function TransactionsPage({
  onTraceClick,
  getTraceHref,
  initialFilters,
}: TransactionsPageProps = {}) {
  const { data: partners = [] } = useTradingPartnersQuery();
  const { data: partnerAccounts = [] } = usePartnerAccountsQuery();

  const [searchInput, setSearchInput] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [directionFilter, setDirectionFilter] = useState<Set<string>>(
    () => new Set(initialFilters?.directions ?? []),
  );
  const [statusFilter, setStatusFilter] = useState<Set<string>>(
    () => new Set(initialFilters?.statuses ?? []),
  );
  const [partnerFilter, setPartnerFilter] = useState<Set<string>>(() => new Set());
  const [accountFilter, setAccountFilter] = useState<Set<string>>(() => new Set());
  const [docTypeFilter, setDocTypeFilter] = useState<Set<string>>(
    () => new Set(initialFilters?.transactionTypes ?? []),
  );
  const [timeRange, setTimeRange] = useState<TimeRangePreset>(
    () => initialFilters?.timeRange ?? 'all',
  );
  const [customTimeWindow, setCustomTimeWindow] = useState<{
    readonly after?: string;
    readonly before?: string;
  } | null>(() =>
    initialFilters?.createdAfter || initialFilters?.createdBefore
      ? { after: initialFilters.createdAfter, before: initialFilters.createdBefore }
      : null,
  );
  const [timeRangeAnchorMs, setTimeRangeAnchorMs] = useState<number>(() => Date.now());
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [selectedTraceIds, setSelectedTraceIds] = useState<Set<string>>(() => new Set());

  const [pagination, setPagination] = useState<PaginationState>({
    pageIndex: 0,
    pageSize: 20,
  });
  const [sorting, setSorting] = useState<SortingState>([{ id: 'created_at', desc: true }]);

  const resetPageAndSelection = useCallback(() => {
    setPagination((prev) => (prev.pageIndex === 0 ? prev : { ...prev, pageIndex: 0 }));
    setSelectedTraceIds(new Set());
  }, []);

  useEffect(() => {
    const trimmed = searchInput.trim();
    if (trimmed === debouncedSearch) return;
    const timer = window.setTimeout(() => {
      setDebouncedSearch(trimmed);
      resetPageAndSelection();
    }, 250);
    return () => window.clearTimeout(timer);
  }, [searchInput, debouncedSearch, resetPageAndSelection]);

  const handleDirectionChange = useCallback(
    (next: Set<string>) => {
      setDirectionFilter(next);
      resetPageAndSelection();
    },
    [resetPageAndSelection],
  );
  const handleStatusChange = useCallback(
    (next: Set<string>) => {
      setStatusFilter(next);
      resetPageAndSelection();
    },
    [resetPageAndSelection],
  );
  const handlePartnerChange = useCallback(
    (next: Set<string>) => {
      setPartnerFilter(next);
      if (next.size > 0) {
        const validAccountIds = new Set(
          partnerAccounts.filter((acc) => next.has(acc.trading_partner_id)).map((acc) => acc.id),
        );
        setAccountFilter((prev) => {
          const pruned = new Set([...prev].filter((id) => validAccountIds.has(id)));
          return pruned.size === prev.size ? prev : pruned;
        });
      }
      resetPageAndSelection();
    },
    [partnerAccounts, resetPageAndSelection],
  );
  const handleAccountChange = useCallback(
    (next: Set<string>) => {
      setAccountFilter(next);
      resetPageAndSelection();
    },
    [resetPageAndSelection],
  );
  const handleDocTypeChange = useCallback(
    (next: Set<string>) => {
      setDocTypeFilter(next);
      resetPageAndSelection();
    },
    [resetPageAndSelection],
  );
  const handleTimeRangeChange = useCallback(
    (next: TimeRangePreset) => {
      setCustomTimeWindow(null);
      setTimeRange(next);
      setTimeRangeAnchorMs(Date.now());
      resetPageAndSelection();
    },
    [resetPageAndSelection],
  );
  const handleClearCustomTimeWindow = useCallback(() => {
    setCustomTimeWindow(null);
    resetPageAndSelection();
  }, [resetPageAndSelection]);

  const createdAfter = useMemo(
    () => customTimeWindow?.after ?? computeTimeRangeAfter(timeRange, new Date(timeRangeAnchorMs)),
    [customTimeWindow, timeRange, timeRangeAnchorMs],
  );
  const createdBefore = customTimeWindow?.before;

  const filterResetKey = useMemo(
    () =>
      JSON.stringify([
        debouncedSearch,
        Array.from(directionFilter).sort(),
        Array.from(statusFilter).sort(),
        Array.from(partnerFilter).sort(),
        Array.from(accountFilter).sort(),
        Array.from(docTypeFilter).sort(),
        timeRange,
        customTimeWindow?.after ?? null,
        customTimeWindow?.before ?? null,
      ]),
    [
      debouncedSearch,
      directionFilter,
      statusFilter,
      partnerFilter,
      accountFilter,
      docTypeFilter,
      timeRange,
      customTimeWindow,
    ],
  );

  const queryParams = useMemo<TransactionListParams>(() => {
    const activeSort = sorting[0];
    const sortBy: TransactionSortField =
      (activeSort && SORT_COLUMN_MAP[activeSort.id]) ?? 'created_at';
    const sortOrder: SortOrder = activeSort ? (activeSort.desc ? 'desc' : 'asc') : 'desc';

    return {
      directions: Array.from(directionFilter),
      statuses: Array.from(statusFilter) as TransactionOverallStatus[],
      tradingPartnerIds: Array.from(partnerFilter),
      partnerAccountIds: Array.from(accountFilter),
      transactionTypes: Array.from(docTypeFilter),
      search: debouncedSearch || undefined,
      createdAfter,
      createdBefore,
      sortBy,
      sortOrder,
      limit: pagination.pageSize,
      offset: pagination.pageIndex * pagination.pageSize,
    };
  }, [
    sorting,
    directionFilter,
    statusFilter,
    partnerFilter,
    accountFilter,
    docTypeFilter,
    debouncedSearch,
    createdAfter,
    createdBefore,
    pagination.pageIndex,
    pagination.pageSize,
  ]);

  const { data, isLoading, isFetching, error, refetch } = useTransactionsQuery(queryParams, {
    autoRefresh,
  });
  const bulkReplay = useBulkReplayTransactionsMutation();

  const items = useMemo(() => data?.items ?? [], [data?.items]);
  const totalCount = data?.total_count ?? 0;

  const partnerOptions = useMemo<readonly FacetedFilterOption[]>(
    () =>
      partners.map((p) => ({
        value: p.id,
        label: p.name,
      })),
    [partners],
  );

  const accountOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    const filtered =
      partnerFilter.size > 0
        ? partnerAccounts.filter((acc) => partnerFilter.has(acc.trading_partner_id))
        : partnerAccounts;
    return filtered.map((acc) => ({
      value: acc.id,
      label: acc.account_id ? `${acc.name} (${acc.account_id})` : acc.name,
    }));
  }, [partnerAccounts, partnerFilter]);

  const hasActiveFilters =
    directionFilter.size > 0 ||
    statusFilter.size > 0 ||
    partnerFilter.size > 0 ||
    accountFilter.size > 0 ||
    docTypeFilter.size > 0 ||
    timeRange !== 'all' ||
    customTimeWindow !== null ||
    searchInput.trim().length > 0;

  const clearFilters = () => {
    setSearchInput('');
    setDebouncedSearch('');
    setDirectionFilter(new Set());
    setStatusFilter(new Set());
    setPartnerFilter(new Set());
    setAccountFilter(new Set());
    setDocTypeFilter(new Set());
    setTimeRange('all');
    setCustomTimeWindow(null);
    resetPageAndSelection();
  };

  const allPageSelected =
    items.length > 0 && items.every((row) => selectedTraceIds.has(row.trace_id));

  const toggleSelectAllOnPage = useCallback(() => {
    setSelectedTraceIds((prev) => {
      const next = new Set(prev);
      if (allPageSelected) {
        for (const item of items) {
          next.delete(item.trace_id);
        }
      } else {
        for (const item of items) {
          next.add(item.trace_id);
        }
      }
      return next;
    });
  }, [allPageSelected, items]);

  const toggleRowSelection = useCallback((traceId: string) => {
    setSelectedTraceIds((prev) => {
      const next = new Set(prev);
      if (next.has(traceId)) {
        next.delete(traceId);
      } else {
        next.add(traceId);
      }
      return next;
    });
  }, []);

  const handleBulkReplay = (checkpoint: ReplayCheckpoint) => {
    if (selectedTraceIds.size === 0) return;
    bulkReplay.mutate(
      { traceIds: Array.from(selectedTraceIds), checkpoint },
      {
        onSuccess: () => {
          setSelectedTraceIds(new Set());
        },
      },
    );
  };

  const resolveRowHref = (row: TransactionSummary): string =>
    getTraceHref ? getTraceHref(row.trace_id) : `/tenant/edi/transactions/${row.trace_id}`;

  const columns = useMemo<readonly ColumnDef<TransactionSummary, unknown>[]>(
    () => [
      {
        id: 'select',
        enableSorting: false,
        header: () => (
          <input
            type="checkbox"
            aria-label="Select all transactions on this page"
            checked={allPageSelected}
            onChange={toggleSelectAllOnPage}
            onClick={(e) => e.stopPropagation()}
            className="h-3.5 w-3.5 cursor-pointer rounded border-border accent-foreground"
          />
        ),
        cell: ({ row }) => {
          const checked = selectedTraceIds.has(row.original.trace_id);
          return (
            <input
              type="checkbox"
              aria-label={`Select transaction ${row.original.trace_id}`}
              checked={checked}
              onChange={() => toggleRowSelection(row.original.trace_id)}
              onClick={(e) => e.stopPropagation()}
              className="h-3.5 w-3.5 cursor-pointer rounded border-border accent-foreground"
            />
          );
        },
        meta: {
          headerClassName: 'w-10 px-3',
          cellClassName: 'w-10 px-3',
          stopRowClick: true,
        },
      },
      {
        id: 'document',
        accessorFn: (row) => row.transaction_type ?? '',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Document" />,
        cell: ({ row }) => <TransactionDocumentCell tx={row.original} />,
      },
      {
        id: 'partner',
        accessorFn: (row) => (row.trading_partner_name ?? '').toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Partner & Account" />,
        cell: ({ row }) => <TransactionPartnerCell tx={row.original} />,
      },
      {
        id: 'direction',
        accessorKey: 'direction',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Flow" />,
        cell: ({ row }) => (
          <DirectionFlowCell
            direction={row.original.direction}
            connectionType={row.original.connection_type}
          />
        ),
      },
      {
        id: 'pipeline',
        enableSorting: false,
        header: 'Pipeline',
        cell: ({ row }) => (
          <MiniPipelineProgress
            ingest={row.original.ingest_status}
            transform={row.original.transform_status}
            delivery={row.original.delivery_status}
          />
        ),
      },
      {
        id: 'status',
        accessorKey: 'overall_status',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Status" />,
        cell: ({ row }) => <TransactionStatusCell tx={row.original} />,
      },
      {
        id: 'created_at',
        accessorKey: 'created_at',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Time" />,
        cell: ({ row }) => (
          <TransactionTimeCell
            iso={row.original.created_at}
            processingTimeMs={row.original.processing_time_ms}
            overallStatus={row.original.overall_status}
          />
        ),
        meta: {
          headerClassName: 'text-right',
          cellClassName: 'text-right',
        },
      },
      {
        id: 'chevron',
        enableSorting: false,
        header: '',
        cell: ({ row }) => (
          <div className="flex items-center justify-end gap-1">
            <CopyTraceIdButton traceId={row.original.trace_id} />
            <ChevronRight
              aria-hidden="true"
              className="h-4 w-4 text-muted-foreground/50 transition-colors group-hover:text-foreground"
            />
          </div>
        ),
        meta: {
          headerClassName: 'w-14 px-2',
          cellClassName: 'w-14 px-2',
        },
      },
    ],
    [allPageSelected, selectedTraceIds, toggleRowSelection, toggleSelectAllOnPage],
  );

  return (
    <div className="flex flex-col gap-6 pb-12">
      <PageHeader
        title="Transactions"
        description={
          isLoading
            ? 'Inbound and outbound EDI interchanges across all trading partners'
            : `${totalCount.toLocaleString()} ${totalCount === 1 ? 'interchange' : 'interchanges'} across all trading partners`
        }
        actions={
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              aria-pressed={autoRefresh}
              onClick={() => setAutoRefresh((prev) => !prev)}
              className="h-8 gap-1.5 text-xs"
              title={autoRefresh ? 'Auto-refreshing every 15 seconds' : 'Auto-refresh paused'}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  autoRefresh ? 'animate-pulse bg-emerald-500' : 'bg-muted-foreground/40'
                }`}
              />
              <span>{autoRefresh ? 'Live' : 'Paused'}</span>
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setTimeRangeAnchorMs(Date.now());
                void refetch();
              }}
              disabled={isFetching}
              className="h-8 gap-1.5 text-xs"
            >
              <RefreshCw
                aria-hidden="true"
                className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`}
              />
              <span>Refresh</span>
            </Button>
          </div>
        }
      />

      <DataTable
        variant="grid"
        ariaLabel="EDI Transactions"
        data={items}
        columns={columns}
        isLoading={isLoading}
        errorMessage={error ? error.message : null}
        onRetry={() => void refetch()}
        getRowId={(row) => row.trace_id}
        onRowClick={onTraceClick ? (row) => onTraceClick(row.trace_id) : undefined}
        getRowHref={resolveRowHref}
        manualPagination
        manualSorting
        totalRowCount={totalCount}
        pagination={pagination}
        onPaginationChange={setPagination}
        sorting={sorting}
        onSortingChange={setSorting}
        filterResetKey={filterResetKey}
        searchValue={searchInput}
        onSearchChange={setSearchInput}
        searchPlaceholder="Search PO, load #, trace ID, partner, ISA ID, error…"
        hasActiveFilters={hasActiveFilters}
        onClearFilters={clearFilters}
        filterSlot={
          <>
            <DataTableFacetedFilter
              title="Direction"
              options={TRANSACTION_DIRECTION_OPTIONS}
              selectedValues={directionFilter}
              onChange={handleDirectionChange}
              disabled={isLoading || Boolean(error)}
            />
            <DataTableFacetedFilter
              title="Status"
              options={TRANSACTION_STATUS_OPTIONS}
              selectedValues={statusFilter}
              onChange={handleStatusChange}
              disabled={isLoading || Boolean(error)}
            />
            {partnerOptions.length > 0 ? (
              <DataTableFacetedFilter
                title="Partner"
                options={partnerOptions}
                selectedValues={partnerFilter}
                onChange={handlePartnerChange}
                disabled={isLoading || Boolean(error)}
                searchable
              />
            ) : null}
            {accountOptions.length > 0 ? (
              <DataTableFacetedFilter
                title="Account"
                options={accountOptions}
                selectedValues={accountFilter}
                onChange={handleAccountChange}
                disabled={isLoading || Boolean(error)}
                searchable
              />
            ) : null}
            <DataTableFacetedFilter
              title="Doc Type"
              options={TRANSACTION_DOC_TYPE_OPTIONS}
              selectedValues={docTypeFilter}
              onChange={handleDocTypeChange}
              disabled={isLoading || Boolean(error)}
              searchable
            />
            {customTimeWindow ? (
              <div className="inline-flex h-8 items-center gap-1.5 rounded-md border border-dashed border-primary/40 bg-primary/5 px-2.5 text-xs text-foreground">
                <span className="font-mono tabular-nums">
                  {formatTimeWindowChip(customTimeWindow.after, customTimeWindow.before)}
                </span>
                <button
                  type="button"
                  onClick={handleClearCustomTimeWindow}
                  aria-label="Clear selected time bucket filter"
                  className="rounded-xs p-0.5 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                >
                  <X aria-hidden="true" className="h-3 w-3" />
                </button>
              </div>
            ) : (
              <Select
                value={timeRange}
                disabled={isLoading || Boolean(error)}
                onValueChange={(value) => handleTimeRangeChange(value as TimeRangePreset)}
              >
                <SelectTrigger
                  aria-label="Filter by time range"
                  className="h-8 w-[124px] border-dashed text-xs"
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {TIME_RANGE_PRESETS.map((preset) => (
                    <SelectItem key={preset.value} value={preset.value} className="text-xs">
                      {preset.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </>
        }
        toolbarRight={
          selectedTraceIds.size > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5 rounded-md border border-border bg-muted/50 px-2.5 py-1">
              <span className="font-mono text-xs font-medium text-foreground tabular-nums">
                {selectedTraceIds.size} selected
              </span>
              <span className="text-muted-foreground/40">·</span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-6 gap-1 px-2 text-xs"
                disabled={bulkReplay.isPending}
                onClick={() => handleBulkReplay('TRANSFORM')}
              >
                <RotateCw aria-hidden="true" className="h-3 w-3" />
                Replay Transform
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-6 gap-1 px-2 text-xs"
                disabled={bulkReplay.isPending}
                onClick={() => handleBulkReplay('DELIVERY')}
              >
                <RotateCw aria-hidden="true" className="h-3 w-3" />
                Replay Delivery
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-6 w-6 p-0 text-muted-foreground hover:text-foreground"
                aria-label="Clear selection"
                onClick={() => setSelectedTraceIds(new Set())}
              >
                <X aria-hidden="true" className="h-3.5 w-3.5" />
              </Button>
            </div>
          ) : undefined
        }
        emptyIcon={<Activity aria-hidden="true" className="h-6 w-6 text-muted-foreground/50" />}
        emptyTitle="No transactions yet"
        emptyDescription="Inbound AS2/SFTP interchanges and outbound EDI JSON submissions will appear here automatically."
        noMatchesTitle="No matching transactions"
      />
    </div>
  );
}
