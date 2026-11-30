import { Check, Copy, Loader2, Trash2 } from 'lucide-react';
import type React from 'react';
import { useState } from 'react';
import { toast } from 'sonner';
import { useClipboardCopy } from '../../../components/observability/use-clipboard-copy';
import { Button } from '../../../components/ui/button';
import { ConfirmActionDialog } from '../../../components/ui/confirm-action-dialog';
import { FormSection } from '../../../components/ui/form-section';
import { Input } from '../../../components/ui/input';
import { Label } from '../../../components/ui/label';
import { PageHeader } from '../../../components/ui/page-header';
import { StatusSwitchCell } from '../../../components/ui/status-switch-cell';
import type { WebhookHookConfig } from '../api/webhookHooks';
import {
  useCreateWebhookMutation,
  useDeleteWebhookMutation,
  useUpdateWebhookMutation,
} from '../api/webhookHooks';
import type { Webhook } from '../types';
import { validateWebhookInput } from '../webhookFilters';

// ─── Create Webhook Full-Page View ───────────────────────────────────────────

export interface CreateWebhookViewProps {
  readonly config: WebhookHookConfig;
  readonly onBack: () => void;
}

export function CreateWebhookView({ config, onBack }: CreateWebhookViewProps) {
  const [name, setName] = useState('');
  const [url, setUrl] = useState('');
  const [problemMessage, setProblemMessage] = useState<string | null>(null);
  const createMutation = useCreateWebhookMutation(config);

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>): Promise<void> => {
    e.preventDefault();
    const validation = validateWebhookInput(name, url);
    if (!validation.valid) {
      setProblemMessage(validation.error);
      return;
    }

    setProblemMessage(null);
    const result = await createMutation.mutateAsync({
      name: validation.name,
      url: validation.url,
    });
    if (!result.ok) {
      setProblemMessage(result.error.message);
      return;
    }
    toast.success(`Webhook "${validation.name}" added`);
    onBack();
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title="Add Webhook"
        backButton={{ label: 'Webhooks', onClick: onBack }}
        actions={
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={createMutation.isPending}
              onClick={onBack}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              form="create-webhook-form"
              size="sm"
              disabled={createMutation.isPending}
            >
              {createMutation.isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              Save Webhook
            </Button>
          </div>
        }
      />

      <form
        id="create-webhook-form"
        noValidate
        onSubmit={(e) => void handleSubmit(e)}
        className="space-y-6"
      >
        <FormSection
          title="Webhook Endpoint"
          description="Register an HTTPS endpoint to receive real-time platform event notifications."
          footer={
            <>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={createMutation.isPending}
                onClick={onBack}
              >
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={createMutation.isPending}>
                {createMutation.isPending ? (
                  <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                ) : null}
                Save Webhook
              </Button>
            </>
          }
        >
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="create-webhook-name" className="text-xs font-medium">
                Name *
              </Label>
              <Input
                id="create-webhook-name"
                autoFocus
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Production Order Events"
                disabled={createMutation.isPending}
                required
                className="h-9 text-sm"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="create-webhook-url" className="text-xs font-medium">
                Endpoint URL *
              </Label>
              <Input
                id="create-webhook-url"
                type="url"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://api.acme.com/webhooks/inbound"
                disabled={createMutation.isPending}
                required
                className="h-9 font-mono text-xs"
              />
            </div>
          </div>

          {problemMessage ? (
            <div
              role="alert"
              className="rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
            >
              {problemMessage}
            </div>
          ) : null}
        </FormSection>
      </form>
    </div>
  );
}

// ─── Edit Webhook Full-Page View ─────────────────────────────────────────────

export interface EditWebhookViewProps {
  readonly config: WebhookHookConfig;
  readonly webhook: Webhook;
  readonly onBack: () => void;
}

export function EditWebhookView({ config, webhook, onBack }: EditWebhookViewProps) {
  const [name, setName] = useState(webhook.name);
  const [url, setUrl] = useState(webhook.url);
  const [problemMessage, setProblemMessage] = useState<string | null>(null);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);

  const saveMutation = useUpdateWebhookMutation(config);
  const statusMutation = useUpdateWebhookMutation(config);
  const { copied, copyText } = useClipboardCopy(1_800);

  const isDirty =
    name.trim().length > 0 &&
    url.trim().length > 0 &&
    (name.trim() !== webhook.name || url.trim() !== webhook.url);

  const handleToggleActive = (nextActive: boolean) => {
    statusMutation.mutate(
      { id: webhook.id, payload: { active: nextActive } },
      {
        onSuccess: (result) => {
          if (!result.ok) {
            toast.error(`Failed to update "${webhook.name}": ${result.error.message}`);
          }
        },
        onError: () => {
          toast.error(`Failed to update "${webhook.name}"`);
        },
      },
    );
  };

  const handleCopyUrl = async () => {
    const value = url.trim() || webhook.url;
    const ok = await copyText(value);
    if (ok) {
      toast.success('Endpoint URL copied');
    } else {
      toast.error('Failed to copy endpoint URL');
    }
  };

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>): Promise<void> => {
    e.preventDefault();
    const validation = validateWebhookInput(name, url);
    if (!validation.valid) {
      setProblemMessage(validation.error);
      return;
    }

    setProblemMessage(null);
    const result = await saveMutation.mutateAsync({
      id: webhook.id,
      payload: { name: validation.name, url: validation.url },
    });
    if (!result.ok) {
      setProblemMessage(result.error.message);
      return;
    }
    setName(validation.name);
    setUrl(validation.url);
    toast.success(`Updated "${validation.name}"`);
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title={webhook.name}
        description={<span className="font-mono text-xs">{webhook.url}</span>}
        backButton={{ label: 'Webhooks', onClick: onBack }}
        actions={
          <div className="rounded-full border border-border bg-card px-3 py-1">
            <StatusSwitchCell
              checked={webhook.active}
              disabled={statusMutation.isPending}
              label={`Toggle active status for ${webhook.name}`}
              onToggle={handleToggleActive}
            />
          </div>
        }
      />

      <form
        id="edit-webhook-form"
        noValidate
        onSubmit={(e) => void handleSubmit(e)}
        className="space-y-6"
      >
        <FormSection
          title="Webhook Endpoint"
          description="Update the display name or destination HTTPS endpoint URL for this webhook."
          footer={
            <Button type="submit" size="sm" disabled={saveMutation.isPending || !isDirty}>
              {saveMutation.isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              Save Changes
            </Button>
          }
        >
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="edit-webhook-name" className="text-xs font-medium">
                Name *
              </Label>
              <Input
                id="edit-webhook-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={saveMutation.isPending}
                required
                className="h-9 text-sm"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="edit-webhook-url" className="text-xs font-medium">
                Endpoint URL *
              </Label>
              <div className="flex items-center gap-2">
                <Input
                  id="edit-webhook-url"
                  type="url"
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  disabled={saveMutation.isPending}
                  required
                  className="h-9 font-mono text-xs"
                />
                <Button
                  type="button"
                  variant="outline"
                  size="icon"
                  className="h-9 w-9 shrink-0 text-muted-foreground hover:text-foreground"
                  aria-label="Copy endpoint URL"
                  title="Copy endpoint URL"
                  onClick={() => void handleCopyUrl()}
                >
                  {copied ? (
                    <Check
                      aria-hidden="true"
                      className="h-3.5 w-3.5 text-[var(--status-healthy-fg)]"
                    />
                  ) : (
                    <Copy aria-hidden="true" className="h-3.5 w-3.5" />
                  )}
                </Button>
              </div>
            </div>
          </div>

          {problemMessage ? (
            <div
              role="alert"
              className="rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
            >
              {problemMessage}
            </div>
          ) : null}
        </FormSection>
      </form>

      <FormSection title="Danger Zone">
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3.5">
          <div>
            <p className="text-sm font-medium text-foreground">Delete Webhook</p>
            <p className="text-xs text-muted-foreground">
              Permanently removes this endpoint. Event deliveries to this URL will stop immediately.
            </p>
          </div>
          <Button
            type="button"
            variant="destructive"
            size="sm"
            onClick={() => setConfirmDeleteOpen(true)}
          >
            <Trash2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Delete Webhook
          </Button>
        </div>
      </FormSection>

      {confirmDeleteOpen ? (
        <DeleteWebhookDialog
          config={config}
          webhook={webhook}
          onClose={() => setConfirmDeleteOpen(false)}
          onDeleted={onBack}
        />
      ) : null}
    </div>
  );
}

// ─── Destructive Delete Confirmation Dialog ──────────────────────────────────

export interface DeleteWebhookDialogProps {
  readonly config: WebhookHookConfig;
  readonly webhook: Webhook;
  readonly onClose: () => void;
  readonly onDeleted?: () => void;
}

export function DeleteWebhookDialog({
  config,
  webhook,
  onClose,
  onDeleted,
}: DeleteWebhookDialogProps) {
  const [problemMessage, setProblemMessage] = useState<string | null>(null);
  const deleteMutation = useDeleteWebhookMutation(config);

  const handleConfirm = async (): Promise<void> => {
    setProblemMessage(null);
    const result = await deleteMutation.mutateAsync(webhook.id);
    if (!result.ok) {
      setProblemMessage(result.error.message);
      return;
    }
    toast.success(`Deleted "${webhook.name}"`);
    onClose();
    onDeleted?.();
  };

  return (
    <ConfirmActionDialog
      open={true}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
      title="Delete Webhook"
      description={
        <>
          Are you sure you want to delete{' '}
          <strong className="text-foreground">{webhook.name}</strong>? Event deliveries to this
          endpoint will stop immediately.
        </>
      }
      confirmLabel="Delete Webhook"
      isPending={deleteMutation.isPending}
      errorMessage={problemMessage}
      onConfirm={() => void handleConfirm()}
    >
      <div className="break-all rounded-md border border-border bg-muted/40 px-3 py-2 font-mono text-xs text-muted-foreground">
        {webhook.url}
      </div>
    </ConfirmActionDialog>
  );
}
