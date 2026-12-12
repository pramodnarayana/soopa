import { Button } from '@soopa/ui/components/ui/button';
import { AlertCircle, Check, UploadCloud, X } from 'lucide-react';
import type React from 'react';
import { type JSX, type ReactNode, useId, useRef, useState } from 'react';

export const DEFAULT_MAX_UPLOAD_BYTES = 1_048_576;

function formatByteLimit(maxUploadBytes: number): string {
  if (maxUploadBytes >= 1_048_576) {
    const mb = maxUploadBytes / 1_048_576;
    return `${Number.isInteger(mb) ? mb : mb.toFixed(1)}MB`;
  }
  const kb = Math.max(1, Math.round(maxUploadBytes / 1024));
  return `${kb}KB`;
}

export interface DropzoneValidationStatus {
  readonly valid: boolean;
  readonly message: string;
}

export interface DropzoneTextareaProps {
  readonly id?: string;
  readonly value: string;
  readonly onChange: (value: string) => void;
  readonly placeholder: string;
  readonly emptyHint: string;
  readonly accept?: string;
  readonly status?: DropzoneValidationStatus | null;
  readonly extraActions?: ReactNode;
  readonly heightClass?: string;
  readonly disabled?: boolean;
  readonly required?: boolean;
  readonly maxUploadBytes?: number;
  readonly trimLoadedFile?: boolean;
  readonly fileLimitErrorMessage?: string;
  readonly ariaLabel?: string;
}

/**
 * Monospace textarea with full-area drag & drop, file upload, clear control,
 * optional live validation status footer, and custom action slot.
 */
export function DropzoneTextarea({
  id,
  value,
  onChange,
  placeholder,
  emptyHint,
  accept,
  status = null,
  extraActions,
  heightClass = 'min-h-[168px]',
  disabled = false,
  required = false,
  maxUploadBytes = DEFAULT_MAX_UPLOAD_BYTES,
  trimLoadedFile = false,
  fileLimitErrorMessage,
  ariaLabel,
}: DropzoneTextareaProps): JSX.Element {
  const resolvedFileLimitError =
    fileLimitErrorMessage ?? `File exceeds ${formatByteLimit(maxUploadBytes)} limit.`;
  const fileInputId = useId();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const loadSeqRef = useRef(0);
  const [isDragging, setIsDragging] = useState(false);
  const [loadedFile, setLoadedFile] = useState<{
    readonly name: string;
    readonly value: string;
  } | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  const fileName = loadedFile && loadedFile.value === value ? loadedFile.name : null;

  const loadFile = async (file: File): Promise<void> => {
    const seq = ++loadSeqRef.current;
    setFileError(null);
    if (file.size > maxUploadBytes) {
      setFileError(resolvedFileLimitError);
      return;
    }
    try {
      const text = await file.text();
      if (seq !== loadSeqRef.current) return;
      const nextValue = trimLoadedFile ? text.trim() : text;
      setLoadedFile({ name: file.name, value: nextValue });
      onChange(nextValue);
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setFileError(err instanceof Error ? err.message : 'Unable to read file.');
    }
  };

  const handleDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    if (!e.dataTransfer.types.includes('Files')) return;
    e.preventDefault();
    if (!disabled) setIsDragging(true);
  };

  const handleDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    if (!e.dataTransfer.types.includes('Files')) return;
    e.preventDefault();
    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
      setIsDragging(false);
    }
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    setIsDragging(false);
    if (!e.dataTransfer.types.includes('Files')) return;
    e.preventDefault();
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
    loadSeqRef.current += 1;
    setLoadedFile(null);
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
          className="flex items-center justify-between gap-2 border-b border-[var(--status-critical-border)] bg-[var(--status-critical-bg)] px-3 py-1.5 text-xs text-[var(--status-critical-fg)]"
        >
          <span>{fileError}</span>
          <button
            type="button"
            aria-label="Dismiss file error"
            onClick={() => setFileError(null)}
            className="rounded p-0.5 opacity-80 transition-colors hover:bg-destructive/15 hover:opacity-100 focus:outline-none focus-visible:ring-1 focus-visible:ring-ring"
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
          aria-label={ariaLabel}
          aria-invalid={status ? !status.valid : undefined}
          value={value}
          onChange={(e) => {
            loadSeqRef.current += 1;
            setLoadedFile(null);
            setFileError(null);
            onChange(e.target.value);
          }}
          disabled={disabled}
          required={required}
          spellCheck={false}
          autoCorrect="off"
          autoCapitalize="off"
          placeholder={placeholder}
          className={`flex w-full resize-y border-0 bg-transparent px-3 py-2.5 font-mono text-xs leading-relaxed text-foreground placeholder:text-muted-foreground focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${heightClass}`}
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
              <span className="truncate text-muted-foreground">{emptyHint}</span>
              {fileName ? (
                <span className="hidden truncate font-mono text-[11px] text-muted-foreground sm:inline">
                  · {fileName}
                </span>
              ) : null}
            </>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {value.length > 0 ? (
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
            accept={accept}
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
