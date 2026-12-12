import { useClipboardCopy } from '@soopa/ui';
import { Badge } from '@soopa/ui/components/ui/badge';
import { Button } from '@soopa/ui/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@soopa/ui/components/ui/card';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui/components/ui/select';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Download,
  FileCode2,
  FileJson,
  Pencil,
  Send,
  Server,
  X,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import { CodeViewer } from '../../../components/ui/code-viewer';
import { EdiEditorPane } from '../../../components/ui/edi-editor-pane';
import { useToast } from '../../../hooks/use-toast';
import { EdiDocumentViewer } from '../../edi_document/EdiDocumentViewer';
import type { EdiDocumentMetadataHint } from '../../edi_document/types';
import type { AckReceiptItem, EdiJsonDetail, TransactionDetailResponse } from '../types';
import {
  downloadTextFile,
  extractBusinessReferenceFromMetadata,
  extractPublicBusinessMetadata,
  formatByteSize,
  formatUtcTimestamp,
  getDetailDirection,
  getTransactionDocLabel,
  type TransactionDetailTab,
} from '../utils/transactionFormatters';

function DocumentSelectorBar({
  jsons,
  selectedIndex,
  onSelectIndex,
}: {
  readonly jsons: readonly EdiJsonDetail[];
  readonly selectedIndex: number;
  readonly onSelectIndex: (index: number) => void;
}) {
  if (jsons.length <= 1) return null;

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-muted/40 px-3.5 py-2.5">
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        <Badge variant="secondary" className="font-mono text-[11px]">
          {jsons.length} documents in interchange
        </Badge>
        <span>
          Inspecting document {selectedIndex + 1} of {jsons.length}
        </span>
      </div>
      <Select value={String(selectedIndex)} onValueChange={(val) => onSelectIndex(Number(val))}>
        <SelectTrigger className="h-8 w-[260px] bg-background text-xs">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {jsons.map((doc, idx) => {
            const ref = extractBusinessReferenceFromMetadata(doc.business_metadata);
            const label = [
              `#${idx + 1}`,
              doc.transaction_type ?? 'EDI',
              ref ? `· ${ref}` : null,
              doc.account_name ? `(${doc.account_name})` : null,
            ]
              .filter(Boolean)
              .join(' ');
            return (
              <SelectItem key={doc.id} value={String(idx)} className="text-xs">
                {label}
              </SelectItem>
            );
          })}
        </SelectContent>
      </Select>
    </div>
  );
}

export function SummaryArtifactTab({
  detail,
  selectedDocIndex,
  onSelectDocIndex,
  onSwitchTab,
}: {
  readonly detail: TransactionDetailResponse;
  readonly selectedDocIndex: number;
  readonly onSelectDocIndex: (index: number) => void;
  readonly onSwitchTab: (tab: TransactionDetailTab) => void;
}) {
  const jsons = detail.edi_json;
  const activeDoc = jsons[selectedDocIndex] ?? jsons[0] ?? null;
  const metadataEntries = extractPublicBusinessMetadata(activeDoc?.business_metadata);
  const viewerStandard = activeDoc?.standard ?? detail.edi_message?.format_standard ?? null;
  const viewerVersion = detail.edi_message?.envelope_version ?? null;
  const viewerTransactionType =
    activeDoc?.transaction_type ?? detail.edi_message?.transaction_type ?? null;
  const viewerMetadata = useMemo<EdiDocumentMetadataHint>(
    () => ({
      standard: viewerStandard,
      version: viewerVersion,
      transactionType: viewerTransactionType,
    }),
    [viewerStandard, viewerVersion, viewerTransactionType],
  );

  if (!activeDoc) {
    return (
      <Card>
        <CardContent className="flex flex-col items-center justify-center gap-3 py-12 text-center">
          <FileCode2 aria-hidden="true" className="h-8 w-8 text-muted-foreground/50" />
          <div className="space-y-1">
            <p className="text-sm font-medium text-foreground">
              Structured document summary unavailable
            </p>
            <p className="max-w-md text-xs text-muted-foreground">
              This transaction has not been parsed into JSON yet or failed during raw EDI
              transformation. Inspect the Raw EDI payload to diagnose or correct it.
            </p>
          </div>
          {detail.edi_message?.edi_data ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => onSwitchTab('raw_edi')}
            >
              Inspect Raw EDI
            </Button>
          ) : null}
        </CardContent>
      </Card>
    );
  }

  const docLabel = getTransactionDocLabel(activeDoc.transaction_type);

  return (
    <div className="space-y-4">
      <DocumentSelectorBar
        jsons={jsons}
        selectedIndex={selectedDocIndex}
        onSelectIndex={onSelectDocIndex}
      />

      {metadataEntries.length > 0 ? (
        <Card>
          <CardHeader className="border-b border-border py-3">
            <div className="flex items-center justify-between gap-2">
              <CardTitle className="text-sm font-medium">Extracted Business Identifiers</CardTitle>
              <div className="flex items-center gap-2">
                {activeDoc.transaction_type ? (
                  <Badge variant="outline" className="font-mono text-xs">
                    {activeDoc.transaction_type}
                    {docLabel ? ` · ${docLabel}` : ''}
                  </Badge>
                ) : null}
                {activeDoc.account_name || activeDoc.account_id ? (
                  <Badge variant="secondary" className="text-xs">
                    {activeDoc.account_name ?? activeDoc.account_id}
                  </Badge>
                ) : null}
              </div>
            </div>
          </CardHeader>
          <CardContent className="grid grid-cols-2 gap-3 p-4 sm:grid-cols-3 lg:grid-cols-4">
            {metadataEntries.map((entry) => (
              <div
                key={entry.key}
                className="rounded-md border border-border bg-muted/30 px-3 py-2"
              >
                <p className="text-[11px] font-medium text-muted-foreground">{entry.label}</p>
                <p
                  className="mt-0.5 truncate font-mono text-xs font-medium text-foreground"
                  title={entry.value}
                >
                  {entry.value}
                </p>
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}

      <Card className="overflow-hidden">
        <CardHeader className="border-b border-border py-3">
          <div className="flex items-center justify-between gap-2">
            <CardTitle className="text-sm font-medium">Human-Readable Document Breakdown</CardTitle>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 gap-1.5 text-xs text-muted-foreground"
              onClick={() => onSwitchTab('json')}
            >
              <FileJson aria-hidden="true" className="h-3.5 w-3.5" />
              View Raw JSON
            </Button>
          </div>
        </CardHeader>
        <CardContent className="p-0">
          {activeDoc.payload ? (
            <div className="max-h-[70vh] overflow-y-auto p-4">
              <EdiDocumentViewer
                data={activeDoc.payload}
                validationErrors={[]}
                metadata={viewerMetadata}
              />
            </div>
          ) : (
            <div className="py-10 text-center text-xs text-muted-foreground">
              No parsed JSON payload available for this document.
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

export function RawEdiArtifactTab({
  detail,
  traceId,
  isEditing,
  onStartEdit,
  onCancelEdit,
  onSubmitModified,
  isSubmitting,
}: {
  readonly detail: TransactionDetailResponse;
  readonly traceId: string;
  readonly isEditing: boolean;
  readonly onStartEdit: () => void;
  readonly onCancelEdit: () => void;
  readonly onSubmitModified: (payload: string) => void;
  readonly isSubmitting: boolean;
}) {
  const { toast } = useToast();
  const msg = detail.edi_message;
  const rawEdi = msg?.edi_data ?? '';
  const [draftEdi, setDraftEdi] = useState(rawEdi);
  const { copied, copyText } = useClipboardCopy(1_800);

  const handleEnterEdit = () => {
    setDraftEdi(rawEdi);
    onStartEdit();
  };

  const handleCopy = async () => {
    if (!rawEdi) return;
    const ok = await copyText(rawEdi);
    if (!ok) {
      toast({
        title: 'Unable to copy Raw EDI',
        description: 'Clipboard permission was denied by the browser.',
        variant: 'destructive',
      });
      return;
    }
    toast({ title: 'Copied Raw EDI to clipboard', variant: 'success' });
  };

  const handleDownload = () => {
    if (!rawEdi) return;
    const filename = msg?.file_name ?? `${traceId}.edi`;
    downloadTextFile(filename, rawEdi, 'text/plain;charset=utf-8');
  };

  if (!msg || !rawEdi) {
    return (
      <Card>
        <CardContent className="flex flex-col items-center justify-center gap-2 py-12 text-center">
          <FileCode2 aria-hidden="true" className="h-8 w-8 text-muted-foreground/50" />
          <p className="text-sm font-medium text-foreground">Raw EDI payload not generated yet</p>
          <p className="max-w-md text-xs text-muted-foreground">
            For outbound transactions, the raw EDI interchange is produced once transformation
            succeeds.
          </p>
        </CardContent>
      </Card>
    );
  }

  const sizeLabel = formatByteSize(msg.file_size_bytes);

  return (
    <Card className="overflow-hidden">
      <CardHeader className="border-b border-border py-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <CardTitle className="text-sm font-medium">Raw EDI Interchange</CardTitle>
            {msg.format_standard ? (
              <Badge variant="outline" className="font-mono text-[11px] uppercase">
                {msg.format_standard}
                {msg.envelope_version ? ` · ${msg.envelope_version}` : ''}
              </Badge>
            ) : null}
            {sizeLabel ? (
              <span className="font-mono text-xs text-muted-foreground">{sizeLabel}</span>
            ) : null}
            {msg.file_name ? (
              <span className="font-mono text-xs text-muted-foreground" title={msg.file_name}>
                {msg.file_name}
              </span>
            ) : null}
          </div>

          <div className="flex items-center gap-1.5">
            {isEditing ? (
              <>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-7 gap-1 text-xs"
                  onClick={onCancelEdit}
                  disabled={isSubmitting}
                >
                  <X aria-hidden="true" className="h-3.5 w-3.5" />
                  Cancel
                </Button>
                <Button
                  type="button"
                  size="sm"
                  className="h-7 gap-1.5 text-xs"
                  disabled={isSubmitting || draftEdi.trim().length === 0}
                  onClick={() => onSubmitModified(draftEdi)}
                >
                  <Send aria-hidden="true" className="h-3.5 w-3.5" />
                  {isSubmitting ? 'Submitting…' : 'Submit & Replay'}
                </Button>
              </>
            ) : (
              <>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-7 gap-1 text-xs"
                  onClick={() => void handleCopy()}
                >
                  {copied ? (
                    <Check aria-hidden="true" className="h-3.5 w-3.5 text-emerald-600" />
                  ) : (
                    <Copy aria-hidden="true" className="h-3.5 w-3.5" />
                  )}
                  <span>{copied ? 'Copied' : 'Copy'}</span>
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-7 gap-1 text-xs"
                  onClick={handleDownload}
                >
                  <Download aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>Download</span>
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-7 gap-1 text-xs"
                  onClick={handleEnterEdit}
                >
                  <Pencil aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>Edit & Replay</span>
                </Button>
              </>
            )}
          </div>
        </div>
      </CardHeader>
      <CardContent className="p-0">
        {isEditing ? (
          <div className="flex h-[520px] flex-col">
            <div className="border-b border-border bg-muted/40 px-4 py-2 text-xs text-muted-foreground">
              Editing creates a new replayed trace linked to{' '}
              <span className="font-mono text-foreground">{traceId}</span>. The original interchange
              remains immutable for audit compliance.
            </div>
            <EdiEditorPane
              value={draftEdi}
              onChange={setDraftEdi}
              language="edi"
              className="flex-1"
            />
          </div>
        ) : (
          <CodeViewer language="edi" height={520} value={rawEdi} />
        )}
      </CardContent>
    </Card>
  );
}

export function JsonArtifactTab({
  detail,
  traceId,
  selectedDocIndex,
  onSelectDocIndex,
  isEditing,
  onStartEdit,
  onCancelEdit,
  onSubmitModified,
  isSubmitting,
}: {
  readonly detail: TransactionDetailResponse;
  readonly traceId: string;
  readonly selectedDocIndex: number;
  readonly onSelectDocIndex: (index: number) => void;
  readonly isEditing: boolean;
  readonly onStartEdit: () => void;
  readonly onCancelEdit: () => void;
  readonly onSubmitModified: (payload: string) => void;
  readonly isSubmitting: boolean;
}) {
  const { toast } = useToast();
  const jsons = detail.edi_json;
  const activeDoc = jsons[selectedDocIndex] ?? jsons[0] ?? null;
  const formattedPayload = activeDoc?.payload ? JSON.stringify(activeDoc.payload, null, 2) : '';
  const [draftJson, setDraftJson] = useState(formattedPayload);
  const { copied, copyText } = useClipboardCopy(1_800);

  // ModifyAndReplayUseCase edits EdiJson when no EdiMessage exists for the trace
  const canEditJsonDirectly = detail.edi_message === null && Boolean(activeDoc?.payload);

  const handleEnterEdit = () => {
    setDraftJson(formattedPayload);
    onStartEdit();
  };

  const handleCopy = async () => {
    if (!formattedPayload) return;
    const ok = await copyText(formattedPayload);
    if (!ok) {
      toast({
        title: 'Unable to copy JSON payload',
        description: 'Clipboard permission was denied by the browser.',
        variant: 'destructive',
      });
      return;
    }
    toast({ title: 'Copied JSON payload to clipboard', variant: 'success' });
  };

  const handleDownload = () => {
    if (!formattedPayload) return;
    downloadTextFile(`${traceId}.json`, formattedPayload, 'application/json;charset=utf-8');
  };

  if (!activeDoc) {
    return (
      <Card>
        <CardContent className="flex flex-col items-center justify-center gap-2 py-12 text-center">
          <FileJson aria-hidden="true" className="h-8 w-8 text-muted-foreground/50" />
          <p className="text-sm font-medium text-foreground">No JSON documents recorded</p>
          <p className="max-w-md text-xs text-muted-foreground">
            JSON documents appear here once inbound EDI is transformed or outbound JSON is ingested.
          </p>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      <DocumentSelectorBar
        jsons={jsons}
        selectedIndex={selectedDocIndex}
        onSelectIndex={onSelectDocIndex}
      />

      <Card className="overflow-hidden">
        <CardHeader className="border-b border-border py-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <CardTitle className="text-sm font-medium">EDI JSON Payload</CardTitle>
              {activeDoc.transaction_type ? (
                <Badge variant="outline" className="font-mono text-[11px]">
                  {activeDoc.transaction_type}
                </Badge>
              ) : null}
              {activeDoc.status ? (
                <Badge variant="secondary" className="font-mono text-[11px]">
                  {activeDoc.status}
                </Badge>
              ) : null}
            </div>
            <div className="flex items-center gap-1.5">
              {isEditing ? (
                <>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="h-7 gap-1 text-xs"
                    onClick={onCancelEdit}
                    disabled={isSubmitting}
                  >
                    <X aria-hidden="true" className="h-3.5 w-3.5" />
                    Cancel
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    className="h-7 gap-1.5 text-xs"
                    disabled={isSubmitting || draftJson.trim().length === 0}
                    onClick={() => onSubmitModified(draftJson)}
                  >
                    <Send aria-hidden="true" className="h-3.5 w-3.5" />
                    {isSubmitting ? 'Submitting…' : 'Submit & Replay'}
                  </Button>
                </>
              ) : (
                <>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="h-7 gap-1 text-xs"
                    onClick={() => void handleCopy()}
                    disabled={!formattedPayload}
                  >
                    {copied ? (
                      <Check aria-hidden="true" className="h-3.5 w-3.5 text-emerald-600" />
                    ) : (
                      <Copy aria-hidden="true" className="h-3.5 w-3.5" />
                    )}
                    <span>{copied ? 'Copied' : 'Copy'}</span>
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="h-7 gap-1 text-xs"
                    onClick={handleDownload}
                    disabled={!formattedPayload}
                  >
                    <Download aria-hidden="true" className="h-3.5 w-3.5" />
                    <span>Download</span>
                  </Button>
                  {canEditJsonDirectly ? (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="h-7 gap-1 text-xs"
                      onClick={handleEnterEdit}
                    >
                      <Pencil aria-hidden="true" className="h-3.5 w-3.5" />
                      <span>Edit & Replay</span>
                    </Button>
                  ) : null}
                </>
              )}
            </div>
          </div>
        </CardHeader>
        <CardContent className="p-0">
          {isEditing ? (
            <div className="flex h-[500px] flex-col">
              <div className="border-b border-border bg-muted/40 px-4 py-2 text-xs text-muted-foreground">
                Submitting creates a new outbound replay trace with your modified JSON payload.
              </div>
              <EdiEditorPane
                value={draftJson}
                onChange={setDraftJson}
                language="json"
                className="flex-1"
              />
            </div>
          ) : (
            <CodeViewer
              language="json"
              height={460}
              value={formattedPayload || 'No JSON payload recorded.'}
            />
          )}
        </CardContent>
      </Card>

      {activeDoc.business_metadata && Object.keys(activeDoc.business_metadata).length > 0 ? (
        <Card className="overflow-hidden">
          <CardHeader className="border-b border-border py-3">
            <CardTitle className="text-sm font-medium">Business Metadata</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            <CodeViewer
              language="json"
              height={220}
              value={JSON.stringify(activeDoc.business_metadata, null, 2)}
            />
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

function AckReceiptsCard({
  acks,
  currentTraceId,
  onTraceClick,
}: {
  readonly acks: readonly AckReceiptItem[];
  readonly currentTraceId?: string | null;
  readonly onTraceClick?: (traceId: string) => void;
}) {
  if (acks.length === 0) return null;

  const uniqueTypes = Array.from(new Set(acks.map((a) => a.type)));

  return (
    <Card>
      <CardHeader className="border-b border-border py-3">
        <CardTitle className="text-sm font-medium">
          Functional Acknowledgments{uniqueTypes.length > 0 ? ` (${uniqueTypes.join(' / ')})` : ''}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4 p-4">
        {acks.map((ack) => {
          const isSent = ack.status === 'SENT' || ack.status === 'RECEIVED';
          const isFailed = ack.status === 'FAILED';
          const targetTraceId =
            ack.ack_trace_id && ack.ack_trace_id !== currentTraceId
              ? ack.ack_trace_id
              : ack.trace_id !== currentTraceId
                ? ack.trace_id
                : null;
          const targetTraceLabel =
            ack.ack_trace_id && ack.ack_trace_id !== currentTraceId
              ? `View ${ack.type} Trace`
              : ack.direction === 'INBOUND'
                ? 'View Outbound Trace'
                : 'View Inbound Trace';

          return (
            <div key={ack.id} className="space-y-3 rounded-md border border-border p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <Badge variant="secondary" className="font-mono text-[11px]">
                    {ack.type} · {ack.direction}
                  </Badge>
                  <Badge
                    variant="outline"
                    className={`font-mono text-[11px] ${
                      isSent
                        ? 'border-[var(--status-healthy-border)] bg-[var(--status-healthy-bg)] text-[var(--status-healthy-fg)]'
                        : isFailed
                          ? 'border-destructive/30 bg-destructive/10 text-destructive'
                          : 'border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[var(--status-warning-fg)]'
                    }`}
                  >
                    {ack.status}
                  </Badge>
                  {ack.control_number ? (
                    <span className="font-mono text-muted-foreground">
                      Control #{ack.control_number}
                    </span>
                  ) : null}
                </div>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-[11px] text-muted-foreground">
                    {formatUtcTimestamp(ack.updated_at)}
                  </span>
                  {targetTraceId && onTraceClick ? (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="h-7 px-2.5 text-xs"
                      onClick={() => onTraceClick(targetTraceId)}
                    >
                      {targetTraceLabel}
                    </Button>
                  ) : null}
                </div>
              </div>
              {ack.raw_content ? (
                <div className="overflow-hidden rounded-md border border-border">
                  <CodeViewer language="plaintext" height={160} value={ack.raw_content} />
                </div>
              ) : null}
            </div>
          );
        })}
      </CardContent>
    </Card>
  );
}

export function DeliveryReceiptsArtifactTab({
  detail,
  onTraceClick,
}: {
  readonly detail: TransactionDetailResponse;
  readonly onTraceClick?: (traceId: string) => void;
}) {
  const direction = getDetailDirection(detail);
  const msg = detail.edi_message;
  const gateways = detail.api_gateway;
  const acks = detail.ack_receipts ?? [];

  if (direction === 'OUTBOUND') {
    if (!msg) {
      return (
        <Card>
          <CardContent className="flex flex-col items-center justify-center gap-2 py-12 text-center">
            <Server aria-hidden="true" className="h-8 w-8 text-muted-foreground/50" />
            <p className="text-sm font-medium text-foreground">
              Awaiting outbound transport dispatch
            </p>
            <p className="max-w-md text-xs text-muted-foreground">
              Delivery metadata and AS2 MDN receipts appear here once the transform worker generates
              the EDI interchange and dispatches it to the partner.
            </p>
          </CardContent>
        </Card>
      );
    }

    const transportFields: readonly { readonly label: string; readonly value: string | null }[] = [
      { label: 'Transport', value: msg.connection_type ?? '—' },
      { label: 'Delivery Status', value: msg.status ?? '—' },
      { label: 'Message ID', value: msg.message_id ?? null },
      { label: 'AS2 Sender ID', value: msg.as2_sender_id ?? null },
      { label: 'AS2 Receiver ID', value: msg.as2_receiver_id ?? null },
      { label: 'MDN Mode', value: msg.mdn_mode ?? null },
      { label: 'MDN ID', value: msg.mdn_id ?? null },
      { label: 'Signature', value: msg.signature_algorithm ?? null },
      { label: 'Encryption', value: msg.encryption_algorithm ?? null },
    ].filter((f) => f.value !== null);

    return (
      <div className="space-y-4">
        <Card>
          <CardHeader className="border-b border-border py-3">
            <CardTitle className="text-sm font-medium">
              Partner Transport & Receipt Details
            </CardTitle>
          </CardHeader>
          <CardContent className="grid grid-cols-2 gap-3 p-4 sm:grid-cols-3">
            {transportFields.map((field) => (
              <div
                key={field.label}
                className="rounded-md border border-border bg-muted/30 px-3 py-2"
              >
                <p className="text-[11px] font-medium text-muted-foreground">{field.label}</p>
                <p
                  className="mt-0.5 truncate font-mono text-xs font-medium text-foreground"
                  title={field.value ?? undefined}
                >
                  {field.value}
                </p>
              </div>
            ))}
          </CardContent>
        </Card>

        {msg.mdn_response ? (
          <Card className="overflow-hidden">
            <CardHeader className="border-b border-border py-3">
              <CardTitle className="text-sm font-medium">AS2 MDN Receipt</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              <CodeViewer language="plaintext" height={260} value={msg.mdn_response} />
            </CardContent>
          </Card>
        ) : null}

        {msg.msg_headers && Object.keys(msg.msg_headers).length > 0 ? (
          <Card className="overflow-hidden">
            <CardHeader className="border-b border-border py-3">
              <CardTitle className="text-sm font-medium">Transport Headers</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              <CodeViewer
                language="json"
                height={200}
                value={JSON.stringify(msg.msg_headers, null, 2)}
              />
            </CardContent>
          </Card>
        ) : null}

        <AckReceiptsCard acks={acks} currentTraceId={msg.trace_id} onTraceClick={onTraceClick} />
      </div>
    );
  }

  // Inbound webhook delivery receipts + inbound AS2 transport metadata
  const inboundAcks = acks.filter((ack) => ack.direction === 'INBOUND');
  const isAckTx =
    msg?.transaction_type === '997' ||
    msg?.transaction_type === '999' ||
    msg?.transaction_type === 'CONTRL';
  const isInboundAckCompletedWithoutWebhook =
    gateways.length === 0 &&
    (inboundAcks.length > 0 || (isAckTx && detail.delivery_status === 'COMPLETED'));

  return (
    <div className="space-y-4">
      {gateways.length === 0 ? (
        isInboundAckCompletedWithoutWebhook ? (
          <Card>
            <CardContent className="flex flex-col items-center justify-center gap-2 py-10 text-center">
              {inboundAcks.some((ack) => ack.status === 'FAILED') ? (
                <AlertCircle aria-hidden="true" className="h-8 w-8 text-destructive" />
              ) : (
                <CheckCircle2
                  aria-hidden="true"
                  className="h-8 w-8 text-[var(--status-healthy-fg)]"
                />
              )}
              <p className="text-sm font-medium text-foreground">
                {inboundAcks.length > 0
                  ? 'Functional acknowledgment stored and reconciled'
                  : 'Functional acknowledgment stored without matching outbound interchange'}
              </p>
              <p className="max-w-md text-xs text-muted-foreground">
                No webhook delivery route is configured for {msg?.transaction_type ?? 'this ACK'}.
                {inboundAcks.length > 0
                  ? ' The acknowledgment has been linked to its original outbound interchange below.'
                  : ' No outbound interchange matched the acknowledgment control number.'}
              </p>
            </CardContent>
          </Card>
        ) : (
          <Card>
            <CardContent className="flex flex-col items-center justify-center gap-2 py-12 text-center">
              <Send aria-hidden="true" className="h-8 w-8 text-muted-foreground/50" />
              <p className="text-sm font-medium text-foreground">
                No webhook deliveries recorded yet
              </p>
              <p className="max-w-md text-xs text-muted-foreground">
                Once the inbound EDI document is transformed and matched to an active inbound route,
                webhook delivery attempts and HTTP responses will appear here.
              </p>
            </CardContent>
          </Card>
        )
      ) : (
        gateways.map((gw, idx) => {
          const isPending = gw.status === 'PENDING' || gw.status === 'PENDING_DELIVERY';
          const isSuccess =
            !isPending &&
            gw.http_status_code !== null &&
            gw.http_status_code >= 200 &&
            gw.http_status_code < 300;

          return (
            <Card key={gw.id} className="overflow-hidden">
              <CardHeader className="border-b border-border py-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2.5">
                    {isPending ? (
                      <Clock aria-hidden="true" className="h-4 w-4 shrink-0 text-amber-500" />
                    ) : isSuccess ? (
                      <CheckCircle2
                        aria-hidden="true"
                        className="h-4 w-4 shrink-0 text-emerald-500"
                      />
                    ) : (
                      <AlertCircle
                        aria-hidden="true"
                        className="h-4 w-4 shrink-0 text-destructive"
                      />
                    )}
                    <div className="min-w-0">
                      <p
                        className="truncate font-mono text-xs font-medium text-foreground"
                        title={gw.webhook_url ?? undefined}
                      >
                        {gw.webhook_url ?? `Webhook Delivery #${idx + 1}`}
                      </p>
                      <p className="text-[11px] text-muted-foreground">
                        {formatUtcTimestamp(gw.created_at)}
                      </p>
                    </div>
                  </div>
                  <Badge
                    variant="outline"
                    className={`font-mono text-xs ${
                      isPending
                        ? 'border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[var(--status-warning-fg)]'
                        : isSuccess
                          ? 'border-[var(--status-healthy-border)] bg-[var(--status-healthy-bg)] text-[var(--status-healthy-fg)]'
                          : 'border-destructive/30 bg-destructive/10 text-destructive'
                    }`}
                  >
                    {isPending ? 'PENDING' : `HTTP ${gw.http_status_code ?? 'ERR'}`}
                  </Badge>
                </div>
              </CardHeader>
              <CardContent className="grid grid-cols-1 gap-4 p-4 lg:grid-cols-2">
                <div className="overflow-hidden rounded-md border border-border">
                  <div className="border-b border-border bg-muted/40 px-3 py-1.5 text-[11px] font-medium text-muted-foreground">
                    Request Payload
                  </div>
                  <CodeViewer
                    language="json"
                    height={220}
                    value={
                      gw.payload ? JSON.stringify(gw.payload, null, 2) : 'No payload recorded.'
                    }
                  />
                </div>
                <div className="overflow-hidden rounded-md border border-border">
                  <div className="border-b border-border bg-muted/40 px-3 py-1.5 text-[11px] font-medium text-muted-foreground">
                    Response Body
                  </div>
                  <CodeViewer
                    language="json"
                    height={220}
                    value={gw.response || 'No response body recorded.'}
                  />
                </div>
                {gw.headers && Object.keys(gw.headers).length > 0 ? (
                  <div className="overflow-hidden rounded-md border border-border lg:col-span-2">
                    <div className="border-b border-border bg-muted/40 px-3 py-1.5 text-[11px] font-medium text-muted-foreground">
                      Request Headers
                    </div>
                    <CodeViewer
                      language="json"
                      height={140}
                      value={JSON.stringify(gw.headers, null, 2)}
                    />
                  </div>
                ) : null}
              </CardContent>
            </Card>
          );
        })
      )}

      {msg && (msg.mdn_id || msg.mdn_response || msg.message_id || msg.as2_sender_id) ? (
        <Card>
          <CardHeader className="border-b border-border py-3">
            <CardTitle className="text-sm font-medium">Inbound Transport Metadata</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 p-4">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {msg.message_id ? (
                <div className="rounded-md border border-border bg-muted/30 px-3 py-2">
                  <p className="text-[11px] text-muted-foreground">AS2 Message ID</p>
                  <p className="mt-0.5 truncate font-mono text-xs" title={msg.message_id}>
                    {msg.message_id}
                  </p>
                </div>
              ) : null}
              {msg.mdn_id ? (
                <div className="rounded-md border border-border bg-muted/30 px-3 py-2">
                  <p className="text-[11px] text-muted-foreground">MDN ID</p>
                  <p className="mt-0.5 truncate font-mono text-xs" title={msg.mdn_id}>
                    {msg.mdn_id}
                  </p>
                </div>
              ) : null}
              {msg.signature_algorithm ? (
                <div className="rounded-md border border-border bg-muted/30 px-3 py-2">
                  <p className="text-[11px] text-muted-foreground">Signature</p>
                  <p className="mt-0.5 font-mono text-xs">{msg.signature_algorithm}</p>
                </div>
              ) : null}
              {msg.encryption_algorithm ? (
                <div className="rounded-md border border-border bg-muted/30 px-3 py-2">
                  <p className="text-[11px] text-muted-foreground">Encryption</p>
                  <p className="mt-0.5 font-mono text-xs">{msg.encryption_algorithm}</p>
                </div>
              ) : null}
            </div>
            {msg.mdn_response ? (
              <div className="overflow-hidden rounded-md border border-border">
                <div className="border-b border-border bg-muted/40 px-3 py-1.5 text-[11px] font-medium text-muted-foreground">
                  MDN Receipt
                </div>
                <CodeViewer language="plaintext" height={200} value={msg.mdn_response} />
              </div>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      <AckReceiptsCard
        acks={acks}
        currentTraceId={msg?.trace_id ?? null}
        onTraceClick={onTraceClick}
      />
    </div>
  );
}
