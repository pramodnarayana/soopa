import { Button } from '@soopa/ui/components/ui/button';
import { FormSection } from '@soopa/ui/components/ui/form-section';
import { Input } from '@soopa/ui/components/ui/input';
import { Label } from '@soopa/ui/components/ui/label';
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui/components/ui/select';
import { Loader2 } from 'lucide-react';
import type React from 'react';
import { useMemo, useState } from 'react';
import { CertificateInput } from '../../../components/ui/certificate-input';
import { useToast } from '../../../hooks/use-toast';
import { extractCertificateMaterial } from '../../../utils/certificate';
import { useCreateLocalAs2ProfileMutation } from '../api/localAs2ProfileHooks';
import type { PartnerEnvironment } from '../types';

export interface CreateLocalProfilePageProps {
  readonly defaultEnvironment?: PartnerEnvironment;
  readonly onBack: () => void;
  readonly onCreated?: (profileId: string) => void;
}

export function CreateLocalProfilePage({
  defaultEnvironment = 'PROD',
  onBack,
  onCreated,
}: CreateLocalProfilePageProps) {
  const { toast } = useToast();
  const createMutation = useCreateLocalAs2ProfileMutation();

  const [name, setName] = useState('');
  const [environment, setEnvironment] = useState<PartnerEnvironment>(defaultEnvironment);
  const [as2Id, setAs2Id] = useState('');
  const [useCustomKeypair, setUseCustomKeypair] = useState(false);
  const [pemValue, setPemValue] = useState('');

  const extracted = useMemo(() => extractCertificateMaterial(pemValue), [pemValue]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      toast({ title: 'Station name is required', variant: 'destructive' });
      return;
    }
    if (useCustomKeypair && (!extracted.hasPublicCert || !extracted.hasPrivateKey)) {
      toast({
        title: 'Provide both certificate and private key PEM',
        variant: 'destructive',
      });
      return;
    }

    try {
      const created = await createMutation.mutateAsync({
        name: name.trim(),
        environment,
        as2_id: as2Id.trim() || undefined,
        public_cert_pem: useCustomKeypair ? extracted.publicCert : undefined,
        private_key_pem: useCustomKeypair ? extracted.privateKey : undefined,
      });
      toast({ title: 'AS2 station created', variant: 'success' });
      if (onCreated) {
        onCreated(created.id);
      } else {
        onBack();
      }
    } catch (err) {
      toast({
        title: 'Failed to create AS2 station',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title="Add Custom Station"
        backButton={{ label: 'My AS2 Profile', onClick: onBack }}
        actions={
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onBack}
              disabled={createMutation.isPending}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              form="create-local-profile-form"
              size="sm"
              disabled={createMutation.isPending}
            >
              {createMutation.isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              Save Station
            </Button>
          </div>
        }
      />

      <form
        id="create-local-profile-form"
        onSubmit={(e) => void handleSubmit(e)}
        className="space-y-6"
      >
        <FormSection
          title="Station Identity"
          description="Name, target environment, and optional AS2 identifier for this local station."
        >
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-2 sm:col-span-2">
              <Label htmlFor="local_profile_name">Station Name *</Label>
              <Input
                id="local_profile_name"
                autoFocus
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. EU Warehouse AS2"
                disabled={createMutation.isPending}
                required
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="local_profile_env">Environment *</Label>
              <Select
                value={environment}
                onValueChange={(v) => setEnvironment(v === 'PROD' ? 'PROD' : 'TEST')}
                disabled={createMutation.isPending}
              >
                <SelectTrigger id="local_profile_env">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="PROD">Production</SelectItem>
                  <SelectItem value="TEST">Test</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Label htmlFor="local_profile_as2_id">AS2 ID</Label>
              <span className="text-[11px] text-muted-foreground">Optional</span>
            </div>
            <Input
              id="local_profile_as2_id"
              value={as2Id}
              onChange={(e) => setAs2Id(e.target.value)}
              placeholder="Auto-derived if blank"
              className="font-mono text-xs"
              disabled={createMutation.isPending}
            />
          </div>
        </FormSection>

        <FormSection
          title="Certificate & Private Key"
          description="Generate a managed 2048-bit RSA keypair automatically, or upload an existing PEM bundle."
        >
          <div
            role="radiogroup"
            aria-label="Keypair source"
            className="inline-flex items-center rounded-md border border-border bg-muted/50 p-0.5"
          >
            {(
              [
                { value: false, label: 'Auto-generate (2048-bit RSA)' },
                { value: true, label: 'Upload custom PEM' },
              ] as const
            ).map((opt) => (
              <button
                key={String(opt.value)}
                type="button"
                role="radio"
                aria-checked={useCustomKeypair === opt.value}
                disabled={createMutation.isPending}
                onClick={() => setUseCustomKeypair(opt.value)}
                className={`rounded px-3.5 py-1.5 text-xs font-medium transition-colors ${
                  useCustomKeypair === opt.value
                    ? 'bg-background text-foreground shadow-2xs'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          {useCustomKeypair ? (
            <CertificateInput
              id="local_profile_pem"
              value={pemValue}
              onChange={setPemValue}
              mode="keypair"
              heightClass="min-h-[200px]"
              disabled={createMutation.isPending}
            />
          ) : (
            <p className="rounded-md border border-border bg-muted/30 px-4 py-3 text-xs leading-relaxed text-muted-foreground">
              A 2048-bit RSA X.509 certificate and private key will be generated automatically and
              stored encrypted.
            </p>
          )}
        </FormSection>

        <div className="flex items-center justify-end gap-2.5 pt-6">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onBack}
            disabled={createMutation.isPending}
          >
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={createMutation.isPending}>
            {createMutation.isPending ? (
              <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : null}
            Save Station
          </Button>
        </div>
      </form>
    </div>
  );
}
