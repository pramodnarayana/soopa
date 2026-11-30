import { Badge } from '@soopa/ui/components/ui/badge';
import { Button } from '@soopa/ui/components/ui/button';
import { FormSection } from '@soopa/ui/components/ui/form-section';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { Loader2, RefreshCw } from 'lucide-react';
import type React from 'react';
import { useMemo, useState } from 'react';
import { CertificateInput } from '../../../components/ui/certificate-input';
import { SubpageBreadcrumb } from '../../../components/ui/subpage-breadcrumb';
import { useToast } from '../../../hooks/use-toast';
import { extractCertificateMaterial } from '../../../utils/certificate';
import {
  useRotateAs2ConnectionCertMutation,
  useTradingPartnersQuery,
} from '../api/tradingPartnerHooks';

export interface RotateRemoteCertPageProps {
  readonly partnerId: string;
  readonly connectionId: string;
  readonly onBack: () => void;
}

export function RotateRemoteCertPage({
  partnerId,
  connectionId,
  onBack,
}: RotateRemoteCertPageProps) {
  const { toast } = useToast();
  const { data: partners = [], isLoading, error, refetch } = useTradingPartnersQuery();
  const rotateMutation = useRotateAs2ConnectionCertMutation();

  const [slot, setSlot] = useState<'SIGNING' | 'ENCRYPTION'>('SIGNING');
  const [certPem, setCertPem] = useState('');

  const partner = useMemo(
    () => partners.find((p) => p.id === partnerId) ?? null,
    [partners, partnerId],
  );
  const connection = useMemo(
    () => partner?.as2_connections.find((c) => c.id === connectionId) ?? null,
    [partner, connectionId],
  );

  const extracted = useMemo(() => extractCertificateMaterial(certPem), [certPem]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!connection) return;
    if (!extracted.hasPublicCert) {
      toast({ title: 'Provide a valid public X.509 certificate PEM', variant: 'destructive' });
      return;
    }

    try {
      await rotateMutation.mutateAsync({
        connectionId: connection.id,
        payload: { cert_pem: extracted.publicCert, slot },
      });
      toast({
        title: `Partner ${slot.toLowerCase()} certificate updated`,
        variant: 'success',
      });
      onBack();
    } catch (err) {
      toast({
        title: 'Failed to update partner certificate',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <SubpageBreadcrumb
        section="Connections"
        title={connection ? `${connection.name} · Rotate Certificate` : 'Rotate Certificate'}
        onBack={onBack}
        actions={
          connection ? (
            <div className="flex items-center gap-2">
              <Badge variant="outline" className="font-mono text-xs font-normal">
                {connection.remote_as2_id}
              </Badge>
              <Badge variant="secondary" className="text-xs font-normal">
                {connection.environment === 'PROD' ? 'Production' : 'Test'}
              </Badge>
            </div>
          ) : null
        }
      />

      {isLoading ? (
        <Skeleton className="h-32 w-full rounded-md" />
      ) : error ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-6 text-sm text-destructive"
        >
          <span>Failed to load connection: {error.message}</span>
          <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
            <RefreshCw aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Retry
          </Button>
        </div>
      ) : !connection ? (
        <div className="space-y-3">
          <p className="text-sm font-medium text-foreground">AS2 connection not found</p>
          <Button type="button" variant="outline" size="sm" onClick={onBack}>
            Back
          </Button>
        </div>
      ) : (
        <form
          id="rotate-remote-cert-form"
          onSubmit={(e) => void handleSubmit(e)}
          className="space-y-6"
        >
          <FormSection
            title="Certificate Slot"
            description="Choose whether this certificate verifies inbound signatures or encrypts outbound payloads. The previous certificate is kept as a fallback during rollover."
          >
            <div
              role="radiogroup"
              aria-label="Certificate slot"
              className="inline-flex items-center rounded-md border border-border bg-muted/50 p-0.5"
            >
              {(
                [
                  { value: 'SIGNING', label: 'Signing' },
                  { value: 'ENCRYPTION', label: 'Encryption' },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  role="radio"
                  aria-checked={slot === opt.value}
                  disabled={rotateMutation.isPending}
                  onClick={() => setSlot(opt.value)}
                  className={`rounded px-3.5 py-1.5 text-xs font-medium transition-colors ${
                    slot === opt.value
                      ? 'bg-background text-foreground shadow-2xs'
                      : 'text-muted-foreground hover:text-foreground'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </FormSection>

          <FormSection
            title="Partner Certificate"
            description="Drag & drop, paste, or upload the partner's X.509 public certificate (.cer or .pem)."
          >
            <CertificateInput
              id="rotate_remote_cert_pem"
              value={certPem}
              onChange={setCertPem}
              mode="certificate"
              heightClass="min-h-[240px]"
              disabled={rotateMutation.isPending}
            />
          </FormSection>

          <div className="flex items-center justify-end gap-2.5 pt-6">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onBack}
              disabled={rotateMutation.isPending}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              size="sm"
              disabled={!extracted.hasPublicCert || rotateMutation.isPending}
            >
              {rotateMutation.isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              Save Certificate
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}
