import { AlertTriangle, Check, Loader2, Trash2 } from 'lucide-react';
import type React from 'react';
import { useState } from 'react';
import { toast } from 'sonner';
import { Button } from '../../../components/ui/button';
import { ConfirmActionDialog } from '../../../components/ui/confirm-action-dialog';
import { CopyableCodeCell } from '../../../components/ui/copyable-code-cell';
import { FormSection } from '../../../components/ui/form-section';
import { Input } from '../../../components/ui/input';
import { Label } from '../../../components/ui/label';
import { PageHeader } from '../../../components/ui/page-header';
import {
  type NotificationConfigContext,
  type NotificationPreference,
  useDeletePreference,
  useUpsertPreference,
} from '../api/useNotificationConfig';
import {
  isNotificationChannel,
  NOTIFICATION_CHANNEL_META,
  NOTIFICATION_CHANNELS,
  type NotificationChannel,
  validatePreferenceRuleInput,
} from '../notificationConstants';
import { NotificationChannelIcon } from './NotificationPrimitives';

function ChannelCardSelector({
  selected,
  onToggle,
  disabled,
}: {
  readonly selected: ReadonlySet<NotificationChannel>;
  readonly onToggle: (channel: NotificationChannel) => void;
  readonly disabled: boolean;
}) {
  return (
    <div
      className="grid grid-cols-1 gap-3 sm:grid-cols-3"
      role="group"
      aria-label="Delivery channels"
    >
      {NOTIFICATION_CHANNELS.map((ch) => {
        const meta = NOTIFICATION_CHANNEL_META[ch];
        const isSelected = selected.has(ch);
        return (
          <button
            key={ch}
            type="button"
            disabled={disabled}
            aria-pressed={isSelected}
            onClick={() => onToggle(ch)}
            className={`group flex flex-col items-start gap-2 rounded-lg border p-3.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50 ${
              isSelected
                ? 'border-foreground bg-accent/60 text-foreground'
                : 'border-border bg-card text-muted-foreground hover:border-foreground/30 hover:bg-muted/30'
            }`}
          >
            <div className="flex w-full items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span
                  className={`flex h-7 w-7 items-center justify-center rounded-md border ${
                    isSelected
                      ? 'border-foreground/20 bg-background text-foreground'
                      : 'border-border bg-muted text-muted-foreground'
                  }`}
                >
                  <NotificationChannelIcon channel={ch} className="h-3.5 w-3.5" />
                </span>
                <span className="text-sm font-semibold text-foreground">{meta.label}</span>
              </div>
              <span
                className={`flex h-4 w-4 shrink-0 items-center justify-center rounded-xs border transition-colors ${
                  isSelected
                    ? 'border-foreground bg-foreground text-background'
                    : 'border-border bg-background'
                }`}
              >
                {isSelected ? <Check aria-hidden="true" className="h-3 w-3" /> : null}
              </span>
            </div>
            <p className="text-xs leading-relaxed text-muted-foreground">{meta.description}</p>
          </button>
        );
      })}
    </div>
  );
}

// ─── Unified Full-Page Create & Edit Preference Rule View ────────────────────

export interface PreferenceRuleFormViewProps {
  readonly ctx: NotificationConfigContext;
  readonly preference: NotificationPreference | null;
  readonly onBack: () => void;
  readonly onRequestDelete?: (preference: NotificationPreference) => void;
}

export function PreferenceRuleFormView({
  ctx,
  preference,
  onBack,
  onRequestDelete,
}: PreferenceRuleFormViewProps) {
  const isEditing = Boolean(preference);
  const [eventType, setEventType] = useState(preference?.event_type ?? '');
  const [selectedChannels, setSelectedChannels] = useState<Set<NotificationChannel>>(() =>
    preference
      ? new Set<NotificationChannel>(
          preference.channels.filter((ch): ch is NotificationChannel => isNotificationChannel(ch)),
        )
      : new Set<NotificationChannel>(['IN_APP']),
  );
  const [problemMessage, setProblemMessage] = useState<string | null>(null);
  const upsertMutation = useUpsertPreference(ctx);

  const toggleChannel = (ch: NotificationChannel): void => {
    setSelectedChannels((prev) => {
      const next = new Set(prev);
      if (next.has(ch)) {
        next.delete(ch);
      } else {
        next.add(ch);
      }
      return next;
    });
  };

  const handleSubmit = (e: React.FormEvent<HTMLFormElement>): void => {
    e.preventDefault();
    const targetEventType = preference ? preference.event_type : eventType;
    const validation = validatePreferenceRuleInput(targetEventType, selectedChannels);
    if (!validation.valid) {
      setProblemMessage(validation.error);
      return;
    }

    setProblemMessage(null);
    upsertMutation.mutate(
      {
        event_type: validation.eventType,
        channels: validation.channels,
      },
      {
        onSuccess: (result) => {
          if (!result.ok) {
            setProblemMessage(result.error.message || 'Failed to save routing rule.');
            return;
          }
          toast.success(
            isEditing
              ? `Routing rule for "${validation.eventType}" updated`
              : `Routing rule for "${validation.eventType}" saved`,
          );
          onBack();
        },
        onError: () => {
          setProblemMessage('An unexpected error occurred while saving the routing rule.');
        },
      },
    );
  };

  const formId = isEditing ? 'edit-preference-form' : 'create-preference-form';
  const submitLabel = isEditing ? 'Save Changes' : 'Save Rule';

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title={isEditing ? 'Edit Routing Rule' : 'Add Routing Rule'}
        description={preference?.event_type}
        backButton={{ label: 'Channel Preferences', onClick: onBack }}
        actions={
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={upsertMutation.isPending}
              onClick={onBack}
            >
              Cancel
            </Button>
            <Button type="submit" form={formId} size="sm" disabled={upsertMutation.isPending}>
              {upsertMutation.isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              {submitLabel}
            </Button>
          </div>
        }
      />

      <form id={formId} noValidate onSubmit={handleSubmit} className="space-y-6">
        <FormSection
          title="Event Routing Configuration"
          description={
            isEditing
              ? 'Update which delivery channels receive alerts for this event type.'
              : 'Specify an event type and select the delivery channels that should receive notifications.'
          }
          footer={
            <>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={upsertMutation.isPending}
                onClick={onBack}
              >
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={upsertMutation.isPending}>
                {upsertMutation.isPending ? (
                  <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                ) : null}
                {submitLabel}
              </Button>
            </>
          }
        >
          <div className="space-y-5">
            {problemMessage ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-3.5 py-2.5 text-xs text-destructive"
              >
                <AlertTriangle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>{problemMessage}</span>
              </div>
            ) : null}

            <div className="space-y-1.5">
              <Label htmlFor={isEditing ? undefined : 'pref-event-type'}>Event Type</Label>
              {preference ? (
                <>
                  <div>
                    <CopyableCodeCell value={preference.event_type} label="event type" />
                  </div>
                  <p className="text-xs text-muted-foreground">
                    Event type identifiers are immutable. Create a new rule to route a different
                    event.
                  </p>
                </>
              ) : (
                <>
                  <Input
                    id="pref-event-type"
                    value={eventType}
                    onChange={(e) => setEventType(e.target.value)}
                    placeholder="e.g. edi.transaction.failed or invoice.payment_failed"
                    className="max-w-lg font-mono text-sm"
                    disabled={upsertMutation.isPending}
                    autoFocus
                  />
                  <p className="text-xs text-muted-foreground">
                    Matches the canonical platform event identifier emitted by your workflows.
                  </p>
                </>
              )}
            </div>

            <div className="space-y-2">
              <Label>Delivery Channels</Label>
              <ChannelCardSelector
                selected={selectedChannels}
                onToggle={toggleChannel}
                disabled={upsertMutation.isPending}
              />
            </div>
          </div>
        </FormSection>
      </form>

      {preference && onRequestDelete ? (
        <FormSection
          title="Danger Zone"
          description="Permanently remove this routing rule. Future occurrences of this event will no longer be dispatched to these channels."
        >
          <div className="flex flex-col gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="space-y-0.5">
              <p className="text-sm font-medium text-foreground">Delete routing rule</p>
              <p className="text-xs text-muted-foreground">
                Remove channel routing for{' '}
                <code className="font-mono text-foreground">{preference.event_type}</code>.
              </p>
            </div>
            <Button
              type="button"
              variant="destructive"
              size="sm"
              className="shrink-0 gap-1.5"
              onClick={() => onRequestDelete(preference)}
            >
              <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
              Delete Rule
            </Button>
          </div>
        </FormSection>
      ) : null}
    </div>
  );
}

// ─── Destructive Confirmation Dialog ─────────────────────────────────────────

export interface DeletePreferenceDialogProps {
  readonly ctx: NotificationConfigContext;
  readonly preference: NotificationPreference | null;
  readonly onOpenChange: (open: boolean) => void;
  readonly onDeleted: () => void;
}

export function DeletePreferenceDialog({
  ctx,
  preference,
  onOpenChange,
  onDeleted,
}: DeletePreferenceDialogProps) {
  const deleteMutation = useDeletePreference(ctx);

  const handleConfirm = (): void => {
    if (!preference) return;
    deleteMutation.mutate(preference.event_type, {
      onSuccess: (result) => {
        if (!result.ok) {
          toast.error(result.error.message || 'Failed to delete routing rule');
          return;
        }
        toast.success(`Routing rule for "${preference.event_type}" deleted`);
        onOpenChange(false);
        onDeleted();
      },
      onError: () => {
        toast.error('Failed to delete routing rule');
      },
    });
  };

  return (
    <ConfirmActionDialog
      open={Boolean(preference)}
      onOpenChange={onOpenChange}
      title="Delete Routing Rule"
      description={
        <>
          Are you sure you want to delete the notification routing rule for{' '}
          <strong className="font-mono text-foreground">{preference?.event_type}</strong>? This
          action cannot be undone.
        </>
      }
      confirmLabel="Delete Rule"
      isPending={deleteMutation.isPending}
      onConfirm={handleConfirm}
    />
  );
}
