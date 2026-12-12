import {
  type ApiProblem,
  Badge,
  Button,
  ConfirmActionDialog,
  cn,
  Input,
  Label,
  Skeleton,
  StatusBadge,
} from '@soopa/ui';
import { Workflow } from 'lucide-react';
import React, { useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { useCatalogAppSpecQuery } from '../../application/use-catalog-queries';
import {
  useDeactivateConnectionMutation,
  useDeleteConnectionMutation,
  useRelinkConnectionMutation,
  useUpdateConnectionMutation,
} from '../../application/use-connection-queries';
import { useStitchesQuery } from '../../application/use-stitch-queries';
import { IpCapability } from '../../domain/capabilities';
import type { Connection } from '../../domain/connection';
import { ConnectionStatus, ConnectorPropertyKey } from '../../domain/enums';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ConnectorIcon } from '../shared/ConnectorIcon';
import {
  formatRelativeTimestamp,
  mapConnectionStatusTone,
  mapStitchStatusTone,
} from '../shared/status-mapping';
import {
  isPropertyVisible,
  isSecretConnectorProperty,
  resolvePropertyLabel,
  SingleSpecPropertyControl,
  splitSpecFormValues,
} from './SpecFormRenderer';

export interface ConnectionOverviewTabProps {
  readonly connection: Connection;
  readonly onProblem: (problem: ApiProblem | null) => void;
  readonly onDeactivated: () => void;
  readonly onDeleted?: () => void;
}

export function ConnectionOverviewTab({
  connection,
  onProblem,
  onDeactivated,
  onDeleted,
}: ConnectionOverviewTabProps) {
  const { tenantSlug, baseUrl, hasCapability, navigation } = useIpWorkspace();
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const [name, setName] = useState(connection.name);
  const [deactivateDialogOpen, setDeactivateDialogOpen] = useState(false);
  const [deactivateError, setDeactivateError] = useState<string | null>(null);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const specView = useCatalogAppSpecQuery(connection.appId);
  const boundStitchesView = useStitchesQuery(
    { connectionId: connection.id },
    canReadFlows && Boolean(connection.id),
  );
  const boundStitches = boundStitchesView.data ?? [];
  const relinkMutation = useRelinkConnectionMutation(connection.id);
  const updateMutation = useUpdateConnectionMutation(connection.id);
  const deactivateMutation = useDeactivateConnectionMutation(connection.id);
  const deleteMutation = useDeleteConnectionMutation(connection.id);
  const isDeactivated = connection.status === ConnectionStatus.DEACTIVATED;
  const isSaving = relinkMutation.isPending || updateMutation.isPending;

  const allProperties = useMemo(() => specView.data?.properties ?? [], [specView.data?.properties]);
  const connectionSyncKey = `${connection.id}:${connection.updatedAt ?? connection.name}:${connection.authType}`;
  const [prevSyncKey, setPrevSyncKey] = useState(connectionSyncKey);

  const [formValues, setFormValues] = useState<Record<string, unknown>>(() => ({
    ...connection.publicConfig,
    [ConnectorPropertyKey.AUTH_TYPE]: connection.authType,
  }));

  if (connectionSyncKey !== prevSyncKey) {
    setPrevSyncKey(connectionSyncKey);
    setName(connection.name);
    setFormValues({
      ...connection.publicConfig,
      [ConnectorPropertyKey.AUTH_TYPE]: connection.authType,
    });
  }

  useEffect(() => {
    if (specView.problem) {
      onProblem(specView.problem);
    }
  }, [specView.problem, onProblem]);

  const secretKeySet = useMemo(
    () => new Set(allProperties.filter(isSecretConnectorProperty).map((prop) => prop.name)),
    [allProperties],
  );

  const visibleProperties = useMemo(() => {
    const filtered = allProperties.filter((prop) =>
      isPropertyVisible(prop, formValues, allProperties),
    );
    return [...filtered].sort((a, b) => {
      const isEndA = a.name === ConnectorPropertyKey.ENDPOINT_SLUG || a.name === 'endpoint_slug';
      const isEndB = b.name === ConnectorPropertyKey.ENDPOINT_SLUG || b.name === 'endpoint_slug';
      if (isEndA && !isEndB) return 1;
      if (!isEndA && isEndB) return -1;

      const isModA =
        a.name === ConnectorPropertyKey.WEBHOOK_MODALITY || a.name === 'webhook_modality';
      const isModB =
        b.name === ConnectorPropertyKey.WEBHOOK_MODALITY || b.name === 'webhook_modality';
      if (isModA && !isModB) return -1;
      if (!isModA && isModB) return 1;

      return 0;
    });
  }, [allProperties, formValues]);

  const isDirty = useMemo(() => {
    if (name.trim() !== connection.name) return true;
    if (formValues[ConnectorPropertyKey.AUTH_TYPE] !== connection.authType) return true;
    for (const [key, val] of Object.entries(formValues)) {
      if (key === ConnectorPropertyKey.AUTH_TYPE) continue;
      if (secretKeySet.has(key)) {
        if (val !== undefined && val !== null && String(val).trim().length > 0) {
          return true;
        }
        continue;
      }
      if (val !== connection.publicConfig[key]) return true;
    }
    for (const key of Object.keys(connection.publicConfig)) {
      if (key === ConnectorPropertyKey.AUTH_TYPE || secretKeySet.has(key)) continue;
      if (!(key in formValues) || formValues[key] === '' || formValues[key] === undefined) {
        if (connection.publicConfig[key] !== undefined && connection.publicConfig[key] !== '') {
          return true;
        }
      }
    }
    return false;
  }, [name, formValues, connection, secretKeySet]);

  const handleSave = async (event: React.FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!canWriteFlows || isSaving) {
      return;
    }
    onProblem(null);

    const { rawCredentials } = splitSpecFormValues(allProperties, formValues);
    const hasSecretPatch = Object.keys(rawCredentials).length > 0;

    // Preserve unexposed public config keys and omit cleared keys
    const mergedPublicConfig: Record<string, unknown> = {
      ...connection.publicConfig,
    };
    for (const prop of allProperties) {
      if (isSecretConnectorProperty(prop)) continue;
      const val = formValues[prop.name];
      if (val === undefined || val === '') {
        delete mergedPublicConfig[prop.name];
      } else {
        mergedPublicConfig[prop.name] = val;
      }
    }
    if (formValues[ConnectorPropertyKey.AUTH_TYPE]) {
      mergedPublicConfig[ConnectorPropertyKey.AUTH_TYPE] =
        formValues[ConnectorPropertyKey.AUTH_TYPE];
    }

    const mutation = isDeactivated ? relinkMutation : updateMutation;
    const res = await mutation.mutateAsync({
      newName: name.trim() || connection.name,
      updatedRawCredentials: hasSecretPatch ? rawCredentials : null,
      updatedPublicConfig: Object.keys(mergedPublicConfig).length > 0 ? mergedPublicConfig : null,
    });
    if (!res.ok) {
      onProblem(res.error);
      return;
    }
    if (hasSecretPatch) {
      setFormValues((prev) => {
        const next = { ...prev };
        for (const prop of allProperties) {
          if (isSecretConnectorProperty(prop)) {
            delete next[prop.name];
          }
        }
        return next;
      });
    }
    toast.success(isDeactivated ? 'Connection updated and reactivated.' : 'Connection updated.');
  };

  const handleDeactivate = async (): Promise<void> => {
    onProblem(null);
    setDeactivateError(null);
    const res = await deactivateMutation.mutateAsync();
    if (!res.ok) {
      setDeactivateError(res.error.message);
      onProblem(res.error);
      return;
    }
    toast.success('Connection deactivated.');
    setDeactivateDialogOpen(false);
    onDeactivated();
  };

  const handleDelete = async (): Promise<void> => {
    onProblem(null);
    setDeleteError(null);
    const res = await deleteMutation.mutateAsync(connection.id);
    if (!res.ok) {
      const isInUse = res.error.status === 409 || String(res.error.code) === 'CONNECTION_IN_USE';
      const friendlyMessage = isInUse
        ? 'This connection is bound to one or more Stitches. Unbind or delete those Stitches first before removing this connection.'
        : res.error.message;
      setDeleteError(friendlyMessage);
      onProblem(res.error);
      return;
    }
    toast.success('Connection deleted. Historical entities and synced data preserved.');
    setDeleteDialogOpen(false);
    onDeleted?.();
  };

  const statusTone = mapConnectionStatusTone(connection.status);

  return (
    <div className="p-6 bg-muted/20 rounded-xl border border-border">
      <form onSubmit={(e) => void handleSave(e)} className="space-y-6">
        <div className="flex justify-between items-center pb-4 border-b border-border">
          <div className="flex items-center gap-3 min-w-0">
            <ConnectorIcon
              appId={connection.appId}
              displayName={specView.data?.displayName ?? connection.name}
              iconUrl={specView.data?.iconUrl}
              category={specView.data?.category}
              size="sm"
            />
            <div className="min-w-0">
              <h3 className="text-xs font-semibold text-foreground uppercase tracking-wider">
                Connection Details
              </h3>
              <span className="block truncate font-mono text-[11px] text-muted-foreground">
                {specView.data?.displayName ?? connection.appId} · {connection.appId}
              </span>
            </div>
          </div>
          {canWriteFlows ? (
            <div className="flex items-center gap-2">
              <Button type="submit" size="sm" disabled={isSaving || !isDirty} className="text-xs">
                {isSaving ? 'Saving...' : 'Save Changes'}
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={deactivateMutation.isPending || connection.deactivatedAt !== null}
                onClick={() => {
                  setDeactivateError(null);
                  setDeactivateDialogOpen(true);
                }}
                className="text-xs"
              >
                {connection.deactivatedAt
                  ? 'Already Deactivated'
                  : deactivateMutation.isPending
                    ? 'Deactivating...'
                    : 'Deactivate Connection'}
              </Button>
              <Button
                type="button"
                variant="destructive"
                size="sm"
                disabled={deleteMutation.isPending}
                onClick={() => {
                  setDeleteError(null);
                  setDeleteDialogOpen(true);
                }}
                className="text-xs"
              >
                Delete Connection
              </Button>
            </div>
          ) : null}
        </div>

        {/* Editable form fields first, starting with Name */}
        <fieldset
          disabled={!canWriteFlows}
          className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6"
        >
          <div className="space-y-2">
            <Label htmlFor="conn-name">Name</Label>
            <Input
              id="conn-name"
              name="connection_name"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>

          {specView.isLoading ? (
            <>
              <Skeleton className="h-16 w-full rounded-lg" />
              <Skeleton className="h-16 w-full rounded-lg" />
            </>
          ) : (
            visibleProperties.map((prop) => {
              const displayLabel = resolvePropertyLabel(prop, connection.authType);
              const isFullWidth =
                prop.name === ConnectorPropertyKey.ENDPOINT_SLUG || prop.name === 'endpoint_slug';

              return (
                <div key={prop.name} className={cn('space-y-2', isFullWidth && 'col-span-full')}>
                  <Label htmlFor={`spec-${prop.name}`} className="flex items-center gap-1">
                    <span>{displayLabel}</span>
                    {prop.required && !isSecretConnectorProperty(prop) ? (
                      <span className="text-status-critical-fg">*</span>
                    ) : null}
                    {prop.required && isSecretConnectorProperty(prop) ? (
                      <span className="text-xs font-normal text-muted-foreground">(stored)</span>
                    ) : null}
                  </Label>
                  <SingleSpecPropertyControl
                    prop={prop}
                    rawValue={formValues[prop.name]}
                    onChange={(nextVal) =>
                      setFormValues((prev) => ({ ...prev, [prop.name]: nextVal }))
                    }
                    currentAuthType={connection.authType}
                    isEditing={true}
                    tenantSlug={tenantSlug}
                    baseUrl={baseUrl}
                  />
                </div>
              );
            })
          )}
        </fieldset>

        {/* Readonly fields arranged after editable fields */}
        <div className="grid grid-cols-2 gap-6 text-xs sm:grid-cols-4">
          <div className="space-y-1.5">
            <span className="block text-xs font-medium text-muted-foreground">Connector</span>
            <div className="font-semibold text-sm text-foreground">
              {specView.data?.displayName || connection.appId}
            </div>
          </div>
          <div className="space-y-1.5">
            <span className="block text-xs font-medium text-muted-foreground">Status</span>
            <div>
              <StatusBadge label={connection.status} tone={statusTone} />
            </div>
          </div>
          <div className="space-y-1.5">
            <span className="block text-xs font-medium text-muted-foreground">Auth Strategy</span>
            <div className="font-mono text-sm text-foreground">{connection.authType}</div>
          </div>
          <div className="space-y-1.5">
            <span className="block text-xs font-medium text-muted-foreground">Created</span>
            <div className="text-sm text-foreground">
              {formatRelativeTimestamp(connection.createdAt)}
            </div>
          </div>
          {connection.lastRefreshedAt ? (
            <div className="space-y-1.5">
              <span className="block text-xs font-medium text-muted-foreground">
                Last Refreshed
              </span>
              <div className="text-sm text-foreground">
                {formatRelativeTimestamp(connection.lastRefreshedAt)}
              </div>
            </div>
          ) : null}
        </div>
      </form>

      {canReadFlows ? (
        <div className="mt-6 space-y-3 border-t border-border pt-5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Workflow aria-hidden="true" className="h-4 w-4 text-brand-ink" />
              <h4 className="text-xs font-semibold uppercase tracking-wider text-foreground">
                Used by {boundStitches.length} {boundStitches.length === 1 ? 'Stitch' : 'Stitches'}
              </h4>
            </div>
            {boundStitches.length > 0 ? (
              <Badge variant="outline" className="text-[10px]">
                Protected from deletion
              </Badge>
            ) : null}
          </div>
          {boundStitches.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              No Stitches are currently bound to this connection.
            </p>
          ) : (
            <div className="flex flex-wrap gap-2">
              {boundStitches.map((stitch) => (
                <Button
                  key={stitch.id}
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => navigation.toStitchDetail(stitch.id)}
                  className="h-8 gap-2 text-xs"
                >
                  <span className="font-medium">{stitch.name || stitch.id}</span>
                  <StatusBadge label={stitch.status} tone={mapStitchStatusTone(stitch.status)} />
                </Button>
              ))}
            </div>
          )}
        </div>
      ) : null}

      <ConfirmActionDialog
        open={deactivateDialogOpen}
        onOpenChange={(next) => {
          if (!next) setDeactivateError(null);
          setDeactivateDialogOpen(next);
        }}
        title="Deactivate Connection"
        description={
          <>
            Deactivate <span className="font-semibold text-foreground">{connection.name}</span>?
            Scheduled sync triggers and inbound webhooks will pause until you update credentials and
            re-link this connection.
          </>
        }
        confirmLabel="Deactivate Connection"
        pendingLabel="Deactivating..."
        isPending={deactivateMutation.isPending}
        errorMessage={deactivateError}
        onConfirm={() => void handleDeactivate()}
      />

      <ConfirmActionDialog
        open={deleteDialogOpen}
        onOpenChange={(next) => {
          if (!next) setDeleteError(null);
          setDeleteDialogOpen(next);
        }}
        title="Delete Connection"
        description={
          <>
            Are you sure you want to delete{' '}
            <span className="font-semibold text-foreground">{connection.name}</span>? Historical
            entities and synced data will remain preserved.
          </>
        }
        confirmLabel="Delete Connection"
        pendingLabel="Deleting..."
        isPending={deleteMutation.isPending}
        errorMessage={deleteError}
        onConfirm={() => void handleDelete()}
      />
    </div>
  );
}
