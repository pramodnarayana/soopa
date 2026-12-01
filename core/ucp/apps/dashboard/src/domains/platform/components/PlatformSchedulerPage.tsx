import { Alert, AlertDescription, AlertTitle } from '@soopa/ui/components/ui/alert';
import { Badge } from '@soopa/ui/components/ui/badge';
import { DataTable, DataTableColumnHeader } from '@soopa/ui/components/ui/data-table';
import {
  DataTableFacetedFilter,
  type FacetedFilterOption,
  matchesFacet,
} from '@soopa/ui/components/ui/data-table-faceted-filter';
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import { StatCard } from '@soopa/ui/components/ui/stat-card';
import type { ColumnDef } from '@tanstack/react-table';
import { Clock, Cpu, Info, Layers, ShieldCheck } from 'lucide-react';
import { useId, useMemo, useState } from 'react';

type ExecutionPlane = 'Control Plane' | 'Data Plane';

interface ScheduledWorkerSpec {
  readonly id: string;
  readonly name: string;
  readonly modules: readonly string[];
  readonly plane: ExecutionPlane;
  readonly cadence: string;
  readonly responsibility: string;
}

const REFERENCE_WORKERS: readonly ScheduledWorkerSpec[] = [
  {
    id: 'scheduler',
    name: 'Platform Cron Scheduler',
    modules: ['scheduler-worker'],
    plane: 'Control Plane',
    cadence: 'Cron schedule (scheduling.scheduled_jobs)',
    responsibility:
      'Executes recurring platform maintenance jobs including queue retention and config changelog cleanup.',
  },
  {
    id: 'identity',
    name: 'Identity & Realm Provisioning',
    modules: ['identity-worker', 'identity-jobs-worker'],
    plane: 'Control Plane',
    cadence: 'Event-driven + outbox sweeper',
    responsibility:
      'Provisions Casdoor organizations and users on tenant/user lifecycle events and reconciles identity outbox entries.',
  },
  {
    id: 'ucp',
    name: 'UCP Outbox Relay & Maintenance',
    modules: ['ucp-worker', 'ucp-jobs-worker'],
    plane: 'Control Plane',
    cadence: 'Continuous relay + fallback sweep',
    responsibility:
      'Publishes transactional tenant and subscription outbox events over PostgreSQL Pub/Sub (db://).',
  },
  {
    id: 'notification',
    name: '3-Stage Notification Pipeline',
    modules: ['notification-worker', 'notification-jobs-worker', 'notification-channel-worker'],
    plane: 'Control Plane',
    cadence: 'Event-driven + NACK retry backoff',
    responsibility:
      'Compiles notification preferences and templates into immutable records and executes stateless channel deliveries.',
  },
  {
    id: 'edi-cp',
    name: 'EDI Control Plane & Config Sync',
    modules: ['edi-cp-jobs-worker', 'edi-config-sync-worker'],
    plane: 'Control Plane',
    cadence: 'Event-driven + SSE watch',
    responsibility:
      'Provisions default local AS2 profiles/keys on EDI subscription and synchronizes declarative REPLICATION_GRAPH config.',
  },
  {
    id: 'edi-dp',
    name: 'EDI Data Plane Processing & Delivery',
    modules: [
      'edi-orchestrator-worker',
      'edi-compute-worker',
      'edi-delivery-worker',
      'edi-delivery-dlq-worker',
      'edi-dp-jobs-worker',
    ],
    plane: 'Data Plane',
    cadence: 'Continuous + stalled recovery sweep',
    responsibility:
      'Orchestrates EDI interchange routing, executes AS2/SFTP outbound delivery, processes MDNs, and handles DLQ/stalled sweeps.',
  },
  {
    id: 'ip-runtime',
    name: 'Integration Platform (IP) Workers',
    modules: [
      'ip-cp-jobs-worker',
      'ip-orchestrator-worker',
      'ip-delivery-worker',
      'ip-dp-jobs-worker',
    ],
    plane: 'Data Plane',
    cadence: 'Event-driven + scheduled sweep',
    responsibility:
      'Executes Integration Platform control-plane jobs, stitch orchestration, delivery connectors, and data-plane maintenance.',
  },
];

export function PlatformSchedulerPage() {
  const topologyHeadingId = useId();
  const [searchQuery, setSearchQuery] = useState('');
  const [planeFilter, setPlaneFilter] = useState<Set<string>>(() => new Set());

  const planeOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    let cpCount = 0;
    let dpCount = 0;
    for (const worker of REFERENCE_WORKERS) {
      if (worker.plane === 'Control Plane') cpCount += 1;
      else dpCount += 1;
    }
    return [
      { value: 'Control Plane', label: 'Control Plane', count: cpCount },
      { value: 'Data Plane', label: 'Data Plane', count: dpCount },
    ];
  }, []);

  const filteredWorkers = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return REFERENCE_WORKERS.filter((worker) => {
      if (!matchesFacet(planeFilter, worker.plane)) return false;
      if (!query) return true;
      return (
        worker.name.toLowerCase().includes(query) ||
        worker.modules.some((mod) => mod.toLowerCase().includes(query)) ||
        worker.cadence.toLowerCase().includes(query) ||
        worker.responsibility.toLowerCase().includes(query)
      );
    });
  }, [searchQuery, planeFilter]);

  const hasActiveFilters = planeFilter.size > 0 || searchQuery.trim().length > 0;

  const clearFilters = () => {
    setPlaneFilter(new Set());
    setSearchQuery('');
  };

  const columns = useMemo<readonly ColumnDef<ScheduledWorkerSpec, unknown>[]>(
    () => [
      {
        id: 'name',
        accessorFn: (worker) => worker.name.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Worker Group" />,
        cell: ({ row }) => {
          const worker = row.original;
          return (
            <div className="min-w-0 space-y-1">
              <p className="truncate font-medium text-foreground">{worker.name}</p>
              <div className="flex flex-wrap gap-1">
                {worker.modules.map((mod) => (
                  <code
                    key={mod}
                    className="rounded border border-border/70 bg-muted/40 px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground"
                  >
                    {mod}
                  </code>
                ))}
              </div>
            </div>
          );
        },
      },
      {
        id: 'plane',
        accessorFn: (worker) => worker.plane,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Plane" />,
        meta: { headerClassName: 'w-36' },
        cell: ({ row }) => (
          <Badge variant="outline" className="text-xs font-normal text-foreground">
            {row.original.plane}
          </Badge>
        ),
      },
      {
        id: 'cadence',
        accessorFn: (worker) => worker.cadence,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Execution Model" />,
        meta: { headerClassName: 'w-52' },
        cell: ({ row }) => (
          <span className="font-mono text-xs text-muted-foreground">{row.original.cadence}</span>
        ),
      },
      {
        id: 'responsibility',
        enableSorting: false,
        header: () => <span>Responsibility</span>,
        cell: ({ row }) => (
          <p className="text-xs leading-relaxed text-muted-foreground">
            {row.original.responsibility}
          </p>
        ),
      },
    ],
    [],
  );

  const totalModules = REFERENCE_WORKERS.reduce((sum, item) => sum + item.modules.length, 0);
  const controlPlaneCount = REFERENCE_WORKERS.filter((w) => w.plane === 'Control Plane').length;
  const dataPlaneCount = REFERENCE_WORKERS.length - controlPlaneCount;

  return (
    <div className="flex flex-col gap-6 pb-10">
      <PageHeader
        title="Scheduler & Background Workers"
        description="Reference catalog of isolated worker modules registered in the unified worker runtime."
      />

      <Alert className="border-border bg-card">
        <Info aria-hidden="true" className="h-4 w-4 text-muted-foreground" />
        <AlertTitle className="text-sm font-semibold">
          Decoupled Worker Runtime (Static Reference)
        </AlertTitle>
        <AlertDescription className="mt-1 text-xs text-muted-foreground">
          The HTTP API serves requests only and never executes background loops. Scheduled sweeps
          and event consumers run in isolated container entrypoints registered in{' '}
          <code className="font-mono text-[11px] text-foreground">unified_worker.registry</code>.
          Live heartbeats, execution logs, and traces are monitored in OpenTelemetry / OpenObserve.
        </AlertDescription>
      </Alert>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <StatCard
          title="Registered Worker Modules"
          value={totalModules}
          subtitle={`${controlPlaneCount} control plane · ${dataPlaneCount} data plane groups`}
          icon={<Cpu aria-hidden="true" />}
        />
        <StatCard
          title="Event Transport"
          value="PostgreSQL"
          subtitle="Transactional outbox + Pub/Sub (db://)"
          icon={<Layers aria-hidden="true" />}
        />
        <StatCard
          title="Config Replication"
          value="Queue-Free SSE"
          subtitle="Declarative REPLICATION_GRAPH watch"
          icon={<ShieldCheck aria-hidden="true" />}
        />
      </div>

      <section aria-labelledby={topologyHeadingId} className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2
            id={topologyHeadingId}
            className="text-base font-semibold tracking-tight text-foreground"
          >
            Reference Worker Topology (Static)
          </h2>
          <Badge variant="outline" className="text-[11px] font-normal text-muted-foreground">
            Catalog — view OpenObserve for live health
          </Badge>
        </div>

        <DataTable
          data={filteredWorkers}
          columns={columns}
          getRowId={(worker) => worker.id}
          ariaLabel="Reference platform background workers"
          maxHeight="none"
          filterResetKey={`${searchQuery}|${[...planeFilter].sort().join(',')}`}
          totalUnfilteredCount={REFERENCE_WORKERS.length}
          searchValue={searchQuery}
          onSearchChange={setSearchQuery}
          searchPlaceholder="Search worker groups, modules, cadence…"
          searchAriaLabel="Search background workers"
          filterSlot={
            <DataTableFacetedFilter
              title="Plane"
              options={planeOptions}
              selectedValues={planeFilter}
              onChange={setPlaneFilter}
            />
          }
          hasActiveFilters={hasActiveFilters}
          onClearFilters={clearFilters}
          emptyIcon={<Clock aria-hidden="true" className="h-6 w-6" />}
          emptyTitle="No workers configured"
          noMatchesTitle="No matching workers"
        />
      </section>
    </div>
  );
}
