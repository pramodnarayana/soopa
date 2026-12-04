import {
  type ApiProblem,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  CopyableIdPill,
  Input,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  StatusBadge,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@soopa/ui';
import { CheckCircle2, ChevronLeft, ChevronRight, Link2, RefreshCw, Sparkles } from 'lucide-react';
import React, { useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { useCatalogAppLookup } from '../../application/use-catalog-queries';
import { useConnectionsQuery } from '../../application/use-connection-queries';
import {
  useConfirmGemMatchMutation,
  useGemEntriesQuery,
  useReconcileGemCrosswalkMutation,
} from '../../application/use-gem-queries';
import { IpCapability } from '../../domain/capabilities';
import { GemMatchStatus } from '../../domain/enums';
import type { GlobalEntityMapEntry } from '../../domain/trace';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { ConnectorIcon } from '../shared/ConnectorIcon';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { IpEmptyStateIllustration } from '../shared/IpEmptyStateIllustration';
import { mapGemMatchStatusTone } from '../shared/status-mapping';

const ALL_FILTER_VALUE = '__ALL__';
const GEM_PAGE_SIZE = 50;

export interface IpGemCrosswalkPanelProps {
  readonly connectionId?: string;
}

export function IpGemCrosswalkPanel({ connectionId }: IpGemCrosswalkPanelProps): React.JSX.Element {
  const { hasCapability } = useIpWorkspace();
  const canReadCanonical = hasCapability(IpCapability.RECORDS_CANONICAL_READ);
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const canTriggerSync = hasCapability(IpCapability.SYNC_TRIGGER);
  const canConfirmMatch = canTriggerSync;

  const [matchStatusFilter, setMatchStatusFilter] = useState<string>(ALL_FILTER_VALUE);
  const [destConnectionFilter, setDestConnectionFilter] = useState<string>(ALL_FILTER_VALUE);
  const [debouncedDestConnectionFilter, setDebouncedDestConnectionFilter] =
    useState<string>(ALL_FILTER_VALUE);
  const [entityDomainFilter, setEntityDomainFilter] = useState<string>('');
  const [debouncedEntityDomain, setDebouncedEntityDomain] = useState<string>('');
  const [pageOffset, setPageOffset] = useState<number>(0);
  const [actionProblem, setActionProblem] = useState<ApiProblem | null>(null);

  // Reconcile form state
  const [showReconcileForm, setShowReconcileForm] = useState<boolean>(false);
  const [reconcileDomain, setReconcileDomain] = useState<string>('');
  const [reconcileSourceConn, setReconcileSourceConn] = useState<string>(connectionId ?? '');
  const [reconcileDestConn, setReconcileDestConn] = useState<string>('');
  const [reconcileNaturalKeyField, setReconcileNaturalKeyField] = useState<string>('');

  // Confirm match inline state
  const [confirmingEntryId, setConfirmingEntryId] = useState<string | null>(null);
  const [confirmDestConnId, setConfirmDestConnId] = useState<string>('');
  const [confirmDestEntityId, setConfirmDestEntityId] = useState<string>('');

  useEffect(() => {
    setReconcileSourceConn(connectionId ?? '');
    setPageOffset(0);
  }, [connectionId]);

  useEffect(() => {
    const trimmed = entityDomainFilter.trim();
    if (trimmed === debouncedEntityDomain) return;
    const timer = setTimeout(() => {
      setDebouncedEntityDomain(trimmed);
      setPageOffset(0);
    }, 300);
    return () => clearTimeout(timer);
  }, [entityDomainFilter, debouncedEntityDomain]);

  useEffect(() => {
    if (canReadFlows) {
      if (destConnectionFilter !== debouncedDestConnectionFilter) {
        setDebouncedDestConnectionFilter(destConnectionFilter);
      }
      return;
    }
    const normalized = destConnectionFilter.trim() || ALL_FILTER_VALUE;
    if (normalized === debouncedDestConnectionFilter) return;
    const timer = setTimeout(() => {
      setDebouncedDestConnectionFilter(normalized);
      setPageOffset(0);
    }, 300);
    return () => clearTimeout(timer);
  }, [canReadFlows, destConnectionFilter, debouncedDestConnectionFilter]);

  const connectionsQuery = useConnectionsQuery(undefined, canReadCanonical && canReadFlows);
  const catalogAppsById = useCatalogAppLookup(canReadCanonical && canReadFlows);
  const connections = connectionsQuery.data ?? [];
  const connectionById = useMemo(() => new Map(connections.map((c) => [c.id, c])), [connections]);
  const connectionNameById = useMemo(
    () => new Map(connections.map((c) => [c.id, c.name || c.id])),
    [connections],
  );

  const normalizedDestFilter =
    debouncedDestConnectionFilter === ALL_FILTER_VALUE
      ? undefined
      : debouncedDestConnectionFilter.trim() || undefined;

  const gemQuery = useGemEntriesQuery(
    {
      sourceConnectionId: connectionId,
      destConnectionId: normalizedDestFilter,
      entityDomain: debouncedEntityDomain || undefined,
      matchStatus: matchStatusFilter === ALL_FILTER_VALUE ? undefined : matchStatusFilter,
      limit: GEM_PAGE_SIZE,
      offset: pageOffset,
    },
    canReadCanonical,
  );

  const reconcileMutation = useReconcileGemCrosswalkMutation();
  const confirmMutation = useConfirmGemMatchMutation();

  if (!canReadCanonical) {
    return (
      <IpAccessRestrictedCard
        title="Identity Crosswalk Restricted"
        description="Inspecting Global Entity Map (GEM) crosswalk entries requires canonical record read permissions in this tenant."
        requiredCapability={IpCapability.RECORDS_CANONICAL_READ}
      />
    );
  }

  const entries = gemQuery.data ?? [];
  const hasPreviousPage = pageOffset > 0;
  const hasNextPage = entries.length === GEM_PAGE_SIZE;

  const handleStartConfirm = (entry: GlobalEntityMapEntry): void => {
    setActionProblem(null);
    setConfirmingEntryId(entry.id);
    setConfirmDestConnId(entry.destConnectionId ?? reconcileDestConn ?? '');
    setConfirmDestEntityId(entry.destEntityId ?? '');
  };

  const handleSubmitConfirm = async (gemId: string): Promise<void> => {
    if (!confirmDestConnId.trim() || !confirmDestEntityId.trim()) {
      toast.error('Please enter both a destination connection and external ID.');
      return;
    }
    setActionProblem(null);
    const res = await confirmMutation.mutateAsync({
      gemId,
      input: {
        destConnectionId: confirmDestConnId.trim(),
        destEntityId: confirmDestEntityId.trim(),
      },
    });
    if (!res.ok) {
      setActionProblem(res.error);
      toast.error(res.error.message || 'Failed to confirm crosswalk binding.');
      return;
    }
    setConfirmingEntryId(null);
    toast.success(`Confirmed destination ID "${res.value.destEntityId}".`);
  };

  const handleRunReconcile = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault();
    const trimmedDomain = reconcileDomain.trim();
    const trimmedSource = reconcileSourceConn.trim();
    const trimmedDest = reconcileDestConn.trim();
    const trimmedKey = reconcileNaturalKeyField.trim();
    if (!trimmedDomain || !trimmedSource || !trimmedDest || !trimmedKey) {
      toast.error(
        'Please fill in entity domain, source connection, target connection, and match key.',
      );
      return;
    }
    if (trimmedSource === trimmedDest) {
      toast.error('Source connection and target connection must be different.');
      return;
    }
    setActionProblem(null);
    const res = await reconcileMutation.mutateAsync({
      entityDomain: trimmedDomain,
      sourceConnectionId: trimmedSource,
      destConnectionId: trimmedDest,
      naturalKeyField: trimmedKey,
    });
    if (!res.ok) {
      setActionProblem(res.error);
      toast.error(res.error.message || 'Crosswalk reconciliation failed.');
      return;
    }
    const summary = res.value;
    toast.success(
      `Reconciled ${summary.scannedSourceCount} record(s): ${summary.autoMatchedCount} matched, ${summary.unmatchedCount} unmatched.`,
    );
    setShowReconcileForm(false);
    setPageOffset(0);
  };

  return (
    <div className="space-y-4">
      <ApiProblemBanner
        problem={
          actionProblem ?? gemQuery.problem ?? (canReadFlows ? connectionsQuery.problem : null)
        }
        onRetry={() => {
          setActionProblem(null);
          void gemQuery.refetch();
          if (canReadFlows) {
            void connectionsQuery.refetch();
          }
        }}
      />

      <Card className="border-border">
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle className="flex items-center gap-2 text-base">
              <Link2 aria-hidden="true" className="h-4 w-4 text-brand-ink" />
              <span>Global Entity Map (GEM) Crosswalk</span>
            </CardTitle>
            <CardDescription>
              Cross-reference identities synced from source and target systems so stitches resolve
              destination IDs reliably.
            </CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {canTriggerSync ? (
              <Button
                type="button"
                size="sm"
                variant={showReconcileForm ? 'secondary' : 'default'}
                onClick={() => setShowReconcileForm((prev) => !prev)}
                className="gap-1.5"
              >
                <Sparkles aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Reconcile Crosswalk</span>
              </Button>
            ) : null}
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => void gemQuery.refetch()}
              className="gap-1.5"
            >
              <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Refresh</span>
            </Button>
          </div>
        </CardHeader>

        <CardContent className="space-y-4">
          {showReconcileForm ? (
            <form
              onSubmit={(e) => void handleRunReconcile(e)}
              className="rounded-lg border border-border bg-muted/30 p-4 space-y-3"
            >
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-4">
                <div className="space-y-1">
                  <Label htmlFor="gem-reconcile-domain" className="text-xs">
                    Entity Domain
                  </Label>
                  <Input
                    id="gem-reconcile-domain"
                    value={reconcileDomain}
                    onChange={(e) => setReconcileDomain(e.target.value)}
                    placeholder="e.g. ASSET_ACCOUNT"
                    className="h-8 text-xs font-mono"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="gem-reconcile-source" className="text-xs">
                    Source Connection
                  </Label>
                  {canReadFlows ? (
                    <Select value={reconcileSourceConn} onValueChange={setReconcileSourceConn}>
                      <SelectTrigger id="gem-reconcile-source" className="h-8 text-xs">
                        <SelectValue placeholder="Select source..." />
                      </SelectTrigger>
                      <SelectContent>
                        {connections.map((c) => (
                          <SelectItem key={c.id} value={c.id}>
                            {c.name || c.id}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  ) : (
                    <Input
                      id="gem-reconcile-source"
                      value={reconcileSourceConn}
                      onChange={(e) => setReconcileSourceConn(e.target.value)}
                      placeholder="ip_conn_..."
                      className="h-8 text-xs font-mono"
                    />
                  )}
                </div>
                <div className="space-y-1">
                  <Label htmlFor="gem-reconcile-dest" className="text-xs">
                    Target Connection
                  </Label>
                  {canReadFlows ? (
                    <Select value={reconcileDestConn} onValueChange={setReconcileDestConn}>
                      <SelectTrigger id="gem-reconcile-dest" className="h-8 text-xs">
                        <SelectValue placeholder="Select target..." />
                      </SelectTrigger>
                      <SelectContent>
                        {connections.map((c) => (
                          <SelectItem key={c.id} value={c.id}>
                            {c.name || c.id}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  ) : (
                    <Input
                      id="gem-reconcile-dest"
                      value={reconcileDestConn}
                      onChange={(e) => setReconcileDestConn(e.target.value)}
                      placeholder="ip_conn_..."
                      className="h-8 text-xs font-mono"
                    />
                  )}
                </div>
                <div className="space-y-1">
                  <Label htmlFor="gem-reconcile-key" className="text-xs">
                    Natural Key Field
                  </Label>
                  <Input
                    id="gem-reconcile-key"
                    value={reconcileNaturalKeyField}
                    onChange={(e) => setReconcileNaturalKeyField(e.target.value)}
                    placeholder="e.g. external_serial_number"
                    className="h-8 text-xs font-mono"
                  />
                </div>
              </div>
              <div className="flex justify-end gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => setShowReconcileForm(false)}
                >
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={reconcileMutation.isPending}>
                  {reconcileMutation.isPending ? 'Reconciling...' : 'Run Reconciliation'}
                </Button>
              </div>
            </form>
          ) : null}

          <div className="flex flex-wrap items-center gap-3">
            <Input
              aria-label="Filter GEM by entity domain"
              value={entityDomainFilter}
              onChange={(e) => setEntityDomainFilter(e.target.value)}
              placeholder="Filter by entity domain..."
              className="h-8 w-56 text-xs font-mono"
            />
            {canReadFlows ? (
              <Select
                value={destConnectionFilter}
                onValueChange={(val) => {
                  setDestConnectionFilter(val);
                  setPageOffset(0);
                }}
              >
                <SelectTrigger
                  aria-label="Filter GEM by destination connection"
                  className="h-8 w-48 text-xs"
                >
                  <SelectValue placeholder="All Target Connections" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={ALL_FILTER_VALUE}>All Target Connections</SelectItem>
                  {connections.map((c) => (
                    <SelectItem key={c.id} value={c.id}>
                      {c.name || c.id}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : (
              <Input
                aria-label="Filter GEM by destination connection"
                value={destConnectionFilter === ALL_FILTER_VALUE ? '' : destConnectionFilter}
                onChange={(e) => {
                  const val = e.target.value;
                  setDestConnectionFilter(val.trim() ? val : ALL_FILTER_VALUE);
                }}
                placeholder="Filter by target connection ID..."
                className="h-8 w-52 text-xs font-mono"
              />
            )}
            <Select
              value={matchStatusFilter}
              onValueChange={(val) => {
                setMatchStatusFilter(val);
                setPageOffset(0);
              }}
            >
              <SelectTrigger aria-label="Filter GEM by match status" className="h-8 w-44 text-xs">
                <SelectValue placeholder="All Match Statuses" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL_FILTER_VALUE}>All Statuses</SelectItem>
                <SelectItem value={GemMatchStatus.AUTO_MATCHED}>Auto-Matched</SelectItem>
                <SelectItem value={GemMatchStatus.CONFIRMED}>Confirmed</SelectItem>
                <SelectItem value={GemMatchStatus.UNMATCHED}>Unmatched</SelectItem>
              </SelectContent>
            </Select>
            <span className="text-xs text-muted-foreground ml-auto tabular-nums">
              {entries.length} crosswalk {entries.length === 1 ? 'entry' : 'entries'}
              {pageOffset > 0 ? ` (offset ${pageOffset})` : ''}
            </span>
          </div>

          {gemQuery.isLoading ? (
            <Skeleton className="h-48 w-full rounded-lg" />
          ) : entries.length === 0 ? (
            <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-muted/15 p-10 text-center">
              <IpEmptyStateIllustration variant="crosswalk" />
              <p className="mt-3 max-w-md text-xs text-muted-foreground">
                No identity crosswalk entries found for the current filters. Sync both source and
                target entities, then run{' '}
                <span className="font-semibold text-foreground">Reconcile Crosswalk</span>.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="rounded-lg border border-border overflow-hidden">
                <Table className="text-xs">
                  <TableHeader className="bg-muted/50">
                    <TableRow>
                      <TableHead className="py-2 px-3 font-semibold">Entity Domain</TableHead>
                      <TableHead className="py-2 px-3 font-semibold">Natural Key</TableHead>
                      <TableHead className="py-2 px-3 font-semibold">Source Entity</TableHead>
                      <TableHead className="py-2 px-3 font-semibold">Destination Entity</TableHead>
                      <TableHead className="py-2 px-3 font-semibold">Match Status</TableHead>
                      {canConfirmMatch ? (
                        <TableHead className="py-2 px-3 font-semibold text-right">Action</TableHead>
                      ) : null}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {entries.map((entry) => {
                      const isConfirming = confirmingEntryId === entry.id;
                      const srcConn = connectionById.get(entry.sourceConnectionId);
                      const srcCatalogApp = srcConn
                        ? catalogAppsById.get(srcConn.appId)
                        : undefined;
                      const destConn = entry.destConnectionId
                        ? connectionById.get(entry.destConnectionId)
                        : undefined;
                      const destCatalogApp = destConn
                        ? catalogAppsById.get(destConn.appId)
                        : undefined;
                      const statusLabel =
                        entry.matchStatus ??
                        (entry.destEntityId
                          ? GemMatchStatus.AUTO_MATCHED
                          : GemMatchStatus.UNMATCHED);
                      return (
                        <TableRow key={entry.id}>
                          <TableCell className="py-2 px-3 font-mono">
                            {entry.entityDomain}
                          </TableCell>
                          <TableCell className="py-2 px-3 font-mono text-muted-foreground">
                            {entry.naturalKey ?? '—'}
                          </TableCell>
                          <TableCell className="py-2 px-3">
                            <div className="space-y-0.5">
                              <CopyableIdPill value={entry.sourceEntityId} />
                              <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground">
                                {srcConn ? (
                                  <ConnectorIcon
                                    appId={srcConn.appId}
                                    displayName={srcConn.name}
                                    iconUrl={srcCatalogApp?.iconUrl}
                                    category={srcCatalogApp?.category}
                                    runtimeArchitecture={srcCatalogApp?.runtimeArchitecture}
                                    size="xs"
                                  />
                                ) : null}
                                <span className="truncate">
                                  {connectionNameById.get(entry.sourceConnectionId) ??
                                    entry.sourceConnectionId}
                                </span>
                              </div>
                            </div>
                          </TableCell>
                          <TableCell className="py-2 px-3">
                            {isConfirming ? (
                              <div className="flex flex-col gap-1.5 min-w-56">
                                {canReadFlows ? (
                                  <Select
                                    value={confirmDestConnId}
                                    onValueChange={setConfirmDestConnId}
                                  >
                                    <SelectTrigger
                                      aria-label={`Destination connection for ${entry.sourceEntityId}`}
                                      className="h-7 text-xs"
                                    >
                                      <SelectValue placeholder="Destination connection..." />
                                    </SelectTrigger>
                                    <SelectContent>
                                      {connections.map((c) => (
                                        <SelectItem key={c.id} value={c.id}>
                                          {c.name || c.id}
                                        </SelectItem>
                                      ))}
                                    </SelectContent>
                                  </Select>
                                ) : (
                                  <Input
                                    aria-label={`Destination connection for ${entry.sourceEntityId}`}
                                    value={confirmDestConnId}
                                    onChange={(e) => setConfirmDestConnId(e.target.value)}
                                    placeholder="Destination connection ID..."
                                    className="h-7 text-xs font-mono"
                                  />
                                )}
                                <Input
                                  aria-label={`Destination entity ID for ${entry.sourceEntityId}`}
                                  value={confirmDestEntityId}
                                  onChange={(e) => setConfirmDestEntityId(e.target.value)}
                                  placeholder="Destination external ID..."
                                  className="h-7 text-xs font-mono"
                                />
                              </div>
                            ) : entry.destEntityId ? (
                              <div className="space-y-0.5">
                                <CopyableIdPill value={entry.destEntityId} />
                                <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground">
                                  {destConn ? (
                                    <ConnectorIcon
                                      appId={destConn.appId}
                                      displayName={destConn.name}
                                      iconUrl={destCatalogApp?.iconUrl}
                                      category={destCatalogApp?.category}
                                      runtimeArchitecture={destCatalogApp?.runtimeArchitecture}
                                      size="xs"
                                    />
                                  ) : null}
                                  <span className="truncate">
                                    {entry.destConnectionId
                                      ? (connectionNameById.get(entry.destConnectionId) ??
                                        entry.destConnectionId)
                                      : '—'}
                                  </span>
                                </div>
                              </div>
                            ) : (
                              <span className="text-muted-foreground italic">Unbound</span>
                            )}
                          </TableCell>
                          <TableCell className="py-2 px-3">
                            <StatusBadge
                              label={statusLabel}
                              tone={mapGemMatchStatusTone(statusLabel)}
                            />
                          </TableCell>
                          {canConfirmMatch ? (
                            <TableCell className="py-2 px-3 text-right">
                              {isConfirming ? (
                                <div className="flex justify-end gap-1.5">
                                  <Button
                                    type="button"
                                    size="xs"
                                    disabled={confirmMutation.isPending}
                                    onClick={() => void handleSubmitConfirm(entry.id)}
                                  >
                                    Save
                                  </Button>
                                  <Button
                                    type="button"
                                    size="xs"
                                    variant="ghost"
                                    onClick={() => setConfirmingEntryId(null)}
                                  >
                                    Cancel
                                  </Button>
                                </div>
                              ) : (
                                <Button
                                  type="button"
                                  size="xs"
                                  variant="outline"
                                  onClick={() => handleStartConfirm(entry)}
                                  className="gap-1"
                                >
                                  <CheckCircle2 aria-hidden="true" className="h-3 w-3" />
                                  <span>
                                    {statusLabel === GemMatchStatus.CONFIRMED ? 'Edit' : 'Confirm'}
                                  </span>
                                </Button>
                              )}
                            </TableCell>
                          ) : null}
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </div>
            </div>
          )}

          {!gemQuery.isLoading && (hasPreviousPage || hasNextPage) ? (
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>
                {entries.length > 0
                  ? `Showing ${pageOffset + 1}–${pageOffset + entries.length}`
                  : `Page offset ${pageOffset} (no entries on this page)`}
              </span>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  size="xs"
                  variant="outline"
                  disabled={!hasPreviousPage || gemQuery.isFetching}
                  onClick={() => setPageOffset((prev) => Math.max(0, prev - GEM_PAGE_SIZE))}
                  className="gap-1"
                >
                  <ChevronLeft aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>Previous</span>
                </Button>
                <Button
                  type="button"
                  size="xs"
                  variant="outline"
                  disabled={!hasNextPage || gemQuery.isFetching}
                  onClick={() => setPageOffset((prev) => prev + GEM_PAGE_SIZE)}
                  className="gap-1"
                >
                  <span>Next</span>
                  <ChevronRight aria-hidden="true" className="h-3.5 w-3.5" />
                </Button>
              </div>
            </div>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}
