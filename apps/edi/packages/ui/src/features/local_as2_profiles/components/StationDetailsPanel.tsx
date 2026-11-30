import { useClipboardCopy } from '@soopa/ui';
import { Badge } from '@soopa/ui/components/ui/badge';
import { Button } from '@soopa/ui/components/ui/button';
import { ConfirmActionDialog } from '@soopa/ui/components/ui/confirm-action-dialog';
import { FormSection } from '@soopa/ui/components/ui/form-section';
import { Input } from '@soopa/ui/components/ui/input';
import { Label } from '@soopa/ui/components/ui/label';
import { Check, Copy, Loader2, Trash2 } from 'lucide-react';
import type React from 'react';
import { useState } from 'react';
import { useToast } from '../../../hooks/use-toast';
import {
  useDeleteLocalAs2ProfileMutation,
  useUpdateLocalAs2ProfileMutation,
} from '../api/localAs2ProfileHooks';
import type { LocalAs2Profile } from '../types';

function CopyFieldButton({
  value,
  copyLabel,
  ariaLabel,
  onCopied,
}: {
  readonly value: string;
  readonly copyLabel: string;
  readonly ariaLabel: string;
  readonly onCopied: (announcement: string) => void;
}) {
  const { toast } = useToast();
  const { copied, copyText } = useClipboardCopy(1_800);

  const handleCopy = async () => {
    const ok = await copyText(value);
    if (ok) {
      onCopied(`${copyLabel} copied to clipboard`);
      toast({ title: `${copyLabel} copied`, variant: 'success' });
    } else {
      toast({ title: 'Failed to copy to clipboard', variant: 'destructive' });
    }
  };

  return (
    <Button
      type="button"
      variant="outline"
      size="icon"
      className="h-9 w-9 shrink-0 text-muted-foreground hover:text-foreground"
      aria-label={ariaLabel}
      title={`Copy ${copyLabel}`}
      onClick={() => void handleCopy()}
    >
      {copied ? (
        <Check aria-hidden="true" className="h-3.5 w-3.5 text-[var(--status-healthy-fg)]" />
      ) : (
        <Copy aria-hidden="true" className="h-3.5 w-3.5" />
      )}
    </Button>
  );
}

export interface StationDetailsPanelProps {
  readonly profile: LocalAs2Profile;
  readonly onCopied: (announcement: string) => void;
  readonly onDeleted: () => void;
}

export function StationDetailsPanel({ profile, onCopied, onDeleted }: StationDetailsPanelProps) {
  const { toast } = useToast();
  const updateMutation = useUpdateLocalAs2ProfileMutation();
  const deleteMutation = useDeleteLocalAs2ProfileMutation();

  const [name, setName] = useState(profile.name);
  const [as2Id, setAs2Id] = useState(profile.as2_id);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);

  const envLabel = profile.environment === 'TEST' ? 'Test' : 'Production';
  const isDirty =
    name.trim().length > 0 &&
    as2Id.trim().length > 0 &&
    (name.trim() !== profile.name || as2Id.trim() !== profile.as2_id);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedName = name.trim();
    const trimmedAs2Id = as2Id.trim();
    if (!trimmedName || !trimmedAs2Id) {
      toast({ title: 'Station Name and AS2 ID are required', variant: 'destructive' });
      return;
    }
    if (!isDirty) return;

    try {
      await updateMutation.mutateAsync({
        profileId: profile.id,
        payload: {
          ...(trimmedName !== profile.name ? { name: trimmedName } : {}),
          ...(trimmedAs2Id !== profile.as2_id ? { as2_id: trimmedAs2Id } : {}),
        },
      });
      toast({ title: 'Station saved', variant: 'success' });
    } catch (err) {
      toast({
        title: 'Save failed',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  const handleDelete = async () => {
    try {
      await deleteMutation.mutateAsync(profile.id);
      toast({ title: 'AS2 station deleted', variant: 'success' });
      setConfirmDeleteOpen(false);
      onDeleted();
    } catch (err) {
      toast({
        title: 'Cannot delete AS2 station',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  return (
    <div className="w-full space-y-6 pb-8">
      <form noValidate onSubmit={(e) => void handleSubmit(e)}>
        <FormSection
          title="Station"
          description={`Local ${envLabel.toLowerCase()} AS2 identity and inbound endpoint URLs shared with your trading partners.`}
          actions={
            <Badge
              variant="outline"
              className={
                profile.active
                  ? 'gap-1.5 border-[var(--status-healthy-border)] bg-[var(--status-healthy-bg)] text-[11px] font-medium text-[var(--status-healthy-fg)]'
                  : 'gap-1.5 border-border bg-muted text-[11px] font-medium text-muted-foreground'
              }
            >
              <span
                aria-hidden="true"
                className={`h-1.5 w-1.5 rounded-full ${
                  profile.active ? 'bg-[var(--status-healthy-fg)]' : 'bg-muted-foreground'
                }`}
              />
              {profile.active ? 'Active' : 'Inactive'}
            </Badge>
          }
          footer={
            <Button type="submit" size="sm" disabled={updateMutation.isPending || !isDirty}>
              {updateMutation.isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              Save Changes
            </Button>
          }
        >
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor={`station-name-${profile.id}`} className="text-xs font-medium">
                Station Name *
              </Label>
              <Input
                id={`station-name-${profile.id}`}
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={updateMutation.isPending}
                required
                className="h-9 text-sm"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor={`station-as2-id-${profile.id}`} className="text-xs font-medium">
                AS2 Station ID *
              </Label>
              <div className="flex items-center gap-2">
                <Input
                  id={`station-as2-id-${profile.id}`}
                  value={as2Id}
                  onChange={(e) => setAs2Id(e.target.value)}
                  disabled={updateMutation.isPending}
                  required
                  className="h-9 font-mono text-xs"
                />
                <CopyFieldButton
                  value={as2Id.trim() || profile.as2_id}
                  copyLabel="AS2 ID"
                  ariaLabel={`Copy AS2 Station ID ${as2Id.trim() || profile.as2_id}`}
                  onCopied={onCopied}
                />
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor={`station-https-url-${profile.id}`} className="text-xs font-medium">
                Inbound HTTPS URL
              </Label>
              <div className="flex items-center gap-2">
                <Input
                  id={`station-https-url-${profile.id}`}
                  value={profile.as2_url}
                  readOnly
                  className="h-9 bg-muted/40 font-mono text-xs text-foreground"
                />
                <CopyFieldButton
                  value={profile.as2_url}
                  copyLabel={`${envLabel} HTTPS AS2 URL`}
                  ariaLabel={`Copy ${envLabel} HTTPS AS2 URL`}
                  onCopied={onCopied}
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor={`station-http-url-${profile.id}`} className="text-xs font-medium">
                Inbound HTTP URL
              </Label>
              <div className="flex items-center gap-2">
                <Input
                  id={`station-http-url-${profile.id}`}
                  value={profile.as2_http_url}
                  readOnly
                  className="h-9 bg-muted/40 font-mono text-xs text-foreground"
                />
                <CopyFieldButton
                  value={profile.as2_http_url}
                  copyLabel={`${envLabel} HTTP AS2 URL`}
                  ariaLabel={`Copy ${envLabel} HTTP AS2 URL`}
                  onCopied={onCopied}
                />
              </div>
            </div>
          </div>
        </FormSection>
      </form>

      {!profile.is_default ? (
        <FormSection title="Danger Zone">
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3.5">
            <div>
              <p className="text-sm font-medium text-foreground">Delete Custom AS2 Station</p>
              <p className="text-xs text-muted-foreground">
                Retires station <code className="font-mono">{profile.as2_id}</code> and deletes its
                private key. Reassign active AS2 connections first.
              </p>
            </div>
            <Button
              type="button"
              variant="destructive"
              size="sm"
              disabled={deleteMutation.isPending}
              onClick={() => setConfirmDeleteOpen(true)}
            >
              {deleteMutation.isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : (
                <Trash2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              )}
              Delete Station
            </Button>
          </div>
        </FormSection>
      ) : null}

      <ConfirmActionDialog
        open={confirmDeleteOpen}
        onOpenChange={setConfirmDeleteOpen}
        title={`Delete "${profile.name}"?`}
        description={`This retires station "${profile.as2_id}" and deletes its private key. Reassign active AS2 connections first.`}
        confirmLabel="Delete Station"
        isPending={deleteMutation.isPending}
        onConfirm={() => void handleDelete()}
      />
    </div>
  );
}
