import { Button } from '@soopa/ui/components/ui/button';
import { FormSection } from '@soopa/ui/components/ui/form-section';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { Loader2, RefreshCw } from 'lucide-react';
import type React from 'react';
import { useMemo, useState } from 'react';
import { CertificateInput } from '../../../components/ui/certificate-input';
import { SubpageBreadcrumb } from '../../../components/ui/subpage-breadcrumb';
import { useToast } from '../../../hooks/use-toast';
import { useLocalAs2ProfilesQuery } from '../../local_as2_profiles/api/localAs2ProfileHooks';
import type { PartnerEnvironment } from '../../local_as2_profiles/types';
import {
  useCreateAs2ConnectionMutation,
  useCreateSftpConnectionMutation,
  useTradingPartnersQuery,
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

export interface AddConnectionPageProps {
  readonly partnerId: string;
  readonly defaultProtocol?: ConnectionProtocol;
  readonly onBack: () => void;
}

export function AddConnectionPage({
  partnerId,
  defaultProtocol = 'AS2',
  onBack,
}: AddConnectionPageProps) {
  const { toast } = useToast();
  const { data: partners = [], isLoading, error, refetch } = useTradingPartnersQuery();
  const { data: localProfiles = [] } = useLocalAs2ProfilesQuery();
  const createAs2 = useCreateAs2ConnectionMutation();
  const createSftp = useCreateSftpConnectionMutation();

  const partner = useMemo(
    () => partners.find((p) => p.id === partnerId) ?? null,
    [partners, partnerId],
  );

  const [protocol, setProtocol] = useState<ConnectionProtocol>(defaultProtocol);

  // AS2 fields
  const [as2Name, setAs2Name] = useState('');
  const [as2Env, setAs2Env] = useState<PartnerEnvironment>('PROD');
  const [localProfileId, setLocalProfileId] = useState('');
  const [remoteAs2Id, setRemoteAs2Id] = useState('');
  const [remoteUrl, setRemoteUrl] = useState('');
  const [remoteSigningCert, setRemoteSigningCert] = useState('');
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

  const effectiveLocalProfileId =
    localProfileId ||
    localProfiles.find((p) => p.environment === as2Env)?.id ||
    localProfiles[0]?.id ||
    '';

  const isPending = createAs2.isPending || createSftp.isPending;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!partner) return;

    if (protocol === 'AS2') {
      if (!effectiveLocalProfileId) {
        toast({
          title: 'No local AS2 station available',
          description: 'Initialize your AS2 stations on My AS2 Profile first.',
          variant: 'destructive',
        });
        return;
      }
      if (!remoteAs2Id.trim() || !remoteUrl.trim()) {
        toast({ title: 'Partner AS2 ID and URL are required', variant: 'destructive' });
        return;
      }

      try {
        await createAs2.mutateAsync({
          trading_partner_id: partner.id,
          local_profile_id: effectiveLocalProfileId,
          name: as2Name.trim() || `${partner.name} AS2 (${as2Env})`,
          environment: as2Env,
          remote_as2_id: remoteAs2Id.trim(),
          remote_url: remoteUrl.trim(),
          remote_signing_cert_pem: remoteSigningCert.trim() || undefined,
          encryption_algorithm: encryptionAlg,
          signature_algorithm: signatureAlg,
          mdn_mode: mdnMode,
          require_signed_inbound: true,
          require_encrypted_inbound: true,
        });
        toast({ title: 'AS2 connection added', variant: 'success' });
        onBack();
      } catch (err) {
        toast({
          title: 'Failed to create AS2 connection',
          description: err instanceof Error ? err.message : String(err),
          variant: 'destructive',
        });
      }
      return;
    }

    if (!host.trim() || !username.trim()) {
      toast({ title: 'Host and username are required', variant: 'destructive' });
      return;
    }
    if (sftpAuthMode === 'PASSWORD' && !password.trim()) {
      toast({ title: 'Password is required', variant: 'destructive' });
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

    try {
      await createSftp.mutateAsync({
        trading_partner_id: partner.id,
        name: sftpName.trim() || `${partner.name} SFTP (${sftpEnv})`,
        environment: sftpEnv,
        host: host.trim(),
        port: parsedPort,
        username: username.trim(),
        password: sftpAuthMode === 'PASSWORD' ? password : undefined,
        private_key_pem: sftpAuthMode === 'SSH_KEY' ? privateKeyPem.trim() : undefined,
        inbound_remote_path: inboundPath.trim() || undefined,
        outbound_remote_path: outboundPath.trim() || undefined,
      });
      toast({ title: 'SFTP connection added', variant: 'success' });
      onBack();
    } catch (err) {
      toast({
        title: 'Failed to create SFTP connection',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  const submitLabel = protocol === 'AS2' ? 'Add AS2 Connection' : 'Add SFTP Connection';

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <SubpageBreadcrumb
        section="Connections"
        title="Add Connection"
        onBack={onBack}
        actions={
          partner ? (
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={onBack}
                disabled={isPending}
              >
                Cancel
              </Button>
              <Button type="submit" form="add-connection-form" size="sm" disabled={isPending}>
                {isPending ? (
                  <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                ) : null}
                {submitLabel}
              </Button>
            </div>
          ) : null
        }
      />

      {isLoading ? (
        <div className="space-y-6">
          <Skeleton className="h-24 w-full rounded-md" />
          <Skeleton className="h-48 w-full rounded-md" />
        </div>
      ) : error ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-6 text-sm text-destructive"
        >
          <span>Failed to load partner: {error.message}</span>
          <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
            <RefreshCw aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Retry
          </Button>
        </div>
      ) : !partner ? null : (
        <form id="add-connection-form" onSubmit={(e) => void handleSubmit(e)} className="space-y-6">
          <FormSection
            title="Protocol"
            description={`Select the transport protocol to attach to ${partner.name}.`}
          >
            <ProtocolToggle value={protocol} onChange={setProtocol} disabled={isPending} />
          </FormSection>

          {protocol === 'AS2' ? (
            <>
              <FormSection
                title="AS2 Endpoint & Station"
                description="Partner AS2 station identity, inbox URL, local station binding, and crypto policy."
              >
                <As2EndpointFields
                  idPrefix="add"
                  name={as2Name}
                  onNameChange={setAs2Name}
                  namePlaceholder={`${partner.name} AS2 (${as2Env})`}
                  autoFocusName
                  environment={as2Env}
                  onEnvironmentChange={setAs2Env}
                  localProfileId={effectiveLocalProfileId}
                  onLocalProfileIdChange={setLocalProfileId}
                  localProfiles={localProfiles}
                  localStationLabel="Local AS2 Station *"
                  localStationPlaceholder="Select your local AS2 station"
                  remoteAs2Id={remoteAs2Id}
                  onRemoteAs2IdChange={setRemoteAs2Id}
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
              </FormSection>

              <FormSection
                title="Partner Certificate"
                description="Public X.509 certificate used to verify partner signatures and encrypt outbound payloads."
              >
                <CertificateInput
                  id="add_as2_cert"
                  value={remoteSigningCert}
                  onChange={setRemoteSigningCert}
                  mode="certificate"
                  heightClass="min-h-[168px]"
                  disabled={isPending}
                />
              </FormSection>
            </>
          ) : (
            <>
              <FormSection
                title="SFTP Server"
                description="Remote host, port, and target environment for this SFTP connection."
              >
                <SftpServerFields
                  idPrefix="add"
                  name={sftpName}
                  onNameChange={setSftpName}
                  namePlaceholder={`${partner.name} SFTP (${sftpEnv})`}
                  autoFocusName
                  environment={sftpEnv}
                  onEnvironmentChange={setSftpEnv}
                  host={host}
                  onHostChange={setHost}
                  port={port}
                  onPortChange={setPort}
                  disabled={isPending}
                />
              </FormSection>

              <FormSection
                title="Authentication & Paths"
                description="Credentials are encrypted at rest. Remote paths control where EDI files are polled and delivered."
              >
                <SftpAuthAndPathsFields
                  idPrefix="add"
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
              </FormSection>
            </>
          )}

          <div className="flex items-center justify-end gap-2.5 pt-6">
            <Button type="button" variant="outline" size="sm" onClick={onBack} disabled={isPending}>
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={isPending}>
              {isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              {submitLabel}
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}
