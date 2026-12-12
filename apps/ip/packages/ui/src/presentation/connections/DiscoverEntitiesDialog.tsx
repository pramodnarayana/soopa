import {
  type ApiProblem,
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  StatusBadge,
  StatusTone,
} from '@soopa/ui';
import { AlertCircle, Database, Layers, RefreshCw, Search } from 'lucide-react';
import React, { useEffect, useMemo, useState } from 'react';
import type { StreamSchema } from '../../domain/connection';

export interface DiscoverEntitiesDialogProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly streams: readonly StreamSchema[];
  readonly subscribedStreamNames: ReadonlySet<string>;
  readonly isDiscovering: boolean;
  readonly isAdding: boolean;
  readonly discoveryProblem?: ApiProblem | null;
  readonly onRefreshDiscovery: () => Promise<void>;
  readonly onAddStreams: (streamNames: readonly string[]) => Promise<boolean>;
}

export function DiscoverEntitiesDialog({
  open,
  onOpenChange,
  streams,
  subscribedStreamNames,
  isDiscovering,
  isAdding,
  discoveryProblem = null,
  onRefreshDiscovery,
  onAddStreams,
}: DiscoverEntitiesDialogProps): React.JSX.Element {
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState<Set<string>>(() => new Set());

  // Prune any streams that became subscribed (e.g. partial batch success or external refresh)
  useEffect(() => {
    setSelected((prev) => {
      let changed = false;
      const next = new Set<string>();
      for (const name of prev) {
        if (!subscribedStreamNames.has(name)) {
          next.add(name);
        } else {
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [subscribedStreamNames]);

  const availableStreams = useMemo(
    () => streams.filter((st) => !subscribedStreamNames.has(st.name)),
    [streams, subscribedStreamNames],
  );

  const filteredStreams = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return streams;
    return streams.filter(
      (st) =>
        st.name.toLowerCase().includes(q) ||
        (st.canonicalEntityType?.toLowerCase().includes(q) ?? false) ||
        st.primaryKey.some((pk) => pk.toLowerCase().includes(q)),
    );
  }, [streams, search]);

  const selectableVisible = useMemo(
    () => filteredStreams.filter((st) => !subscribedStreamNames.has(st.name)),
    [filteredStreams, subscribedStreamNames],
  );

  const allVisibleSelected =
    selectableVisible.length > 0 && selectableVisible.every((st) => selected.has(st.name));

  const toggleStream = (streamName: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(streamName)) {
        next.delete(streamName);
      } else {
        next.add(streamName);
      }
      return next;
    });
  };

  const toggleAllVisible = () => {
    setSelected((prev) => {
      const next = new Set(prev);
      for (const st of selectableVisible) {
        if (allVisibleSelected) {
          next.delete(st.name);
        } else {
          next.add(st.name);
        }
      }
      return next;
    });
  };

  const handleClose = (nextOpen: boolean) => {
    if (!nextOpen) {
      setSearch('');
      setSelected(new Set());
    }
    onOpenChange(nextOpen);
  };

  const handleSubmit = async () => {
    const targets = [...selected].filter((name) => !subscribedStreamNames.has(name));
    if (targets.length === 0 || isAdding) return;
    const ok = await onAddStreams(targets);
    if (ok) {
      setSelected(new Set());
      setSearch('');
      onOpenChange(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent className="flex max-h-[85vh] w-full flex-col gap-0 p-0 sm:max-w-2xl">
        <DialogHeader className="border-b border-border px-6 py-4 pr-12">
          <div className="flex items-center justify-between gap-3">
            <div>
              <DialogTitle className="text-base">Discover &amp; Add Entities</DialogTitle>
              <DialogDescription className="text-xs">
                Select upstream entities to subscribe and sync into your Tenant Data Plane.
              </DialogDescription>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={isDiscovering}
              onClick={() => void onRefreshDiscovery()}
              className="h-8 gap-1.5 text-xs shrink-0"
            >
              <RefreshCw
                aria-hidden="true"
                className={`h-3.5 w-3.5 ${isDiscovering ? 'animate-spin' : ''}`}
              />
              <span>{isDiscovering ? 'Discovering...' : 'Refresh'}</span>
            </Button>
          </div>
        </DialogHeader>

        <div className="flex items-center justify-between gap-3 border-b border-border bg-muted/20 px-6 py-3">
          <div className="relative flex-1">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground"
            />
            <Input
              aria-label="Search discovered entities"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search stream name, canonical type, or primary key..."
              className="h-8 pl-8 text-xs"
            />
          </div>
          {selectableVisible.length > 0 ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={toggleAllVisible}
              className="h-8 px-2 text-xs text-muted-foreground hover:text-foreground shrink-0"
            >
              {allVisibleSelected ? 'Clear selection' : `Select all (${selectableVisible.length})`}
            </Button>
          ) : null}
        </div>

        <div className="flex-1 overflow-y-auto px-6 py-4 space-y-3">
          {discoveryProblem ? (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2.5 text-xs text-destructive"
            >
              <AlertCircle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
              <div className="min-w-0">
                <p className="font-medium">Catalog discovery failed</p>
                <p className="mt-0.5 text-[11px]">{discoveryProblem.message}</p>
              </div>
            </div>
          ) : null}

          {isDiscovering && streams.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-2 py-14 text-center text-xs text-muted-foreground">
              <RefreshCw aria-hidden="true" className="h-5 w-5 animate-spin text-primary" />
              <p>Introspecting upstream connector catalog...</p>
            </div>
          ) : filteredStreams.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-2 py-14 text-center text-xs text-muted-foreground">
              <p className="font-medium text-foreground">
                {streams.length === 0
                  ? 'No upstream entities discovered yet.'
                  : `No entities match "${search}".`}
              </p>
              <p className="max-w-sm">
                {streams.length === 0
                  ? 'Verify the source connection has exposed streams or click Refresh to re-scan.'
                  : 'Try clearing the search query to see all discovered streams.'}
              </p>
            </div>
          ) : (
            <div className="space-y-2">
              {filteredStreams.map((stream) => {
                const isSubscribed = subscribedStreamNames.has(stream.name);
                const isChecked = isSubscribed || selected.has(stream.name);
                return (
                  <label
                    key={stream.name}
                    className={`flex cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors ${
                      isSubscribed
                        ? 'cursor-default border-border/60 bg-muted/20 opacity-75'
                        : isChecked
                          ? 'border-primary/60 bg-primary/5'
                          : 'border-border bg-card hover:bg-muted/30'
                    }`}
                  >
                    <Checkbox
                      checked={isChecked}
                      disabled={isSubscribed || isAdding}
                      onCheckedChange={() => {
                        if (!isSubscribed) toggleStream(stream.name);
                      }}
                      aria-label={`Select discovered entity ${stream.name}`}
                      className="mt-0.5"
                    />
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-mono text-xs font-semibold text-foreground">
                          {stream.name}
                        </span>
                        <div className="flex items-center gap-1.5">
                          {stream.canonicalEntityType ? (
                            <StatusBadge
                              tone={StatusTone.REPLAY}
                              label={`Canonical: ${stream.canonicalEntityType}`}
                            />
                          ) : (
                            <span className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
                              <Layers aria-hidden="true" className="h-2.5 w-2.5" />
                              Replica Only
                            </span>
                          )}
                          {isSubscribed ? (
                            <StatusBadge tone={StatusTone.HEALTHY} label="Subscribed" />
                          ) : null}
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-muted-foreground">
                        <span className="inline-flex items-center gap-1">
                          <Database aria-hidden="true" className="h-3 w-3" />
                          {stream.fields.length} {stream.fields.length === 1 ? 'field' : 'fields'}
                        </span>
                        {stream.primaryKey.length > 0 ? (
                          <span className="font-mono">PK: {stream.primaryKey.join(', ')}</span>
                        ) : null}
                        {stream.cursorField ? (
                          <span className="font-mono">Cursor: {stream.cursorField}</span>
                        ) : null}
                        {stream.supportedSyncModes.length > 0 ? (
                          <span className="uppercase">{stream.supportedSyncModes.join(' / ')}</span>
                        ) : null}
                      </div>
                    </div>
                  </label>
                );
              })}
            </div>
          )}
        </div>

        <DialogFooter className="border-t border-border bg-muted/20 px-6 py-3 sm:items-center sm:justify-between">
          <span className="text-xs text-muted-foreground tabular-nums">
            {availableStreams.length === 0 && streams.length > 0
              ? 'All discovered entities are subscribed'
              : `${selected.size} selected of ${availableStreams.length} available`}
          </span>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => handleClose(false)}
              className="h-8 text-xs"
            >
              Cancel
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={selected.size === 0 || isAdding}
              onClick={() => void handleSubmit()}
              className="h-8 text-xs"
            >
              {isAdding ? 'Subscribing...' : `Add Selected (${selected.size})`}
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
