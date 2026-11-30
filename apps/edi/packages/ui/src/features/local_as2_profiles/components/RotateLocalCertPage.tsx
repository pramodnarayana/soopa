import { Badge } from '@soopa/ui/components/ui/badge';
import { Button } from '@soopa/ui/components/ui/button';
import { FormSection } from '@soopa/ui/components/ui/form-section';
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { Loader2, RefreshCw, Sparkles } from 'lucide-react';
import { useMemo, useState } from 'react';
import { CertificateInput } from '../../../components/ui/certificate-input';
import { useToast } from '../../../hooks/use-toast';
import { extractCertificateMaterial } from '../../../utils/certificate';
import {
  useLocalAs2ProfilesQuery,
  useRotateLocalAs2ProfileCertMutation,
} from '../api/localAs2ProfileHooks';

export interface RotateLocalCertPageProps {
  readonly profileId: string;
  readonly onBack: () => void;
}

export function RotateLocalCertPage({ profileId, onBack }: RotateLocalCertPageProps) {
  const { toast } = useToast();
  const { data: profiles = [], isLoading, error, refetch } = useLocalAs2ProfilesQuery();
  const rotateMutation = useRotateLocalAs2ProfileCertMutation();
  const [pemValue, setPemValue] = useState('');

  const profile = useMemo(
    () => profiles.find((p) => p.id === profileId) ?? null,
    [profiles, profileId],
  );

  const extracted = useMemo(() => extractCertificateMaterial(pemValue), [pemValue]);
  const canSaveUploaded = Boolean(profile) && extracted.hasPublicCert && extracted.hasPrivateKey;

  const handleGenerate = async () => {
    if (!profile) return;
    try {
      await rotateMutation.mutateAsync({
        profileId: profile.id,
        payload: { action: 'generate' },
      });
      toast({ title: 'Certificate generated', variant: 'success' });
      onBack();
    } catch (err) {
      toast({
        title: 'Certificate generation failed',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  const handleSaveUploaded = async () => {
    if (!profile || !canSaveUploaded) return;
    try {
      await rotateMutation.mutateAsync({
        profileId: profile.id,
        payload: {
          action: 'upload',
          public_cert_pem: extracted.publicCert,
          private_key_pem: extracted.privateKey,
        },
      });
      toast({ title: 'Certificate saved', variant: 'success' });
      onBack();
    } catch (err) {
      toast({
        title: 'Certificate update failed',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title="Rotate Certificate"
        backButton={{ label: 'My AS2 Profile', onClick: onBack }}
        actions={
          profile ? (
            <div className="flex items-center gap-2">
              <Badge variant="outline" className="font-mono text-xs font-normal">
                {profile.as2_id}
              </Badge>
              <Badge variant="secondary" className="text-xs font-normal">
                {profile.environment === 'PROD' ? 'Production' : 'Test'}
              </Badge>
            </div>
          ) : null
        }
      />

      {isLoading ? (
        <div className="space-y-6 border-t border-border pt-8">
          <Skeleton className="h-[380px] w-full rounded-md" />
        </div>
      ) : error ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-6 text-sm text-destructive"
        >
          <span>Failed to load station: {error.message}</span>
          <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
            <RefreshCw aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Retry
          </Button>
        </div>
      ) : !profile ? (
        <div className="space-y-3 border-t border-border pt-8">
          <p className="text-sm font-medium text-foreground">AS2 station not found</p>
          <Button type="button" variant="outline" size="sm" onClick={onBack}>
            Back to My AS2 Profile
          </Button>
        </div>
      ) : (
        <div className="space-y-6">
          <FormSection
            title="X.509 Certificate & Key"
            description="Generate a new 2048-bit RSA keypair or upload a PEM bundle. Your previous certificate stays active as a decryption fallback during rollover."
          >
            <CertificateInput
              id="rotate_local_cert_pem"
              value={pemValue}
              onChange={setPemValue}
              mode="keypair"
              heightClass="min-h-[240px]"
              disabled={rotateMutation.isPending}
              extraActions={
                !pemValue.trim() ? (
                  <Button
                    type="button"
                    size="sm"
                    className="h-7 px-2.5 text-xs"
                    disabled={rotateMutation.isPending}
                    onClick={() => void handleGenerate()}
                  >
                    {rotateMutation.isPending ? (
                      <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Sparkles aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
                    )}
                    Generate
                  </Button>
                ) : undefined
              }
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
              type="button"
              size="sm"
              onClick={() => void handleSaveUploaded()}
              disabled={!canSaveUploaded || rotateMutation.isPending}
            >
              {rotateMutation.isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              Save Certificate
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
