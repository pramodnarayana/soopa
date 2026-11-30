import { Input } from '@soopa/ui/components/ui/input';
import { Label } from '@soopa/ui/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui/components/ui/select';
import { CertificateInput } from '../../../components/ui/certificate-input';
import type { LocalAs2Profile, PartnerEnvironment } from '../../local_as2_profiles/types';
import { ENCRYPTION_ALGORITHMS, MDN_MODES, type MdnMode, SIGNATURE_ALGORITHMS } from '../types';

export type ConnectionProtocol = 'AS2' | 'SFTP';
export type SftpAuthMode = 'PASSWORD' | 'SSH_KEY';

export interface ProtocolToggleProps {
  readonly value: ConnectionProtocol;
  readonly onChange: (value: ConnectionProtocol) => void;
  readonly disabled?: boolean;
}

export function ProtocolToggle({ value, onChange, disabled }: ProtocolToggleProps) {
  return (
    <div
      role="radiogroup"
      aria-label="Connection protocol"
      className="inline-flex items-center rounded-md border border-border bg-muted/50 p-0.5"
    >
      {(
        [
          { value: 'AS2', label: 'AS2' },
          { value: 'SFTP', label: 'SFTP' },
        ] as const
      ).map((opt) => (
        <button
          key={opt.value}
          type="button"
          role="radio"
          aria-checked={value === opt.value}
          disabled={disabled}
          onClick={() => onChange(opt.value)}
          className={`rounded px-4 py-1.5 text-xs font-medium transition-colors ${
            value === opt.value
              ? 'bg-background text-foreground shadow-2xs'
              : 'text-muted-foreground hover:text-foreground'
          }`}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}

export interface As2EndpointFieldsProps {
  readonly idPrefix: string;
  readonly name: string;
  readonly onNameChange: (value: string) => void;
  readonly namePlaceholder: string;
  readonly autoFocusName?: boolean;
  readonly environment: PartnerEnvironment;
  readonly onEnvironmentChange: (value: PartnerEnvironment) => void;
  readonly localProfileId: string;
  readonly onLocalProfileIdChange: (value: string) => void;
  readonly localProfiles: readonly LocalAs2Profile[];
  readonly autoStationValue?: string;
  readonly localStationLabel?: string;
  readonly localStationPlaceholder?: string;
  readonly remoteAs2Id: string;
  readonly onRemoteAs2IdChange: (value: string) => void;
  readonly remoteAs2IdPlaceholder?: string;
  readonly remoteUrl: string;
  readonly onRemoteUrlChange: (value: string) => void;
  readonly encryptionAlg: string;
  readonly onEncryptionAlgChange: (value: string) => void;
  readonly signatureAlg: string;
  readonly onSignatureAlgChange: (value: string) => void;
  readonly mdnMode: MdnMode;
  readonly onMdnModeChange: (value: MdnMode) => void;
  readonly disabled?: boolean;
}

export function As2EndpointFields({
  idPrefix,
  name,
  onNameChange,
  namePlaceholder,
  autoFocusName,
  environment,
  onEnvironmentChange,
  localProfileId,
  onLocalProfileIdChange,
  localProfiles,
  autoStationValue,
  localStationLabel = 'Local AS2 Station',
  localStationPlaceholder,
  remoteAs2Id,
  onRemoteAs2IdChange,
  remoteAs2IdPlaceholder = 'e.g. PARTNER_AS2',
  remoteUrl,
  onRemoteUrlChange,
  encryptionAlg,
  onEncryptionAlgChange,
  signatureAlg,
  onSignatureAlgChange,
  mdnMode,
  onMdnModeChange,
  disabled,
}: As2EndpointFieldsProps) {
  return (
    <>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <div className="space-y-2 sm:col-span-2">
          <Label htmlFor={`${idPrefix}_as2_name`}>Connection Name</Label>
          <Input
            id={`${idPrefix}_as2_name`}
            autoFocus={autoFocusName}
            value={name}
            onChange={(e) => onNameChange(e.target.value)}
            placeholder={namePlaceholder}
            disabled={disabled}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}_as2_env`}>Environment</Label>
          <Select
            value={environment}
            onValueChange={(v) => onEnvironmentChange(v === 'TEST' ? 'TEST' : 'PROD')}
            disabled={disabled}
          >
            <SelectTrigger id={`${idPrefix}_as2_env`}>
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
        <Label htmlFor={`${idPrefix}_as2_local_station`}>{localStationLabel}</Label>
        <Select value={localProfileId} onValueChange={onLocalProfileIdChange} disabled={disabled}>
          <SelectTrigger id={`${idPrefix}_as2_local_station`}>
            <SelectValue placeholder={localStationPlaceholder} />
          </SelectTrigger>
          <SelectContent>
            {autoStationValue ? (
              <SelectItem value={autoStationValue}>
                Auto-select {environment === 'PROD' ? 'Production' : 'Test'} station
              </SelectItem>
            ) : null}
            {localProfiles.map((p) => (
              <SelectItem key={p.id} value={p.id}>
                {p.name} ({p.as2_id} · {p.environment})
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}_as2_remote_id`}>Partner AS2 ID *</Label>
          <Input
            id={`${idPrefix}_as2_remote_id`}
            value={remoteAs2Id}
            onChange={(e) => onRemoteAs2IdChange(e.target.value)}
            placeholder={remoteAs2IdPlaceholder}
            className="font-mono text-xs"
            disabled={disabled}
            required
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}_as2_remote_url`}>Partner AS2 URL *</Label>
          <Input
            id={`${idPrefix}_as2_remote_url`}
            value={remoteUrl}
            onChange={(e) => onRemoteUrlChange(e.target.value)}
            placeholder="https://as2.partner.com/inbox"
            className="font-mono text-xs"
            disabled={disabled}
            required
          />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}_as2_enc`}>Encryption</Label>
          <Select value={encryptionAlg} onValueChange={onEncryptionAlgChange} disabled={disabled}>
            <SelectTrigger id={`${idPrefix}_as2_enc`}>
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
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}_as2_sig`}>Signature</Label>
          <Select value={signatureAlg} onValueChange={onSignatureAlgChange} disabled={disabled}>
            <SelectTrigger id={`${idPrefix}_as2_sig`}>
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
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}_as2_mdn`}>MDN Mode</Label>
          <Select
            value={mdnMode}
            onValueChange={(v) => onMdnModeChange(v as MdnMode)}
            disabled={disabled}
          >
            <SelectTrigger id={`${idPrefix}_as2_mdn`}>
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
      </div>
    </>
  );
}

export interface SftpServerFieldsProps {
  readonly idPrefix: string;
  readonly name: string;
  readonly onNameChange: (value: string) => void;
  readonly namePlaceholder: string;
  readonly autoFocusName?: boolean;
  readonly environment: PartnerEnvironment;
  readonly onEnvironmentChange: (value: PartnerEnvironment) => void;
  readonly host: string;
  readonly onHostChange: (value: string) => void;
  readonly port: string;
  readonly onPortChange: (value: string) => void;
  readonly disabled?: boolean;
}

export function SftpServerFields({
  idPrefix,
  name,
  onNameChange,
  namePlaceholder,
  autoFocusName,
  environment,
  onEnvironmentChange,
  host,
  onHostChange,
  port,
  onPortChange,
  disabled,
}: SftpServerFieldsProps) {
  return (
    <>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <div className="space-y-2 sm:col-span-2">
          <Label htmlFor={`${idPrefix}_sftp_name`}>Connection Name</Label>
          <Input
            id={`${idPrefix}_sftp_name`}
            autoFocus={autoFocusName}
            value={name}
            onChange={(e) => onNameChange(e.target.value)}
            placeholder={namePlaceholder}
            disabled={disabled}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}_sftp_env`}>Environment</Label>
          <Select
            value={environment}
            onValueChange={(v) => onEnvironmentChange(v === 'TEST' ? 'TEST' : 'PROD')}
            disabled={disabled}
          >
            <SelectTrigger id={`${idPrefix}_sftp_env`}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="PROD">Production</SelectItem>
              <SelectItem value="TEST">Test</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
        <div className="space-y-2 sm:col-span-3">
          <Label htmlFor={`${idPrefix}_sftp_host`}>SFTP Host *</Label>
          <Input
            id={`${idPrefix}_sftp_host`}
            value={host}
            onChange={(e) => onHostChange(e.target.value)}
            placeholder="sftp.partner.com"
            className="font-mono text-xs"
            disabled={disabled}
            required
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}_sftp_port`}>Port *</Label>
          <Input
            id={`${idPrefix}_sftp_port`}
            type="number"
            min={1}
            max={65535}
            value={port}
            onChange={(e) => onPortChange(e.target.value)}
            className="font-mono text-xs"
            disabled={disabled}
            required
          />
        </div>
      </div>
    </>
  );
}

export interface SftpAuthAndPathsFieldsProps {
  readonly idPrefix: string;
  readonly username: string;
  readonly onUsernameChange: (value: string) => void;
  readonly authMode: SftpAuthMode;
  readonly onAuthModeChange: (value: SftpAuthMode) => void;
  readonly password: string;
  readonly onPasswordChange: (value: string) => void;
  readonly privateKeyPem: string;
  readonly onPrivateKeyPemChange: (value: string) => void;
  readonly inboundPath: string;
  readonly onInboundPathChange: (value: string) => void;
  readonly outboundPath: string;
  readonly onOutboundPathChange: (value: string) => void;
  readonly disabled?: boolean;
}

export function SftpAuthAndPathsFields({
  idPrefix,
  username,
  onUsernameChange,
  authMode,
  onAuthModeChange,
  password,
  onPasswordChange,
  privateKeyPem,
  onPrivateKeyPemChange,
  inboundPath,
  onInboundPathChange,
  outboundPath,
  onOutboundPathChange,
  disabled,
}: SftpAuthAndPathsFieldsProps) {
  return (
    <>
      <div className="space-y-2">
        <Label htmlFor={`${idPrefix}_sftp_user`}>Username *</Label>
        <Input
          id={`${idPrefix}_sftp_user`}
          value={username}
          onChange={(e) => onUsernameChange(e.target.value)}
          placeholder="edi_user"
          className="font-mono text-xs"
          disabled={disabled}
          required
        />
      </div>

      <div className="space-y-2.5">
        <div className="flex items-center justify-between">
          <Label
            htmlFor={authMode === 'PASSWORD' ? `${idPrefix}_sftp_pass` : `${idPrefix}_sftp_key`}
          >
            Authentication *
          </Label>
          <div
            role="radiogroup"
            aria-label="SFTP authentication method"
            className="inline-flex items-center rounded-md border border-border bg-muted/50 p-0.5"
          >
            {(
              [
                { value: 'PASSWORD', label: 'Password' },
                { value: 'SSH_KEY', label: 'SSH Key' },
              ] as const
            ).map((opt) => (
              <button
                key={opt.value}
                type="button"
                role="radio"
                aria-checked={authMode === opt.value}
                disabled={disabled}
                onClick={() => onAuthModeChange(opt.value)}
                className={`rounded px-2.5 py-1 text-xs font-medium transition-colors ${
                  authMode === opt.value
                    ? 'bg-background text-foreground shadow-2xs'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>
        {authMode === 'PASSWORD' ? (
          <Input
            id={`${idPrefix}_sftp_pass`}
            type="password"
            value={password}
            onChange={(e) => onPasswordChange(e.target.value)}
            placeholder="Encrypted at rest"
            disabled={disabled}
            required
          />
        ) : (
          <CertificateInput
            id={`${idPrefix}_sftp_key`}
            value={privateKeyPem}
            onChange={onPrivateKeyPemChange}
            mode="ssh-key"
            heightClass="min-h-[128px]"
            disabled={disabled}
            required
          />
        )}
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}_sftp_in`}>Inbound Path</Label>
          <Input
            id={`${idPrefix}_sftp_in`}
            value={inboundPath}
            onChange={(e) => onInboundPathChange(e.target.value)}
            className="font-mono text-xs"
            disabled={disabled}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}_sftp_out`}>Outbound Path</Label>
          <Input
            id={`${idPrefix}_sftp_out`}
            value={outboundPath}
            onChange={(e) => onOutboundPathChange(e.target.value)}
            className="font-mono text-xs"
            disabled={disabled}
          />
        </div>
      </div>
    </>
  );
}
