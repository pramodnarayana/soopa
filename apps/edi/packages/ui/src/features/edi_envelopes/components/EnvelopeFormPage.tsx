import { Button } from '@soopa/ui/components/ui/button';
import { FormSection } from '@soopa/ui/components/ui/form-section';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { AlertTriangle, Loader2 } from 'lucide-react';
import type React from 'react';
import { useMemo, useState } from 'react';
import { SubpageBreadcrumb } from '../../../components/ui/subpage-breadcrumb';
import { useToast } from '../../../hooks/use-toast';
import { useTradingPartnersQuery } from '../../trading_partners/api/tradingPartnerHooks';
import type { TradingPartner } from '../../trading_partners/types';
import {
  useCreateEdiEnvelopeMutation,
  useEdiEnvelopesQuery,
  useUpdateEdiEnvelopeMutation,
} from '../api/ediEnvelopesApi';
import type { EdiEnvelopeItem } from '../types';
import {
  createEmptyEnvelopeDraft,
  type EdiEnvelopeDraft,
  envelopeDraftFromItem,
  validateAndBuildEnvelopeFields,
} from '../utils/envelopeDraft';
import { EdiEnvelopeFormFields } from './EdiEnvelopeFormFields';

export interface EnvelopeFormPageProps {
  readonly partnerId: string;
  readonly envelopeId?: string;
  readonly onBack: () => void;
}

export function EnvelopeFormPage({ partnerId, envelopeId, onBack }: EnvelopeFormPageProps) {
  const partnersQuery = useTradingPartnersQuery();
  const envelopesQuery = useEdiEnvelopesQuery(partnerId);

  const partner = useMemo(
    () => (partnersQuery.data ?? []).find((p) => p.id === partnerId) ?? null,
    [partnersQuery.data, partnerId],
  );

  const existingEnvelope = useMemo(
    () =>
      envelopeId
        ? ((envelopesQuery.data ?? []).find(
            (e) => e.id === envelopeId && e.trading_partner_id === partnerId,
          ) ?? null)
        : null,
    [envelopesQuery.data, envelopeId, partnerId],
  );

  const isLoading = partnersQuery.isLoading || (Boolean(envelopeId) && envelopesQuery.isLoading);
  const loadError = partnersQuery.error ?? (envelopeId ? envelopesQuery.error : null);

  if (isLoading) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb
          section="Envelopes"
          title={envelopeId ? 'Edit Outbound Envelope' : 'Add Outbound Envelope'}
          onBack={onBack}
        />
        <Skeleton className="h-56 w-full rounded-md" />
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb
          section="Envelopes"
          title={envelopeId ? 'Edit Outbound Envelope' : 'Add Outbound Envelope'}
          onBack={onBack}
        />
        <div role="alert" className="flex flex-col items-start gap-3">
          <div className="flex items-center gap-2 text-sm font-medium text-destructive">
            <AlertTriangle aria-hidden="true" className="h-4 w-4 shrink-0" />
            <span>{loadError instanceof Error ? loadError.message : 'Failed to load'}</span>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              void partnersQuery.refetch();
              void envelopesQuery.refetch();
            }}
          >
            Retry
          </Button>
        </div>
      </div>
    );
  }

  if (!partner) {
    return null;
  }

  if (envelopeId && !existingEnvelope) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb section="Envelopes" title="Edit Outbound Envelope" onBack={onBack} />
        <div className="space-y-3">
          <p className="text-sm font-medium text-foreground">Outbound envelope not found</p>
          <Button type="button" variant="outline" size="sm" onClick={onBack}>
            Back
          </Button>
        </div>
      </div>
    );
  }

  return (
    <EnvelopeFormContent
      key={existingEnvelope?.id ?? `new-envelope-${partner.id}`}
      partner={partner}
      envelope={existingEnvelope}
      onBack={onBack}
    />
  );
}

function EnvelopeFormContent({
  partner,
  envelope,
  onBack,
}: {
  readonly partner: TradingPartner;
  readonly envelope: EdiEnvelopeItem | null;
  readonly onBack: () => void;
}) {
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
    const built = validateAndBuildEnvelopeFields(draft, partner.name);
    if (!built.ok) {
      toast({ title: built.error, variant: 'destructive' });
      return;
    }

    try {
      if (envelope) {
        await updateEnvelope.mutateAsync({
          envelopeId: envelope.id,
          payload: built.payload,
        });
        toast({ title: `Updated "${built.payload.name}"`, variant: 'success' });
      } else {
        await createEnvelope.mutateAsync({
          trading_partner_id: partner.id,
          ...built.payload,
        });
        toast({ title: `Created "${built.payload.name}"`, variant: 'success' });
      }
      onBack();
    } catch (err) {
      toast({
        title: isEdit ? 'Update failed' : 'Create failed',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <SubpageBreadcrumb
        section="Envelopes"
        title={isEdit ? envelope.name : 'Add Outbound Envelope'}
        onBack={onBack}
        actions={
          <div className="flex items-center gap-2">
            <Button type="button" variant="outline" size="sm" onClick={onBack} disabled={isSaving}>
              Cancel
            </Button>
            <Button type="submit" form="edi-envelope-form" size="sm" disabled={isSaving}>
              {isSaving ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              {isEdit ? 'Save Changes' : 'Create Envelope'}
            </Button>
          </div>
        }
      />

      <form id="edi-envelope-form" onSubmit={(e) => void handleSubmit(e)} className="space-y-6">
        <FormSection title="Envelope Configuration">
          <EdiEnvelopeFormFields
            draft={draft}
            onChange={setDraft}
            partnerName={partner.name}
            showDelimiters
            autoFocusName={!isEdit}
            disabled={isSaving}
            idPrefix="page_env"
          />
        </FormSection>

        <div className="flex items-center justify-end gap-2.5 pt-6">
          <Button type="button" variant="outline" size="sm" onClick={onBack} disabled={isSaving}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={isSaving}>
            {isSaving ? (
              <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : null}
            {isEdit ? 'Save Changes' : 'Create Envelope'}
          </Button>
        </div>
      </form>
    </div>
  );
}
