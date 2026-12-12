import { type JSX, type ReactNode } from 'react';
import { extractCertificateMaterial, hasSshPrivateKey } from '../../utils/certificate';
import { DropzoneTextarea, type DropzoneValidationStatus } from './dropzone-textarea';

export type CertificateInputMode = 'certificate' | 'keypair' | 'ssh-key';

interface ModeConfig {
  readonly placeholder: string;
  readonly emptyHint: string;
  readonly accept: string;
  readonly validate: (trimmed: string) => DropzoneValidationStatus;
}

const MODE_CONFIG: Record<CertificateInputMode, ModeConfig> = {
  certificate: {
    placeholder: '-----BEGIN CERTIFICATE-----\n...\n-----END CERTIFICATE-----',
    emptyHint: 'Drag & drop .cer / .pem, or paste',
    accept: '.cer,.crt,.pem,.cert,.txt',
    validate: (trimmed) => {
      const { hasPublicCert } = extractCertificateMaterial(trimmed);
      return hasPublicCert
        ? { valid: true, message: 'Certificate detected' }
        : { valid: false, message: 'Expected -----BEGIN CERTIFICATE----- block' };
    },
  },
  keypair: {
    placeholder:
      '-----BEGIN CERTIFICATE-----\n...\n-----END CERTIFICATE-----\n-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----',
    emptyHint: 'Drag & drop .pem keypair, or paste',
    accept: '.pem,.crt,.cer,.key,.txt',
    validate: (trimmed) => {
      const { hasPublicCert, hasPrivateKey } = extractCertificateMaterial(trimmed);
      if (hasPublicCert && hasPrivateKey) {
        return { valid: true, message: 'Certificate & private key detected' };
      }
      if (hasPublicCert) {
        return { valid: false, message: 'Certificate detected — private key required' };
      }
      if (hasPrivateKey) {
        return { valid: false, message: 'Private key detected — certificate required' };
      }
      return { valid: false, message: 'Expected PEM certificate and private key' };
    },
  },
  'ssh-key': {
    placeholder: '-----BEGIN OPENSSH PRIVATE KEY-----\n...\n-----END OPENSSH PRIVATE KEY-----',
    emptyHint: 'Drag & drop SSH private key, or paste',
    accept: '.pem,.key,.ppk,.txt',
    validate: (trimmed) =>
      hasSshPrivateKey(trimmed)
        ? { valid: true, message: 'SSH private key detected' }
        : { valid: false, message: 'Expected OpenSSH or PEM private key block' },
  },
};

export interface CertificateInputProps {
  readonly id?: string;
  readonly value: string;
  readonly onChange: (pem: string) => void;
  readonly mode?: CertificateInputMode;
  readonly extraActions?: ReactNode;
  readonly heightClass?: string;
  readonly disabled?: boolean;
  readonly required?: boolean;
}

/**
 * Clean native textarea PEM / key input with full-area drag & drop, file upload,
 * live inline validation, and optional extra actions (e.g. Generate on local stations).
 */
export function CertificateInput({
  id,
  value,
  onChange,
  mode = 'certificate',
  extraActions,
  heightClass = 'min-h-[168px]',
  disabled = false,
  required = false,
}: CertificateInputProps): JSX.Element {
  const config = MODE_CONFIG[mode];
  const trimmed = value.trim();
  const status = trimmed ? config.validate(trimmed) : null;

  return (
    <DropzoneTextarea
      id={id}
      value={value}
      onChange={onChange}
      placeholder={config.placeholder}
      emptyHint={config.emptyHint}
      accept={config.accept}
      status={status}
      extraActions={extraActions}
      heightClass={heightClass}
      disabled={disabled}
      required={required}
      trimLoadedFile
      fileLimitErrorMessage="File exceeds 1MB limit. Upload a standard PEM or key file."
    />
  );
}
