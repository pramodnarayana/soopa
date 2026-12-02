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
import { useState } from 'react';
import { CertificateInput } from '../../../components/ui/certificate-input';
import { useToast } from '../../../hooks/use-toast';
import { useLocalAs2ProfilesQuery } from '../../local_as2_profiles/api/localAs2ProfileHooks';
import type { PartnerEnvironment } from '../../local_as2_profiles/types';
import { FUNCTIONAL_ACK_MODE_OPTIONS, FunctionalAckMode } from '../../routes/types';
import {
  useCreateSftpConnectionMutation,
  useCreateTradingPartnerMutation,
  useOnboardAs2TradingPartnerMutation,
} from '../api/tradingPartnerHooks';
import type { MdnMode } from '../types';
import {
  As2EndpointFields,
  type ConnectionProtocol,
  ProtocolToggle,
  SftpAuthAndPathsFields,
  type SftpAuthMode,
  SftpServerFields,
} from './ConnectionFormFields';

const AUTO_STATION_VALUE = '__auto__';

export interface CreatePartnerPageProps {
  readonly onBack: () => void;
  readonly onCreated: (partnerId: string) => void;
}

export function CreatePartnerPage({ onBack, onCreated }: CreatePartnerPageProps) {
  const { toast } = useToast();
  const { data: localProfiles = [] } = useLocalAs2ProfilesQuery();

  const createPartner = useCreateTradingPartnerMutation();
  const onboardAs2 = useOnboardAs2TradingPartnerMutation();
  const createSftp = useCreateSftpConnectionMutation();

  // Partner identity
  const [name, setName] = useState('');
  const [contactName, setContactName] = useState('');
  const [contactEmail, setContactEmail] = useState('');
  const [functionalAckMode, setFunctionalAckMode] = useState<FunctionalAckMode>(
    FunctionalAckMode.NONE,
  );

  // Connection protocol
  const [protocol, setProtocol] = useState<ConnectionProtocol>('AS2');

  // AS2 fields
  const [as2ConnectionName, setAs2ConnectionName] = useState('');
  const [as2Env, setAs2Env] = useState<PartnerEnvironment>('PROD');
  const [localProfileId, setLocalProfileId] = useState(AUTO_STATION_VALUE);
  const [remoteAs2Id, setRemoteAs2Id] = useState('');
  const [remoteUrl, setRemoteUrl] = useState('');
  const [remoteCertPem, setRemoteCertPem] = useState('');
  const [encryptionAlg, setEncryptionAlg] = useState('AES256');
  const [signatureAlg, setSignatureAlg] = useState('SHA256');
  const [mdnMode, setMdnMode] = useState<MdnMode>('SYNC');

  // SFTP fields
  const [sftpName, setSftpName] = useState('');
  const [sftpEnv, setSftpEnv] = useState<PartnerEnvironment>('PROD');
  const [host, setHost] = useState('');
  const [port, setPort] = useState('22');
  const [username, setUsername] = useState('');
  const [sftpAuthMode, setSftpAuthMode] = useState<SftpAuthMode>('PASSWORD');
  const [password, setPassword] = useState('');
  const [privateKeyPem, setPrivateKeyPem] = useState('');
  const [inboundPath, setInboundPath] = useState('/inbound');
  const [outboundPath, setOutboundPath] = useState('/outbound');

  const isPending = createPartner.isPending || onboardAs2.isPending || createSftp.isPending;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedName = name.trim();
    if (!trimmedName) {
      toast({ title: 'Partner name is required', variant: 'destructive' });
      return;
    }

    if (protocol === 'AS2') {
      const trimmedRemoteId = remoteAs2Id.trim();
      const trimmedRemoteUrl = remoteUrl.trim();
      if (!trimmedRemoteId || /\s/.test(trimmedRemoteId)) {
        toast({
          title: 'Valid Partner AS2 ID is required',
          description: 'AS2 ID cannot be empty or contain spaces.',
          variant: 'destructive',
        });
        return;
      }
      if (!trimmedRemoteUrl.startsWith('https://') && !trimmedRemoteUrl.startsWith('http://')) {
        toast({
          title: 'Valid Partner AS2 URL is required',
          description: 'URL must start with https:// or http://',
          variant: 'destructive',
        });
        return;
      }

      try {
        const res = await onboardAs2.mutateAsync({
          partner_name: trimmedName,
          contact_name: contactName.trim() || undefined,
          contact_email: contactEmail.trim() || undefined,
          functional_ack_mode: functionalAckMode,
          connection_name: as2ConnectionName.trim() || undefined,
          local_profile_id: localProfileId === AUTO_STATION_VALUE ? undefined : localProfileId,
          environment: as2Env,
          remote_as2_id: trimmedRemoteId,
          remote_url: trimmedRemoteUrl,
          remote_signing_cert_pem: remoteCertPem.trim() || undefined,
          encryption_algorithm: encryptionAlg,
          signature_algorithm: signatureAlg,
          mdn_mode: mdnMode,
          mdn_signing_algorithm: signatureAlg,
          compression_enabled: false,
          require_signed_inbound: true,
          require_encrypted_inbound: true,
          create_outbound_route: false,
        });
        toast({
          title: `${res.trading_partner.name} added`,
          description: 'AS2 connection configured and ready.',
          variant: 'success',
        });
        onCreated(res.trading_partner.id);
      } catch (err) {
        toast({
          title: 'Failed to add trading partner',
          description: err instanceof Error ? err.message : String(err),
          variant: 'destructive',
        });
      }
      return;
    }

    if (!host.trim() || !username.trim()) {
      toast({ title: 'SFTP host and username are required', variant: 'destructive' });
      return;
    }
    if (sftpAuthMode === 'PASSWORD' && !password.trim()) {
      toast({ title: 'SFTP password is required', variant: 'destructive' });
      return;
    }
    if (sftpAuthMode === 'SSH_KEY' && !privateKeyPem.trim()) {
      toast({ title: 'SSH private key is required', variant: 'destructive' });
      return;
    }
    const parsedPort = Number.parseInt(port, 10);
    if (Number.isNaN(parsedPort) || parsedPort < 1 || parsedPort > 65535) {
      toast({ title: 'Port must be between 1 and 65535', variant: 'destructive' });
      return;
    }

    let createdPartnerId: string | null = null;
    try {
      const created = await createPartner.mutateAsync({
        name: trimmedName,
        contact_name: contactName.trim() || undefined,
        contact_email: contactEmail.trim() || undefined,
        functional_ack_mode: functionalAckMode,
      });
      createdPartnerId = created.id;

      await createSftp.mutateAsync({
        trading_partner_id: created.id,
        name: sftpName.trim() || `${trimmedName} SFTP (${sftpEnv})`,
        environment: sftpEnv,
        host: host.trim(),
        port: parsedPort,
        username: username.trim(),
        password: sftpAuthMode === 'PASSWORD' ? password : undefined,
        private_key_pem: sftpAuthMode === 'SSH_KEY' ? privateKeyPem.trim() : undefined,
        inbound_remote_path: inboundPath.trim() || undefined,
        outbound_remote_path: outboundPath.trim() || undefined,
      });

      toast({
        title: `${created.name} added`,
        description: 'SFTP connection configured and ready.',
        variant: 'success',
      });
      onCreated(created.id);
    } catch (err) {
      if (createdPartnerId) {
        toast({
          title: 'Partner created, but SFTP setup did not complete',
          description: err instanceof Error ? err.message : String(err),
          variant: 'destructive',
        });
        onCreated(createdPartnerId);
      } else {
        toast({
          title: 'Failed to add trading partner',
          description: err instanceof Error ? err.message : String(err),
          variant: 'destructive',
        });
      }
    }
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title="Add Trading Partner"
        backButton={{ label: 'Trading Partners', onClick: onBack }}
        actions={
          <div className="flex items-center gap-2">
            <Button type="button" variant="outline" size="sm" onClick={onBack} disabled={isPending}>
              Cancel
            </Button>
            <Button type="submit" form="create-partner-form" size="sm" disabled={isPending}>
              {isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              Add Trading Partner
            </Button>
          </div>
        }
      />

      <form id="create-partner-form" onSubmit={(e) => void handleSubmit(e)} className="space-y-6">
        <FormSection
          title="Partner Identity"
          description="External company name and optional technical contact for EDI operations."
        >
          <div className="space-y-2">
            <Label htmlFor="tp_name">Partner Name *</Label>
            <Input
              id="tp_name"
              autoFocus
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Walmart Supply Chain"
              disabled={isPending}
              required
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="tp_contact_name">Technical Contact</Label>
              <Input
                id="tp_contact_name"
                value={contactName}
                onChange={(e) => setContactName(e.target.value)}
                placeholder="EDI Operations"
                disabled={isPending}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="tp_contact_email">Contact Email</Label>
              <Input
                id="tp_contact_email"
                type="email"
                value={contactEmail}
                onChange={(e) => setContactEmail(e.target.value)}
                placeholder="edi-ops@partner.com"
                disabled={isPending}
              />
            </div>
          </div>

          <div className="space-y-1.5 sm:max-w-md">
            <Label htmlFor="tp_ack_mode">Default X12 997 Acknowledgment Policy</Label>
            <Select
              value={functionalAckMode}
              onValueChange={(val) => setFunctionalAckMode(val as FunctionalAckMode)}
              disabled={isPending}
            >
              <SelectTrigger id="tp_ack_mode">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {FUNCTIONAL_ACK_MODE_OPTIONS.map((opt) => (
                  <SelectItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <p className="text-[11px] text-muted-foreground">
              Applies to all inbound X12 interchanges across this partner&apos;s accounts unless
              overridden on an individual inbound route.
            </p>
          </div>
        </FormSection>

        <FormSection
          title="Connection"
          description="Configure how EDI documents are exchanged with this partner. Additional connections can be added anytime."
        >
          <ProtocolToggle value={protocol} onChange={setProtocol} disabled={isPending} />

          {protocol === 'AS2' ? (
            <div className="space-y-5 pt-1">
              <As2EndpointFields
                idPrefix="tp"
                name={as2ConnectionName}
                onNameChange={setAs2ConnectionName}
                namePlaceholder={name.trim() ? `${name.trim()} AS2 (${as2Env})` : 'Auto-generated'}
                environment={as2Env}
                onEnvironmentChange={setAs2Env}
                localProfileId={localProfileId}
                onLocalProfileIdChange={setLocalProfileId}
                localProfiles={localProfiles}
                autoStationValue={AUTO_STATION_VALUE}
                remoteAs2Id={remoteAs2Id}
                onRemoteAs2IdChange={setRemoteAs2Id}
                remoteAs2IdPlaceholder="e.g. WALMART_AS2"
                remoteUrl={remoteUrl}
                onRemoteUrlChange={setRemoteUrl}
                encryptionAlg={encryptionAlg}
                onEncryptionAlgChange={setEncryptionAlg}
                signatureAlg={signatureAlg}
                onSignatureAlgChange={setSignatureAlg}
                mdnMode={mdnMode}
                onMdnModeChange={setMdnMode}
                disabled={isPending}
              />

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <Label htmlFor="tp_as2_cert">Partner Certificate</Label>
                  <span className="text-[11px] text-muted-foreground">Optional</span>
                </div>
                <CertificateInput
                  id="tp_as2_cert"
                  value={remoteCertPem}
                  onChange={setRemoteCertPem}
                  mode="certificate"
                  heightClass="min-h-[168px]"
                  disabled={isPending}
                />
              </div>
            </div>
          ) : (
            <div className="space-y-5 pt-1">
              <SftpServerFields
                idPrefix="tp"
                name={sftpName}
                onNameChange={setSftpName}
                namePlaceholder={
                  name.trim() ? `${name.trim()} SFTP (${sftpEnv})` : 'Auto-generated'
                }
                environment={sftpEnv}
                onEnvironmentChange={setSftpEnv}
                host={host}
                onHostChange={setHost}
                port={port}
                onPortChange={setPort}
                disabled={isPending}
              />
              <SftpAuthAndPathsFields
                idPrefix="tp"
                username={username}
                onUsernameChange={setUsername}
                authMode={sftpAuthMode}
                onAuthModeChange={setSftpAuthMode}
                password={password}
                onPasswordChange={setPassword}
                privateKeyPem={privateKeyPem}
                onPrivateKeyPemChange={setPrivateKeyPem}
                inboundPath={inboundPath}
                onInboundPathChange={setInboundPath}
                outboundPath={outboundPath}
                onOutboundPathChange={setOutboundPath}
                disabled={isPending}
              />
            </div>
          )}
        </FormSection>

        <div className="flex items-center justify-end gap-2.5 pt-6">
          <Button type="button" variant="outline" size="sm" onClick={onBack} disabled={isPending}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={isPending}>
            {isPending ? (
              <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : null}
            Add Trading Partner
          </Button>
        </div>
      </form>
    </div>
  );
}
