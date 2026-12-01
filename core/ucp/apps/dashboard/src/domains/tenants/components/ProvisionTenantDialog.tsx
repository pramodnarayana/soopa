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
import { Building2, Loader2 } from 'lucide-react';
import type React from 'react';
import { useId, useState } from 'react';
import { toast } from 'sonner';
import {
  deriveTenantSlugPreview,
  validateTenantName,
} from '@/domains/platform/utils/platformFormatters';
import { useProvisionTenant } from '@/domains/tenants/api/mutations';
import type { Tenant } from '@/domains/tenants/api/queries';

export interface ProvisionTenantDialogProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly onProvisioned?: (tenant: Tenant) => void;
}

export function ProvisionTenantDialog({
  open,
  onOpenChange,
  onProvisioned,
}: ProvisionTenantDialogProps) {
  const nameInputId = useId();
  const nameErrorId = useId();
  const slugHintId = useId();

  const [name, setName] = useState('');
  const [touched, setTouched] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const provisionMutation = useProvisionTenant();

  const validationError = validateTenantName(name);
  const showValidationError = touched && validationError !== null;
  const slugPreview = deriveTenantSlugPreview(name);

  const resetForm = () => {
    setName('');
    setTouched(false);
    setSubmitError(null);
  };

  const handleOpenChange = (nextOpen: boolean) => {
    if (!nextOpen && provisionMutation.isPending) {
      return;
    }
    if (!nextOpen) {
      resetForm();
    }
    onOpenChange(nextOpen);
  };

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setTouched(true);
    setSubmitError(null);

    const error = validateTenantName(name);
    if (error) {
      return;
    }

    const trimmedName = name.trim();
    provisionMutation.mutate(
      { name: trimmedName },
      {
        onSuccess: (createdTenant) => {
          toast.success(`Tenant "${createdTenant.name}" provisioned`);
          resetForm();
          onOpenChange(false);
          onProvisioned?.(createdTenant);
        },
        onError: (err: Error) => {
          const message = err.message || 'Failed to provision tenant.';
          setSubmitError(message);
          toast.error(message);
        },
      },
    );
  };

  const describedBy = showValidationError ? `${nameErrorId} ${slugHintId}` : slugHintId;

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-md">
        <form onSubmit={handleSubmit} noValidate>
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-foreground">
              <Building2 aria-hidden="true" className="h-4 w-4 text-muted-foreground" />
              Provision New Tenant
            </DialogTitle>
            <DialogDescription>
              Create a tenant workspace and initialize its identity realm and configuration sync.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-5">
            <div className="space-y-1.5">
              <Label htmlFor={nameInputId}>Company Name</Label>
              <Input
                id={nameInputId}
                value={name}
                onChange={(event) => {
                  setName(event.target.value);
                  if (submitError) setSubmitError(null);
                }}
                onBlur={() => setTouched(true)}
                placeholder="Acme Logistics"
                autoComplete="organization"
                disabled={provisionMutation.isPending}
                aria-invalid={showValidationError ? 'true' : undefined}
                aria-describedby={describedBy}
                required
              />
              {showValidationError ? (
                <p id={nameErrorId} role="alert" className="text-xs text-destructive">
                  {validationError}
                </p>
              ) : null}
              <p id={slugHintId} className="text-xs text-muted-foreground">
                Workspace slug:{' '}
                <code className="rounded border border-border/70 bg-muted/40 px-1.5 py-0.5 font-mono text-[11px] text-foreground">
                  {slugPreview || 'company-slug'}
                </code>
              </p>
            </div>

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
              disabled={provisionMutation.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={provisionMutation.isPending}>
              {provisionMutation.isPending ? (
                <>
                  <Loader2 aria-hidden="true" className="mr-2 h-4 w-4 animate-spin" />
                  Provisioning...
                </>
              ) : (
                'Provision Tenant'
              )}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
