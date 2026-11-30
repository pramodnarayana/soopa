import { Button } from '@soopa/ui/components/ui/button';
import { AlertCircle, Check, UploadCloud, X } from 'lucide-react';
import type React from 'react';
import { type JSX, type ReactNode, useId, useRef, useState } from 'react';
import { extractCertificateMaterial, hasSshPrivateKey } from '../../utils/certificate';

export type CertificateInputMode = 'certificate' | 'keypair' | 'ssh-key';

const MAX_UPLOAD_BYTES = 1_048_576;

interface ModeConfig {
  readonly placeholder: string;
  readonly emptyHint: string;
  readonly accept: string;
  readonly validate: (trimmed: string) => { readonly valid: boolean; readonly message: string };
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
  const fileInputId = useId();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [fileName, setFileName] = useState<string | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  const config = MODE_CONFIG[mode];
  const trimmed = value.trim();
  const status = trimmed ? config.validate(trimmed) : null;

  const loadFile = async (file: File): Promise<void> => {
    setFileError(null);
    if (file.size > MAX_UPLOAD_BYTES) {
      setFileError('File exceeds 1MB limit. Upload a standard PEM or key file.');
      return;
    }
    try {
      const text = await file.text();
      setFileName(file.name);
      onChange(text.trim());
    } catch (err) {
      setFileError(err instanceof Error ? err.message : 'Unable to read file.');
    }
  };

  const handleDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    if (!disabled) setIsDragging(true);
  };

  const handleDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
      setIsDragging(false);
    }
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
    if (disabled) return;
    const dropped = e.dataTransfer.files?.[0];
    if (dropped) {
      void loadFile(dropped);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files?.[0];
    if (selected) {
      void loadFile(selected);
      e.target.value = '';
    }
  };

  const handleClear = () => {
    setFileName(null);
    setFileError(null);
    onChange('');
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  return (
    <div
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={`relative flex flex-col overflow-hidden rounded-md border bg-transparent shadow-2xs transition-colors focus-within:ring-1 focus-within:ring-ring ${
        isDragging ? 'border-primary ring-1 ring-primary' : 'border-input'
      }`}
    >
      {fileError ? (
        <div
          role="alert"
          className="flex items-center justify-between gap-2 border-b border-destructive/30 bg-destructive/10 px-3 py-1.5 text-xs text-destructive"
        >
          <span>{fileError}</span>
          <button
            type="button"
            aria-label="Dismiss file error"
            onClick={() => setFileError(null)}
            className="rounded p-0.5 text-destructive/80 transition-colors hover:bg-destructive/15 hover:text-destructive"
          >
            <X aria-hidden="true" className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}

      <div className="relative flex-1">
        {isDragging ? (
          <div className="pointer-events-none absolute inset-0 z-10 flex flex-col items-center justify-center gap-1.5 bg-primary/5 backdrop-blur-[1px]">
            <UploadCloud aria-hidden="true" className="h-6 w-6 text-primary" />
            <span className="text-xs font-medium text-primary">Drop file to load</span>
          </div>
        ) : null}

        <textarea
          id={id}
          value={value}
          onChange={(e) => {
            setFileName(null);
            setFileError(null);
            onChange(e.target.value);
          }}
          disabled={disabled}
          required={required}
          spellCheck={false}
          autoCorrect="off"
          autoCapitalize="off"
          placeholder={config.placeholder}
          className={`flex w-full resize-y border-0 bg-transparent px-3 py-2.5 font-mono text-xs leading-relaxed text-foreground placeholder:text-muted-foreground/70 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${heightClass}`}
        />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/80 bg-muted/30 px-3 py-1.5">
        <div className="flex min-w-0 items-center gap-1.5 text-xs">
          {status ? (
            status.valid ? (
              <>
                <Check
                  aria-hidden="true"
                  className="h-3.5 w-3.5 shrink-0 text-[var(--status-healthy-fg)]"
                />
                <span className="truncate font-medium text-[var(--status-healthy-fg)]">
                  {status.message}
                </span>
                {fileName ? (
                  <span className="hidden truncate font-mono text-[11px] text-muted-foreground sm:inline">
                    · {fileName}
                  </span>
                ) : null}
              </>
            ) : (
              <>
                <AlertCircle
                  aria-hidden="true"
                  className="h-3.5 w-3.5 shrink-0 text-[var(--status-warning-fg)]"
                />
                <span className="truncate font-medium text-[var(--status-warning-fg)]">
                  {status.message}
                </span>
              </>
            )
          ) : (
            <>
              <UploadCloud
                aria-hidden="true"
                className="h-3.5 w-3.5 shrink-0 text-muted-foreground/70"
              />
              <span className="truncate text-muted-foreground">{config.emptyHint}</span>
            </>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {trimmed ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 px-2 text-xs text-muted-foreground hover:text-foreground"
              disabled={disabled}
              onClick={handleClear}
            >
              Clear
            </Button>
          ) : null}

          <input
            ref={fileInputRef}
            id={fileInputId}
            type="file"
            accept={config.accept}
            disabled={disabled}
            onChange={handleFileChange}
            className="peer sr-only"
          />
          <label
            htmlFor={fileInputId}
            className={`inline-flex h-7 items-center justify-center gap-1.5 rounded-md border border-border bg-background px-2.5 text-xs font-medium text-foreground shadow-2xs transition-colors peer-focus-visible:ring-1 peer-focus-visible:ring-ring ${
              disabled
                ? 'pointer-events-none opacity-50'
                : 'cursor-pointer hover:bg-accent hover:text-accent-foreground'
            }`}
          >
            <UploadCloud aria-hidden="true" className="h-3.5 w-3.5" />
            <span>Upload</span>
          </label>

          {extraActions}
        </div>
      </div>
    </div>
  );
}
