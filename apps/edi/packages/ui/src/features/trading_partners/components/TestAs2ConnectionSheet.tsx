import { useClipboardCopy } from '@soopa/ui';
import { Button } from '@soopa/ui/components/ui/button';
import { Label } from '@soopa/ui/components/ui/label';
import {
  Sheet,
  SheetContent,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@soopa/ui/components/ui/sheet';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@soopa/ui/components/ui/tabs';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Copy,
  FileCode2,
  Loader2,
  Send,
  XCircle,
} from 'lucide-react';
import { type JSX, useId, useMemo, useState } from 'react';
import {
  DEFAULT_MAX_UPLOAD_BYTES,
  DropzoneTextarea,
} from '../../../components/ui/dropzone-textarea';
import { useToast } from '../../../hooks/use-toast';
import type { As2Connection, TestAs2ConnectionResponse } from '../types';
import { buildSampleX12TestPayload, inspectAs2TestPayload } from '../utils/as2TestPayload';

export interface TestAs2ConnectionSheetProps {
  readonly connection: As2Connection | null;
  readonly localAs2Id?: string;
  readonly open: boolean;
  readonly isPending: boolean;
  readonly initialResult?: TestAs2ConnectionResponse | null;
  readonly onOpenChange: (open: boolean) => void;
  readonly onSendTest: (
    connectionId: string,
    customPayload?: string,
  ) => Promise<TestAs2ConnectionResponse>;
}

function PayloadCopyButton({
  label,
  value,
}: {
  readonly label: string;
  readonly value: string;
}): JSX.Element {
  const { toast } = useToast();
  const { copied, copyText } = useClipboardCopy(1_800);

  const handleCopy = async () => {
    const ok = await copyText(value);
    if (ok) {
      toast({ title: `${label} copied`, variant: 'success' });
    } else {
      toast({ title: 'Failed to copy to clipboard', variant: 'destructive' });
    }
  };

  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      className="h-7 gap-1.5 px-2.5 text-xs"
      onClick={() => void handleCopy()}
    >
      {copied ? (
        <Check aria-hidden="true" className="h-3.5 w-3.5 text-[var(--status-healthy-fg)]" />
      ) : (
        <Copy aria-hidden="true" className="h-3.5 w-3.5" />
      )}
      <span>{copied ? 'Copied' : 'Copy'}</span>
    </Button>
  );
}

interface TestAs2ConnectionSheetBodyProps {
  readonly connection: As2Connection;
  readonly localAs2Id?: string;
  readonly isPending: boolean;
  readonly initialResult: TestAs2ConnectionResponse | null;
  readonly onOpenChange: (open: boolean) => void;
  readonly onSendTest: (
    connectionId: string,
    customPayload?: string,
  ) => Promise<TestAs2ConnectionResponse>;
}

function TestAs2ConnectionSheetBody({
  connection,
  localAs2Id,
  isPending,
  initialResult,
  onOpenChange,
  onSendTest,
}: TestAs2ConnectionSheetBodyProps): JSX.Element {
  const payloadInputId = useId();
  const [payload, setPayload] = useState('');
  const [result, setResult] = useState<TestAs2ConnectionResponse | null>(initialResult);
  const [requestError, setRequestError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'sent' | 'mdn'>(
    initialResult?.raw_mdn ? 'mdn' : 'sent',
  );

  const payloadStatus = useMemo(() => inspectAs2TestPayload(payload), [payload]);
  const hasCustomPayload = payload.trim().length > 0;

  const handleSubmit = async () => {
    if (isPending) return;
    setRequestError(null);
    if (hasCustomPayload && new TextEncoder().encode(payload).length > DEFAULT_MAX_UPLOAD_BYTES) {
      setRequestError('Custom test payload exceeds 1MB limit.');
      return;
    }
    try {
      const response = await onSendTest(connection.id, hasCustomPayload ? payload : undefined);
      setResult(response);
      setActiveTab(response.raw_mdn ? 'mdn' : 'sent');
    } catch (err) {
      setResult(null);
      setRequestError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleInsertSample = () => {
    setRequestError(null);
    setPayload(buildSampleX12TestPayload(connection.remote_as2_id, localAs2Id));
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <SheetHeader className="border-b border-border px-6 py-4 pr-12 text-left">
        <SheetTitle>Test AS2 Connection</SheetTitle>
      </SheetHeader>

      <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
        <div className="space-y-2">
          <Label htmlFor={payloadInputId} className="text-sm font-medium text-foreground">
            Payload
          </Label>

          <DropzoneTextarea
            id={payloadInputId}
            value={payload}
            onChange={setPayload}
            disabled={isPending}
            heightClass="min-h-[240px]"
            placeholder="Paste X12, EDIFACT, JSON, or XML..."
            emptyHint="Drop file or paste"
            accept=".edi,.x12,.txt,.dat,.json,.xml"
            status={payloadStatus}
            fileLimitErrorMessage="File exceeds 1MB limit."
            extraActions={
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-7 gap-1.5 px-2.5 text-xs"
                disabled={isPending}
                onClick={handleInsertSample}
              >
                <FileCode2 aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Insert Sample 204</span>
              </Button>
            }
          />
        </div>

        {requestError ? (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-md border border-[var(--status-critical-border)] bg-[var(--status-critical-bg)] px-3.5 py-2.5 text-sm text-[var(--status-critical-fg)]"
          >
            <AlertCircle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
            <p className="min-w-0 break-words text-xs font-medium">{requestError}</p>
          </div>
        ) : null}

        {result ? (
          <div className="space-y-3 rounded-lg border border-border bg-muted/20 p-3.5">
            <div
              role="status"
              className={`flex items-start justify-between gap-3 rounded-md border px-3 py-2.5 text-sm ${
                result.success
                  ? 'border-[var(--status-healthy-border)] bg-[var(--status-healthy-bg)] text-[var(--status-healthy-fg)]'
                  : 'border-[var(--status-critical-border)] bg-[var(--status-critical-bg)] text-[var(--status-critical-fg)]'
              }`}
            >
              <div className="flex min-w-0 items-start gap-2">
                {result.success ? (
                  <CheckCircle2 aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                ) : (
                  <XCircle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                )}
                <div className="min-w-0 space-y-0.5">
                  <p className="font-semibold">{result.success ? 'Delivered' : 'Failed'}</p>
                  {(
                    result.success
                      ? (result.mdn_disposition ?? result.reason)
                      : (result.reason ?? result.mdn_disposition)
                  ) ? (
                    <p className="break-words text-xs opacity-90">
                      {result.success
                        ? (result.mdn_disposition ?? result.reason)
                        : (result.reason ?? result.mdn_disposition)}
                    </p>
                  ) : null}
                </div>
              </div>
            </div>

            {result.sent_payload || result.raw_mdn ? (
              <Tabs
                value={activeTab}
                onValueChange={(next) => setActiveTab(next === 'mdn' ? 'mdn' : 'sent')}
                className="w-full"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <TabsList className="h-8">
                    <TabsTrigger value="sent" className="text-xs" disabled={!result.sent_payload}>
                      Sent Payload
                    </TabsTrigger>
                    <TabsTrigger value="mdn" className="text-xs" disabled={!result.raw_mdn}>
                      Raw MDN
                    </TabsTrigger>
                  </TabsList>

                  {activeTab === 'sent' && result.sent_payload ? (
                    <PayloadCopyButton label="Sent payload" value={result.sent_payload} />
                  ) : null}
                  {activeTab === 'mdn' && result.raw_mdn ? (
                    <PayloadCopyButton label="Raw MDN" value={result.raw_mdn} />
                  ) : null}
                </div>

                {result.sent_payload ? (
                  <TabsContent value="sent" className="mt-2">
                    <pre className="max-h-64 overflow-auto rounded-md border border-border bg-background p-3 font-mono text-xs leading-relaxed text-foreground">
                      {result.sent_payload}
                    </pre>
                  </TabsContent>
                ) : null}

                {result.raw_mdn ? (
                  <TabsContent value="mdn" className="mt-2">
                    <pre className="max-h-64 overflow-auto rounded-md border border-border bg-background p-3 font-mono text-xs leading-relaxed text-foreground">
                      {result.raw_mdn}
                    </pre>
                  </TabsContent>
                ) : null}
              </Tabs>
            ) : null}
          </div>
        ) : null}
      </div>

      <SheetFooter className="border-t border-border bg-muted/20 px-6 py-4">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={isPending}
          onClick={() => onOpenChange(false)}
        >
          Close
        </Button>
        <Button type="button" size="sm" disabled={isPending} onClick={() => void handleSubmit()}>
          {isPending ? (
            <>
              <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              <span>Sending...</span>
            </>
          ) : (
            <>
              <Send aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              <span>Send</span>
            </>
          )}
        </Button>
      </SheetFooter>
    </div>
  );
}

/**
 * Right-side drawer for testing an AS2 connection with optional custom EDI/file payloads.
 */
export function TestAs2ConnectionSheet({
  connection,
  localAs2Id,
  open,
  isPending,
  initialResult = null,
  onOpenChange,
  onSendTest,
}: TestAs2ConnectionSheetProps): JSX.Element {
  const handleOpenChange = (nextOpen: boolean) => {
    if (!nextOpen && isPending) return;
    onOpenChange(nextOpen);
  };

  return (
    <Sheet open={open} onOpenChange={handleOpenChange}>
      <SheetContent
        side="right"
        closeDisabled={isPending}
        aria-describedby={undefined}
        className="flex w-full flex-col gap-0 p-0 sm:max-w-[920px]"
        onEscapeKeyDown={(e) => {
          if (isPending) e.preventDefault();
        }}
        onPointerDownOutside={(e) => {
          if (isPending) e.preventDefault();
        }}
        onInteractOutside={(e) => {
          if (isPending) e.preventDefault();
        }}
      >
        {open && connection ? (
          <TestAs2ConnectionSheetBody
            key={connection.id}
            connection={connection}
            localAs2Id={localAs2Id}
            isPending={isPending}
            initialResult={initialResult}
            onOpenChange={handleOpenChange}
            onSendTest={onSendTest}
          />
        ) : null}
      </SheetContent>
    </Sheet>
  );
}
