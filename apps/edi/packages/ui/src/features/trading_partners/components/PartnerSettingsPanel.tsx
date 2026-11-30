import { Button } from '@soopa/ui/components/ui/button';
import { ConfirmActionDialog } from '@soopa/ui/components/ui/confirm-action-dialog';
import { FormSection } from '@soopa/ui/components/ui/form-section';
import { Input } from '@soopa/ui/components/ui/input';
import { Label } from '@soopa/ui/components/ui/label';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { AlertCircle, Loader2, RefreshCw, Trash2 } from 'lucide-react';
import type React from 'react';
import { useMemo, useState } from 'react';
import { useToast } from '../../../hooks/use-toast';
import {
  useDeleteTradingPartnerMutation,
  useTradingPartnersQuery,
  useUpdateTradingPartnerMutation,
} from '../api/tradingPartnerHooks';
import type { TradingPartner } from '../types';

export interface PartnerSettingsPanelProps {
  readonly partnerId: string;
  readonly onDeleted: () => void;
}

export function PartnerSettingsPanel({ partnerId, onDeleted }: PartnerSettingsPanelProps) {
  const { data: partners = [], isLoading, error, refetch } = useTradingPartnersQuery();

  const partner = useMemo(
    () => partners.find((p) => p.id === partnerId) ?? null,
    [partners, partnerId],
  );

  if (isLoading) {
    return (
      <div className="w-full space-y-6">
        <Skeleton className="h-44 w-full rounded-md" />
      </div>
    );
  }

  if (error) {
    return (
      <div
        role="alert"
        className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
      >
        <div className="flex items-center gap-2">
          <AlertCircle aria-hidden="true" className="h-4 w-4 shrink-0" />
          <span>Failed to load partner settings: {error.message}</span>
        </div>
        <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
          <RefreshCw aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
          Retry
        </Button>
      </div>
    );
  }

  if (!partner) {
    return null;
  }

  return <PartnerSettingsForm key={partner.id} partner={partner} onDeleted={onDeleted} />;
}

function PartnerSettingsForm({
  partner,
  onDeleted,
}: {
  readonly partner: TradingPartner;
  readonly onDeleted: () => void;
}) {
  const { toast } = useToast();
  const updatePartner = useUpdateTradingPartnerMutation();
  const deletePartner = useDeleteTradingPartnerMutation();

  const [name, setName] = useState(partner.name);
  const [contactName, setContactName] = useState(partner.contact_name ?? '');
  const [contactEmail, setContactEmail] = useState(partner.contact_email ?? '');
  const [confirmDelete, setConfirmDelete] = useState(false);

  const isDirty =
    name.trim() !== partner.name ||
    contactName.trim() !== (partner.contact_name ?? '') ||
    contactEmail.trim() !== (partner.contact_email ?? '');

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      toast({ title: 'Partner name is required', variant: 'destructive' });
      return;
    }

    updatePartner.mutate(
      {
        partnerId: partner.id,
        payload: {
          name: name.trim(),
          contact_name: contactName.trim() || null,
          contact_email: contactEmail.trim() || null,
        },
      },
      {
        onSuccess: () => {
          toast({ title: 'Saved', variant: 'success' });
        },
        onError: (err) => {
          toast({
            title: 'Save failed',
            description: err instanceof Error ? err.message : String(err),
            variant: 'destructive',
          });
        },
      },
    );
  };

  return (
    <div className="w-full space-y-6 pb-12">
      <form onSubmit={handleSubmit}>
        <FormSection
          title="Profile"
          footer={
            <Button type="submit" size="sm" disabled={updatePartner.isPending || !isDirty}>
              {updatePartner.isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              Save Changes
            </Button>
          }
        >
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <div className="space-y-1.5">
              <Label htmlFor="partner-settings-name" className="text-xs font-medium">
                Partner Name *
              </Label>
              <Input
                id="partner-settings-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
                className="h-9 text-sm"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="partner-settings-contact-name" className="text-xs font-medium">
                Contact Name
              </Label>
              <Input
                id="partner-settings-contact-name"
                value={contactName}
                onChange={(e) => setContactName(e.target.value)}
                placeholder="Optional"
                className="h-9 text-sm"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="partner-settings-contact-email" className="text-xs font-medium">
                Contact Email
              </Label>
              <Input
                id="partner-settings-contact-email"
                type="email"
                value={contactEmail}
                onChange={(e) => setContactEmail(e.target.value)}
                placeholder="Optional"
                className="h-9 text-sm"
              />
            </div>
          </div>
        </FormSection>
      </form>

      <FormSection title="Danger Zone">
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3.5">
          <div>
            <p className="text-sm font-medium text-foreground">Delete Trading Partner</p>
            <p className="text-xs text-muted-foreground">
              Remove attached connections, accounts, routes, and envelopes first.
            </p>
          </div>
          <Button
            type="button"
            variant="destructive"
            size="sm"
            onClick={() => setConfirmDelete(true)}
          >
            <Trash2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Delete Partner
          </Button>
        </div>
      </FormSection>

      <ConfirmActionDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete "${partner.name}"?`}
        description="Remove connections, accounts, routes, and envelopes first."
        confirmLabel="Delete"
        isPending={deletePartner.isPending}
        onConfirm={() => {
          deletePartner.mutate(partner.id, {
            onSuccess: () => {
              toast({ title: `Deleted "${partner.name}"`, variant: 'success' });
              setConfirmDelete(false);
              onDeleted();
            },
            onError: (err) => {
              toast({
                title: 'Delete failed',
                description: err instanceof Error ? err.message : String(err),
                variant: 'destructive',
              });
            },
          });
        }}
      />
    </div>
  );
}
