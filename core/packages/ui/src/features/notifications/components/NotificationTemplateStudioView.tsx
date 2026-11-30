import DOMPurify from 'dompurify';
import { AlertTriangle, Code2, Eye, Loader2, RefreshCw, Save, Trash2 } from 'lucide-react';
import type React from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { MonacoCodeEditor } from '../../../components/code-editor';
import { Button } from '../../../components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '../../../components/ui/card';
import { ConfirmActionDialog } from '../../../components/ui/confirm-action-dialog';
import { CopyableCodeCell } from '../../../components/ui/copyable-code-cell';
import { FormSection } from '../../../components/ui/form-section';
import { Input } from '../../../components/ui/input';
import { Label } from '../../../components/ui/label';
import { PageHeader } from '../../../components/ui/page-header';
import {
  SegmentedControl,
  type SegmentedControlOption,
} from '../../../components/ui/segmented-control';
import { StatusSwitchCell } from '../../../components/ui/status-switch-cell';
import { Textarea } from '../../../components/ui/textarea';
import {
  type NotificationConfigContext,
  type NotificationTemplate,
  type PreviewResult,
  toUpsertTemplateInput,
  useDeleteTemplate,
  usePreviewTemplate,
  useUpsertTemplate,
} from '../api/useNotificationConfig';
import {
  DEFAULT_JINJA_TEMPLATE,
  DEFAULT_MOCK_PAYLOAD_JSON,
  NOTIFICATION_CHANNEL_META,
  NOTIFICATION_CHANNELS,
  type NotificationChannel,
  parseMockPayloadJson,
  toNotificationChannel,
  validateTemplateInput,
} from '../notificationConstants';
import { NotificationChannelBadge, NotificationChannelIcon } from './NotificationPrimitives';

function TemplatePreviewOutput({
  channel,
  previewError,
  previewResult,
  isPreviewing,
}: {
  readonly channel: NotificationChannel;
  readonly previewError: string | null;
  readonly previewResult: PreviewResult | null;
  readonly isPreviewing: boolean;
}) {
  if (previewError) {
    return (
      <div
        role="alert"
        className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 p-3 font-mono text-xs text-destructive"
      >
        <AlertTriangle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
        <span className="whitespace-pre-wrap">{previewError}</span>
      </div>
    );
  }

  if (!previewResult) {
    return (
      <div className="flex h-full min-h-32 items-center justify-center text-xs text-muted-foreground">
        {isPreviewing ? 'Rendering preview…' : 'Enter a template and mock payload to preview.'}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      {previewResult.rendered_subject ? (
        <div className="border-b border-border pb-3">
          <p className="mb-1 text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">
            Subject
          </p>
          <p className="text-sm font-semibold text-foreground">{previewResult.rendered_subject}</p>
        </div>
      ) : null}

      <div>
        <p className="mb-2 text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">
          Body
        </p>
        {channel === 'EMAIL' ? (
          <div
            className="max-w-none space-y-2 rounded-md border border-border bg-card p-4 text-sm leading-relaxed text-card-foreground"
            dangerouslySetInnerHTML={{
              __html: DOMPurify.sanitize(previewResult.rendered_body),
            }}
          />
        ) : (
          <pre className="rounded-md border border-border bg-card p-4 font-sans text-sm leading-relaxed whitespace-pre-wrap text-card-foreground">
            {previewResult.rendered_body}
          </pre>
        )}
      </div>
    </div>
  );
}

// ─── Full-Page Template Studio View (Create & Edit) ──────────────────────────

export interface NotificationTemplateStudioViewProps {
  readonly ctx: NotificationConfigContext;
  readonly template: NotificationTemplate | null;
  readonly onBack: () => void;
  readonly onRequestDelete?: (template: NotificationTemplate) => void;
}

export function NotificationTemplateStudioView({
  ctx,
  template,
  onBack,
  onRequestDelete,
}: NotificationTemplateStudioViewProps) {
  const isEditing = Boolean(template);
  const [name, setName] = useState(template?.name ?? '');
  const [eventType, setEventType] = useState(template?.event_type ?? '');
  const [channel, setChannel] = useState<NotificationChannel>(
    template ? toNotificationChannel(template.channel) : 'IN_APP',
  );
  const [subject, setSubject] = useState(template?.subject_template ?? '');
  const [body, setBody] = useState(template?.body_template ?? DEFAULT_JINJA_TEMPLATE);
  const [mockPayload, setMockPayload] = useState(DEFAULT_MOCK_PAYLOAD_JSON);
  const [previewResult, setPreviewResult] = useState<PreviewResult | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [problemMessage, setProblemMessage] = useState<string | null>(null);

  // Separate mutation instances so header status toggle never blocks/collides with Save Changes
  const saveMutation = useUpsertTemplate(ctx);
  const statusMutation = useUpsertTemplate(ctx);
  const previewMutation = usePreviewTemplate(ctx);
  const { mutate: runPreviewMutate } = previewMutation;
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const previewRequestIdRef = useRef(0);

  const channelOptions = useMemo<readonly SegmentedControlOption<NotificationChannel>[]>(
    () =>
      NOTIFICATION_CHANNELS.map((ch) => ({
        value: ch,
        label: NOTIFICATION_CHANNEL_META[ch].label,
        icon: <NotificationChannelIcon channel={ch} className="h-3.5 w-3.5" />,
      })),
    [],
  );

  const runPreview = useCallback(
    (currentBody: string, currentSubject: string, currentPayload: string) => {
      const requestId = ++previewRequestIdRef.current;
      const parsedPayload = parseMockPayloadJson(currentPayload);
      if (!parsedPayload) {
        setPreviewError('Mock payload must be a valid JSON object.');
        return;
      }
      setPreviewError(null);
      runPreviewMutate(
        {
          body_template: currentBody,
          subject_template:
            channel === 'EMAIL' && currentSubject.trim() ? currentSubject : undefined,
          mock_payload: parsedPayload,
        },
        {
          onSuccess: (result) => {
            if (requestId !== previewRequestIdRef.current) return;
            if (result.ok) {
              setPreviewResult(result.value);
              setPreviewError(null);
            } else {
              setPreviewError(result.error.message || 'Failed to render template preview.');
            }
          },
          onError: () => {
            if (requestId !== previewRequestIdRef.current) return;
            setPreviewError('Failed to render template preview.');
          },
        },
      );
    },
    [channel, runPreviewMutate],
  );

  useEffect(() => {
    if (debounceRef.current) {
      clearTimeout(debounceRef.current);
    }
    debounceRef.current = setTimeout(() => runPreview(body, subject, mockPayload), 500);
    return () => {
      if (debounceRef.current) {
        clearTimeout(debounceRef.current);
      }
    };
  }, [body, mockPayload, runPreview, subject]);

  const handleToggleActive = (nextActive: boolean): void => {
    if (!template) return;
    statusMutation.mutate(toUpsertTemplateInput(template, { is_active: nextActive }), {
      onSuccess: (result) => {
        if (!result.ok) {
          toast.error(result.error.message || 'Failed to update template status');
        }
      },
      onError: () => {
        toast.error('Failed to update template status');
      },
    });
  };

  const handleSubmit = (e: React.FormEvent<HTMLFormElement>): void => {
    e.preventDefault();
    const validation = validateTemplateInput(name, eventType, subject, body, channel);
    if (!validation.valid) {
      setProblemMessage(validation.error);
      return;
    }

    setProblemMessage(null);
    saveMutation.mutate(
      {
        name: validation.name,
        event_type: validation.eventType,
        channel,
        subject_template: validation.subject,
        body_template: validation.body,
        is_active: template?.is_active ?? true,
      },
      {
        onSuccess: (result) => {
          if (!result.ok) {
            setProblemMessage(result.error.message || 'Failed to save template.');
            return;
          }
          toast.success(
            isEditing
              ? `Template "${validation.name}" updated`
              : `Template "${validation.name}" created`,
          );
          onBack();
        },
        onError: () => {
          setProblemMessage('An unexpected error occurred while saving the template.');
        },
      },
    );
  };

  const formId = isEditing ? 'edit-template-form' : 'create-template-form';

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title={isEditing ? (template?.name ?? 'Edit Template') : 'New Notification Template'}
        description={
          isEditing
            ? `${template?.event_type ?? ''} · Jinja2 Template Studio`
            : 'Author a Jinja2 notification template and verify rendered output with live mock data.'
        }
        backButton={{ label: 'Notification Templates', onClick: onBack }}
        actions={
          <div className="flex flex-wrap items-center gap-3">
            {template ? (
              <div className="flex items-center gap-2 rounded-md border border-border bg-card px-2.5 py-1">
                <span className="text-xs text-muted-foreground">Status</span>
                <StatusSwitchCell
                  checked={template.is_active}
                  disabled={statusMutation.isPending}
                  label={`Toggle active status for ${template.name}`}
                  onToggle={handleToggleActive}
                />
              </div>
            ) : null}

            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={saveMutation.isPending}
              onClick={onBack}
            >
              Cancel
            </Button>

            <Button
              type="submit"
              form={formId}
              size="sm"
              className="gap-1.5"
              disabled={saveMutation.isPending}
            >
              {saveMutation.isPending ? (
                <Loader2 aria-hidden="true" className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Save aria-hidden="true" className="h-3.5 w-3.5" />
              )}
              {isEditing ? 'Save Changes' : 'Save Template'}
            </Button>
          </div>
        }
      />

      <form id={formId} noValidate onSubmit={handleSubmit} className="space-y-6">
        {problemMessage ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-4 py-3 text-xs text-destructive"
          >
            <AlertTriangle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>{problemMessage}</span>
          </div>
        ) : null}

        <FormSection
          title="Template Metadata"
          description="Identify the target channel, event type, and optional email subject line."
        >
          <div className="space-y-5">
            {/* Channel Selector */}
            <div className="space-y-2">
              <Label>Delivery Channel</Label>
              {isEditing ? (
                <div>
                  <NotificationChannelBadge channel={channel} />
                </div>
              ) : (
                <div>
                  <SegmentedControl
                    value={channel}
                    onChange={setChannel}
                    options={channelOptions}
                    ariaLabel="Delivery channel"
                    disabled={saveMutation.isPending}
                  />
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="template-name">Template Name</Label>
                <Input
                  id="template-name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. EDI Transaction Failure — Email"
                  disabled={saveMutation.isPending}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor={isEditing ? undefined : 'template-event-type'}>Event Type</Label>
                {isEditing ? (
                  <div className="flex h-9 items-center">
                    <CopyableCodeCell value={eventType} label="event type" />
                  </div>
                ) : (
                  <Input
                    id="template-event-type"
                    value={eventType}
                    onChange={(e) => setEventType(e.target.value)}
                    placeholder="e.g. edi.transaction.failed"
                    className="font-mono text-sm"
                    disabled={saveMutation.isPending}
                  />
                )}
              </div>
            </div>

            {channel === 'EMAIL' ? (
              <div className="space-y-1.5">
                <Label htmlFor="template-subject">
                  Subject Line{' '}
                  <span className="font-normal text-muted-foreground">(Jinja2 supported)</span>
                </Label>
                <Input
                  id="template-subject"
                  value={subject}
                  onChange={(e) => setSubject(e.target.value)}
                  placeholder="e.g. Action Required: EDI {{ transaction_type }} failed"
                  disabled={saveMutation.isPending}
                />
              </div>
            ) : null}
          </div>
        </FormSection>

        {/* Full-Width Split Template Studio */}
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
          {/* Left: Monaco Editor */}
          <Card className="flex flex-col overflow-hidden">
            <CardHeader className="flex flex-row items-center justify-between space-y-0 border-b border-border py-3.5">
              <div className="space-y-0.5">
                <CardTitle className="flex items-center gap-2 text-sm font-semibold">
                  <Code2 aria-hidden="true" className="h-4 w-4 text-muted-foreground" />
                  Template Body (Jinja2)
                </CardTitle>
                <CardDescription className="text-xs">
                  {channel === 'EMAIL'
                    ? 'HTML + Jinja2 markup sanitized on preview'
                    : 'Plain-text + Jinja2 expression markup'}
                </CardDescription>
              </div>
              <span className="rounded border border-border bg-muted/60 px-2 py-0.5 font-mono text-[11px] text-muted-foreground">
                {channel === 'EMAIL' ? 'HTML' : 'TEXT'}
              </span>
            </CardHeader>
            <CardContent className="min-h-[480px] flex-1 p-0">
              <MonacoCodeEditor
                language={channel === 'EMAIL' ? 'html' : 'plaintext'}
                height={480}
                value={body}
                onChange={setBody}
                className="rounded-none border-0"
              />
            </CardContent>
          </Card>

          {/* Right: Mock Data + Live Preview */}
          <Card className="flex flex-col overflow-hidden">
            <CardHeader className="flex flex-row items-center justify-between space-y-0 border-b border-border py-3.5">
              <div className="space-y-0.5">
                <CardTitle className="flex items-center gap-2 text-sm font-semibold">
                  <Eye aria-hidden="true" className="h-4 w-4 text-muted-foreground" />
                  Live Preview
                </CardTitle>
                <CardDescription className="text-xs">
                  Automatically re-renders with your sample JSON payload
                </CardDescription>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-7 gap-1.5 text-xs"
                disabled={previewMutation.isPending}
                onClick={() => runPreview(body, subject, mockPayload)}
              >
                <RefreshCw
                  aria-hidden="true"
                  className={`h-3 w-3 ${previewMutation.isPending ? 'animate-spin' : ''}`}
                />
                Render
              </Button>
            </CardHeader>

            <CardContent className="flex flex-1 flex-col gap-4 p-4">
              <div className="space-y-1.5">
                <Label
                  htmlFor="template-mock-json"
                  className="text-xs font-medium text-muted-foreground"
                >
                  Mock Event Payload (JSON)
                </Label>
                <Textarea
                  id="template-mock-json"
                  value={mockPayload}
                  onChange={(e) => setMockPayload(e.target.value)}
                  rows={5}
                  className="resize-none bg-muted/30 font-mono text-xs"
                />
              </div>

              <div className="flex min-h-0 flex-1 flex-col space-y-1.5">
                <span className="text-xs font-medium text-muted-foreground">Rendered Output</span>
                <div className="min-h-[260px] flex-1 overflow-auto rounded-md border border-border bg-muted/25 p-4">
                  <TemplatePreviewOutput
                    channel={channel}
                    previewError={previewError}
                    previewResult={previewResult}
                    isPreviewing={previewMutation.isPending}
                  />
                </div>
              </div>
            </CardContent>
          </Card>
        </div>
      </form>

      {template && onRequestDelete ? (
        <FormSection
          title="Danger Zone"
          description="Permanently delete this notification template. Events will fall back to default system formatting."
        >
          <div className="flex flex-col gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="space-y-0.5">
              <p className="text-sm font-medium text-foreground">Delete template</p>
              <p className="text-xs text-muted-foreground">
                Remove <strong className="text-foreground">{template.name}</strong> (
                <code className="font-mono text-foreground">{template.event_type}</code> ·{' '}
                {template.channel}).
              </p>
            </div>
            <Button
              type="button"
              variant="destructive"
              size="sm"
              className="shrink-0 gap-1.5"
              onClick={() => onRequestDelete(template)}
            >
              <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
              Delete Template
            </Button>
          </div>
        </FormSection>
      ) : null}
    </div>
  );
}

// ─── Destructive Confirmation Dialog ─────────────────────────────────────────

export interface DeleteTemplateDialogProps {
  readonly ctx: NotificationConfigContext;
  readonly template: NotificationTemplate | null;
  readonly onOpenChange: (open: boolean) => void;
  readonly onDeleted: () => void;
}

export function DeleteTemplateDialog({
  ctx,
  template,
  onOpenChange,
  onDeleted,
}: DeleteTemplateDialogProps) {
  const deleteMutation = useDeleteTemplate(ctx);

  const handleConfirm = (): void => {
    if (!template) return;
    deleteMutation.mutate(template.id, {
      onSuccess: (result) => {
        if (!result.ok) {
          toast.error(result.error.message || 'Failed to delete template');
          return;
        }
        toast.success(`Template "${template.name}" deleted`);
        onOpenChange(false);
        onDeleted();
      },
      onError: () => {
        toast.error('Failed to delete template');
      },
    });
  };

  return (
    <ConfirmActionDialog
      open={Boolean(template)}
      onOpenChange={onOpenChange}
      title="Delete Notification Template"
      description={
        <>
          Are you sure you want to delete{' '}
          <strong className="text-foreground">{template?.name}</strong> (
          <code className="font-mono text-foreground">{template?.event_type}</code> on{' '}
          <strong className="text-foreground">{template?.channel}</strong>)? This action cannot be
          undone.
        </>
      }
      confirmLabel="Delete Template"
      isPending={deleteMutation.isPending}
      onConfirm={handleConfirm}
    />
  );
}
