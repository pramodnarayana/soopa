import { Button } from '@soopa/ui/components/ui/button';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@soopa/ui/components/ui/sheet';
import { Loader2 } from 'lucide-react';
import type React from 'react';
import { useState } from 'react';
import { useToast } from '../../../hooks/use-toast';
import type { TradingPartner } from '../../trading_partners/types';
import { useCreateEdiEnvelopeMutation, useUpdateEdiEnvelopeMutation } from '../api/ediEnvelopesApi';
import type { EdiEnvelopeItem } from '../types';
import {
  createEmptyEnvelopeDraft,
  type EdiEnvelopeDraft,
  envelopeDraftFromItem,
  validateAndBuildEnvelopeFields,
} from '../utils/envelopeDraft';
import { EdiEnvelopeFormFields } from './EdiEnvelopeFormFields';

export interface EnvelopeSheetProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly partner: TradingPartner;
  readonly envelope?: EdiEnvelopeItem | null;
  readonly transactionType?: string;
  readonly onSaved: (saved: EdiEnvelopeItem) => void;
}

export function EnvelopeSheet({
  open,
  onOpenChange,
  partner,
  envelope = null,
  transactionType = '*',
  onSaved,
}: EnvelopeSheetProps) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-2xl">
        {open ? (
          <EnvelopeSheetBody
            key={envelope?.id ?? `new-envelope-${partner.id}`}
            partner={partner}
            envelope={envelope}
            transactionType={transactionType}
            onClose={() => onOpenChange(false)}
            onSaved={onSaved}
          />
        ) : null}
      </SheetContent>
    </Sheet>
  );
}

interface EnvelopeSheetBodyProps {
  readonly partner: TradingPartner;
  readonly envelope: EdiEnvelopeItem | null;
  readonly transactionType: string;
  readonly onClose: () => void;
  readonly onSaved: (saved: EdiEnvelopeItem) => void;
}

function EnvelopeSheetBody({
  partner,
  envelope,
  transactionType,
  onClose,
  onSaved,
}: EnvelopeSheetBodyProps) {
  const { toast } = useToast();
  const createEnvelope = useCreateEdiEnvelopeMutation();
  const updateEnvelope = useUpdateEdiEnvelopeMutation();

  const [draft, setDraft] = useState<EdiEnvelopeDraft>(() =>
    envelope ? envelopeDraftFromItem(envelope) : createEmptyEnvelopeDraft(partner.name),
  );

  const isEdit = envelope !== null;
  const isSaving = createEnvelope.isPending || updateEnvelope.isPending;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    e.stopPropagation();

    const built = validateAndBuildEnvelopeFields(draft, partner.name);
    if (!built.ok) {
      toast({ title: built.error, variant: 'destructive' });
      return;
    }

    try {
      const saved = envelope
        ? await updateEnvelope.mutateAsync({
            envelopeId: envelope.id,
            payload: built.payload,
          })
        : await createEnvelope.mutateAsync({
            trading_partner_id: partner.id,
            ...built.payload,
          });
      toast({
        title: isEdit ? `Updated "${saved.name}"` : `Created "${saved.name}"`,
        variant: 'success',
      });
      onSaved(saved);
      onClose();
    } catch (err) {
      toast({
        title: isEdit ? 'Update failed' : 'Create failed',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  return (
    <form onSubmit={(e) => void handleSubmit(e)} className="flex min-h-0 flex-1 flex-col">
      <SheetHeader className="border-b border-border px-6 py-4 pr-12 text-left">
        <SheetTitle>{isEdit ? `Edit "${envelope.name}"` : 'Create Outbound Envelope'}</SheetTitle>
        <SheetDescription>
          Configure X12 ISA/GS or EDIFACT UNB interchange identifiers and wire terminators for{' '}
          {partner.name}.
        </SheetDescription>
      </SheetHeader>

      <div className="flex-1 overflow-y-auto px-6 py-5">
        <EdiEnvelopeFormFields
          draft={draft}
          onChange={setDraft}
          partnerName={partner.name}
          transactionType={transactionType}
          showDelimiters
          autoFocusName={!isEdit}
          disabled={isSaving}
          idPrefix="sheet_env"
        />
      </div>

      <SheetFooter className="border-t border-border bg-muted/20 px-6 py-4">
        <Button type="button" variant="outline" size="sm" onClick={onClose} disabled={isSaving}>
          Cancel
        </Button>
        <Button type="submit" size="sm" disabled={isSaving}>
          {isSaving ? (
            <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
          ) : null}
          {isEdit ? 'Save Envelope' : 'Create Envelope'}
        </Button>
      </SheetFooter>
    </form>
  );
}
