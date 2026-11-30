import { Button } from '@soopa/ui/components/ui/button';
import { FormSection } from '@soopa/ui/components/ui/form-section';
import { Input } from '@soopa/ui/components/ui/input';
import { Label } from '@soopa/ui/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui/components/ui/select';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { Switch } from '@soopa/ui/components/ui/switch';
import { AlertTriangle, Loader2, RefreshCw } from 'lucide-react';
import type React from 'react';
import { useMemo, useState } from 'react';
import { As2CertificatesTable } from '../../../components/ui/as2-certificates-table';
import { CertificateInput } from '../../../components/ui/certificate-input';
import { SubpageBreadcrumb } from '../../../components/ui/subpage-breadcrumb';
import { useToast } from '../../../hooks/use-toast';
import { useLocalAs2ProfilesQuery } from '../../local_as2_profiles/api/localAs2ProfileHooks';
import type { LocalAs2Profile, PartnerEnvironment } from '../../local_as2_profiles/types';
import {
  useTradingPartnersQuery,
  useUpdateAs2ConnectionMutation,
  useUpdateSftpConnectionMutation,
} from '../api/tradingPartnerHooks';
import {
  type As2Connection,
  ENCRYPTION_ALGORITHMS,
  MDN_MODES,
  type MdnMode,
  type SftpConnection,
  SIGNATURE_ALGORITHMS,
} from '../types';
import { buildPartnerConnectionCertificateRows } from '../utils/as2ConnectionCertificates';

export interface EditConnectionPageProps {
  readonly partnerId: string;
  readonly connectionId: string;
  readonly onBack: () => void;
  readonly onRotateRemoteCert: (connectionId: string) => void;
}

export function EditConnectionPage({
  partnerId,
  connectionId,
  onBack,
  onRotateRemoteCert,
}: EditConnectionPageProps) {
  const partnersQuery = useTradingPartnersQuery();
  const profilesQuery = useLocalAs2ProfilesQuery();

  const partner = useMemo(
    () => (partnersQuery.data ?? []).find((p) => p.id === partnerId) ?? null,
    [partnersQuery.data, partnerId],
  );

  const as2Connection = useMemo(
    () => partner?.as2_connections.find((c) => c.id === connectionId) ?? null,
    [partner, connectionId],
  );
  const sftpConnection = useMemo(
    () =>
      !as2Connection
        ? (partner?.sftp_connections.find((c) => c.id === connectionId) ?? null)
        : null,
    [as2Connection, partner, connectionId],
  );

  const isLoading = partnersQuery.isLoading || profilesQuery.isLoading;
  const loadError = partnersQuery.error ?? profilesQuery.error;

  if (isLoading) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb section="Connections" title="Edit Connection" onBack={onBack} />
        <div className="space-y-6">
          <Skeleton className="h-44 w-full rounded-md" />
          <Skeleton className="h-36 w-full rounded-md" />
        </div>
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb section="Connections" title="Edit Connection" onBack={onBack} />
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
              void profilesQuery.refetch();
            }}
          >
            Retry
          </Button>
        </div>
      </div>
    );
  }

  if (!partner || (!as2Connection && !sftpConnection)) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb section="Connections" title="Edit Connection" onBack={onBack} />
        <div className="space-y-3">
          <p className="text-sm font-medium text-foreground">Connection not found</p>
          <Button type="button" variant="outline" size="sm" onClick={onBack}>
            Back
          </Button>
        </div>
      </div>
    );
  }

  if (as2Connection) {
    return (
      <EditAs2ConnectionForm
        key={as2Connection.id}
        connection={as2Connection}
        localProfiles={profilesQuery.data ?? []}
        onBack={onBack}
        onRotateRemoteCert={() => onRotateRemoteCert(as2Connection.id)}
      />
    );
  }

  if (sftpConnection) {
    return (
      <EditSftpConnectionForm key={sftpConnection.id} connection={sftpConnection} onBack={onBack} />
    );
  }

  return null;
}

function EditAs2ConnectionForm({
  connection,
  localProfiles,
  onBack,
  onRotateRemoteCert,
}: {
  readonly connection: As2Connection;
  readonly localProfiles: readonly LocalAs2Profile[];
  readonly onBack: () => void;
  readonly onRotateRemoteCert: () => void;
}) {
  const { toast } = useToast();
  const updateAs2 = useUpdateAs2ConnectionMutation();

  const [name, setName] = useState(connection.name);
  const [environment, setEnvironment] = useState<PartnerEnvironment>(connection.environment);
  const [localProfileId, setLocalProfileId] = useState(connection.local_profile_id);
  const [remoteAs2Id, setRemoteAs2Id] = useState(connection.remote_as2_id);
  const [remoteUrl, setRemoteUrl] = useState(connection.remote_url);
  const [encryptionAlgorithm, setEncryptionAlgorithm] = useState(connection.encryption_algorithm);
  const [signatureAlgorithm, setSignatureAlgorithm] = useState(connection.signature_algorithm);
  const [mdnMode, setMdnMode] = useState<MdnMode>(connection.mdn_mode);
  const [mdnSigningAlgorithm, setMdnSigningAlgorithm] = useState(connection.mdn_signing_algorithm);
  const [asyncMdnUrl, setAsyncMdnUrl] = useState(connection.async_mdn_url ?? '');
  const [compressionEnabled, setCompressionEnabled] = useState(connection.compression_enabled);
  const [requireSignedInbound, setRequireSignedInbound] = useState(
    connection.require_signed_inbound,
  );
  const [requireEncryptedInbound, setRequireEncryptedInbound] = useState(
    connection.require_encrypted_inbound,
  );
  const [active, setActive] = useState(connection.active);

  const certificateRows = useMemo(
    () => buildPartnerConnectionCertificateRows(connection),
    [connection],
  );

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !remoteAs2Id.trim() || !remoteUrl.trim()) {
      toast({ title: 'Name, Remote AS2 ID, and Remote URL are required', variant: 'destructive' });
      return;
    }
    try {
      await updateAs2.mutateAsync({
        connectionId: connection.id,
        payload: {
          name: name.trim(),
          environment,
          local_profile_id: localProfileId,
          remote_as2_id: remoteAs2Id.trim(),
          remote_url: remoteUrl.trim(),
          encryption_algorithm: encryptionAlgorithm,
          signature_algorithm: signatureAlgorithm,
          mdn_mode: mdnMode,
          mdn_signing_algorithm: mdnSigningAlgorithm,
          async_mdn_url: mdnMode === 'ASYNC' ? asyncMdnUrl.trim() || undefined : undefined,
          compression_enabled: compressionEnabled,
          require_signed_inbound: requireSignedInbound,
          require_encrypted_inbound: requireEncryptedInbound,
          active,
        },
      });
      toast({ title: 'AS2 connection updated', variant: 'success' });
      onBack();
    } catch (err) {
      toast({
        title: 'Update failed',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <SubpageBreadcrumb
        section="Connections"
        title={connection.name}
        onBack={onBack}
        statusToggle={{
          checked: active,
          disabled: updateAs2.isPending,
          label: `Toggle status for ${connection.name}`,
          onCheckedChange: setActive,
        }}
        actions={
          <Button
            type="submit"
            form="edit-as2-connection-form"
            size="sm"
            disabled={updateAs2.isPending}
          >
            {updateAs2.isPending ? (
              <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : null}
            Save Changes
          </Button>
        }
      />

      <form
        id="edit-as2-connection-form"
        onSubmit={(e) => void handleSubmit(e)}
        className="space-y-6"
      >
        <FormSection title="Endpoint">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="as2_edit_name">Connection Name *</Label>
              <Input
                id="as2_edit_name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={updateAs2.isPending}
                required
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="as2_edit_env">Environment</Label>
              <Select
                value={environment}
                onValueChange={(v) => setEnvironment(v as PartnerEnvironment)}
                disabled={updateAs2.isPending}
              >
                <SelectTrigger id="as2_edit_env">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="PROD">PROD</SelectItem>
                  <SelectItem value="TEST">TEST</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="as2_edit_local">Local AS2 Profile *</Label>
              <Select
                value={localProfileId}
                onValueChange={setLocalProfileId}
                disabled={updateAs2.isPending}
              >
                <SelectTrigger id="as2_edit_local">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {localProfiles.map((lp) => (
                    <SelectItem key={lp.id} value={lp.id}>
                      {lp.as2_id} ({lp.environment})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="as2_edit_remote_id">Remote AS2 ID *</Label>
              <Input
                id="as2_edit_remote_id"
                value={remoteAs2Id}
                onChange={(e) => setRemoteAs2Id(e.target.value)}
                className="font-mono text-xs"
                disabled={updateAs2.isPending}
                required
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="as2_edit_url">Remote AS2 URL *</Label>
            <Input
              id="as2_edit_url"
              value={remoteUrl}
              onChange={(e) => setRemoteUrl(e.target.value)}
              className="font-mono text-xs"
              disabled={updateAs2.isPending}
              required
            />
          </div>
        </FormSection>

        <As2CertificatesTable
          title="X.509 Certificates"
          rows={certificateRows}
          showUsage={true}
          headerAction={
            <Button type="button" size="sm" onClick={onRotateRemoteCert}>
              <RefreshCw aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              {certificateRows.length > 0 ? 'Rotate Certificate' : 'Upload Certificate'}
            </Button>
          }
          emptyTitle="No partner certificates uploaded"
          emptyDescription="Upload the trading partner's public X.509 certificate to verify inbound signatures and encrypt outbound AS2 messages."
          emptyAction={
            <Button type="button" size="sm" onClick={onRotateRemoteCert}>
              <RefreshCw aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              Upload Certificate
            </Button>
          }
        />

        <FormSection title="Security & MDN">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="as2_edit_enc">Encryption Algorithm</Label>
              <Select
                value={encryptionAlgorithm}
                onValueChange={setEncryptionAlgorithm}
                disabled={updateAs2.isPending}
              >
                <SelectTrigger id="as2_edit_enc">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {ENCRYPTION_ALGORITHMS.map((a) => (
                    <SelectItem key={a.value} value={a.value}>
                      {a.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="as2_edit_sig">Signature Algorithm</Label>
              <Select
                value={signatureAlgorithm}
                onValueChange={setSignatureAlgorithm}
                disabled={updateAs2.isPending}
              >
                <SelectTrigger id="as2_edit_sig">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {SIGNATURE_ALGORITHMS.map((a) => (
                    <SelectItem key={a.value} value={a.value}>
                      {a.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="as2_edit_mdn">MDN Mode</Label>
              <Select
                value={mdnMode}
                onValueChange={(v) => setMdnMode(v as MdnMode)}
                disabled={updateAs2.isPending}
              >
                <SelectTrigger id="as2_edit_mdn">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {MDN_MODES.map((m) => (
                    <SelectItem key={m.value} value={m.value}>
                      {m.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="as2_edit_mdn_sig">MDN Signing Algorithm</Label>
              <Select
                value={mdnSigningAlgorithm}
                onValueChange={setMdnSigningAlgorithm}
                disabled={updateAs2.isPending}
              >
                <SelectTrigger id="as2_edit_mdn_sig">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {SIGNATURE_ALGORITHMS.map((a) => (
                    <SelectItem key={a.value} value={a.value}>
                      {a.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          {mdnMode === 'ASYNC' ? (
            <div className="space-y-1.5">
              <Label htmlFor="as2_edit_async_url">Async MDN URL</Label>
              <Input
                id="as2_edit_async_url"
                value={asyncMdnUrl}
                onChange={(e) => setAsyncMdnUrl(e.target.value)}
                className="font-mono text-xs"
                disabled={updateAs2.isPending}
              />
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-6 pt-1">
            <div className="flex items-center gap-2.5">
              <Switch
                id="as2_edit_req_sig"
                checked={requireSignedInbound}
                onCheckedChange={setRequireSignedInbound}
                disabled={updateAs2.isPending}
              />
              <Label htmlFor="as2_edit_req_sig" className="cursor-pointer text-xs font-normal">
                Require Signed Inbound
              </Label>
            </div>
            <div className="flex items-center gap-2.5">
              <Switch
                id="as2_edit_req_enc"
                checked={requireEncryptedInbound}
                onCheckedChange={setRequireEncryptedInbound}
                disabled={updateAs2.isPending}
              />
              <Label htmlFor="as2_edit_req_enc" className="cursor-pointer text-xs font-normal">
                Require Encrypted Inbound
              </Label>
            </div>
            <div className="flex items-center gap-2.5">
              <Switch
                id="as2_edit_comp"
                checked={compressionEnabled}
                onCheckedChange={setCompressionEnabled}
                disabled={updateAs2.isPending}
              />
              <Label htmlFor="as2_edit_comp" className="cursor-pointer text-xs font-normal">
                Compression
              </Label>
            </div>
          </div>
        </FormSection>

        <div className="flex items-center justify-end gap-2.5 pt-6">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onBack}
            disabled={updateAs2.isPending}
          >
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={updateAs2.isPending}>
            {updateAs2.isPending ? (
              <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : null}
            Save Changes
          </Button>
        </div>
      </form>
    </div>
  );
}

function EditSftpConnectionForm({
  connection,
  onBack,
}: {
  readonly connection: SftpConnection;
  readonly onBack: () => void;
}) {
  const { toast } = useToast();
  const updateSftp = useUpdateSftpConnectionMutation();

  const [name, setName] = useState(connection.name);
  const [environment, setEnvironment] = useState<PartnerEnvironment>(connection.environment);
  const [host, setHost] = useState(connection.host);
  const [port, setPort] = useState(String(connection.port));
  const [username, setUsername] = useState(connection.username);
  const [inboundPath, setInboundPath] = useState(connection.inbound_remote_path ?? '');
  const [outboundPath, setOutboundPath] = useState(connection.outbound_remote_path ?? '');
  const [password, setPassword] = useState('');
  const [privateKeyPem, setPrivateKeyPem] = useState('');
  const [active, setActive] = useState(connection.active);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const parsedPort = Number.parseInt(port, 10);
    if (!name.trim() || !host.trim() || !username.trim()) {
      toast({ title: 'Name, host, and username are required', variant: 'destructive' });
      return;
    }
    if (Number.isNaN(parsedPort) || parsedPort < 1 || parsedPort > 65535) {
      toast({ title: 'Port must be a number between 1 and 65535', variant: 'destructive' });
      return;
    }
    try {
      await updateSftp.mutateAsync({
        connectionId: connection.id,
        payload: {
          name: name.trim(),
          environment,
          host: host.trim(),
          port: parsedPort,
          username: username.trim(),
          inbound_remote_path: inboundPath.trim() || undefined,
          outbound_remote_path: outboundPath.trim() || undefined,
          password: password.trim() || undefined,
          private_key_pem: privateKeyPem.trim() || undefined,
          active,
        },
      });
      toast({ title: 'SFTP connection updated', variant: 'success' });
      onBack();
    } catch (err) {
      toast({
        title: 'Update failed',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <SubpageBreadcrumb
        section="Connections"
        title={connection.name}
        onBack={onBack}
        statusToggle={{
          checked: active,
          disabled: updateSftp.isPending,
          label: `Toggle status for ${connection.name}`,
          onCheckedChange: setActive,
        }}
        actions={
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onBack}
              disabled={updateSftp.isPending}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              form="edit-sftp-connection-form"
              size="sm"
              disabled={updateSftp.isPending}
            >
              {updateSftp.isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              Save Changes
            </Button>
          </div>
        }
      />

      <form
        id="edit-sftp-connection-form"
        onSubmit={(e) => void handleSubmit(e)}
        className="space-y-6"
      >
        <FormSection title="Endpoint">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="sftp_edit_name">Connection Name *</Label>
              <Input
                id="sftp_edit_name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={updateSftp.isPending}
                required
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="sftp_edit_env">Environment</Label>
              <Select
                value={environment}
                onValueChange={(v) => setEnvironment(v as PartnerEnvironment)}
                disabled={updateSftp.isPending}
              >
                <SelectTrigger id="sftp_edit_env">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="PROD">PROD</SelectItem>
                  <SelectItem value="TEST">TEST</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-12">
            <div className="space-y-1.5 sm:col-span-6">
              <Label htmlFor="sftp_edit_host">Host *</Label>
              <Input
                id="sftp_edit_host"
                value={host}
                onChange={(e) => setHost(e.target.value)}
                className="font-mono text-xs"
                disabled={updateSftp.isPending}
                required
              />
            </div>
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="sftp_edit_port">Port *</Label>
              <Input
                id="sftp_edit_port"
                type="number"
                value={port}
                onChange={(e) => setPort(e.target.value)}
                className="font-mono text-xs"
                disabled={updateSftp.isPending}
                required
              />
            </div>
            <div className="space-y-1.5 sm:col-span-4">
              <Label htmlFor="sftp_edit_user">Username *</Label>
              <Input
                id="sftp_edit_user"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="font-mono text-xs"
                disabled={updateSftp.isPending}
                required
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="sftp_edit_in">Inbound Path</Label>
              <Input
                id="sftp_edit_in"
                value={inboundPath}
                onChange={(e) => setInboundPath(e.target.value)}
                placeholder="/inbound"
                className="font-mono text-xs"
                disabled={updateSftp.isPending}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="sftp_edit_out">Outbound Path</Label>
              <Input
                id="sftp_edit_out"
                value={outboundPath}
                onChange={(e) => setOutboundPath(e.target.value)}
                placeholder="/outbound"
                className="font-mono text-xs"
                disabled={updateSftp.isPending}
              />
            </div>
          </div>
        </FormSection>

        <FormSection title="Credentials">
          <div className="space-y-1.5">
            <Label htmlFor="sftp_edit_pw">
              Password {connection.has_password ? '(leave blank to keep)' : ''}
            </Label>
            <Input
              id="sftp_edit_pw"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={updateSftp.isPending}
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="sftp_edit_key">
              SSH Private Key PEM{' '}
              {connection.has_private_key ? (
                <span className="font-normal text-muted-foreground">(leave blank to keep)</span>
              ) : null}
            </Label>
            <CertificateInput
              mode="ssh-key"
              id="sftp_edit_key"
              value={privateKeyPem}
              onChange={setPrivateKeyPem}
              heightClass="min-h-[128px]"
              disabled={updateSftp.isPending}
            />
          </div>
        </FormSection>

        <div className="flex items-center justify-end gap-2.5 pt-6">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onBack}
            disabled={updateSftp.isPending}
          >
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={updateSftp.isPending}>
            {updateSftp.isPending ? (
              <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : null}
            Save Changes
          </Button>
        </div>
      </form>
    </div>
  );
}
