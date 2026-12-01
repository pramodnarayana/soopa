import { Button } from '@soopa/ui/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@soopa/ui/components/ui/dialog';
import { Input } from '@soopa/ui/components/ui/input';
import { Label } from '@soopa/ui/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui/components/ui/select';
import { AlertCircle, Clock, Info, Loader2, RefreshCw, UserPlus } from 'lucide-react';
import type React from 'react';
import { useId, useState } from 'react';
import { toast } from 'sonner';
import { isValidEmail } from '@/domains/platform/utils/platformFormatters';
import type { Role } from '@/domains/roles/api/queries';
import { useCreateTenantUser } from '@/domains/users/api/mutations';

export interface CreateUserDialogProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly tenantId: string;
  readonly roles: readonly Role[];
  readonly rolesLoading?: boolean;
  readonly rolesError?: Error | null;
  readonly onRetryRoles?: () => void;
  readonly realmName?: string | null;
  readonly subjectLabel?: string;
}

interface TouchedFields {
  readonly firstName: boolean;
  readonly lastName: boolean;
  readonly email: boolean;
  readonly role: boolean;
}

const INITIAL_TOUCHED: TouchedFields = {
  firstName: false,
  lastName: false,
  email: false,
  role: false,
};

const ALL_TOUCHED: TouchedFields = {
  firstName: true,
  lastName: true,
  email: true,
  role: true,
};

export function CreateUserDialog({
  open,
  onOpenChange,
  tenantId,
  roles,
  rolesLoading = false,
  rolesError = null,
  onRetryRoles,
  realmName,
  subjectLabel = 'user',
}: CreateUserDialogProps) {
  const firstNameId = useId();
  const firstNameErrorId = useId();
  const lastNameId = useId();
  const lastNameErrorId = useId();
  const emailId = useId();
  const emailErrorId = useId();
  const roleId = useId();
  const roleErrorId = useId();

  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const [email, setEmail] = useState('');
  const [selectedRole, setSelectedRole] = useState('');
  const [touched, setTouched] = useState<TouchedFields>(INITIAL_TOUCHED);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const createMutation = useCreateTenantUser();

  const isRealmReady = Boolean(realmName);
  const firstNameError = !firstName.trim() ? 'First name is required.' : null;
  const lastNameError = !lastName.trim() ? 'Last name is required.' : null;
  const emailError = !email.trim()
    ? 'Email address is required.'
    : !isValidEmail(email)
      ? 'Enter a valid email address.'
      : null;
  const roleError = !selectedRole ? 'Select a role.' : null;

  const showFirstNameError = touched.firstName && firstNameError !== null;
  const showLastNameError = touched.lastName && lastNameError !== null;
  const showEmailError = touched.email && emailError !== null;
  const showRoleError = touched.role && roleError !== null;

  const selectedRoleObject = roles.find((item) => item.id === selectedRole);
  const titleSubject = subjectLabel.charAt(0).toUpperCase() + subjectLabel.slice(1);

  const resetForm = () => {
    setFirstName('');
    setLastName('');
    setEmail('');
    setSelectedRole('');
    setTouched(INITIAL_TOUCHED);
    setSubmitError(null);
  };

  const handleOpenChange = (nextOpen: boolean) => {
    if (!nextOpen && createMutation.isPending) {
      return;
    }
    if (!nextOpen) {
      resetForm();
    }
    onOpenChange(nextOpen);
  };

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!isRealmReady) return;
    setTouched(ALL_TOUCHED);
    setSubmitError(null);

    if (firstNameError || lastNameError || emailError || roleError) {
      return;
    }

    createMutation.mutate(
      {
        tenantId,
        firstName: firstName.trim(),
        lastName: lastName.trim(),
        email: email.trim(),
        role: selectedRole,
      },
      {
        onSuccess: () => {
          toast.success(`${titleSubject} "${email.trim()}" created`);
          resetForm();
          onOpenChange(false);
        },
        onError: (err: Error) => {
          const message = err.message || `Failed to create ${subjectLabel}.`;
          setSubmitError(message);
          toast.error(message);
        },
      },
    );
  };

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-md">
        <form onSubmit={handleSubmit} noValidate>
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-foreground">
              <UserPlus aria-hidden="true" className="h-4 w-4 text-muted-foreground" />
              Create {titleSubject}
            </DialogTitle>
            <DialogDescription>
              Provision a new identity account and assign an authorization role.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-5">
            {!isRealmReady ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-md border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-3 py-2.5 text-xs text-[var(--status-warning-fg)]"
              >
                <Clock aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <p>
                  Identity realm synchronization is still pending for this tenant. Wait for Casdoor
                  organization provisioning to finish before creating users.
                </p>
              </div>
            ) : null}

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor={firstNameId}>First Name</Label>
                <Input
                  id={firstNameId}
                  value={firstName}
                  onChange={(event) => {
                    setFirstName(event.target.value);
                    if (submitError) setSubmitError(null);
                  }}
                  onBlur={() => setTouched((prev) => ({ ...prev, firstName: true }))}
                  placeholder="Alex"
                  autoComplete="given-name"
                  disabled={!isRealmReady || createMutation.isPending}
                  aria-invalid={showFirstNameError ? 'true' : undefined}
                  aria-describedby={showFirstNameError ? firstNameErrorId : undefined}
                  required
                />
                {showFirstNameError ? (
                  <p id={firstNameErrorId} role="alert" className="text-xs text-destructive">
                    {firstNameError}
                  </p>
                ) : null}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor={lastNameId}>Last Name</Label>
                <Input
                  id={lastNameId}
                  value={lastName}
                  onChange={(event) => {
                    setLastName(event.target.value);
                    if (submitError) setSubmitError(null);
                  }}
                  onBlur={() => setTouched((prev) => ({ ...prev, lastName: true }))}
                  placeholder="Rivera"
                  autoComplete="family-name"
                  disabled={!isRealmReady || createMutation.isPending}
                  aria-invalid={showLastNameError ? 'true' : undefined}
                  aria-describedby={showLastNameError ? lastNameErrorId : undefined}
                  required
                />
                {showLastNameError ? (
                  <p id={lastNameErrorId} role="alert" className="text-xs text-destructive">
                    {lastNameError}
                  </p>
                ) : null}
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor={emailId}>Email Address</Label>
              <Input
                id={emailId}
                type="email"
                value={email}
                onChange={(event) => {
                  setEmail(event.target.value);
                  if (submitError) setSubmitError(null);
                }}
                onBlur={() => setTouched((prev) => ({ ...prev, email: true }))}
                placeholder="alex.rivera@company.com"
                autoComplete="email"
                disabled={!isRealmReady || createMutation.isPending}
                aria-invalid={showEmailError ? 'true' : undefined}
                aria-describedby={showEmailError ? emailErrorId : undefined}
                required
              />
              {showEmailError ? (
                <p id={emailErrorId} role="alert" className="text-xs text-destructive">
                  {emailError}
                </p>
              ) : null}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor={roleId}>Role</Label>
              {rolesError ? (
                <div
                  role="alert"
                  className="flex items-center justify-between gap-2 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
                >
                  <span className="flex items-center gap-1.5">
                    <AlertCircle aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
                    Failed to load roles: {rolesError.message}
                  </span>
                  {onRetryRoles ? (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="h-6 gap-1 px-2 text-xs"
                      onClick={onRetryRoles}
                    >
                      <RefreshCw aria-hidden="true" className="h-3 w-3" />
                      Retry
                    </Button>
                  ) : null}
                </div>
              ) : (
                <Select
                  value={selectedRole}
                  onValueChange={(value) => {
                    setSelectedRole(value);
                    setTouched((prev) => ({ ...prev, role: true }));
                    if (submitError) setSubmitError(null);
                  }}
                  disabled={!isRealmReady || rolesLoading || createMutation.isPending}
                >
                  <SelectTrigger
                    id={roleId}
                    className="w-full"
                    aria-invalid={showRoleError ? 'true' : undefined}
                    aria-describedby={showRoleError ? roleErrorId : undefined}
                  >
                    <SelectValue
                      placeholder={rolesLoading ? 'Loading roles...' : 'Select a role'}
                    />
                  </SelectTrigger>
                  <SelectContent>
                    {roles.map((role) => (
                      <SelectItem key={role.id} value={role.id}>
                        {role.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
              {selectedRoleObject?.description ? (
                <p className="text-xs text-muted-foreground">{selectedRoleObject.description}</p>
              ) : null}
              {showRoleError ? (
                <p id={roleErrorId} role="alert" className="text-xs text-destructive">
                  {roleError}
                </p>
              ) : null}
            </div>

            {isRealmReady ? (
              <div className="flex items-start gap-2 rounded-md border border-border bg-muted/40 px-3 py-2.5 text-xs text-muted-foreground">
                <Info aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <div className="space-y-1">
                  <p>
                    Provisioned into identity realm{' '}
                    <code className="rounded border border-border/70 bg-background px-1.5 py-0.5 font-mono text-[11px] text-foreground">
                      {realmName}
                    </code>
                    .
                  </p>
                  <p>
                    A temporary initial password is set by the identity provider and can be updated
                    after first sign-in.
                  </p>
                </div>
              </div>
            ) : null}

            {submitError ? (
              <div
                role="alert"
                className="rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
              >
                {submitError}
              </div>
            ) : null}
          </div>

          <DialogFooter className="gap-2 sm:gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => handleOpenChange(false)}
              disabled={createMutation.isPending}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={!isRealmReady || Boolean(rolesError) || createMutation.isPending}
            >
              {createMutation.isPending ? (
                <>
                  <Loader2 aria-hidden="true" className="mr-2 h-4 w-4 animate-spin" />
                  Creating...
                </>
              ) : (
                `Create ${titleSubject}`
              )}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
