import { Input } from '@soopa/ui/components/ui/input';
import { Label } from '@soopa/ui/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui/components/ui/select';
import { Switch } from '@soopa/ui/components/ui/switch';
import { useMemo } from 'react';
import type { EdiEnvelopeStandard } from '../types';
import type { EdiEnvelopeDraft } from '../utils/envelopeDraft';
import {
  EDI_VERSIONS_BY_STANDARD,
  EDIFACT_QUALIFIERS,
  EDIFACT_SEGMENT_TERMINATORS,
  EDIFACT_SYNTAX_IDENTIFIERS,
  formatEdiEnvelopePreview,
  X12_QUALIFIERS,
  X12_SEGMENT_TERMINATORS,
} from '../utils/envelopePreview';

export interface EdiEnvelopeFormFieldsProps {
  readonly draft: EdiEnvelopeDraft;
  readonly onChange: (next: EdiEnvelopeDraft) => void;
  readonly partnerName?: string;
  readonly transactionType?: string;
  readonly showDelimiters?: boolean;
  readonly autoFocusName?: boolean;
  readonly disabled?: boolean;
  readonly idPrefix?: string;
}

export function EdiEnvelopeFormFields({
  draft,
  onChange,
  partnerName,
  transactionType = '*',
  showDelimiters = false,
  autoFocusName = false,
  disabled = false,
  idPrefix = 'env',
}: EdiEnvelopeFormFieldsProps) {
  const versionOptions = EDI_VERSIONS_BY_STANDARD[draft.standard];

  const handleStandardSwitch = (nextStd: EdiEnvelopeStandard) => {
    if (nextStd === draft.standard) return;
    const nextVersions = EDI_VERSIONS_BY_STANDARD[nextStd];
    const nextSenderQual =
      nextStd === 'EDIFACT'
        ? EDIFACT_QUALIFIERS.some((q) => q.value === draft.senderQualifier)
          ? draft.senderQualifier
          : '14'
        : X12_QUALIFIERS.some((q) => q.value === draft.senderQualifier)
          ? draft.senderQualifier
          : 'ZZ';
    const nextReceiverQual =
      nextStd === 'EDIFACT'
        ? EDIFACT_QUALIFIERS.some((q) => q.value === draft.receiverQualifier)
          ? draft.receiverQualifier
          : '14'
        : X12_QUALIFIERS.some((q) => q.value === draft.receiverQualifier)
          ? draft.receiverQualifier
          : 'ZZ';

    onChange({
      ...draft,
      standard: nextStd,
      version: nextVersions[0] ?? (nextStd === 'EDIFACT' ? 'D96A' : '004010'),
      senderQualifier: nextSenderQual,
      receiverQualifier: nextReceiverQual,
      syntaxIdentifier: draft.syntaxIdentifier || 'UNOA:3',
      segmentTerminator: nextStd === 'EDIFACT' ? "'" : '~',
      elementSeparator: nextStd === 'EDIFACT' ? '+' : '*',
      subelementSeparator: nextStd === 'EDIFACT' ? ':' : '>',
    });
  };

  const preview = useMemo(
    () =>
      formatEdiEnvelopePreview({
        standard: draft.standard,
        version: draft.version,
        usageIndicator: draft.usageIndicator,
        syntaxIdentifier: draft.standard === 'EDIFACT' ? draft.syntaxIdentifier : null,
        interchangeSenderQualifier: draft.senderQualifier,
        interchangeSenderId: draft.senderId,
        interchangeReceiverQualifier: draft.receiverQualifier,
        interchangeReceiverId: draft.receiverId,
        gsSenderId:
          draft.standard === 'X12' ? (draft.gsSameAsIsa ? draft.senderId : draft.gsSenderId) : null,
        gsReceiverId:
          draft.standard === 'X12'
            ? draft.gsSameAsIsa
              ? draft.receiverId
              : draft.gsReceiverId
            : null,
        transactionType,
        segmentTerminator: draft.segmentTerminator,
        elementSeparator: draft.elementSeparator,
        subelementSeparator: draft.subelementSeparator,
      }),
    [draft, transactionType],
  );

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-6">
        <div className="flex flex-col items-start gap-2">
          <Label className="text-xs font-medium text-foreground">EDI Standard</Label>
          <div
            role="radiogroup"
            aria-label="EDI Standard"
            className="inline-flex items-center rounded-md border border-border bg-muted/50 p-0.5"
          >
            {(
              [
                { value: 'X12', label: 'ANSI X12' },
                { value: 'EDIFACT', label: 'EDIFACT' },
              ] as const
            ).map((opt) => (
              <button
                key={opt.value}
                type="button"
                role="radio"
                aria-checked={draft.standard === opt.value}
                disabled={disabled}
                onClick={() => handleStandardSwitch(opt.value)}
                className={`rounded px-4 py-1.5 text-xs font-medium transition-colors ${
                  draft.standard === opt.value
                    ? 'bg-background text-foreground shadow-2xs'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-col items-start gap-2">
          <Label className="text-xs font-medium text-foreground">Usage Indicator</Label>
          <div
            role="radiogroup"
            aria-label="Interchange usage indicator"
            className="inline-flex items-center rounded-md border border-border bg-muted/50 p-0.5"
          >
            {(
              [
                { value: 'P', label: 'Production (P)' },
                { value: 'T', label: 'Test (T)' },
              ] as const
            ).map((opt) => (
              <button
                key={opt.value}
                type="button"
                role="radio"
                aria-checked={draft.usageIndicator === opt.value}
                disabled={disabled}
                onClick={() => onChange({ ...draft, usageIndicator: opt.value })}
                className={`rounded px-3 py-1.5 text-xs font-medium transition-colors ${
                  draft.usageIndicator === opt.value
                    ? 'bg-background text-foreground shadow-2xs'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-12">
        <div className="space-y-1.5 sm:col-span-8">
          <Label htmlFor={`${idPrefix}_name`}>Envelope Name *</Label>
          <Input
            id={`${idPrefix}_name`}
            autoFocus={autoFocusName}
            value={draft.name}
            onChange={(e) => onChange({ ...draft, name: e.target.value })}
            placeholder={
              partnerName
                ? `${partnerName} Outbound ${draft.standard}`
                : `Primary Outbound ${draft.standard}`
            }
            disabled={disabled}
            required
          />
        </div>

        <div className="space-y-1.5 sm:col-span-4">
          <Label htmlFor={`${idPrefix}_version`}>
            {draft.standard === 'X12' ? 'X12 Version *' : 'EDIFACT Release *'}
          </Label>
          <Select
            value={draft.version}
            onValueChange={(v) => onChange({ ...draft, version: v })}
            disabled={disabled}
          >
            <SelectTrigger id={`${idPrefix}_version`}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {!versionOptions.includes(draft.version) ? (
                <SelectItem value={draft.version}>{draft.version}</SelectItem>
              ) : null}
              {versionOptions.map((v) => (
                <SelectItem key={v} value={v}>
                  {v}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      {draft.standard === 'X12' ? (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-12">
            <div className="space-y-1.5 sm:col-span-5">
              <Label htmlFor={`${idPrefix}_isa_sq`}>ISA05 Sender Qualifier</Label>
              <Select
                value={draft.senderQualifier}
                onValueChange={(v) => onChange({ ...draft, senderQualifier: v })}
                disabled={disabled}
              >
                <SelectTrigger id={`${idPrefix}_isa_sq`}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {!X12_QUALIFIERS.some((q) => q.value === draft.senderQualifier) ? (
                    <SelectItem value={draft.senderQualifier}>{draft.senderQualifier}</SelectItem>
                  ) : null}
                  {X12_QUALIFIERS.map((q) => (
                    <SelectItem key={q.value} value={q.value}>
                      {q.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5 sm:col-span-7">
              <Label htmlFor={`${idPrefix}_isa_sid`}>ISA06 Sender ID *</Label>
              <Input
                id={`${idPrefix}_isa_sid`}
                value={draft.senderId}
                onChange={(e) => onChange({ ...draft, senderId: e.target.value })}
                placeholder="e.g. GLTP"
                className="font-mono text-xs uppercase"
                disabled={disabled}
                required
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-12">
            <div className="space-y-1.5 sm:col-span-5">
              <Label htmlFor={`${idPrefix}_isa_rq`}>ISA07 Receiver Qualifier</Label>
              <Select
                value={draft.receiverQualifier}
                onValueChange={(v) => onChange({ ...draft, receiverQualifier: v })}
                disabled={disabled}
              >
                <SelectTrigger id={`${idPrefix}_isa_rq`}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {!X12_QUALIFIERS.some((q) => q.value === draft.receiverQualifier) ? (
                    <SelectItem value={draft.receiverQualifier}>
                      {draft.receiverQualifier}
                    </SelectItem>
                  ) : null}
                  {X12_QUALIFIERS.map((q) => (
                    <SelectItem key={q.value} value={q.value}>
                      {q.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5 sm:col-span-7">
              <Label htmlFor={`${idPrefix}_isa_rid`}>ISA08 Receiver ID *</Label>
              <Input
                id={`${idPrefix}_isa_rid`}
                value={draft.receiverId}
                onChange={(e) => onChange({ ...draft, receiverId: e.target.value })}
                placeholder="e.g. OPENAS2EDI"
                className="font-mono text-xs uppercase"
                disabled={disabled}
                required
              />
            </div>
          </div>

          <div className="space-y-3 border-t border-border pt-4">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-foreground">Functional Group (GS)</span>
              <div className="flex items-center gap-2">
                <Label
                  htmlFor={`${idPrefix}_gs_same`}
                  className="text-xs font-normal text-muted-foreground"
                >
                  Same as ISA IDs
                </Label>
                <Switch
                  id={`${idPrefix}_gs_same`}
                  checked={draft.gsSameAsIsa}
                  onCheckedChange={(checked) =>
                    onChange({
                      ...draft,
                      gsSameAsIsa: checked,
                      gsSenderId: !checked && !draft.gsSenderId ? draft.senderId : draft.gsSenderId,
                      gsReceiverId:
                        !checked && !draft.gsReceiverId ? draft.receiverId : draft.gsReceiverId,
                    })
                  }
                  disabled={disabled}
                />
              </div>
            </div>

            {!draft.gsSameAsIsa ? (
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor={`${idPrefix}_gs_sid`}>GS02 Sender ID *</Label>
                  <Input
                    id={`${idPrefix}_gs_sid`}
                    value={draft.gsSenderId}
                    onChange={(e) => onChange({ ...draft, gsSenderId: e.target.value })}
                    className="font-mono text-xs uppercase"
                    disabled={disabled}
                    required
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor={`${idPrefix}_gs_rid`}>GS03 Receiver ID *</Label>
                  <Input
                    id={`${idPrefix}_gs_rid`}
                    value={draft.gsReceiverId}
                    onChange={(e) => onChange({ ...draft, gsReceiverId: e.target.value })}
                    className="font-mono text-xs uppercase"
                    disabled={disabled}
                    required
                  />
                </div>
              </div>
            ) : null}

            {showDelimiters ? (
              <div className="grid grid-cols-1 gap-3 pt-1 sm:grid-cols-3">
                <div className="space-y-1.5">
                  <Label htmlFor={`${idPrefix}_seg_term`}>Segment Terminator</Label>
                  <Select
                    value={draft.segmentTerminator}
                    onValueChange={(v) => onChange({ ...draft, segmentTerminator: v })}
                    disabled={disabled}
                  >
                    <SelectTrigger id={`${idPrefix}_seg_term`} className="font-mono text-xs">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {!X12_SEGMENT_TERMINATORS.some((t) => t.value === draft.segmentTerminator) &&
                      draft.segmentTerminator ? (
                        <SelectItem value={draft.segmentTerminator} className="font-mono text-xs">
                          {JSON.stringify(draft.segmentTerminator)}
                        </SelectItem>
                      ) : null}
                      {X12_SEGMENT_TERMINATORS.map((t) => (
                        <SelectItem key={t.value} value={t.value} className="font-mono text-xs">
                          {t.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor={`${idPrefix}_el_sep`}>Element Sep.</Label>
                  <Input
                    id={`${idPrefix}_el_sep`}
                    value={draft.elementSeparator}
                    onChange={(e) => onChange({ ...draft, elementSeparator: e.target.value })}
                    className="font-mono text-xs"
                    disabled={disabled}
                    maxLength={1}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor={`${idPrefix}_sub_sep`}>Subelement Sep.</Label>
                  <Input
                    id={`${idPrefix}_sub_sep`}
                    value={draft.subelementSeparator}
                    onChange={(e) => onChange({ ...draft, subelementSeparator: e.target.value })}
                    className="font-mono text-xs"
                    disabled={disabled}
                    maxLength={1}
                  />
                </div>
              </div>
            ) : null}
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="space-y-1.5 sm:max-w-xs">
            <Label htmlFor={`${idPrefix}_edifact_syntax`}>UNB Syntax Identifier *</Label>
            <Select
              value={draft.syntaxIdentifier}
              onValueChange={(v) => onChange({ ...draft, syntaxIdentifier: v })}
              disabled={disabled}
            >
              <SelectTrigger id={`${idPrefix}_edifact_syntax`}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {!EDIFACT_SYNTAX_IDENTIFIERS.some((s) => s.value === draft.syntaxIdentifier) ? (
                  <SelectItem value={draft.syntaxIdentifier}>{draft.syntaxIdentifier}</SelectItem>
                ) : null}
                {EDIFACT_SYNTAX_IDENTIFIERS.map((s) => (
                  <SelectItem key={s.value} value={s.value}>
                    {s.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-12">
            <div className="space-y-1.5 sm:col-span-5">
              <Label htmlFor={`${idPrefix}_unb_sq`}>UNB Sender Qualifier</Label>
              <Select
                value={draft.senderQualifier}
                onValueChange={(v) => onChange({ ...draft, senderQualifier: v })}
                disabled={disabled}
              >
                <SelectTrigger id={`${idPrefix}_unb_sq`}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {!EDIFACT_QUALIFIERS.some((q) => q.value === draft.senderQualifier) ? (
                    <SelectItem value={draft.senderQualifier}>{draft.senderQualifier}</SelectItem>
                  ) : null}
                  {EDIFACT_QUALIFIERS.map((q) => (
                    <SelectItem key={q.value} value={q.value}>
                      {q.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5 sm:col-span-7">
              <Label htmlFor={`${idPrefix}_unb_sid`}>UNB Sender ID *</Label>
              <Input
                id={`${idPrefix}_unb_sid`}
                value={draft.senderId}
                onChange={(e) => onChange({ ...draft, senderId: e.target.value })}
                placeholder="e.g. 5012345678900 (EAN/GLN)"
                className="font-mono text-xs uppercase"
                disabled={disabled}
                required
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-12">
            <div className="space-y-1.5 sm:col-span-5">
              <Label htmlFor={`${idPrefix}_unb_rq`}>UNB Receiver Qualifier</Label>
              <Select
                value={draft.receiverQualifier}
                onValueChange={(v) => onChange({ ...draft, receiverQualifier: v })}
                disabled={disabled}
              >
                <SelectTrigger id={`${idPrefix}_unb_rq`}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {!EDIFACT_QUALIFIERS.some((q) => q.value === draft.receiverQualifier) ? (
                    <SelectItem value={draft.receiverQualifier}>
                      {draft.receiverQualifier}
                    </SelectItem>
                  ) : null}
                  {EDIFACT_QUALIFIERS.map((q) => (
                    <SelectItem key={q.value} value={q.value}>
                      {q.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5 sm:col-span-7">
              <Label htmlFor={`${idPrefix}_unb_rid`}>UNB Receiver ID *</Label>
              <Input
                id={`${idPrefix}_unb_rid`}
                value={draft.receiverId}
                onChange={(e) => onChange({ ...draft, receiverId: e.target.value })}
                placeholder="e.g. 5098765432100 (EAN/GLN)"
                className="font-mono text-xs uppercase"
                disabled={disabled}
                required
              />
            </div>
          </div>

          {showDelimiters ? (
            <div className="space-y-1.5 sm:max-w-xs">
              <Label htmlFor={`${idPrefix}_edifact_seg_term`}>Segment Terminator</Label>
              <Select
                value={draft.segmentTerminator}
                onValueChange={(v) => onChange({ ...draft, segmentTerminator: v })}
                disabled={disabled}
              >
                <SelectTrigger id={`${idPrefix}_edifact_seg_term`} className="font-mono text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {!EDIFACT_SEGMENT_TERMINATORS.some((t) => t.value === draft.segmentTerminator) &&
                  draft.segmentTerminator ? (
                    <SelectItem value={draft.segmentTerminator} className="font-mono text-xs">
                      {JSON.stringify(draft.segmentTerminator)}
                    </SelectItem>
                  ) : null}
                  {EDIFACT_SEGMENT_TERMINATORS.map((t) => (
                    <SelectItem key={t.value} value={t.value} className="font-mono text-xs">
                      {t.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          ) : null}
        </div>
      )}

      <div className="space-y-1.5">
        <span className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
          Envelope Preview
        </span>
        <pre className="overflow-x-auto rounded-md border border-border bg-background px-3.5 py-2.5 font-mono text-[11px] leading-relaxed text-foreground">
          {preview}
        </pre>
      </div>
    </div>
  );
}
