import { Button } from '@soopa/ui/components/ui/button';
import { ConfirmActionDialog } from '@soopa/ui/components/ui/confirm-action-dialog';
import { CopyableCodeCell } from '@soopa/ui/components/ui/copyable-code-cell';
import { type DescriptionItem, DescriptionList } from '@soopa/ui/components/ui/description-list';
import { FormSection } from '@soopa/ui/components/ui/form-section';
import { Input } from '@soopa/ui/components/ui/input';
import { Label } from '@soopa/ui/components/ui/label';
import { useIsMutating } from '@tanstack/react-query';
import { Loader2, Trash2 } from 'lucide-react';
import type React from 'react';
import { useId, useMemo, useState } from 'react';
import { toast } from 'sonner';
import {
  formatIsolationMode,
  formatPlatformDateTime,
  isPlatformSentinelTenant,
  PLATFORM_ADMIN_CAPABILITY,
  TENANT_STATUS,
  validateTenantName,
} from '@/domains/platform/utils/platformFormatters';
import {
  TENANT_STATUS_MUTATION_KEY,
  useDeleteTenant,
  useUpdateTenantName,
  useUpdateTenantStatus,
} from '@/domains/tenants/api/mutations';
import type { Tenant } from '@/domains/tenants/api/queries';
import { useCapabilities } from '@/hooks/useCapabilities';
import { TenantRealmCell, TenantStatusDot, TenantSubscriptionsCell } from './TenantTablePrimitives';

export interface TenantOverviewPanelProps {
  readonly tenant: Tenant;
  readonly onDeleted: () => void;
}

interface NameFormDraft {
  readonly tenantId: string;
  readonly value: string;
  readonly touched: boolean;
}

export function TenantOverviewPanel({ tenant, onDeleted }: TenantOverviewPanelProps) {
  const identityHeadingId = useId();
  const nameInputId = useId();
  const nameErrorId = useId();

  const { hasCapability } = useCapabilities();
  const canManageTenants = hasCapability(PLATFORM_ADMIN_CAPABILITY);
  const isSentinel = isPlatformSentinelTenant(tenant);
  const isReadOnly = !canManageTenants || isSentinel;

  const [draft, setDraft] = useState<NameFormDraft | null>(null);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const activeDraft = draft && draft.tenantId === tenant.id ? draft : null;
  const name = activeDraft ? activeDraft.value : tenant.name;
  const nameTouched = activeDraft ? activeDraft.touched : false;

  const updateNameMutation = useUpdateTenantName();
  const updateStatusMutation = useUpdateTenantStatus();
  const deleteMutation = useDeleteTenant();
  const isStatusMutating =
    useIsMutating({
      mutationKey: TENANT_STATUS_MUTATION_KEY,
      predicate: (mutation) => {
        const vars = mutation.state.variables as { id?: string } | undefined;
        return vars?.id === tenant.id;
      },
    }) > 0;

  const isDirty = name.trim() !== tenant.name;
  const validationError = validateTenantName(name);
  const showNameError = nameTouched && validationError !== null;
  const isActive = tenant.status === TENANT_STATUS.ACTIVE;

  const handleSaveName = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isReadOnly) return;
    setDraft({ tenantId: tenant.id, value: name, touched: true });
    if (validationError || !isDirty) return;

    const trimmed = name.trim();
    updateNameMutation.mutate(
      { id: tenant.id, name: trimmed },
      {
        onSuccess: () => {
          toast.success('Organization name updated');
          setDraft(null);
        },
        onError: (err: Error) => {
          toast.error(err.message || 'Failed to update organization name');
        },
      },
    );
  };

  const handleToggleStatus = () => {
    if (isReadOnly) return;
    const nextStatus = isActive ? TENANT_STATUS.INACTIVE : TENANT_STATUS.ACTIVE;
    updateStatusMutation.mutate(
      { id: tenant.id, status: nextStatus },
      {
        onSuccess: () => {
          toast.success(`Tenant "${tenant.name}" ${isActive ? 'deactivated' : 'activated'}`);
        },
        onError: (err: Error) => {
          toast.error(err.message || 'Failed to update tenant status');
        },
      },
    );
  };

  const identityItems = useMemo<readonly DescriptionItem[]>(() => {
    return [
      {
        key: 'tenant-id',
        label: 'Tenant ID',
        children: <CopyableCodeCell value={tenant.id} label="Tenant ID" />,
      },
      {
        key: 'slug',
        label: 'URL Slug',
        children: <CopyableCodeCell value={tenant.slug} label="URL slug" />,
      },
      {
        key: 'idp-realm',
        label: 'Identity Realm',
        children: <TenantRealmCell tenant={tenant} />,
      },
      {
        key: 'isolation',
        label: 'Isolation Mode',
        children: <span>{formatIsolationMode(tenant.isolationMode)}</span>,
      },
      {
        key: 'status',
        label: 'Status',
        children: <TenantStatusDot status={tenant.status} />,
      },
      {
        key: 'subscriptions',
        label: 'Applications',
        children: (
          <TenantSubscriptionsCell
            subscriptions={tenant.subscriptions}
            emptyLabel="None subscribed"
          />
        ),
      },
      {
        key: 'created',
        label: 'Provisioned',
        children: (
          <span className="tabular-nums text-muted-foreground">
            {formatPlatformDateTime(tenant.createdAt)}
          </span>
        ),
      },
      {
        key: 'updated',
        label: 'Last Updated',
        children: (
          <span className="tabular-nums text-muted-foreground">
            {formatPlatformDateTime(tenant.updatedAt)}
          </span>
        ),
      },
    ];
  }, [tenant]);

  return (
    <div className="space-y-6">
      <section aria-labelledby={identityHeadingId} className="space-y-3">
        <h2 id={identityHeadingId} className="text-sm font-semibold tracking-tight text-foreground">
          Identity &amp; Infrastructure
        </h2>
        <DescriptionList items={identityItems} columns={2} />
      </section>

      <form onSubmit={handleSaveName} noValidate>
        <FormSection
          title="Organization Settings"
          description="Update the display name shown across the platform and customer dashboard."
          footer={
            !isReadOnly ? (
              <>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={!isDirty || updateNameMutation.isPending}
                  onClick={() => setDraft(null)}
                >
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={!isDirty || updateNameMutation.isPending}>
                  {updateNameMutation.isPending ? (
                    <>
                      <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                      Saving...
                    </>
                  ) : (
                    'Save Changes'
                  )}
                </Button>
              </>
            ) : undefined
          }
        >
          <div className="max-w-md space-y-1.5">
            <Label htmlFor={nameInputId}>Company Name</Label>
            <Input
              id={nameInputId}
              value={name}
              onChange={(event) =>
                setDraft({
                  tenantId: tenant.id,
                  value: event.target.value,
                  touched: nameTouched,
                })
              }
              onBlur={() => setDraft({ tenantId: tenant.id, value: name, touched: true })}
              disabled={isReadOnly || updateNameMutation.isPending}
              aria-invalid={showNameError ? 'true' : undefined}
              aria-describedby={showNameError ? nameErrorId : undefined}
              required
            />
            {showNameError ? (
              <p id={nameErrorId} role="alert" className="text-xs text-destructive">
                {validationError}
              </p>
            ) : null}
          </div>
        </FormSection>
      </form>

      {!isReadOnly ? (
        <FormSection
          title="Danger Zone"
          description="Suspend access or permanently remove this tenant workspace from the control plane."
        >
          <div className="flex flex-col gap-4 divide-y divide-border">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="space-y-0.5">
                <p className="text-sm font-medium text-foreground">
                  {isActive ? 'Deactivate Tenant' : 'Activate Tenant'}
                </p>
                <p className="text-xs text-muted-foreground">
                  {isActive
                    ? 'Suspend tenant access without deleting configuration, users, or subscriptions.'
                    : 'Restore tenant access and resume platform operations for this organization.'}
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={updateStatusMutation.isPending || isStatusMutating}
                onClick={handleToggleStatus}
              >
                {updateStatusMutation.isPending || isStatusMutating ? (
                  <>
                    <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                    Updating...
                  </>
                ) : isActive ? (
                  'Deactivate Tenant'
                ) : (
                  'Activate Tenant'
                )}
              </Button>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-4 pt-4">
              <div className="space-y-0.5">
                <p className="text-sm font-medium text-foreground">Delete Tenant</p>
                <p className="text-xs text-muted-foreground">
                  Permanently remove this tenant record and all associated subscriptions. This
                  cannot be undone.
                </p>
              </div>
              <Button
                type="button"
                variant="destructive"
                size="sm"
                disabled={deleteMutation.isPending}
                onClick={() => {
                  setDeleteError(null);
                  setConfirmDeleteOpen(true);
                }}
              >
                <Trash2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
                Delete Tenant
              </Button>
            </div>
          </div>
        </FormSection>
      ) : null}

      <ConfirmActionDialog
        open={confirmDeleteOpen}
        onOpenChange={(isOpen) => {
          if (!isOpen) {
            setConfirmDeleteOpen(false);
            setDeleteError(null);
          }
        }}
        title={`Delete "${tenant.name}"?`}
        description="This permanently removes the tenant record, its subscriptions, and its workspace configuration. This action cannot be undone."
        confirmLabel="Delete Tenant"
        pendingLabel="Deleting..."
        isPending={deleteMutation.isPending}
        errorMessage={deleteError}
        onConfirm={() => {
          setDeleteError(null);
          deleteMutation.mutate(tenant.id, {
            onSuccess: () => {
              toast.success(`Tenant "${tenant.name}" deleted`);
              setConfirmDeleteOpen(false);
              onDeleted();
            },
            onError: (err: Error) => {
              const message = err.message || 'Failed to delete tenant.';
              setDeleteError(message);
              toast.error(message);
            },
          });
        }}
      />
    </div>
  );
}
