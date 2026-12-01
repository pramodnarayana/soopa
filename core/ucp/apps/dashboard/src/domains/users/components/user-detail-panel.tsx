import { Button } from '@soopa/ui/components/ui/button';
import { CopyableCodeCell } from '@soopa/ui/components/ui/copyable-code-cell';
import { Input } from '@soopa/ui/components/ui/input';
import { Label } from '@soopa/ui/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui/components/ui/select';
import { Loader2 } from 'lucide-react';
import type React from 'react';
import { useId, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { formatPlatformDateTime, resolveRoleId } from '@/domains/platform/utils/platformFormatters';
import type { Role } from '@/domains/roles/api/queries';
import { useUpdateTenantUser } from '@/domains/users/api/mutations';
import type { TenantUser } from '@/domains/users/api/queries';

function deriveUserFormValues(
  user: TenantUser,
  roles: readonly Role[],
): {
  readonly firstName: string;
  readonly lastName: string;
  readonly roleId: string;
} {
  return {
    firstName: user.firstName || '',
    lastName: user.lastName || '',
    roleId: resolveRoleId(user.role, roles),
  };
}

interface UserDraftState {
  readonly userId: string;
  readonly firstName?: string;
  readonly lastName?: string;
  readonly roleId?: string;
  readonly touchedFirst?: boolean;
  readonly touchedLast?: boolean;
  readonly touchedRole?: boolean;
}

export interface UserDetailPanelProps {
  readonly user: TenantUser;
  readonly tenantId: string;
  readonly roles: readonly Role[];
  readonly allRoles?: readonly Role[];
  readonly readOnly?: boolean;
}

export function UserDetailPanel({
  user,
  tenantId,
  roles,
  allRoles,
  readOnly = false,
}: UserDetailPanelProps) {
  const firstNameId = useId();
  const firstNameErrorId = useId();
  const lastNameId = useId();
  const lastNameErrorId = useId();
  const emailId = useId();
  const roleId = useId();
  const roleErrorId = useId();

  const lookupRoles = allRoles ?? roles;
  const baseline = useMemo(() => deriveUserFormValues(user, lookupRoles), [user, lookupRoles]);

  // Preserve an existing legacy/out-of-scope role option if assigned so the select remains accurate.
  const selectableRoles = useMemo(() => {
    if (!baseline.roleId || roles.some((item) => item.id === baseline.roleId)) {
      return roles;
    }
    const existing = lookupRoles.find((item) => item.id === baseline.roleId);
    return existing ? [existing, ...roles] : roles;
  }, [roles, lookupRoles, baseline.roleId]);

  const [draft, setDraft] = useState<UserDraftState | null>(null);

  const activeDraft = draft && draft.userId === user.id ? draft : null;
  const editFirst = activeDraft?.firstName ?? baseline.firstName;
  const editLast = activeDraft?.lastName ?? baseline.lastName;
  const editRoleId = activeDraft?.roleId ?? baseline.roleId;
  const firstTouched = activeDraft?.touchedFirst ?? false;
  const lastTouched = activeDraft?.touchedLast ?? false;
  const roleTouched = activeDraft?.touchedRole ?? false;

  const isDirty =
    editFirst.trim() !== baseline.firstName ||
    editLast.trim() !== baseline.lastName ||
    editRoleId !== baseline.roleId;

  const updateMutation = useUpdateTenantUser();

  const firstError = !editFirst.trim() ? 'First name is required.' : null;
  const lastError = !editLast.trim() ? 'Last name is required.' : null;
  const roleError = !editRoleId ? 'Select a role.' : null;
  const showFirstError = firstTouched && firstError !== null;
  const showLastError = lastTouched && lastError !== null;
  const showRoleError = roleTouched && roleError !== null;

  const updateDraft = (patch: Partial<Omit<UserDraftState, 'userId'>>) => {
    setDraft((prev) => ({
      ...(prev && prev.userId === user.id ? prev : { userId: user.id }),
      ...patch,
    }));
  };

  const handleSave = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (readOnly) return;
    updateDraft({ touchedFirst: true, touchedLast: true, touchedRole: true });
    if (firstError || lastError || roleError || !isDirty) return;

    updateMutation.mutate(
      {
        tenantId,
        userId: user.id,
        firstName: editFirst.trim(),
        lastName: editLast.trim(),
        role: editRoleId,
      },
      {
        onSuccess: () => {
          toast.success('User details updated');
          setDraft(null);
        },
        onError: (error: Error) => {
          toast.error(error.message || 'Failed to update user');
        },
      },
    );
  };

  const handleCancel = () => {
    setDraft(null);
  };

  return (
    <form onSubmit={handleSave} noValidate className="border-t border-border bg-muted/30 p-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            User Details
          </h4>
          <CopyableCodeCell value={user.id} label="User ID" />
        </div>
        {!readOnly ? (
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!isDirty || updateMutation.isPending}
              onClick={handleCancel}
            >
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={!isDirty || updateMutation.isPending}>
              {updateMutation.isPending ? (
                <>
                  <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                  Saving...
                </>
              ) : (
                'Save'
              )}
            </Button>
          </div>
        ) : null}
      </div>

      <div className="grid max-w-3xl grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <div className="space-y-1.5">
          <Label htmlFor={firstNameId} className="text-xs text-muted-foreground">
            First Name
          </Label>
          <Input
            id={firstNameId}
            value={editFirst}
            onChange={(event) => updateDraft({ firstName: event.target.value })}
            onBlur={() => updateDraft({ touchedFirst: true })}
            placeholder="First name"
            disabled={readOnly || updateMutation.isPending}
            aria-invalid={showFirstError ? 'true' : undefined}
            aria-describedby={showFirstError ? firstNameErrorId : undefined}
          />
          {showFirstError ? (
            <p id={firstNameErrorId} role="alert" className="text-xs text-destructive">
              {firstError}
            </p>
          ) : null}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor={lastNameId} className="text-xs text-muted-foreground">
            Last Name
          </Label>
          <Input
            id={lastNameId}
            value={editLast}
            onChange={(event) => updateDraft({ lastName: event.target.value })}
            onBlur={() => updateDraft({ touchedLast: true })}
            placeholder="Last name"
            disabled={readOnly || updateMutation.isPending}
            aria-invalid={showLastError ? 'true' : undefined}
            aria-describedby={showLastError ? lastNameErrorId : undefined}
          />
          {showLastError ? (
            <p id={lastNameErrorId} role="alert" className="text-xs text-destructive">
              {lastError}
            </p>
          ) : null}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor={roleId} className="text-xs text-muted-foreground">
            Role
          </Label>
          <Select
            value={editRoleId}
            onValueChange={(value) => updateDraft({ roleId: value || '', touchedRole: true })}
            disabled={readOnly || updateMutation.isPending}
          >
            <SelectTrigger
              id={roleId}
              className="h-9 w-full bg-background text-sm"
              aria-invalid={showRoleError ? 'true' : undefined}
              aria-describedby={showRoleError ? roleErrorId : undefined}
            >
              <SelectValue placeholder="Select a role" />
            </SelectTrigger>
            <SelectContent>
              {selectableRoles.map((role) => (
                <SelectItem key={role.id} value={role.id}>
                  {role.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {showRoleError ? (
            <p id={roleErrorId} role="alert" className="text-xs text-destructive">
              {roleError}
            </p>
          ) : null}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor={emailId} className="text-xs text-muted-foreground">
            Email Address
          </Label>
          <Input id={emailId} value={user.email} disabled className="bg-muted/50" />
        </div>

        {user.createdAt ? (
          <div className="space-y-1.5">
            <span className="block text-xs font-medium text-muted-foreground">Created</span>
            <p className="flex h-9 items-center rounded-md border border-border/60 bg-muted/40 px-3 text-xs text-muted-foreground tabular-nums">
              {formatPlatformDateTime(user.createdAt)}
            </p>
          </div>
        ) : null}
      </div>
    </form>
  );
}
